from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from app.core.config import settings
from app.schemas.photo import SceneFeed, SceneEntity, RelatedEntity
from app.services.demo_catalog import demo_photos, demo_related
from app.api.archive import catalog_present, groups, is_legacy, photo, read_catalog

router = APIRouter()


def catalog_enabled():
    return settings.library_config_path is not None or catalog_present()


def catalog_entities(database):
    result = []
    for row in database.execute("SELECT id,title,taken_at FROM photos ORDER BY taken_at DESC,id LIMIT 1000"):
        metadata = {}
        if is_legacy(database):
            metadata["clusterIds"] = [item[0] for item in database.execute(
                "SELECT theme FROM theme_members WHERE id=? ORDER BY theme", (row["id"],))]
        result.append(SceneEntity(**photo(row), metadata=metadata))
    return result


@router.get('/health')
def health():
    return {"ok": True, "uiLock": settings.ui_lock_version}


@router.get('/scene', response_model=SceneFeed)
def scene():
    if not catalog_enabled():
        return SceneFeed(entities=demo_photos(), generatedAt=datetime.now(timezone.utc).isoformat(), source='demo')
    with read_catalog() as database:
        info = database.execute("SELECT generated_at FROM info").fetchone()
        return SceneFeed(entities=catalog_entities(database), generatedAt=info[0],
                         source='library' if is_legacy(database) else 'archive')


@router.get('/photos', response_model=list[SceneEntity])
def photos():
    if not catalog_enabled():
        return demo_photos()
    with read_catalog() as database:
        return catalog_entities(database)


@router.get('/photos/{photo_id}/related', response_model=list[RelatedEntity])
def related(photo_id: str):
    if not catalog_enabled():
        if not any(p.id == photo_id for p in demo_photos()):
            raise HTTPException(404, 'photo not found')
        return demo_related(photo_id)
    with read_catalog() as database:
        if not database.execute("SELECT 1 FROM photos WHERE id=?", (photo_id,)).fetchone():
            raise HTTPException(404, 'photo not found')
        if not is_legacy(database):
            return []
        rows = database.execute("""
            SELECT p.id,p.title,p.taken_at,max(m.score) AS score FROM photos p
            JOIN main.cluster_members m ON m.photo_id=p.id
            JOIN theme_members valid ON valid.id=p.id AND valid.theme=m.cluster_id
            WHERE p.id != ? AND m.cluster_id IN (SELECT theme FROM theme_members WHERE id=?)
            GROUP BY p.id ORDER BY score DESC,p.id LIMIT 32
        """, (photo_id, photo_id)).fetchall()
        return [RelatedEntity(entity=SceneEntity(**photo(row)), score=max(0, min(1, row['score'])),
                              relationType='cluster') for row in rows]


@router.get('/timeline')
def timeline():
    if catalog_enabled():
        return [{"key": group['id'], "label": group['label'], "count": group['count']}
                for group in groups('timeline')['groups']]
    return [{"key": "2026-01", "label": "2026年1月", "count": 5},
            {"key": "2026-02", "label": "2026年2月", "count": 4},
            {"key": "2026-03", "label": "2026年3月", "count": 6}]


@router.get('/clusters')
def clusters():
    if catalog_enabled():
        return [{"id": group['id'], "label": group['label'], "size": group['count']}
                for group in groups('themes')['groups']]
    return [{"id": "cluster-demo-1", "label": "演示聚类 A", "size": 8},
            {"id": "cluster-demo-2", "label": "演示聚类 B", "size": 6}]
