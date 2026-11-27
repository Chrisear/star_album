"""Schema shared by workstation indexes and the local demonstration album."""

from time import sleep

CATALOG = "album.sqlite3"


def create_catalog_schema(catalog):
    catalog.executescript("""
        CREATE TABLE photos (id TEXT PRIMARY KEY, title TEXT NOT NULL, taken_at TEXT,
            month TEXT NOT NULL, place INTEGER NOT NULL, theme INTEGER NOT NULL, media_key TEXT NOT NULL);
        CREATE TABLE places (id INTEGER PRIMARY KEY, label TEXT NOT NULL, latitude REAL, longitude REAL);
        CREATE TABLE info (generated_at TEXT NOT NULL, model TEXT NOT NULL, is_demo INTEGER NOT NULL, event_rebuild_id TEXT);
        CREATE TABLE event_drafts (id TEXT PRIMARY KEY, date TEXT NOT NULL, place_label TEXT);
        CREATE TABLE event_draft_photos (event_id TEXT NOT NULL, photo_id TEXT NOT NULL UNIQUE, position INTEGER NOT NULL,
            title TEXT NOT NULL, taken_at TEXT NOT NULL,
            PRIMARY KEY(event_id, position));
        CREATE INDEX photo_month ON photos(month, taken_at DESC, id);
        CREATE INDEX photo_place ON photos(place, taken_at DESC, id);
        CREATE INDEX photo_theme ON photos(theme, taken_at DESC, id);
    """)


def publish_catalog(database, target):
    # Windows readers can briefly hold the previous SQLite file open.
    for attempt in range(10):
        try:
            database.replace(target)
            return
        except PermissionError:
            if attempt == 9:
                raise
            sleep(.2)
