import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.heif'}
VIDEO_EXTENSIONS = {'.mov', '.mp4', '.avi', '.mkv', '.m4v'}
IGNORED_DIRECTORIES = {'@eadir', '#recycle', '$recycle.bin', '.snapshot', '.git', '@recycle'}


def walk_source(root):
    """Raise on inaccessible subdirectories; never follow directory links."""
    def onerror(error):
        raise error
    for directory, dirs, files in os.walk(root, onerror=onerror, followlinks=False):
        allowed = []
        for name in sorted(dirs):
            child = Path(directory) / name
            if name.lower() in IGNORED_DIRECTORIES or name.startswith('.') or child.is_symlink():
                continue
            # st_reparse_tag catches Windows junctions even on Python 3.10.
            if getattr(child.lstat(), 'st_reparse_tag', 0):
                continue
            allowed.append(name)
        dirs[:] = allowed
        for name in sorted(files):
            path = Path(directory) / name
            if not path.is_symlink():
                yield path


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def photo_id(source_id, relative_path):
    return hashlib.sha256((source_id + '\0' + relative_path).encode('utf-8')).hexdigest()[:32]


def _date(exif, modified):
    # Nested EXIF IFD contains DateTimeOriginal for many cameras.
    nested = exif.get_ifd(34665) if exif.get(34665) else {}
    value = nested.get(36867) or exif.get(36867) or exif.get(306)
    if value:
        try:
            date = datetime.strptime(str(value).strip('\x00'), '%Y:%m:%d %H:%M:%S')
            return date.isoformat(), 'exif'
        except ValueError:
            pass
    return datetime.fromtimestamp(modified, timezone.utc).isoformat(), 'file_mtime'


def _jpeg(image, destination, size):
    destination.parent.mkdir(parents=True, exist_ok=True)
    thumb = image.copy()
    thumb.thumbnail((size, size), Image.Resampling.LANCZOS)
    if thumb.mode in ('RGBA', 'LA') or 'transparency' in thumb.info:
        rgba = thumb.convert('RGBA')
        background = Image.new('RGB', rgba.size, 'white')
        background.paste(rgba, mask=rgba.getchannel('A'))
        thumb.close()
        rgba.close()
        thumb = background
    elif thumb.mode != 'RGB':
        rgb = thumb.convert('RGB')
        thumb.close()
        thumb = rgb
    temporary = destination.with_name(destination.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        # Do not copy EXIF/GPS into browser-facing derivatives.
        thumb.save(temporary, format='JPEG', quality=85, optimize=True)
        os.replace(temporary, destination)
    finally:
        thumb.close()
        temporary.unlink(missing_ok=True)


def prepare(path, config, identifier, content_hash):
    with Image.open(path) as original:
        taken_at, date_source = _date(original.getexif(), path.stat().st_mtime)
        oriented = ImageOps.exif_transpose(original)
        try:
            width, height = oriented.size
            stem = f'{identifier}-{content_hash[:16]}-{config.image_recipe}'
            thumbnail = f'thumbnails/{stem}.jpg'
            preview = f'previews/{stem}.jpg'
            _jpeg(oriented, config.data_dir / thumbnail, config.thumbnail_size)
            _jpeg(oriented, config.data_dir / preview, config.preview_size)
        finally:
            oriented.close()
    return dict(width=width, height=height, taken_at=taken_at, date_source=date_source,
                thumbnail_path=thumbnail, preview_path=preview)
