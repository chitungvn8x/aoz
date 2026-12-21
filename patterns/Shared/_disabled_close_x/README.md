# Disabled close-X templates

EntryRecovery loads only `patterns/Shared/x*.png` / `close_x*.png` (not subfolders),
so templates here are ignored.

Moved 2026-12-21: none of these crops shows an X shape.

- `close_x_white.png`: pale-blue patch with only a corner of an X. On 2026-12-20 it
  matched the ice-themed "Nu vuong bang gia" event icon/art on 228 of 408 farm
  frames (SQDIFF ~0.018). That caused false FULLSCREEN_AD_STRICT_X, Close-X clicks
  that opened the event page, ESC → exit-game prompt loops, and all 5 phones BLOCKED.
- `close_x_gold.png`, `close_x_event_gray.png`, `close_x_silver.png`: scenery or UI
  fragments, not X buttons.

To add a real X template, crop a tight X button from a real popup screenshot. It must
pass the shape check (`EntryRecovery.CLOSE_X_SHAPE_MIN_CC`).
