"""Synthetic deployed-library contract tests; no Honey files are opened or changed."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.api import archive, growth_events, routes
from app.core.config import settings
from app.main import app
from app.services.legacy_catalog import load_library, safe_media
from fastapi import HTTPException


def stable_id(name):
    return hashlib.sha256(('family-photos\0' + name).encode()).hexdigest()[:32]


class LegacyContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / 'library'
        self.data.mkdir()
        self.config = self.root / 'library.json'
        self.config.write_text(json.dumps({'source_id': 'family-photos', 'data_dir': 'library',
                                          'source_root': '/unavailable/photos'}), encoding='utf8')
        self.ids = [stable_id('first.jpg'), stable_id('second.jpg'), stable_id('unknown.jpg')]
        self.db = self.data / 'library.sqlite3'
        with sqlite3.connect(self.db) as db:
            db.executescript('''
                CREATE TABLE photos(id TEXT PRIMARY KEY, source_id TEXT, relative_path TEXT,
                    title TEXT, taken_at TEXT, thumbnail_path TEXT, preview_path TEXT,
                    active INTEGER, indexed_at TEXT, content_hash TEXT);
                CREATE TABLE embeddings(photo_id TEXT, model_key TEXT, vector BLOB, content_hash TEXT);
                CREATE TABLE clusters(id TEXT PRIMARY KEY, source_id TEXT, label TEXT, model_key TEXT);
                CREATE TABLE cluster_members(cluster_id TEXT, photo_id TEXT, score REAL);
            ''')
            for i, identifier in enumerate(self.ids):
                db.execute('INSERT INTO photos(id,source_id,relative_path,title,taken_at,thumbnail_path,preview_path,active,indexed_at) VALUES (?,?,?,?,?,?,?,?,?)',
                           (identifier, 'family-photos', str(i)+'.jpg', 'Photo '+str(i),
                            '2024-03-0'+str(i+1)+'T12:00:00' if i < 2 else None,
                            'thumbnails/'+identifier+'.jpg', 'previews/'+identifier+'.jpg', 1, '2025-01-01'))
                for folder in ('thumbnails', 'previews'):
                    (self.data / folder).mkdir(exist_ok=True)
                    (self.data / folder / (identifier+'.jpg')).write_bytes(b'\xff\xd8fixture\xff\xd9')
            db.execute('UPDATE photos SET thumbnail_path=? WHERE id=?', ('../outside.jpg', self.ids[2]))
            db.execute('INSERT INTO photos(id,source_id,relative_path,title,taken_at,thumbnail_path,preview_path,active,indexed_at) VALUES (?,?,?,?,?,?,?,?,?)',
                       ('f'*32, 'other-source', 'other.jpg', 'Other', None, '', '', 1, '2025'))
            db.execute('INSERT INTO photos(id,source_id,relative_path,title,taken_at,thumbnail_path,preview_path,active,indexed_at) VALUES (?,?,?,?,?,?,?,?,?)',
                       ('e'*32, 'family-photos', 'inactive.jpg', 'Inactive', None, '', '', 0, '2025'))
            db.executemany('INSERT INTO clusters VALUES (?,?,?,?)', [
                ('cluster-original-a', 'family-photos', '原有分组 A', 'clip-original@revision'),
                ('cluster-original-b', 'family-photos', '原有分组 B', 'clip-original@revision')])
            db.executemany('INSERT INTO cluster_members VALUES (?,?,?)', [
                ('cluster-original-a', self.ids[0], .98), ('cluster-original-a', self.ids[1], .95),
                ('cluster-original-b', self.ids[0], .9)])
            db.execute("UPDATE photos SET content_hash='current-hash'")
            db.executemany('INSERT INTO embeddings VALUES (?,?,?,?)',
                           [(identifier, 'clip-original@revision', b'vector', 'current-hash')
                            for identifier in self.ids])
        self.original = self.db.read_bytes()
        self.original_stat = self.db.stat().st_mtime_ns
        self.test_settings = replace(settings, archive_dir=self.root/'archive',
                                     growth_database_path=self.root/'growth'/'growth.sqlite3',
                                     library_config_path=self.config)
        self.patches = [patch.object(module, 'settings', self.test_settings)
                        for module in (archive, growth_events, routes)]
        for item in self.patches:
            item.start()
        self.client = TestClient(app)  # no unrelated core database startup needed
        # Simulate a read-only bind mount on POSIX; mode=ro is asserted separately everywhere.
        self.db.chmod(0o444)

    def tearDown(self):
        self.client.close()
        for item in reversed(self.patches):
            item.stop()
        self.db.chmod(0o666)
        self.temp.cleanup()

    def get(self, endpoint):
        response = self.client.get('/api/v1'+endpoint)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_groups_ids_membership_and_no_fabricated_metadata(self):
        timeline = self.get('/archive/groups?view=timeline')
        self.assertTrue(timeline['available'])
        self.assertEqual(timeline['model'], 'clip-original@revision')
        self.assertFalse(timeline['demo'])
        self.assertEqual({x['id']: x['count'] for x in timeline['groups']}, {'2024-03': 2, 'unknown': 1})
        groups = self.get('/archive/groups?view=themes')['groups']
        self.assertEqual({x['id']: x['count'] for x in groups}, {'cluster-original-a': 2, 'cluster-original-b': 1})
        self.assertEqual(groups[0]['label'], '原有分组 A')
        members = self.get('/archive/photos?view=themes&group=cluster-original-a&limit=1')
        self.assertEqual(members['nextOffset'], 1)
        self.assertEqual(members['photos'][0]['id'], self.ids[1])
        self.assertEqual(self.get('/archive/photos?view=themes&group=cluster-original-b')['photos'][0]['id'], self.ids[0])
        self.assertEqual(self.get('/archive/photos?view=timeline&group=unknown')['photos'][0]['id'], self.ids[2])
        self.assertEqual(self.get('/archive/groups?view=places')['groups'][0]['label'], '未记录地点')
        self.assertEqual({p['id'] for p in self.get('/archive/ring-sample')}, set(self.ids))
        self.assertEqual(self.get('/archive/photos/'+self.ids[0]+'/next?relation=themes')['id'], self.ids[1])
        self.assertIsNone(self.get('/archive/photos/'+self.ids[0]+'/next?relation=places'))
        self.assertEqual(self.client.get('/api/v1/archive/media/'+'f'*32+'/thumb').status_code, 404)
        self.assertEqual(self.db.read_bytes(), self.original)
        self.assertEqual(self.db.stat().st_mtime_ns, self.original_stat)
        with archive.read_catalog() as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("UPDATE main.photos SET title='MUTATED'")

    def test_stale_or_wrong_model_embeddings_are_not_cluster_members(self):
        # Arrange an updated photo with stale vectors and a separate obsolete-model cluster.
        self.db.chmod(0o666)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE embeddings SET content_hash='old-hash' WHERE photo_id=?", (self.ids[1],))
            db.execute('INSERT INTO clusters VALUES (?,?,?,?)',
                       ('cluster-obsolete', 'family-photos', 'Obsolete model', 'obsolete-model'))
            db.execute('INSERT INTO cluster_members VALUES (?,?,?)', ('cluster-obsolete', self.ids[0], .99))
        self.db.chmod(0o444)
        before = self.db.read_bytes()
        groups = self.get('/archive/groups?view=themes')
        self.assertEqual({group['id']: group['count'] for group in groups['groups']},
                         {'cluster-original-a': 1, 'cluster-original-b': 1})
        self.assertEqual(groups['model'], 'clip-original@revision')
        self.assertEqual([photo['id'] for photo in self.get(
            '/archive/photos?view=themes&group=cluster-original-a')['photos']], [self.ids[0]])
        self.assertEqual(self.get('/archive/photos?view=themes&group=cluster-obsolete')['photos'], [])
        self.assertIsNone(self.get('/archive/photos/'+self.ids[0]+'/next?relation=themes'))
        self.assertEqual(self.get('/photos/'+self.ids[0]+'/related'), [])
        self.assertEqual(self.get('/photos/'+self.ids[1]+'/related'), [])
        self.assertEqual(len(self.get('/archive/ring-sample')), 3)  # photos remain browsable
        with archive.read_catalog() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM theme_groups').fetchone()[0], 2)
        self.assertEqual(self.db.read_bytes(), before)

    def test_checkpointed_wal_header_opens_without_sidecar_writes(self):
        self.db.chmod(0o666)
        connection = sqlite3.connect(self.db)
        try:
            self.assertEqual(connection.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            connection.execute("UPDATE photos SET title=title")
            connection.commit()
            connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        finally:
            connection.close()
        wal = Path(str(self.db)+'-wal')
        shm = Path(str(self.db)+'-shm')
        self.assertFalse(wal.exists())
        self.assertFalse(shm.exists())
        before = self.db.read_bytes()
        self.assertEqual(before[18:20], b'\x02\x02')  # WAL journal mode persists in DB header
        self.db.chmod(0o444)
        self.data.chmod(0o555)
        try:
            self.assertTrue(self.get('/archive/groups?view=themes')['available'])
            self.assertEqual(len(self.get('/archive/ring-sample')), 3)
            with archive.read_catalog() as db:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("UPDATE main.photos SET title='forbidden'")
            self.assertEqual(self.db.read_bytes(), before)
            self.assertFalse(wal.exists())
            self.assertFalse(shm.exists())
        finally:
            self.data.chmod(0o755)

    def test_nonempty_wal_without_shm_is_rejected(self):
        wal = Path(str(self.db)+'-wal')
        wal.write_bytes(b'unpublished-wal')
        response = self.client.get('/api/v1/archive/groups?view=themes')
        self.assertEqual(response.status_code, 503)
        self.assertIn('SHM', response.json()['detail'])
        self.assertEqual(self.db.read_bytes(), self.original)
        self.assertFalse(Path(str(self.db)+'-shm').exists())

    def test_media_and_path_safety(self):
        for size in ('thumb', 'preview'):
            response = self.client.get('/api/v1/archive/media/'+self.ids[0]+'/'+size)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'image/jpeg')
            self.assertEqual(response.content, b'\xff\xd8fixture\xff\xd9')
        library = load_library(self.config)
        outside = self.root/'outside.jpg'
        outside.write_bytes(b'secret')
        self.assertEqual(self.client.get('/api/v1/archive/media/'+self.ids[2]+'/thumb').status_code, 404)
        for value in ('../outside.jpg', '..\\outside.jpg', str(outside), '/etc/passwd',
                      'C:\\secret.jpg', '//server/share.jpg', 'thumbnails/missing.jpg',
                      'thumbnails/x.svg', 'bad\x00.jpg'):
            with self.subTest(value=value), self.assertRaises(HTTPException):
                safe_media(library, value)
        link = self.data/'thumbnails'/'escape.jpg'
        try:
            link.symlink_to(outside)
        except OSError:
            pass  # Windows may lack symlink privilege
        else:
            with self.assertRaises(HTTPException):
                safe_media(library, 'thumbnails/escape.jpg')
        for identifier in ('a'*25, 'a'*31, 'A'*32, "' OR 1=1 --"):
            self.assertEqual(self.client.get('/api/v1/archive/media/'+identifier+'/thumb').status_code, 404)

    def test_growth_save_restart_event_crud_and_readonly(self):
        identifier = self.ids[0]
        self.assertEqual(self.client.put('/api/v1/archive/growth/'+identifier).status_code, 200)
        self.assertTrue(self.get('/archive/growth')[0]['available'])
        self.assertEqual(self.get('/archive/growth/events')['events'], [])
        body = {'title': '成长', 'date': '2024-03-01', 'photoIds': self.ids[:2], 'coverPhotoId': identifier}
        response = self.client.post('/api/v1/archive/growth/events', json=body)
        self.assertEqual(response.status_code, 200, response.text)
        event = response.json()
        self.client.close()
        self.client = TestClient(app)  # new client + all database connections reopened
        events = self.get('/archive/growth/events')['events']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['photos'][0]['id'], identifier)
        self.assertTrue(events[0]['photos'][0]['available'])
        self.assertEqual(self.get('/archive/growth')[0]['id'], identifier)
        environment = dict(os.environ, PHOTO_LIBRARY_CONFIG=str(self.config),
                           ALBUM_ARCHIVE_DIR=str(self.test_settings.archive_dir),
                           ALBUM_GROWTH_DB=str(self.test_settings.growth_database_path))
        restarted = subprocess.run([sys.executable, '-B', '-c',
            'import json; from app.api.archive import growth; '
            'from app.api.growth_events import list_events; '
            'print(json.dumps({"growth": growth(), "events": list_events()}))'],
            env=environment, check=True, capture_output=True, text=True)
        persisted = json.loads(restarted.stdout)
        self.assertEqual(persisted['growth'][0]['id'], identifier)
        self.assertEqual(persisted['events']['events'][0]['id'], event['id'])
        self.assertTrue(persisted['events']['events'][0]['photos'][0]['available'])
        body.update(title='更新', revision=event['revision'])
        response = self.client.put('/api/v1/archive/growth/events/'+event['id'], json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.put('/api/v1/archive/growth/events/'+event['id'], json=body).status_code, 409)
        self.assertEqual(self.client.delete('/api/v1/archive/growth/events/'+event['id']+'?revision=2').status_code, 200)
        self.assertEqual(self.get('/archive/growth/events')['events'], [])
        self.assertEqual(self.client.delete('/api/v1/archive/growth/'+identifier).status_code, 200)
        self.assertEqual(self.get('/archive/growth'), [])
        self.assertEqual(self.db.read_bytes(), self.original)
        self.assertEqual(self.db.stat().st_mtime_ns, self.original_stat)
        self.assertFalse(Path(str(self.db)+'-wal').exists())

    def test_growth_refuses_library_destination(self):
        for destination in (self.db, self.data/'growth.sqlite3'):
            with patch.object(archive, 'settings', replace(self.test_settings, growth_database_path=destination)):
                self.assertEqual(self.client.put('/api/v1/archive/growth/'+self.ids[0]).status_code, 503)
        self.assertEqual(self.db.read_bytes(), self.original)

    def test_configuration_aliases_and_camel_case(self):
        camel = self.root/'camel.json'
        camel.write_text(json.dumps({'sourceId': 'family-photos', 'dataDir': 'library'}), encoding='utf8')
        self.assertEqual(load_library(camel).data_dir, self.data.resolve())
        for name in ('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG'):
            environment = {key: value for key, value in os.environ.items()
                           if key not in ('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG')}
            environment[name] = str(self.config)
            process = subprocess.run([sys.executable, '-B', '-c',
                'from app.core.config import settings; print(settings.library_config_path)'],
                env=environment, check=True, capture_output=True, text=True)
            self.assertEqual(Path(process.stdout.strip()), self.config)

    def test_missing_library_preserves_saved_growth(self):
        identifier = self.ids[0]
        self.assertEqual(self.client.put('/api/v1/archive/growth/'+identifier).status_code, 200)
        missing = self.root/'missing.json'
        missing.write_text(json.dumps({'source_id': 'family-photos', 'data_dir': 'missing'}), encoding='utf8')
        with patch.object(archive, 'settings', replace(self.test_settings, library_config_path=missing)):
            self.assertFalse(self.get('/archive/groups')['available'])
            self.assertFalse(self.get('/archive/growth')[0]['available'])
            self.assertEqual(self.client.get('/api/v1/archive/ring-sample').status_code, 404)

    def test_legacy_scene_and_filters(self):
        scene = self.get('/scene')
        self.assertEqual(scene['source'], 'library')
        self.assertEqual({p['id'] for p in scene['entities']}, set(self.ids))
        self.assertEqual({p['id'] for p in self.get('/photos')}, set(self.ids))
        related = self.get('/photos/'+self.ids[0]+'/related')
        self.assertEqual(related[0]['entity']['id'], self.ids[1])
        self.assertEqual(self.get('/clusters')[0]['id'], 'cluster-original-a')
        self.assertEqual(self.get('/timeline')[0]['key'], '2024-03')

    def test_map_groups_publish_only_matching_gps_and_keep_unlocated_album(self):
        from app.services.place_catalog import create_place_schema, SIDECAR_NAME
        sidecar=self.data/SIDECAR_NAME
        with closing(sqlite3.connect(sidecar)) as db:
            create_place_schema(db)
            db.execute('INSERT INTO places VALUES (?,?,?,?,?,?)',('family-photos',1,'公园',30.27,120.15,'exif'))
            db.execute('INSERT INTO places VALUES (?,?,?,?,?,?)',('family-photos',2,'旧位置',39.9,116.4,'exif'))
            for identifier in self.ids[:2]:
                db.execute('INSERT INTO photo_locations VALUES (?,?,?,?,?,?,?)',('family-photos',identifier,'current-hash',1,30.27,120.15,'exif'))
            db.execute('INSERT INTO photo_locations VALUES (?,?,?,?,?,?,?)',('family-photos',self.ids[2],'stale-hash',2,39.9,116.4,'exif'))
            db.commit()
        original=sidecar.read_bytes()
        groups=self.get('/archive/groups?view=places')['groups']
        located=next(group for group in groups if group['id']=='1')
        self.assertEqual((located['count'],located['latitude'],located['longitude'],located['coordinateSource']),(2,30.27,120.15,'exif'))
        unknown=next(group for group in groups if group['id']=='0')
        self.assertEqual(unknown['count'],1)
        self.assertIsNone(unknown['latitude'])
        self.assertIsNone(unknown['longitude'])
        self.assertNotIn('2',{group['id'] for group in groups})
        photos=self.get('/archive/photos?view=places&group=1')['photos']
        self.assertEqual({photo['id'] for photo in photos},set(self.ids[:2]))
        self.assertEqual(sidecar.read_bytes(),original)
        self.assertEqual(self.db.read_bytes(),self.original)

    def test_missing_place_sidecar_does_not_invent_coordinates(self):
        groups=self.get('/archive/groups?view=places')['groups']
        self.assertEqual(len(groups),1)
        self.assertEqual(groups[0]['count'],3)
        self.assertIsNone(groups[0]['latitude'])
        self.assertIsNone(groups[0]['longitude'])

    def test_modern_archive_takes_precedence_and_24_character_ids(self):
        archive_dir = self.test_settings.archive_dir
        archive_dir.mkdir()
        identifier, key = 'a'*24, 'b'*64
        with sqlite3.connect(archive_dir/'album.sqlite3') as db:
            db.executescript('''
                CREATE TABLE photos(id TEXT, title TEXT, taken_at TEXT, month TEXT, place INTEGER, theme INTEGER, media_key TEXT);
                CREATE TABLE places(id INTEGER, label TEXT);
                CREATE TABLE info(model TEXT, generated_at TEXT, is_demo INTEGER, event_rebuild_id TEXT);
                CREATE TABLE event_drafts(id TEXT, date TEXT, place_label TEXT);
                CREATE TABLE event_draft_photos(event_id TEXT, photo_id TEXT, title TEXT, taken_at TEXT, position INTEGER);
            ''')
            db.execute('INSERT INTO photos VALUES (?,?,?,?,?,?,?)', (identifier, 'New', '2024-01-01', '2024-01', 0, 1, key))
            db.execute('INSERT INTO info VALUES (?,?,?,?)', ('modern-model', '2025-02-01', 0, ''))
        media_dir = archive_dir/'media'
        media_dir.mkdir()
        (media_dir/(key+'-360.webp')).write_bytes(b'modern-webp')
        self.assertEqual(self.get('/archive/groups?view=themes')['groups'][0]['id'], '1')
        self.assertEqual(self.get('/archive/photos?view=themes&group=1')['photos'][0]['id'], identifier)
        self.assertEqual(self.client.get('/api/v1/archive/media/'+identifier+'/thumb').content, b'modern-webp')
        self.assertEqual(self.client.put('/api/v1/archive/growth/'+identifier).status_code, 200)
        self.assertEqual(self.get('/archive/growth')[0]['id'], identifier)
        self.assertEqual(self.db.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()
