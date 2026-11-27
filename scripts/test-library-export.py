"""Synthetic tests only; never opens a user's photo library."""
import hashlib
import importlib.util
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from filelock import FileLock, Timeout

spec = importlib.util.spec_from_file_location('library_export', Path(__file__).with_name('export-library.py'))
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)
sys.path.insert(0, str(exporter.ROOT / 'apps' / 'api'))
from app.services.place_catalog import DEMO_SOURCE_ID, SIDECAR_NAME, create_place_schema, validate_place_schema


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.library = self.root / 'library'
        self.library.mkdir()
        self.config = self.root / 'config.json'
        self.config.write_text(json.dumps({'source_id': 'test', 'data_dir': 'library'}))
        self.database = self.library / 'library.sqlite3'
        with sqlite3.connect(self.database) as db:
            db.execute('CREATE TABLE photos (source_id TEXT, active INT, thumbnail_path TEXT, preview_path TEXT)')
            db.execute("INSERT INTO photos VALUES ('test',1,'thumbnails/a.jpg','previews/a.jpg')")
        for folder in ('thumbnails', 'previews', 'models'):
            (self.library / folder).mkdir()
            (self.library / folder / 'a.jpg').write_bytes(b'private synthetic jpg')
        self.target = self.root / 'output.zip'

    def tearDown(self):
        self.tmp.cleanup()

    def places(self, source_id='test'):
        path = self.library / SIDECAR_NAME
        with closing(sqlite3.connect(path)) as db, db:
            create_place_schema(db)
            db.execute('INSERT INTO places VALUES(?,?,?,?,?,?)', (source_id, 1, 'GPS fixture', 0., 0., 'exif'))
            db.execute('INSERT INTO photo_locations VALUES(?,?,?,?,?,?,?)',
                       (source_id, 'synthetic-photo', 'synthetic-hash', 1, 0., 0., 'exif'))
        return path

    def public_source(self):
        self.config.write_text(json.dumps({'source_id': DEMO_SOURCE_ID, 'data_dir': 'library',
                                          'source_root': '/must-never-be-opened'}))
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('UPDATE photos SET source_id=?', (DEMO_SOURCE_ID,))

    def assert_manifest(self, archive):
        manifest = archive.read('MANIFEST_SHA256.txt').decode('utf8')
        for line in manifest.splitlines():
            digest, name = line.split('  ', 1)
            self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
        return manifest

    def test_consistent_wal_export_no_models_and_no_source_change(self):
        db = sqlite3.connect(self.database)
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute("UPDATE photos SET source_id='test'")
            db.commit()
            before = self.database.read_bytes()
            exporter.export_library(self.config, self.target)
            self.assertEqual(before, self.database.read_bytes())
        finally:
            db.close()
        with ZipFile(self.target) as z:
            self.assertIn('data/library/library.sqlite3', z.namelist())
            self.assertFalse(any('models' in n or 'config.json' in n or n.endswith('-wal') for n in z.namelist()))
            snapshot = self.root / 'snapshot.sqlite3'
            snapshot.write_bytes(z.read('data/library/library.sqlite3'))
            with sqlite3.connect(snapshot) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM photos').fetchone()[0], 1)
                self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
        with self.assertRaises(ValueError):
            exporter.export_library(self.config, self.target)

    def test_missing_sidecar_keeps_old_archive_members(self):
        exporter.export_library(self.config, self.target)
        with ZipFile(self.target) as archive:
            self.assertEqual(set(archive.namelist()), {
                'data/library/library.sqlite3', 'data/library/thumbnails/a.jpg', 'data/library/previews/a.jpg',
                'PRIVATE_README.txt', 'MANIFEST_SHA256.txt'})
            self.assert_manifest(archive)
        self.assertFalse((self.library / SIDECAR_NAME).exists())

    def test_sidecar_is_readonly_unchanged_and_checksummed_snapshot(self):
        sidecar = self.places()
        before = sidecar.read_bytes(), sidecar.stat().st_mtime_ns
        main_before = self.database.read_bytes()
        real_connect = sqlite3.connect
        source_connections = []
        def connect(database, *args, **kwargs):
            if isinstance(database, str) and database.startswith(sidecar.resolve().as_uri()):
                source_connections.append(database)
                self.assertIn('?mode=ro', database)
                self.assertTrue(kwargs.get('uri'))
            return real_connect(database, *args, **kwargs)
        with patch.object(exporter.sqlite3, 'connect', side_effect=connect):
            exporter.export_library(self.config, self.target)
        self.assertTrue(source_connections)
        self.assertEqual((sidecar.read_bytes(), sidecar.stat().st_mtime_ns), before)
        self.assertEqual(self.database.read_bytes(), main_before)
        with ZipFile(self.target) as archive:
            self.assertIn('data/library/' + SIDECAR_NAME, archive.namelist())
            self.assertIn('GPS', archive.read('PRIVATE_README.txt').decode())
            self.assertIn('data/library/' + SIDECAR_NAME, self.assert_manifest(archive))
            self.assertFalse(any(name.endswith(('-wal', '-shm', '-journal')) for name in archive.namelist()))
            snapshot = self.root / 'side-snapshot.sqlite3'
            snapshot.write_bytes(archive.read('data/library/' + SIDECAR_NAME))
            with closing(sqlite3.connect(snapshot)) as db:
                validate_place_schema(db)
                self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                self.assertEqual(db.execute('SELECT latitude,longitude FROM photo_locations').fetchall(), [(0., 0.)])

    def test_live_wal_sidecar_backup_includes_committed_rows_without_wal_members(self):
        sidecar = self.places()
        with closing(sqlite3.connect(sidecar)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute("INSERT INTO places VALUES('test',0,'Unknown',NULL,NULL,NULL)")
            db.commit()
            before = sidecar.read_bytes()
            exporter.export_library(self.config, self.target)
            self.assertEqual(sidecar.read_bytes(), before)
            with ZipFile(self.target) as archive:
                snapshot = self.root / 'wal-side-snapshot.sqlite3'
                snapshot.write_bytes(archive.read('data/library/' + SIDECAR_NAME))
                self.assertFalse(any(name.endswith(('-wal', '-shm')) for name in archive.namelist()))
                with closing(sqlite3.connect(snapshot)) as copied:
                    self.assertEqual(copied.execute('SELECT count(*) FROM places').fetchone()[0], 2)
                    self.assertEqual(copied.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
                self.assert_manifest(archive)

    def test_foreign_sidecar_sources_are_rejected_in_both_tables(self):
        sidecar = self.places()
        for table in ('places', 'photo_locations'):
            with self.subTest(table=table):
                with closing(sqlite3.connect(sidecar)) as db, db:
                    db.execute('UPDATE ' + table + " SET source_id='other'")
                before = sidecar.read_bytes()
                with self.assertRaises(ValueError):
                    exporter.export_library(self.config, self.target)
                self.assertFalse(self.target.exists())
                self.assertEqual(sidecar.read_bytes(), before)
                with closing(sqlite3.connect(sidecar)) as db, db:
                    db.execute('UPDATE ' + table + " SET source_id='test'")

    def test_bad_sidecar_schema_is_not_exported_or_mutated(self):
        sidecar = self.library / SIDECAR_NAME
        with closing(sqlite3.connect(sidecar)) as db:
            db.execute('CREATE TABLE places(id INTEGER)')
        before = sidecar.read_bytes()
        with self.assertRaises(ValueError):
            exporter.export_library(self.config, self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(sidecar.read_bytes(), before)

    def test_public_sample_attribution_is_validated_preserved_and_checksummed(self):
        self.public_source()
        attribution = self.library / exporter.ATTRIBUTION_NAME
        original = json.dumps([{'id': 'pexels-123', 'photographer': 'Public photographer',
                               'photo_url': 'https://www.pexels.com/photo/example-123/',
                               'license': 'https://www.pexels.com/license/',
                               'local_path': 'sample.jpg'}], ensure_ascii=False, indent=2).encode('utf8')
        attribution.write_bytes(original)
        self.places(DEMO_SOURCE_ID)
        exporter.export_library(self.config, self.target)
        self.assertEqual(attribution.read_bytes(), original)
        with ZipFile(self.target) as archive:
            self.assertEqual(archive.read('data/library/' + exporter.ATTRIBUTION_NAME), original)
            self.assertIn('data/library/' + exporter.ATTRIBUTION_NAME, self.assert_manifest(archive))

    def test_private_source_does_not_read_or_export_attribution(self):
        attribution = self.library / exporter.ATTRIBUTION_NAME
        attribution.write_bytes(b'not even valid JSON: must not be read')
        with patch.object(exporter, '_snapshot_attribution', side_effect=AssertionError('must not inspect private attribution')):
            exporter.export_library(self.config, self.target)
        with ZipFile(self.target) as archive:
            self.assertFalse(any(exporter.ATTRIBUTION_NAME in name for name in archive.namelist()))

    def test_invalid_public_attribution_fails_without_export(self):
        self.public_source()
        attribution = self.library / exporter.ATTRIBUTION_NAME
        for content in (b'not JSON', b'{}', b'[1]', b'[{"latitude":NaN}]'):
            with self.subTest(content=content):
                attribution.write_bytes(content)
                with self.assertRaises(ValueError):
                    exporter.export_library(self.config, self.target)
                self.assertFalse(self.target.exists())

    def test_resolved_escape_for_db_sidecar_attribution_and_companions_is_rejected(self):
        self.public_source()
        sidecar = self.places(DEMO_SOURCE_ID)
        attribution = self.library / exporter.ATTRIBUTION_NAME
        attribution.write_text('[]')
        outside = self.root / 'outside-file'
        outside.write_bytes(b'outside must not be read')
        companion = sidecar.with_name(sidecar.name + '-wal')
        real_resolve = Path.resolve
        # Exercise exactly the resolution that a symlink/junction escape produces,
        # without requiring Windows SeCreateSymbolicLinkPrivilege.
        for escaped in (self.database, sidecar, attribution, companion):
            with self.subTest(escaped=escaped.name):
                if escaped == companion:
                    companion.write_bytes(b'placeholder')
                def resolve(path, *args, **kwargs):
                    return outside if path == escaped else real_resolve(path, *args, **kwargs)
                with patch.object(Path, 'resolve', autospec=True, side_effect=resolve):
                    with self.assertRaises(ValueError):
                        exporter.export_library(self.config, self.target)
                self.assertFalse(self.target.exists())
        self.assertEqual(outside.read_bytes(), b'outside must not be read')

    def test_cli_still_requires_explicit_private_permission(self):
        result = subprocess.run([sys.executable, str(Path(__file__).with_name('export-library.py')),
                                 '--config', str(self.config), '--output', str(self.target)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'--include-private-data', result.stderr)
        self.assertFalse(self.target.exists())

    def test_worker_lock(self):
        with FileLock(str(self.library / 'worker.lock')):
            with self.assertRaises(Timeout):
                exporter.export_library(self.config, self.target)
        self.assertFalse(self.target.exists())

    def test_unsafe_media_and_other_sources_rejected(self):
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE photos SET thumbnail_path='../outside.jpg'")
        with self.assertRaises(ValueError):
            exporter.export_library(self.config, self.target)
        self.assertFalse(self.target.exists())
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE photos SET source_id='other'")
        with self.assertRaises(ValueError):
            exporter.export_library(self.config, self.target)


if __name__ == '__main__':
    unittest.main(verbosity=2)
