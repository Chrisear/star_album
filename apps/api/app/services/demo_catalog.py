from datetime import datetime, timezone, timedelta
from app.schemas.photo import SceneEntity, RelatedEntity

def demo_photos() -> list[SceneEntity]:
    base = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    return [SceneEntity(
        id=f"demo-{i}", title=f"示例照片 {i:02d}",
        thumbnailUrl=f"/demo/photo-{(i-1)%8+1}.svg", previewUrl=f"/demo/photo-{(i-1)%8+1}.svg",
        takenAt=(base + timedelta(days=i*7)).isoformat(), metadata={"demo": True}
    ) for i in range(1,21)]

def demo_related(photo_id: str) -> list[RelatedEntity]:
    photos = demo_photos()
    try: idx = next(i for i,p in enumerate(photos) if p.id == photo_id)
    except StopIteration: return []
    out=[]
    for offset, score in [(1,.93),(3,.87),(5,.81),(7,.76)]:
        target=photos[(idx+offset)%len(photos)]
        out.append(RelatedEntity(entity=target, score=score, relationType="visual"))
    return out
