"""Explicitly download the largest official SigLIP2 FixRes checkpoint.

Only official, immutable Google safetensors and its tokenizer/config are fetched.
Reuses the range-resume / signed-URL refresh / LFS SHA256-verified downloader.
This prepares weights; it does not silently switch a live photo index.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from benchmark_gemma import download

ROOT=Path(__file__).resolve().parents[1]
REPO='google/siglip2-giant-opt-patch16-384'
REVISION='a713301b217d38485fb2204c808367d10bc3cc40'
MODEL=ROOT/'data/models/siglip2/giant-opt-patch16-384'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download',action='store_true')
    parser.add_argument('--connections',type=int,choices=range(1,9),default=8,help='Concurrent official byte ranges (default 8; respects Retry-After)')
    args=parser.parse_args()
    if not args.download:
        parser.error('Explicit --download is required; no model was downloaded')
    import httpx, time
    for attempt in range(3):
        try:
            download(SimpleNamespace(repo=REPO,revision=REVISION,model=MODEL,safetensors_only=True,connections=args.connections))
            break
        except (httpx.HTTPError, TimeoutError) as error:
            print('Official download retry '+str(attempt+1)+': '+type(error).__name__+'; all saved ranges retained',flush=True)
            if attempt==2:
                raise
            time.sleep(5*(attempt+1))
    raw=json.loads((MODEL/'benchmark-model-manifest.json').read_text(encoding='utf8'))
    metadata={'repo':REPO,'revision':REVISION,'family':'giant-opt','image_size':384,
              'embedding_dim':1536,'parameter_count':1871885426,'checkpoint_dtype':'FP32',
              'requested_ir_dtype':'FP32','integer_quantization':False,
              'files':{entry['name']:{key:entry[key] for key in ('sha256','bytes','expected_lfs_sha256')} for entry in raw['files']},
              'status':'weights-verified-not-yet-exported-or-active',
              'note':'Maximum model requested by user. Existing Base index remains usable until real full-model validation and reindexing succeed.'}
    (MODEL/'deployment.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:metadata[k] for k in ('repo','revision','parameter_count','checkpoint_dtype','status')},indent=2),flush=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
