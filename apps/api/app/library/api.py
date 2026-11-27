from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.library.store import LibraryReader


def entity(photo):
    return dict(id=photo['id'], kind='photo', title=photo['title'], takenAt=photo['taken_at'],
                thumbnailUrl=f'/api/v1/media/{photo["id"]}/thumbnail',
                previewUrl=f'/api/v1/media/{photo["id"]}/preview',
                metadata=dict(width=photo['width'], height=photo['height'],
                              dateSource=photo['date_source'], source='local-library'))


def create_library_router(config):
    router = APIRouter()
    store = LibraryReader(config)

    @router.get('/scene')
    def scene(limit: int = Query(200, ge=1, le=1000)):
        return dict(entities=[entity(row) for row in store.photos(limit, ready_only=True)],
                    generatedAt=datetime.now(timezone.utc).isoformat(), source='cache')

    @router.get('/photos')
    def photos(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
               cluster_id: str | None = None):
        if cluster_id is None:
            rows = store.photos(limit, offset, ready_only=True)
        else:
            with store.connect() as db:
                rows = db.execute('''SELECT p.* FROM photos p
                    JOIN cluster_members m ON m.photo_id=p.id JOIN clusters c ON c.id=m.cluster_id
                    JOIN embeddings e ON e.photo_id=p.id AND e.model_key=c.model_key
                        AND e.content_hash=p.content_hash
                    WHERE p.active=1 AND p.source_id=? AND m.cluster_id=?
                    ORDER BY m.score DESC,p.id LIMIT ? OFFSET ?''',
                    (config.source_id, cluster_id, limit, offset)).fetchall()
        return [entity(row) for row in rows]

    @router.get('/photos/{identifier}/related')
    def related(identifier: str, limit: int = Query(12, ge=1, le=100)):
        if not store.photo(identifier):
            raise HTTPException(404, 'Photo not found')
        with store.connect() as db:
            # Report cluster membership scores, never invented pairwise AI similarity.
            rows = db.execute('''SELECT p.*,m.score FROM cluster_members current
                JOIN cluster_members m ON m.cluster_id=current.cluster_id
                JOIN clusters c ON c.id=m.cluster_id
                JOIN photos p ON p.id=m.photo_id
                JOIN embeddings e ON e.photo_id=p.id AND e.model_key=c.model_key AND e.content_hash=p.content_hash
                WHERE current.photo_id=? AND p.id<>? AND p.active=1 AND p.source_id=?
                ORDER BY m.score DESC,p.id LIMIT ?''',
                (identifier, identifier, config.source_id, limit)).fetchall()
        return [dict(entity=entity(row), score=row['score'], relationType='cluster') for row in rows]

    @router.get('/clusters')
    def clusters():
        result = []
        for cluster in store.clusters():
            photo = store.photo(cluster['representative_id'])
            result.append(dict(id=cluster['id'], label=cluster['label'], size=cluster['size'],
                               cover=entity(photo) if photo else None, kind='visual-semantic',
                               model=cluster['model_key'], threshold=cluster['threshold']))
        return result

    @router.get('/timeline')
    def timeline():
        with store.connect() as db:
            rows = db.execute('''SELECT substr(taken_at,1,7) AS key,COUNT(*) AS count
                FROM photos WHERE active=1 AND source_id=? AND taken_at IS NOT NULL
                GROUP BY key ORDER BY key''', (config.source_id,)).fetchall()
        return [dict(key=r['key'], label=r['key'], count=r['count']) for r in rows]

    @router.get('/library/status')
    def status():
        return store.stats()

    @router.get('/media/{identifier}/{variant}')
    def media(identifier: str, variant: str):
        if variant not in ('thumbnail', 'preview'):
            raise HTTPException(404, 'Unknown image variant')
        photo = store.photo(identifier)
        if not photo:
            raise HTTPException(404, 'Photo not found')
        root = config.data_dir.resolve()
        path = (root / photo[f'{variant}_path']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(404, 'Cached image unavailable; rerun index')
        return FileResponse(path, media_type='image/jpeg',
                            headers={'Cache-Control': 'private, max-age=3600'})

    return router
