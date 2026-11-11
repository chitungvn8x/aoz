# AllianceHelpTask Standardization Report

**Date:** 2026-11-11  
**Scope:** `alliance_help_task.py`, `test_alliance_help_task.py`  
**Integration baseline:** `integration/aoz` at `bc41eea`

## Outcome

AllianceHelpTask is standardized against the integration baseline and the requested governance rules. The targeted test suite passes with zero failures and zero errors.

## Baseline comparison and changes

- Restored the bounded stabilization recovery from `bc41eea`: unknown state handling now calls `ensure_entry_state(EntryState.MAIN_CITY, max_attempts=1)` instead of the blind `click(350, 400)`.
- Restored the integration baseline's shared `roi_adapter.py` dependency on this feature branch.
- Strengthened tall-screen badge handling: screens taller than the 652 px baseline use `adapt_box_pixel(..., anchor=AnchorType.BOTTOM)`. A 400x822 Note10+ regression test verifies the shifted bottom-HUD location.
- Kept the task drawer-free: Alliance Help uses the floating free Help badge directly and does not open the quick menu or Alliance menu. No task-level ESC, Android back key, or neutral-area drawer click exists. Consequently no drawer retraction is needed in this flow; if a future flow opens one, it must use `frame_main_city_island` or the Note10+ `(40, 792)` island anchor.
- Preserved zero-spending behavior: the only domain action click is the center of a positively detected `badge_alliance_help`. There are no gold, alliance-coin, donation, purchase, or confirmation actions.
- Verified ADR-0005 telemetry: `last_result()` returns `AllianceHelpTaskResult`, `status()` exposes the serialized last result and error facets, and every failure taxonomy value matches `ERR-AH-*`.

## Test coverage added

- Bounded recovery with no blind `(350, 400)` click and no ESC call.
- Bottom-anchored Help badge detection and click on a 400x822 phone screen.
- Free-Help-only click behavior plus ADR-0005 `last_result()` / `status()` consistency and `ERR-AH-*` taxonomy validation.

## Verification

Command:

```text
python -m pytest test_alliance_help_task.py -v
```

Result:

```text
12 passed, 0 failed, 0 errors in 0.77s
```

Additional checks:

- `python -m py_compile alliance_help_task.py test_alliance_help_task.py roi_adapter.py` - passed.
- `git diff --check` - passed.

Pytest emitted one non-test warning because the managed environment denied writing its cache under `.pytest_cache`; this did not affect collection or execution.
