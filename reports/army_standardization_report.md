# ArmyTask F1-F8 Standardization Report

Date: 2026-11-11  
Scope: `army_task.py`, `test_army_task.py`

## Outcome

ArmyTask and its unit suite were standardized to the user-approved F1-F8 decisions and ADR-0005 result telemetry requirements.

## Implemented decisions

- F1/F3: Collection and recruitment use exactly four deterministic slots in order: `r1c1`, `r1c2`, `r1c3`, `r2c1`. The `r2c3` soldier-promotion card is excluded. Collection clicks the detected button center and verifies that the same slot's icon disappears.
- F2: A verified collection is followed by `time.sleep(1.5)` and a second slot/UI stability classification before the operation succeeds.
- F4: Configuration, schema, runtime overrides, and level selection support levels 1-4 only. Invalid values fail before UI interaction with `ERR-INVALID-CONFIG`; there is no fallback.
- F5: Quick-menu retraction uses the Note10+ Island Landmark anchor `(40, 792)`, never ESC. Main City and drawer disappearance are both verified; generic ESC-capable recovery is not used by this operation.
- F6: `use_resources` is parsed as a strict boolean. Strings such as `"false"` are rejected. A shortage popup is closed with ESC and terminates with `ERR-RESOURCE_REQUIRED_NOT_ALLOWED`; its confirm control is never clicked, regardless of configuration, preventing gold or bag-resource spending.
- F7: Recruitment count increases only after the exact clicked slot is confirmed to have left idle/ready state. Clicking Recruit alone never increments accounting.
- F8: `ArmySlotState` preserves `READY`, `NOT_READY`, and `UNKNOWN`. UNKNOWN classification and UNKNOWN loop states terminate fail-closed with `ERR-UNKNOWN-STATE`.
- ADR-0005: `_finalize_result()` is the centralized result sink. Every structured terminal result populates `_last_result`; `status()` and `last_result()` expose structured telemetry.

## Test verification

Command:

```text
python -m pytest test_army_task.py -v
```

Result:

```text
47 passed, 2 skipped, 0 failed, 0 errors in 5.42s
```

The two skips are existing live-capture-dependent diagnostics whose transient debug-image preconditions were absent. All 47 executable unit tests passed. Pytest also emitted one non-test warning because the managed workspace denied creation of `.pytest_cache`; this did not affect collection or execution.

## Added/updated regression coverage

- Strict boolean and level 1-4 validation, including string `"false"` and levels 0, 5, 6, negative, boolean, and string values.
- Four-slot collection geometry and explicit `r2c3` exclusion.
- Collection icon-disappearance postcondition and 1.5-second stability wait.
- Resource-popup no-spend behavior for both boolean settings.
- Island-anchor drawer closure with no ESC/generic recovery fallback.
- Tri-state slot classification and UNKNOWN fail-closed behavior.
- Invalid configuration before any UI action plus ADR-0005 `last_result()`/`status()` telemetry.
