# Interaction Experience V1.1 (UI lock: V0.12)

This extension adds interaction behavior **without changing the locked V0.12 renderer or CSS**.

## Locked behavior additions

1. **Blank-scene cancel**
   - When a photo is selected, a short click/tap on an empty area of the stage cancels selection.
   - Dragging the scene does not cancel selection.
   - After cancellation, the photo resumes its saved shrink/fade lifecycle.

2. **Showcase mode**
   - A new `全屏展示` control enters an app-level full-viewport animation mode.
   - Top navigation, detail panel, footer, scene labels and controls are hidden.
   - The V0.12 scene continues running and fills the viewport.
   - The scene resets to its approved default camera and resumes motion if it had been manually paused.
   - Any deliberate click/tap wakes the normal interactive UI. Clicking a photo wakes the UI and preserves that photo selection.

3. **Escape**
   - `Esc` closes open dialogs, cancels any current photo selection and returns immediately to showcase mode.

4. **10-second idle return**
   - After 10 seconds without pointer interaction, the UI automatically closes dialogs, clears current photo selection and returns to showcase mode.
   - Pointer interaction restarts the 10-second countdown.

## Architecture

The implementation is intentionally outside `v012Runtime.ts` and `v012.css`:

- `v012ExperienceController.ts` — behavior/state controller
- `v012Experience.css` — showcase layout overrides

This keeps `scripts/verify_v012_lock.py` valid and prevents the approved V0.12 visual algorithm from drifting.
