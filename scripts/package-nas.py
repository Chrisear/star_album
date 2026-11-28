"""Build a code-only NAS update. Never reads/copies production config or photo data."""
import argparse
from datetime import datetime
import hashlib
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAS = ROOT / 'deploy/nas'


def entries():
    # Explicit allowlist: never collect NAS data/config, workstation models, or logs.
    for source in sorted((ROOT / 'apps/api/app').rglob('*.py')):
        if '__pycache__' not in source.parts and 'library' not in source.relative_to(ROOT / 'apps/api/app').parts:
            yield 'backend/app/' + source.relative_to(ROOT / 'apps/api/app').as_posix(), source.read_bytes()
    documents = [
        # Offline gazetteer: labels are already baked into the place sidecar, but
        # shipping the data keeps the NAS able to relabel without a workstation.
        (ROOT / 'apps/api/app/library/place_names.json', 'backend/app/library/place_names.json'),
    ]
    for source, target in documents:
        if source.is_file():
            yield target, source.read_bytes()
    for source, target in [
        # NAS uses pinned versions matching the previously deployed 3.12 image,
        # not the looser ranges used by the local venv.
        (NAS / 'backend/requirements.txt', 'backend/requirements.txt'),
        (NAS / 'backend/Containerfile', 'backend/Containerfile'),
        (NAS / 'backend/healthcheck.py', 'backend/healthcheck.py'),
        (NAS / 'web/Containerfile', 'web/Containerfile'),
        (NAS / 'web/start-web.sh', 'web/start-web.sh'),
        (ROOT / 'apps/web/nginx.conf', 'web/nginx.conf'),
        (NAS / 'compose.yaml', 'compose.yaml'),
        (NAS / 'compose.registry.yaml', 'compose.registry.yaml'),
        (NAS / '.env.example', '.env.example'),
        (NAS / 'config/library.example.json', 'config/library.example.json'),
        (ROOT / 'docs/NAS_DEPLOYMENT.md', '部署说明.md'),
        (ROOT / 'docs/NAS_VALIDATION.md', '验证记录.md'),
    ]:
        yield target, source.read_bytes()
    dist = ROOT / 'apps/web/dist'
    if not (dist / 'index.html').is_file():
        raise RuntimeError('Missing web build')
    for source in sorted(dist.rglob('*')):
        if source.is_file():
            # Static production app and safe built-in demo SVGs only.
            relative = source.relative_to(dist)
            if relative.parts[0] not in ('assets', 'demo') and relative.as_posix() not in ('index.html', 'favicon.svg'):
                raise RuntimeError('Unexpected public payload: ' + str(relative))
            if relative.parts[0] == 'demo' and (source.suffix != '.svg' or not source.stem.startswith('photo-')):
                raise RuntimeError('Unexpected demo payload: ' + str(relative))
            yield 'web/public/' + relative.as_posix(), source.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'exports' / (
        'star-bum-nas-ui-v0.13-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.zip'))
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error('Refusing to overwrite an existing archive')
    if output.suffix.lower() != '.zip' or any(output.is_relative_to(ROOT / name) for name in
            ('apps', 'data', 'deploy', 'packages')):
        parser.error('Choose a new .zip outside source/data/deploy directories')
    # Always rebuild: a stale UI must not silently ship.
    npm = 'npm.cmd' if __import__('os').name == 'nt' else 'npm'
    subprocess.run([npm, 'run', 'typecheck'], cwd=ROOT, check=True)
    subprocess.run([npm, 'run', 'build:web'], cwd=ROOT, check=True)
    payload = dict(entries())
    manifest = ''.join(hashlib.sha256(content).hexdigest() + '  ' + name + '\n'
                       for name, content in sorted(payload.items()))
    payload['MANIFEST_SHA256.txt'] = manifest.encode('utf-8')
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted(payload.items()):
            archive.writestr('star-bum-nas/' + name, content)
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == len(payload)
        for name, content in payload.items():
            assert archive.read('star-bum-nas/' + name) == content
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.zip.sha256').write_text(checksum + '  ' + output.name + '\n', encoding='utf-8')
    print(str(output))
    print('SHA256 ' + checksum)
    print('Code only. Preserve NAS config/, data/, state/ and .env. No originals or AI models included.')


if __name__ == '__main__':
    main()
