"""Offline tests for curated slideshow state; no photos, network or NAS touched."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import slideshow
from app.core.config import settings
from app.main import app


class SlideshowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.state = self.root / 'state'
        self.music = self.state / 'slideshow' / 'music'
        self.music.mkdir(parents=True)
        # Minimal fake library items from archive.photo().
        items = {
            'a' * 24: {'id': 'a' * 24, 'title': 'A', 'takenAt': '2026-01-01',
                        'thumbnailUrl': '/thumb/a', 'previewUrl': '/preview/a'},
            'b' * 24: {'id': 'b' * 24, 'title': 'B', 'takenAt': '2026-01-02',
                        'thumbnailUrl': '/thumb/b', 'previewUrl': '/preview/b'},
        }
        fake = patch.object(slideshow, '_dir', return_value=self.state / 'slideshow')
        fake.start(); self.addCleanup(fake.stop)
        catalog = patch.object(slideshow, '_library_items', return_value=items)
        catalog.start(); self.addCleanup(catalog.stop)
        self.client = TestClient(app)

    def test_defaults_and_music_discovery(self):
        (self.music / 'song.mp3').write_bytes(b'fake-audio')
        (self.music / 'notes.txt').write_text('ignore me')
        response = self.client.get('/api/v1/archive/slideshow')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['config']['introTitle'], '周岁快乐')
        self.assertEqual(body['config']['revision'], 0)
        self.assertEqual(len(body['availableMusic']), 1)
        self.assertEqual(body['availableMusic'][0]['name'], 'song.mp3')
        # No explicit music choice yet; first available is offered.
        self.assertEqual(body['config']['musicUrl'], '/api/v1/archive/slideshow/music/song.mp3')
        self.assertFalse(body['config']['musicEnabled'])

    def test_save_and_order_roundtrip(self):
        payload = {
            'photoIds': ['b' * 24, 'a' * 24], 'intervalSeconds': 8,
            'kenBurns': False, 'musicEnabled': False, 'musicUrl': None,
            'introTitle': '宝贝周岁', 'introSubtitle': '2026',
            'outroTitle': '谢谢大家', 'outroSubtitle': '',
            'showIntro': True, 'showOutro': True, 'muted': True, 'revision': 0,
        }
        saved = self.client.put('/api/v1/archive/slideshow', json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()['revision'], 1)
        body = self.client.get('/api/v1/archive/slideshow').json()
        self.assertEqual(body['config']['photoIds'], ['b' * 24, 'a' * 24])
        self.assertEqual([item['id'] for item in body['items']], ['b' * 24, 'a' * 24])
        self.assertEqual(body['config']['introTitle'], '宝贝周岁')
        self.assertEqual(body['config']['intervalSeconds'], 8)
        self.assertFalse(body['config']['kenBurns'])

    def test_revision_conflict_and_invalid_ids(self):
        payload = {'photoIds': ['b' * 24], 'intervalSeconds': 6, 'kenBurns': True,
                   'musicEnabled': False, 'musicUrl': None,
                   'introTitle': 'x', 'introSubtitle': '', 'outroTitle': 'y',
                   'outroSubtitle': '', 'showIntro': True, 'showOutro': True,
                   'muted': True, 'revision': 5}
        self.assertEqual(self.client.put('/api/v1/archive/slideshow', json=payload).status_code, 409)
        payload['revision'] = 0
        payload['photoIds'] = ['not-a-valid-id', 'b' * 24, 'b' * 24]
        self.assertEqual(self.client.put('/api/v1/archive/slideshow', json=payload).status_code, 200)
        body = self.client.get('/api/v1/archive/slideshow').json()
        self.assertEqual(body['config']['photoIds'], ['b' * 24])

    def test_catalog_and_music_serving_is_path_safe(self):
        body = self.client.get('/api/v1/archive/slideshow/catalog').json()
        self.assertEqual(len(body['photos']), 2)
        (self.music / 'track.m4a').write_bytes(b'audio')
        served = self.client.get('/api/v1/archive/slideshow/music/track.m4a')
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.headers['content-type'], 'audio/mp4')
        self.assertIn('bytes', served.headers.get('accept-ranges', ''))
        self.assertEqual(self.client.get('/api/v1/archive/slideshow/music/..%2Fsecret.mp3').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/archive/slideshow/music/notes.txt').status_code, 404)

    def test_corrupt_config_falls_back_to_defaults(self):
        path = self.state / 'slideshow' / 'config.json'
        path.write_text('{not json', encoding='utf-8')
        body = self.client.get('/api/v1/archive/slideshow').json()
        self.assertEqual(body['config']['photoIds'], [])
        self.assertEqual(body['config']['introTitle'], '周岁快乐')


if __name__ == '__main__':
    unittest.main()
