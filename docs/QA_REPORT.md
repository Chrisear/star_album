# QA report — formal V0.12 framework migration

> 历史迁移基线，不是当前部署状态。当前导航、成长样例、地图及模型验证请查阅[当前验证记录](NAS_VALIDATION.md)与[操作说明](WINDOWS_LOCAL_RUN.md)。

## Passed
- V0.12 exact CSS parity check.
- V0.12 runtime logic equivalence check (only TypeScript/module glue differs).
- V0.12 demo catalog data-equivalence check.
- Locked invariant checks: photos 2×, purple density 3×, signal speed 3×, outer rotation 0.5×, 72 BPM rest heartbeat, 1.5× selected heartbeat, maximum selected photo, persistent selected purple connection.
- TypeScript parser check for migrated V0.12 runtime, markup and demo data modules.
- FastAPI smoke tests for health, scene, photos, related photos, timeline and clusters.
- Production source contains no iframe/reference-HTML runtime bridge.
- Approximate first-pass Three.js production scene removed.

## Cloud environment limitation
At this historical migration stage, the cloud container could not complete `npm install`, so its full dependency build was not verified there. Current workstation commands are `project.bat preview` (prepared growth samples), `project.bat preview -Config path` (an explicitly selected prepared library), `project.bat process` (explicit indexing/inference), and `project.bat stop`. Retired launcher aliases are not supported. The V0.12 renderer invariants remain separately checked.

This report preserves only the historical V0.12 migration scope. Subsequent real model calls, growth samples and map UI checks are recorded in [current validation](NAS_VALIDATION.md); maximum-model readiness is tracked separately in [model status](AI_MODELS.md). Run `project.bat check` for the current type, structure, interaction, unit and export tests; do not treat historical test counts as a new run's result. See [current Windows usage](WINDOWS_LOCAL_RUN.md).
