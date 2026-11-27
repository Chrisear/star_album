import sqlite3
from contextlib import contextmanager
from pathlib import Path
from app.core.config import settings

def init_db() -> None:
    path = settings.database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS photos(
          id TEXT PRIMARY KEY, source_path TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
          taken_at TEXT, thumbnail_path TEXT, preview_path TEXT, content_hash TEXT,
          width INTEGER, height INTEGER, indexed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS photo_relations(
          source_id TEXT NOT NULL, target_id TEXT NOT NULL, score REAL NOT NULL,
          relation_type TEXT NOT NULL, model_version TEXT,
          PRIMARY KEY(source_id,target_id,relation_type)
        );
        CREATE TABLE IF NOT EXISTS clusters(
          id TEXT PRIMARY KEY, label TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cluster_members(
          cluster_id TEXT NOT NULL, photo_id TEXT NOT NULL, score REAL,
          PRIMARY KEY(cluster_id,photo_id)
        );
        """)

@contextmanager
def connect():
    conn = sqlite3.connect(settings.database_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
