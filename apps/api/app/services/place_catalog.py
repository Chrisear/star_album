"""Optional, owned geography sidecar. NAS-safe: standard library only.

The caller opens main with uri=True / mode=ro and creates TEMP legacy_source(id TEXT).
TEMP DDL must be allowed (do not enable SQLite query_only before projecting).
Missing sidecars are empty; malformed/foreign/live-WAL sidecars fail explicitly.
No migrations, source-image reads, directory creation, or persistent writes occur.
"""
import re
import sqlite3
from contextlib import closing
from os import environ
from pathlib import Path

APPLICATION_ID = 0x504C4345  # PLCE, deliberately distinct from PHOT.
SCHEMA_VERSION = 1
SIDECAR_NAME = 'photo-places.sqlite3'
DEMO_SOURCE_ID = 'public-child-growth-samples-v1'
MAX_PLACE_ID = 1 + 9000 * 18001 + 17999

# Exact owned DDL is validated, including constraints, not merely column names.
_COORDINATES = """CHECK (
    (latitude IS NULL AND longitude IS NULL AND coordinate_source IS NULL)
    OR (typeof(latitude) IN ('integer','real') AND latitude BETWEEN -90 AND 90
        AND typeof(longitude) IN ('integer','real') AND longitude BETWEEN -180 AND 180
        AND coordinate_source IS NOT NULL AND coordinate_source IN ('exif','demo'))
)"""
TABLE_DDL = {
    'places': f"""CREATE TABLE places (
        source_id TEXT NOT NULL, id INTEGER NOT NULL CHECK(id BETWEEN 0 AND {MAX_PLACE_ID}),
        label TEXT NOT NULL, latitude REAL, longitude REAL, coordinate_source TEXT,
        PRIMARY KEY(source_id,id), {_COORDINATES},
        CHECK ((id=0 AND latitude IS NULL AND longitude IS NULL AND coordinate_source IS NULL)
            OR (id>0 AND latitude IS NOT NULL AND longitude IS NOT NULL AND coordinate_source IS NOT NULL))
    )""",
    'photo_locations': f"""CREATE TABLE photo_locations (
        source_id TEXT NOT NULL, photo_id TEXT NOT NULL, content_hash TEXT NOT NULL,
        place_id INTEGER NOT NULL CHECK(place_id BETWEEN 0 AND {MAX_PLACE_ID}),
        latitude REAL, longitude REAL, coordinate_source TEXT,
        PRIMARY KEY(source_id,photo_id), {_COORDINATES},
        CHECK ((place_id=0 AND latitude IS NULL AND longitude IS NULL AND coordinate_source IS NULL)
            OR (place_id>0 AND latitude IS NOT NULL AND longitude IS NOT NULL AND coordinate_source IS NOT NULL))
    )""",
}


class PlaceCatalogError(ValueError):
    """Foreign, corrupt, or unsafe sidecar; never repaired implicitly."""


def _canonical(sql):
    return re.sub(r'\s+', ' ', sql).strip().rstrip(';')


def validate_place_schema(db, schema='main'):
    """Validate the exact owned v1 schema; raise PlaceCatalogError on conflict."""
    if schema not in ('main', 'place_snapshot'):
        raise ValueError('Unsupported sidecar schema name')
    try:
        if (db.execute(f'PRAGMA {schema}.application_id').fetchone()[0] != APPLICATION_ID
                or db.execute(f'PRAGMA {schema}.user_version').fetchone()[0] != SCHEMA_VERSION):
            raise PlaceCatalogError('Unowned/incompatible place catalog; no automatic migration')
        objects = db.execute(f"SELECT name,type,sql FROM {schema}.sqlite_master "
                             "WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if len(objects) != len(TABLE_DDL):
            raise PlaceCatalogError('Unexpected place catalog objects')
        for name, kind, sql in objects:
            if kind != 'table' or name not in TABLE_DDL or _canonical(sql) != _canonical(TABLE_DDL[name]):
                raise PlaceCatalogError('Incompatible place catalog schema: ' + name)
    except sqlite3.DatabaseError as error:
        raise PlaceCatalogError('Unreadable place catalog') from error


def create_place_schema(db):
    """Initialize ONLY a newly created, empty sidecar (local writer use)."""
    if (db.execute('SELECT count(*) FROM sqlite_master').fetchone()[0]
            or db.execute('PRAGMA application_id').fetchone()[0]
            or db.execute('PRAGMA user_version').fetchone()[0]):
        raise PlaceCatalogError('Refusing to initialize a nonempty place catalog')
    for ddl in TABLE_DDL.values():
        db.execute(ddl)
    db.execute(f'PRAGMA application_id={APPLICATION_ID}')
    db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')


def readonly_place_uri(path):
    """Static NAS snapshots reject WAL; explicit local live mode honors locks.

    Static mode avoids even SHM read-mark writes. PHOTO_LIBRARY_LIVE=1 uses
    mode=ro (never immutable), and existing WAL requires existing SHM. SQLite can
    maintain shared-memory read-marks in live mode, but cannot write the DB.
    The local writer uses DELETE journaling. Exporters must backup/checkpoint
    WAL catalogs before publishing; do not just copy their main file.
    """
    path = Path(path)
    wal = path.with_name(path.name + '-wal')
    journal = path.with_name(path.name + '-journal')
    has_wal = wal.is_file() and wal.stat().st_size > 0
    if environ.get('PHOTO_LIBRARY_LIVE') == '1':
        # Honor SQLite locks and newly committed DELETE/WAL transactions locally.
        # Never allow SQLite to create a missing WAL shared-memory sidecar.
        if has_wal and not path.with_name(path.name + '-shm').is_file():
            raise PlaceCatalogError('Live WAL catalog requires an existing SHM file')
        return path.resolve().as_uri() + '?mode=ro'
    if has_wal or (journal.is_file() and journal.stat().st_size):
        raise PlaceCatalogError('Place catalog is live/uncheckpointed; publish a checkpointed snapshot')
    return path.resolve().as_uri() + '?mode=ro&immutable=1'


def attach_place_catalog(db, data_dir):
    """Create TEMP place_assignments and places; return whether a sidecar exists.

    Join assignments on BOTH photo_id and content_hash. Places only aggregate
    current active main.photos of legacy_source with a matching content hash.
    Unknown id 0 is always present. No TEMP photos view is created here.
    Invalid/foreign sidecars raise PlaceCatalogError, rather than hide corruption.
    Call once on a fresh projection connection, before creating TEMP photos.
    """
    source = db.execute('SELECT id FROM temp.legacy_source').fetchall()
    if len(source) != 1 or not isinstance(source[0][0], str) or not source[0][0]:
        raise PlaceCatalogError('TEMP legacy_source must contain exactly one source_id')
    root = Path(data_dir).resolve()
    path = root / SIDECAR_NAME
    if not path.exists():
        db.executescript("""
            CREATE TEMP VIEW place_assignments AS
              SELECT '' AS photo_id, '' AS content_hash, 0 AS place_id WHERE 0;
            CREATE TEMP VIEW places AS SELECT 0 AS id, '未记录地点' AS label,
              NULL AS latitude, NULL AS longitude, NULL AS coordinate_source;
        """)
        return False
    if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
        raise PlaceCatalogError('Place catalog must be a regular file within data_dir')
    if any(row[1] == 'place_snapshot' for row in db.execute('PRAGMA database_list')):
        raise PlaceCatalogError('place_snapshot is already attached; use a fresh projection connection')
    try:
        uri = readonly_place_uri(path)
        # Preflight independently so a validation error does not retain an attached
        # file in the caller's already-open TEMP transaction (notably on Windows).
        with closing(sqlite3.connect(uri, uri=True)) as preflight:
            validate_place_schema(preflight)
        db.execute('ATTACH DATABASE ? AS place_snapshot', (uri,))
        validate_place_schema(db, 'place_snapshot')
        db.executescript("""
            CREATE TEMP VIEW _current_place_locations AS
            SELECT l.photo_id,l.content_hash,l.place_id,l.latitude,l.longitude,l.coordinate_source,p.label
            FROM place_snapshot.photo_locations l
            JOIN main.photos original ON original.id=l.photo_id AND original.source_id=l.source_id
              AND original.content_hash=l.content_hash AND original.active=1
            JOIN place_snapshot.places p ON p.source_id=l.source_id AND p.id=l.place_id
            WHERE l.source_id=(SELECT id FROM temp.legacy_source) AND l.place_id>0
              AND typeof(l.latitude) IN ('real','integer') AND l.latitude BETWEEN -90 AND 90
              AND typeof(l.longitude) IN ('real','integer') AND l.longitude BETWEEN -180 AND 180
              AND typeof(p.latitude) IN ('real','integer') AND p.latitude BETWEEN -90 AND 90
              AND typeof(p.longitude) IN ('real','integer') AND p.longitude BETWEEN -180 AND 180
              AND typeof(l.place_id)='integer' AND l.place_id BETWEEN 1 AND 162027000
              AND (p.coordinate_source='exif' OR
                (p.coordinate_source='demo' AND p.source_id='public-child-growth-samples-v1'))
              AND (l.coordinate_source='exif' OR
                (l.coordinate_source='demo' AND l.source_id='public-child-growth-samples-v1'));
            CREATE TEMP VIEW place_assignments AS
              SELECT photo_id,content_hash,place_id FROM _current_place_locations;
            CREATE TEMP VIEW places AS
            SELECT 0 AS id,'未记录地点' AS label,NULL AS latitude,NULL AS longitude,NULL AS coordinate_source
            UNION ALL
            SELECT place_id,label,avg(latitude),
              CASE WHEN max(longitude)-min(longitude)>180 THEN
                CASE WHEN avg(CASE WHEN longitude<0 THEN longitude+360 ELSE longitude END)>180
                  THEN avg(CASE WHEN longitude<0 THEN longitude+360 ELSE longitude END)-360
                  ELSE avg(CASE WHEN longitude<0 THEN longitude+360 ELSE longitude END) END
                ELSE avg(longitude) END,
              CASE WHEN max(coordinate_source='exif') THEN 'exif' ELSE 'demo' END
            FROM _current_place_locations GROUP BY place_id;
        """)
        return True
    except (sqlite3.DatabaseError, PlaceCatalogError) as error:
        # Do not retain an invalid attached file/Windows file handle on failure.
        try:
            db.execute('DETACH DATABASE place_snapshot')
        except sqlite3.DatabaseError:
            pass
        if isinstance(error, PlaceCatalogError):
            raise
        raise PlaceCatalogError('Cannot attach readonly place catalog') from error
