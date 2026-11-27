"""Offline public-photo preparation regression tests; no real user data/network."""
from contextlib import closing
from hashlib import sha256
import importlib.util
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
import prepare_sample_album as samples


class PublicSampleAlbumTests(unittest.TestCase):
    def fixture(self, root):
        folder = root / 'samples'
        source = folder / 'sources/test-photo.jpg'
        source.parent.mkdir(parents=True)
        Image.new('RGB', (720, 480), '#538ea3').save(source)
        entry = dict(filename='sources/test-photo.jpg', title='NASA fixture photograph',
                     source_url='https://images.nasa.gov/details/test-photo',
                     license='NASA media usage guidelines', license_url=samples.LICENSE_URL,
                     tags=['earth', 'fixture'], nasa_id='fixture-photo', manual_sample_theme=1,
                     sha256=sha256(source.read_bytes()).hexdigest())
        (folder / 'manifest.json').write_text(json.dumps([entry]), encoding='utf-8')
        return folder, entry

    def test_offline_requires_explicit_download(self):
        with TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
            with self.assertRaisesRegex(FileNotFoundError, '--download'):
                samples.prepare_sources(Path(tmp))
            network.assert_not_called()

    def test_cached_album_webp_schema_and_simulated_metadata(self):
        with TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
            root = Path(tmp)
            folder, entry = self.fixture(root)
            entries = samples.prepare_sources(folder)
            archive = root / 'archive'
            for _ in range(2):
                self.assertEqual(samples.create_sample_archive(folder, archive, entries), 1)
            network.assert_not_called()
            with closing(sqlite3.connect(archive / 'album.sqlite3')) as db:
                model, demo = db.execute('SELECT model,is_demo FROM info').fetchone()
                self.assertEqual(model, 'public-nasa-photo-samples-manual-v1')
                self.assertEqual(demo, 1)
                self.assertEqual(db.execute('SELECT count(*) FROM event_drafts').fetchone()[0], 0)
                row = db.execute('SELECT id,title,media_key FROM photos').fetchone()
                self.assertEqual(len(row[0]), 24)
                self.assertIn('日期/地点模拟', row[1])
                self.assertEqual(row[2], entry['sha256'])
                self.assertIn('模拟地点', db.execute('SELECT label FROM places LIMIT 1').fetchone()[0])
            for pixels in (360, 1440):
                with Image.open(archive / 'media' / f"{entry['sha256']}-{pixels}.webp") as image:
                    self.assertEqual(image.format, 'WEBP')
                    self.assertLessEqual(max(image.size), pixels)
            self.assertFalse(list(archive.rglob('*.svg')))
            self.assertFalse((root / 'growth.sqlite3').exists())

    def test_manual_sample_groups_are_not_presented_as_ai(self):
        from dataclasses import replace
        from app.api import archive as api_archive
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder, entry = self.fixture(root)
            target = root / 'archive'
            samples.create_sample_archive(folder, target, [entry])
            with closing(sqlite3.connect(target / 'album.sqlite3')) as database:
                first = database.execute('SELECT id FROM photos').fetchone()[0]
                database.execute("INSERT INTO photos SELECT ?,title,taken_at,month,place,theme,media_key FROM photos LIMIT 1", ('0'*24,))
                database.commit()
            settings = replace(api_archive.settings, archive_dir=target, library_config_path=None)
            with patch.object(api_archive, 'settings', settings):
                result = api_archive.groups('themes')
                self.assertIn('非 AI 分组', result['groups'][0]['label'])
                self.assertEqual(result['groups'][0]['count'], 2)
                self.assertIsNone(api_archive.next_photo(first, 'themes'))

    def test_tampered_cache_never_falls_back_to_network(self):
        with TemporaryDirectory() as tmp, patch.object(samples, 'fetch') as network:
            folder, entry = self.fixture(Path(tmp))
            (folder / entry['filename']).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'Missing or changed'):
                samples.prepare_sources(folder, allow_download=True)
            network.assert_not_called()

    def test_samples_dispatch_and_growth_isolation(self):
        launcher = (SCRIPTS / 'start-local.ps1').read_text(encoding='utf-8')
        dispatcher = (SCRIPTS / 'project.ps1').read_text(encoding='utf-8')
        self.assertIn("'preview' {", dispatcher)
        self.assertNotIn("'demo'", dispatcher)
        self.assertNotIn("'samples'", dispatcher)
        self.assertNotIn("'start'", dispatcher)
        self.assertNotIn('$selected = $env:PHOTO_LIBRARY_CONFIG', launcher)
        self.assertIn('album-processed-growth', launcher)
        self.assertIn("$expectedDemo = [bool]($Demo -or $SamplePhotos)", launcher)
        for path in ('.local-run\\album-growth-samples\\data\\growth.sqlite3',
                     '.local-run\\album-demo\\data\\growth.sqlite3', 'data\\growth.sqlite3'):
            self.assertIn(path, launcher)
        self.assertIn('-SamplePhotos cannot be combined with -Demo or -LibraryConfig.', launcher)


if __name__ == '__main__':
    unittest.main()
