"""Offline regression tests: synthetic fixtures and mocks, never public/private photos."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import prepare_growth_album as samples


class GrowthSampleAlbumTests(unittest.TestCase):
    def fixture(self, root, count=1):
        folder = root / 'samples'
        (folder / 'sources').mkdir(parents=True)
        entries = []
        for i in range(count):
            source = folder / f'sources/fixture-{i}.jpg'
            Image.new('RGB', (720, 480), (40 + 40 * i, 140, 165)).save(source)
            entries.append(dict(
                filename=f'sources/fixture-{i}.jpg', title='Synthetic fixture, not a child photo',
                source_url=f'https://www.pexels.com/photo/fixture-{i}/',
                download_url=f'https://images.pexels.com/photos/{i}/fixture.jpeg',
                license='Pexels License', license_url=samples.LICENSE_URL,
                source_credit='Test fixture / Pexels', tags=['fixture'],
                sha256=sha256(source.read_bytes()).hexdigest(), manual_sample_theme=1,
                demo_place=dict(samples.PLACES[i % 3]),
            ))
        samples.write_json(folder / 'manifest.json', entries)
        return folder, entries

    def test_no_manifest_is_offline_and_requires_explicit_download(self):
        with TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
            with self.assertRaisesRegex(FileNotFoundError, '--download'):
                samples.prepare_sources(Path(tmp))
            network.assert_not_called()

    def test_hash_mismatch_or_missing_file_never_downloads_even_with_flag(self):
        for changed in (True, False):
            with self.subTest(changed=changed), TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
                folder, entries = self.fixture(Path(tmp))
                source = folder / entries[0]['filename']
                if changed:
                    source.write_bytes(b'tampered')
                else:
                    source.unlink()
                with self.assertRaisesRegex(ValueError, 'Missing or changed'):
                    samples.prepare_sources(folder, allow_download=True)
                network.assert_not_called()

    def test_schema_derivatives_demo_places_and_no_events(self):
        with TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
            root = Path(tmp)
            folder, entries = self.fixture(root, count=4)
            self.assertEqual(samples.prepare_sources(folder), entries)
            output = root / 'output/archive'
            for _ in range(2):
                self.assertEqual(samples.create_sample_archive(folder, output, entries), 4)
            with closing(sqlite3.connect(output / 'album.sqlite3')) as db:
                self.assertEqual(db.execute('SELECT model,is_demo,event_rebuild_id FROM info').fetchone(), (samples.MODEL, 1, None))
                self.assertEqual(db.execute('SELECT count(*) FROM photos').fetchone()[0], 4)
                self.assertEqual(db.execute('SELECT count(*) FROM event_drafts').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT count(*) FROM event_draft_photos').fetchone()[0], 0)
                places = db.execute('SELECT label,latitude,longitude FROM places ORDER BY id').fetchall()
                self.assertEqual(places, [(p['label'], p['latitude'], p['longitude']) for p in samples.PLACES])
                self.assertTrue(all('模拟' in p[0] for p in places))
                photos = db.execute('SELECT id,title,place,media_key FROM photos ORDER BY taken_at').fetchall()
                self.assertEqual([p[2] for p in photos], [1, 2, 3, 1])
                for photo in photos:
                    self.assertEqual(len(photo[0]), 24)
                    self.assertIn('不同儿童', photo[1])
                    self.assertIn('非真实成长史', photo[1])
                    self.assertIn('日期/地点模拟', photo[1])
            self.assertEqual(len(list((output / 'media').glob('*.webp'))), 8)
            for entry in entries:
                for pixels in (360, 1440):
                    with Image.open(output / 'media' / f'{entry["sha256"]}-{pixels}.webp') as image:
                        self.assertEqual(image.format, 'WEBP')
                        self.assertLessEqual(max(image.size), pixels)
            sheet = samples.create_contact_sheet(folder, entries, output.parent / 'contact-sheet.jpg')
            with Image.open(sheet) as image:
                self.assertEqual(image.format, 'JPEG')
            self.assertFalse(list(root.rglob('growth.sqlite3')))
            self.assertFalse(list(root.rglob('*.svg')))
            network.assert_not_called()

    def test_reject_path_escape_before_reading_external_file(self):
        for filename in ('../private.jpg', '/private.jpg', 'C:/private.jpg', 'sources\\..\\private.jpg'):
            with self.subTest(filename=filename), TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
                folder, entries = self.fixture(Path(tmp))
                entries[0]['filename'] = filename
                samples.write_json(folder / 'manifest.json', entries)
                with self.assertRaisesRegex(ValueError, 'escapes'):
                    samples.prepare_sources(folder)
                network.assert_not_called()

    def test_manifest_requires_attribution_urls_hash_and_tags(self):
        mutations = (
            ('source_credit', ''), ('download_url', 'http://images.pexels.com/test.jpg'),
            ('source_url', 'https://unlicensed.example/test'), ('license_url', 'https://www.pexels.com/'),
            ('sha256', 'bad'), ('tags', []),
        )
        for field, value in mutations:
            with self.subTest(field=field), TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
                folder, entries = self.fixture(Path(tmp))
                entries[0][field] = value
                samples.write_json(folder / 'manifest.json', entries)
                with self.assertRaises(ValueError):
                    samples.prepare_sources(folder)
                network.assert_not_called()

    def test_manifest_must_be_nonempty_array_and_have_unique_sources(self):
        with TemporaryDirectory() as tmp:
            folder, entries = self.fixture(Path(tmp))
            for malformed in ({}, [], [entries[0], entries[0]]):
                samples.write_json(folder / 'manifest.json', malformed)
                with self.assertRaises(ValueError):
                    samples.prepare_sources(folder)

    def test_explicit_download_is_mocked_and_resumable(self):
        data = BytesIO()
        Image.new('RGB', (640, 480), '#538ea3').save(data, 'JPEG')
        with TemporaryDirectory() as tmp, patch.object(samples, 'SPECS', samples.SPECS[:1]), patch.object(samples, 'fetch', return_value=data.getvalue()) as network:
            folder = Path(tmp)
            entries = samples.prepare_sources(folder, allow_download=True)
            self.assertEqual(len(entries), 1)
            self.assertEqual(network.call_count, 1)
            self.assertEqual(entries[0]['source_credit'], 'Pavel Danilyuk / Pexels')
            self.assertEqual(entries[0]['demo_place'], samples.PLACES[0])
            self.assertEqual(entries[0]['sha256'], sha256(data.getvalue()).hexdigest())
            self.assertEqual(samples.prepare_sources(folder), entries)
            (folder / 'manifest.json').unlink()  # only test-owned temporary file
            self.assertEqual(samples.prepare_sources(folder, allow_download=True), entries)
            self.assertEqual(network.call_count, 1)

    def test_download_rejects_non_jpeg_not_silently_placeholder(self):
        data = BytesIO()
        Image.new('RGB', (20, 20)).save(data, 'PNG')
        with TemporaryDirectory() as tmp, patch.object(samples, 'fetch', return_value=data.getvalue()):
            with self.assertRaisesRegex(ValueError, 'JPEG'):
                samples.download_one(samples.SPECS[0], Path(tmp), 0)
            self.assertFalse(list(Path(tmp).glob('*.jpg')))


if __name__ == '__main__':
    unittest.main()
