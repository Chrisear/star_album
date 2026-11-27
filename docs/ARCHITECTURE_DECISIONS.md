# Architecture decisions

## ADR-001 — UI V0.12 is immutable by default
V0.12 is the sole approved visual/interaction truth source. New backend, NAS, AI, timeline, clustering or data-adapter work must not silently change its geometry, motion or interaction rules.

## ADR-002 — React owns application lifecycle; locked renderer stays tuned Canvas/DOM
The first approximate Three.js rewrite materially diverged from V0.12. The formal migration therefore places the exact V0.12 renderer inside the TypeScript source tree and mounts it from React. The reference HTML is not used at runtime. Three.js remains available for future *new* visualizations, but it may not replace the locked V0.12 scene without an approved new UI lock.

## ADR-003 — Data access stays outside the renderer
The scene renderer receives normalized data records. NAS scanning, AI embedding, clustering and persistence belong to backend/services and data adapters. The renderer must not read NAS paths or invoke AI models directly.

## ADR-004 — FastAPI + SQLite service boundary
FastAPI exposes catalog, related-photo, timeline and cluster APIs. SQLite remains local to the service host; raw NAS paths are stored as metadata and are not opened as a shared multi-host SQLite database.

## ADR-005 — AI is offline/incremental
The Windows workstation performs thumbnail generation, embeddings and clustering incrementally. Runtime photo selection should query prepared results rather than launch full-model inference on click.
