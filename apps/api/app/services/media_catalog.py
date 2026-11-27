"""Optional video/live-photo sidecar. NAS-safe: standard library only.

The main library schema v1 is a strict allowlist and is never altered, so video
metadata lives in its own owned sidecar (`photo-media.sqlite3`) exactly like the
geography sidecar. The caller opens the main database with uri=True/mode=ro and
creates TEMP legacy_source(id TEXT); this module only validates and projects.

A missing sidecar behaves like "no videos"; a foreign/corrupt/uncheckpointed
sidecar fails explicitly instead of being silently ignored or repaired.
"""
import re
import sqlite3
from os import environ
from pathlib import Path

APPLICATION_ID = 0x504D4449  # PMDI, distinct from PHOT (main) and PLCE (places).
SCHEMA_VERSION = 1
SIDECAR_NAME = 'photo-media.sqlite3'

# Only derivative media produced by this project is ever referenced.
MEDIA_KINDS = ('live', 'video')
STILL_SOURCES = ('frame', 'cover')

TABLE_DDL = {
    'photo_media': f"""CREATE TABLE photo_media (
        source_id TEXT NOT NULL, photo_id TEXT NOT NULL, content_hash TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('live','video')),
        still_source TEXT NOT NULL CHECK(still_source IN ('frame','cover')),
        duration_ms INTEGER NOT NULL CHECK(typeof(duration_ms)='integer' AND duration_ms BETWEEN 0 AND 86400000),
        width INTEGER NOT NULL CHECK(typeof(width)='integer' AND width BETWEEN 1 AND 16384),
        height INTEGER NOT NULL CHECK(typeof(height)='integer' AND height BETWEEN 1 AND 16384),
        video_file TEXT NOT NULL CHECK(length(video_file) BETWEEN 1 AND 512),
        video_bytes INTEGER NOT NULL CHECK(typeof(video_bytes)='integer' AND video_bytes BETWEEN 1 AND 2147483648),
        video_sha256 TEXT NOT NULL CHECK(length(video_sha256)=64),
        original_name TEXT NOT NULL CHECK(length(original_name) BETWEEN 1 AND 512),
        created_at TEXT NOT NULL,
        PRIMARY KEY(source_id, photo_id),
        CHECK(video_file NOT LIKE '%/%' AND video_file NOT LIKE '%\\\\%' AND video_file NOT LIKE '%..%'
              AND video_file NOT LIKE '.%')
    )""",
}


class MediaCatalogError(ValueError):
    """Foreign, corrupt, or unsafe media sidecar; never repaired implicitly."""


def _canonical(sql):
    return re.sub(r'\s+', ' ', sql).strip().rstrip(';')


def validate_media_schema(db, schema='main'):
    """Validate the exact owned v1 schema; raise MediaCatalogError on conflict."""
    if schema not in ('main', 'media_snapshot'):
        raise ValueError('Unsupported media sidecar schema name')
    try:
        if (db.execute(f'PRAGMA {schema}.application_id').fetchone()[0] != APPLICATION_ID
                or db.execute(f'PRAGMA {schema}.user_version').fetchone()[0] != SCHEMA_VERSION):
            raise MediaCatalogError('Unowned/incompatible media catalog; no automatic migration')
        objects = db.execute(f"SELECT name,type,sql FROM {schema}.sqlite_master "
                             "WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if len(objects) != len(TABLE_DDL):
            raise MediaCatalogError('Unexpected media catalog objects')
        for name, kind, sql in objects:
            if kind != 'table' or name not in TABLE_DDL or _canonical(sql) != _canonical(TABLE_DDL[name]):
                raise MediaCatalogError('Incompatible media catalog schema: ' + name)
    except sqlite3.DatabaseError as error:
        raise MediaCatalogError('Unreadable media catalog') from error


def create_media_schema(db):
    """Initialize ONLY a newly created, empty sidecar (local writer use)."""
    if (db.execute('SELECT count(*) FROM sqlite_master').fetchone()[0]
            or db.execute('PRAGMA application_id').fetchone()[0]
            or db.execute('PRAGMA user_version').fetchone()[0]):
        raise MediaCatalogError('Refusing to initialize a nonempty media catalog')
    for ddl in TABLE_DDL.values():
        db.execute(ddl)
    db.execute(f'PRAGMA application_id={APPLICATION_ID}')
    db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')


def readonly_media_uri(path):
    """Static NAS snapshots reject WAL; local live mode honours SQLite locks."""
    path = Path(path)
    wal = path.with_name(path.name + '-wal')
    journal = path.with_name(path.name + '-journal')
    has_wal = wal.is_file() and wal.stat().st_size > 0
    if environ.get('PHOTO_LIBRARY_LIVE') == '1':
        if has_wal and not path.with_name(path.name + '-shm').is_file():
            raise MediaCatalogError('Live WAL catalog requires an existing SHM file')
        return path.resolve().as_uri() + '?mode=ro'
    if has_wal or (journal.is_file() and journal.stat().st_size):
        raise MediaCatalogError('Media catalog is live/uncheckpointed; publish a checkpointed snapshot')
    return path.resolve().as_uri() + '?mode=ro&immutable=1'


def attach_media_catalog(db, data_dir):
    """Create TEMP photo_media view; return whether a sidecar exists.

    Join on BOTH photo_id and content_hash so stale shas never surface, and only
    expose rows for the active legacy source with a live main.photos record.
    Call once on a fresh projection connection, before creating TEMP photos.
    """
    source = db.execute('SELECT id FROM temp.legacy_source').fetchall()
    if len(source) != 1 or not isinstance(source[0][0], str) or not source[0][0]:
        raise MediaCatalogError('TEMP legacy_source must contain exactly one source_id')
    path = Path(data_dir) / SIDECAR_NAME
    if not path.is_file():
        db.execute('CREATE TEMP VIEW photo_media AS '
                   'SELECT NULL AS photo_id, NULL AS content_hash, NULL AS kind, NULL AS duration_ms, '
                   'NULL AS width, NULL AS height, NULL AS video_file, NULL AS video_bytes WHERE 0')
        return False
    try:
        uri = readonly_media_uri(path)
        preflight = sqlite3.connect(uri, uri=True)
        try:
            validate_media_schema(preflight)
        finally:
            preflight.close()
        db.execute('ATTACH DATABASE ? AS media_snapshot', (uri,))
        validate_media_schema(db, 'media_snapshot')
        db.executescript("""
            CREATE TEMP VIEW photo_media AS
            SELECT m.photo_id, m.content_hash, m.kind, m.duration_ms, m.width, m.height,
                   m.video_file, m.video_bytes
            FROM media_snapshot.photo_media m
            JOIN main.photos p ON p.id=m.photo_id AND p.source_id=m.source_id
              AND p.content_hash=m.content_hash AND p.active=1
            WHERE m.source_id=(SELECT id FROM temp.legacy_source)
              AND m.kind IN ('live','video')
              AND typeof(m.duration_ms)='integer' AND m.duration_ms BETWEEN 0 AND 86400000
              AND typeof(m.video_bytes)='integer' AND m.video_bytes BETWEEN 1 AND 2147483648
              AND length(m.video_sha256)=64;
        """)
        return True
    except (sqlite3.DatabaseError, MediaCatalogError) as error:
        try:
            db.execute('DETACH DATABASE media_snapshot')
        except sqlite3.DatabaseError:
            pass
        if isinstance(error, MediaCatalogError):
            raise
        raise MediaCatalogError('Cannot attach readonly media catalog') from error
