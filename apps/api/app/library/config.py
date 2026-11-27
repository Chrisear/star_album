import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

def _project_root(module_path):
    module_path = Path(module_path).resolve()
    # Source checkout: <project>/apps/api/app/library/config.py.
    # Container: /app/app/library/config.py; no fixed ancestor index exists.
    for parent in module_path.parents:
        if (parent / 'apps/api/app/library/config.py').is_file():
            return parent
    return module_path.parent.parent.parent


PROJECT_ROOT = _project_root(__file__)


@dataclass(frozen=True)
class LibraryConfig:
    source_id: str
    source_root: Path
    data_dir: Path
    model_name: str = 'sentence-transformers/clip-ViT-B-32'
    model_revision: str = '61c3f1c0c7fbd01c285c063696513d859cad52eb'
    similarity_threshold: float = 0.85
    batch_size: int = 8
    cpu_threads: int = 8
    thumbnail_size: int = 480
    preview_size: int = 1600
    offline: bool = False
    model_download_endpoint: str = 'https://huggingface.co'
    allow_empty_source: bool = False
    embedding_recipe: str = ''

    @property
    def model_key(self):
        recipe = f'{self.embedding_recipe}:p{self.preview_size}' if self.embedding_recipe else f'rgb-preview-v1:{self.preview_size}'
        return f'{self.model_name}@{self.model_revision}|{recipe}'

    @property
    def image_recipe(self):
        return f'v1-t{self.thumbnail_size}-p{self.preview_size}'

    @property
    def database(self):
        return self.data_dir / 'library.sqlite3'


def _resolve_config_path(value, config_dir):
    """Resolve config paths without requiring an offline network share to exist.

    Path.resolve() calls Windows GetFinalPathNameByHandle for UNC paths and raises
    FileNotFoundError when the NAS is offline. The API only needs cached derivative
    images, so an unavailable source_root must not prevent startup.
    """
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = config_dir / path
    try:
        return path.resolve()
    except OSError:
        # os.path.abspath normalizes without touching the filesystem/network.
        return Path(os.path.abspath(path))


def load_config(path=None):
    path = Path(path or os.environ.get('PHOTO_LIBRARY_CONFIG') or os.environ.get('LIBRARY_CONFIG')
                or os.environ.get('CORE_ENGINE_LIBRARY_CONFIG') or PROJECT_ROOT / 'library.config.json').expanduser().resolve()
    raw = json.loads(path.read_text(encoding='utf-8-sig'))
    for name in ('source_root', 'data_dir'):
        raw[name] = _resolve_config_path(raw[name], path.parent)
    config = LibraryConfig(**raw)
    if not isinstance(config.model_revision, str) or not re.fullmatch(r'[0-9a-f]{40}', config.model_revision):
        raise ValueError('model_revision must be an immutable 40-character commit SHA, not main/a tag')
    if not isinstance(config.model_name, str) or not re.fullmatch(r'[\w.-]+/[\w.-]+', config.model_name):
        raise ValueError('model_name must be a Hugging Face repository id (owner/name)')
    if not isinstance(config.embedding_recipe, str) or len(config.embedding_recipe) > 160:
        raise ValueError('embedding_recipe must be a string of at most 160 characters')
    if not isinstance(config.offline, bool) or not isinstance(config.allow_empty_source, bool):
        raise ValueError('offline and allow_empty_source must be JSON booleans')
    for name in ('batch_size', 'cpu_threads', 'thumbnail_size', 'preview_size'):
        if type(getattr(config, name)) is not int:
            raise ValueError(f'{name} must be a JSON integer')
    if type(config.similarity_threshold) not in (int, float):
        raise ValueError('similarity_threshold must be a JSON number')
    if not isinstance(config.source_id, str) or not config.source_id.strip() or not 0 < config.similarity_threshold <= 1:
        raise ValueError('source_id is required and similarity_threshold must be in (0, 1]')
    if not 1 <= config.batch_size <= 128 or not 1 <= config.cpu_threads <= 64:
        raise ValueError('batch_size must be 1..128; cpu_threads must be 1..64')
    if not 64 <= config.thumbnail_size <= config.preview_size <= 8192:
        raise ValueError('image sizes must satisfy 64 <= thumbnail_size <= preview_size <= 8192')
    if config.data_dir == config.source_root or config.source_root in config.data_dir.parents:
        raise ValueError('data_dir must be outside the read-only source_root')
    return config
