# WoundedHealingTask Standardization Report

## Repository state

- Branch: `feature/wounded-healing`
- Commit HEAD: `54b4c248e38bc9412481d05511961f1115633a2f`
- Governing contract: `docs/adr/ADR-0005-task-programmatic-application-integration.md`
- Safety policy: `docs/adr/ADR-0003-fail-closed-live-test-safety.md`

## Standardization outcome

`WoundedHealingTask` now exposes the required programmatic contract methods:

- `__init__`
- `run`
- `cancel`
- `status`
- `is_running`
- `last_result`
- `config_schema`

The implementation retains the required typed contract domains:
`WoundedHealingConfig`, `WoundedHealingResult`, `WoundedHealingState`,
`WoundedHealingErrorCode`, and `WoundedHealingEventType`.

Safety invariants implemented and audited:

- Premium-currency, diamond-heal, and instant-recovery prompts terminate with a typed fail-closed result; no prompt confirmation is clicked.
- `use_resources` defaults to `False`, is exposed as a schema constant, and a `True` runtime value terminates before any UI input.
- The task contains no bag-opening or bag-resource spending action.
- All game UI clicks are derived from loaded landmark/pattern metadata or a detected landmark center.
- The former normalized-coordinate drawer fallback was removed.
- Drawer retraction requires `frame_main_city_island`, verifies `MAIN_CITY`, and performs at most one landmark-reacquired retry.
- Cancellation sends no navigation input.
- No ESC key event is emitted by `WoundedHealingTask`; in particular, drawer retraction in `MAIN_CITY` is landmark-only.
- Unexpected adapter/runtime exceptions are converted into a typed `TECHNICAL_FAILURE` result.

Supplemental offline assertions also verified that unsafe resource configuration produces zero clicks/keys, a diamond prompt prevents the recovery-button click, and a missing drawer landmark produces zero clicks/keys.

## Exact files modified

1. `wounded_healing_task.py` — implementation and ADR-0005/safety standardization.
2. `reports/wounded_healing_standardization_report.md` — this evidence report.

## SHA-256 hashes

- `wounded_healing_task.py`: `d6ccf1185944f6cb91eb2bfcc4bf4c182e65e366533abf13138ad5d3bcb2ff65`
- This report is intentionally not self-hashed inside itself because embedding its own digest changes the file. Its final on-disk SHA-256 is supplied in the completion handoff.

## Final pytest execution

Command:

```text
python -m pytest test_wounded_healing_task.py -v
```

Summary:

```text
14 passed, 0 failed, 0 errors
```

Pytest emitted one non-test warning because the managed workspace denied creation of a `.pytest_cache` entry. The test process exited with code `0`.
