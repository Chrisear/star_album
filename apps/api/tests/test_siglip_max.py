"""Maximum SigLIP contract tests: tiny synthetic fixtures and mocks; NO native models/network."""
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import benchmark_siglip_max as maximum


class SiglipMaxTests(unittest.TestCase):
    def image_manifest(self, root, count=3):
        records = []
        for index in range(count):
            target = root / f'photo-{index}.jpg'
            Image.new('RGB', (40, 24), (30 + 60 * index, 120, 180)).save(target)
            records.append(dict(filename=target.name, title='synthetic fixture', source_credit='test fixture',
                                source_url='https://www.pexels.com/photo/test/',
                                download_url='https://images.pexels.com/test.jpeg', license='Pexels License',
                                license_url='https://www.pexels.com/license/', sha256=maximum.digest(target)))
        target = root / 'manifest.json'
        maximum.dump(target, records)
        return target, records

    def model_fixture(self, root):
        config = {'model_type': 'siglip', 'vision_config': {'hidden_size': 1536, 'num_hidden_layers': 40, 'image_size': 384},
                  'text_config': {'hidden_size': 1152, 'num_hidden_layers': 27, 'projection_size': 1536}}
        maximum.dump(root / 'config.json', config)
        shards = []
        for index in (1, 2):
            name = f'model-{index:05d}-of-00002.safetensors'
            header = json.dumps({f'weight_{index}': {'dtype': 'F32', 'shape': [1], 'data_offsets': [0, 4]}}).encode()
            (root / name).write_bytes(struct.pack('<Q', len(header)) + header + struct.pack('<f', .25))
            shards.append(name)
        maximum.dump(root / 'model.safetensors.index.json', {'weight_map': {f'weight_{i}': name for i, name in enumerate(shards)}})
        files = {name: {'bytes': (root / name).stat().st_size, 'sha256': maximum.digest(root / name)}
                 for name in ('config.json', 'model.safetensors.index.json', *shards)}
        for name in shards:
            files[name]['expected_lfs_sha256'] = files[name]['sha256']
        meta = {'repo': maximum.REPO, 'revision': maximum.REVISION, 'checkpoint_dtype': 'FP32',
                'requested_ir_dtype': 'FP32', 'integer_quantization': False, 'files': files}
        maximum.dump(root / 'deployment.json', meta)
        return meta, sum(files[name]['bytes'] for name in shards), shards

    def args(self, root):
        return SimpleNamespace(model_dir=root / 'model', manifest=root / 'manifest.json', results_dir=root,
                               count=None, warmup=2, repeats=3, timeout=10)

    def test_parent_module_has_no_top_level_native_imports(self):
        # Static guard; does not try importing Torch/OV into the API test interpreter.
        tree = ast.parse(Path(maximum.__file__).read_text(encoding='utf-8'))
        names = []
        for node in tree.body:
            if isinstance(node, ast.Import):
                names.extend(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.append(node.module.split('.')[0])
        self.assertTrue(set(names).isdisjoint({'torch', 'openvino', 'transformers', 'numpy', 'PIL', 'psutil'}))
        with patch.dict(os.environ, {'HF_HUB_OFFLINE': '0', 'TRANSFORMERS_OFFLINE': '0'}):
            maximum.force_offline()
            self.assertEqual(os.environ['HF_HUB_OFFLINE'], '1')
            self.assertEqual(os.environ['TRANSFORMERS_OFFLINE'], '1')

    def test_manifest_verifies_sha_and_remains_inside_manifest_directory(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, records = self.image_manifest(root)
            paths, selected = maximum.sample_files(manifest, 2)
            self.assertEqual(len(paths), 2)
            self.assertEqual(selected, records[:2])
            (root / records[0]['filename']).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed'):
                maximum.sample_files(manifest)
        for filename in ('../secret.jpg', 'C:/secret.jpg', '/secret.jpg', 'folder\\secret.jpg'):
            with self.subTest(filename=filename), TemporaryDirectory() as tmp:
                root = Path(tmp)
                manifest, records = self.image_manifest(root, 1)
                records[0]['filename'] = filename
                maximum.dump(manifest, records)
                with self.assertRaisesRegex(ValueError, 'escapes'):
                    maximum.sample_files(manifest)

    def test_manifest_requires_provenance_and_bounded_count(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, records = self.image_manifest(root, 1)
            with self.assertRaisesRegex(ValueError, '--count'):
                maximum.sample_files(manifest, 2)
            records[0]['source_credit'] = ''
            maximum.dump(manifest, records)
            with self.assertRaisesRegex(ValueError, 'attribution'):
                maximum.sample_files(manifest)

    def test_two_fp32_shards_fixed_revision_and_architecture(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta, shard_bytes, shards = self.model_fixture(root)
            with patch.object(maximum, 'SHARD_BYTES', shard_bytes), patch.object(maximum, 'PARAMETERS', 2), \
                    patch.object(maximum, 'OFFICIAL_SHARDS', {name:(meta['files'][name]['bytes'],meta['files'][name]['sha256']) for name in shards}):
                actual, config, weights = maximum.validate_model(root)
                self.assertEqual(actual, meta)
                self.assertEqual(weights['parameter_count'], 2)
                self.assertEqual(len(weights['shards']), 2)
                meta['repo'] = 'google/siglip2-base-patch16-384'
                maximum.dump(root / 'deployment.json', meta)
                with self.assertRaisesRegex(ValueError, 'giant-opt'):
                    maximum.validate_model(root)

    def test_shard_tampering_or_reduced_precision_is_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta, shard_bytes, shards = self.model_fixture(root)
            with patch.object(maximum, 'SHARD_BYTES', shard_bytes), patch.object(maximum, 'PARAMETERS', 2), \
                    patch.object(maximum, 'OFFICIAL_SHARDS', {name:(meta['files'][name]['bytes'],meta['files'][name]['sha256']) for name in shards}):
                target = root / shards[0]
                target.write_bytes(target.read_bytes().replace(b'F32', b'F16'))
                # Even if someone updates the local hash, source precision gate remains.
                meta['files'][shards[0]].update(sha256=maximum.digest(target), expected_lfs_sha256=maximum.digest(target))
                maximum.dump(root / 'deployment.json', meta)
                with self.assertRaisesRegex(ValueError, 'FP32'):
                    maximum.validate_model(root)

    def test_local_manifest_cannot_relabel_different_fp32_weights_as_official(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            meta,shard_bytes,shards=self.model_fixture(root)
            pinned={name:(meta['files'][name]['bytes'],meta['files'][name]['sha256']) for name in shards}
            target=root/shards[0]
            payload=bytearray(target.read_bytes());payload[-1]^=1;target.write_bytes(payload)
            meta['files'][shards[0]].update(sha256=maximum.digest(target),expected_lfs_sha256=maximum.digest(target))
            maximum.dump(root/'deployment.json',meta)
            with patch.object(maximum,'OFFICIAL_SHARDS',pinned),patch.object(maximum,'SHARD_BYTES',shard_bytes),patch.object(maximum,'PARAMETERS',2):
                with self.assertRaisesRegex(ValueError,'pinned official'):
                    maximum.validate_model(root)

    def test_production_shard_pins_match_the_fixed_official_checkpoint(self):
        self.assertEqual(sum(value[0] for value in maximum.OFFICIAL_SHARDS.values()),7487676408)
        self.assertEqual(maximum.OFFICIAL_SHARDS['model-00001-of-00002.safetensors'][1],'9f6da5ad2e3178b0c1197b740c9ffefee0bc733ee8759095a5ea8c4c845a3f4e')
        self.assertEqual(maximum.OFFICIAL_SHARDS['model-00002-of-00002.safetensors'][1],'06e64949dd7cafc4d278723533e2591145ae8e5616d2c0c5d8458de25ceede34')

    def test_loader_rejects_partial_or_randomly_initialized_checkpoint(self):
        model=Mock()
        model.parameters.return_value=[SimpleNamespace(numel=lambda:maximum.PARAMETERS)]
        model.eval.return_value=model
        factory=Mock()
        factory.from_pretrained.return_value=(model,{'missing_keys':[],'unexpected_keys':[],'mismatched_keys':[],'error_msgs':[]})
        self.assertIs(maximum.load_exact_checkpoint(factory,Path('offline-model'),'fp32-test'),model)
        kwargs=factory.from_pretrained.call_args.kwargs
        self.assertTrue(kwargs['local_files_only'])
        self.assertTrue(kwargs['use_safetensors'])
        self.assertTrue(kwargs['output_loading_info'])
        self.assertFalse(kwargs['trust_remote_code'])
        for field in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs'):
            factory.from_pretrained.return_value=(model,{field:['not an exact checkpoint load']})
            with self.assertRaisesRegex(ValueError,'no randomly initialized'):
                maximum.load_exact_checkpoint(factory,Path('offline-model'),'fp32-test')
        factory.from_pretrained.return_value=(model,{})
        model.parameters.return_value=[SimpleNamespace(numel=lambda:1)]
        with self.assertRaisesRegex(ValueError,'parameter count'):
            maximum.load_exact_checkpoint(factory,Path('offline-model'),'fp32-test')

    def test_official_processor_contract_and_rgb_fixres(self):
        processor = SimpleNamespace(size={'height': 384, 'width': 384}, resample=2,
                                    image_mean=[.5] * 3, image_std=[.5] * 3,
                                    do_resize=True, do_rescale=True, do_normalize=True, rescale_factor=1 / 255)
        maximum.validate_processor(processor)
        processor.size = {'height': 224, 'width': 224}
        with self.assertRaisesRegex(ValueError, 'FixRes384'):
            maximum.validate_processor(processor)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'gray.jpg'
            Image.new('L', (20, 10), 120).save(path)
            seen = {}
            def fake_processor(**kwargs):
                seen.update(kwargs)
                return {'pixel_values': 'synthetic pixels'}
            self.assertEqual(maximum.preprocess(fake_processor, [path]), 'synthetic pixels')
            self.assertEqual(seen['images'][0].mode, 'RGB')
            self.assertEqual(seen['return_tensors'], 'np')

    def test_fp32_storage_flag_and_cpu_gpu_npu_no_fallback(self):
        fake_ov = Mock()
        graph = object()
        maximum.save_fp32_ir(fake_ov, graph, Path('image.xml'))
        fake_ov.save_model.assert_called_once_with(graph, Path('image.xml'), compress_to_fp16=False)
        for device in ('CPU', 'GPU', 'NPU'):
            self.assertEqual(maximum.compile_config(device)['INFERENCE_PRECISION_HINT'], 'f32')
            compiled = Mock()
            compiled.get_property.return_value = 'f32'
            core = Mock()
            core.compile_model.return_value = compiled
            self.assertIs(maximum.compile_fp32(core, graph, device)[0], compiled)
            core.compile_model.assert_called_once()
            compiled.get_property.return_value = 'f16'
            with self.assertRaisesRegex(ValueError, 'no reduced-precision fallback'):
                maximum.compile_fp32(core, graph, device)

    def test_ir_precision_rejects_compressed_constants_or_quantization(self):
        def node(kind, dtype):
            value = Mock()
            value.get_type_name.return_value = kind
            value.get_output_element_type.return_value.to_string.return_value = dtype
            return value
        graph = Mock()
        graph.get_ops.return_value = [node('Constant', 'f32'), node('Constant', 'i64')]
        self.assertEqual(maximum.inspect_ir_precision(graph), ['f32', 'i64'])
        graph.get_ops.return_value = [node('Constant', 'f16')]
        with self.assertRaisesRegex(ValueError, 'floating'):
            maximum.inspect_ir_precision(graph)
        graph.get_ops.return_value = [node('Constant', 'f32'), node('FakeQuantize', 'f32')]
        with self.assertRaisesRegex(ValueError, 'Quantization'):
            maximum.inspect_ir_precision(graph)

    def test_padding_and_timing_accounting(self):
        groups = maximum.batch_groups(list(range(5)), 4)
        self.assertEqual(groups, [[0, 1, 2, 3], [4, 0, 1, 2]])
        result = maximum.stats([.1, .2, .3], 4)
        self.assertEqual(result['images_including_padding'], 12)
        self.assertAlmostEqual(result['throughput_images_s'], 20)
        self.assertAlmostEqual(result['per_image_median_ms'], 50)
        with self.assertRaises(ValueError):
            maximum.stats([0], 1)

    def test_stale_wrong_run_and_nonzero_success_results_are_rejected(self):
        for mode in ('stale', 'wrong-run', 'nonzero', 'fresh'):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                root = Path(tmp)
                output = root / 'worker.json'
                def popen(command, **kwargs):
                    run_id = command[command.index('--run-id') + 1]
                    maximum.dump(output, {'status': 'ok', 'run_id': 'wrong' if mode == 'wrong-run' else run_id})
                    ns = 1 if mode == 'stale' else time.time_ns() + 1_000_000
                    os.utime(output, ns=(ns, ns))
                    proc = Mock(pid=987654, returncode=13 if mode == 'nonzero' else 0)
                    proc.wait.return_value = proc.returncode
                    return proc
                with patch.object(maximum.subprocess, 'Popen', side_effect=popen) as launch:
                    result = maximum.run_child(self.args(root), 'native', output)
                self.assertEqual(result['status'], 'ok' if mode == 'fresh' else 'failed')
                self.assertIsNot(launch.call_args.kwargs['stdout'], subprocess.PIPE)

    def test_timeout_kills_owned_worker_tree_and_ignores_prior_success(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'worker.json'
            maximum.dump(output, {'status': 'ok', 'run_id': 'prior'})
            proc = Mock(pid=987654, returncode=-9)
            proc.wait.side_effect = subprocess.TimeoutExpired('synthetic worker', 1)
            with patch.object(maximum.subprocess, 'Popen', return_value=proc), patch.object(maximum, 'terminate_owned_tree') as terminate:
                result = maximum.run_child(self.args(root), 'export', output)
                terminate.assert_called_once()
                self.assertIs(terminate.call_args.args[0], proc)
            self.assertEqual(result['status'], 'timeout')
            self.assertNotEqual(result['run_id'], 'prior')

    @unittest.skipUnless(os.name == 'nt', 'Windows redirector tree contract')
    def test_windows_taskkill_is_pid_tree_only_not_global_name_kill(self):
        proc = Mock(pid=987654, returncode=-9)
        with patch.object(maximum.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            maximum.terminate_owned_tree(proc, 'mock-log-stream')
        command = run.call_args.args[0]
        self.assertEqual(command[1:], ['/PID', '987654', '/T', '/F'])
        self.assertNotIn('/IM', command)
        proc.kill.assert_not_called()
        proc.wait.assert_called_once_with(timeout=30)

    def test_export_marker_requires_real_photo_sanity_and_unchanged_both_towers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'openvino'
            folder.mkdir()
            files = {}
            for name in ('image.xml', 'image.bin', 'text.xml', 'text.bin'):
                target = folder / name
                target.write_bytes(('synthetic-' + name).encode())
                files[name] = {'bytes': target.stat().st_size, 'sha256': maximum.digest(target)}
            meta = {'status': 'ok', 'repo': maximum.REPO, 'revision': maximum.REVISION,
                    'embedding_dim': 1536, 'storage_precision': 'FP32', 'checkpoint_dtype': 'FP32',
                    'compress_to_fp16': False, 'integer_quantization': False, 'same_checkpoint_text_tower': True,
                    'image_size': 384, 'text_token_length': 64, 'real_photo_sanity_passed': True,
                    'run_id': 'b' * 32, 'native_torch_vs_openvino_text_cosine': .99999,
                    'native_torch_vs_openvino_real_photo_cosine': .99999, 'files': files}
            maximum.dump(folder / 'export.json', meta)
            self.assertEqual(maximum.validate_export(root), meta)
            meta['real_photo_sanity_passed'] = False
            maximum.dump(folder / 'export.json', meta)
            with self.assertRaisesRegex(ValueError, 'validated'):
                maximum.validate_export(root)
            meta['real_photo_sanity_passed'] = True
            maximum.dump(folder / 'export.json', meta)
            (folder / 'text.bin').write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError, 'text.bin'):
                maximum.validate_export(root)

    def test_worker_result_is_synced_before_immediate_exit(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / 'result.json'
            args = SimpleNamespace(output=output, run_id='a' * 32, worker='native')
            def exit_now(code):
                self.assertEqual(code, 0)
                value = json.loads(output.read_text(encoding='utf-8'))
                self.assertEqual(value['run_id'], args.run_id)
                raise SystemExit(code)
            with patch.object(maximum.os, '_exit', side_effect=exit_now), self.assertRaises(SystemExit):
                maximum.finish_worker(args, {'status': 'ok', 'embedding_dim': 1536})

    def test_cli_rejects_download_and_invalid_benchmark_sizes(self):
        for argv in (['--download'], ['--benchmark', '--batches', '0'], ['--native', '--count', '0']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                maximum.parse_args(argv)
        parsed = maximum.parse_args(['--benchmark', '--devices', 'CPU', 'GPU', '--batches', '1', '4', '--warmup', '0'])
        self.assertEqual(parsed.batches, [1, 4])
        self.assertEqual(parsed.warmup, 0)
        self.assertEqual(maximum.EMBEDDING_DIM, 1536)


if __name__ == '__main__':
    unittest.main()
