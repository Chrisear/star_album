# Framework restructure status — v0.3

## Completed
- V0.12 locked CSS migrated exactly into the web source tree.
- V0.12 scene and interaction runtime migrated into TypeScript source.
- V0.12 demo catalog migrated as typed application data.
- React is the production application mount; no iframe/reference HTML bridge is used.
- Old approximate Three.js production scene removed to prevent accidental use.
- FastAPI + SQLite skeleton retained and endpoint smoke tests pass.
- V0.12 parity guard verifies exact CSS/runtime/catalog equivalence plus locked parameters.
- Windows setup/run scripts added.

## Next product work
- Replace packaged demo catalog with FastAPI photo catalog.
- Add persistent thumbnail/preview URLs and stable photo IDs.
- Implement NAS scan/publish workflow.
- Add embedding / related-photo / cluster jobs without changing V0.12 renderer behavior.
- Add timeline and list views as separate product views governed by their own UI specs.
