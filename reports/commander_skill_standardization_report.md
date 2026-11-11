# CommanderSkillTask Standardization Report

Date: 2026-11-11  
Scope: `commander_skill_task.py`, `test_commander_skill_task.py`, and the baseline `roi_adapter.py` dependency  
Baseline: `integration/aoz` at `bc41eea`

## Outcome

`CommanderSkillTask` now follows the Drawer Retraction Rule, the zero-currency safety contract, adaptive Note10+ anchoring, safe congratulations dismissal, and the ADR-0005 result/status contract. The targeted unit suite passes completely.

## Baseline comparison

- The `bc41eea` implementation contained anchor-aware ROI integration, including bottom anchors for commander-skill controls. The feature worktree had regressed to direct full-height normalized Y scaling and did not contain `roi_adapter.py`. The anchor adapter dependency and anchor-aware matching were restored.
- Both the baseline and the feature implementation used ESC to dismiss the congratulations dialog and retract/clean up the drawer. That behavior violated the current governance rule and was replaced.
- The previous currency-prompt branch returned `SKILL_ON_COOLDOWN` as a successful result. It now returns a failed `CURRENCY_PROMPT_ABORTED` result with `ERR-CS-CONFIRM-OR-DIAMOND-REQUIRED`.
- The previous implementation could report activation success even when no congratulations dialog was observed. It now fails closed with `ACTIVATION_UNCONFIRMED` / `ERR-CS-ACTIVATION-UNCONFIRMED`.

## Implemented controls

### Drawer retraction and safe exit

- Removed the task's ESC/keyevent helper and every CommanderSkillTask ESC call.
- Drawer retraction requires a positively detected `main_city_island` (`frame_main_city_island`) landmark.
- A 400x822 Note10+ screenshot may use only the governed `(40, 792)` island anchor fallback.
- Final Main City verification is passive; it does not invoke a generic recovery routine that could perform blind input.
- Failure-path cleanup uses the same island-only retraction helper.

### Zero gold / zero diamonds

- Currency/recharge prompts are checked before Use and again after Use while awaiting the outcome.
- A confirmed prompt is closed only through its detected close button and immediately terminates the task as an error.
- An unknown closeable modal is treated as unsafe when the congratulations landmark is unavailable.
- No prompt confirmation or cooldown-reset action exists in the task.

### Congratulations dialog

- Dismissal occurs only after `header_congrats_vi` is positively matched.
- A detected close button is preferred; otherwise an evidence-gated neutral tap is used.
- Missing confirmation is an explicit fail-closed outcome rather than assumed success.

### Adaptive anchoring

- `PatternLandmark.match()` now uses `roi_adapter.adapt_box_pixel()` and `adapt_box_center()`.
- `icon_skill_harvest` and the other commander-skill controls use `AnchorType.BOTTOM`.
- Unit coverage verifies that a 400x822 viewport shifts the bottom-anchored ROI by exactly 170 pixels relative to the 400x652 baseline and verifies the `(40, 792)` Note10+ island anchor.

### ADR-0005 telemetry

- Added explicit results and error codes for currency abort and unconfirmed activation.
- `status()` now exposes `error_code`, `recoverable`, and `recovery_action` in addition to the structured `last_result`.
- Terminal paths continue through `finally` to `_finalize_run()`, keeping lifecycle, events, status, and `last_result()` synchronized.

## Verification

Command:

```text
python -m pytest test_commander_skill_task.py -v
```

Result:

```text
16 passed, 0 failed, 0 errors in 0.93s
```

Additional checks:

- `python -m py_compile commander_skill_task.py roi_adapter.py test_commander_skill_task.py` — passed.
- `git diff --check` — passed.
- Source audit found no ESC, Android keyevent, or `send_key` execution path in `CommanderSkillTask`.

Pytest emitted one non-test warning because the managed workspace denied writes to `.pytest_cache`; it did not affect collection or execution.
