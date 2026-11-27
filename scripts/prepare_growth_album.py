"""Prepare licensed public photographs of DIFFERENT children, not a real growth history.

Explicit first download: apps/api/.venv/Scripts/python.exe scripts/prepare_growth_album.py --download
Offline verification/rebuild: omit --download. No private photos, AI or network fallback.
All preview dates and three Chinese map locations are simulated, NOT camera metadata.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageOps
from album_catalog import CATALOG, create_catalog_schema, publish_catalog

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / 'data/benchmarks/growth-sample-photos'
OUTPUT = ROOT / '.local-run/album-growth-samples/archive'
MODEL = 'public-child-growth-photo-samples-manual-v1'
LICENSE_URL = 'https://www.pexels.com/license/'
NOTICE = '不同儿童的公开演示照片，不是一个孩子的真实成长史；日期/地点均为模拟，非实际拍摄信息。'
PLACES = (
    {'label': '示例 · 杭州（模拟地点）', 'latitude': 30.2741, 'longitude': 120.1551},
    {'label': '示例 · 上海（模拟地点）', 'latitude': 31.2304, 'longitude': 121.4737},
    {'label': '示例 · 北京（模拟地点）', 'latitude': 39.9042, 'longitude': 116.4074},
)
# Source pages and their Free -> /license/ links individually checked 2026-11-10.
# These stable photographer-uploaded camera photos predate generative-image stock.
# id, source slug, credited photographer, download credit slug, manual Chinese title, tags, group
SPECS = (
    ('7220918', 'a-toddler-crawling-on-the-floor', 'Pavel Danilyuk', 'pavel-danilyuk', '穿着毛衣练习爬行', '爬行 室内 亲子 crawling family', 1),
    ('5791246', 'father-and-child-walking-on-the-park', 'Yan Krukau', 'yankrukov', '牵着爸爸的手学步', '学步 公园 亲子 walking father', 1),
    ('4868544', 'mother-wearing-shoes-to-child', 'KATRIN BOLOVTSOVA', 'ekaterina-bolovtsova', '出门前一起穿鞋', '穿鞋 生活 亲子 shoes mother', 1),
    ('7220924', 'parents-dressing-up-their-daughter', 'Pavel Danilyuk', 'pavel-danilyuk', '爸爸妈妈帮忙穿衣', '穿衣 室内 亲子 dressing family', 1),
    ('7983840', 'a-father-playing-with-his-child', 'George Pak', 'george-pak', '和爸爸一起玩玩具', '玩耍 玩具 亲子 toys father', 2),
    ('7220926', 'parents-playing-stacks-with-their-daughter', 'Pavel Danilyuk', 'pavel-danilyuk', '全家一起搭积木', '积木 玩耍 亲子 blocks family', 2),
    ('2161681', 'children-playing-at-the-park', 'king Siberia', 'king-siberia-1123639', '公园里追逐大泡泡', '泡泡 公园 玩耍 bubbles park', 2),
    ('5275827', 'girl-making-soap-bubbles', 'Antonius Ferret', 'antonius-ferret', '阳光下吹泡泡', '泡泡 户外 玩耍 bubbles outdoor', 2),
    ('7299820', 'a-woman-and-girl-reading-together', 'Ksenia Chernaya', 'kseniachernaya', '和妈妈一起读故事', '阅读 亲子 室内 reading mother', 3),
    ('5951043', 'a-mother-reading-a-book-to-her-children', 'Tima Miroshnichenko', 'tima-miroshnichenko', '沙发上的亲子阅读时光', '阅读 亲子 故事 reading story', 3),
    ('2194061', 'fashion-person-hands-art', 'Markus Spiske', 'markusspiske', '用蜡笔画出想象', '绘画 蜡笔 创作 drawing crayons', 3),
    ('8087934', 'kids-drawing-on-white-sheets', 'Artem Podrez', 'artempodrez', '小伙伴一起画画', '绘画 学习 伙伴 drawing friends', 3),
    ('6624483', 'black-father-helping-son-to-wear-boots-near-mother', 'Keira Burton', 'keira-burton', '爸爸帮忙穿好靴子', '穿鞋 亲子 生活 shoes father', 1),
    ('5791250', 'a-man-carrying-his-child', 'Yan Krukau', 'yankrukov', '坐在爸爸肩头看秋天', '亲子 公园 秋天 father autumn', 2),
    ('6148506', 'kids-at-the-birthday-party', 'Antoni Shkraba', 'shkrabaanthony', '和朋友们庆祝生日', '生日 蛋糕 伙伴 birthday cake', 4),
    ('4868637', 'children-at-birthday-party', 'KATRIN BOLOVTSOVA', 'ekaterina-bolovtsova', '戴上派对帽分享蛋糕', '生日 蛋糕 派对 birthday party', 4),
)


def fetch(url):
    """Called only by the explicitly authorized download path."""
    request = Request(url, headers={'User-Agent': 'StarAlbumPublicGrowthSamples/1.0 (local demo)'})
    with urlopen(request, timeout=90) as response:
        return response.read()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def source_path(samples, filename):
    relative = PurePosixPath(filename)
    if relative.is_absolute() or '\\' in filename or ':' in filename or '..' in relative.parts:
        raise ValueError('Sample filename escapes sample directory')
    path = (samples / filename).resolve()
    if not path.is_relative_to(samples.resolve()):
        raise ValueError('Sample filename escapes sample directory')
    return path


def validate_entries(samples, entries):
    if not isinstance(entries, list) or not entries:
        raise ValueError('Expected a nonempty manifest array')
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('Manifest entry must be an object')
        for field in ('filename', 'title', 'source_url', 'download_url', 'license', 'license_url', 'sha256', 'source_credit'):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise ValueError(f'Missing manifest field: {field}')
        if not isinstance(entry.get('tags'), list) or not entry['tags'] or not all(isinstance(tag, str) and tag for tag in entry['tags']):
            raise ValueError('Expected nonempty tags array')
        if not re.fullmatch('[0-9a-f]{64}', entry['sha256']):
            raise ValueError('Invalid SHA256')
        for field, host in (('source_url', 'www.pexels.com'), ('download_url', 'images.pexels.com'), ('license_url', 'www.pexels.com')):
            parsed = urlparse(entry[field])
            if parsed.scheme != 'https' or parsed.netloc != host:
                raise ValueError(f'Unexpected licensed stock URL: {field}')
        if entry['license_url'] != LICENSE_URL:
            raise ValueError('Unexpected license URL')
        if entry['filename'] in seen:
            raise ValueError('Duplicate sample filename')
        seen.add(entry['filename'])
        path = source_path(samples, entry['filename'])
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            raise ValueError(f'Missing or changed sample: {path}. Restore its recorded download_url explicitly; no silent network fallback.')
        with Image.open(path) as image:
            if image.format != 'JPEG':
                raise ValueError('Expected a real photographic JPEG rendition')
            image.verify()
    return entries


def download_one(spec, sources, position):
    photo_id, slug, photographer, credit_slug, title, tags, theme = spec
    filename = f'pexels-{photo_id}.jpg'
    published = f'https://images.pexels.com/photos/{photo_id}/pexels-photo-{photo_id}.jpeg?cs=srgb&dl=pexels-{credit_slug}-{photo_id}.jpg&fm=jpg'
    # Same published Pexels image, full-frame bounded rendition; no creative alteration.
    download_url = published + '&w=1800&fit=max'
    data = fetch(download_url)
    with Image.open(BytesIO(data)) as image:
        if image.format != 'JPEG':
            raise ValueError(f'Not a photographic JPEG: {photo_id}')
        image.verify()
    (sources / filename).write_bytes(data)
    return {
        'filename': 'sources/' + filename, 'title': title,
        'source_title': slug.replace('-', ' '),
        'source_url': f'https://www.pexels.com/photo/{slug}-{photo_id}/',
        'download_url': download_url, 'published_download_url': published,
        'license': 'Pexels License (free use and modification; no endorsement, offensive portrayal, unaltered resale or stock-platform redistribution)',
        'license_url': LICENSE_URL, 'source_credit': photographer + ' / Pexels',
        'sha256': sha256(data).hexdigest(), 'tags': tags.split(),
        'pexels_id': photo_id, 'manual_sample_theme': theme,
        'demo_place': dict(PLACES[position % len(PLACES)]),
        'preview_metadata': NOTICE, 'source_verified_on': '2026-11-10',
        'rendition': 'Pexels published photographic JPEG, full-frame max-width 1800 rendition; not camera original',
    }


def prepare_sources(samples, allow_download=False):
    manifest = samples / 'manifest.json'
    if manifest.is_file():
        # --download does NOT silently replace a corrupt manifest or altered source.
        return validate_entries(samples, json.loads(manifest.read_text(encoding='utf-8')))
    if not allow_download:
        raise FileNotFoundError('Public growth samples missing. Explicitly run: apps/api/.venv/Scripts/python.exe scripts/prepare_growth_album.py --download')
    sources = samples / 'sources'
    sources.mkdir(parents=True, exist_ok=True)

    def cached(item):
        position, spec = item
        sidecar = sources / f'pexels-{spec[0]}.json'
        if sidecar.is_file():
            entry = json.loads(sidecar.read_text(encoding='utf-8'))
            validate_entries(samples, [entry])
            return entry
        entry = download_one(spec, sources, position)
        write_json(sidecar, entry)
        print('Downloaded public photo: ' + entry['filename'], flush=True)
        return entry

    with ThreadPoolExecutor(max_workers=4) as pool:
        entries = list(pool.map(cached, enumerate(SPECS)))
    validate_entries(samples, entries)
    write_json(manifest, entries)
    return entries


def create_sample_archive(samples, output, entries):
    validate_entries(samples, entries)
    output.mkdir(parents=True, exist_ok=True)
    media = output / 'media'
    media.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        database = Path(temporary) / CATALOG
        with closing(sqlite3.connect(database)) as catalog:
            create_catalog_schema(catalog)
            catalog.execute('INSERT INTO info VALUES (?, ?, 1, NULL)', ('public-growth-samples-v1-simulated-metadata', MODEL))
            catalog.executemany('INSERT INTO places VALUES (?, ?, ?, ?)', (
                (i + 1, place['label'], place['latitude'], place['longitude']) for i, place in enumerate(PLACES)
            ))
            for position, entry in enumerate(entries):
                source = source_path(samples, entry['filename'])
                key = entry['sha256']
                for pixels in (360, 1440):
                    derivative = media / f'{key}-{pixels}.webp'
                    with Image.open(source) as image:
                        image = ImageOps.exif_transpose(image).convert('RGB')
                        image.thumbnail((pixels, pixels), Image.Resampling.LANCZOS)
                        image.save(derivative, 'WEBP', quality=86, method=4)
                photo_id = sha256(('public-growth-sample:' + entry['source_url']).encode()).hexdigest()[:24]
                month = f'2026-{7 + position // 6:02d}'
                taken = month + f'-{1 + position % 6:02d}T12:00:00'
                title = '公开演示 · ' + entry['title'] + '（不同儿童，非真实成长史；日期/地点模拟）'
                catalog.execute('INSERT INTO photos VALUES (?, ?, ?, ?, ?, ?, ?)', (
                    photo_id, title, taken, month, 1 + position % len(PLACES), entry.get('manual_sample_theme', 1), key,
                ))
            # Deliberately no events, inferred milestones, identities, or real-library growth DB.
            catalog.commit()
        publish_catalog(database, output / CATALOG)
    write_json(output.parent / 'PUBLIC_SAMPLE_NOTICE.json', {'notice': NOTICE, 'model': MODEL, 'count': len(entries), 'places': PLACES})
    return len(entries)


def create_contact_sheet(samples, entries, target):
    """Full-frame contact sheet for visual review; no generated child imagery."""
    columns, cell_width, cell_height = 4, 400, 310
    rows = (len(entries) + columns - 1) // columns
    sheet = Image.new('RGB', (columns * cell_width, 65 + rows * cell_height), '#f6f4ef')
    draw = ImageDraw.Draw(sheet)
    draw.text((15, 12), 'PUBLIC STOCK PHOTOS OF DIFFERENT CHILDREN - NOT ONE CHILD\'S GROWTH HISTORY', fill='#222222')
    draw.text((15, 32), 'Pexels License | Dates and places are simulated | Full attributions: manifest.json', fill='#444444')
    for position, entry in enumerate(entries):
        left = position % columns * cell_width
        top = 65 + position // columns * cell_height
        with Image.open(source_path(samples, entry['filename'])) as image:
            image = ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((cell_width - 16, cell_height - 48), Image.Resampling.LANCZOS)
            sheet.paste(image, (left + (cell_width - image.width) // 2, top + (cell_height - 48 - image.height) // 2))
        draw.text((left + 8, top + cell_height - 40), f'{position + 1:02d} | {Path(entry["filename"]).stem}', fill='#222222')
        draw.text((left + 8, top + cell_height - 22), entry['source_credit'], fill='#555555')
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, 'JPEG', quality=90)
    return target


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true', help='Explicitly authorize licensed public Pexels downloads on first preparation')
    parser.add_argument('--samples-dir', type=Path, default=SAMPLES)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    samples, output = args.samples_dir.resolve(), args.output.resolve()
    try:
        entries = prepare_sources(samples, args.download)
        count = create_sample_archive(samples, output, entries)
        sheet = create_contact_sheet(samples, entries, output.parent / 'contact-sheet.jpg')
    except (ValueError, OSError) as error:
        parser.exit(1, f'Growth sample preparation failed: {error}\n')
    print(f'Public growth sample photos: {count}\nManifest: {samples / "manifest.json"}\nArchive: {output / CATALOG}\nContact sheet: {sheet}\n{NOTICE}\nNo model inference, private photo scan, or real-library growth database used.')


if __name__ == '__main__':
    main()
