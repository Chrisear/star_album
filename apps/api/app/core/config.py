from dataclasses import dataclass
from os import environ
from pathlib import Path

@dataclass(frozen=True)
class Settings:
    app_name: str = "Core Engine API"
    api_prefix: str = "/api/v1"
    database_path: Path = Path("./data/core_engine.db")
    archive_dir: Path = Path(environ.get("ALBUM_ARCHIVE_DIR", "./archive"))
    growth_database_path: Path = Path(environ.get("ALBUM_GROWTH_DB", "./data/growth.sqlite3"))
    library_config_path: Path | None = (
        Path(environ.get("PHOTO_LIBRARY_CONFIG") or environ.get("LIBRARY_CONFIG") or environ.get("CORE_ENGINE_LIBRARY_CONFIG"))
        if (environ.get("PHOTO_LIBRARY_CONFIG") or environ.get("LIBRARY_CONFIG") or environ.get("CORE_ENGINE_LIBRARY_CONFIG")) else None
    )
    ui_lock_version: str = "V0.13"

    @property
    def state_dir(self) -> Path:
        """Writable state root: sibling of the growth database (NAS mounts ./state)."""
        return self.growth_database_path.resolve().parent

    @property
    def slideshow_dir(self) -> Path:
        """Per-feature state: config JSON plus optional user-provided music."""
        return self.state_dir / "slideshow"

settings = Settings()
