import hashlib
import json
import logging
import re
import uuid
from contextlib import contextmanager

import numpy as np

from app.library.images import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, digest, photo_id, prepare, walk_source
from app.library.store import Store, now, writer_lock

LOG = logging.getLogger(__name__)

_IPHONE_EXPORT = re.compile(r'^[0-9A-Fa-f-]{20,}_L0_\d+_[0-9.]+_o_(?P<inner>.+)$')


def friendly_title(path, taken_at=None):
    """Readable title from an exported filename plus capture date.

    Phone exports look like 'F9EE...-..._L0_001_1772615591.0_o_IMG_5336', which is
    unreadable in the album. Keep the meaningful tail (IMG_5336) and prefix the
    capture date. Never invents content beyond what the file provides.
    """
    stem = path.stem
    match = _IPHONE_EXPORT.match(stem)
    short = match.group('inner') if match else stem
    # Fall back to the last meaningful segment for other exporter patterns.
    if not match and '_' in short and len(short) > 24:
        tail = short.rsplit('_', 1)[-1]
        if tail and len(tail) <= 24:
            short = tail
    stamp = ''
    if taken_at:
        try:
            stamp = taken_at[:10].replace('-', '年', 1).replace('-', '月', 1) + '日'
        except (TypeError, IndexError):
            stamp = ''
    if stamp and short:
        return f'{stamp} · {short}'
    return short or stem


class Pipeline:
    def __init__(self, config):
        self.config = config
        self.store = Store(config)

    @contextmanager
    def _run(self, stage):
        # OS-backed lock is released on crash and works on Windows/Linux.
        with writer_lock(self.config):
            run_id = uuid.uuid4().hex
            with self.store.connect() as db:
                # A killed process cannot finish its last status record.
                db.execute("UPDATE runs SET status='interrupted',finished_at=? WHERE status='running'", (now(),))
                db.execute('INSERT INTO runs(id,stage,status,started_at) VALUES(?,?,?,?)',
                           (run_id, stage, 'running', now()))
            summary = {'errors': 0}
            try:
                yield run_id, summary
            except BaseException as error:
                summary['fatal'] = str(error)
                with self.store.connect() as db:
                    db.execute('UPDATE runs SET status=?,finished_at=?,summary=? WHERE id=?',
                               ('interrupted' if isinstance(error, KeyboardInterrupt) else 'failed',
                                now(), json.dumps(summary), run_id))
                raise
            else:
                status = 'partial' if summary['errors'] else 'complete'
                with self.store.connect() as db:
                    db.execute('UPDATE runs SET status=?,finished_at=?,summary=? WHERE id=?',
                               (status, now(), json.dumps(summary), run_id))

    def index(self, limit=None):
        with self._run('index') as (run_id, result):
            root = self.config.source_root
            if not root.is_dir():
                raise OSError(f'Photo source unavailable: {root}. No existing photos were removed.')
            result.update(indexed=0, unchanged=0, videos_skipped=0, other_skipped=0,
                          discovered=0, missing=0, limited=limit is not None)
            for path in walk_source(root):
                suffix = path.suffix.lower()
                if suffix not in IMAGE_EXTENSIONS:
                    result['videos_skipped' if suffix in VIDEO_EXTENSIONS else 'other_skipped'] += 1
                    continue
                if limit is not None and result['discovered'] >= limit:
                    break
                result['discovered'] += 1
                relative = path.relative_to(root).as_posix()
                identifier = photo_id(self.config.source_id, relative)
                try:
                    # Reject symbolic links/junctions that resolve outside the source.
                    path.resolve().relative_to(root.resolve())
                    before = path.stat()
                    with self.store.connect() as db:
                        old = db.execute('SELECT * FROM photos WHERE id=?', (identifier,)).fetchone()
                    if (old and old['size'] == before.st_size and old['mtime_ns'] == before.st_mtime_ns
                            and old['thumbnail_path'].endswith(f'-{self.config.image_recipe}.jpg')
                            and (self.config.data_dir / old['thumbnail_path']).is_file()
                            and (self.config.data_dir / old['preview_path']).is_file()):
                        with self.store.connect() as db:
                            db.execute('UPDATE photos SET last_seen_run=?,active=1 WHERE id=?', (run_id, identifier))
                        result['unchanged'] += 1
                        continue
                    content_hash = digest(path)
                    details = prepare(path, self.config, identifier, content_hash)
                    after = path.stat()
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise OSError('Photo changed during reading; retry on next run')
                    record = dict(id=identifier, source_id=self.config.source_id, relative_path=relative,
                                  title=friendly_title(path, details.get('taken_at')),
                                  size=before.st_size, mtime_ns=before.st_mtime_ns,
                                  content_hash=content_hash, active=1, last_seen_run=run_id,
                                  indexed_at=now(), **details)
                    with self.store.connect() as db:
                        columns = ','.join(record)
                        updates = ','.join(f'{key}=excluded.{key}' for key in record if key != 'id')
                        placeholders = ','.join('?' for _ in record)
                        db.execute(f'INSERT INTO photos({columns}) VALUES({placeholders}) '
                                   f'ON CONFLICT(id) DO UPDATE SET {updates}', tuple(record.values()))
                        if old and old['content_hash'] != content_hash:
                            # Every score in such a group refers to the old representative content.
                            db.execute('DELETE FROM clusters WHERE representative_id=? AND source_id=?',
                                       (identifier, self.config.source_id))
                            db.execute('DELETE FROM embeddings WHERE photo_id=?', (identifier,))
                            db.execute('DELETE FROM cluster_members WHERE photo_id=?', (identifier,))
                    result['indexed'] += 1
                    LOG.info('Indexed %d: %s', result['indexed'], relative)
                except (OSError, ValueError, SyntaxError, ImageError) as error:
                    self.store.error(run_id, relative, 'index', error)
                    with self.store.connect() as db:
                        # Preserve the last successfully prepared version on SMB/read failure.
                        db.execute('UPDATE photos SET last_seen_run=? WHERE id=?', (run_id, identifier))
                    result['errors'] += 1
                    LOG.warning('Skipped unreadable photo: %s (%s)', relative, error)
            # Video / Live Photo derivatives run before removal reconciliation so
            # cover frames created here keep this run_id and are not deactivated.
            result['media'] = None
            try:
                from app.library.media_index import index_media
                result['media'] = index_media(self.config, self.store, run_id)
            except ImportError:
                pass  # video tooling module absent in a trimmed deployment
            # Never reconcile removals after a limited/incomplete/erroring scan.
            if limit is None and not result['errors']:
                if (result['discovered'] == 0 and not self.config.allow_empty_source
                        and self.store.stats()['photos']):
                    raise OSError('Existing photo source unexpectedly empty; keeping cached library. '
                                  'Check the mount, or explicitly set allow_empty_source=true.')
                with self.store.connect() as db:
                    result['missing'] = db.execute('UPDATE photos SET active=0 WHERE source_id=? '
                                                  'AND last_seen_run<>? AND active=1',
                                                  (self.config.source_id, run_id)).rowcount
                    db.execute('''DELETE FROM clusters WHERE source_id=? AND representative_id IN
                        (SELECT id FROM photos WHERE source_id=? AND active=0)''',
                        (self.config.source_id, self.config.source_id))
            return result

    def embed(self, encoder=None):
        from app.library.encoder import ClipEncoder
        encoder = encoder or ClipEncoder(self.config)
        with self._run('embed') as (run_id, result):
            with self.store.connect() as db:
                pending = [dict(r) for r in db.execute('''
                    SELECT p.* FROM photos p LEFT JOIN embeddings e ON e.photo_id=p.id
                        AND e.model_key=? AND e.content_hash=p.content_hash
                    WHERE p.source_id=? AND p.active=1 AND e.photo_id IS NULL ORDER BY p.id
                ''', (encoder.model_key, self.config.source_id))]
            result.update(embedded=0, pending=len(pending), model=encoder.model_key)
            for start in range(0, len(pending), self.config.batch_size):
                batch = pending[start:start + self.config.batch_size]
                # Model loading failures are fatal, not silently converted into fake embeddings.
                vectors = np.asarray(encoder.encode([self.config.data_dir / r['preview_path'] for r in batch]),
                                     dtype=np.float32)
                if vectors.ndim != 2 or vectors.shape[0] != len(batch) or not np.isfinite(vectors).all():
                    raise ValueError('Encoder returned invalid vectors')
                norms = np.linalg.norm(vectors, axis=1, keepdims=True)
                if np.any(norms <= 0):
                    raise ValueError('Encoder returned zero vector')
                vectors = vectors / norms
                with self.store.connect() as db:
                    for row, vector in zip(batch, vectors):
                        db.execute('''INSERT OR REPLACE INTO embeddings
                            (photo_id,model_key,content_hash,dimension,vector,created_at) VALUES(?,?,?,?,?,?)''',
                            (row['id'], encoder.model_key, row['content_hash'], vector.size,
                             vector.astype('<f4').tobytes(), now()))
                result['embedded'] += len(batch)
                LOG.info('Embedded %d/%d', result['embedded'], len(pending))
            return result

    def cluster(self, model_key=None):
        """Deterministic leader clustering; no quadratic all-photo distance matrix.

        A group uses its first photo as a fixed semantic representative. Each
        member must meet the cosine threshold against that representative.
        Singletons are preserved. This is not face/person identification.
        """
        model_key = model_key or self.config.model_key
        with self._run('cluster') as (run_id, result):
            groups, representatives, assignments = [], [], []
            with self.store.connect() as db:
                cursor = db.execute('''SELECT p.id,e.vector,e.dimension FROM photos p
                    JOIN embeddings e ON e.photo_id=p.id AND e.content_hash=p.content_hash
                    WHERE p.source_id=? AND p.active=1 AND e.model_key=? ORDER BY p.id''',
                    (self.config.source_id, model_key))
                for row in cursor:
                    vector = np.frombuffer(row['vector'], dtype='<f4')
                    if vector.size != row['dimension'] or not np.isfinite(vector).all():
                        raise ValueError('Stored embedding invalid; rerun embeddings')
                    best, score = -1, -1.0
                    # Chunk representatives to bound temporary working memory.
                    for start in range(0, len(representatives), 1024):
                        scores = np.asarray(representatives[start:start + 1024]) @ vector
                        local = int(scores.argmax())
                        if float(scores[local]) > score:
                            best, score = start + local, float(scores[local])
                    if best < 0 or score < self.config.similarity_threshold:
                        key = f'{self.config.source_id}|{model_key}|{self.config.similarity_threshold}|{row["id"]}'
                        cluster_id = hashlib.sha256(key.encode()).hexdigest()[:32]
                        groups.append((cluster_id, row['id']))
                        representatives.append(vector.copy())
                        best, score = len(groups) - 1, 1.0
                    assignments.append((groups[best][0], row['id'], min(1., max(0., score))))
                # Publish the complete new cluster set atomically.
                db.execute('DELETE FROM clusters WHERE source_id=?', (self.config.source_id,))
                for number, (cluster_id, representative) in enumerate(groups, 1):
                    db.execute('INSERT INTO clusters VALUES(?,?,?,?,?,?,?,?)',
                               (cluster_id, self.config.source_id, f'视觉分组 {number:03d}', representative,
                                model_key, self.config.similarity_threshold, 'cosine-leader-v1', now()))
                db.executemany('INSERT INTO cluster_members VALUES(?,?,?)', assignments)
            result.update(clusters=len(groups), photos=len(assignments), model=model_key,
                          similarity_threshold=self.config.similarity_threshold)
            return result


# Pillow's decompression-bomb limit is deliberately kept enabled.
from PIL.Image import DecompressionBombError as ImageError
