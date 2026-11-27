import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


APPLICATION_ID = 0x50484F54  # PHOT; compatible with the migrated v1 database.
SCHEMA = {
    'photos': 'id source_id relative_path title size mtime_ns content_hash width height taken_at date_source thumbnail_path preview_path active last_seen_run indexed_at',
    'embeddings': 'photo_id model_key content_hash dimension vector created_at',
    'clusters': 'id source_id label representative_id model_key threshold algorithm created_at',
    'cluster_members': 'cluster_id photo_id score',
    'runs': 'id stage status started_at finished_at summary',
    'errors': 'id run_id relative_path stage message created_at',
}


class SchemaConflict(ValueError):
    """Never migrate or mutate an unrelated database in place."""


class WorkerBusy(RuntimeError):
    pass


@contextmanager
def writer_lock(config):
    from filelock import FileLock, Timeout
    try:
        with FileLock(str(config.data_dir / 'worker.lock'), timeout=0):
            yield
    except Timeout as error:
        raise WorkerBusy('Another photo writer holds worker.lock; retry after it finishes') from error


def validate_schema(db, allow_empty=False):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    application = db.execute('PRAGMA application_id').fetchone()[0]
    objects = db.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' AND type IN ('table','view','trigger')").fetchall()
    names = {row[0] for row in objects if row[1] == 'table'}
    if application not in (0, APPLICATION_ID):
        raise SchemaConflict('Database belongs to another application; choose a separate data_dir')
    if not objects and version == 0 and allow_empty:
        return
    if version != 1 or names != set(SCHEMA) or any(row[1] != 'table' for row in objects):
        raise SchemaConflict('Incompatible library schema; use a dedicated data_dir (no automatic migration)')
    for table, columns in SCHEMA.items():
        actual = [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]
        if actual != columns.split():
            raise SchemaConflict(f'Incompatible {table} columns; existing database was not changed')
        primary = [row[1] for row in sorted(db.execute(f'PRAGMA table_info("{table}")'), key=lambda row: row[5]) if row[5]]
        expected = {'embeddings': ['photo_id', 'model_key'],
                    'cluster_members': ['cluster_id', 'photo_id']}.get(table, ['id'])
        if primary != expected:
            raise SchemaConflict(f'Incompatible {table} primary key; existing database was not changed')
    unique = [tuple(row[2] for row in db.execute(f'PRAGMA index_info("{index[1]}")'))
              for index in db.execute('PRAGMA index_list("photos")') if index[2]]
    if ('source_id', 'relative_path') not in unique:
        raise SchemaConflict('Missing photos source/path uniqueness; existing database was not changed')
    for table, expected in (
            ('embeddings', {('photos', 'photo_id', 'id', 'NO ACTION')}),
            ('cluster_members', {('clusters', 'cluster_id', 'id', 'CASCADE'),
                                 ('photos', 'photo_id', 'id', 'NO ACTION')})):
        actual = {(row[2], row[3], row[4], row[6]) for row in db.execute(f'PRAGMA foreign_key_list("{table}")')}
        if actual != expected:
            raise SchemaConflict(f'Incompatible {table} foreign keys; existing database was not changed')


@contextmanager
def open_readonly(config):
    if not config.database.is_file():
        raise FileNotFoundError(f'Library not initialized: {config.database}')
    # For a checkpointed WAL-mode DB immutable avoids even creating sidecars.
    wal = config.database.with_name(config.database.name + '-wal')
    has_wal = wal.is_file() and wal.stat().st_size > 0
    uri = config.database.resolve().as_uri() + ('?mode=ro' if has_wal else '?mode=ro&immutable=1')
    db = sqlite3.connect(uri, uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    try:
        yield db
    finally:
        db.close()


class LibraryReader:
    """Read access only: no mkdir, schema creation, migration, worker lock or AI imports."""
    def __init__(self, config):
        self.config = config

    @contextmanager
    def connect(self):
        with open_readonly(self.config) as db:
            validate_schema(db)
            yield db

    @classmethod
    def status(cls, config):
        if not config.database.exists():
            return dict(initialized=False, photos=0, embeddings=0, ready=0, clusters=0,
                        model=config.model_key, runs=[], recent_errors=[])
        return dict(initialized=True, **cls(config).stats())

    def photos(self, limit=1000, offset=0, ready_only=False):
        return _Queries.photos(self, limit, offset, ready_only)

    def photo(self, photo_id):
        return _Queries.photo(self, photo_id)

    def clusters(self):
        return _Queries.clusters(self)

    def stats(self):
        return _Queries.stats(self)


class Store(LibraryReader):
    def __init__(self, config):
        super().__init__(config)
        # Preflight before WAL/user_version/DDL can alter a conflicting DB.
        self._preflight()
        config.data_dir.mkdir(parents=True, exist_ok=True)
        with writer_lock(config):
            self._preflight()
            self._initialize()

    def _preflight(self):
        if self.config.database.exists():
            with open_readonly(self.config) as db:
                validate_schema(db, allow_empty=True)

    def _initialize(self):
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS photos (
                    id TEXT PRIMARY KEY, source_id TEXT NOT NULL, relative_path TEXT NOT NULL,
                    title TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
                    content_hash TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
                    taken_at TEXT, date_source TEXT, thumbnail_path TEXT NOT NULL,
                    preview_path TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
                    last_seen_run TEXT NOT NULL, indexed_at TEXT NOT NULL,
                    UNIQUE(source_id, relative_path)
                );
                CREATE TABLE IF NOT EXISTS embeddings (
                    photo_id TEXT NOT NULL REFERENCES photos(id), model_key TEXT NOT NULL,
                    content_hash TEXT NOT NULL, dimension INTEGER NOT NULL, vector BLOB NOT NULL,
                    created_at TEXT NOT NULL, PRIMARY KEY(photo_id, model_key)
                );
                CREATE TABLE IF NOT EXISTS clusters (
                    id TEXT PRIMARY KEY, source_id TEXT NOT NULL, label TEXT NOT NULL,
                    representative_id TEXT NOT NULL, model_key TEXT NOT NULL,
                    threshold REAL NOT NULL, algorithm TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS cluster_members (
                    cluster_id TEXT NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
                    photo_id TEXT NOT NULL REFERENCES photos(id), score REAL NOT NULL,
                    PRIMARY KEY(cluster_id, photo_id)
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, stage TEXT NOT NULL, status TEXT NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT, summary TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS errors (
                    id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, relative_path TEXT,
                    stage TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS photos_active_source ON photos(source_id, active);
                CREATE INDEX IF NOT EXISTS members_photo ON cluster_members(photo_id);
                PRAGMA user_version=1;
                PRAGMA application_id=1346916180;
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.config.database, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def error(self, run_id, relative_path, stage, error):
        return _Queries.error(self, run_id, relative_path, stage, error)


class _Queries:
    def photos(self, limit=1000, offset=0, ready_only=False):
        ready = '''AND EXISTS(SELECT 1 FROM cluster_members m
            JOIN clusters c ON c.id=m.cluster_id
            JOIN embeddings e ON e.photo_id=m.photo_id AND e.model_key=c.model_key
            WHERE m.photo_id=photos.id AND e.content_hash=photos.content_hash)''' if ready_only else ''
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                f'SELECT * FROM photos WHERE source_id=? AND active=1 {ready} ORDER BY relative_path LIMIT ? OFFSET ?',
                (self.config.source_id, limit, offset))]

    def photo(self, photo_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM photos WHERE id=? AND source_id=? AND active=1',
                             (photo_id, self.config.source_id)).fetchone()
            return dict(row) if row else None

    def clusters(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''
                SELECT c.id,c.label,c.representative_id,c.model_key,c.threshold,c.algorithm,
                       COUNT(*) AS size FROM clusters c
                JOIN cluster_members m ON m.cluster_id=c.id
                JOIN photos p ON p.id=m.photo_id AND p.active=1
                JOIN embeddings e ON e.photo_id=p.id AND e.model_key=c.model_key
                    AND e.content_hash=p.content_hash
                WHERE c.source_id=? GROUP BY c.id ORDER BY size DESC,c.id
            ''', (self.config.source_id,))]

    def stats(self):
        with self.connect() as db:
            photos = db.execute('SELECT COUNT(*) FROM photos WHERE source_id=? AND active=1',
                                (self.config.source_id,)).fetchone()[0]
            embeddings = db.execute('''SELECT COUNT(*) FROM embeddings e JOIN photos p ON p.id=e.photo_id
                WHERE p.source_id=? AND p.active=1 AND e.model_key=? AND e.content_hash=p.content_hash''',
                (self.config.source_id, self.config.model_key)).fetchone()[0]
            ready = db.execute('''SELECT COUNT(DISTINCT p.id) FROM photos p
                JOIN cluster_members m ON m.photo_id=p.id JOIN clusters c ON c.id=m.cluster_id
                JOIN embeddings e ON e.photo_id=p.id AND e.model_key=c.model_key AND e.content_hash=p.content_hash
                WHERE p.source_id=? AND p.active=1''', (self.config.source_id,)).fetchone()[0]
            runs = [dict(r) for r in db.execute('SELECT * FROM runs ORDER BY started_at DESC LIMIT 10')]
            for run in runs:
                run['summary'] = json.loads(run['summary'])
            errors = [dict(r) for r in db.execute('SELECT * FROM errors ORDER BY id DESC LIMIT 20')]
        return dict(photos=photos, embeddings=embeddings, ready=ready, clusters=len(self.clusters()),
                    model=self.config.model_key, runs=runs, recent_errors=errors)

    def error(self, run_id, relative_path, stage, error):
        with self.connect() as db:
            db.execute('INSERT INTO errors(run_id,relative_path,stage,message,created_at) VALUES(?,?,?,?,?)',
                       (run_id, relative_path, stage, str(error)[:2000], now()))
