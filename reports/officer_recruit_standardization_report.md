# OfficerRecruitTask Standardization Report

## Repository identity

- Branch: `feature/officer-recruitment`
- Commit HEAD: `c034522337a2c2bc083d469bac59e0199ede3b2c`
- Standardized task: `OfficerRecruitTask` (`OFFICER-RECRUITMENT-001`)
- Governing contract: `docs/adr/ADR-0005-task-programmatic-application-integration.md`

## Standardization outcome

`OfficerRecruitTask` now exposes the ADR-0005 public contract methods `__init__`, `run`, `cancel`, `status`, `is_running`, `last_result`, and `config_schema`, while retaining structured `OfficerRecruitConfig`, `OfficerRecruitResult`, `OfficerRecruitState`, `OfficerRecruitErrorCode`, and `OfficerRecruitEventType` types.

The task is restricted to the daily free recruitment action:

- Normal, elite, advanced, ticket, card, gold, and diamond recruitment paths are disabled.
- Legacy normal/elite configuration fields remain read-only compatibility fields and cannot enable spending.
- Diamond/card spend prompt landmarks cause an immediate `SPEND_PROMPT_DETECTED` / `ERR-SPEND_PROMPT` fail-closed result without a confirmation click.
- Reward confirmation requires both the congrats header and green confirmation-button landmarks.
- All UI clicks are computed from detected template bounding boxes.
- Coordinate fallback clicks, center-screen animation clicks, and all ESC/key-event navigation were removed.
- Exit and failure cleanup use the detected detail-back and Main City island/drawer landmarks only.
- Cooperative cancellation, running-state telemetry, last-result telemetry, and structured safety-abort events are covered by unit tests.

## Exact files modified

1. `officer_recruit_task.py`
2. `test_officer_recruit_task.py`
3. `reports/officer_recruit_standardization_report.md` (this report)

## SHA-256 hashes

| File | SHA-256 |
|---|---|
| `officer_recruit_task.py` | `40B82A4B79B19037786724FDD900526AC9FD5161E5262A80EE7EB442A520FF06` |
| `test_officer_recruit_task.py` | `D2D4628AF1633364265984CE09B92485803EBD604F5B9FEAFEB70849DB2193B1` |
| `reports/officer_recruit_standardization_report.md` | Not embedded because a file cannot contain its own final SHA-256 without changing that hash. Compute with `Get-FileHash -Algorithm SHA256 reports/officer_recruit_standardization_report.md`. |

## Verification

Command executed:

```text
python -m pytest test_officer_recruit_task.py -v
```

Final pytest execution summary:

```text
17 passed, 0 failed, 0 error in 1.89s
```

Static checks also completed successfully:

- `python -m py_compile officer_recruit_task.py`
- `git diff --check`
- Source scan confirmed there are no ESC/key-event calls in `officer_recruit_task.py`.
- Source scan confirmed the only direct adapter click is inside `OfficerRecruitFrame.click_center`, where coordinates are derived from the matched template bounding box.

Pytest emitted one non-test warning because the managed workspace denied writes to `.pytest_cache`; it did not affect collection or execution.
