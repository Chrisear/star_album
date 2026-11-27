# Formal V0.12 migration

V0.12 remains the sole UI truth source.

## Production runtime
- React owns the application mount/lifecycle.
- The approved V0.12 Canvas/DOM scene engine is migrated into `apps/web/src/features/v012/v012Runtime.ts`.
- The exact approved CSS is in `v012.css`.
- Demo catalog data is typed in `demoPhotos.ts`.
- `reference/ui-v0.12/core_engine_demo_v0.12.html` is regression reference only and is not loaded at runtime.
- No iframe or reference-HTML bridge is used.

## Renderer choice
The V0.12 appearance is produced by a tuned perspective Canvas/DOM renderer. Replacing it with generic Three.js `TorusGeometry` produced a visible mismatch. The formal migration therefore preserves the approved renderer algorithm inside the TypeScript app boundary. React/FastAPI integration may evolve around it, but visual algorithms change only with an explicitly approved new UI lock.

## Next boundary
Replace the packaged demo photo catalog with FastAPI-provided photo records while keeping all V0.12 motion/selection behavior unchanged.
