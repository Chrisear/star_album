"""Generate a standard, locally reviewable photo index with the deployed SigLIP model.

Default source is the explicitly downloaded public sample album, never a private path.
A custom source requires an explicit --config. No install/download is performed here.
"""
import argparse
from dataclasses import replace
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps/api'))
DEFAULT_CONFIG = ROOT / 'data/benchmarks/growth-sample-library/library.config.json'
SAMPLE_MANIFEST = ROOT / 'data/benchmarks/growth-sample-photos/manifest.json'
CHOICE = ROOT / 'data/benchmarks/results/local-model-choice.json'


class ModelNotReady(RuntimeError):
    pass


def choose(args):
    choice = json.loads(CHOICE.read_text(encoding='utf8')) if CHOICE.is_file() else {}
    size = int(choice.get('siglip_size', 224))
    device = choice.get('siglip_device', 'CPU') if args.device == 'AUTO' else args.device
    batch = args.batch or int(choice.get('siglip_batch', 1))
    family = choice.get('siglip_variant', 'base')
    precision = choice.get('siglip_ir_precision', 'fp16').upper()
    if family not in ('base','giant-opt') or precision not in ('FP16','FP32'):
        raise ValueError('Unsupported local SigLIP model preference')
    folder = ROOT / f'data/models/siglip2/{family}-patch16-{size}'
    deployment = folder / 'deployment.json'
    if not deployment.is_file() or not (folder / 'openvino/image.xml').is_file():
        raise ModelNotReady('SigLIP deployment/export not ready. Finish the explicit benchmark setup; no model is downloaded by process.')
    model = json.loads(deployment.read_text(encoding='utf8'))
    model['family']=family
    model['requested_ir_dtype']=precision
    model.setdefault('embedding_dim',1536 if family=='giant-opt' else 768)
    if family=='giant-opt':
        if precision!='FP32' or model['embedding_dim']!=1536 or size!=384:
            raise ModelNotReady('Maximum preset requires verified Giant/384, 1536-dimensional FP32 export')
        marker=folder/'openvino/export.json'
        if not marker.is_file():
            raise ModelNotReady('Maximum SigLIP weights are not yet fully exported and verified; the existing Base photo preview remains usable.')
        exported=json.loads(marker.read_text(encoding='utf8'))
        if exported.get('status')!='ok' or exported.get('storage_precision')!='FP32' or exported.get('embedding_dim')!=1536:
            raise ModelNotReady('Maximum SigLIP FP32 export verification has not passed')
    return size, device, batch, folder, model


class SiglipEncoder:
    def __init__(self, config, folder, size, device, dimension=768, precision='FP16'):
        self.model_key = config.model_key
        self.size = size
        self.batch = config.batch_size
        self.config = config
        self.folder = folder
        self.device = device
        self.dimension = dimension
        self.precision = precision
        self.compiled = None
        self.compile_seconds = 0.0

    def _load(self):
        if self.compiled is not None:
            return
        if self.dimension==1536:
            from benchmark_siglip_max import validate_export
            validate_export(self.folder)
        import openvino as ov
        core = ov.Core()
        model = core.read_model(self.folder / 'openvino/image.xml')
        model.reshape([self.batch, 3, self.size, self.size])
        settings = {'PERFORMANCE_HINT': 'LATENCY', 'CACHE_DIR': str(ROOT / f'data/cache/openvino/library-{self.folder.name}-{self.precision.lower()}-{self.device.lower()}')}
        if self.precision=='FP32':
            settings['INFERENCE_PRECISION_HINT']='f32'
        if self.device == 'CPU':
            settings.update({'INFERENCE_NUM_THREADS': self.config.cpu_threads, 'NUM_STREAMS': 1, 'INFERENCE_PRECISION_HINT': 'f32'})
        started = time.perf_counter()
        self.compiled = core.compile_model(model, self.device, settings)
        self.compile_seconds = time.perf_counter()-started

    def encode(self, paths):
        import numpy as np
        from PIL import Image, ImageOps
        images=[]
        for path in paths:
            with Image.open(path) as original:
                image=ImageOps.exif_transpose(original).convert('RGB').resize((self.size,self.size),Image.Resampling.BILINEAR)
                pixels=(np.asarray(image,dtype=np.float32)/255.0-.5)/.5
                images.append(pixels.transpose(2,0,1))
        count=len(images)
        if not count:
            return np.empty((0,self.dimension),dtype=np.float32)
        while len(images)<self.batch:
            images.append(images[-1])
        self._load()
        result=np.asarray(self.compiled([np.stack(images).astype(np.float32)])[0],dtype=np.float32)[:count]
        if result.shape!=(count,self.dimension):
            raise ValueError('Unexpected model embedding dimension: '+str(result.shape))
        norms=np.linalg.norm(result,axis=1,keepdims=True)
        if not np.isfinite(result).all() or np.any(norms<=0):
            raise ValueError('Invalid model embeddings')
        return result/norms


def main(argv=None, *, _isolated_cli=False):
    def finish(code):
        if _isolated_cli:
            # Native OpenVINO object/interpreter teardown stalled on this Windows
            # host after successful writes. All transactions/files are closed here;
            # let the OS release this short-lived worker's remaining native handles.
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
        return code
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--device',choices=['AUTO','CPU','GPU','NPU'],default='AUTO')
    parser.add_argument('--batch',type=int)
    parser.add_argument('--limit',type=int)
    args=parser.parse_args(argv)
    if args.batch is not None and not 1<=args.batch<=128:
        parser.error('batch must be 1..128')
    if args.limit is not None and args.limit<1:
        parser.error('limit must be positive')
    # Validate explicit source selection before touching models or creating outputs.
    if args.config and not args.config.expanduser().is_file():
        print('Configuration missing: '+str(args.config),file=sys.stderr)
        return finish(3)
    if not args.config and not SAMPLE_MANIFEST.is_file():
        print('Public sample photos not prepared; explicitly prepare samples first.',file=sys.stderr)
        return finish(3)
    try:
        from app.library.config import load_config
        if not args.config:
            from hashlib import sha256
            entries=json.loads(SAMPLE_MANIFEST.read_text(encoding='utf8'))
            allowed=set()
            for entry in entries:
                path=(SAMPLE_MANIFEST.parent/entry['filename']).resolve()
                if not path.is_relative_to((SAMPLE_MANIFEST.parent/'sources').resolve()):
                    raise ValueError('Unsafe public sample path')
                if sha256(path.read_bytes()).hexdigest()!=entry['sha256']:
                    raise ValueError('Public sample hash mismatch: '+entry['filename'])
                allowed.add(path)
            present={p.resolve() for p in (SAMPLE_MANIFEST.parent/'sources').rglob('*')
                     if p.is_file() and p.suffix.lower() in ('.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff','.heic','.heif')}
            if present!=allowed:
                raise ValueError('Unexpected image files in public sample folder; no private files were processed')
        size,device,batch,folder,deployment=choose(args)
        recipe=(f'siglip2-giant-opt-fixres{size}-bilinear-rgb-half-l2-ov-fp32-v1' if deployment['family']=='giant-opt'
                else f'siglip2-fixres{size}-bilinear-rgb-half-l2-ov-fp16-v1')
        if args.config:
            config_path=args.config.expanduser().resolve()
            config=load_config(config_path)
            config=replace(config,model_name=deployment['repo'],model_revision=deployment['revision'],
                           embedding_recipe=recipe,batch_size=batch,offline=True)
        else:
            config_path=DEFAULT_CONFIG
            config_path.parent.mkdir(parents=True,exist_ok=True)
            raw={'source_id':'public-child-growth-samples-v1','source_root':'../growth-sample-photos/sources',
                 'data_dir':'./library','model_name':deployment['repo'],'model_revision':deployment['revision'],
                 'embedding_recipe':recipe,'similarity_threshold':.85,'batch_size':batch,'cpu_threads':8,
                 'thumbnail_size':480,'preview_size':1600,'offline':True,'allow_empty_source':False}
            # This is a dedicated generated sample configuration, never a user config.
            config_path.write_text(json.dumps(raw,indent=2),encoding='utf8')
            config=load_config(config_path)
        from app.library.pipeline import Pipeline
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
        started=time.perf_counter()
        pipeline=Pipeline(config)
        indexed=pipeline.index(args.limit)
        encoder=SiglipEncoder(config,folder,size,device,dimension=deployment['embedding_dim'],precision=deployment['requested_ir_dtype'])
        embedded=pipeline.embed(encoder=encoder)
        clustered=pipeline.cluster(model_key=encoder.model_key)
        from app.library.geography import index_places
        demo_places=None
        if not args.config:
            demo_places={Path(entry['filename']).name:entry['demo_place'] for entry in entries if entry.get('demo_place')}
        geography=index_places(config,demo_places=demo_places)
        if not args.config:
            entries=json.loads(SAMPLE_MANIFEST.read_text(encoding='utf8'))
            with pipeline.store.connect() as database:
                for position,entry in enumerate(entries):
                    relative=Path(entry['filename']).name
                    database.execute('UPDATE photos SET title=? WHERE source_id=? AND relative_path=?',
                                     (entry['title'],config.source_id,relative))
                    demo_date=f'2026-{7+position//6:02d}-{1+position%6:02d}T12:00:00'
                    database.execute("UPDATE photos SET taken_at=?,date_source='sample_demo' WHERE source_id=? AND relative_path=? AND date_source IN ('file_mtime','sample_demo')",
                                     (demo_date,config.source_id,relative))
            config.data_dir.joinpath('SAMPLE_ATTRIBUTION.json').write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf8')
        report={'source':'explicit-config' if args.config else 'public-child-growth-samples',
                'generated_at':datetime.now(timezone.utc).isoformat(),'config_path':str(config_path),
                'device':device,'batch':batch,'model_key':encoder.model_key,'compile_seconds':encoder.compile_seconds,
                'index':indexed,'embed':embedded,'cluster':clustered,'geography':geography,'total_seconds':time.perf_counter()-started,
                'database':str(config.database),'preview':'project.bat preview' + (' -Config "'+str(config_path)+'"' if args.config else '')}
        report['worker_lifecycle']='CLI exits after committed database and synchronous report writes; native handles are released by the OS.'
        config.data_dir.parent.joinpath('processing-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
        return finish(2 if indexed.get('errors') or embedded.get('errors') or geography.get('errors') else 0)
    except ModelNotReady as error:
        print(str(error),file=sys.stderr)
        return finish(4)
    except ImportError as error:
        print('Inference dependency missing in the isolated SigLIP environment: '+str(error),file=sys.stderr)
        return finish(5)
    except (OSError,ValueError,KeyError) as error:
        print(type(error).__name__+': '+str(error),file=sys.stderr)
        return finish(3)
    except KeyboardInterrupt:
        print('Interrupted; committed photos/features are retained for the next run.',file=sys.stderr)
        return finish(130)
    except Exception:
        import traceback
        traceback.print_exc()
        return finish(1)


if __name__ == '__main__':
    raise SystemExit(main(_isolated_cli=True))
