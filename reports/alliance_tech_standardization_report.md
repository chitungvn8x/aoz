# AllianceTechTask Standardization Report

## Repository evidence

- Branch: `feature/alliance-tech-donation`
- Commit HEAD: `9ca9fb2dc0db69e2059a9f21b7aad6a173b0f6bc`
- Standard: `docs/adr/ADR-0005-task-programmatic-application-integration.md`

## Standardization outcome

`AllianceTechTask` exposes the ADR-0005 contract through `__init__`, `run`,
`cancel`, `status`, `is_running`, `last_result`, and `config_schema`, using the
typed `AllianceTechConfig`, `AllianceTechResult`, `AllianceTechState`,
`AllianceTechErrorCode`, and `AllianceTechEventType` domains.

Safety behavior is fail-closed:

- Donations are initiated only from a positively matched free-donation button.
- The gold cooldown/reset popup is dismissed without clicking its controls.
- A detected diamond-donation prompt terminates with
  `DIAMOND_PROMPT_ABORTED` / `ERR-DIAMOND-PROMPT` and is never confirmed.
- All UI clicks use centers returned by successful landmark/template matches;
  coordinate fallbacks were removed.
- ESC is suppressed in `ENTRY`, `MAIN_CITY`, and `QUICK_MENU_OPEN` states.
  The Main City drawer retracts only through a matched
  `frame_main_city_island` landmark.

## Files modified

| File | Purpose | SHA-256 |
|---|---|---|
| `alliance_tech_task.py` | ADR-0005 implementation and donation safety hardening | `b3c2d370c42b0cd319abfab4879b79810e3915bd5eea7798eab0c4a7b6e5cf96` |
| `reports/alliance_tech_standardization_report.md` | Required standardization evidence | Self-excluded from the checksum manifest because embedding its own digest would change that digest. |

## Verification

Command:

```text
python -m pytest test_alliance_tech_task.py -v
```

Final result:

```text
14 passed, 0 failed, 0 errors, 1 warning in 0.89s
```

The warning is an environment-only `PytestCacheWarning`: pytest could not
write `.pytest_cache`; it did not affect collection or execution.

Additional checks:

- `python -m py_compile alliance_tech_task.py` — PASS
- `git diff --check` — PASS
- Static click audit — no numeric/hardcoded UI coordinate arguments; click
  targets originate from detected template centers.
