import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'photos'
        self.source.mkdir()
        self.config_path = self.root / 'library.json'
        self.config_path.write_text(json.dumps({
            'source_id': 'family', 'source_root': str(self.source),
            'data_dir': str(self.root / 'data'), 'similarity_threshold': 0.85,
        }), encoding='utf-8')

    def image(self, name='a.jpg', color='red'):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (200, 100), color).save(path)
        return path

    def worker(self):
        from app.library.config import load_config
        from app.library.pipeline import Pipeline
        return Pipeline(load_config(self.config_path))

    def test_incremental_scan_and_missing_source_preserves_database(self):
        self.image()
        worker = self.worker()
        first = worker.index()
        self.assertEqual(first['indexed'], 1)
        second = worker.index()
        self.assertEqual(second['unchanged'], 1)
        self.assertEqual(worker.store.stats()['photos'], 1)
        self.source.rename(self.root / 'offline')
        with self.assertRaises(OSError):
            worker.index()
        self.assertEqual(worker.store.stats()['photos'], 1)

    def test_corrupt_photo_is_recorded_and_scan_continues(self):
        self.image()
        (self.source / 'bad.jpg').write_bytes(b'not a photo')
        result = self.worker().index()
        self.assertEqual(result['indexed'], 1)
        self.assertEqual(result['errors'], 1)

    def test_exif_orientation_and_dimensions(self):
        image = Image.new('RGB', (200, 100), 'blue')
        exif = Image.Exif()
        exif[274] = 6
        exif[36867] = '2020:01:02 03:04:05'
        image.save(self.source / 'rotated.jpg', exif=exif)
        worker = self.worker()
        worker.index()
        photo = worker.store.photos()[0]
        self.assertEqual((photo['width'], photo['height']), (100, 200))
        self.assertEqual(photo['taken_at'], '2020-01-02T03:04:05')
        with Image.open(worker.config.data_dir / photo['thumbnail_path']) as thumb:
            self.assertEqual(thumb.size, (100, 200))

    def test_removed_files_are_hidden_but_originals_never_modified(self):
        path = self.image()
        self.image('remaining.jpg')
        before = path.read_bytes()
        worker = self.worker()
        worker.index()
        self.assertEqual(before, path.read_bytes())
        path.unlink()
        worker.index()
        self.assertEqual(worker.store.stats()['photos'], 1)

    def test_embedding_reuse_and_real_cluster_membership(self):
        self.image('a.jpg', 'red')
        self.image('b.jpg', 'red')
        self.image('c.jpg', 'blue')
        worker = self.worker()
        worker.index()

        class Encoder:
            model_key = 'test-model-v1'
            calls = 0

            def encode(self, paths):
                self.calls += len(paths)
                rows = []
                for path in paths:
                    with Image.open(path) as image:
                        red, _, blue = image.getpixel((0, 0))
                        rows.append([1., 0.] if red > blue else [0., 1.])
                return np.array(rows, dtype=np.float32)

        encoder = Encoder()
        self.assertEqual(worker.embed(encoder)['embedded'], 3)
        worker.embed(encoder)
        self.assertEqual(encoder.calls, 3)
        result = worker.cluster(model_key=encoder.model_key)
        self.assertEqual(result['clusters'], 2)
        self.assertEqual(sorted(x['size'] for x in worker.store.clusters()), [1, 2])
        first = worker.store.clusters()
        worker.cluster(model_key=encoder.model_key)
        self.assertEqual(first, worker.store.clusters())

    def test_relocating_source_preserves_ids(self):
        self.image()
        worker = self.worker()
        worker.index()
        first = worker.store.photos()[0]['id']
        moved = self.root / 'new-mount'
        self.source.rename(moved)
        data = json.loads(self.config_path.read_text())
        data['source_root'] = str(moved)
        self.config_path.write_text(json.dumps(data))
        worker = self.worker()
        worker.index()
        self.assertEqual(worker.store.photos()[0]['id'], first)

    def test_limited_scan_does_not_hide_unvisited_photos(self):
        self.image('a.jpg')
        self.image('b.jpg')
        worker = self.worker()
        worker.index()
        worker.index(limit=1)
        self.assertEqual(worker.store.stats()['photos'], 2)

    def test_changed_file_invalidates_embeddings_and_clusters(self):
        self.image()
        worker = self.worker()
        worker.index()

        class Encoder:
            model_key = 'test-model-v1'
            def encode(self, paths):
                return np.array([[1., 0.] for _ in paths])

        worker.embed(Encoder())
        worker.cluster(model_key=Encoder.model_key)
        self.assertEqual(len(worker.store.clusters()), 1)
        self.image(color='blue')
        worker.index()
        self.assertEqual(worker.store.clusters(), [])
        with worker.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM embeddings').fetchone()[0], 0)

    def test_single_writer_lock_and_restart(self):
        from filelock import FileLock
        from app.library.store import WorkerBusy
        worker = self.worker()
        with FileLock(str(worker.config.data_dir / 'worker.lock')):
            with self.assertRaises(WorkerBusy):
                worker.index()
        self.image()
        self.assertEqual(worker.index()['indexed'], 1)

    def test_inaccessible_subtree_does_not_reconcile_removals(self):
        from unittest.mock import patch
        worker = self.worker()
        self.image()
        worker.index()
        def broken_walk(_):
            raise OSError('Subdirectory unavailable')
            yield
        with patch('app.library.pipeline.walk_source', broken_walk):
            with self.assertRaises(OSError):
                worker.index()
        self.assertEqual(worker.store.stats()['photos'], 1)

    def test_transient_file_read_failure_keeps_last_valid_cache(self):
        from unittest.mock import patch
        self.image()
        worker = self.worker()
        worker.index()
        # Force refresh, then simulate SMB failure while reading the photo.
        with worker.store.connect() as db:
            db.execute('UPDATE photos SET mtime_ns=0')
        with patch('app.library.pipeline.digest', side_effect=OSError('SMB disconnected')):
            result = worker.index()
        self.assertEqual(result['errors'], 1)
        self.assertEqual(worker.store.stats()['photos'], 1)

    def test_representative_change_invalidates_entire_group(self):
        self.image('a.jpg')
        self.image('b.jpg')
        worker = self.worker()
        worker.index()
        class Encoder:
            model_key = 'test-model-v1'
            def encode(self, paths):
                return np.array([[1., 0.] for _ in paths])
        worker.embed(Encoder())
        worker.cluster(model_key=Encoder.model_key)
        representative = worker.store.clusters()[0]['representative_id']
        photo = worker.store.photo(representative)
        self.image(photo['relative_path'], 'blue')
        worker.index()
        self.assertEqual(worker.store.clusters(), [])
        self.assertEqual(worker.store.photos(ready_only=True), [])

    def test_empty_existing_source_is_not_treated_as_mass_deletion(self):
        path = self.image()
        worker = self.worker()
        worker.index()
        path.unlink()
        with self.assertRaises(OSError):
            worker.index()
        self.assertEqual(worker.store.stats()['photos'], 1)

    def test_derivative_size_change_regenerates_cached_images(self):
        from dataclasses import replace
        from app.library.pipeline import Pipeline
        self.image()
        worker = self.worker()
        worker.index()
        small = Pipeline(replace(worker.config, thumbnail_size=64, preview_size=128))
        self.assertEqual(small.index()['indexed'], 1)
        photo = small.store.photos()[0]
        with Image.open(small.config.data_dir / photo['thumbnail_path']) as thumbnail:
            self.assertEqual(max(thumbnail.size), 64)

    def test_media_rejects_unknown_ids_and_path_escape(self):
        from app.library.api import create_library_router
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        worker = self.worker()
        self.image()
        worker.index()
        app = FastAPI()
        app.include_router(create_library_router(worker.config), prefix='/api/v1')
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/v1/media/unknown/thumbnail').status_code, 404)
            self.assertEqual(client.get('/api/v1/photos').json(), [])
            photo = worker.store.photos()[0]
            response = client.get(f'/api/v1/media/{photo["id"]}/thumbnail')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'image/jpeg')
            self.assertEqual(client.get('/api/v1/scene').json()['source'], 'cache')
            self.assertEqual(client.get('/api/v1/clusters').json(), [])

    def test_ready_api_only_publishes_processed_photos_and_real_memberships(self):
        from app.library.api import create_library_router
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        self.image('a.jpg')
        self.image('b.jpg')
        worker = self.worker()
        worker.index()
        class Encoder:
            model_key = 'test-model-v1'
            def encode(self, paths):
                return np.array([[1., 0.] for _ in paths])
        worker.embed(Encoder())
        worker.cluster(model_key=Encoder.model_key)
        app = FastAPI()
        app.include_router(create_library_router(worker.config), prefix='/api/v1')
        with TestClient(app) as client:
            photos = client.get('/api/v1/photos').json()
            self.assertEqual(len(photos), 2)
            self.assertEqual(len(client.get('/api/v1/photos?limit=1&offset=1').json()), 1)
            self.assertEqual(client.get('/api/v1/photos?limit=0').status_code, 422)
            groups = client.get('/api/v1/clusters').json()
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0]['size'], 2)
            related = client.get(f'/api/v1/photos/{photos[0]["id"]}/related').json()
            self.assertEqual(len(related), 1)
            self.assertEqual(related[0]['relationType'], 'cluster')
            self.assertEqual(client.get('/api/v1/library/status').json()['ready'], 2)
            self.assertEqual(client.get('/api/v1/photos?cluster_id='+groups[0]['id']).status_code, 200)
            with worker.store.connect() as db:
                db.execute('UPDATE photos SET thumbnail_path=? WHERE id=?',
                           ('../secret.jpg', photos[0]['id']))
            self.assertEqual(client.get(photos[0]['thumbnailUrl']).status_code, 404)

    def test_status_missing_database_is_stdlib_only_and_does_not_initialize(self):
        import contextlib
        import io
        from unittest.mock import patch
        from app.library.cli import main
        from app.library.config import load_config
        config = load_config(self.config_path)
        # Even an unavailable photo source is irrelevant to status.
        self.source.rmdir()
        output = io.StringIO()
        with patch('app.library.store.Store', side_effect=AssertionError('status initialized Store')):
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(['status', '--config', str(self.config_path)]), 0)
        self.assertFalse(config.data_dir.exists())
        self.assertFalse(json.loads(output.getvalue())['initialized'])

    def test_status_existing_library_does_not_change_database_or_create_sidecars(self):
        from app.library.store import LibraryReader
        self.image()
        worker = self.worker()
        worker.index()
        database = worker.config.database
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in database.parent.iterdir() if p.is_file()}
        self.assertEqual(LibraryReader.status(worker.config)['photos'], 1)
        after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in database.parent.iterdir() if p.is_file()}
        self.assertEqual(before, after)

    def test_status_and_imports_work_without_any_site_packages(self):
        import subprocess
        import sys
        api = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, '-B', '-S', '-m', 'app.library.cli', 'status',
                                 '--config', str(self.config_path)], cwd=api, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)['initialized'])
        self.assertFalse((self.root / 'data').exists())

    def test_foreign_schema_is_rejected_without_altering_database(self):
        import sqlite3
        from app.library.config import load_config
        from app.library.pipeline import Pipeline
        from app.library.store import LibraryReader, SchemaConflict
        config = load_config(self.config_path)
        config.data_dir.mkdir()
        with sqlite3.connect(config.database) as db:
            # New project's demo DB has these conflicting names. Never ALTER/reuse it.
            db.execute('CREATE TABLE photos(id TEXT PRIMARY KEY, source_path TEXT)')
            db.execute("INSERT INTO photos VALUES('keep', 'original')")
        before = config.database.read_bytes()
        with self.assertRaises(SchemaConflict):
            Pipeline(config)
        with self.assertRaises(SchemaConflict):
            LibraryReader.status(config)
        self.assertEqual(config.database.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in config.data_dir.iterdir()), ['library.sqlite3'])

    def test_future_schema_is_rejected_without_resetting_version(self):
        import sqlite3
        from app.library.pipeline import Pipeline
        from app.library.store import SchemaConflict
        worker = self.worker()
        with worker.store.connect() as db:
            db.execute('PRAGMA user_version=42')
        before = worker.config.database.read_bytes()
        with self.assertRaises(SchemaConflict):
            Pipeline(worker.config)
        self.assertEqual(worker.config.database.read_bytes(), before)
        with sqlite3.connect(worker.config.database) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 42)

    def test_cli_reports_config_schema_partial_and_busy_exit_codes(self):
        import contextlib
        import io
        from filelock import FileLock
        from app.library.cli import main
        self.assertEqual(main(['status', '--config', str(self.root / 'missing.json')]), 3)
        worker = self.worker()
        with FileLock(str(worker.config.data_dir / 'worker.lock')):
            self.assertEqual(main(['index', '--config', str(self.config_path)]), 4)
        (self.source / 'bad.jpg').write_bytes(b'invalid')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['index', '--config', str(self.config_path)]), 2)
        with worker.store.connect() as db:
            db.execute('PRAGMA user_version=42')
        self.assertEqual(main(['status', '--config', str(self.config_path)]), 5)

    def test_config_aliases_relative_paths_and_pinned_revision(self):
        from unittest.mock import patch
        from app.library.config import load_config
        raw = json.loads(self.config_path.read_text())
        raw.update(source_root='photos', data_dir='data')
        self.config_path.write_text(json.dumps(raw))
        for alias in ('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG'):
            with patch.dict('os.environ', {alias: str(self.config_path)}, clear=True):
                config = load_config()
                self.assertEqual(config.source_root, self.source)
                self.assertEqual(config.data_dir, self.root / 'data')
        for invalid in ({'model_revision': 'main'}, {'batch_size': 1.5}, {'cpu_threads': True},
                        {'offline': 'false'}, {'data_dir': 'photos/cache'}):
            self.config_path.write_text(json.dumps(dict(raw, **invalid)))
            with self.assertRaises(ValueError):
                load_config(self.config_path)

    def test_explicit_empty_source_reconciliation(self):
        from dataclasses import replace
        from app.library.pipeline import Pipeline
        path = self.image()
        worker = self.worker()
        worker.index()
        path.unlink()
        result = Pipeline(replace(worker.config, allow_empty_source=True)).index()
        self.assertEqual(result['missing'], 1)
        self.assertEqual(worker.store.stats()['photos'], 0)

    def test_schema_initialization_obeys_writer_lock(self):
        from filelock import FileLock
        from app.library.config import load_config
        from app.library.pipeline import Pipeline
        from app.library.store import WorkerBusy
        config = load_config(self.config_path)
        config.data_dir.mkdir()
        with FileLock(str(config.data_dir / 'worker.lock')):
            with self.assertRaises(WorkerBusy):
                Pipeline(config)
        self.assertFalse(config.database.exists())

    def test_zero_nan_or_mismatched_fake_vectors_are_rejected(self):
        worker = self.worker()
        self.image()
        worker.index()
        for vectors in ([[0., 0.]], [[float('nan'), 1.]], [[1., 0.], [0., 1.]]):
            class Encoder:
                model_key = 'invalid-test-model'
                def encode(self, paths):
                    return np.asarray(vectors)
            with self.assertRaises(ValueError):
                worker.embed(Encoder())
        self.assertEqual(worker.store.stats()['embeddings'], 0)

    @unittest.skipUnless(__import__('os').name == 'nt', 'Windows entry points')
    def test_windows_status_uses_explicit_python_without_initialization(self):
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[3]
        command = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                   str(root / 'scripts/process-library.ps1'), '-Command', 'status',
                   '-PythonExe', sys.executable, '-Config', str(self.config_path)]
        result = subprocess.run(command, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertFalse(json.loads(result.stdout)['initialized'])
        self.assertFalse((self.root / 'data').exists())

    @unittest.skipUnless(__import__('os').name == 'nt', 'Windows entry points')
    def test_windows_setup_argument_errors_never_install_or_download(self):
        import subprocess
        root = Path(__file__).resolve().parents[3]
        base = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                str(root / 'scripts/process-library.ps1')]
        for args in (['-Command', 'status', '-InstallDependencies'],
                     ['-Command', 'status', '-DownloadModel'],
                     ['-Command', 'setup', '-Limit', '1']):
            result = subprocess.run(base + args, cwd=self.root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        self.assertFalse((self.root / 'data').exists())

    @unittest.skipUnless(__import__('os').name == 'nt', 'Windows entry points')
    def test_windows_bat_error_codes_and_config_forwarding(self):
        import os
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[3]
        cmd = os.environ.get('COMSPEC') or str(Path(os.environ['SystemRoot']) / 'System32/cmd.exe')
        for command, extra, expected in (
                ('status', '-Config "' + str(self.config_path) + '"', 0),
                # Explicit process no longer needs EnableAI. Missing config is
                # rejected before a model/runtime can run; never test live defaults.
                ('process', '-Config "' + str(self.root / 'missing.json') + '"', 3),
                ('process', '-Device CPU -Batch 2 -Limit 1 -Config "' + str(self.root / 'missing.json') + '"', 3),
                ('process', '-Batch -1', 2),
                ('ai-setup', '', 1),
                ('model-download', '', 1),
                ('library-export', '', 2),
                ('help', '', 0)):
            line = '"' + str(root / 'project.bat') + '" ' + command + ' -PythonExe "' + sys.executable + '" ' + extra
            result = subprocess.run(line, executable=cmd, shell=True, cwd=self.root,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        self.assertFalse((self.root / 'data').exists())

    def test_fake_clip_loader_pins_revision_cpu_and_offline_without_model_download(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from app.library.encoder import ClipEncoder
        worker = self.worker()
        constructor = Mock(return_value=object())
        torch = SimpleNamespace(set_num_threads=Mock())
        with patch.dict('sys.modules', {'torch': torch,
                                       'sentence_transformers': SimpleNamespace(SentenceTransformer=constructor)}):
            ClipEncoder(replace(worker.config, offline=True))._load()
        kwargs = constructor.call_args.kwargs
        self.assertEqual(kwargs['device'], 'cpu')
        self.assertEqual(kwargs['revision'], worker.config.model_revision)
        self.assertTrue(kwargs['local_files_only'])
        self.assertFalse(kwargs['trust_remote_code'])
        torch.set_num_threads.assert_called_once_with(worker.config.cpu_threads)


if __name__ == '__main__':
    unittest.main()
