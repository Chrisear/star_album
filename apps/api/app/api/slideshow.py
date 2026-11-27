"""Curated looping slideshow state.

State lives beside the growth database (writable NAS state mount); the read-only
photo library is never modified. Music is never uploaded through the API: the
user places licensed audio files in state/slideshow/music/ and this module only
lists/serves known extensions from inside that directory.
"""
import json
import os
from pathlib import Path
import tempfile
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.archive import PHOTO_ID, catalog_present, media_columns, photo, read_catalog
from app.core.config import settings

router = APIRouter(prefix="/archive/slideshow", tags=["slideshow"])

CONFIG_NAME = "config.json"
MUSIC_DIR = "music"
MUSIC_EXTENSIONS = {".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac", ".opus"}
AUDIO_MEDIA = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
               ".ogg": "audio/ogg", ".wav": "audio/wav", ".flac": "audio/flac", ".opus": "audio/opus"}


class SlideshowInput(BaseModel):
    photoIds: list[str] = Field(default_factory=list, max_length=500)
    intervalSeconds: int = Field(default=6, ge=1, le=120)
    kenBurns: bool = True
    musicEnabled: bool = False
    musicUrl: str | None = None
    introTitle: str = Field(default="周岁快乐", max_length=120)
    introSubtitle: str = Field(default="", max_length=200)
    outroTitle: str = Field(default="周岁快乐", max_length=120)
    outroSubtitle: str = Field(default="", max_length=200)
    showIntro: bool = True
    showOutro: bool = True
    muted: bool = True
    revision: int = Field(default=0, ge=0)


def _dir() -> Path:
    return settings.slideshow_dir


def _config_path() -> Path:
    return _dir() / CONFIG_NAME


def _music_dir() -> Path:
    return _dir() / MUSIC_DIR


def _default_config() -> dict:
    return {
        "photoIds": [], "intervalSeconds": 6, "kenBurns": True,
        "musicEnabled": False, "musicUrl": None,
        "introTitle": "周岁快乐", "introSubtitle": "",
        "outroTitle": "周岁快乐", "outroSubtitle": "",
        "showIntro": True, "showOutro": True, "muted": True, "revision": 0,
    }


def _read_config() -> dict:
    path = _config_path()
    if not path.is_file():
        return _default_config()
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _default_config()
    default = _default_config()
    if not isinstance(value, dict):
        return default
    clean = dict(default)
    for key, expected in default.items():
        if key in value and type(value[key]) is type(expected):
            clean[key] = value[key]
    if isinstance(value.get("musicUrl"), str):
        clean["musicUrl"] = value["musicUrl"]
    clean["photoIds"] = [item for item in clean["photoIds"]
                          if isinstance(item, str) and PHOTO_ID.fullmatch(item)][:500]
    return clean


def _write_config(config: dict) -> None:
    folder = _dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = _config_path()
    fd, temp = tempfile.mkstemp(prefix="slideshow-", suffix=".tmp", dir=str(folder))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _library_items():
    """Return id->photo dicts from the current library; never reads originals."""
    if not catalog_present():
        return {}
    try:
        with read_catalog() as database:
            rows = database.execute(
                f"SELECT id, title, taken_at{media_columns(database)} FROM photos ORDER BY taken_at DESC, id"
            ).fetchall()
    except Exception:
        return {}
    return {row["id"]: photo(row) for row in rows}


def _music_files() -> list[dict]:
    folder = _music_dir()
    if not folder.is_dir():
        return []
    result = []
    for path in sorted(folder.iterdir(), key=lambda item: item.name):
        if not path.is_file() or path.suffix.lower() not in MUSIC_EXTENSIONS or path.name.startswith("."):
            continue
        resolved = path.resolve()
        if resolved.parent != folder.resolve():
            continue
        result.append({"name": path.name,
                       "url": f"{settings.api_prefix}/archive/slideshow/music/{path.name}"})
    return result


def _public_config(config: dict, music: list[dict]) -> dict:
    allowed_music = {item["url"] for item in music}
    clean = dict(config)
    if clean.get("musicUrl") not in allowed_music:
        clean["musicUrl"] = music[0]["url"] if music else None
        if not music:
            clean["musicEnabled"] = False
    return clean


@router.get("/catalog")
def catalog():
    """All photos available for curation (read-only, no originals)."""
    items = _library_items()
    return {"photos": list(items.values())}


@router.get("")
def get_slideshow():
    config = _read_config()
    items = _library_items()
    resolved = [items[identifier] for identifier in config["photoIds"] if identifier in items]
    music = _music_files()
    return {"config": _public_config(config, music), "items": resolved,
            "availableMusic": music, "libraryAvailable": bool(items)}


@router.put("")
def save_slideshow(input: SlideshowInput):
    current = _read_config()
    if input.revision != current["revision"]:
        raise HTTPException(409, "Slideshow was changed elsewhere; reload before saving")
    identifiers: list[str] = []
    seen: set[str] = set()
    for identifier in input.photoIds:
        if not PHOTO_ID.fullmatch(identifier) or identifier in seen:
            continue
        seen.add(identifier)
        identifiers.append(identifier)
    updated = {
        "photoIds": identifiers,
        "intervalSeconds": input.intervalSeconds,
        "kenBurns": input.kenBurns,
        "musicEnabled": input.musicEnabled,
        "musicUrl": input.musicUrl,
        "introTitle": input.introTitle,
        "introSubtitle": input.introSubtitle,
        "outroTitle": input.outroTitle,
        "outroSubtitle": input.outroSubtitle,
        "showIntro": input.showIntro,
        "showOutro": input.showOutro,
        "muted": input.muted,
        "revision": current["revision"] + 1,
    }
    _write_config(updated)
    return {"revision": updated["revision"]}


@router.get("/music/{name}")
def serve_music(name: str):
    if not name or name.startswith(".") or Path(name).name != name or Path(name).suffix.lower() not in MUSIC_EXTENSIONS:
        raise HTTPException(404, "Audio unavailable")
    folder = _music_dir()
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        raise HTTPException(404, "Audio unavailable")
    return FileResponse(path, media_type=AUDIO_MEDIA.get(path.suffix.lower(), "application/octet-stream"),
                        headers={"Accept-Ranges": "bytes", "Cache-Control": "private, no-cache"})
