"""Isolated SigLIP2 FixRes deployment/benchmark. No downloads without --download.
Examples (run using data/ai-runtime/siglip/.venv/Scripts/python.exe):
  scripts/benchmark_siglip.py --probe
  scripts/benchmark_siglip.py --download --sizes 224 384
  scripts/benchmark_siglip.py --export --sizes 224 384
  scripts/benchmark_siglip.py --benchmark --sizes 224 --devices CPU GPU NPU
All model/cache writes stay below project data/models/siglip2. Public photos default
to growth-sample-photos/manifest.json; results default to results/growth-base.
Use --manifest and --results-dir to explicitly select another public dataset/run.
Only attributed, SHA-verified files within the chosen manifest directory are read.
"""
import argparse, os, sys, json, time, hashlib, traceback, subprocess, threading, re
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / 'data/models/siglip2'
DEFAULT_MANIFEST = ROOT / 'data/benchmarks/growth-sample-photos/manifest.json'
DEFAULT_RESULTS = ROOT / 'data/benchmarks/results/growth-base'
RESULTS = DEFAULT_RESULTS
GROWTH_QUERIES = ('穿着衣服的小朋友在地上爬行', '小朋友牵着爸爸的手学步', '家长帮小朋友穿鞋', '一家人一起玩积木',
                  '妈妈和小朋友一起阅读图书', '小朋友用蜡笔画画', '小朋友在户外吹泡泡', '小朋友戴着派对帽庆祝生日')
RUNTIME = ROOT / 'data/ai-runtime/siglip'
for k, v in {'HF_HOME': MODELS/'cache/huggingface', 'HF_HUB_CACHE':MODELS/'cache/huggingface/hub',
             'TRANSFORMERS_CACHE':MODELS/'cache/transformers', 'TORCH_HOME':MODELS/'cache/torch',
             'XDG_CACHE_HOME':MODELS/'cache', 'HF_HUB_DISABLE_XET':'1', 'TOKENIZERS_PARALLELISM':'false',
             'OMP_NUM_THREADS':'8', 'MKL_NUM_THREADS':'8'}.items():
    os.environ[k] = str(v)
# HF offline by default: explicit --download is the only online operation.
if '--download' not in sys.argv:
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')


def versions():
    import importlib.metadata as m
    out = {'python':sys.version, 'executable':sys.executable}
    for n in ['openvino','torch','transformers','huggingface-hub','numpy','pillow','psutil','safetensors','sentencepiece','protobuf']:
        try: out[n] = m.version(n)
        except m.PackageNotFoundError: pass
    return out


def child(args, outfile, timeout, *, manifest=DEFAULT_MANIFEST, results_dir=DEFAULT_RESULTS):
    """File-backed child IO; explicit sample/result paths survive worker isolation."""
    outfile = Path(outfile)
    outfile.parent.mkdir(parents=True, exist_ok=True)
    log = outfile.with_suffix('.log')
    start = time.perf_counter()
    started_wall_ns = time.time_ns()
    with log.open('w', encoding='utf-8') as f:
        p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *args, '--output',str(outfile),
                              '--manifest',str(Path(manifest).resolve()), '--results-dir',str(Path(results_dir).resolve())],
                             cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
        try: code = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Windows venv python.exe is a redirector with a real Python child.
            # Kill only this owned worker tree, not merely the redirector.
            if os.name=='nt':
                subprocess.run([str(Path(os.environ['SystemRoot'])/'System32/taskkill.exe'),'/PID',str(p.pid),'/T','/F'],stdout=f,stderr=subprocess.STDOUT)
            else:
                p.kill()
            p.wait()
            dump(outfile, {'status':'timeout','timeout_s':timeout,'args':args,'log':str(log)})
            code = -1
    if not outfile.exists() or outfile.stat().st_mtime_ns < started_wall_ns:
        dump(outfile, {'status':'failed','exit_code':code,'args':args,'log':str(log),
                       'error':'Worker did not write a fresh result; any stale prior output was ignored.'})
    obj = json.loads(outfile.read_text(encoding='utf-8'))
    if obj.get('status')=='ok' and code!=0:
        obj={'status':'failed','exit_code':code,'error':'Fresh success JSON rejected because worker exited nonzero',
             'rejected_worker_result':obj}
    obj.setdefault('exit_code',code)
    obj['child_wall_s'] = time.perf_counter()-start
    obj['log'] = str(log)
    dump(outfile,obj)
    print(json.dumps({'file':str(outfile),'status':obj.get('status'),'wall_s':obj['child_wall_s']}, ensure_ascii=False), flush=True)
    return obj


def device_info(core, dev):
    out = {'device':dev}
    for p in ['FULL_DEVICE_NAME','DRIVER_VERSION','OPTIMIZATION_CAPABILITIES','SUPPORTED_PROPERTIES']:
        try: out[p] = str(core.get_property(dev,p))
        except Exception as e: out[p] = str(e)
    return out


def probe(dev):
    import openvino as ov
    import numpy as np
    from openvino import opset13 as ops
    c = ov.Core()
    x = ops.parameter([1,3,32,32],np.float32,name='input')
    w = ops.constant(np.full((8,3,3,3),0.01,np.float32))
    y = ops.relu(ops.convolution(x,w,[1,1],[1,1],[1,1],[1,1]))
    graph = ov.Model([y],[x], 'synthetic_conv_relu')
    start=time.perf_counter(); compiled=c.compile_model(graph,dev)
    compile_s=time.perf_counter()-start
    start=time.perf_counter(); arr=compiled([np.ones((1,3,32,32),np.float32)])[0]
    return {'status':'ok','versions':versions(),'available_devices':c.available_devices,'device_info':device_info(c,dev),
            'compile_s':compile_s,'first_infer_s':time.perf_counter()-start,'shape':list(arr.shape),
            'finite':bool(np.isfinite(arr).all()),'center_expected':0.27,'center_actual':float(arr[0,0,16,16]),
            'note':'Synthetic Conv+ReLU availability is not proof SigLIP2 compiles.'}


def download(size):
    import urllib.request, ssl, certifi
    opener=urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
    open_url=opener.open
    repo=f'google/siglip2-base-patch16-{size}'
    with open_url(f'https://huggingface.co/api/models/{repo}?blobs=true',timeout=45) as r:
        info=json.load(r)
    rev=info['sha']
    dest=MODELS/f'base-patch16-{size}'
    dest.mkdir(parents=True,exist_ok=True)
    files=[s['rfilename'] for s in info['siblings']]
    # Safetensors only. Never download duplicate .bin, ONNX, Flax or TF weights.
    wanted=[f for f in files if f.endswith('.safetensors') or f in
            ['config.json','preprocessor_config.json','tokenizer_config.json','special_tokens_map.json','tokenizer.json','spiece.model','sentencepiece.bpe.model','model.safetensors.index.json']]
    start=time.perf_counter()
    for f in wanted:
        print(f'Download {repo}@{rev}: {f}',flush=True)
        target=dest/f
        assert target.resolve().is_relative_to(dest.resolve()), 'Repository file path escaped model directory'
        # Content-addressed revision is explicit in every resolve URL. Standard
        # library streaming permits downloads before conversion deps finish.
        expected_lfs=next((s.get('lfs',{}).get('sha256') for s in info['siblings'] if s['rfilename']==f),None)
        if target.exists() and expected_lfs:
            complete_hash=hashlib.sha256()
            with target.open('rb') as stream:
                for block in iter(lambda:stream.read(4*1024*1024),b''): complete_hash.update(block)
            if complete_hash.hexdigest()==expected_lfs:
                print(f'{f}: existing complete LFS SHA256 verified; skip network',flush=True)
                continue
        previous=dest/'deployment.json'
        if previous.exists():
            old=json.loads(previous.read_text(encoding='utf-8'))
            if old.get('revision')==rev and f in old.get('files',{}) and target.exists():
                if hashlib.sha256(target.read_bytes()).hexdigest()==old['files'][f]['sha256']:
                    continue
        target.parent.mkdir(parents=True,exist_ok=True)
        partial=target.with_suffix(target.suffix+'.partial')
        url=f'https://huggingface.co/{repo}/resolve/{rev}/{f}'
        if f.endswith('.safetensors'):
            from concurrent.futures import ThreadPoolExecutor
            with open_url(urllib.request.Request(url,method='HEAD'),timeout=90) as r:
                total=int(r.headers['content-length']); resolved=r.geturl()
            prefix=partial.stat().st_size if partial.exists() else 0
            assert prefix<=total
            ranges=[(i,s,min(s+64*1024*1024,total)-1) for i,s in enumerate(range(prefix,total,64*1024*1024))]
            def get_part(spec):
                i,s,e=spec
                part=dest/(f+'.'+str(prefix)+f'.part{i}')
                if part.exists() and part.stat().st_size==e-s+1: return part
                for attempt in range(8):
                    try:
                        have=part.stat().st_size if part.exists() else 0
                        if have>e-s+1: raise RuntimeError('Invalid oversized partial range')
                        current=s+have
                        request=urllib.request.Request(resolved,headers={'Range':f'bytes={current}-{e}'})
                        with open_url(request,timeout=90) as r, part.open('ab') as out:
                            if r.status!=206 or not r.headers.get('Content-Range','').startswith(f'bytes {current}-{e}/'):
                                raise RuntimeError('CDN did not honor exact byte range')
                            while True:
                                block=r.read(4*1024*1024)
                                if not block: break
                                out.write(block)
                        assert part.stat().st_size==e-s+1
                        print(f'{f}: range {s}-{e} complete',flush=True)
                        return part
                    except Exception as exc:
                        if attempt==7: raise
                        delay=min(2*(attempt+1),30)
                        headers=getattr(exc,'headers',None)
                        if headers and str(headers.get('Retry-After','')).isdigit(): delay=int(headers['Retry-After'])
                        time.sleep(min(delay,120))
            with ThreadPoolExecutor(max_workers=4) as pool: parts=list(pool.map(get_part,ranges))
            # Each part has exact Content-Range and byte count verified. SHA256
            # over final assembled weights is recorded in deployment.json.
            with partial.open('ab') as out:
                for part in parts:
                    with part.open('rb') as inp:
                        for block in iter(lambda:inp.read(4*1024*1024),b''): out.write(block)
            assert partial.stat().st_size==total
            partial.replace(target)
            for part in parts:
                assert part.resolve().is_relative_to(dest.resolve())
                part.unlink()
        else:
            for attempt in range(3):
                try:
                    with open_url(url,timeout=90) as r, partial.open('wb') as out:
                        while True:
                            block=r.read(4*1024*1024)
                            if not block: break
                            out.write(block)
                    partial.replace(target)
                    break
                except Exception:
                    if attempt==2: raise
                    time.sleep(2)
    hashes={}
    for f in wanted:
        h=hashlib.sha256()
        with (dest/f).open('rb') as stream:
            for block in iter(lambda:stream.read(4*1024*1024),b''): h.update(block)
        expected=next((s.get('lfs',{}).get('sha256') for s in info['siblings'] if s['rfilename']==f),None)
        if expected: assert h.hexdigest()==expected, f'LFS SHA256 mismatch: {f}'
        hashes[f]={'sha256':h.hexdigest(),'expected_lfs_sha256':expected,'bytes':(dest/f).stat().st_size}
    obj={'repo':repo,'revision':rev,'files':hashes,'download_s':time.perf_counter()-start,
         'download_timing_note':'Elapsed current invocation only; may resume pre-existing prefix/parts, so not full historical download wall time. Hash verification included. Never counted as inference.',
         'versions':versions()}
    dump(dest/'deployment.json',obj)
    print(json.dumps(obj,ensure_ascii=False),flush=True)
    return obj


def export(size, manifest=DEFAULT_MANIFEST, results_dir=DEFAULT_RESULTS):
    public_paths,records,identity=sample_set(manifest)
    results_dir=Path(results_dir)
    import torch, openvino as ov
    from transformers import AutoModel, AutoTokenizer, AutoImageProcessor
    torch.set_num_threads(8)
    dest=MODELS/f'base-patch16-{size}'
    meta=json.loads((dest/'deployment.json').read_text(encoding='utf-8'))
    start=time.perf_counter()
    m=AutoModel.from_pretrained(dest,local_files_only=True,trust_remote_code=False,attn_implementation='eager').eval()
    assert m.config.model_type=='siglip',m.config.model_type
    proc=AutoImageProcessor.from_pretrained(dest,local_files_only=True,trust_remote_code=False)
    # Confirm a real, authorized public photograph before conversion/benchmarking.
    # This evidence is separate from the synthetic export-sanity comparison below.
    import numpy as np
    from PIL import Image, ImageOps
    photo=public_paths[0]
    with Image.open(photo) as original:
        real_pixels=proc(images=ImageOps.exif_transpose(original).convert('RGB'),return_tensors='pt')['pixel_values']
    real_start=time.perf_counter()
    with torch.no_grad():
        real_vector=normalize(m.vision_model(pixel_values=real_pixels).pooler_output.numpy())
    real_seconds=time.perf_counter()-real_start
    assert real_vector.shape==(1,768) and np.isfinite(real_vector).all(), 'Real photo model call returned invalid embeddings'
    proof={'status':'ok','backend':'native-pytorch-cpu','model':meta['repo'],'revision':meta['revision'],
           'model_weights_sha256':meta['files']['model.safetensors']['sha256'],
           'public_photo':records[0]['filename'],'photo_sha256':records[0]['sha256'],**identity,
           'input_shape':list(real_pixels.shape),'output_shape':list(real_vector.shape),
           'output_l2_norm':float(np.linalg.norm(real_vector[0])),'forward_seconds':real_seconds,
           'first_eight_values':real_vector[0,:8].tolist(),'versions':versions(),
           'note':'Actual fixed-revision Google SigLIP2 vision-tower forward on a public JPEG, not a mock or synthetic probe. Not a steady throughput benchmark.'}
    dump(results_dir/f'siglip-{size}-real-call-native.json',proof)
    print('REAL PHOTO MODEL CALL OK: '+json.dumps({k:proof[k] for k in ['backend','public_photo','output_shape','output_l2_norm','forward_seconds']}),flush=True)
    tok=AutoTokenizer.from_pretrained(dest,local_files_only=True,trust_remote_code=False)
    class ImageTower(torch.nn.Module):
        def __init__(self,m): super().__init__(); self.tower=m.vision_model
        def forward(self,pixel_values): return self.tower(pixel_values=pixel_values).pooler_output
    class TextTower(torch.nn.Module):
        def __init__(self,m): super().__init__(); self.tower=m.text_model
        def forward(self,input_ids): return self.tower(input_ids=input_ids).pooler_output
    ir=dest/'openvino'; ir.mkdir(exist_ok=True)
    phases={}
    with torch.no_grad():
        t=time.perf_counter()
        im=ov.convert_model(ImageTower(m),example_input=torch.zeros(1,3,size,size),input=[(-1,3,size,size)])
        ov.save_model(im,ir/'image.xml',compress_to_fp16=True)
        phases['image_export_s']=time.perf_counter()-t
        t=time.perf_counter()
        tm=ov.convert_model(TextTower(m),example_input=torch.zeros(1,64,dtype=torch.long),input=[(-1,64)])
        ov.save_model(tm,ir/'text.xml',compress_to_fp16=True)
        phases['text_export_s']=time.perf_counter()-t
    # A synthetic tensor sanity check validates exported features against native
    # same-checkpoint PyTorch; not counted as public-photo throughput.
    import numpy as np
    with torch.no_grad():
        pixel=torch.zeros(1,3,size,size)
        ref=normalize(ImageTower(m)(pixel).numpy())
    core=ov.Core(); check=core.compile_model(im,'CPU',{'INFERENCE_NUM_THREADS':8,'INFERENCE_PRECISION_HINT':'f32'})
    actual=normalize(check([pixel.numpy()])[0])
    cosine=float(np.sum(ref*actual))
    assert cosine>.999, f'Export image sanity cosine {cosine}'
    obj={'status':'ok','repo':meta['repo'],'revision':meta['revision'],**identity,'model_type':m.config.model_type,'embedding_dim':m.config.vision_config.hidden_size,
         'official_processor':proc.to_dict(),'l2_normalization':'explicit after pooler_output', 'ir_weights':'FP16 compressed, not INT8',
         'native_torch_vs_openvino_synthetic_image_cosine':cosine,
         'export_total_s':time.perf_counter()-start,**phases,'versions':versions()}
    dump(ir/'export.json',obj)
    return obj


class MemorySampler:
    def __init__(self):
        import psutil
        self.p=psutil.Process(); self.psutil=psutil; self.done=False; self.rss=[]; self.system=[]
        self.t=threading.Thread(target=self.run,daemon=True)
    def run(self):
        while not self.done:
            self.rss.append(self.p.memory_info().rss); self.system.append(self.psutil.virtual_memory().used)
            time.sleep(.02)
    def __enter__(self): self.t.start(); return self
    def __exit__(self,*exc): self.done=True; self.t.join()
    def result(self):
        return {'process_peak_rss_bytes':max(self.rss,default=0),'system_used_peak_bytes':max(self.system,default=0),
                'sample_interval_s':.02,'note':'Process RSS and Windows system used memory proxy; NOT dedicated/shared GPU VRAM.'}


def sample_set(manifest=DEFAULT_MANIFEST):
    """Validate one immutable manifest snapshot and its explicitly listed sources.

    No directory scans, project-root fallback, bare-string records or networking.
    The returned identity retains manifest metadata and exact photo order.
    """
    path=Path(manifest).resolve()
    raw=path.read_bytes()
    records=json.loads(raw.decode('utf-8'))
    if not isinstance(records,list) or not records:
        raise ValueError('Expected a nonempty public-photo manifest array')
    out=[]; seen=set()
    for rec in records:
        if not isinstance(rec,dict): raise ValueError('Attributed SHA256 photo records are required; strings are forbidden')
        for key in ('filename','source_url','license','license_url','source_credit','sha256'):
            if not isinstance(rec.get(key),str) or not rec[key].strip(): raise ValueError(f'Missing public-photo provenance: {key}')
        for key in ('source_url','license_url'):
            url=urlsplit(rec[key])
            if url.scheme!='https' or not url.netloc: raise ValueError(f'Expected an HTTPS provenance URL: {key}')
        if not isinstance(rec.get('tags'),list) or not rec['tags'] or not all(isinstance(tag,str) and tag for tag in rec['tags']):
            raise ValueError('Nonempty manually described tags are required')
        if not re.fullmatch('[0-9a-f]{64}',rec['sha256']): raise ValueError('Invalid public-photo SHA256')
        name=rec['filename']; relative=PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts or ':' in name or '\\' in name:
            raise ValueError('Sample outside authorized manifest directory')
        photo=(path.parent/name).resolve()
        if not photo.is_relative_to(path.parent): raise ValueError('Sample outside authorized manifest directory')
        if photo in seen: raise ValueError('Duplicate public-photo filename')
        seen.add(photo)
        if not photo.is_file() or hashlib.sha256(photo.read_bytes()).hexdigest()!=rec['sha256']:
            raise ValueError(f'Missing or changed public photo: {name}; no implicit network fallback')
        out.append(photo)
    identity={'manifest_path':str(path),'manifest_sha256':hashlib.sha256(raw).hexdigest(),
              'sample_files':[rec['filename'] for rec in records],
              'sample_sha256':[rec['sha256'] for rec in records]}
    return out,records,identity


def sample_files(manifest=DEFAULT_MANIFEST):
    paths,records,_=sample_set(manifest)
    return paths,records


def assert_same_samples(left,right):
    """Never align embeddings by count alone, or compare legacy untracked data."""
    keys=('manifest_path','manifest_sha256','sample_files','sample_sha256')
    for item in (left,right):
        if not all(item.get(key) for key in keys): raise ValueError('Sample identity missing; rerun this dataset explicitly')
        if not isinstance(item['sample_files'],list) or not isinstance(item['sample_sha256'],list) or len(item['sample_files'])!=len(item['sample_sha256']):
            raise ValueError('Invalid ordered sample identity')
    if any(left[key]!=right[key] for key in keys):
        raise ValueError('Different manifest, photo hashes or photo order; cross-dataset comparison rejected')


def assert_comparable_results(left,right):
    assert_same_samples(left,right)
    if any(left.get(key)!=right.get(key) or left.get(key) is None for key in ('revision','size','embedding_dim')):
        raise ValueError('Different checkpoint, image size or embedding dimension; vector comparison rejected')


def power_status():
    if sys.platform!='win32': return {'status':'unavailable'}
    import ctypes
    class Status(ctypes.Structure):
        _fields_=[('ACLineStatus',ctypes.c_ubyte),('BatteryFlag',ctypes.c_ubyte),
                  ('BatteryLifePercent',ctypes.c_ubyte),('SystemStatusFlag',ctypes.c_ubyte),
                  ('BatteryLifeTime',ctypes.c_ulong),('BatteryFullLifeTime',ctypes.c_ulong)]
    s=Status()
    ok=ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
    out={'ok':bool(ok),**{n:int(getattr(s,n)) for n,t in s._fields_},
         'interpretation':'ACLineStatus 0=offline, 1=online, 255=unknown; battery life percent 255=unknown; read only, no power settings changed.'}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes') as key:
            out['active_power_scheme_guid']=winreg.QueryValueEx(key,'ActivePowerScheme')[0]
    except OSError as exc: out['active_power_scheme_error']=str(exc)
    return out


def normalize(x):
    import numpy as np
    x=np.asarray(x,dtype=np.float32)
    return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-12)


def stats(times,batch):
    import numpy as np
    return {'batches':len(times),'images':len(times)*batch,'total_s':sum(times),'throughput_images_s':len(times)*batch/sum(times),
            'batch_latency_median_ms':float(np.median(times)*1000),'batch_latency_p95_ms':float(np.percentile(times,95)*1000),
            'per_image_median_ms':float(np.median(times)*1000/batch),'per_image_p95_ms':float(np.percentile(times,95)*1000/batch),
            'raw_batch_seconds':times,'per_image_definition':'synchronous batch latency / batch size (not independent image latency)'}


def benchmark(size,dev,batch,repeats,warmup,manifest=DEFAULT_MANIFEST):
    paths,records,identity=sample_set(manifest)
    import openvino as ov, numpy as np
    from PIL import Image
    from transformers import AutoImageProcessor
    dest=MODELS/f'base-patch16-{size}'
    power_before=power_status()
    proc=AutoImageProcessor.from_pretrained(dest,local_files_only=True,trust_remote_code=False)
    assert proc.image_mean==[.5,.5,.5] and proc.image_std==[.5,.5,.5]
    assert int(proc.resample)==2, 'Official SigLIP2 FixRes expects bilinear resize'
    assert proc.size=={'height':size,'width':size}, proc.size
    def preprocess(ps):
        ims=[]
        for p in ps:
            with Image.open(p) as im: ims.append(im.convert('RGB'))
        return proc(images=ims,return_tensors='np')['pixel_values']
    c=ov.Core()
    meta=json.loads((dest/'deployment.json').read_text(encoding='utf-8'))
    with MemorySampler() as mem:
        t=time.perf_counter(); model=c.read_model(dest/'openvino/image.xml'); model.reshape([batch,3,size,size]); load_s=time.perf_counter()-t
        config={'PERFORMANCE_HINT':'LATENCY'}
        if dev=='CPU': config.update({'INFERENCE_NUM_THREADS':8,'NUM_STREAMS':1,'INFERENCE_PRECISION_HINT':'f32'})
        t=time.perf_counter(); compiled=c.compile_model(model,dev,config); compile_s=time.perf_counter()-t
        req=compiled.create_infer_request()
        # Cycle public samples only; every measured repetition processes all distinct
        # photographs at least once; final batch pads by repeating first samples.
        groups=[ [paths[(j+k)%len(paths)] for k in range(batch)] for j in range(0,len(paths),batch)]
        arrays=[preprocess(g) for g in groups]
        def infer(arr): return req.infer({0:arr})[compiled.output(0)].copy()
        t=time.perf_counter(); first=infer(arrays[0]); first_s=time.perf_counter()-t
        for _ in range(warmup): infer(arrays[0])
        pure=[]; pp=[]; e2e=[]
        for _ in range(repeats):
            for arr in arrays:
                t=time.perf_counter(); infer(arr); pure.append(time.perf_counter()-t)
        for _ in range(repeats):
            for g in groups:
                t=time.perf_counter(); preprocess(g); pp.append(time.perf_counter()-t)
        for _ in range(repeats):
            for g in groups:
                t=time.perf_counter(); normalize(infer(preprocess(g))); e2e.append(time.perf_counter()-t)
        vec=np.concatenate([normalize(infer(a)) for a in arrays],axis=0)[:len(paths)]
        assert vec.shape==(len(paths),768) and np.isfinite(vec).all(), 'Invalid SigLIP2 embeddings'
        resolved={}
        for key in ['INFERENCE_PRECISION_HINT','NUM_STREAMS','INFERENCE_NUM_THREADS','EXECUTION_DEVICES']:
            try: resolved[key]=str(compiled.get_property(key))
            except Exception: pass
    return {'status':'ok','size':size,'device':dev,'batch':batch,'versions':versions(),'repo':meta['repo'],'revision':meta['revision'],**identity,
            'device_info':device_info(c,dev),'config':config,'resolved_config':resolved,'power_before':power_before,'power_after':power_status(),'unique_public_photos':len(paths),
            'warmup_batches':warmup,'steady_repetitions':repeats,'batches_per_repeat':len(groups),'padded_images_per_repeat':len(groups)*batch-len(paths),
            'load_ir_s':load_s,'compile_s':compile_s,'first_infer_s':first_s,'pure_infer':stats(pure,batch),'preprocess_decode_resize_normalize':stats(pp,batch),
            'end_to_end':stats(e2e,batch),'memory':mem.result(),'embedding_dim':int(vec.shape[1]),'l2_explicit':True,'embeddings':vec.tolist(),
            'timing_notes':'Synchronous single request, no async streams; pure infer includes Python synchronous call and output copy, excludes L2. Model download, load, compile, first infer, warmup excluded from steady metrics. E2E includes image disk open/decode, official resize/normalize, image inference, explicit L2. Text tower not run per image. File cache may be warm; no disk cache flush. Other project agents may download dependencies/models concurrently but no concurrent large model inference was authorized; battery/power states are recorded, not controlled.'}


def retrieval(size,manifest=DEFAULT_MANIFEST,results_dir=DEFAULT_RESULTS,devices=('CPU','GPU','NPU'),batches=(1,4,8)):
    _,records,identity=sample_set(manifest)
    results_dir=Path(results_dir)
    base=json.loads((results_dir/f'siglip-{size}-CPU-b1.json').read_text(encoding='utf-8'))
    if base.get('status')!='ok': raise ValueError('CPU b1 baseline unavailable')
    assert_same_samples(base,identity)  # Reject other datasets BEFORE native imports.
    if base.get('size')!=size or base.get('embedding_dim')!=768 or not base.get('revision'):
        raise ValueError('Expected a tracked Base CPU b1 baseline for this size')
    import openvino as ov, numpy as np
    from transformers import AutoTokenizer
    dest=MODELS/f'base-patch16-{size}'
    deployment=json.loads((dest/'deployment.json').read_text(encoding='utf-8'))
    if deployment['revision']!=base['revision']: raise ValueError('Text checkpoint differs from image baseline')
    v=np.array(base['embeddings'],np.float32); paths=base['sample_files']
    if v.shape!=(len(records),768) or not np.isfinite(v).all(): raise ValueError('Baseline vectors do not match ordered public samples')
    queries=list(GROWTH_QUERIES)
    tok=AutoTokenizer.from_pretrained(dest,local_files_only=True,trust_remote_code=False)
    ids=tok(queries,padding='max_length',max_length=64,truncation=True,return_tensors='np')['input_ids']
    c=ov.Core(); model=c.read_model(dest/'openvino/text.xml'); model.reshape([len(queries),64])
    t=time.perf_counter(); cm=c.compile_model(model,'CPU',{'INFERENCE_NUM_THREADS':8,'NUM_STREAMS':1,'INFERENCE_PRECISION_HINT':'f32'}); cs=time.perf_counter()-t
    t=time.perf_counter(); text=normalize(cm([ids])[0]); ts=time.perf_counter()-t
    top5=[]
    for q,sv in zip(queries,text@v.T):
        order=np.argsort(-sv)[:5]; top5.append({'query':q,'top5':[{'file':paths[i],'cosine':float(sv[i])} for i in order]})
    sims=v@v.T; np.fill_diagonal(sims,-np.inf)
    pairs=[{'image':paths[i],'nearest':paths[int(np.argmax(sims[i]))],'cosine':float(np.max(sims[i]))} for i in range(len(v))] if len(v)>1 else []
    comparisons=[]; rejected=[]
    for d in devices:
        for b in batches:
            f=results_dir/f'siglip-{size}-{d}-b{b}.json'
            if f.exists():
                a=json.loads(f.read_text(encoding='utf-8'))
                if a.get('status')=='ok':
                    try: assert_comparable_results(base,a)
                    except ValueError as error:
                        rejected.append({'device':d,'batch':b,'error':str(error)})
                        continue
                    w=np.array(a['embeddings'],np.float32)
                    if w.shape!=v.shape or not np.isfinite(w).all():
                        rejected.append({'device':d,'batch':b,'error':'Invalid embedding shape or values'})
                        continue
                    csim=np.sum(v*w,axis=1)
                    comparisons.append({'device':d,'batch':b,'cosine_vs_CPU_b1_min':float(csim.min()),'cosine_vs_CPU_b1_mean':float(csim.mean()),'max_abs_vector_delta':float(np.max(abs(v-w)))})
    out={'status':'ok','size':size,'revision':base['revision'],'embedding_dim':768,**identity,
         'same_checkpoint_text_tower':True,'text_device':'CPU','text_compile_s':cs,'text_infer_s':ts,
         'versions':versions(),'text_embedding_dim':int(text.shape[1]),'chinese_query_top5':top5,
         'image_nearest_neighbors':pairs,'vector_consistency':comparisons,'rejected_comparisons':rejected,
         'note':'Different children in public demo photographs, not one child\'s real growth history. Unlabelled qualitative retrieval only; NOT accuracy. Cosines are not probabilities.'}
    dump(results_dir/f'siglip-{size}-retrieval.json',out)
    return out


def report(manifest=DEFAULT_MANIFEST,results_dir=DEFAULT_RESULTS,sizes=(224,384),devices=('CPU','GPU','NPU'),batches=(1,4,8)):
    import datetime
    _,records,identity=sample_set(manifest)
    results_dir=Path(results_dir)
    lines=['# SigLIP2 Base 本机公开摄影结果', '', f'生成时间：{datetime.datetime.now().astimezone().isoformat()}', '',
           f'- 当前 manifest：`{identity["manifest_path"]}`', f'- manifest SHA256：`{identity["manifest_sha256"]}`',
           f'- 当前公开照片：{len(records)} 张；逐张出处、许可、署名、SHA256 均已核验，顺序与 manifest 一致。',
           '- 成长主题默认集是不同儿童的公开演示照片，不是一个孩子的真实成长史。显式选择其他公开集时，以该 manifest 的来源为准。',
           '- Base FixRes224/384，768维，官方 bilinear、mean/std=.5、显式L2；图文塔独立，图片循环不重复文本推理。',
           '- 下载、加载、编译、首次与暖机不计入稳态；每图延迟是批延迟/batch。E2E含磁盘解码、预处理、推理和L2；文件缓存可能已热。',
           '- RSS/系统已用内存不是GPU VRAM；这是未严格标注的小型公开集，不宣称准确率。',
           f'- 许可（以来源页为准）：{"；".join(sorted({rec["license"] for rec in records}))}', '',
           '## 实测（仅接纳当前 manifest/hash/图片顺序完全相同的结果）', '',
           '|尺寸|设备|B|纯infer 图/s|E2E 图/s|纯infer 每图中位/p95 ms|E2E 每图中位/p95 ms|编译s|首次ms|峰RSS MiB|',
           '|---|---|---|---|---|---|---|---|---|---|---|']
    failures=[]; details=[]; accepted=0
    for size in sizes:
        for dev in devices:
            for b in batches:
                f=results_dir/f'siglip-{size}-{dev}-b{b}.json'
                if not f.exists(): continue
                r=json.loads(f.read_text(encoding='utf-8'))
                if r.get('status')!='ok':
                    failures.append(f'- {size}/{dev}/B{b}: {r.get("status")}：{str(r.get("error","timeout "+str(r.get("timeout_s"))))[:1000]}')
                    continue
                try: assert_same_samples(r,identity)
                except ValueError as error:
                    failures.append(f'- {f.name}: 排除：{error}')
                    continue
                accepted+=1
                i=r['pure_infer']; e=r['end_to_end']
                lines.append(f"|{size}|{dev}|{b}|{i['throughput_images_s']:.2f}|{e['throughput_images_s']:.2f}|{i['per_image_median_ms']:.2f}/{i['per_image_p95_ms']:.2f}|{e['per_image_median_ms']:.2f}/{e['per_image_p95_ms']:.2f}|{r['compile_s']:.2f}|{r['first_infer_s']*1000:.1f}|{r['memory']['process_peak_rss_bytes']/1024**2:.1f}|")
                details += [f'- {size}/{dev}/B{b}: checkpoint={r.get("repo","unknown")}@{r.get("revision","unknown")}；实际照片={r.get("unique_public_photos")}；warmup={r.get("warmup_batches")}；repeats={r.get("steady_repetitions")}；batches/repeat={r.get("batches_per_repeat")}；padding/repeat={r.get("padded_images_per_repeat")}',
                            f'  - versions: `{json.dumps(r.get("versions",{}),ensure_ascii=False)}`',
                            f'  - requested/resolved: `{json.dumps(r.get("config",{}),ensure_ascii=False)}` / `{json.dumps(r.get("resolved_config",{}),ensure_ascii=False)}`',
                            f'  - power before/after: `{json.dumps(r.get("power_before",{}),ensure_ascii=False)}` / `{json.dumps(r.get("power_after",{}),ensure_ascii=False)}`']
    if not accepted: lines.append('当前目录尚无来源身份匹配的成功实测；不把历史记录当作本轮结果。')
    lines += ['', '## 本轮记录的版本与参数', *details]
    lines += ['', '## 向量一致性与定性检索']
    for size in sizes:
        f=results_dir/f'siglip-{size}-retrieval.json'
        if not f.exists(): continue
        r=json.loads(f.read_text(encoding='utf-8'))
        try: assert_same_samples(r,identity)
        except ValueError as error:
            failures.append(f'- {f.name}: 排除：{error}')
            continue
        for value in r.get('vector_consistency',[]):
            lines.append(f'- {size}/{value["device"]}/B{value["batch"]}: cosine min/mean = {value["cosine_vs_CPU_b1_min"]:.6f}/{value["cosine_vs_CPU_b1_mean"]:.6f}')
        for query in r.get('chinese_query_top5',[]):
            desc='；'.join(f'{Path(item["file"]).name} ({item["cosine"]:.3f})' for item in query['top5'])
            lines.append(f'- {size} 中文“{query["query"]}” Top5：{desc}')
        for value in r.get('rejected_comparisons',[]):
            failures.append(f'- {size}/{value["device"]}/B{value["batch"]}: 拒绝比较：{value["error"]}')
    if failures: lines += ['', '## 失败、来源不符或不可比较', *failures]
    command=f'data/ai-runtime/siglip/.venv/Scripts/python.exe scripts/benchmark_siglip.py --benchmark --retrieval --report --sizes {" ".join(map(str,sizes))} --devices {" ".join(devices)} --batches {" ".join(map(str,batches))} --manifest "{identity["manifest_path"]}" --results-dir "{results_dir.resolve()}"'
    lines += ['', '## 重跑', f'`{command}`',
              '默认离线；仅显式 --download 联网拉模型。--timeout 为每 worker 总上限；warmup/repeats/精度以每项 JSON 实际记录为准。',
              '完整逐批时长、照片SHA与有序文件、向量、来源拒绝原因及失败traceback见本结果目录；不会读取默认结果目录外的历史测量。']
    results_dir.mkdir(parents=True,exist_ok=True)
    out=results_dir/'siglip-summary.md'; out.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(str(out),flush=True)
    return out

def parse_args(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for flag in ['probe','download','export','benchmark','retrieval','report']: p.add_argument('--'+flag,action='store_true')
    p.add_argument('--sizes',nargs='+',type=int,default=[224],choices=[224,384]); p.add_argument('--devices',nargs='+',default=['CPU','GPU','NPU'])
    p.add_argument('--batches',nargs='+',type=int,default=[1,4,8]); p.add_argument('--repeats',type=int,default=3); p.add_argument('--warmup',type=int,default=2)
    p.add_argument('--timeout',type=int,default=240); p.add_argument('--worker',choices=['probe','benchmark','export','retrieval']); p.add_argument('--output',type=Path)
    p.add_argument('--manifest',type=Path,default=DEFAULT_MANIFEST,help='Attributed SHA256 public-photo manifest; sources must stay inside its directory')
    p.add_argument('--results-dir',type=Path,default=DEFAULT_RESULTS,help='Isolated measurement/report directory; default does not overwrite historic results')
    a=p.parse_args(argv)
    a.manifest=a.manifest.resolve(); a.results_dir=a.results_dir.resolve()
    if a.worker and a.output is None: p.error('Worker requires --output')
    return a


def main(argv=None):
    a=parse_args(argv); a.results_dir.mkdir(parents=True,exist_ok=True)
    common={'manifest':a.manifest,'results_dir':a.results_dir}
    if a.worker:
        try:
            if a.worker=='probe': obj=probe(a.devices[0])
            elif a.worker=='export': obj=export(a.sizes[0],a.manifest,a.results_dir)
            elif a.worker=='retrieval': obj=retrieval(a.sizes[0],a.manifest,a.results_dir,a.devices,a.batches)
            else: obj=benchmark(a.sizes[0],a.devices[0],a.batches[0],max(3,a.repeats),max(2,a.warmup),a.manifest)
        except Exception as e: obj={'status':'failed','error':str(e),'traceback':traceback.format_exc(),'versions':versions()}
        obj.setdefault('manifest_path',str(a.manifest)); obj['results_dir']=str(a.results_dir)
        obj['worker_exit_strategy']='Isolated native worker exits after synchronous result writes and flushed logs; avoids observed PyTorch/OpenVINO Windows interpreter-teardown stall.'
        dump(a.output,obj); print(json.dumps({k:v for k,v in obj.items() if k!='embeddings'},ensure_ascii=False),flush=True)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(0 if obj.get('status')=='ok' else 1)
    if a.probe:
        import openvino as ov
        c=ov.Core(); data={'versions':versions(),'available_devices':c.available_devices,'devices':[]}
        for dev in a.devices:
            data['devices'].append(child(['--worker','probe','--devices',dev],a.results_dir/f'siglip-probe-{dev}.json',120,**common))
        dump(a.results_dir/'siglip-probe.json',data)
    for size in a.sizes:
        if a.download: download(size)
        if a.export:
            exported=child(['--worker','export','--sizes',str(size)],a.results_dir/f'siglip-{size}-export.json',600,**common)
            if exported.get('status')!='ok':
                raise RuntimeError(f'{size} export failed; see siglip-{size}-export.json and log. Device benchmark not attempted.')
        if a.benchmark:
            for dev in a.devices:
                for batch in a.batches:
                    child(['--worker','benchmark','--sizes',str(size),'--devices',dev,'--batches',str(batch),'--repeats',str(a.repeats),'--warmup',str(a.warmup)],a.results_dir/f'siglip-{size}-{dev}-b{batch}.json',a.timeout,**common)
        if a.retrieval:
            child(['--worker','retrieval','--sizes',str(size),'--devices',*a.devices,'--batches',*map(str,a.batches)],a.results_dir/f'siglip-{size}-retrieval.json',a.timeout,**common)
    if a.report: report(a.manifest,a.results_dir,a.sizes,a.devices,a.batches)

if __name__=='__main__': main()
