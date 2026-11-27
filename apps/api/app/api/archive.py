"""Read an album snapshot prepared outside the NAS."""

from contextlib import closing, contextmanager
from pathlib import Path
from random import choice
import math
import re
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse

from app.core.config import settings
from app.services.legacy_catalog import load_library, open_library, project, safe_media

router = APIRouter(prefix="/archive", tags=["archive"])
View = Literal["timeline", "places", "themes"]
COLUMNS = {"timeline": "month", "places": "place", "themes": "theme"}
PHOTO_ID = re.compile(r"(?:[a-f0-9]{24}|[a-f0-9]{32})")
MEDIA_KEY = re.compile(r"[a-f0-9]{64}")
BUILTIN_DEMO_MODEL = "builtin-vector-demo"


def legacy_library():
    return load_library(settings.library_config_path)


def catalog_present():
    if (settings.archive_dir / "album.sqlite3").is_file():
        return True
    library = legacy_library()
    return bool(library and library.database.is_file())


def is_legacy(database):
    return bool(database.execute("SELECT 1 FROM sqlite_temp_master WHERE name='legacy_source'").fetchone())


@contextmanager
def read_catalog():
    path = settings.archive_dir / "album.sqlite3"
    try:
        if path.is_file():
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as database:
                database.row_factory = sqlite3.Row
                yield database
        else:
            library = legacy_library()
            if library is None:
                raise HTTPException(404, "No prepared album")
            with open_library(library) as database:
                project(database, library)
                yield database
    except (OSError, sqlite3.Error) as error:
        raise HTTPException(503, "Album index unavailable") from error


def media_columns(database):
    """Append video columns only when the projection actually exposes them.

    Modern archive snapshots use a different table shape; probing must never
    make an otherwise readable catalogue fail.
    """
    try:
        columns = {row[1] for row in database.execute("PRAGMA table_info(photos)")}
    except sqlite3.Error:
        return ''
    if {'media_kind', 'duration_ms', 'video_file'} <= columns:
        return ', media_kind, duration_ms, video_file'
    return ''


def photo(row):
    url = f"{settings.api_prefix}/archive/media/{row['id']}"
    item = {
        "id": row["id"], "title": row["title"], "takenAt": row["taken_at"],
        "thumbnailUrl": f"{url}/thumb", "previewUrl": f"{url}/preview",
    }
    # Optional video/Live Photo payload; absent for photo-only libraries.
    keys = row.keys()
    if "video_file" in keys and row["video_file"]:
        item.update(mediaType="video",
                    videoUrl=f"{settings.api_prefix}/archive/video/{row['id']}",
                    duration=round((row["duration_ms"] or 0) / 1000, 3))
    return item


@contextmanager
def growth_database():
    path = settings.growth_database_path.resolve()
    library = legacy_library()
    protected = [settings.archive_dir.resolve() / "album.sqlite3"]
    if library:
        protected.append(library.database.resolve())
        if path == library.data_dir or library.data_dir in path.parents:
            raise HTTPException(503, "Growth database must be outside the read-only library")
    if path in protected or (path.exists() and any(
        candidate.exists() and path.samefile(candidate) for candidate in protected
    )):
        raise HTTPException(503, "Growth database must be separate from the catalog")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as database, database:
            database.row_factory = sqlite3.Row
            database.execute("""
                CREATE TABLE IF NOT EXISTS growth_photos (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, taken_at TEXT,
                    selected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            yield database
    except (OSError, sqlite3.Error) as error:
        raise HTTPException(503, "Growth records unavailable") from error


@router.get("/growth")
def growth():
    with growth_database() as database:
        saved = database.execute("SELECT * FROM growth_photos ORDER BY taken_at DESC, selected_at DESC, id").fetchall()
    if not saved:
        return []
    result = {
        row["id"]: {"id": row["id"], "title": row["title"], "takenAt": row["taken_at"], "available": False}
        for row in saved
    }
    if not catalog_present():
        return list(result.values())
    with read_catalog() as database:
        extra = media_columns(database)
        for photo_id in result:
            row = database.execute(f"SELECT id, title, taken_at{extra} FROM photos WHERE id = ?", (photo_id,)).fetchone()
            if row:
                result[photo_id] = {**photo(row), **result[photo_id], "available": True}
    return list(result.values())


@router.put("/growth/{photo_id}")
def save_growth(photo_id: str):
    if not PHOTO_ID.fullmatch(photo_id):
        raise HTTPException(404, "Photo unavailable")
    with growth_database() as database:
        if database.execute("SELECT 1 FROM growth_photos WHERE id = ?", (photo_id,)).fetchone():
            return {"id": photo_id}
    with read_catalog() as database:
        photo_row = database.execute("SELECT id, title, taken_at FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if not photo_row:
        raise HTTPException(404, "Photo unavailable")
    with growth_database() as database:
        database.execute(
            "INSERT INTO growth_photos (id, title, taken_at) VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING",
            (photo_row["id"], photo_row["title"], photo_row["taken_at"]),
        )
    return {"id": photo_id}


@router.delete("/growth/{photo_id}")
def remove_growth(photo_id: str):
    with growth_database() as database:
        database.execute("DELETE FROM growth_photos WHERE id = ?", (photo_id,))
    return {"id": photo_id}


def merge_place_groups(items):
    """Collapse same-named places into one pin.

    Several photos shot in one district produce several geographic grids but the
    same readable label; showing "新吴区" three times is confusing. Merged pins
    keep the summed photo count and a photo-weighted centre.
    """
    buckets = {}
    order = []
    for item in items:
        key = item['label']
        bucket = buckets.get(key)
        if bucket is None:
            bucket = dict(item)
            bucket['_w'] = {item['id']: item['count']}
            bucket.pop('_lat', None)
            bucket.pop('_lon', None)
            buckets[key] = bucket
            order.append(key)
            continue
        bucket['count'] += item['count']
        bucket['_w'][item['id']] = item['count']
        lat, lon = item.get('_lat'), item.get('_lon')
        if lat is not None and lon is not None:
            weight = item['count']
            base = bucket.get('_lat_sum', 0.0)
            bucket['_lat_sum'] = base + lat * weight
            bucket['_lon_sum'] = bucket.get('_lon_sum', 0.0) + lon * weight
            bucket['_total'] = bucket.get('_total', 0.0) + weight
    merged = []
    for key in order:
        bucket = buckets[key]
        bucket.pop('_lat', None)
        bucket.pop('_lon', None)
        total = bucket.pop('_total', 0.0)
        lat_sum = bucket.pop('_lat_sum', None)
        lon_sum = bucket.pop('_lon_sum', None)
        if total and lat_sum is not None and lon_sum is not None:
            bucket['latitude'] = round(lat_sum / total, 6)
            bucket['longitude'] = round(lon_sum / total, 6)
        member_ids = list(bucket.pop('_w', {}))
        if len(member_ids) > 1:
            # Same district, several grids: expose every grid so the album can
            # still list all photos of the merged pin.
            bucket['groupIds'] = member_ids
            bucket['id'] = ','.join(str(member) for member in member_ids)
        merged.append(bucket)
    merged.sort(key=lambda item: (item['count'], item['label']), reverse=True)
    return merged


@router.get("/groups")
def groups(view: View = "timeline"):
    if not catalog_present():
        return {"available": False, "groups": []}
    column = COLUMNS[view]
    order = "bucket DESC" if view == "timeline" else "bucket = 0, count DESC, bucket"
    with read_catalog() as database:
        legacy = is_legacy(database)
        place_columns = {column['name'] for column in database.execute('PRAGMA table_info(places)')}
        latitude = 'max(l.latitude)' if 'latitude' in place_columns else 'NULL'
        longitude = 'max(l.longitude)' if 'longitude' in place_columns else 'NULL'
        coordinate_source = "max(l.coordinate_source)" if legacy else "NULL"
        source = database.execute("SELECT id FROM legacy_source").fetchone()[0] if legacy else None
        if view == "themes" and legacy:
            rows = database.execute("""
                SELECT t.id AS bucket, count(*) AS count, min(p.id) AS cover, t.label AS place_label
                FROM theme_groups t JOIN theme_members m ON m.theme=t.id
                JOIN photos p ON p.id=m.id GROUP BY t.id ORDER BY count DESC, t.id
            """).fetchall()
        else:
            rows = database.execute(f"""
                SELECT p.{column} AS bucket, count(*) AS count, min(p.id) AS cover, max(l.label) AS place_label,
                       {latitude} AS latitude, {longitude} AS longitude,
                       {coordinate_source} AS coordinate_source
                FROM photos p LEFT JOIN places l ON l.id = p.place
                GROUP BY bucket ORDER BY {order}
            """).fetchall()
        info = database.execute("SELECT model, generated_at, is_demo FROM info").fetchone()
    result = []
    for row in rows:
        bucket = row["bucket"]
        if view == "timeline":
            label = f"{bucket[:4]} 年 {int(bucket[5:])} 月" if bucket else "未记录拍摄时间"
        elif view == "places":
            label = row["place_label"] or "未记录地点"
        else:
            if info['model'] in ('public-nasa-photo-samples-manual-v1', 'public-child-growth-photo-samples-manual-v1'):
                label = f"人工主题样例 {bucket:02d}（非 AI 分组）"
            else:
                label = row["place_label"] if isinstance(bucket, str) else f"相似照片 {bucket:02d}"
        item = {
            "id": str(bucket) if bucket != "" else "unknown", "label": label, "count": row["count"],
            "coverUrl": f"{settings.api_prefix}/archive/media/{row['cover']}/thumb",
        }
        if view == "places":
            lat, lon = row['latitude'], row['longitude']
            valid = (type(lat) in (int, float) and type(lon) in (int, float)
                     and math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180)
            item.update(latitude=lat if valid else None, longitude=lon if valid else None,
                        coordinateSource=(row['coordinate_source'] if legacy else ('demo' if info['is_demo'] else 'exif')) if valid else None)
            item['_lat'], item['_lon'] = lat, lon
        result.append(item)
    if view == "places":
        result = merge_place_groups(result)
    notice = None
    if source == 'public-child-growth-samples-v1' or info['model'] == 'public-child-growth-photo-samples-manual-v1':
        notice = '公开成长主题样例 · 不同儿童，仅用于功能演示；示例日期与地点不代表真实成长轨迹。'
    return {
        "available": True, "groups": result, "model": info["model"],
        "generatedAt": info["generated_at"], "demo": bool(info["is_demo"]), "sampleNotice": notice,
    }


@router.get("/photos")
def photos(view: View, group: str, offset: int = Query(0, ge=0), limit: int = Query(48, ge=1, le=100)):
    column = COLUMNS[view]
    with read_catalog() as database:
        media = media_columns(database)
        if view == "themes" and is_legacy(database):
            rows = database.execute(f"""
                SELECT p.id, p.title, p.taken_at{media} FROM photos p
                JOIN theme_members m ON m.id=p.id WHERE m.theme=?
                ORDER BY p.taken_at DESC, p.id LIMIT ? OFFSET ?
            """, (group, limit + 1, offset)).fetchall()
        else:
            if view == "timeline":
                key = "" if group == "unknown" else group
            else:
                # A merged district pin sends "id1,id2,id3" for its member grids.
                parts = group.split(',') if ',' in group else [group]
                if not all(piece.isascii() and piece.isdecimal() and len(piece) <= 10 for piece in parts):
                    raise HTTPException(400, "Invalid group")
                keys = [int(piece) for piece in parts]
                if len(keys) > 1:
                    marks = ','.join('?' for _ in keys)
                    rows = database.execute(
                        f"SELECT id, title, taken_at{media} FROM photos "
                        f"WHERE {column} IN ({marks}) ORDER BY taken_at DESC, id LIMIT ? OFFSET ?",
                        (*keys, limit + 1, offset),
                    ).fetchall()
                    return {"photos": [photo(row) for row in rows[:limit]],
                            "nextOffset": offset + limit if len(rows) > limit else None}
                key = keys[0]
            rows = database.execute(
                f"SELECT id, title, taken_at{media} FROM photos "
                f"WHERE {column} = ? ORDER BY taken_at DESC, id LIMIT ? OFFSET ?",
                (key, limit + 1, offset),
            ).fetchall()
    return {"photos": [photo(row) for row in rows[:limit]], "nextOffset": offset + limit if len(rows) > limit else None}


@router.get("/ring-sample")
def ring_sample(limit: int = Query(200, ge=1, le=2000)):
    """Photos for the star-ring view.

    The ring used to cap at 20 random photos, which made it look like the album
    only held 20. Default to the whole library (bounded), keeping random order so
    the ring still feels alive; pass ?limit=20 for the old lightweight behaviour.
    """
    with read_catalog() as database:
        media = media_columns(database)
        rows = database.execute(
            f"SELECT id, title, taken_at{media} FROM photos ORDER BY random() LIMIT ?",
            (limit,)).fetchall()
    return [photo(row) for row in rows]


@router.get("/photos/{photo_id}/similar")
def similar(photo_id: str, limit: int = Query(6, ge=1, le=24)):
    """Visually similar photos from the same catalogue.

    Uses the stored SigLIP embeddings and cosine similarity, so the result is
    actual visual likeness rather than "same shooting day". Falls back to nearby
    capture dates when a photo has no embedding (e.g. an older index).
    """
    if not PHOTO_ID.fullmatch(photo_id):
        raise HTTPException(404, "Photo unavailable")
    with read_catalog() as database:
        if not is_legacy(database):
            return {"items": [], "basis": "unavailable"}
        media = media_columns(database)
        base = database.execute(
            "SELECT e.vector, e.dimension, e.model_key FROM main.embeddings e "
            "JOIN main.photos p ON p.id=e.photo_id AND p.content_hash=p.content_hash "
            "WHERE e.photo_id=? LIMIT 1", (photo_id,)).fetchone()
        if base is not None:
            import numpy as np
            target = np.frombuffer(base["vector"], dtype="<f4")
            if target.size == base["dimension"] and np.isfinite(target).all() and np.linalg.norm(target) > 0:
                norm = np.linalg.norm(target)
                rows = database.execute(
                    "SELECT p.id, p.title, p.taken_at, e.vector, e.dimension FROM main.photos p "
                    "JOIN main.embeddings e ON e.photo_id=p.id AND e.content_hash=p.content_hash "
                    "WHERE p.id != ? AND p.active=1 AND e.model_key=? AND p.source_id="
                    "(SELECT id FROM temp.legacy_source) ORDER BY p.taken_at DESC, p.id LIMIT 400",
                    (photo_id, base["model_key"])).fetchall()
                scored = []
                for row in rows:
                    vector = np.frombuffer(row["vector"], dtype="<f4")
                    if vector.size != target.size or not np.isfinite(vector).all():
                        continue
                    denominator = norm * np.linalg.norm(vector)
                    if denominator <= 0:
                        continue
                    scored.append((float(np.dot(target, vector) / denominator), row))
                scored.sort(key=lambda item: item[0], reverse=True)
                items = []
                for score, row in scored[:limit]:
                    entry = photo(row)
                    entry["score"] = round(score, 4)
                    items.append(entry)
                if items:
                    return {"items": items, "basis": "visual", "model": base["model_key"]}
        # Fallback: nearby capture dates, clearly reported as a time-based basis.
        anchor = database.execute("SELECT taken_at FROM photos WHERE id=?", (photo_id,)).fetchone()
        if not anchor or not anchor["taken_at"]:
            return {"items": [], "basis": "none"}
        rows = database.execute(
            "SELECT id, title, taken_at" + media + " FROM photos WHERE id != ? AND taken_at IS NOT NULL "
            "ORDER BY abs(julianday(taken_at) - julianday(?)) LIMIT ?",
            (photo_id, anchor["taken_at"], limit)).fetchall()
        return {"items": [photo(row) for row in rows], "basis": "time"}


@router.get("/photos/{photo_id}/next")
def next_photo(photo_id: str, relation: View):
    if not PHOTO_ID.fullmatch(photo_id):
        raise HTTPException(404, "Photo unavailable")
    column = COLUMNS[relation]
    with read_catalog() as database:
        source = database.execute(f"SELECT {column} FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if source is None:
            raise HTTPException(404, "Photo unavailable")
        if relation == 'themes' and not is_legacy(database):
            model = database.execute('SELECT model FROM info').fetchone()
            if model and model[0] in ('public-nasa-photo-samples-manual-v1', 'public-child-growth-photo-samples-manual-v1'):
                # Public sample groups are hand-labelled, not AI recommendations.
                return None
        if relation == "themes" and is_legacy(database):
            matches = database.execute("""
                SELECT DISTINCT p.id, p.title, p.taken_at FROM photos p
                JOIN theme_members m ON m.id=p.id
                WHERE p.id != ? AND m.theme IN (SELECT theme FROM theme_members WHERE id=?)
                ORDER BY p.taken_at DESC, p.id LIMIT 32
            """, (photo_id, photo_id)).fetchall()
            return photo(choice(matches)) if matches else None
        value = source[column]
        if (relation == "timeline" and not value) or (relation == "places" and not value):
            return None
        matches = database.execute(f"""
            SELECT id, title, taken_at{media_columns(database)} FROM photos WHERE {column} = ? AND id != ?
            ORDER BY taken_at DESC, id LIMIT 32
        """, (value, photo_id)).fetchall()
    return photo(choice(matches)) if matches else None


@router.get("/media/{photo_id}/{size}")
def media(photo_id: str, size: Literal["thumb", "preview"]):
    if not PHOTO_ID.fullmatch(photo_id):
        raise HTTPException(404, "Photo unavailable")
    with read_catalog() as database:
        if is_legacy(database):
            field = "thumbnail_path" if size == "thumb" else "preview_path"
            record = database.execute(f"SELECT {field} FROM photos WHERE id=?", (photo_id,)).fetchone()
            if not record:
                raise HTTPException(404, "Photo unavailable")
            return FileResponse(safe_media(legacy_library(), record[field]), media_type="image/jpeg",
                                headers={"Cache-Control": "private, no-cache"})
        record = database.execute("SELECT media_key, model FROM photos CROSS JOIN info WHERE photos.id = ?", (photo_id,)).fetchone()
    if not record or not MEDIA_KEY.fullmatch(record["media_key"]):
        raise HTTPException(404, "Photo unavailable")
    pixels = 360 if size == "thumb" else 1440
    root = (settings.archive_dir / "media").resolve()
    if record["model"] == BUILTIN_DEMO_MODEL:
        artwork = (root / f"{record['media_key']}.svg").resolve()
        if artwork.parent != root or not artwork.is_file():
            raise HTTPException(404, "Photo unavailable")
        return FileResponse(artwork, media_type="image/svg+xml", headers={"Content-Security-Policy": "sandbox"})
    path: Path = (root / f"{record['media_key']}-{pixels}.webp").resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Photo unavailable")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, no-cache"})


@router.get("/video/{photo_id}")
def video(photo_id: str, request: Request):
    """Serve a transcoded, browser-playable MP4 with HTTP Range support.

    Only project-generated derivatives are served: the original MOV never
    reaches the NAS, and the file name must resolve inside data/media/video.
    """
    if not PHOTO_ID.fullmatch(photo_id):
        raise HTTPException(404, "Video unavailable")
    with read_catalog() as database:
        if not is_legacy(database):
            raise HTTPException(404, "Video unavailable")
        library = legacy_library()
        record = database.execute(
            "SELECT video_file FROM photos WHERE id=? AND video_file IS NOT NULL", (photo_id,)).fetchone()
    if not record or not record["video_file"]:
        raise HTTPException(404, "Video unavailable")
    root = (library.data_dir / "media" / "video").resolve()
    path = (root / Path(record["video_file"]).name).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Video unavailable")
    return _range_response(request, path)


def _range_response(request: Request, path: Path):
    """Stream a file honouring a single byte range, so seeking works."""
    size = path.stat().st_size
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, no-cache"}
    header = request.headers.get("range", "")
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not match:
        return FileResponse(path, media_type="video/mp4", headers=headers)
    start_text, end_text = match.groups()
    if start_text:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
    elif end_text:  # suffix range: last N bytes
        start = max(0, size - int(end_text))
        end = size - 1
    else:
        raise HTTPException(416, "Invalid range", headers={"Content-Range": f"bytes */{size}"})
    if start >= size or start > end:
        raise HTTPException(416, "Range not satisfiable", headers={"Content-Range": f"bytes */{size}"})
    end = min(end, size - 1)
    length = end - start + 1
    headers.update({"Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(length)})
    handle = path.open("rb")
    handle.seek(start)
    return StreamingResponse(_iter_file(handle, length), status_code=206, media_type="video/mp4", headers=headers)


def _iter_file(handle, length, chunk=256 * 1024):
    remaining = length
    try:
        while remaining > 0:
            block = handle.read(min(chunk, remaining))
            if not block:
                break
            remaining -= len(block)
            yield block
    finally:
        handle.close()
