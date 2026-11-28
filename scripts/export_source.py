"""Build a source-only snapshot for the Star Album reference space."""

from argparse import ArgumentParser
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = (
    "docs/images/star-ring.png",
    "docs/images/growth-mobile.png",
    "docs/images/slideshow.png",
)
SOURCE_PATTERNS = (
    ".github/workflows/nas-images.yml",
    ".gitignore",
    ".dockerignore",
    ".gitattributes",
    "apps/api/tests/**/*.py",
    "deploy/nas/compose.yaml",
    "deploy/nas/compose.registry.yaml",
    "deploy/nas/.env.example",
    "deploy/nas/backend/Containerfile",
    "deploy/nas/backend/healthcheck.py",
    "deploy/nas/backend/requirements.txt",
    "deploy/nas/web/Containerfile",
    "deploy/nas/web/start-web.sh",
    "deploy/nas/config/library.example.json",
    "scripts/package-nas.py",
    "scripts/export-library.py",
    "scripts/test-library-export.py",
    "scripts/python-runtime.ps1",
    "scripts/process-library.ps1",
    "config/library.local.example.json",
    "apps/api/requirements-library.txt",
    "apps/api/requirements-test.txt",
    "project.bat",
    "scripts/project.ps1",
    "scripts/README.md",
    "README.md",
    "package.json",
    "package-lock.json",
    "apps/api/Dockerfile",
    "apps/api/requirements.txt",
    "apps/api/app/**/*.py",
    "apps/api/app/library/place_names.json",
    "apps/web/Dockerfile",
    "apps/web/index.html",
    "apps/web/nginx.conf",
    "apps/web/package.json",
    "apps/web/tsconfig.json",
    "apps/web/vite.config.ts",
    "apps/web/src/**/*.ts",
    "apps/web/src/**/*.tsx",
    "apps/web/src/**/*.css",
    "apps/web/public/demo/photo-[1-8].svg",
    "apps/web/public/favicon.svg",
    "packages/contracts/package.json",
    "packages/contracts/tsconfig.json",
    "packages/contracts/src/**/*.ts",
    "deploy/docker-compose.yml",
    "docs/*.md",
    *SCREENSHOTS,
    "scripts/check_structure.py",
    "scripts/check_place_names.py",
    "scripts/album_requirements.txt",
    "scripts/album_catalog.py",
    "scripts/build_album.py",
    "scripts/prepare_demo_album.py",
    "scripts/prepare_sample_album.py",
    "scripts/prepare_growth_album.py",
    "scripts/process_sample_library.py",
    "scripts/download_siglip_max.py",
    "scripts/benchmark_siglip_max.py",
    "scripts/benchmark_siglip.py",
    "scripts/benchmark_gemma.py",
    "scripts/requirements-benchmark-*.txt",
    "scripts/export_source.py",
    "scripts/start-local.ps1",
    "scripts/stop-local.ps1",
    "scripts/verify_*.py",
)
BLOCKED_DIRECTORIES = {"data", "uploads", "media", "photos", "validation", "node_modules", "dist"}
PRIVATE_PAYLOAD = re.compile(
    r"data:\s*(?:image|video|audio)/|-----BEGIN [A-Z ]*PRIVATE KEY-----",
    re.IGNORECASE,
)


def source_entries():
    paths = sorted({path for pattern in SOURCE_PATTERNS for path in ROOT.glob(pattern) if path.is_file()})
    for path in paths:
        relative = path.relative_to(ROOT)
        if set(relative.parts[:-1]) & BLOCKED_DIRECTORIES or (".local." in path.name and relative.as_posix() != 'config/library.local.example.json'):
            continue
        if path.resolve() != path:
            raise SystemExit(f"Linked source file refused: {relative}")
        content = path.read_bytes()
        if relative.as_posix() in SCREENSHOTS:
            if not content.startswith(b"\x89PNG\r\n\x1a\n"):
                raise SystemExit(f"Invalid documentation screenshot: {relative}")
        elif PRIVATE_PAYLOAD.search(content.decode("utf-8-sig")):
            raise SystemExit(f"Embedded media or private key refused: {relative}")
        yield relative.as_posix(), content


def main():
    parser = ArgumentParser(description=__doc__)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    parser.add_argument("--output", type=Path, default=ROOT / ".local-run" / f"star-bum-code-{stamp}.zip")
    output = parser.parse_args().output.resolve()
    if output.suffix.lower() != ".zip":
        parser.error("--output must be a .zip file")
    entries = dict(source_entries())
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    with ZipFile(output) as archive:
        assert archive.namelist() == list(entries)
        assert all(archive.read(name) == content for name, content in entries.items())
    print(f"{output}\n{len(entries)} files\nSHA-256 {sha256(output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
