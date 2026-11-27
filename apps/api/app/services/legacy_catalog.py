"""Read-only adapter for Honey's deployed library; never imports its mutating Store."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
from os import environ
from pathlib import Path, PureWindowsPath
import sqlite3

from fastapi import HTTPException

from app.services.place_catalog import attach_place_catalog, PlaceCatalogError


@dataclass(frozen=True)
class LegacyLibrary:
    data_dir: Path
    source_id: str

    @property
    def database(self):
        return self.data_dir / "library.sqlite3"


def load_library(config_path):
    if config_path is None:
        return None
    try:
        path = Path(config_path).expanduser().resolve()
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        # Snake case is the deployed contract; camel case is accepted for callers.
        root = Path(raw.get("data_dir") or raw["dataDir"]).expanduser()
        if not root.is_absolute():
            root = path.parent / root
        source = raw.get("source_id", raw.get("sourceId"))
        if not isinstance(source, str) or not source:
            raise ValueError("source_id is required")
        return LegacyLibrary(root.resolve(), source)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(503, "Legacy library configuration unavailable") from error


@contextmanager
def open_library(library):
    if not library.database.is_file():
        raise HTTPException(404, "No prepared library")
    # Published libraries are offline snapshots: stop API/indexer before replacing them.
    # A checkpointed DB can still have a WAL-mode header. immutable avoids SQLite
    # attempting to create -wal/-shm on a read-only mount when no live WAL exists.
    wal = library.database.with_name(library.database.name + "-wal")
    shm = library.database.with_name(library.database.name + "-shm")
    has_wal = wal.is_file() and wal.stat().st_size > 0
    live = environ.get('PHOTO_LIBRARY_LIVE') == '1'
    if has_wal and not shm.is_file() and not live:
        raise HTTPException(503, "Legacy WAL snapshot requires its existing SHM file; publish a checkpointed snapshot")
    # Local previews may overlap a worker transaction: never ignore newly committed WAL.
    # mode=ro still prohibits main-DB writes; local SQLite may maintain shared sidecars.
    options = "?mode=ro" if has_wal or live else "?mode=ro&immutable=1"
    with closing(sqlite3.connect(library.database.as_uri() + options, uri=True)) as db:
        db.row_factory = sqlite3.Row
        yield db


def project(db, library):
    """TEMP objects shadow main.photos on this connection only. No on-disk writes."""
    db.execute("CREATE TEMP TABLE legacy_source (id TEXT)")
    db.execute("INSERT INTO legacy_source VALUES (?)", (library.source_id,))
    try:
        attach_place_catalog(db, library.data_dir)
    except PlaceCatalogError as error:
        raise HTTPException(503, "Prepared place index unavailable; rebuild or republish its snapshot") from error
    from app.services.media_catalog import attach_media_catalog, MediaCatalogError
    try:
        attach_media_catalog(db, library.data_dir)
    except MediaCatalogError as error:
        raise HTTPException(503, "Prepared media index unavailable; rebuild or republish its snapshot") from error
    db.executescript("""
        CREATE TEMP VIEW photos AS
        SELECT p.id, p.title, p.taken_at,
               CASE WHEN p.taken_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-*'
                    AND substr(p.taken_at,6,2) BETWEEN '01' AND '12'
                    THEN substr(p.taken_at,1,7) ELSE '' END AS month,
               COALESCE(a.place_id,0) AS place, '' AS theme, '' AS media_key,
               p.thumbnail_path, p.preview_path,
               m.kind AS media_kind, m.duration_ms, m.video_file
        FROM main.photos p
        LEFT JOIN place_assignments a ON a.photo_id=p.id AND a.content_hash=p.content_hash
        LEFT JOIN photo_media m ON m.photo_id=p.id AND m.content_hash=p.content_hash
        WHERE p.active=1 AND p.source_id=(SELECT id FROM legacy_source);
        CREATE TEMP VIEW theme_members AS
        SELECT m.cluster_id AS theme, m.photo_id AS id
        FROM main.cluster_members m JOIN main.clusters c ON c.id=m.cluster_id
        JOIN photos p ON p.id=m.photo_id
        JOIN main.photos original ON original.id=p.id
        JOIN main.embeddings e ON e.photo_id=p.id AND e.model_key=c.model_key
            AND e.content_hash=original.content_hash
        WHERE c.source_id=(SELECT id FROM legacy_source);
        CREATE TEMP VIEW theme_groups AS
        SELECT c.id, c.label FROM main.clusters c
        WHERE c.source_id=(SELECT id FROM legacy_source)
          AND EXISTS (SELECT 1 FROM theme_members m WHERE m.theme=c.id);
        CREATE TEMP VIEW info AS SELECT
          COALESCE((SELECT group_concat(model_key, ', ') FROM
            (SELECT DISTINCT c.model_key FROM main.clusters c JOIN theme_groups t ON t.id=c.id
             ORDER BY c.model_key)), '') AS model,
          COALESCE((SELECT max(indexed_at) FROM main.photos
             WHERE source_id=(SELECT id FROM legacy_source)), '') AS generated_at,
          0 AS is_demo, '' AS event_rebuild_id;
        CREATE TEMP VIEW event_drafts AS
          SELECT '' AS id, '' AS date, '' AS place_label WHERE 0;
        CREATE TEMP VIEW event_draft_photos AS
          SELECT '' AS event_id, '' AS photo_id, '' AS title, '' AS taken_at, 0 AS position WHERE 0;
    """)


def safe_media(library, value):
    """Only relative JPEG derivatives contained in data_dir (including symlinks)."""
    if not isinstance(value, str) or not value or "\x00" in value:
        raise HTTPException(404, "Photo unavailable")
    relative = Path(value)
    windows = PureWindowsPath(value)
    if relative.is_absolute() or windows.drive or windows.root or ".." in windows.parts or ".." in relative.parts:
        raise HTTPException(404, "Photo unavailable")
    root = library.data_dir.resolve()
    try:
        path = (root / relative).resolve()
        path.relative_to(root)
        if path.suffix.lower() not in {".jpg", ".jpeg"} or not path.is_file():
            raise ValueError("Not a JPEG derivative")
    except (OSError, ValueError, RuntimeError) as error:
        raise HTTPException(404, "Photo unavailable") from error
    return path
