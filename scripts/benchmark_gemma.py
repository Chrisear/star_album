"""Explicit local Gemma VLM benchmark using public samples and OpenVINO GenAI.

No private-library discovery, cloud API, auto installation or implicit model downloads.
Run with the isolated data/ai-runtime/gemma/.venv interpreter. --download is explicit.
Each device runs in a separate, time-bounded process to contain compiler failures.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = 'OpenVINO/gemma-4-E2B-it-int4-ov'
DEFAULT_MODEL = ROOT / 'data/models/gemma-4-E2B-it-int4-ov'
DEFAULT_MANIFEST = ROOT / 'data/benchmarks/growth-sample-photos/manifest.json'
DEFAULT_RESULTS = ROOT / 'data/benchmarks/results'


def summarize(values):
    if not values:
        return {}
    ordered = sorted(values)
    return {'mean': statistics.mean(values), 'median': statistics.median(values),
            'p95': ordered[min(len(ordered)-1, max(0, int(.95*len(ordered)+.999999)-1))]}


def power_status():
    if os.name!='nt':
        return {'status':'unavailable'}
    import ctypes
    class Power(ctypes.Structure):
        _fields_=[('ACLineStatus',ctypes.c_ubyte),('BatteryFlag',ctypes.c_ubyte),
                  ('BatteryLifePercent',ctypes.c_ubyte),('SystemStatusFlag',ctypes.c_ubyte),
                  ('BatteryLifeTime',ctypes.c_ulong),('BatteryFullLifeTime',ctypes.c_ulong)]
    status=Power()
    result={'ok':bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)))}
    result.update({name:int(getattr(status,name)) for name,_ in status._fields_})
    result['note']='Read only; ACLineStatus 0=battery, 1=AC, 255=unknown. No power settings changed.'
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes') as key:
            result['active_power_scheme_guid']=winreg.QueryValueEx(key,'ActivePowerScheme')[0]
    except OSError:
        pass
    return result


def download(args):
    # Stream official Range GETs through the existing configured proxy route.
    # No OS settings change; TLS, immutable revisions and LFS hashes stay intact.
    import httpx, ssl, certifi
    context=ssl.create_default_context(cafile=certifi.where())
    with httpx.Client(follow_redirects=True,verify=context,timeout=httpx.Timeout(30,connect=20),headers={'Accept-Encoding':'identity'}) as client:
        _download_https(args,client)


def _download_https(args,client):
    os.environ['HF_HOME'] = str(ROOT / 'data/cache/huggingface')
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    os.environ['HF_HUB_DISABLE_XET'] = '1'
    import hashlib
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from huggingface_hub import HfApi
    info = HfApi().model_info(args.repo, revision=args.revision, files_metadata=True)
    revision = info.sha
    args.model.mkdir(parents=True, exist_ok=True)
    print('Downloading fixed model revision: ' + revision, flush=True)
    files=[]
    def digest(path):
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(8*1024**2),b''): h.update(block)
        return h.hexdigest()
    for entry in info.siblings:
        name=entry.rfilename
        if getattr(args,'safetensors_only',False):
            metadata={'config.json','preprocessor_config.json','special_tokens_map.json','tokenizer.json','tokenizer_config.json','spiece.model','sentencepiece.bpe.model','model.safetensors.index.json','README.md'}
            if not name.endswith('.safetensors') and name not in metadata:
                continue
        elif not name.endswith(('.xml','.bin','.json','.txt','.model','.jinja','.md')):
            continue
        target=(args.model/name).resolve()
        if not target.is_relative_to(args.model.resolve()): raise ValueError('Unsafe repository path')
        expected=entry.lfs.sha256 if entry.lfs else None
        if target.is_file() and target.stat().st_size == entry.size and (not expected or digest(target)==expected):
            print('Verified cached '+name,flush=True)
        else:
            target.parent.mkdir(parents=True,exist_ok=True)
            url=f'https://huggingface.co/{args.repo}/resolve/{revision}/{name}'
            partial=target.with_suffix(target.suffix+'.partial')
            if entry.size and entry.size>32*1024**2:
                # Avoid a fragile CDN HEAD request. Each Range GET begins at the
                # immutable public resolve URL, obtaining its own fresh redirect.
                total=entry.size
                ranges=[(i,start,min(start+64*1024**2,total)-1) for i,start in enumerate(range(0,total,64*1024**2))]
                stopped=threading.Event()
                def fetch_part(spec):
                    index,start,end=spec
                    part=target.with_name(target.name+f'.part{index}')
                    if part.is_file() and part.stat().st_size==end-start+1: return part
                    for attempt in range(8):
                        if stopped.is_set():
                            raise RuntimeError('Download stopped after another range failed; cached bytes retained')
                        try:
                            have=part.stat().st_size if part.exists() else 0
                            if have==end-start+1: return part
                            if have>end-start+1: raise ValueError('Oversized partial range')
                            current=start+have
                            request_start=time.monotonic()
                            asset_url=url+'?download=true&cachebust='+str(time.time_ns())
                            with client.stream('GET',asset_url,headers={'Range':f'bytes={current}-{end}'}) as response,part.open('ab') as output:
                                response.raise_for_status()
                                if response.status_code!=206 or response.headers.get('Content-Range','')!=f'bytes {current}-{end}/{total}':
                                    raise ValueError('CDN did not honor exact byte range')
                                if response.headers.get('content-encoding','identity') not in ('identity',''):
                                    raise ValueError('Unexpected binary content encoding')
                                mark=have//(16*1024**2)
                                for block in response.iter_raw():
                                    if stopped.is_set():
                                        raise RuntimeError('Another range failed; cached bytes retained')
                                    if have+len(block)>end-start+1:
                                        raise ValueError('Oversized response body rejected before writing')
                                    output.write(block); have+=len(block)
                                    if have//(16*1024**2)>mark:
                                        mark=have//(16*1024**2)
                                        print(f'{name}: range {index} saved {have}/{end-start+1}',flush=True)
                                    if time.monotonic()-request_start>240 and have<end-start+1:
                                        raise TimeoutError('Range attempt budget reached; saved bytes will resume')
                            if part.stat().st_size!=end-start+1: raise ValueError('Incomplete part')
                            print(f'{name}: {end+1}/{total} byte range complete',flush=True)
                            return part
                        except Exception as error:
                            status=getattr(getattr(error,'response',None),'status_code',None)
                            print(f'{name}: range {index} retry {attempt+1}: {type(error).__name__} status={status}',flush=True)
                            if stopped.is_set() or attempt==7: raise
                            retry=getattr(getattr(error,'response',None),'headers',{})
                            delay=retry.get('Retry-After','')
                            time.sleep(min(120,int(delay)) if str(delay).isdigit() else 2*(attempt+1))
                pool=ThreadPoolExecutor(max_workers=getattr(args,'connections',4))
                futures={pool.submit(fetch_part,spec):spec[0] for spec in ranges}
                completed={}
                try:
                    for future in as_completed(futures):
                        completed[futures[future]]=future.result()
                except BaseException:
                    stopped.set()
                    for future in futures: future.cancel()
                    pool.shutdown(wait=True,cancel_futures=True)
                    raise
                else:
                    pool.shutdown(wait=True)
                parts=[completed[index] for index,_,_ in ranges]
                with partial.open('wb') as output:
                    for part in parts:
                        with part.open('rb') as source:
                            for block in iter(lambda:source.read(4*1024**2),b''): output.write(block)
                if partial.stat().st_size!=entry.size: raise ValueError('Assembled size mismatch')
                if expected and digest(partial)!=expected: raise ValueError('LFS SHA256 mismatch')
                partial.replace(target)
                for part in parts:
                    if not part.resolve().is_relative_to(args.model.resolve()): raise ValueError('Unsafe partial cleanup')
                    part.unlink()
            else:
                for attempt in range(4):
                    try:
                        with client.stream('GET',url) as response,partial.open('wb') as output:
                            response.raise_for_status()
                            for block in response.iter_bytes(): output.write(block)
                        if entry.size is not None and partial.stat().st_size!=entry.size: raise ValueError('File size mismatch')
                        if expected and digest(partial)!=expected: raise ValueError('LFS SHA256 mismatch')
                        partial.replace(target)
                        break
                    except Exception as error:
                        print(f'{name} attempt {attempt+1}: {type(error).__name__}: {error}',flush=True)
                        if attempt==3: raise
                        time.sleep(2*(attempt+1))
        files.append({'name':name,'bytes':target.stat().st_size,'sha256':digest(target),'expected_lfs_sha256':expected})
    manifest = {'repo_id': args.repo, 'revision': revision, 'downloaded_at': datetime.now(timezone.utc).isoformat(),
                'source_url': 'https://huggingface.co/' + args.repo + '/tree/' + revision, 'files':files}
    (args.model / 'benchmark-model-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    print('Model available: ' + str(args.model), flush=True)


def worker(args, *, _isolated_cli=False):
    import threading
    import hashlib
    import numpy as np
    import psutil
    import openvino as ov
    import openvino_genai as genai
    from PIL import Image, ImageOps
    process = psutil.Process()
    memory = []
    stop = threading.Event()
    def watch():
        while not stop.wait(.1):
            memory.append({'rss': process.memory_info().rss, 'system_used': psutil.virtual_memory().used})
    monitor = threading.Thread(target=watch, daemon=True)
    monitor.start()
    report = {'device': args.device, 'model_path': str(args.model), 'openvino': ov.__version__,
              'public_samples_only': True, 'started_at': datetime.now(timezone.utc).isoformat(),
              'max_new_tokens': args.tokens, 'image_long_side': args.image_size, 'warmups': args.warmups,
              'cpu_threads': args.threads, 'samples': [], 'status': 'running'}
    def save():
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    try:
        if not (args.model / 'openvino_language_model.xml').is_file():
            raise RuntimeError('Model not prepared; use explicit --download first')
        entries = json.loads(args.manifest.read_text(encoding='utf8'))
        available = []
        for item in entries:
            path = (args.manifest.parent / item['filename']).resolve()
            if not path.is_relative_to(args.manifest.parent.resolve()) or not path.is_file():
                raise ValueError('Unsafe/missing sample path')
            if item.get('sha256') and hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
                raise ValueError('Sample SHA256 mismatch: ' + item['filename'])
            available.append((item, path))
        if len(available) > args.count:
            indices = np.linspace(0, len(available)-1, args.count, dtype=int)
            available = [available[index] for index in indices]
        if not available:
            raise ValueError('No public sample images')
        report['sample_count'] = len(available)
        report['devices_detected'] = ov.Core().available_devices
        report['system_memory_before'] = psutil.virtual_memory()._asdict()
        report['power_before'] = power_status()
        save()
        settings = {'CACHE_DIR': str(ROOT / 'data/cache/openvino/gemma' / args.device.lower())}
        if args.device == 'CPU':
            settings['INFERENCE_NUM_THREADS'] = args.threads
        start = time.perf_counter()
        pipe = genai.VLMPipeline(str(args.model), args.device, **settings)
        report['pipeline_load_compile_seconds'] = time.perf_counter()-start
        report['rss_after_pipeline_bytes'] = process.memory_info().rss
        save()
        prompt = '请仅依据图片内容，用一句简短中文描述画面中的人物、物体或场景。不要猜测姓名、地点、日期或事件。'
        def generate(item, path):
            begin = time.perf_counter()
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original).convert('RGB')
                image.thumbnail((args.image_size, args.image_size), Image.Resampling.LANCZOS)
                pixels = np.asarray(image, dtype=np.uint8)[None, ...].copy()
            prepared = time.perf_counter()
            result = pipe.generate(prompt, images=[ov.Tensor(pixels)],
                                   max_new_tokens=args.tokens, do_sample=False)
            finished = time.perf_counter()
            record = {'filename': item['filename'], 'input_shape': list(pixels.shape),
                      'preprocess_seconds': prepared-begin, 'generate_seconds': finished-prepared,
                      'end_to_end_seconds': finished-begin, 'output': result.texts[0] if hasattr(result,'texts') else str(result)}
            if not record['output'].strip():
                raise ValueError('VLM returned an empty caption; not counted as a successful photo call')
            metrics = getattr(result, 'perf_metrics', None)
            if metrics:
                for name in ('get_ttft','get_tpot','get_throughput','get_generate_duration','get_inference_duration'):
                    try:
                        value = getattr(metrics, name)()
                        record[name] = {'mean': float(value.mean), 'std': float(value.std)}
                    except Exception:
                        pass
                for name in ('get_num_generated_tokens','get_num_input_tokens'):
                    try:
                        record[name] = int(getattr(metrics,name)())
                    except Exception:
                        pass
            return record
        report['cold_first_request'] = generate(*available[0])
        save()
        for _ in range(max(0,args.warmups-1)):
            generate(*available[0])
        measured_start = time.perf_counter()
        for item, path in available:
            record = generate(item, path)
            report['samples'].append(record)
            print(args.device + ' ' + item['filename'] + ' ' + str(round(record['end_to_end_seconds'],3)) + 's', flush=True)
            save()
        elapsed = time.perf_counter()-measured_start
        report['steady_total_seconds'] = elapsed
        report['steady_images_per_second'] = len(available)/elapsed
        report['latency_seconds'] = summarize([v['end_to_end_seconds'] for v in report['samples']])
        token_count = sum(v.get('get_num_generated_tokens',0) for v in report['samples'])
        report['generated_tokens_total'] = token_count
        report['end_to_end_generated_tokens_per_second'] = token_count/elapsed if token_count else None
        report['status'] = 'ok'
    except Exception as error:
        import traceback
        report['status'] = 'failed'
        report['error'] = type(error).__name__ + ': ' + str(error)
        report['traceback'] = traceback.format_exc()
        print(report['traceback'], file=sys.stderr, flush=True)
    finally:
        stop.set()
        monitor.join(timeout=1)
        if memory:
            report['peak_process_rss_bytes'] = max(x['rss'] for x in memory)
            report['peak_system_used_bytes'] = max(x['system_used'] for x in memory)
        report['resource_note'] = 'RSS and total system RAM are proxies, NOT dedicated/shared GPU VRAM measurements.'
        report['power_after'] = power_status()
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        report['worker_exit_strategy']='Isolated CLI exits after closed files, final metrics, and flushed logs; OS releases remaining native runtime handles.'
        save()
    code=0 if report['status']=='ok' else 1
    if _isolated_cli:
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(code)
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true')
    parser.add_argument('--repo', default=DEFAULT_REPO)
    parser.add_argument('--revision')
    parser.add_argument('--model', type=Path, default=DEFAULT_MODEL)
    parser.add_argument('--manifest', type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument('--devices', nargs='+', default=['CPU','GPU','NPU'])
    parser.add_argument('--device', default='CPU')
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--count', type=int, default=4)
    parser.add_argument('--tokens', type=int, default=48)
    parser.add_argument('--image-size', type=int, default=768)
    parser.add_argument('--warmups', type=int, default=2)
    parser.add_argument('--threads', type=int, default=8)
    parser.add_argument('--timeout', type=int, default=480)
    args = parser.parse_args()
    if args.count < 1 or args.tokens < 1 or args.warmups < 1:
        parser.error('count, tokens and warmups must be positive')
    if args.download:
        download(args)
        return 0
    if args.worker:
        if not args.output: parser.error('worker requires --output')
        return worker(args,_isolated_cli=True)
    DEFAULT_RESULTS.mkdir(parents=True, exist_ok=True)
    summaries=[]
    for device in args.devices:
        output=DEFAULT_RESULTS / ('gemma-e2b-' + device.lower() + '.json')
        command=[sys.executable,'-B',str(Path(__file__).resolve()),'--worker','--device',device,
                 '--model',str(args.model),'--manifest',str(args.manifest),'--output',str(output),
                 '--count',str(args.count),'--tokens',str(args.tokens),'--image-size',str(args.image_size),
                 '--warmups',str(args.warmups),'--threads',str(args.threads)]
        print('Start Gemma device ' + device, flush=True)
        start=time.perf_counter()
        started_wall_ns=time.time_ns()
        try:
            process=subprocess.Popen(command)
            returncode=process.wait(timeout=args.timeout)
            if output.is_file() and output.stat().st_mtime_ns>=started_wall_ns:
                result=json.loads(output.read_text(encoding='utf8'))
                if returncode!=0 and result.get('status')=='ok':
                    result['status']='process_failed'
                    result['returncode']=returncode
            else:
                result={'device':device,'status':'process_failed','returncode':returncode,
                        'note':'No fresh output; stale prior results were not accepted.'}
        except subprocess.TimeoutExpired:
            if os.name=='nt':
                subprocess.run([str(Path(os.environ['SystemRoot'])/'System32/taskkill.exe'),'/PID',str(process.pid),'/T','/F'])
            else:
                process.kill()
            process.wait()
            result=json.loads(output.read_text(encoding='utf8')) if output.is_file() and output.stat().st_mtime_ns>=started_wall_ns else {'device':device}
            result.update(status='timeout',timeout_seconds=args.timeout,
                          note='Compiler or inference timed out; any fresh partial observations are preserved, not counted as a successful benchmark.')
            output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        result['parent_wall_seconds']=time.perf_counter()-start
        output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        summaries.append(result)
    (DEFAULT_RESULTS/'gemma-e2b-summary.json').write_text(json.dumps(summaries,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps([{key:item.get(key) for key in ('device','status','pipeline_load_compile_seconds','steady_images_per_second','latency_seconds','peak_process_rss_bytes','error')} for item in summaries],ensure_ascii=False,indent=2))
    return 0 if any(x['status']=='ok' for x in summaries) else 1


if __name__ == '__main__':
    raise SystemExit(main())
