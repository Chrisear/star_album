# UI parity gate — V0.12

This gate applies to the archived V0.12 baseline. To audit the original package from the star album workspace, pass its directory to `scripts/verify_v012_lock.py --baseline-dir`.

A change cannot be accepted as V0.12-compatible unless:

1. `python scripts/verify_v012_lock.py` passes.
2. V0.12 CSS is byte-equivalent to the locked reference extraction.
3. V0.12 runtime logic is equivalent to the locked reference apart from module glue.
4. Demo catalog remains data-equivalent for regression runs.
5. Locked invariants remain: photos 2×, purple density 3×, purple signal speed 3×, outer rotation 0.5×, 72 BPM rest heartbeat, 1.5× selected heartbeat, maximum selected photo, persistent selected purple connection.
6. Any intentional visual change requires a new approved UI lock (for example V0.13), never an in-place edit to V0.12.
