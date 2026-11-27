"""Prepare a public NASA photography album, never a private library or AI model.

First run (explicit network): python scripts/prepare_sample_album.py --download
Offline rebuild:             python scripts/prepare_sample_album.py
The browser and local launcher never download sample photos. Cached source
renditions and the attribution manifest live under ignored data/benchmarks/.
Dates/places in the preview are deliberately simulated, NOT extracted EXIF.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    from PIL import Image, ImageOps
except ImportError as error:
    raise SystemExit('Public sample preparation needs Pillow only (no AI dependencies). Install explicitly: python -m pip install "Pillow>=11,<14"') from error
from album_catalog import CATALOG, create_catalog_schema, publish_catalog

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / 'data/benchmarks/sample-photos'
OUTPUT = ROOT / '.local-run/album-samples/archive'
MODEL = 'public-nasa-photo-samples-manual-v1'
LICENSE_URL = 'https://www.nasa.gov/nasa-brand-center/images-and-media/'
# Stable NASA identifiers, not a changing keyword search. Titles/credits are
# retained from NASA's API in manifest.json. All entries are camera photography
# (some instrument/composite images), not generated illustrations.
SPECS = (
    ('as17-148-22727', '地球 蓝色星球 earth planet africa clouds', 1),
    ('as11-40-5903', '宇航员 月球 登月 astronaut moon spacesuit', 2),
    ('6900540', '火箭 发射 烟雾 rocket launch smoke', 3),
    ('S81-30500', '航天飞机 发射 shuttle launch rocket', 3),
    ('iss059e002710', '太空行走 自拍 宇航员 astronaut spacewalk selfie', 2),
    ('iss058e024106', '月球 月亮 moon dark sky', 1),
    ('PIA15691', '火星 岩石 风景 mars landscape rocks', 1),
    ('9710531', '火箭 夜间 发射 rocket night launch', 3),
    ('iss058e005282', '地球 极光 夜景 earth aurora night', 1),
    ('AFRC2024-0075-23', '飞机 维护 人物 aircraft maintenance person', 4),
    ('jsc2018e095941', '宇航员 训练 泳池 astronaut training pool', 4),
    ('EC81-15103', '航天飞机 着陆 飞行 shuttle landing flight', 3),
    ('9250827', '火箭 阿波罗 发射 rocket apollo launch', 3),
    ('PIA05518', '太阳 日食 火星 sun eclipse mars instrument photograph', 1),
    ('as11-40-5875', '月球 旗帜 宇航员 moon flag astronaut', 2),
    ('as11-44-6552', '地球 太空 云层 earth space clouds', 1),
)


def fetch(url):
    request = Request(url, headers={'User-Agent': 'StarAlbumPublicSamples/1.0 (local noncommercial test)'})
    with urlopen(request, timeout=60) as response:
        return response.read()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def download_one(spec, sources):
    nasa_id, tags, theme = spec
    api_url = 'https://images-api.nasa.gov/search?' + urlencode({'nasa_id': nasa_id, 'media_type': 'image'})
    items = json.loads(fetch(api_url))['collection']['items']
    item = next((it for it in items if it['data'][0]['nasa_id'].lower() == nasa_id.lower()), None)
    if not item:
        raise RuntimeError(f'NASA source unavailable: {nasa_id}')
    metadata = item['data'][0]
    links = [link for link in item.get('links', []) if link.get('render') == 'image']
    # Download a real NASA photographic rendition, not SVG or an AI substitute.
    link = next((x for x in links if '~medium.' in x['href']), None)
    if link is None:
        link = next((x for x in links if '~small.' in x['href']), links[0])
    filename = nasa_id.lower() + '.jpg'
    path = sources / filename
    if not path.is_file():
        data = fetch(link['href'])
        with Image.open(BytesIO(data)) as image:
            image.verify()
        path.write_bytes(data)
    return {
        'filename': 'sources/' + filename,
        'title': metadata['title'],
        'source_url': 'https://images.nasa.gov/details/' + metadata['nasa_id'],
        'download_url': link['href'],
        'license': 'NASA media usage guidelines; local noncommercial testing; retain source credits; no endorsement',
        'license_url': LICENSE_URL,
        'tags': tags.split(),
        'nasa_id': metadata['nasa_id'],
        'source_metadata_url': api_url,
        'source_description': metadata.get('description', ''),
        'source_credit': metadata.get('photographer') or metadata.get('secondary_creator') or metadata.get('center', 'NASA'),
        'source_date_created': metadata.get('date_created'),
        'rendition': 'NASA published photographic JPEG rendition (not necessarily camera original)',
        'sha256': sha256(path.read_bytes()).hexdigest(),
        'manual_sample_theme': theme,
        'preview_metadata': 'Date and place simulated for sample UI only; tags manually described, not EXIF or model output',
    }


def prepare_sources(samples, allow_download=False):
    manifest = samples / 'manifest.json'
    if manifest.is_file():
        entries = json.loads(manifest.read_text(encoding='utf-8'))
        if not isinstance(entries, list):
            raise ValueError('Expected a manifest array')
        for entry in entries:
            path = samples / entry['filename']
            if not path.is_file() or sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError(f'Missing or changed sample: {path}. Restore from its recorded download_url; no silent network fallback.')
        return entries
    if not allow_download:
        raise FileNotFoundError('Public samples missing. Explicitly prepare them first: python scripts/prepare_sample_album.py --download')
    sources = samples / 'sources'
    sources.mkdir(parents=True, exist_ok=True)
    # Each successful source has a sidecar, so a failed/retried preparation does
    # not redownload completed photographs or lose attribution.
    def cached(spec):
        sidecar = sources / (spec[0].lower() + '.json')
        if sidecar.is_file():
            entry = json.loads(sidecar.read_text(encoding='utf-8'))
            path = samples / entry['filename']
            if path.is_file() and sha256(path.read_bytes()).hexdigest() == entry['sha256']:
                return entry
        entry = download_one(spec, sources)
        write_json(sidecar, entry)
        print('Downloaded public photo: ' + entry['filename'], flush=True)
        return entry
    with ThreadPoolExecutor(max_workers=4) as pool:
        entries = list(pool.map(cached, SPECS))
    write_json(manifest, entries)
    return entries


def create_sample_archive(samples, output, entries):
    output.mkdir(parents=True, exist_ok=True)
    media = output / 'media'
    media.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        database = Path(temporary) / CATALOG
        with closing(sqlite3.connect(database)) as catalog:
            create_catalog_schema(catalog)
            catalog.execute('INSERT INTO info VALUES (?, ?, 1, NULL)', ('public-samples-v1-simulated-metadata', MODEL))
            catalog.executemany('INSERT INTO places VALUES (?, ?, NULL, NULL)', (
                (1, 'sample · 模拟地点 A（非拍摄地点）'), (2, 'sample · 模拟地点 B（非拍摄地点）'),
            ))
            for position, entry in enumerate(entries):
                source = (samples / entry['filename']).resolve()
                if not source.is_relative_to(samples.resolve()):
                    raise ValueError('Sample filename escapes sample directory')
                key = sha256(source.read_bytes()).hexdigest()
                for pixels in (360, 1440):
                    derivative = media / f'{key}-{pixels}.webp'
                    if not derivative.is_file():
                        with Image.open(source) as image:
                            image = ImageOps.exif_transpose(image).convert('RGB')
                            image.thumbnail((pixels, pixels), Image.Resampling.LANCZOS)
                            image.save(derivative, 'WEBP', quality=86, method=4)
                photo_id = sha256(('public-sample:' + entry['nasa_id']).encode()).hexdigest()[:24]
                month = f'2026-{7 + position // 6:02d}'
                day = month + f'-{1 + position % 6:02d}'
                taken = day + 'T12:00:00'
                title = 'sample · ' + entry['title'] + '（日期/地点模拟）'
                catalog.execute('INSERT INTO photos VALUES (?, ?, ?, ?, ?, ?, ?)',
                                (photo_id, title, taken, month, 1 + position % 2, entry['manual_sample_theme'], key))
                # No event_drafts: public photographs are not child-growth/AI events.
            catalog.commit()
        publish_catalog(database, output / CATALOG)
    return len(entries)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true', help='Explicitly allow public NASA photo network download on first preparation')
    parser.add_argument('--samples-dir', type=Path, default=SAMPLES)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    entries = prepare_sources(args.samples_dir.resolve(), args.download)
    count = create_sample_archive(args.samples_dir.resolve(), args.output.resolve(), entries)
    print(f'Public sample photos: {count}\nManifest: {args.samples_dir.resolve() / "manifest.json"}\nArchive: {args.output.resolve() / CATALOG}\nNo model, private photo scan, or real-library growth database used.')


if __name__ == '__main__':
    main()
