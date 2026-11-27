from pydantic import BaseModel, Field

class SceneEntity(BaseModel):
    id: str
    kind: str = "photo"
    title: str
    thumbnailUrl: str | None = None
    previewUrl: str | None = None
    takenAt: str | None = None
    metadata: dict = Field(default_factory=dict)

class RelatedEntity(BaseModel):
    entity: SceneEntity
    score: float = Field(ge=0, le=1)
    relationType: str

class SceneFeed(BaseModel):
    entities: list[SceneEntity]
    generatedAt: str
    source: str
