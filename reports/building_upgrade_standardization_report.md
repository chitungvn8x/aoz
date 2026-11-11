# BuildingUpgradeTask Standardization Report

## Repository state

- Branch: `feature/building-upgrade`
- Commit HEAD: `456da0b569b0a327eea17168fa3ffd7ca63e1ca4`
- Workspace: `D:\Automation AI Tool\AOZ_BUILDING_UPGRADE`
- No commit was created by this standardization run; HEAD is therefore unchanged.
- The worktree contained pre-existing user changes and untracked diagnostic artifacts. They were preserved.

## Scope and modified files

The standardization work modified these tracked files:

| File | Purpose | SHA-256 |
|---|---|---|
| `building_upgrade_task.py` | ADR-0005 contract completion, fail-closed premium-resource/ESC guards, and adapter-safe landmark click dispatch | `026a02b4bd1a80626bd29ce94c66aea6745a70b22997c34ad96ea8eadf4daac1` |
| `test_building_upgrade_task.py` | LDPlayer compatibility coverage and sandbox-safe, read-only production isolation verification | `00e234d2f539a0d48cc0b56ec6bdc72a3bd3f84dcd13d8612a850153b7b9e8e2` |

This report was newly generated at `reports/building_upgrade_standardization_report.md`. Its own hash is intentionally not embedded because changing the report to contain that value would change the value itself; the delivery response records its final SHA-256 externally.

## ADR-0005 contract compliance

The task exposes the required standardized types:

- `BuildingUpgradeConfig`
- `BuildingUpgradeResult`
- `BuildingUpgradeState`
- `BuildingUpgradeErrorCode`
- `BuildingUpgradeEventType`

The task exposes the required public methods:

- `__init__`
- `run`
- `cancel`
- `status`
- `is_running`
- `last_result`
- `config_schema`

`cancel()` now requests cooperative cancellation through the same cancellation checks used throughout scanning and dependency resolution. Events use stable `BuildingUpgradeEventType` values while retaining the existing dictionary callback contract.

## Safety standardization

- Gold spending remains forbidden and fails closed.
- Diamond instant-build and VIP speed-up prompt landmarks are treated as forbidden premium-resource prompts and abort without clicking them.
- `BuildingUpgradeConfig.use_resources` remains `False` by default, so bag resources are not opened or spent unless explicitly enabled.
- UI interaction continues to use normalized positions derived from template/landmark matches; the static literal-coordinate call scan returned no matches.
- Popup handling uses verified visual landmarks. The Main City regression suite confirms that ESC does not accidentally exit the game.
- ADB-capable adapters now receive logical integer taps directly, while legacy adapters retain their established `click()` contract.
- Production isolation verification is read-only and does not alter global Git configuration or the production workspace.

## Validation

Commands executed:

```text
python -m py_compile building_upgrade_task.py test_building_upgrade_task.py
git diff --check
python -m pytest test_building_upgrade_task.py -v
```

Final pytest execution summary:

```text
================== 65 passed, 1 warning in 169.01s (0:02:49) ==================
65 passed, 0 failed, 0 errors
```

The warning is a non-test-failure `PytestCacheWarning`: the managed sandbox denied creation of `.pytest_cache`. It did not affect collection or execution.
