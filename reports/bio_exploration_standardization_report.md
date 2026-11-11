# BioExplorationTask Standardization Report

## Repository identity

- Branch: `feature/biochemical-exploration`
- Commit HEAD: `3da68dc6394a2491782b05f634d4e421bd4ecf9d`
- Working tree: changes are uncommitted; HEAD therefore identifies the baseline commit.

## Standardization outcome

- Preserved the ADR-0005 public contract: `__init__`, `run`, `cancel`, `status`, `is_running`, `last_result`, and `config_schema`.
- Preserved the required typed domains: `BioExplorationConfig`, `BioExplorationResult`, `BioExplorationState`, `BioExplorationErrorCode`, and `BioExplorationEventType`.
- Added fail-fast validation for configuration limits, timings, thresholds, and pattern directory.
- Enforced free-only refresh behavior and added the terminal `PREMIUM_SPEND_BLOCKED` / `ERR-BE-PREMIUM-SPEND-BLOCKED` outcome. A detected gold or diamond prompt is not clicked, confirmed, or dismissed.
- Removed the proportional-coordinate panel close action and its ESC fallback. Panel retraction now requires a detected Close-X landmark and otherwise fails closed.
- Explicitly disables ESC during MAIN_CITY entry verification and avoids ESC in ambiguous post-panel states.
- A click derived from a normalized pattern box now requires a current screenshot; there is no fixed-resolution click fallback.
- Added regression tests for premium-spend abort behavior, landmark-only/ESC-free panel retraction, and unsafe configuration rejection.

## Exact files modified

| File | SHA-256 |
|---|---|
| `bio_exploration_task.py` | `62a41381cae6dad69328ce27a9d8bbc63e6f49f6020ad8f73a9ac12ac5c96df5` |
| `test_bio_exploration_task.py` | `c0e84b2494d071f059d162c8581e9b1c6dd13fa08a9f6a8db080ac6973180aac` |
| `reports/bio_exploration_standardization_report.md` | Not embedded: a file cannot contain its own final SHA-256 without changing that hash. Hash this report externally after generation. |

The two recorded hashes above are final content hashes taken after implementation and test changes. The report itself is listed for completeness; embedding its own final digest is mathematically self-referential.

## Verification

Command:

```text
python -m pytest test_bio_exploration_task.py -v
```

Final execution summary:

```text
16 passed, 0 failed, 0 errors (100% PASS)
```

Pytest also reported one environment-level `PytestCacheWarning` because it could not write `.pytest_cache`; it did not affect collection or test execution. The final run completed in 1.36 seconds.

Additional checks:

```text
python -m py_compile bio_exploration_task.py test_bio_exploration_task.py
git diff --check
```

Both additional checks completed successfully.
