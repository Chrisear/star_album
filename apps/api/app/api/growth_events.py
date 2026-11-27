"""Merge reproducible event drafts with independently saved family edits."""

from datetime import date
from itertools import islice


def batched(iterable, n):
    """itertools.batched equivalent for supported Python 3.10+."""
    iterator = iter(iterable)
    while batch := tuple(islice(iterator, n)):
        yield batch
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.archive import BUILTIN_DEMO_MODEL, PHOTO_ID, catalog_present, growth_database, photo, read_catalog
from app.core.config import settings

router = APIRouter(prefix="/archive/growth/events", tags=["growth events"])
PosterTheme = Literal[
    "birth", "full-month", "feeding", "rolling", "sitting", "crawling", "standing", "walking",
    "toys", "first-tooth", "first-words", "bath", "sleep", "birthday", "crafts", "outdoors",
]


class EventInput(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    date: date
    description: str = Field(default="", max_length=2000)
    photoIds: list[str] = Field(default_factory=list, max_length=100)
    coverPhotoId: str | None = None
    posterTheme: PosterTheme | None = None
    revision: int = Field(default=0, ge=0)


def init_events(database):
    database.execute("""
        CREATE TABLE IF NOT EXISTS growth_event_edits (
            id TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL, deleted INTEGER NOT NULL
        )
    """)
    database.execute("CREATE TABLE IF NOT EXISTS growth_event_claims (photo_id TEXT PRIMARY KEY)")
    database.execute("""
        CREATE TABLE IF NOT EXISTS growth_event_drafts (
            serial INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, body TEXT NOT NULL
        )
    """)
    database.execute("CREATE TABLE IF NOT EXISTS growth_draft_members (photo_id TEXT PRIMARY KEY)")
    database.execute("CREATE TABLE IF NOT EXISTS growth_event_ingests (id TEXT PRIMARY KEY)")
    database.execute("CREATE TABLE IF NOT EXISTS growth_event_rebuilds (id TEXT PRIMARY KEY)")


def read_drafts(database):
    rows = database.execute("""
        SELECT e.id AS event_id, e.date, f.photo_id AS id, f.title, f.taken_at, e.place_label
        FROM event_drafts e
        JOIN event_draft_photos f ON f.event_id = e.id
        ORDER BY e.date DESC, e.id, f.position
    """)
    drafts = {}
    for row in rows:
        entry = drafts.setdefault(row["event_id"], {
            "id": row["event_id"], "place": row["place_label"], "photos": [],
        })
        entry["photos"].append({"id": row["id"], "title": row["title"], "takenAt": row["taken_at"]})
    return drafts.values()


def adopt_new_drafts(state, database, info):
    snapshot = info["generated_at"]
    if state.execute("SELECT 1 FROM growth_event_ingests WHERE id = ?", (snapshot,)).fetchone():
        return
    rebuild_id = info["event_rebuild_id"]
    if rebuild_id and state.execute("INSERT OR IGNORE INTO growth_event_rebuilds VALUES (?)", (rebuild_id,)).rowcount:
        state.execute("DELETE FROM growth_event_drafts")
        state.execute("DELETE FROM growth_draft_members")

    used = {row[0] for row in state.execute(
        "SELECT photo_id FROM growth_draft_members UNION SELECT photo_id FROM growth_event_claims")}
    builtin_demo = info["model"] == BUILTIN_DEMO_MODEL
    for draft in read_drafts(database):
        items = [item for item in draft["photos"] if item["id"] not in used]
        if not items:
            continue
        first = items[0]
        event_date = first["takenAt"][:10]
        title = f"{draft['place']}的片段" if draft["place"] else f"{event_date} 的片段"
        event = {
            "date": event_date,
            "title": (draft["place"] or title) if builtin_demo else title,
            "description": "内置示例素材与模拟成长事件。" if builtin_demo else "根据拍摄时间、地点与图像相似度生成。",
            "photos": items,
        }
        state.execute("INSERT INTO growth_event_drafts (id, body) VALUES (?, ?)",
                      (f"draft-{first['id']}", json.dumps(event, ensure_ascii=False)))
        state.executemany("INSERT INTO growth_draft_members VALUES (?)", ((item["id"],) for item in items))
        used.update(item["id"] for item in items)
    state.execute("INSERT INTO growth_event_ingests VALUES (?)", (snapshot,))


def photo_stub(item):
    return {key: item[key] for key in ("id", "title", "takenAt")}


def find_photos(database, ids):
    items = {}
    for batch in batched(ids, 500):
        slots = ", ".join("?" for _ in batch)
        for row in database.execute(f"SELECT id, title, taken_at FROM photos WHERE id IN ({slots})", batch):
            items[row["id"]] = {**photo(row), "available": True}
    return items


@router.get("")
def list_events():
    ready, demo, resolved = False, False, {}
    with growth_database() as state:
        init_events(state)
        if catalog_present():
            with read_catalog() as database:
                info = database.execute("SELECT * FROM info").fetchone()
                ready = bool(info and "event_rebuild_id" in info.keys())
                demo = bool(info and info["is_demo"])
                if ready:
                    state.execute("BEGIN IMMEDIATE")
                    adopt_new_drafts(state, database, info)
        rows = state.execute("""
            SELECT id, revision, body, 'saved' AS origin FROM growth_event_edits WHERE NOT deleted
            UNION ALL
            SELECT id, serial AS revision, body, 'draft' AS origin FROM growth_event_drafts d
            WHERE NOT EXISTS (SELECT 1 FROM growth_event_edits e WHERE e.id = d.id)
        """).fetchall()
    events = [
        {**json.loads(row["body"]), "id": row["id"], "revision": row["revision"], "origin": row["origin"]}
        for row in rows
    ]
    if catalog_present():
        ids = {item["id"] for event in events for item in event["photos"]}
        with read_catalog() as database:
            resolved = find_photos(database, ids)
    for event in events:
        event["photos"] = [
            {**resolved[item["id"]], **item} if item["id"] in resolved else {**item, "available": False}
            for item in event["photos"]
        ]
    return {"ready": ready, "demo": demo, "events": sorted(events, key=lambda event: (event["date"], event["id"]), reverse=True)}


def write_event(event_id, revision, body=None, create=False):
    requested = list(dict.fromkeys(body.photoIds)) if body else []
    if any(not PHOTO_ID.fullmatch(photo_id) for photo_id in requested):
        raise HTTPException(422, "Invalid photo ID")
    if body and body.coverPhotoId is not None and body.coverPhotoId not in requested:
        raise HTTPException(422, "Cover photo must belong to the event")
    title = body.title.strip() if body else ""
    if body and not title:
        raise HTTPException(422, "Title is required")

    available = {}
    if requested and catalog_present():
        with read_catalog() as database:
            available = find_photos(database, requested)

    with growth_database() as state:
        init_events(state)
        state.execute("BEGIN IMMEDIATE")
        record = state.execute("SELECT * FROM growth_event_edits WHERE id = ?", (event_id,)).fetchone()
        draft = state.execute("SELECT serial AS revision, body FROM growth_event_drafts WHERE id = ?", (event_id,)).fetchone()
        current = record or draft
        if not current and not create:
            raise HTTPException(404, "Event unavailable")
        if current and (current["revision"] != revision or (record and record["deleted"])):
            raise HTTPException(409, "Event changed; reload before editing")
        previous = json.loads(current["body"]) if current else {"photos": []}
        known = {item["id"]: item for item in previous["photos"]}
        selected = []
        for photo_id in requested:
            item = available.get(photo_id) or known.get(photo_id)
            if not item:
                raise HTTPException(422, "A selected photo is unavailable")
            selected.append(photo_stub(item))
        next_revision = revision + 1
        payload = previous
        if body:
            payload = {"title": title, "date": body.date.isoformat(), "description": body.description, "photos": selected}
            cover_id = body.coverPhotoId if "coverPhotoId" in body.model_fields_set else previous.get("coverPhotoId")
            if cover_id in requested:
                payload["coverPhotoId"] = cover_id
            theme = body.posterTheme if "posterTheme" in body.model_fields_set else previous.get("posterTheme")
            if theme is not None:
                payload["posterTheme"] = theme
        state.execute("INSERT OR REPLACE INTO growth_event_edits VALUES (?, ?, ?, ?)",
                      (event_id, next_revision, json.dumps(payload, ensure_ascii=False), body is None))
        claimed = set(known) | set(requested)
        state.executemany("INSERT OR IGNORE INTO growth_event_claims VALUES (?)", ((key,) for key in claimed))
    return {"id": event_id, "revision": next_revision}


@router.post("")
def create_event(body: EventInput):
    return write_event(f"event-{uuid4().hex}", 0, body, create=True)


@router.put("/{event_id}")
def update_event(event_id: str, body: EventInput):
    return write_event(event_id, body.revision, body)


@router.delete("/{event_id}")
def delete_event(event_id: str, revision: int = Query(0, ge=0)):
    return write_event(event_id, revision)
