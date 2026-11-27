"""Offline FP32 deployment/benchmark for the largest official SigLIP2 FixRes model.

Run with data/ai-runtime/siglip/.venv/Scripts/python.exe, after the separate explicit
model downloader finishes. This script NEVER downloads, installs or selects Base.
Native libraries are imported only in isolated workers. A verified real public
photo, not a synthetic probe, is used for native Torch -> serialized OV sanity.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import signal
import statistics
import struct
import subprocess
import sys
import time
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
REPO = 'google/siglip2-giant-opt-patch16-384'
REVISION = 'a713301b217d38485fb2204c808367d10bc3cc40'
MODEL = ROOT / 'data/models/siglip2/giant-opt-patch16-384'
MANIFEST = ROOT / 'data/benchmarks/growth-sample-photos/manifest.json'
RESULTS = ROOT / 'data/benchmarks/results'
EMBEDDING_DIM = 1536
IMAGE_SIZE = 384
TOKEN_LENGTH = 64
PARAMETERS = 1871885426
SHARD_BYTES = 7487676408
# Immutable publisher LFS identities: never trust only an editable local manifest.
OFFICIAL_SHARDS = {
    'model-00001-of-00002.safetensors': (4994453512, '9f6da5ad2e3178b0c1197b740c9ffefee0bc733ee8759095a5ea8c4c845a3f4e'),
    'model-00002-of-00002.safetensors': (2493222896, '06e64949dd7cafc4d278723533e2591145ae8e5616d2c0c5d8458de25ceede34'),
}


def force_offline():
    # Unconditional, including workers; there is deliberately no --download option.
    for key, value in {
        'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
        'HF_HUB_DISABLE_TELEMETRY': '1', 'HF_HUB_DISABLE_XET': '1',
        'TOKENIZERS_PARALLELISM': 'false', 'OMP_NUM_THREADS': '8', 'MKL_NUM_THREADS': '8',
        'HF_HOME': ROOT / 'data/models/siglip2/cache/huggingface',
        'TORCH_HOME': ROOT / 'data/models/siglip2/cache/torch',
    }.items():
        os.environ[key] = str(value)


def dump(path, obj):
    """Atomic, synchronous JSON: worker success must reach disk before os._exit."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing-' + uuid.uuid4().hex)
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024**2), b''):
            result.update(block)
    return result.hexdigest()


def contained(root, filename):
    if not isinstance(filename, str) or not filename:
        raise ValueError('Missing relative filename')
    relative = PurePosixPath(filename)
    if relative.is_absolute() or '..' in relative.parts or ':' in filename or '\\' in filename:
        raise ValueError('Filename escapes authorized directory')
    root = Path(root).resolve()
    path = (root / filename).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Filename escapes authorized directory')
    return path


def sample_files(manifest, count=None):
    """Read only explicitly listed, attributed, SHA-verified files below manifest."""
    manifest = Path(manifest).resolve()
    records = json.loads(manifest.read_text(encoding='utf-8'))
    if not isinstance(records, list) or not records:
        raise ValueError('Expected a nonempty public-photo manifest array')
    if count is not None and (count < 1 or count > len(records)):
        raise ValueError(f'--count must be between 1 and manifest length {len(records)}')
    selected = records if count is None else records[:count]
    paths, seen = [], set()
    for record in selected:
        if not isinstance(record, dict):
            raise ValueError('Public-photo manifest entries must be objects')
        for key in ('filename', 'title', 'source_url', 'download_url', 'license', 'license_url', 'source_credit', 'sha256'):
            if not isinstance(record.get(key), str) or not record[key].strip():
                raise ValueError(f'Missing public-photo attribution field: {key}')
        for key in ('source_url', 'download_url', 'license_url'):
            if not record[key].startswith('https://'):
                raise ValueError('Public-photo provenance requires HTTPS URLs')
        if not re.fullmatch('[0-9a-f]{64}', record['sha256']):
            raise ValueError('Invalid public-photo SHA256')
        path = contained(manifest.parent, record['filename'])
        if path in seen:
            raise ValueError('Duplicate public-photo filename')
        seen.add(path)
        if not path.is_file() or digest(path) != record['sha256']:
            raise ValueError(f'Missing or changed public photo: {record["filename"]}; no network fallback')
        paths.append(path)
    return paths, selected


def safetensor_summary(path):
    """Inspect tensor dtypes/counts without importing Torch or mapping large weights."""
    with Path(path).open('rb') as stream:
        raw = stream.read(8)
        if len(raw) != 8:
            raise ValueError('Truncated safetensors header')
        length = struct.unpack('<Q', raw)[0]
        if not 2 <= length <= 32 * 1024**2:
            raise ValueError('Invalid safetensors header length')
        header = json.loads(stream.read(length))
    tensors = [item for name, item in header.items() if name != '__metadata__']
    if not tensors or any(item.get('dtype') != 'F32' for item in tensors):
        raise ValueError('Maximum checkpoint must contain FP32 tensors, not quantized/FP16 weights')
    return {'tensors': len(tensors), 'parameters': sum(math.prod(item['shape']) for item in tensors), 'dtype': 'F32'}


def validate_model(model):
    model = Path(model).resolve()
    meta = json.loads((model / 'deployment.json').read_text(encoding='utf-8'))
    config = json.loads((model / 'config.json').read_text(encoding='utf-8'))
    if meta.get('repo') != REPO or meta.get('revision') != REVISION:
        raise ValueError('Requires the immutable official giant-opt checkpoint; no Base fallback')
    if meta.get('checkpoint_dtype') != 'FP32' or meta.get('requested_ir_dtype') != 'FP32' or meta.get('integer_quantization') is not False:
        raise ValueError('Deployment must explicitly request unquantized FP32')
    vision, text = config['vision_config'], config['text_config']
    expected = (config.get('model_type'), vision.get('hidden_size'), vision.get('num_hidden_layers'), vision.get('image_size'), text.get('hidden_size'), text.get('num_hidden_layers'), text.get('projection_size'))
    if expected != ('siglip', 1536, 40, 384, 1152, 27, 1536):
        raise ValueError(f'Unexpected giant-opt architecture: {expected}')
    files = meta.get('files', {})
    if not isinstance(files, dict) or not files:
        raise ValueError('Model deployment file hashes unavailable; finish explicit downloader first')
    shards, tensor_parameters = [], 0
    for name, entry in files.items():
        if name.endswith('.safetensors') and OFFICIAL_SHARDS.get(name) != (entry.get('bytes'), entry.get('sha256')):
            raise ValueError('FP32 shard does not match the pinned official LFS identity: ' + name)
        path = contained(model, name)
        if not path.is_file() or path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']:
            raise ValueError(f'Incomplete or changed model file: {name}')
        if name.endswith('.safetensors'):
            if not entry.get('expected_lfs_sha256') or entry['expected_lfs_sha256'] != entry['sha256']:
                raise ValueError('Safetensors shard must match its official LFS SHA256')
            summary = safetensor_summary(path)
            tensor_parameters += summary['parameters']
            shards.append({'filename': name, **entry, **summary})
    if len(shards) != 2 or sum(entry['bytes'] for entry in shards) != SHARD_BYTES or tensor_parameters != PARAMETERS:
        raise ValueError('Expected exactly two full FP32 shards and all 1,871,885,426 parameters')
    index = json.loads((model / 'model.safetensors.index.json').read_text(encoding='utf-8'))
    if set(index['weight_map'].values()) != {entry['filename'] for entry in shards}:
        raise ValueError('Safetensors index/shard mismatch')
    return meta, config, {'parameter_count': tensor_parameters, 'shards': shards, 'total_safetensors_bytes': SHARD_BYTES}


def validate_processor(processor):
    if processor.size != {'height': IMAGE_SIZE, 'width': IMAGE_SIZE} or int(processor.resample) != 2:
        raise ValueError('Official SigLIP2 FixRes384 bilinear preprocessing required')
    if list(processor.image_mean) != [.5, .5, .5] or list(processor.image_std) != [.5, .5, .5]:
        raise ValueError('Official SigLIP2 mean/std must both be .5')
    if not processor.do_resize or not processor.do_rescale or not processor.do_normalize or not math.isclose(processor.rescale_factor, 1 / 255):
        raise ValueError('Official RGB resize / rescale / normalization required')


def preprocess(processor, paths, tensor_kind='np'):
    from PIL import Image, ImageOps
    images = []
    for path in paths:
        with Image.open(path) as image:
            images.append(ImageOps.exif_transpose(image).convert('RGB'))
    return processor(images=images, return_tensors=tensor_kind)['pixel_values']


def batch_groups(paths, batch):
    if batch < 1 or not paths:
        raise ValueError('Nonempty samples and positive batch size required')
    return [[paths[(offset + index) % len(paths)] for index in range(batch)] for offset in range(0, len(paths), batch)]


def stats(times, batch):
    if not times or any(value <= 0 or not math.isfinite(value) for value in times):
        raise ValueError('Positive finite timings required')
    ordered = sorted(times)
    median = statistics.median(times)
    p95 = ordered[math.ceil(.95 * len(ordered)) - 1]
    return {'batches': len(times), 'images_including_padding': len(times) * batch,
            'total_s': sum(times), 'throughput_images_s': len(times) * batch / sum(times),
            'batch_latency_median_ms': 1000 * median, 'batch_latency_p95_ms': 1000 * p95,
            'per_image_median_ms': 1000 * median / batch, 'per_image_p95_ms': 1000 * p95 / batch,
            'raw_batch_seconds': times, 'per_image_definition': 'synchronous batch latency / batch size, not independent request latency'}


def compile_config(device):
    # NPU may reject full FP32; report that failure, never silently retry lower precision.
    result = {'PERFORMANCE_HINT': 'LATENCY', 'INFERENCE_PRECISION_HINT': 'f32'}
    if device == 'CPU':
        result.update({'INFERENCE_NUM_THREADS': 8, 'NUM_STREAMS': 1})
    return result


def compile_fp32(core, model, device):
    config = compile_config(device)
    compiled = core.compile_model(model, device, config)
    resolved = {}
    for name in ('INFERENCE_PRECISION_HINT', 'EXECUTION_DEVICES', 'NUM_STREAMS', 'INFERENCE_NUM_THREADS'):
        try:
            resolved[name] = str(compiled.get_property(name))
        except Exception:
            pass
    precision = resolved.get('INFERENCE_PRECISION_HINT', '').lower()
    if not any(token in precision for token in ('f32', 'float32')):
        raise ValueError(f'{device} cannot attest FP32 inference hint: {precision or "unavailable"}; no reduced-precision fallback')
    return compiled, config, resolved


def save_fp32_ir(ov, model, path):
    ov.save_model(model, path, compress_to_fp16=False)


def inspect_ir_precision(model):
    types = sorted({node.get_output_element_type(0).to_string() for node in model.get_ops() if node.get_type_name() == 'Constant'})
    if any(kind in types for kind in ('f16', 'bf16', 'f8e4m3', 'f8e5m2', 'i4', 'u4')):
        raise ValueError(f'Unexpected reduced-precision floating IR constants: {types}')
    if 'f32' not in types:
        raise ValueError('Serialized IR contains no verified FP32 constants')
    if any(node.get_type_name() == 'FakeQuantize' for node in model.get_ops()):
        raise ValueError('Quantization is forbidden for maximum FP32 deployment')
    return types


def validate_export(model):
    folder = Path(model) / 'openvino'
    meta = json.loads((folder / 'export.json').read_text(encoding='utf-8'))
    if any(meta.get(key) != value for key, value in {
        'status': 'ok', 'repo': REPO, 'revision': REVISION, 'embedding_dim': EMBEDDING_DIM,
        'storage_precision': 'FP32', 'checkpoint_dtype': 'FP32', 'compress_to_fp16': False,
        'integer_quantization': False, 'image_size': IMAGE_SIZE, 'same_checkpoint_text_tower': True,
        'text_token_length': TOKEN_LENGTH, 'real_photo_sanity_passed': True,
    }.items()):
        raise ValueError('No validated full-precision giant-opt export; run --export first')
    if not isinstance(meta.get('run_id'), str) or not re.fullmatch('[0-9a-f]{32}', meta['run_id']):
        raise ValueError('Validated export run-ID missing')
    if meta.get('native_torch_vs_openvino_real_photo_cosine', 0) < .999 or meta.get('native_torch_vs_openvino_text_cosine', 0) < .999:
        raise ValueError('Real-photo / same-checkpoint text export consistency was not proven')
    for name in ('image.xml', 'image.bin', 'text.xml', 'text.bin'):
        entry = meta.get('files', {}).get(name, {})
        path = folder / name
        if not path.is_file() or path.stat().st_size != entry.get('bytes') or digest(path) != entry.get('sha256'):
            raise ValueError(f'Missing or changed FP32 exported IR: {name}')
    return meta


def finish_worker(args, obj):
    obj.update({'run_id': args.run_id, 'worker': args.worker,
                'worker_exit_strategy': 'Synchronous JSON + flushed logs + os._exit while native models are still alive in worker frame; avoids Windows native teardown stall.'})
    dump(args.output, obj)
    print(json.dumps({key: value for key, value in obj.items() if key not in ('embeddings', 'weights')}, ensure_ascii=False), flush=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if obj.get('status') == 'ok' else 1)


def load_exact_checkpoint(model_class, folder, dtype):
    model, loading = model_class.from_pretrained(
        folder, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        attn_implementation='eager', torch_dtype=dtype, output_loading_info=True)
    failures={key:loading.get(key) for key in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs') if loading.get(key)}
    if failures:
        raise ValueError('Incomplete official checkpoint loading; no randomly initialized replacement weights: '+str(failures))
    if sum(parameter.numel() for parameter in model.parameters()) != PARAMETERS:
        raise ValueError('Loaded parameter count does not match the full official maximum checkpoint')
    return model.eval()


def export_worker(args):
    """Never return a live native model: finish_worker exits from this live frame."""
    force_offline()
    from benchmark_siglip import MemorySampler, normalize, power_status, versions
    power_before = power_status()
    export_started = time.perf_counter()
    try:
        with MemorySampler() as memory:
            start = time.perf_counter()
            import numpy as np
            import torch
            from transformers import AutoImageProcessor, AutoModel, AutoTokenizer
            import_s = time.perf_counter() - start
            torch.set_num_threads(8)
            torch.set_float32_matmul_precision('highest')
            start = time.perf_counter()
            meta, config, weights = validate_model(args.model_dir)
            paths, records = sample_files(args.manifest, 1)
            validation_s = time.perf_counter() - start
            processor = AutoImageProcessor.from_pretrained(args.model_dir, local_files_only=True, trust_remote_code=False)
            validate_processor(processor)
            start = time.perf_counter()
            model = load_exact_checkpoint(AutoModel, args.model_dir, torch.float32)
            model_load_s = time.perf_counter() - start
            if int(model.config.vision_config.hidden_size) != EMBEDDING_DIM or int(model.config.text_config.projection_size) != EMBEDDING_DIM:
                raise ValueError('Loaded model must produce 1536-dimensional image AND text vectors')
            if any(parameter.dtype != torch.float32 for parameter in model.parameters()):
                raise ValueError('Native checkpoint parameters must remain FP32')
            start = time.perf_counter()
            pixels = preprocess(processor, paths, 'pt')
            real_preprocess_s = time.perf_counter() - start
            if tuple(pixels.shape) != (1, 3, IMAGE_SIZE, IMAGE_SIZE) or pixels.dtype != torch.float32:
                raise ValueError('Official image processor did not return FP32 NCHW384')
            start = time.perf_counter()
            with torch.inference_mode():
                native_raw = model.vision_model(pixel_values=pixels).pooler_output.detach().cpu().numpy()
            first_native_s = time.perf_counter() - start
            if native_raw.shape != (1, EMBEDDING_DIM) or not np.isfinite(native_raw).all() or np.linalg.norm(native_raw[0]) <= 0:
                raise ValueError('Real-photo native forward returned invalid embeddings')
            reference = normalize(native_raw)
            proof = {'status': 'ok', 'backend': 'native-pytorch-cpu-FP32', 'repo': REPO, 'revision': REVISION,
                     'embedding_dim': EMBEDDING_DIM, 'input_shape': list(pixels.shape), 'output_shape': list(reference.shape),
                     'public_photo': records[0]['filename'], 'manifest': str(args.manifest), 'photo_sha256': records[0]['sha256'],
                     'source_url': records[0]['source_url'], 'source_credit': records[0]['source_credit'],
                     'output_l2_norm': float(np.linalg.norm(reference[0])), 'first_eight_values': reference[0, :8].tolist(),
                     'cold_import_s': import_s, 'weight_and_photo_verification_s': validation_s,
                     'native_model_load_s': model_load_s, 'real_photo_preprocess_s': real_preprocess_s,
                     'native_first_request_s': first_native_s, 'weights': weights, 'versions': versions(),
                     'power_before': power_before, 'power_after': power_status(),
                     'note': 'Actual authorized public JPEG and fixed giant-opt weights; NOT a synthetic probe or a steady-state throughput measurement.'}
            dump(args.results_dir / 'siglip-max-real-call-native.json', {**proof, 'run_id': args.run_id})
            print('REAL PHOTO NATIVE FP32 FORWARD VERIFIED (1,1536)', flush=True)
            if args.worker == 'native':
                proof['memory'] = memory.result()
                finish_worker(args, proof)  # model is deliberately still alive

            start = time.perf_counter()
            import openvino as ov
            openvino_import_s = time.perf_counter() - start
            start = time.perf_counter()
            tokenizer = AutoTokenizer.from_pretrained(args.model_dir, local_files_only=True, trust_remote_code=False)
            tokenizer_load_s = time.perf_counter() - start
            ids = tokenizer(['小朋友和家人一起阅读'], padding='max_length', max_length=TOKEN_LENGTH,
                            truncation=True, return_tensors='pt')['input_ids']
            if tuple(ids.shape) != (1, TOKEN_LENGTH):
                raise ValueError('Same-checkpoint SigLIP tokenizer must produce 64 tokens')

            class ImageTower(torch.nn.Module):
                def __init__(self, original):
                    super().__init__()
                    self.tower = original.vision_model
                def forward(self, pixel_values):
                    return self.tower(pixel_values=pixel_values).pooler_output

            class TextTower(torch.nn.Module):
                def __init__(self, original):
                    super().__init__()
                    self.tower = original.text_model
                def forward(self, input_ids):
                    return self.tower(input_ids=input_ids).pooler_output

            # In-memory graphs and models remain referenced until immediate process exit.
            staging = args.model_dir / ('openvino-staging-' + args.run_id)
            staging.mkdir(parents=True, exist_ok=False)
            phases = {}
            with torch.no_grad():
                start = time.perf_counter()
                image_ir = ov.convert_model(ImageTower(model), example_input=pixels, input=[(-1, 3, IMAGE_SIZE, IMAGE_SIZE)])
                save_fp32_ir(ov, image_ir, staging / 'image.xml')
                phases['image_convert_and_save_s'] = time.perf_counter() - start
                start = time.perf_counter()
                native_text = normalize(model.text_model(input_ids=ids).pooler_output.detach().cpu().numpy())
                if native_text.shape != (1, EMBEDDING_DIM) or not np.isfinite(native_text).all():
                    raise ValueError('Same-checkpoint text tower did not project to 1536 dimensions')
                text_ir = ov.convert_model(TextTower(model), example_input=ids, input=[(-1, TOKEN_LENGTH)])
                save_fp32_ir(ov, text_ir, staging / 'text.xml')
                phases['text_convert_and_save_s'] = time.perf_counter() - start
            core = ov.Core()
            start = time.perf_counter()
            saved_image = core.read_model(staging / 'image.xml')
            saved_text = core.read_model(staging / 'text.xml')
            image_constant_types = inspect_ir_precision(saved_image)
            text_constant_types = inspect_ir_precision(saved_text)
            phases['serialized_ir_load_s'] = time.perf_counter() - start
            start = time.perf_counter()
            image_compiled, image_requested, image_resolved = compile_fp32(core, saved_image, 'CPU')
            phases['image_cpu_compile_s'] = time.perf_counter() - start
            start = time.perf_counter()
            actual_raw = image_compiled([pixels.detach().cpu().numpy()])[0]
            phases['image_cpu_first_request_s'] = time.perf_counter() - start
            if actual_raw.shape != (1, EMBEDDING_DIM) or not np.isfinite(actual_raw).all():
                raise ValueError('Serialized image IR returned invalid real-photo features')
            actual = normalize(actual_raw)
            cosine = float(np.sum(reference * actual))
            if cosine < .999:
                raise ValueError(f'Real-photo Torch vs serialized OpenVINO CPU cosine failed: {cosine}')
            start = time.perf_counter()
            text_compiled, text_requested, text_resolved = compile_fp32(core, saved_text, 'CPU')
            phases['text_cpu_compile_s'] = time.perf_counter() - start
            start = time.perf_counter()
            text_actual = normalize(text_compiled([ids.cpu().numpy()])[0])
            phases['text_cpu_first_request_s'] = time.perf_counter() - start
            text_cosine = float(np.sum(native_text * text_actual))
            if text_actual.shape != (1, EMBEDDING_DIM) or not np.isfinite(text_actual).all() or text_cosine < .999:
                raise ValueError(f'Same-checkpoint text IR sanity failed: {text_cosine}')
            files = {name: {'bytes': (staging / name).stat().st_size, 'sha256': digest(staging / name)}
                     for name in ('image.xml', 'image.bin', 'text.xml', 'text.bin')}
            result = {'status': 'ok', 'repo': REPO, 'revision': REVISION, 'embedding_dim': EMBEDDING_DIM,
                      'storage_precision': 'FP32', 'checkpoint_dtype': 'FP32', 'compress_to_fp16': False,
                      'integer_quantization': False, 'image_size': IMAGE_SIZE, 'text_token_length': TOKEN_LENGTH,
                      'parameter_count': PARAMETERS, 'files': files, 'weights': weights,
                      'real_photo_sanity_passed': True, 'native_torch_vs_openvino_real_photo_cosine': cosine,
                      'native_torch_vs_openvino_text_cosine': text_cosine,
                      'public_photo': records[0]['filename'], 'photo_sha256': records[0]['sha256'],
                      'native_proof': proof, 'official_processor': processor.to_dict(), 'same_checkpoint_text_tower': True,
                      'image_ir_constant_types': image_constant_types, 'text_ir_constant_types': text_constant_types,
                      'image_cpu_config': image_requested, 'image_cpu_resolved_config': image_resolved,
                      'text_cpu_config': text_requested, 'text_cpu_resolved_config': text_resolved,
                      'phases': phases, 'export_total_s': time.perf_counter() - export_started,
                      'openvino_import_s': openvino_import_s, 'tokenizer_load_s': tokenizer_load_s,
                      'versions': versions(), 'memory': memory.result(),
                      'power_before': power_before, 'power_after': power_status(), 'run_id': args.run_id,
                      'l2_normalization': 'explicit after image/text pooler_output; cosine is not a probability',
                      'note': 'FP32 storage, no INT8/INT4/FP16 compression. Both serialized towers checked on real photo / same-checkpoint real text tokens before export metadata is published.'}
            final = args.model_dir / 'openvino'
            final.mkdir(parents=True, exist_ok=True)
            for name in files:
                os.replace(staging / name, final / name)
            dump(final / 'export.json', result)  # Publish validation marker LAST.
            finish_worker(args, result)  # All Torch/OV objects still alive in this frame.
    except Exception as error:
        finish_worker(args, {'status': 'failed', 'error': str(error), 'traceback': traceback.format_exc(),
                             'repo': REPO, 'revision': REVISION, 'power_before': power_before, 'power_after': power_status()})


def benchmark_worker(args):
    force_offline()
    from benchmark_siglip import MemorySampler, normalize, power_status, versions, device_info
    power_before = power_status()
    try:
        with MemorySampler() as memory:
            start = time.perf_counter()
            import numpy as np
            import openvino as ov
            from transformers import AutoImageProcessor
            import_s = time.perf_counter() - start
            start = time.perf_counter()
            meta, config, weights = validate_model(args.model_dir)
            export_meta = validate_export(args.model_dir)
            paths, records = sample_files(args.manifest, args.count)
            verification_s = time.perf_counter() - start
            processor = AutoImageProcessor.from_pretrained(args.model_dir, local_files_only=True, trust_remote_code=False)
            validate_processor(processor)
            groups = batch_groups(paths, args.batches[0])
            batch, device = args.batches[0], args.devices[0]
            core = ov.Core()
            start = time.perf_counter()
            image_model = core.read_model(args.model_dir / 'openvino/image.xml')
            image_model.reshape([batch, 3, IMAGE_SIZE, IMAGE_SIZE])
            load_s = time.perf_counter() - start
            inspect_ir_precision(image_model)
            start = time.perf_counter()
            compiled, requested, resolved = compile_fp32(core, image_model, device)
            compile_s = time.perf_counter() - start
            request = compiled.create_infer_request()
            start = time.perf_counter()
            arrays = [preprocess(processor, group) for group in groups]
            input_preparation_s = time.perf_counter() - start

            def infer(array):
                value = request.infer({0: array})[compiled.output(0)].copy()
                if value.shape != (batch, EMBEDDING_DIM) or not np.isfinite(value).all():
                    raise ValueError('Image inference must return finite 1536-dimensional vectors')
                return value

            start = time.perf_counter()
            first = infer(arrays[0])
            first_s = time.perf_counter() - start
            for _ in range(args.warmup):
                infer(arrays[0])
            pure, prep, end_to_end = [], [], []
            for _ in range(args.repeats):
                for array in arrays:
                    start = time.perf_counter()
                    infer(array)
                    pure.append(time.perf_counter() - start)
            for _ in range(args.repeats):
                for group in groups:
                    start = time.perf_counter()
                    preprocess(processor, group)
                    prep.append(time.perf_counter() - start)
            for _ in range(args.repeats):
                for group in groups:
                    start = time.perf_counter()
                    normalize(infer(preprocess(processor, group)))
                    end_to_end.append(time.perf_counter() - start)
            vectors = np.concatenate([normalize(infer(array)) for array in arrays], axis=0)[:len(paths)]
            if vectors.shape != (len(paths), EMBEDDING_DIM) or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5):
                raise ValueError('Invalid normalized image vectors')
            result = {'status': 'ok', 'repo': REPO, 'revision': REVISION, 'device': device, 'batch': batch,
                      'storage_precision': 'FP32', 'requested_inference_precision': 'f32', 'integer_quantization': False,
                      'embedding_dim': EMBEDDING_DIM, 'image_size': IMAGE_SIZE, 'export_run_id': export_meta['run_id'],
                      'cold_import_s': import_s, 'weight_ir_photo_verification_s': verification_s,
                      'load_ir_and_reshape_s': load_s, 'compile_s': compile_s,
                      'initial_input_preparation_s': input_preparation_s, 'first_request_s': first_s,
                      'warmup_batches': args.warmup, 'steady_repetitions': args.repeats,
                      'unique_public_photos': len(paths), 'batches_per_repeat': len(groups),
                      'padded_images_per_repeat': len(groups) * batch - len(paths),
                      'pure_infer': stats(pure, batch), 'preprocess_decode_resize_normalize': stats(prep, batch),
                      'end_to_end': stats(end_to_end, batch), 'embeddings': vectors.tolist(),
                      'sample_files': [record['filename'] for record in records],
                      'sample_sha256': [record['sha256'] for record in records], 'manifest': str(args.manifest),
                      'weights': weights, 'config': requested, 'resolved_config': resolved,
                      'device_info': device_info(core, device), 'versions': versions(),
                      'memory': memory.result(), 'power_before': power_before, 'power_after': power_status(),
                      'timing_notes': 'Single synchronous request. Pure infer includes output copy and finite/shape check, excludes image decode/preprocess and L2. E2E includes disk open/decode, EXIF orientation, official RGB bilinear384 mean/std=.5, infer and L2. Model download/file hashing/import/load/compile/first request/warmup excluded from steady metrics. File cache may be warm, not flushed. Text tower is not rerun per image. RSS/system used memory are NOT GPU VRAM. No synthetic image throughput or accuracy claim. Unsupported FP32 devices fail without lower-precision fallback.'}
            finish_worker(args, result)  # compiled/request/native objects remain alive
    except Exception as error:
        finish_worker(args, {'status': 'failed', 'error': str(error), 'traceback': traceback.format_exc(),
                             'device': args.devices[0], 'batch': args.batches[0], 'repo': REPO, 'revision': REVISION,
                             'power_before': power_before, 'power_after': power_status()})


def terminate_owned_tree(process, log):
    """Only the Popen PID created by this invocation; never kill by process name."""
    if os.name == 'nt':
        tool = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/taskkill.exe')
        killed = subprocess.run([tool, '/PID', str(process.pid), '/T', '/F'], stdout=log, stderr=subprocess.STDOUT, check=False)
        if killed.returncode != 0:
            raise RuntimeError(f'Could not confirm termination of owned worker tree PID {process.pid}; do not start another worker')
    else:
        os.killpg(process.pid, signal.SIGKILL)  # Popen created this own new session.
    process.wait(timeout=30)


def run_child(args, worker, output, device=None, batch=None):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    log_path = output.with_suffix('.log')
    command = [sys.executable, str(Path(__file__).resolve()), '--worker', worker, '--run-id', run_id,
               '--output', str(output), '--model-dir', str(args.model_dir), '--manifest', str(args.manifest),
               '--results-dir', str(args.results_dir), '--warmup', str(args.warmup), '--repeats', str(args.repeats)]
    if args.count is not None:
        command += ['--count', str(args.count)]
    if device is not None:
        command += ['--devices', device]
    if batch is not None:
        command += ['--batches', str(batch)]
    started_ns, start = time.time_ns(), time.perf_counter()
    timed_out = False
    with log_path.open('w', encoding='utf-8') as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=(os.name != 'nt'))
        try:
            code = process.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            terminate_owned_tree(process, log)
            timed_out, code = True, process.returncode
    obj = None
    if not timed_out and output.is_file() and output.stat().st_mtime_ns >= started_ns:
        try:
            candidate = json.loads(output.read_text(encoding='utf-8'))
            if candidate.get('run_id') == run_id:
                obj = candidate
        except (ValueError, OSError):
            pass
    if timed_out:
        obj = {'status': 'timeout', 'timeout_s': args.timeout, 'error': 'Owned worker tree terminated; previous output ignored'}
    elif obj is None:
        obj = {'status': 'failed', 'error': 'Worker did not write fresh matching-run JSON; stale result ignored'}
    elif obj.get('status') == 'ok' and code != 0:
        obj = {'status': 'failed', 'error': 'Success JSON rejected because worker exited nonzero', 'rejected_worker_result': obj}
    obj.update({'run_id': run_id, 'worker': worker, 'exit_code': code, 'child_wall_s': time.perf_counter() - start,
                'log': str(log_path), 'device': device, 'batch': batch})
    dump(output, obj)
    print(json.dumps({'file': str(output), 'status': obj['status'], 'wall_s': obj['child_wall_s']}, ensure_ascii=False), flush=True)
    return obj


def positive_int(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError('must be positive')
    return result


def nonnegative_int(value):
    result = int(value)
    if result < 0:
        raise argparse.ArgumentTypeError('must be nonnegative')
    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('native', 'export', 'benchmark'):
        parser.add_argument('--' + flag, action='store_true')
    parser.add_argument('--model-dir', type=Path, default=MODEL)
    parser.add_argument('--manifest', type=Path, default=MANIFEST)
    parser.add_argument('--results-dir', type=Path, default=RESULTS)
    parser.add_argument('--devices', nargs='+', choices=['CPU', 'GPU', 'NPU'], default=['CPU', 'GPU', 'NPU'])
    parser.add_argument('--batches', nargs='+', type=positive_int, default=[1, 4])
    parser.add_argument('--count', type=positive_int, help='Use the first N authorized public manifest photos; default all')
    parser.add_argument('--warmup', type=nonnegative_int, default=2)
    parser.add_argument('--repeats', type=positive_int, default=3)
    parser.add_argument('--timeout', type=positive_int, default=1800, help='Per isolated worker wall-time limit, including cold load/compile')
    parser.add_argument('--worker', choices=['native', 'export', 'benchmark'], help=argparse.SUPPRESS)
    parser.add_argument('--output', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--run-id', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker and (args.output is None or not args.run_id or not re.fullmatch('[0-9a-f]{32}', args.run_id)):
        parser.error('Internal worker requires --output and a 32-hex --run-id')
    if not args.worker and not (args.native or args.export or args.benchmark):
        parser.error('Choose --native, --export or --benchmark; no implicit work is performed')
    for name in ('model_dir', 'manifest', 'results_dir'):
        setattr(args, name, getattr(args, name).resolve())
    return args


def main(argv=None):
    force_offline()
    args = parse_args(argv)
    if args.worker:
        # Outer fallback handles failures before the worker's native-library frame.
        try:
            if args.worker == 'benchmark':
                benchmark_worker(args)
            else:
                export_worker(args)
        except Exception as error:
            finish_worker(args, {'status': 'failed', 'error': str(error), 'traceback': traceback.format_exc()})
        return 1  # Workers must never fall through to native interpreter teardown.
    results = []
    if args.native:
        result = run_child(args, 'native', args.results_dir / 'siglip-max-native.json')
        results.append(result)
        if result['status'] != 'ok':
            return 1
    if args.export:
        result = run_child(args, 'export', args.results_dir / 'siglip-max-export.json')
        results.append(result)
        if result['status'] != 'ok':
            return 1
    if args.benchmark:
        for device in args.devices:
            for batch in args.batches:
                results.append(run_child(args, 'benchmark', args.results_dir / f'siglip-max-{device}-b{batch}.json', device, batch))
    success = all(result['status'] == 'ok' for result in results)
    dump(args.results_dir / 'siglip-max-invocation.json', {
        'status': 'ok' if success else 'partial-or-failed', 'repo': REPO, 'revision': REVISION,
        'results': results, 'offline': True, 'storage_precision': 'FP32',
        'note': 'Only current-invocation fresh run-ID/mtime/exit-validated results; no downloads or reduced-precision fallback.'})
    return 0 if success else 1


if __name__ == '__main__':
    raise SystemExit(main())
