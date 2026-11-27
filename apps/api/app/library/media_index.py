"""Index video / Live Photo derivatives into the owned media sidecar.

Runs after the static photo index. Every paired Live Photo MOV reuses its still
photo; every orphan video gets a cover frame that is indexed here as a normal
photo (so it is searchable, mapped and playable like any other). Transcoded MP4s
live under data/media/video and are never the original files.

The main library schema is untouched: only `photo-media.sqlite3` is extra.
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.library.images import digest, photo_id, prepare
from app.library.store import now
from app.library.video import (VideoToolingError, derivative_name, discover_pairs,
                               extract_cover, probe, sha256_file, tool_paths,
                               transcode, video_dir)
from app.services.media_catalog import SIDECAR_NAME, create_media_schema, validate_media_schema


def _open_sidecar(path):
    fresh = not path.exists()
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=DELETE')
    if fresh:
        create_media_schema(db)
    else:
        validate_media_schema(db)
    return db


def _key(path):
    return path.name.split('_L0_')[0] if '_L0_' in path.name else path.stem


def index_media(config, store, run_id):
    """Process every video under source_root.

    `store` is the LibraryStore so cover frames can be indexed through the same
    prepare()/upsert path as ordinary photos. Raises VideoToolingError when
    ffmpeg is missing; per-file failures are counted, never silently skipped.
    """
    root = Path(config.source_root)
    data_dir = Path(config.data_dir)
    if not root.is_dir():
        raise OSError(f'Photo source unavailable: {root}')
    pairs = discover_pairs(root)
    if not pairs['videos']:
        # Photo-only libraries must never require ffmpeg.
        return {'videos': 0, 'paired': 0, 'orphans': 0, 'processed': 0,
                'skipped_existing': 0, 'errors': 0, 'covers': 0, 'bytes': 0, 'messages': []}
    ffmpeg, ffprobe = tool_paths()  # required as soon as a video is present

    result = {'videos': len(pairs['videos']), 'paired': len(pairs['paired']),
              'orphans': len(pairs['orphans']), 'processed': 0, 'skipped_existing': 0,
              'errors': 0, 'covers': 0, 'bytes': 0, 'messages': []}
    targets = video_dir(data_dir)
    targets.mkdir(parents=True, exist_ok=True)
    covers = data_dir / 'media' / 'covers'
    covers.mkdir(parents=True, exist_ok=True)
    still_by_key = {_key(path): path for path in pairs['stills']}

    with _open_sidecar(data_dir / SIDECAR_NAME) as db:
        for video in pairs['videos']:
            try:
                meta = probe(ffprobe, video)
                still = still_by_key.get(_key(video))
                if still is not None:
                    relative = still.relative_to(root).as_posix()
                    identifier = photo_id(config.source_id, relative)
                    content_hash = digest(still)
                    still_source = 'frame'
                else:
                    # Orphan video: its cover frame becomes a first-class photo so
                    # it appears in timeline/place/search like any other image.
                    cover = covers / f'{_key(video)}.jpg'
                    extract_cover(ffmpeg, video, cover, meta['duration_ms'])
                    result['covers'] += 1
                    relative = 'video-cover:' + video.name
                    identifier = photo_id(config.source_id, relative)
                    content_hash = digest(cover)
                    still_source = 'cover'
                    _index_cover(store, config, cover, relative, identifier, content_hash, run_id, video)

                output = targets / derivative_name(identifier)
                existing = db.execute(
                    'SELECT video_file FROM photo_media WHERE source_id=? AND photo_id=?',
                    (config.source_id, identifier)).fetchone()
                if existing and (targets / existing['video_file']).is_file():
                    result['skipped_existing'] += 1
                    continue
                transcode(ffmpeg, video, output, meta['has_audio'], meta['duration_ms'])
                db.execute("""
                    INSERT INTO photo_media (source_id, photo_id, content_hash, kind, still_source,
                        duration_ms, width, height, video_file, video_bytes, video_sha256,
                        original_name, created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(source_id, photo_id) DO UPDATE SET
                        content_hash=excluded.content_hash, kind=excluded.kind,
                        still_source=excluded.still_source, duration_ms=excluded.duration_ms,
                        width=excluded.width, height=excluded.height,
                        video_file=excluded.video_file, video_bytes=excluded.video_bytes,
                        video_sha256=excluded.video_sha256, original_name=excluded.original_name,
                        created_at=excluded.created_at
                """, (config.source_id, identifier, content_hash,
                      'live' if video.suffix.lower() in ('.mov', '.m4v') else 'video',
                      still_source, meta['duration_ms'], meta['width'], meta['height'],
                      output.name, output.stat().st_size, sha256_file(output),
                      video.name, now()))
                db.commit()
                result['processed'] += 1
                result['bytes'] += output.stat().st_size
            except (VideoToolingError, OSError, sqlite3.DatabaseError, ValueError) as error:
                result['errors'] += 1
                result['messages'].append(f'{video.name}: {type(error).__name__}: {error}'[:400])
    return result


def _index_cover(store, config, cover, relative, identifier, content_hash, run_id, video):
    """Insert/refresh a cover frame as a normal photo row (thumbnail + preview)."""
    stat = cover.stat()
    details = prepare(cover, config, identifier, content_hash)
    record = dict(id=identifier, source_id=config.source_id,
                  relative_path=relative,
                  title=video.stem,
                  size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                  content_hash=content_hash, active=1, last_seen_run=run_id,
                  indexed_at=now(), **details)
    with store.connect() as db:
        columns = ','.join(record)
        updates = ','.join(f'{key}=excluded.{key}' for key in record if key != 'id')
        placeholders = ','.join('?' for _ in record)
        db.execute(f'INSERT INTO photos({columns}) VALUES({placeholders}) '
                   f'ON CONFLICT(id) DO UPDATE SET {updates}', tuple(record.values()))
