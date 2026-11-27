from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
required=[
 'apps/web/src/features/v012/V012Workspace.tsx',
 'apps/web/src/features/v012/v012Runtime.ts',
 'apps/web/src/features/v012/v012Markup.ts',
 'apps/web/src/features/v012/v012.css',
 'apps/web/src/features/v012/demoPhotos.ts',
 'apps/api/app/main.py',
 'packages/contracts/src/index.ts',
 'deploy/docker-compose.yml',
 'docs/FORMAL_V012_MIGRATION.md'
]
missing=[p for p in required if not (ROOT/p).exists()]
if missing: raise SystemExit('missing: '+', '.join(missing))
print('structure ok')
