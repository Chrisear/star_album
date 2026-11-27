"""Explicit local worker. status uses stdlib only and never initializes Store.

Exit codes: 0 success; 1 processing/dependency error; 2 bad arguments/partial scan;
3 invalid/unavailable config; 4 writer busy; 5 schema conflict; 130 interrupted.
"""
import argparse
import json
import logging
import sys

from app.library.config import load_config
from app.library.store import LibraryReader, SchemaConflict, WorkerBusy, writer_lock


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read-only originals, incremental local CLIP CPU worker')
    parser.add_argument('command', choices=['run', 'index', 'embed', 'cluster', 'status', 'download-model'])
    parser.add_argument('--config', help='JSON config (default: project/library.config.json; paths relative to config)')
    parser.add_argument('--limit', type=int, help='Index at most N photos; never reconciles removals')
    parser.add_argument('--offline', action='store_true', help='Use cached model only; never download')
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive')
    if args.limit is not None and args.command not in ('run', 'index'):
        parser.error('--limit is only supported for run/index')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    try:
        config = load_config(args.config)
        if args.offline:
            from dataclasses import replace
            config = replace(config, offline=True)
    except (OSError, ValueError, TypeError, KeyError) as error:
        logging.error('Configuration error: %s', error)
        return 3
    summary = {}
    try:
        if args.command == 'status':
            summary = LibraryReader.status(config)
        elif args.command == 'download-model':
            from app.library.encoder import ClipEncoder
            config.data_dir.mkdir(parents=True, exist_ok=True)
            with writer_lock(config):
                ClipEncoder(config)._load()
            summary = dict(model=config.model_key, cached=True)
        else:
            # Never import numpy/Pillow/filelock/torch for status or NAS runtime.
            from app.library.pipeline import Pipeline
            pipeline = Pipeline(config)
            for stage in (['index', 'embed', 'cluster'] if args.command == 'run' else [args.command]):
                summary[stage] = pipeline.index(args.limit) if stage == 'index' else getattr(pipeline, stage)()
        print(json.dumps(summary, ensure_ascii=True, indent=2), flush=True)
        return 2 if any(isinstance(v, dict) and v.get('errors') for v in summary.values()) else 0
    except KeyboardInterrupt:
        logging.error('Interrupted. Completed photos/embeddings are saved; rerun to resume.')
        return 130
    except WorkerBusy as error:
        logging.error('%s', error)
        return 4
    except SchemaConflict as error:
        logging.error('%s', error)
        return 5
    except Exception:
        logging.exception('Processing failed. Completed work is saved; inspect status and rerun.')
        return 1


if __name__ == '__main__':
    sys.exit(main())
