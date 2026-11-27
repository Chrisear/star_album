"""Synthetic-only geography coverage: never uses a configured/real photo library."""
import hashlib
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from app.library.config import LibraryConfig
from app.library.geography import index_places, parse_gps, place_id
from app.library.store import Store, WorkerBusy, validate_schema
from app.services.place_catalog import (
    APPLICATION_ID, DEMO_SOURCE_ID, MAX_PLACE_ID, SIDECAR_NAME, PlaceCatalogError,
    attach_place_catalog, create_place_schema, readonly_place_uri, validate_place_schema,
)


class GeographyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'synthetic-originals'
        self.source.mkdir()
        self.config = LibraryConfig('synthetic-family', self.source, self.root / 'data')
        self.store = Store(self.config)
        self.sidecar = self.config.data_dir / SIDECAR_NAME

    def add_photo(self, name='a.jpg', latitude=None, longitude=None, active=1, source_id=None, gps=None):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        exif = Image.Exif()
        if latitude is not None:
            def dms(value):
                total = round(abs(value) * 3600 * 1000000)
                degrees, remainder = divmod(total, 3600 * 1000000)
                minutes, microseconds = divmod(remainder, 60 * 1000000)
                return IFDRational(degrees), IFDRational(minutes), IFDRational(microseconds, 1000000)
            gps = {1: 'N' if latitude >= 0 else 'S', 2: dms(latitude),
                   3: 'E' if longitude >= 0 else 'W', 4: dms(longitude)}
        if gps is not None:
            exif[34853] = gps
        with Image.new('RGB', (12, 8), 'orange') as image:
            image.save(path, exif=exif)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        identifier = name
        with self.store.connect() as db:
            db.execute('INSERT INTO photos VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (identifier, source_id or self.config.source_id, name, name,
                        path.stat().st_size, path.stat().st_mtime_ns, digest, 12, 8,
                        None, None, 'thumbnails/test.jpg', 'previews/test.jpg', active, 'test', 'test'))
        return path, identifier, digest

    def projection(self, source_id=None):
        db = sqlite3.connect(self.config.database.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
        self.addCleanup(db.close)
        db.execute('CREATE TEMP TABLE legacy_source(id TEXT)')
        db.execute('INSERT INTO legacy_source VALUES(?)', (source_id or self.config.source_id,))
        attached = attach_place_catalog(db, self.config.data_dir)
        return db, attached

    def side_rows(self, table):
        with closing(sqlite3.connect(self.sidecar)) as db:
            return db.execute('SELECT * FROM ' + table).fetchall()

    def test_missing_sidecar_is_empty_unknown_and_does_not_create_files(self):
        self.add_photo(latitude=0, longitude=0)
        before = set(self.config.data_dir.iterdir())
        db, attached = self.projection()
        self.assertFalse(attached)
        self.assertEqual(db.execute('SELECT * FROM place_assignments').fetchall(), [])
        self.assertEqual(db.execute('SELECT * FROM places').fetchall(), [(0, '未记录地点', None, None, None)])
        self.assertEqual(set(self.config.data_dir.iterdir()), before)
        self.assertFalse(self.sidecar.exists())

    def test_real_exif_zero_is_valid_and_original_and_main_are_unchanged(self):
        path, _, _ = self.add_photo(latitude=0, longitude=0)
        original = path.read_bytes()
        main = self.config.database.read_bytes()
        original_mtime = path.stat().st_mtime_ns
        main_mtime = self.config.database.stat().st_mtime_ns
        result = index_places(self.config)
        self.assertEqual((result['located'], result['exif'], result['unlocated']), (1, 1, 0))
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(path.stat().st_mtime_ns, original_mtime)
        self.assertEqual(self.config.database.read_bytes(), main)
        self.assertEqual(self.config.database.stat().st_mtime_ns, main_mtime)
        with self.store.connect() as db:
            validate_schema(db)
        db, attached = self.projection()
        self.assertTrue(attached)
        point = db.execute('SELECT latitude,longitude,coordinate_source FROM places WHERE id>0').fetchone()
        self.assertEqual(point, (0., 0., 'exif'))
        self.assertEqual(len(db.execute('SELECT * FROM place_assignments').fetchall()), 1)

    def test_north_south_east_west_and_bad_values(self):
        self.assertEqual(parse_gps({1: b'S', 2: (12, 30, 0), 3: 'W', 4: (45, 15, 0)}), (-12.5, -45.25))
        self.assertEqual(parse_gps({1: 'N', 2: (90, 0, 0), 3: 'E', 4: (180, 0, 0)}), (90, 180))
        valid = {1: 'N', 2: (0, 0, 0), 3: 'E', 4: (0, 0, 0)}
        bad = [{}, None, {**valid, 1: 'X'}, {**valid, 3: 'e'},
               {**valid, 2: (90, 0, 1)}, {**valid, 4: (181, 0, 0)},
               {**valid, 2: (-1, 0, 0)}, {**valid, 2: (1, 60, 0)},
               {**valid, 4: (1, 0, 60)}, {**valid, 2: (math.inf, 0, 0)},
               {**valid, 4: (math.nan, 0, 0)}, {**valid, 2: ('0', 0, 0)},
               {**valid, 2: (1, 2)}, {**valid, 3: b'\xff'}]
        for value in bad:
            with self.subTest(value=value):
                self.assertIsNone(parse_gps(value))

    def test_missing_and_bad_gps_are_cached_without_source_access(self):
        self.add_photo('absent.jpg')
        self.add_photo('bad.jpg', gps={1: 'X', 2: (1, 2, 3), 3: 'E', 4: (1, 2, 3)})
        first = index_places(self.config)
        self.assertEqual((first['unlocated'], first['read'], first['errors']), (2, 2, 0))
        with patch('app.library.geography._safe_original', side_effect=AssertionError('must not read source')):
            second = index_places(self.config)
        self.assertEqual((second['reused'], second['read'], second['unlocated']), (2, 0, 2))
        self.assertEqual([row[3:] for row in self.side_rows('photo_locations')],
                         [(0, None, None, None), (0, None, None, None)])

    def test_demo_requires_exact_public_source_even_for_empty_mapping(self):
        for mapping in ({}, {'a.jpg': {'label': 'Demo', 'latitude': 1, 'longitude': 2}}):
            with self.assertRaises(ValueError):
                index_places(self.config, mapping)
        self.assertFalse(self.sidecar.exists())

    def test_public_demo_points_and_exif_priority_and_demo_refresh(self):
        self.config = replace(self.config, source_id=DEMO_SOURCE_ID)
        self.add_photo('real.jpg', latitude=31.2, longitude=121.5)
        self.add_photo('demo.jpg')
        demos = {name: dict(label='Public sample location', latitude=48.85, longitude=2.35)
                 for name in ('real.jpg', 'demo.jpg')}
        result = index_places(self.config, demos)
        self.assertEqual((result['exif'], result['demo'], result['located']), (1, 1, 2))
        db, _ = self.projection()
        self.assertEqual({r[0] for r in db.execute('SELECT coordinate_source FROM places WHERE id>0')}, {'exif', 'demo'})
        demos['demo.jpg'] = dict(label='Another public sample', latitude=0, longitude=0)
        with patch('app.library.geography._safe_original', side_effect=AssertionError('must use cache')):
            result = index_places(self.config, demos)
        self.assertEqual((result['reused'], result['read'], result['exif'], result['demo']), (2, 0, 1, 1))
        rows = {r[1]: r for r in self.side_rows('photo_locations')}
        self.assertEqual(rows['demo.jpg'][4:], (0., 0., 'demo'))
        self.assertAlmostEqual(rows['real.jpg'][4], 31.2)
        self.assertEqual(rows['real.jpg'][-1], 'exif')
        # Removing optional demo metadata must not leave fake points behind.
        result = index_places(self.config)
        self.assertEqual((result['demo'], result['unlocated']), (0, 1))

    def test_changed_hash_reextracts_only_changed_photo(self):
        self.add_photo('first.jpg', latitude=10, longitude=20)
        self.add_photo('second.jpg', latitude=30, longitude=40)
        index_places(self.config)
        with self.store.connect() as db:
            db.execute("UPDATE photos SET content_hash='new-hash' WHERE id='first.jpg'")
        result = index_places(self.config)
        self.assertEqual((result['read'], result['reused'], result['exif']), (1, 1, 2))
        self.assertEqual({r[1]: r[2] for r in self.side_rows('photo_locations')}['first.jpg'], 'new-hash')

    def test_active_hash_and_source_filters_and_aggregate_recomputed_at_read(self):
        self.add_photo('a.jpg', latitude=10.001, longitude=20.001)
        self.add_photo('b.jpg', latitude=10.009, longitude=20.009)
        self.add_photo('inactive.jpg', latitude=50, longitude=50, active=0)
        self.add_photo('other-source.jpg', latitude=60, longitude=60, source_id='other')
        result = index_places(self.config)
        self.assertEqual((result['total'], result['places']), (2, 1))
        with self.store.connect() as db:
            db.execute("UPDATE photos SET content_hash='stale' WHERE id='b.jpg'")
        db, _ = self.projection()
        self.assertEqual(db.execute('SELECT photo_id FROM place_assignments').fetchall(), [('a.jpg',)])
        latitude, longitude = db.execute('SELECT latitude,longitude FROM places WHERE id>0').fetchone()
        self.assertAlmostEqual(latitude, 10.001)
        self.assertAlmostEqual(longitude, 20.001)
        other, _ = self.projection('other')
        self.assertEqual(other.execute('SELECT * FROM place_assignments').fetchall(), [])
        self.assertEqual(other.execute('SELECT id FROM places').fetchall(), [(0,)])
        with self.store.connect() as writable:
            writable.execute('UPDATE photos SET active=0')
        # Reader sees its immutable main snapshot; a newly opened projection sees current active state.
        fresh, _ = self.projection()
        self.assertEqual(fresh.execute('SELECT id FROM places').fetchall(), [(0,)])

    def test_source_collisions_are_composite_and_never_leak(self):
        self.add_photo(latitude=10, longitude=20)
        index_places(self.config)
        with closing(sqlite3.connect(self.sidecar)) as db, db:
            row = db.execute('SELECT * FROM photo_locations').fetchone()
            db.execute('INSERT INTO photo_locations VALUES(?,?,?,?,?,?,?)', ('other',) + row[1:])
            place = db.execute('SELECT * FROM places WHERE id>0').fetchone()
            db.execute('INSERT INTO places VALUES(?,?,?,?,?,?)', ('other',) + place[1:])
        db, _ = self.projection()
        self.assertEqual(db.execute('SELECT photo_id FROM place_assignments').fetchall(), [('a.jpg',)])
        foreign, _ = self.projection('other')
        self.assertEqual(foreign.execute('SELECT * FROM place_assignments').fetchall(), [])

    def test_inactive_cache_does_not_contribute_to_rebuilt_aggregate(self):
        self.add_photo('a.jpg', latitude=10.001, longitude=20.001)
        self.add_photo('b.jpg', latitude=10.009, longitude=20.009)
        index_places(self.config)
        with self.store.connect() as db:
            db.execute("UPDATE photos SET active=0 WHERE id='b.jpg'")
        result = index_places(self.config)
        self.assertEqual((result['total'], result['reused'], result['places']), (1, 1, 1))
        self.assertEqual(len(self.side_rows('photo_locations')), 2)
        self.assertAlmostEqual([r for r in self.side_rows('places') if r[1]][0][3], 10.001)

    def test_readonly_attach_cannot_write_main_or_sidecar_and_preserves_bytes(self):
        self.add_photo(latitude=-33.8, longitude=151.2)
        index_places(self.config)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (self.config.database, self.sidecar)}
        names = set(self.config.data_dir.iterdir())
        db, _ = self.projection()
        with self.assertRaises(sqlite3.OperationalError):
            db.execute('DELETE FROM main.photos')
        with self.assertRaises(sqlite3.OperationalError):
            db.execute('DELETE FROM place_snapshot.photo_locations')
        db.close()
        self.assertEqual(set(self.config.data_dir.iterdir()), names)
        for path in (self.config.database, self.sidecar):
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before[path.name])

    def test_foreign_corrupt_or_extended_schema_is_rejected_without_changes(self):
        self.sidecar.write_bytes(b'not sqlite')
        before = self.sidecar.read_bytes()
        with self.assertRaises(PlaceCatalogError):
            self.projection()
        with self.assertRaises(PlaceCatalogError):
            index_places(self.config)
        self.assertEqual(self.sidecar.read_bytes(), before)
        self.sidecar.unlink()
        with closing(sqlite3.connect(self.sidecar)) as db, db:
            db.execute('CREATE TABLE places(id INTEGER)')
        before = self.sidecar.read_bytes()
        with self.assertRaises(PlaceCatalogError):
            self.projection()
        self.assertEqual(self.sidecar.read_bytes(), before)
        self.sidecar.unlink()
        index_places(self.config)
        with closing(sqlite3.connect(self.sidecar)) as db, db:
            db.execute('CREATE INDEX unexpected ON places(label)')
        before = self.sidecar.read_bytes()
        with self.assertRaises(PlaceCatalogError):
            self.projection()
        with self.assertRaises(PlaceCatalogError):
            index_places(self.config)
        self.assertEqual(self.sidecar.read_bytes(), before)

    def test_owned_schema_checks_constraints_types_and_versions(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        create_place_schema(db)
        validate_place_schema(db)
        self.assertEqual(db.execute('PRAGMA application_id').fetchone()[0], APPLICATION_ID)
        for values in [('x', 1, 'bad', 91., 1., 'exif'), ('x', 1, 'bad', 0., 0., 'fake'),
                       ('x', 0, 'bad', 0., 0., 'exif'), ('x', 1, 'bad', None, None, None)]:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('INSERT INTO places VALUES(?,?,?,?,?,?)', values)
        db.execute('PRAGMA user_version=2')
        with self.assertRaises(PlaceCatalogError):
            validate_place_schema(db)

    def test_grid_boundaries_no_collision_zero_reserved_dateline(self):
        points = [(lat, lon) for lat in (-90, -89.98, 0, 89.98, 90) for lon in (-180, -179.98, 0, 179.98)]
        ids = {place_id(lat, lon) for lat, lon in points}
        self.assertEqual(len(ids), len(points))
        self.assertTrue(all(0 < number <= MAX_PLACE_ID < 10 ** 10 for number in ids))
        self.assertEqual(place_id(0, 180), place_id(0, -180))
        self.assertEqual(place_id(0, 0) + 1, place_id(0, 0.02))
        self.assertEqual(place_id(0, 0) + 18001, place_id(0.02, 0))
        for values in ((91, 0), (0, 181), (math.nan, 0), (0, math.inf)):
            with self.assertRaises(ValueError):
                place_id(*values)

    def test_dateline_average_does_not_move_to_greenwich(self):
        self.add_photo('east.jpg', latitude=10, longitude=180)
        self.add_photo('west.jpg', latitude=10, longitude=-180)
        result = index_places(self.config)
        self.assertEqual(result['places'], 1)
        db, _ = self.projection()
        self.assertAlmostEqual(abs(db.execute('SELECT longitude FROM places WHERE id>0').fetchone()[0]), 180.)

    def test_escape_paths_and_unreadable_originals_are_not_cached(self):
        path, _, _ = self.add_photo()
        with self.store.connect() as db:
            db.execute("UPDATE photos SET relative_path='../outside.jpg'")
        result = index_places(self.config)
        self.assertEqual((result['errors'], result['located'], result['unlocated']), (1, 0, 1))
        self.assertEqual(self.side_rows('photo_locations'), [])
        with self.store.connect() as db:
            db.execute("UPDATE photos SET relative_path='a.jpg'")
        with patch('app.library.geography.read_exif_gps', side_effect=OSError('unavailable')):
            result = index_places(self.config)
        self.assertEqual(result['errors'], 1)
        self.assertEqual(self.side_rows('photo_locations'), [])
        self.assertTrue(path.is_file())

    def test_symlink_escape_is_not_followed(self):
        self.add_photo()
        outside = self.root / 'outside.jpg'
        with Image.new('RGB', (2, 2)) as image:
            image.save(outside)
        link = self.source / 'link.jpg'
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest('Host does not grant symlink creation')
        with self.store.connect() as db:
            db.execute("UPDATE photos SET relative_path='link.jpg'")
        with patch('app.library.geography.read_exif_gps', side_effect=AssertionError('must not open link target')):
            result = index_places(self.config)
        self.assertEqual(result['errors'], 1)

    def test_link_rejection_is_exercised_even_without_windows_symlink_privilege(self):
        self.add_photo()
        original_check = Path.is_symlink
        def linked(path):
            return path.name == 'a.jpg' or original_check(path)
        with patch.object(Path, 'is_symlink', autospec=True, side_effect=linked), \
                patch('app.library.geography.read_exif_gps', side_effect=AssertionError('must not read a link')):
            result = index_places(self.config)
        self.assertEqual(result['errors'], 1)
        self.assertEqual(self.side_rows('photo_locations'), [])

    def test_writer_lock_is_shared_with_existing_pipeline(self):
        from filelock import FileLock
        with FileLock(str(self.config.data_dir / 'worker.lock')):
            with self.assertRaises(WorkerBusy):
                index_places(self.config)
        self.assertFalse(self.sidecar.exists())

    def test_live_reader_uses_locks_and_static_wal_requires_checkpoint(self):
        index_places(self.config)
        with patch.dict(os.environ, {'PHOTO_LIBRARY_LIVE': '1'}):
            self.assertNotIn('immutable', readonly_place_uri(self.sidecar))
            db, _ = self.projection()
            self.assertEqual(db.execute('SELECT id FROM places').fetchall(), [(0,)])
            db.close()
        writer = sqlite3.connect(self.sidecar)
        self.addCleanup(writer.close)
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute("INSERT INTO places VALUES('extra',0,'Unknown',NULL,NULL,NULL)")
        writer.commit()
        with patch.dict(os.environ, {'PHOTO_LIBRARY_LIVE': '0'}):
            with self.assertRaises(PlaceCatalogError):
                readonly_place_uri(self.sidecar)
        with patch.dict(os.environ, {'PHOTO_LIBRARY_LIVE': '1'}):
            db, attached = self.projection()
            self.assertTrue(attached)
            db.close()
        writer.close()

    def test_reader_rejects_demo_coordinates_in_non_public_source(self):
        self.add_photo()
        index_places(self.config)
        with closing(sqlite3.connect(self.sidecar)) as db, db:
            db.execute('INSERT INTO places VALUES(?,?,?,?,?,?)',
                       (self.config.source_id, place_id(1, 2), 'wrong demo', 1., 2., 'demo'))
            db.execute('UPDATE photo_locations SET place_id=?,latitude=1,longitude=2,coordinate_source=\'demo\'',
                       (place_id(1, 2),))
        db, _ = self.projection()
        self.assertEqual(db.execute('SELECT * FROM place_assignments').fetchall(), [])
        self.assertEqual(db.execute('SELECT id FROM places').fetchall(), [(0,)])

    def test_reader_accepts_minimal_main_fixture_and_requires_single_source(self):
        with closing(sqlite3.connect(self.sidecar)) as side, side:
            create_place_schema(side)
            side.execute('INSERT INTO places VALUES(?,?,?,?,?,?)', ('s', 1, 'GPS', 0., 0., 'exif'))
            side.execute('INSERT INTO photo_locations VALUES(?,?,?,?,?,?,?)',
                         ('s', 'p', 'hash', 1, 0., 0., 'exif'))
        db = sqlite3.connect(':memory:', uri=True)
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE photos(id TEXT,source_id TEXT,content_hash TEXT,active INTEGER);"
                         "INSERT INTO photos VALUES('p','s','hash',1);"
                         "CREATE TEMP TABLE legacy_source(id TEXT); INSERT INTO legacy_source VALUES('s');")
        self.assertTrue(attach_place_catalog(db, self.config.data_dir))
        self.assertEqual(db.execute('SELECT * FROM place_assignments').fetchall(), [('p', 'hash', 1)])
        invalid = sqlite3.connect(':memory:')
        self.addCleanup(invalid.close)
        invalid.executescript("CREATE TEMP TABLE legacy_source(id TEXT);"
                              "INSERT INTO legacy_source VALUES('s'),('other');")
        with self.assertRaises(PlaceCatalogError):
            attach_place_catalog(invalid, self.config.data_dir)

    def test_reader_module_has_no_optional_import_dependencies(self):
        script = ("import sys; from app.services import place_catalog; "
                  "assert not any(x in sys.modules for x in ('fastapi','numpy','PIL','torch','sentence_transformers'))")
        subprocess.run([sys.executable, '-c', script], check=True)


if __name__ == '__main__':
    unittest.main()
