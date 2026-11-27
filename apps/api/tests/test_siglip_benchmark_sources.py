"""Base benchmark dataset isolation; synthetic fixtures/Mock only, no models/network."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import benchmark_siglip as base


class SiglipBenchmarkSourceTests(unittest.TestCase):
    def fixture(self, root, count=3):
        root.mkdir(parents=True, exist_ok=True)
        records = []
        for index in range(count):
            path = root / f'fixture-{index}.jpg'
            Image.new('RGB', (48, 32), (30 + 60 * index, 140, 170)).save(path)
            records.append({'filename': path.name, 'title': 'synthetic fixture',
                            'source_url': 'https://www.pexels.com/photo/test/', 'license': 'Pexels License',
                            'license_url': 'https://www.pexels.com/license/', 'source_credit': 'Fixture / Pexels',
                            'tags': ['synthetic'], 'sha256': sha256(path.read_bytes()).hexdigest()})
        manifest = root / 'manifest.json'
        base.dump(manifest, records)
        return manifest, records

    def test_new_defaults_isolate_growth_from_historical_results(self):
        args = base.parse_args([])
        self.assertEqual(args.manifest, (base.ROOT / 'data/benchmarks/growth-sample-photos/manifest.json').resolve())
        self.assertEqual(args.results_dir, (base.ROOT / 'data/benchmarks/results/growth-base').resolve())
        self.assertNotEqual(args.results_dir, base.ROOT / 'data/benchmarks/results')
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            base.parse_args(['--sizes', '512'])  # Base stays 224/384, not Giant.

    def test_manifest_metadata_has_exact_hashes_and_photo_order(self):
        with TemporaryDirectory() as tmp:
            manifest, records = self.fixture(Path(tmp))
            paths, selected, identity = base.sample_set(manifest)
            self.assertEqual(selected, records)
            self.assertEqual(paths, [(manifest.parent / record['filename']).resolve() for record in records])
            self.assertEqual(identity['manifest_path'], str(manifest.resolve()))
            self.assertEqual(identity['manifest_sha256'], sha256(manifest.read_bytes()).hexdigest())
            self.assertEqual(identity['sample_files'], [record['filename'] for record in records])
            self.assertEqual(identity['sample_sha256'], [record['sha256'] for record in records])
            self.assertEqual(base.sample_files(manifest), (paths, records))

    def test_strings_wrappers_missing_provenance_or_sha_are_rejected(self):
        with TemporaryDirectory() as tmp:
            manifest, records = self.fixture(Path(tmp), 1)
            bad_records = [['fixture-0.jpg'], {'samples': records}, []]
            for field in ('source_url', 'license', 'license_url', 'source_credit', 'sha256', 'tags'):
                item = dict(records[0])
                item.pop(field)
                bad_records.append([item])
            for value in bad_records:
                with self.subTest(value=value), patch.object(base, 'download') as network:
                    base.dump(manifest, value)
                    with self.assertRaises(ValueError):
                        base.sample_files(manifest)
                    network.assert_not_called()

    def test_relative_paths_cannot_fall_back_to_project_or_escape(self):
        for filename in ('../private.jpg', '/private.jpg', 'D:/private.jpg', 'sources\\private.jpg'):
            with self.subTest(filename=filename), TemporaryDirectory() as tmp:
                manifest, records = self.fixture(Path(tmp), 1)
                records[0]['filename'] = filename
                base.dump(manifest, records)
                with self.assertRaisesRegex(ValueError, 'outside authorized'):
                    base.sample_files(manifest)

    def test_missing_changed_and_duplicate_files_never_download(self):
        for mode in ('missing', 'changed', 'duplicate'):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp, patch.object(base, 'download') as network:
                manifest, records = self.fixture(Path(tmp), 1)
                source = manifest.parent / records[0]['filename']
                if mode == 'missing':
                    source.unlink()  # Explicitly test-owned temporary fixture.
                elif mode == 'changed':
                    source.write_bytes(b'changed')
                else:
                    base.dump(manifest, records * 2)
                with self.assertRaises(ValueError):
                    base.sample_files(manifest)
                network.assert_not_called()

    def test_identity_rejects_different_manifest_hashes_paths_photo_hashes_or_order(self):
        with TemporaryDirectory() as tmp:
            manifest, _ = self.fixture(Path(tmp))
            _, _, identity = base.sample_set(manifest)
            base.assert_same_samples(identity, deepcopy(identity))
            for field in ('manifest_path', 'manifest_sha256', 'sample_files', 'sample_sha256'):
                other = deepcopy(identity)
                other[field] = list(reversed(other[field])) if isinstance(other[field], list) else other[field] + 'different'
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'cross-dataset'):
                    base.assert_same_samples(identity, other)
            legacy = {'sample_files': identity['sample_files']}
            with self.assertRaisesRegex(ValueError, 'identity missing'):
                base.assert_same_samples(identity, legacy)

    def test_same_photos_but_changed_manifest_provenance_is_not_silently_comparable(self):
        with TemporaryDirectory() as tmp:
            manifest, records = self.fixture(Path(tmp))
            _, _, first = base.sample_set(manifest)
            records[0]['source_credit'] = 'Updated attribution / Pexels'
            base.dump(manifest, records)
            _, _, second = base.sample_set(manifest)
            self.assertEqual(first['sample_sha256'], second['sample_sha256'])
            with self.assertRaisesRegex(ValueError, 'cross-dataset'):
                base.assert_same_samples(first, second)

    def test_vector_comparisons_also_require_same_model_revision_and_dimension(self):
        with TemporaryDirectory() as tmp:
            manifest, _ = self.fixture(Path(tmp))
            _, _, identity = base.sample_set(manifest)
            reference = {**identity, 'revision': 'fixed-checkpoint', 'size': 224, 'embedding_dim': 768}
            base.assert_comparable_results(reference, dict(reference))
            for field, value in (('revision', 'other'), ('size', 384), ('embedding_dim', 1536)):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'vector comparison rejected'):
                    base.assert_comparable_results(reference, {**reference, field: value})

    def test_child_propagates_manifest_and_results_dir_without_real_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'results/worker.json'
            manifest = root / 'public/manifest.json'
            results = root / 'results'
            def fake_popen(command, **kwargs):
                target = Path(command[command.index('--output') + 1])
                base.dump(target, {'status': 'ok'})
                ns = time.time_ns() + 1_000_000
                os.utime(target, ns=(ns, ns))
                process = Mock()
                process.wait.return_value = 0
                return process
            with patch.object(base.subprocess, 'Popen', side_effect=fake_popen) as process, redirect_stdout(StringIO()):
                result = base.child(['--worker', 'benchmark'], output, 10, manifest=manifest, results_dir=results)
            command = process.call_args.args[0]
            self.assertEqual(command[command.index('--manifest') + 1], str(manifest.resolve()))
            self.assertEqual(command[command.index('--results-dir') + 1], str(results.resolve()))
            self.assertEqual(result['status'], 'ok')
            self.assertIsNot(process.call_args.kwargs['stdout'], base.subprocess.PIPE)

    def test_fresh_success_json_is_rejected_when_owned_worker_exits_nonzero(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'worker.json'
            def fake_popen(command, **kwargs):
                base.dump(output, {'status': 'ok', 'proof': 'fresh but not a successful exit'})
                ns = time.time_ns() + 1_000_000
                os.utime(output, ns=(ns, ns))
                process = Mock()
                process.wait.return_value = 9
                return process
            with patch.object(base.subprocess, 'Popen', side_effect=fake_popen), redirect_stdout(StringIO()):
                result = base.child(['--worker', 'benchmark'], output, 10,
                                    manifest=root / 'manifest.json', results_dir=root)
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['exit_code'], 9)
            self.assertIn('exited nonzero', result['error'])
            self.assertEqual(result['rejected_worker_result']['status'], 'ok')
            self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['status'], 'failed')

    def test_main_dispatch_passes_both_paths_to_every_worker_and_report(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / 'explicit-old-public/manifest.json'
            results = root / 'isolated-results'
            with patch.object(base, 'child', return_value={'status': 'ok'}) as child, patch.object(base, 'report') as report:
                base.main(['--export', '--benchmark', '--retrieval', '--report', '--sizes', '224', '384',
                           '--devices', 'CPU', '--batches', '1', '--manifest', str(manifest), '--results-dir', str(results)])
            self.assertEqual(child.call_count, 6)
            for invocation in child.call_args_list:
                self.assertEqual(invocation.kwargs, {'manifest': manifest.resolve(), 'results_dir': results.resolve()})
                self.assertEqual(invocation.args[1].parent, results.resolve())
            report.assert_called_once_with(manifest.resolve(), results.resolve(), [224, 384], ['CPU'], [1])

    def test_worker_dispatch_records_sources_and_keeps_exit_strategy_without_native_import(self):
        for worker in ('export', 'benchmark', 'retrieval'):
            with self.subTest(worker=worker), TemporaryDirectory() as tmp:
                root = Path(tmp)
                manifest, _ = self.fixture(root / 'public')
                _, _, identity = base.sample_set(manifest)
                results = root / 'results'
                output = root / 'worker.json'
                with patch.object(base, worker, return_value={'status': 'ok', **identity}) as backend, \
                     patch.object(base.os, '_exit', side_effect=SystemExit(0)), redirect_stdout(StringIO()), self.assertRaises(SystemExit):
                    base.main(['--worker', worker, '--manifest', str(manifest), '--results-dir', str(results),
                               '--output', str(output), '--sizes', '224', '--devices', 'CPU', '--batches', '1'])
                self.assertIn(manifest.resolve(), backend.call_args.args)
                saved = json.loads(output.read_text(encoding='utf-8'))
                self.assertEqual(saved['manifest_sha256'], identity['manifest_sha256'])
                self.assertEqual(saved['sample_sha256'], identity['sample_sha256'])
                self.assertEqual(saved['sample_files'], identity['sample_files'])
                self.assertEqual(saved['results_dir'], str(results.resolve()))
                self.assertIn('teardown', saved['worker_exit_strategy'])

    def test_retrieval_rejects_foreign_baseline_before_importing_native_libraries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, _ = self.fixture(root / 'public')
            _, _, identity = base.sample_set(manifest)
            results = root / 'results'
            base.dump(results / 'siglip-224-CPU-b1.json', {'status': 'ok', **identity, 'manifest_sha256': 'b' * 64})
            with patch.dict(sys.modules, {'openvino': None, 'numpy': None, 'transformers': None}):
                with self.assertRaisesRegex(ValueError, 'cross-dataset'):
                    base.retrieval(224, manifest, results)

    def test_report_uses_actual_sample_count_versions_parameters_and_filters_other_dataset(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, _ = self.fixture(root / 'public')
            _, _, identity = base.sample_set(manifest)
            results = root / 'results'
            stats = {'throughput_images_s': 123.45, 'per_image_median_ms': 2, 'per_image_p95_ms': 3}
            record = {'status': 'ok', **identity, 'repo': 'google/siglip2-base-patch16-224', 'revision': 'fixture-revision',
                      'unique_public_photos': 3, 'warmup_batches': 7, 'steady_repetitions': 5,
                      'batches_per_repeat': 3, 'padded_images_per_repeat': 0,
                      'versions': {'python': 'fixture-python', 'openvino': 'fixture-ov'},
                      'pure_infer': stats, 'end_to_end': stats, 'compile_s': .2, 'first_infer_s': .3,
                      'memory': {'process_peak_rss_bytes': 1024}, 'config': {'INFERENCE_PRECISION_HINT': 'f32'}}
            base.dump(results / 'siglip-224-CPU-b1.json', record)
            base.dump(results / 'siglip-224-GPU-b1.json', {**record, 'manifest_sha256': 'other-dataset', 'compile_s': 999999})
            historical = root / 'historical'
            historical.mkdir()
            sentinel = historical / 'siglip-summary.md'
            sentinel.write_text('do not overwrite historical report', encoding='utf-8')
            with patch.object(base, 'RESULTS', historical), redirect_stdout(StringIO()):
                path = base.report(manifest, results, [224], ['CPU', 'GPU'], [1])
            text = path.read_text(encoding='utf-8')
            self.assertEqual(path, results / 'siglip-summary.md')
            for value in ('3 张', 'warmup=7', 'repeats=5', 'fixture-python', 'fixture-ov', 'fixture-revision', '123.45'):
                self.assertIn(value, text)
            self.assertIn('cross-dataset', text)
            self.assertNotIn('999999', text)
            self.assertNotIn('16张NASA', text)
            self.assertNotIn('正式3轮', text)
            self.assertEqual(sentinel.read_text(encoding='utf-8'), 'do not overwrite historical report')

    def test_report_does_not_treat_untracked_legacy_success_as_current_measurement(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, _ = self.fixture(root / 'public')
            results = root / 'results'
            base.dump(results / 'siglip-224-CPU-b1.json', {'status': 'ok', 'sample_files': ['old-nasa.jpg']})
            with redirect_stdout(StringIO()):
                output = base.report(manifest, results, [224], ['CPU'], [1])
            text = output.read_text(encoding='utf-8')
            self.assertIn('尚无来源身份匹配的成功实测', text)
            self.assertIn('identity missing', text)

    def test_queries_cover_growth_activities_not_space(self):
        self.assertEqual(len(base.GROWTH_QUERIES), 8)
        joined = ' '.join(base.GROWTH_QUERIES)
        for keyword in ('爬行', '学步', '穿鞋', '积木', '阅读', '画画', '泡泡', '生日'):
            self.assertIn(keyword, joined)
        for keyword in ('NASA', '宇航员', '火箭', '月球'):
            self.assertNotIn(keyword, joined)


if __name__ == '__main__':
    unittest.main()
