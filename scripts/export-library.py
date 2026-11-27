"""Export an explicitly requested PRIVATE library snapshot for NAS, without originals/models."""
import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path, PureWindowsPath
import sqlite3
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_SAMPLE_SOURCE = 'public-child-growth-samples-v1'
ATTRIBUTION_NAME = 'SAMPLE_ATTRIBUTION.json'


def _safe_library_file(library, path):
    resolved = path.resolve()
    if not resolved.is_relative_to(library) or not resolved.is_file():
        raise ValueError('Unsafe/missing library file: ' + path.name)
    return resolved


def _safe_sqlite_file(library, path):
    """Check the DB and every SQLite companion before SQLite may open any of them."""
    resolved = _safe_library_file(library, path)
    for base in {path, resolved}:
        for suffix in ('-wal', '-shm', '-journal'):
            companion = base.with_name(base.name + suffix)
            if companion.exists() or companion.is_symlink():
                _safe_library_file(library, companion)
    return resolved


def _reject_json_constant(value):
    raise ValueError('Non-finite JSON constant in sample attribution: ' + value)


def _snapshot_attribution(library, temporary):
    source = _safe_library_file(library, library / ATTRIBUTION_NAME)
    if source.stat().st_size > 10 * 1024 * 1024:
        raise ValueError('Sample attribution exceeds the 10 MiB limit')
    content = source.read_bytes()
    manifest = json.loads(content.decode('utf-8-sig'), parse_constant=_reject_json_constant)
    if not isinstance(manifest, list) or any(not isinstance(item, dict) for item in manifest):
        raise ValueError('Sample attribution must be a JSON array of manifest objects')
    # Zip the validated bytes, not a later mutable source file.
    snapshot = Path(temporary) / ATTRIBUTION_NAME
    snapshot.write_bytes(content)
    return snapshot


def _snapshot_places(library, source_id, temporary):
    api_root = str(ROOT / 'apps' / 'api')
    if api_root not in sys.path:
        sys.path.insert(0, api_root)
    # Shared helper is stdlib-only: no API/AI/model imports in this export path.
    from app.services.place_catalog import SIDECAR_NAME, validate_place_schema
    database = _safe_sqlite_file(library, library / SIDECAR_NAME)
    snapshot = Path(temporary) / SIDECAR_NAME
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as src:
        src.execute('PRAGMA query_only=ON')
        validate_place_schema(src)
        sources = {row[0] for row in src.execute(
            'SELECT source_id FROM places UNION SELECT source_id FROM photo_locations')}
        if sources - {source_id}:
            raise ValueError('Multiple geography sources found; isolate the intended library before export')
        with closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
            validate_place_schema(dst)
            copied_sources = {row[0] for row in dst.execute(
                'SELECT source_id FROM places UNION SELECT source_id FROM photo_locations')}
            if copied_sources - {source_id}:
                raise ValueError('Multiple geography sources found in snapshot; refusing export')
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Place catalog integrity check failed')
            if dst.execute('PRAGMA journal_mode=DELETE').fetchone()[0] != 'delete':
                raise ValueError('Place catalog snapshot must not require WAL/SHM')
    return snapshot


def _snapshot_media(library, source_id, temporary):
    """Copy the video sidecar with SQLite backup, rejecting foreign sources."""
    api_root = str(ROOT / 'apps' / 'api')
    if api_root not in sys.path:
        sys.path.insert(0, api_root)
    from app.services.media_catalog import SIDECAR_NAME, validate_media_schema
    database = _safe_sqlite_file(library, library / SIDECAR_NAME)
    snapshot = Path(temporary) / SIDECAR_NAME
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as src:
        src.execute('PRAGMA query_only=ON')
        validate_media_schema(src)
        if {row[0] for row in src.execute('SELECT DISTINCT source_id FROM photo_media')} - {source_id}:
            raise ValueError('Multiple media sources found; isolate the intended library before export')
        with closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
            validate_media_schema(dst)
            if {row[0] for row in dst.execute('SELECT DISTINCT source_id FROM photo_media')} - {source_id}:
                raise ValueError('Multiple media sources found in snapshot; refusing export')
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Media catalog integrity check failed')
            if dst.execute('PRAGMA journal_mode=DELETE').fetchone()[0] != 'delete':
                raise ValueError('Media catalog snapshot must not require WAL/SHM')
    return snapshot


def export_library(config, output):
    from filelock import FileLock  # Installed by the local AI dependency setup, not on NAS.
    config = Path(config).resolve()
    raw = json.loads(config.read_text(encoding='utf-8-sig'))
    library = Path(raw['data_dir']).expanduser()
    if not library.is_absolute():
        library = config.parent / library
    library = library.resolve()
    database = library / 'library.sqlite3'
    if not database.is_file():
        raise ValueError('No processed library.sqlite3; run local index/embed/cluster first')
    database = _safe_sqlite_file(library, database)
    output = Path(output).resolve()
    if output.exists() or output.suffix.lower() != '.zip':
        raise ValueError('Choose a new .zip output; existing files are never overwritten')
    if output.is_relative_to(library):
        raise ValueError('Do not export inside the working library')
    output.parent.mkdir(parents=True, exist_ok=True)
    # Same lock as the local worker. Backup API preserves committed WAL content.
    with FileLock(str(library / 'worker.lock'), timeout=0), tempfile.TemporaryDirectory(prefix='star-bum-export-') as temporary:
        snapshot = Path(temporary) / 'library.sqlite3'
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as src, closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Library integrity check failed')
            # Make the exported DB independent of WAL/SHM.
            dst.execute('PRAGMA journal_mode=DELETE')
            rows = dst.execute('SELECT thumbnail_path,preview_path FROM photos WHERE active=1').fetchall()
            sources = {row[0] for row in dst.execute('SELECT DISTINCT source_id FROM photos')}
            if sources - {raw['source_id']}:
                raise ValueError('Multiple photo sources found; isolate the intended library before export')
        paths = {'data/library/library.sqlite3': snapshot}
        sidecar = library / 'photo-places.sqlite3'
        if sidecar.exists() or sidecar.is_symlink():
            paths['data/library/photo-places.sqlite3'] = _snapshot_places(library, raw['source_id'], temporary)
        media_sidecar = library / 'photo-media.sqlite3'
        if media_sidecar.exists() or media_sidecar.is_symlink():
            snapshot_media = _snapshot_media(library, raw['source_id'], temporary)
            paths['data/library/photo-media.sqlite3'] = snapshot_media
            with closing(sqlite3.connect(snapshot_media.as_uri() + '?mode=ro', uri=True)) as db:
                for (name,) in db.execute('SELECT video_file FROM photo_media'):
                    video_root = (library / 'media' / 'video').resolve()
                    path = (video_root / Path(name).name).resolve()
                    if (not isinstance(name, str) or Path(name).name != name
                            or path.parent != video_root or not path.is_file()
                            or path.suffix.lower() != '.mp4'):
                        raise ValueError('Unsafe/missing video derivative: ' + str(name))
                    paths['data/library/media/video/' + path.name] = path
        attribution = library / ATTRIBUTION_NAME
        if raw['source_id'] == PUBLIC_SAMPLE_SOURCE and (attribution.exists() or attribution.is_symlink()):
            paths['data/library/' + ATTRIBUTION_NAME] = _snapshot_attribution(library, temporary)
        for row in rows:
            for value in row:
                if not isinstance(value, str) or not value:
                    raise ValueError('Missing derivative path')
                relative = Path(value)
                win = PureWindowsPath(value)
                path = (library / relative).resolve()
                if (win.drive or win.root or '..' in win.parts or not path.is_relative_to(library)
                        or len(relative.parts) != 2 or relative.parts[0] not in ('thumbnails', 'previews')
                        or path.suffix.lower() not in ('.jpg', '.jpeg') or not path.is_file()):
                    raise ValueError('Unsafe/missing derivative: ' + value)
                paths['data/library/' + relative.as_posix()] = path
        notice = ('PRIVATE photo derivatives and index. No originals/models. Optional geographic index may contain '
                  'precise EXIF GPS or labeled demo coordinates; treat all contents as PRIVATE. '
                  'Stop NAS services, back up config/data/state, then merge data/library into the deployment. '
                  'Do not overwrite config or state.\n').encode()
        hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}
        hashes['PRIVATE_README.txt'] = hashlib.sha256(notice).hexdigest()
        manifest = ''.join(digest + '  ' + name + '\n' for name, digest in sorted(hashes.items())).encode()
        with ZipFile(output, 'x', ZIP_DEFLATED) as archive:
            for name, path in sorted(paths.items()):
                archive.write(path, name)
            archive.writestr('PRIVATE_README.txt', notice)
            archive.writestr('MANIFEST_SHA256.txt', manifest)
        with ZipFile(output) as archive:
            assert archive.testzip() is None
            for name, digest in hashes.items():
                assert hashlib.sha256(archive.read(name)).hexdigest() == digest
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.zip.sha256').write_text(digest + '  ' + output.name + '\n', encoding='utf8')
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT / 'library.config.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'exports' / (
        'PRIVATE-library-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.zip'))
    parser.add_argument('--include-private-data', action='store_true', help='Explicitly include private photo index and derivatives')
    args = parser.parse_args()
    if not args.include_private_data:
        parser.error('This is a PRIVATE data export. Explicit --include-private-data is required')
    print(export_library(args.config, args.output))


if __name__ == '__main__':
    main()
