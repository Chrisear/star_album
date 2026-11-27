"""Local-only optional GPS indexing; never mutates the strict v1 main index."""
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, ROUND_FLOOR
from pathlib import Path, PureWindowsPath

from PIL import Image

from app.library.place_names import label_for, load_entries
from app.library.store import open_readonly, validate_schema, writer_lock
from app.services.place_catalog import (
    DEMO_SOURCE_ID, SIDECAR_NAME, PlaceCatalogError, create_place_schema,
    readonly_place_uri, validate_place_schema,
)

_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.heif'}


def _coordinate(value, maximum):
    if isinstance(value, (str, bytes, bool)):
        raise ValueError('Coordinates must be finite numbers')
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('Coordinates must be finite numbers') from error
    if not math.isfinite(result) or not -maximum <= result <= maximum:
        raise ValueError('Coordinate outside valid range')
    return result


def _reference(value, allowed):
    if isinstance(value, bytes):
        value = value.decode('ascii')
    if not isinstance(value, str) or value not in allowed:
        raise ValueError('Invalid GPS hemisphere')
    return value


def _dms(value, maximum):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError('GPS DMS must contain three values')
    degrees, minutes, seconds = (_coordinate(part, maximum) for part in value)
    if degrees < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
        raise ValueError('Invalid GPS DMS')
    return _coordinate(degrees + minutes / 60 + seconds / 3600, maximum)


def parse_gps(gps):
    """Decode Pillow GPS IFD to (lat, lon), or None for absent/malformed GPS.

    Both hemispheres are required; (0,0) is a real coordinate, not missing data.
    """
    try:
        latitude = _dms(gps[2], 90)
        longitude = _dms(gps[4], 180)
        if _reference(gps[1], {'N', 'S'}) == 'S':
            latitude = -latitude
        if _reference(gps[3], {'E', 'W'}) == 'W':
            longitude = -longitude
        return latitude, longitude
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError, UnicodeError):
        return None


def read_exif_gps(path):
    """Read original metadata only. File-open errors propagate for retry next run."""
    before = path.stat()
    with Image.open(path) as image:
        try:
            result = parse_gps(image.getexif().get_ifd(34853))
        except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError, OSError, SyntaxError):
            result = None
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise OSError('Original changed during GPS reading; retry after indexing')
    return result


def place_id(latitude, longitude):
    """Stable 0.02-degree grid id, 1..162027000 (0 reserved for unknown).

    Endpoint +180 is canonicalized to -180; decimal flooring avoids binary-float
    boundary drift. Latitude bins 0..9000, longitude bins 0..17999; stride 18001
    makes all pairs injective, including the north-pole endpoint.
    """
    latitude = _coordinate(latitude, 90)
    longitude = _coordinate(longitude, 180)
    if longitude == 180:
        longitude = -180.0
    latbin = int(((Decimal(str(latitude)) + 90) * 50).to_integral_value(rounding=ROUND_FLOOR))
    lonbin = int(((Decimal(str(longitude)) + 180) * 50).to_integral_value(rounding=ROUND_FLOOR))
    return 1 + latbin * 18001 + lonbin


def _safe_original(root, relative):
    if not isinstance(relative, str) or not relative or '\x00' in relative:
        raise ValueError('Invalid original path')
    part = Path(relative)
    win = PureWindowsPath(relative)
    if part.is_absolute() or win.drive or win.root or '..' in part.parts or '..' in win.parts:
        raise ValueError('Original path escapes source_root')
    # Reject all links/junctions, including ones whose current target is inside.
    root = Path(root).resolve(strict=True)
    candidate = root
    for name in part.parts:
        candidate = candidate / name
        info = candidate.lstat()
        if candidate.is_symlink() or getattr(info, 'st_reparse_tag', 0):
            raise ValueError('Linked originals are not authorized')
    resolved = candidate.resolve(strict=True)
    resolved.relative_to(root)
    if not resolved.is_file() or resolved.suffix.lower() not in _IMAGE_EXTENSIONS:
        raise ValueError('Not an authorized image')
    return resolved


def _demo_mapping(config, demo_places):
    if demo_places is not None and config.source_id != DEMO_SOURCE_ID:
        raise ValueError('demo_places is only allowed for ' + DEMO_SOURCE_ID)
    result = {}
    if demo_places is not None:
        for relative, value in demo_places.items():
            if not isinstance(relative, str) or not isinstance(value, dict):
                raise ValueError('Invalid demo_places mapping')
            label = value.get('label')
            if not isinstance(label, str) or not label.strip():
                raise ValueError('Demo place requires a label')
            result[relative] = (label.strip(), _coordinate(value.get('latitude'), 90),
                                _coordinate(value.get('longitude'), 180))
    return result


def index_places(config, demo_places=None):
    """Index active source photos into optional data_dir/photo-places.sqlite3.

    Takes worker.lock itself: call AFTER pipeline stages, not inside Pipeline._run.
    No Store/model/embedding initialization or main DB writes. Same-hash EXIF and
    null results are reused without touching source_root; demo metadata can change
    without rereading files. EXIF always wins. Missing/unreadable originals count
    as errors and are not cached, allowing the next invocation to retry.

    Returns total/located/unlocated/exif/demo/reused/read/errors/places counts.
    """
    demos = _demo_mapping(config, demo_places)
    result = dict(total=0, located=0, unlocated=0, exif=0, demo=0, reused=0, read=0, errors=0, places=0)
    # Existing main index/data_dir are mandatory; do not initialize a new library.
    with writer_lock(config):
        with open_readonly(config) as main:
            validate_schema(main)
            photos = main.execute('SELECT id,relative_path,content_hash FROM main.photos '
                                  'WHERE active=1 AND source_id=? ORDER BY id', (config.source_id,)).fetchall()
        sidecar = config.data_dir / SIDECAR_NAME
        exists = sidecar.exists()
        if exists:
            if sidecar.is_symlink() or not sidecar.resolve().is_relative_to(config.data_dir.resolve()):
                raise PlaceCatalogError('Unsafe place catalog path')
            with closing(sqlite3.connect(readonly_place_uri(sidecar), uri=True)) as preflight:
                validate_place_schema(preflight)
        with closing(sqlite3.connect(sidecar, timeout=30)) as db:
            if exists:
                validate_place_schema(db)
            else:
                create_place_schema(db)
            # Never change a foreign schema's journal settings during preflight.
            db.execute('PRAGMA journal_mode=DELETE')
            cached = {r[0]: r for r in db.execute(
                'SELECT photo_id,content_hash,latitude,longitude,coordinate_source FROM photo_locations WHERE source_id=?',
                (config.source_id,))}
            groups = defaultdict(list)
            with db:
                for photo in photos:
                    identifier, relative, content_hash = photo
                    result['total'] += 1
                    old = cached.get(identifier)
                    coordinates, origin, label = None, None, None
                    if old and old[1] == content_hash:
                        result['reused'] += 1
                        if old[4] == 'exif':
                            coordinates, origin = (old[2], old[3]), 'exif'
                    else:
                        try:
                            original = _safe_original(config.source_root, relative)
                            result['read'] += 1
                            coordinates = read_exif_gps(original)
                            if coordinates is not None:
                                origin = 'exif'
                        except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError):
                            result['errors'] += 1
                            result['unlocated'] += 1
                            continue
                    if coordinates is None and relative in demos:
                        label, latitude, longitude = demos[relative]
                        coordinates, origin = (latitude, longitude), 'demo'
                    if coordinates is not None:
                        latitude, longitude = coordinates
                        longitude = -180.0 if longitude == 180 else longitude
                        grid = place_id(latitude, longitude)
                        groups[grid].append((latitude, longitude, origin, label))
                        result['located'] += 1
                        result[origin] += 1
                    else:
                        latitude, longitude, grid = None, None, 0
                        result['unlocated'] += 1
                    db.execute('INSERT INTO photo_locations VALUES(?,?,?,?,?,?,?) '
                               'ON CONFLICT(source_id,photo_id) DO UPDATE SET '
                               'content_hash=excluded.content_hash,place_id=excluded.place_id,latitude=excluded.latitude,'
                               'longitude=excluded.longitude,coordinate_source=excluded.coordinate_source',
                               (config.source_id, identifier, content_hash, grid, latitude, longitude, origin))
                # Rebuild aggregates ONLY from active matching-hash records this run.
                db.execute('DELETE FROM places WHERE source_id=?', (config.source_id,))
                db.execute('INSERT INTO places VALUES(?,0,?,NULL,NULL,NULL)', (config.source_id, '未记录地点'))
                # Labels come from the bundled offline gazetteer (no network).
                # Real EXIF groups without a nearby entry keep coordinates.
                names = load_entries()
                for grid, members in sorted(groups.items()):
                    latitude = math.fsum(m[0] for m in members) / len(members)
                    longitude = math.degrees(math.atan2(math.fsum(math.sin(math.radians(m[1])) for m in members),
                                                       math.fsum(math.cos(math.radians(m[1])) for m in members)))
                    origin = 'exif' if any(m[2] == 'exif' for m in members) else 'demo'
                    label = next((m[3] for m in members if m[3]), None) if origin == 'demo' else None
                    if not label and origin == 'exif':
                        label = label_for(latitude, longitude, names)
                    label = label or f'{latitude:.4f}°, {longitude:.4f}°'
                    db.execute('INSERT INTO places VALUES(?,?,?,?,?,?)',
                               (config.source_id, grid, label, latitude, longitude, origin))
                result['places'] = len(groups)
    return result
