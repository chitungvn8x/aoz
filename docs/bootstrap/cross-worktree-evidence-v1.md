# AOZ Phase 2B.5 — Cross-Worktree Evidence Sync Report

**Document ID:** `AOZ-EVIDENCE-2B5-V1`  
**Date:** 2026-09-17  
**Status:** DRAFT / EVIDENCE SYNC (Non-Canonical)  
**Author:** `aoz-doc-agent`  
**Primary Workspace:** `D:\Automation AI Tool\AOZ_ORCHESTRATION`  
**Execution Mode:** OFFLINE / STRICT READ-ONLY  

---

## 1. Executive Summary

Phase 2B.5 executed a comprehensive, read-only cross-worktree evidence synchronization across all four active AOZ worktrees and the primary orchestration workspace. The purpose was to reconcile the initial Phase 2B bootstrap inventory against actual source code, commit history, and uncommitted developer state across disparate feature branches.

### Key Discoveries & Policy Determinations
1. **Quest Subsystem Exists and is Mature**: Phase 2B reported `QuestSubsystem` as `Unimplemented / No code exists` because it only inspected the `integration/aoz` branch. In reality, the `feature/quest-task` branch (`AOZ_QUEST`) contains a complete 1,113-line production implementation (`quest_task.py`), a 2,011-line deterministic test suite (`test_quest_task.py`, 22 test suites), 24 visual template assets, and working implementations of Slices 1, 2, and 3.
2. **MonsterTask Already Removed Hardcoded Coordinates**: Phase 2B noted that `MonsterTask` required remediation for hardcoded Monster Report coordinates and keyboard emulation. In the `feature/monster-task` branch (`AOZ`), these remediations were already implemented: dynamic visual template matching (`monster_report_icon.png` with row swiping) and instance-safe Android ADB shell inputs (`android_long_press`, `android_input_text`, `android_keyevent`) in `ldplayer_adapter.py`.
3. **ReadEmailTask Fully Merged to Integration Baseline**: The committed work of `feature/read-email-task` (`AOZ_READ_EMAIL`) is fully merged into `integration/aoz` (commit `2fb599c`). The only differences in `AOZ_READ_EMAIL` are uncommitted live testing scripts and diagnostic artifacts.
4. **Architectural Triplication of Frame Classes**: Three independent `Frame` abstractions currently exist across branches: `aooutils.Navigator.Frame`, `gather_task.GatherFrame` (reused via direct import by `monster_task.py` and `read_email_task.py`), and `quest_task.QuestFrame`.
5. **Landmark Semantic Duplication**: The "Congratulations, you got" modal dialog is implemented independently in `read_email_task.py` (as `CONGRATULATIONS_REWARD`) and in `quest_task.py` (as `QUEST_REWARD_POPUP`), using separate template files and state enums.
6. **Strict Non-Canonical Enforcement**: Per project policy, all findings from feature branches remain classified as `FEATURE_BRANCH_NEWER` or `CANDIDATE`, and uncommitted artifacts are classified as `WORKTREE_UNCOMMITTED`. No feature-branch implementation is declared canonical prior to formal integration review.

---

## 2. Worktrees Inspected & Git Topology

All five workspaces share a single underlying Git repository (`D:\Automation AI Tool\AOZ\.git`) using Git worktrees.

| Worktree Path | Active Branch | HEAD Commit SHA | HEAD Commit Summary | Working Tree Status |
| :--- | :--- | :--- | :--- | :--- |
| `D:\Automation AI Tool\AOZ_ORCHESTRATION` | `feature/multi-agent-bootstrap` | `2fb599cb312bca3500801967f822d84fd400bb56` | `merge feature/read-email-task: Merge made by the 'ort' strategy.` | Clean (Bootstrap docs & policies tracked/added) |
| `D:\Automation AI Tool\AOZ_INTEGRATION` | `integration/aoz` | `2fb599cb312bca3500801967f822d84fd400bb56` | `merge feature/read-email-task: Merge made by the 'ort' strategy.` | Clean working tree |
| `D:\Automation AI Tool\AOZ_QUEST` | `feature/quest-task` | `aa5a07fdefb8f46fd6912126c024fffa0dcc5221` | `commit: test: add QuestTask slice 3 controlled live validation` | 10 commits ahead of baseline; 13 untracked markdown reports |
| `D:\Automation AI Tool\AOZ_READ_EMAIL` | `feature/read-email-task` | `0631786cfa52cff9e2f009ddb97fa329a0d10071` | `commit: fix: resolve ReadEmailTask neutral state correctly` | Clean commit state (merged to integration); untracked live test & diag pngs |
| `D:\Automation AI Tool\AOZ` | `feature/monster-task` | `8bd1a450f1973ec91c522e3f78460776f206e493` | `commit: feat: add instance-safe Android shell input` | 2 commits ahead of baseline; untracked diag screenshots |

### Branch Divergence Topology
```
                  [fcfe7e6] (initial baseline: GatherTask, Legacy Scraper, Navigator)
                     |
         +-----------+----------------------+--------------------+
         |                                  |                    |
         v                                  v                    v
  [feature/monster-task]          [feature/quest-task]   [feature/read-email-task]
  - adb4337 (LDPlayer input)      - cdcbdc1 ...          - 88390dd ...
  - 8bd1a45 (Android shell)       - aa5a07f (Slice 1-3)  - 0631786 (Slice 1-3)
  (HEAD: 8bd1a45)                 (HEAD: aa5a07f)                |
                                                                 v MERGED
                                                        [integration/aoz]
                                                        (HEAD: 2fb599c)
                                                                 |
                                                                 v BRANCHED
                                                        [feature/multi-agent-bootstrap]
                                                        (AOZ_ORCHESTRATION: 2fb599c)
```

---

## 3. Worktree-by-Worktree Detailed Findings

### 3.1. `AOZ_INTEGRATION` (`integration/aoz`) — The Official Baseline
- **Role**: Official integration baseline.
- **Includes**:
  - `gather_task.py` (GatherTask complete implementation).
  - `read_email_task.py` (ReadEmailTask Slices 1-3, merged from `feature/read-email-task`).
  - `test_read_email_task.py`, `test_read_email_live.py`, `test_read_email_live_slice2.py`.
  - Baseline `monster_task.py` (Slice 1 basic flow using keyboard simulation and fixed coordinates).
  - Baseline `ldplayer_adapter.py` (Win32 API input handling only).
  - Legacy `main.py`, `aooutils/Navigator.py`, `RectangleEditor.py`, ranking processors.
- **Excludes**:
  - `quest_task.py` and all Quest assets (never merged).
  - MonsterTask Android ADB shell enhancements and dynamic template matching.
  - Coordinate normalization test suites.

### 3.2. `AOZ_QUEST` (`feature/quest-task`) — Quest Subsystem Implementation
- **Role**: Feature branch dedicated to Quest task automation.
- **Committed Changes Ahead of Integration Baseline**:
  1. `quest_task.py` (42,309 bytes, 1,113 lines):
     - `QuestTask`: Complete state machine implementing Slices 1, 2, and 3.
     - `QuestDetector`: Encapsulates all OpenCV template matching routines.
     - `QuestFrame`: Local frame loader for `patterns/Quest/template_{name}.png` and `.pickle`.
     - `QuestResult`: 12 terminal states (`NO_QUEST_REWARD_AVAILABLE`, `DAILY_NO_REWARD`, `DAILY_TARGET_FOUND`, `DAILY_ALL_OPENED`, `TRANSITION_FAILED`, `QUEST_NOT_OPENED`, `UNKNOWN_STATE`, `SLICE3_GROWTH_CLAIM_DETECTED`, `GROWTH_COMPLETE`, `GROWTH_LOOP_EXCEEDED`, `GROWTH_EXPAND_FAILED`, `GROWTH_STATE_LOST`).
     - `QuestGameState`: `MAIN_CITY`, `QUEST_DAILY`, `QUEST_GROWTH`, `UNKNOWN`.
     - `DailyChestState`: `OPENED`, `CLOSED`, `UNKNOWN`.
     - `DailyChestTarget`: Data structure tracking chest status, positions, and target chest.
     - `GrowthGiftMatch`: Data structure tracking gift icon matches and bounding boxes.
     - `GROWTH_LOOP_MAX = 200`: Safety loop ceiling for Growth claim loop.
  2. `test_quest_task.py` (77,948 bytes, 2,011 lines):
     - 22 automated test suites (Tests A–U, Test V production-path test, and Tests 1–16).
     - Full mock adapter validating zero unauthorized clicks, correct state progression, and fail-closed logic.
  3. Additional tests & utilities:
     - `test_quest_task_slice2.py` (16,280 bytes)
     - `test_quest_task_slice2_1.py` (18,845 bytes)
     - `test_slice_1_9.py` (17,124 bytes)
     - `test_live_validation_slice3.py` (13,376 bytes)
     - `live_validation.py`, `live_validation_slice2.py`, `live_validation_slice3.py`.
  4. Pattern Assets:
     - 24 files in `patterns/Quest/` (12 templates: PNG + pickle pairs).
- **Uncommitted Worktree Evidence**:
  - 13 markdown validation and diagnostic reports detailing offline and live test executions (`corrective_patch_report.md`, `slice_1_1_validation_report.md` through `slice_1_9_validation_report.md`, `slice_2_validation_report.md`, `slice_2_1_validation_report.md`, `slice_3_validation_report.md`).
- **Missing from this Branch**:
  - `read_email_task.py` (branched from `fcfe7e6` before read email was created).
  - MonsterTask Android shell enhancements.

### 3.3. `AOZ_READ_EMAIL` (`feature/read-email-task`) — Read Email Source Branch
- **Role**: Feature branch where ReadEmailTask was developed.
- **Status Relative to Integration Baseline**:
  - Commits `88390dd` through `0631786` are 100% merged into `integration/aoz`.
  - Code files (`read_email_task.py`, `test_read_email_task.py`) are byte-for-byte identical to `integration/aoz` (modulo Windows CRLF vs Linux LF line endings).
- **Uncommitted Worktree Evidence**:
  - `test_read_email_live_slice3.py` (17,075 bytes): Controlled live test script executing Read All + Claim All.
  - 10 untracked diagnostic screenshots (`diagnostic_01_entry.png` through `diagnostic_05_congrats.png`, `diagnostic_case_a_*`, transition logs).

### 3.4. `AOZ` (`feature/monster-task`) — Monster Task Enhancements
- **Role**: Feature branch where MonsterTask Slice 1 and LDPlayer adapter improvements were developed.
- **Committed Changes Ahead of Integration Baseline**:
  1. `ldplayer_adapter.py` (expanded from 20,816 bytes / 610 lines to 32,733 bytes / 910 lines):
     - `_run_android_shell(command)`: Executes `ldconsole adb --index <idx> --command "shell <command>"`.
     - `android_long_press(x, y, duration_ms=1800)`: ADB swipe-in-place for text selection.
     - `android_input_text(text)`: ADB text input with input sanitization and shell escaping.
     - `android_keyevent(keycode)`: ADB keycode injection (e.g. 66 for ENTER).
     - Win32 API `press_key_combo` using `SendInput` with atomic down/up sequencing.
  2. `monster_task.py` (expanded from 17,936 bytes / 478 lines to 20,937 bytes / 570 lines):
     - `_set_level()`: Completely rewritten to use `android_long_press`, `android_input_text`, and `android_keyevent` on frame-derived coordinates, replacing brittle Windows keystroke emulation.
     - `_locate_monster_report()` & `_select_monster_report()`: Dynamic visual localization via template matching on `patterns/Monster/monster_report_icon.png` in region `(0.775, 0.0, 0.845, 1.0)` with bounded swipe retry (`max_swipes = 2`).
     - Decoupled `_click_go()` and `_click_level_decrease()` from `resource_search` frame to `monster_search_base` frame.
  3. Test Suites:
     - `test_adapter_android_shell.py` (21,652 bytes): Comprehensive unit tests for ADB shell methods.
     - `test_adapter_coordinate_normalization.py` (7,481 bytes): Normalization verification.
     - `test_monster_task.py` (112,074 bytes vs 21,906 bytes in integration): Expanded 5x with mock adapter verifying Android shell calls.
     - `test_monster_live_transitions.py` (65,035 bytes vs 22,705 bytes in integration).
- **Missing from this Branch**:
  - `read_email_task.py` (branched from `fcfe7e6` before read email was created).
  - `quest_task.py` (developed in separate branch).

---

## 4. Phase 2B Findings Corrected or Qualified

The following findings from the Phase 2B bootstrap documents (`docs/bootstrap/*-v1.yaml`) require formal correction or qualification:

| Artifact | Original Phase 2B Finding | Worktree Evidence Reality | Classification | Required Correction / Qualification |
| :--- | :--- | :--- | :--- | :--- |
| `application-readiness-v1.yaml` | `QuestSubsystem`: `source_file: null`, `details: Unimplemented / No code exists`, `readiness: UNKNOWN`. | `quest_task.py` exists in `AOZ_QUEST` (1,113 lines, Slices 1–3, 22 test suites, 24 patterns). | `FEATURE_BRANCH_NEWER` | Qualify that Quest is unimplemented in `integration/aoz`, but fully implemented as a candidate feature in `feature/quest-task`. |
| `application-readiness-v1.yaml` | `MonsterTask`: Remediation requires "removal of hardcoded click coordinates for Monster Report tab". | Hardcoded coordinates were removed in `feature/monster-task` via dynamic template matching & swiping. | `FEATURE_BRANCH_NEWER` | Note that the coordinate fix exists in `feature/monster-task` and awaits integration. |
| `component-inventory-v1.yaml` | Missing `QuestTask`, `QuestDetector`, `QuestFrame`, and `QuestConfig`. | All four components exist in `AOZ_QUEST`. | `FEATURE_BRANCH_NEWER` | Add Quest components to candidate component inventory with status `FEATURE_BRANCH_NEWER`. |
| `component-inventory-v1.yaml` | `LDPlayerAdapter`: Listed as having only Win32 mouse/keyboard emulation. | `feature/monster-task` added `_run_android_shell`, `android_long_press`, `android_input_text`, `android_keyevent`. | `FEATURE_BRANCH_NEWER` | Qualify adapter capabilities: Android shell methods are feature-branch enhancements, not yet in integration baseline. |
| `state-action-inventory-v1.yaml` | Missing all Quest states (`QUEST_DAILY`, `QUEST_GROWTH`, `QUEST_REWARD_POPUP`, daily chest states). | Complete Quest state machine exists in `AOZ_QUEST`. | `FEATURE_BRANCH_NEWER` | Record Quest states and actions as `CANDIDATE` states from feature branch. |
| `state-action-inventory-v1.yaml` | `ReadEmailTask`: Slice 3 live test listed as not executed / unknown. | `AOZ_READ_EMAIL` contains `test_read_email_live_slice3.py` and diagnostic execution proof. | `WORKTREE_UNCOMMITTED` | Evidence of live validation exists in developer worktree, but remains uncommitted. |
| `terminology-candidates-v1.yaml` | `MAIN_CITY`: Evidence listed only `Navigator.py`, `gather_task.py`, `read_email_task.py`. | `quest_task.py` also uses `MAIN_CITY` via `Frame("main_city", "map_menu")`. | `CONSISTENT_ACROSS_BRANCHES` | Add `quest_task.py` to evidence list; note that Quest aligns with Gather/Email using `map_menu` rather than Navigator's `event_menu`. |
| `terminology-candidates-v1.yaml` | `RESOURCE_BASE`: Classified as `MULTIPLE_INTERPRETATIONS`. | Confirmed across ALL worktrees: `RESOURCE_BASE` is never used in code; code strictly uses `RESOURCE_SEARCH_BASE`. | `CONSISTENT_ACROSS_BRANCHES` | Confirm that `RESOURCE_BASE` is non-code colloquialism; code canonical candidate is `RESOURCE_SEARCH_BASE`. |

---

## 5. Domain & Architectural Cross-Check Focus Areas

### 5.1. QuestTask Implementation (AOZ_QUEST)
- **Status**: Production-ready candidate within its feature branch.
- **Architecture**:
  - Uses `aooutils.Navigator.Frame` for `main_city`.
  - Defines its own local `QuestFrame` for quest-specific template matching.
  - Implements connected-component analysis on HSV blue pixels for MAIN_CITY quest badge detection (`detect_mc_quest_reward`).
  - Implements non-maximum suppression (NMS) for multi-match detection of gift icons and claim buttons.
  - Implements fail-closed daily chest analysis (checks unopened vs opened, verifies points thresholds 40, 80, 140, 200, 260, 360).
  - Implements Growth Quest claim loop with `GROWTH_LOOP_MAX = 200` safeguard.
- **Tests**: 22 automated test scenarios passing deterministically without live dependencies.

### 5.2. MonsterTask Implementation (AOZ)
- **Status**: Enhanced candidate within `feature/monster-task`.
- **Key Enhancements**:
  - Replaced Win32 keyboard typing (`ctrl+a`, `type_text`, `send_key`) with direct Android ADB shell commands (`android_long_press`, `android_input_text`, `android_keyevent`). This completely eliminates typing race conditions and window focus loss in LDPlayer.
  - Replaced fixed click box for Monster Report with dynamic template matching (`patterns/Monster/monster_report_icon.png`) and bounded horizontal swipe recovery in the icon row region.
  - Switched `_click_go` and `_click_level_decrease` targets from `resource_search` frame to `monster_search_base` frame.

### 5.3. MAIN_CITY Terminology & Landmark Alignment
- **Conceptual Meaning**: 100% consistent across all branches — represents the primary home city view.
- **Landmark Divergence**:
  - `aooutils/Navigator.py`: Uses `ref_box: event_menu` (`patterns/Navigator/frame_main_city.png`).
  - `gather_task.py`: Uses `ref_box: map_menu` (`patterns/Gather/frame_main_city_map_menu.png`).
  - `read_email_task.py`: Uses `ref_box: map_menu`.
  - `quest_task.py`: Uses `ref_box: map_menu`.
- **Evaluation**: The map button (`map_menu`) in the bottom-left is the dominant, newer consensus landmark across all task subsystems (`GatherTask`, `ReadEmailTask`, `QuestTask`). Navigator's legacy `event_menu` landmark is an outlier that frequently breaks when event banners rotate.

### 5.4. RESOURCE_BASE vs RESOURCE_SEARCH_BASE
- **Analysis**: Ripgrep across all branches (`integration/aoz`, `feature/quest-task`, `feature/read-email-task`, `feature/monster-task`) confirms that `RESOURCE_BASE` is never instantiated as a code token.
- **Consensus**: The active, universal code symbol is `RESOURCE_SEARCH_BASE` (`GameState.RESOURCE_SEARCH_BASE`, `MonsterGameState.RESOURCE_SEARCH_BASE`).
- **Recommendation**: Formalize `RESOURCE_SEARCH_BASE` as canonical and deprecate `RESOURCE_BASE` to prevent design confusion.

### 5.5. WORLD_MAP_READY Precondition & Routing
- **GatherTask**: Starts on or navigates to `WORLD_MAP_READY`.
- **MonsterTask**: Starts on or navigates to `WORLD_MAP_READY` via `_ensure_world_map()` (issues ESC to exit inner dialogs/city).
- **ReadEmailTask**: Accepts `MAIN_CITY | WORLD_MAP_READY` at entry.
- **QuestTask**: Strictly requires `MAIN_CITY`. If started on `WORLD_MAP_READY`, it immediately exits with `TRANSITION_FAILED`.
- **Gap**: `QuestTask` lacks navigation from World Map back to Main City (clicking the city icon in the bottom-left).

### 5.6. GatherFrame Coupling & Shared Components
- **The Problem**:
  - `gather_task.py` defines `class GatherFrame`.
  - `read_email_task.py` does: `from gather_task import GatherFrame`.
  - `monster_task.py` does: `from gather_task import GatherFrame, GameState`.
  - `quest_task.py` rejects `GatherFrame` and creates `class QuestFrame` while also importing `from aooutils.Navigator import Frame`.
- **Impact**: Domain tasks are tightly coupled to `gather_task.py`. If `gather_task.py` changes, `MonsterTask` and `ReadEmailTask` risk runtime errors.
- **Architectural Need**: Extract a unified, standalone `Frame` or `TemplateDetector` service under `aooutils/` or a shared `vision/` package during Phase 3 integration.

### 5.7. Landmark Semantic Duplication ("Congratulations, you got")
- In `read_email_task.py`: Detected as `CONGRATULATIONS_REWARD` using `patterns/ReadEmailTask/` assets.
- In `quest_task.py`: Detected as `QUEST_REWARD_POPUP` using `patterns/Quest/template_quest_reward_popup.png`.
- **Reality**: Both represent the exact same game popup when collecting rewards. Having two separate templates and enum names creates dead asset weight and maintenance burden.

---

## 6. Classification of Knowledge Findings

| Knowledge Item | Category | Evidence Source | Classification |
| :--- | :--- | :--- | :--- |
| `GatherTask` complete Slice 1-2 | Task Implementation | `AOZ_INTEGRATION` | `INTEGRATION_BASELINE` |
| `ReadEmailTask` Slices 1-3 | Task Implementation | `AOZ_INTEGRATION` & `AOZ_READ_EMAIL` | `INTEGRATION_BASELINE` |
| `QuestTask` Slices 1-3 | Task Implementation | `AOZ_QUEST` (`quest_task.py`) | `FEATURE_BRANCH_NEWER` |
| `MonsterTask` Android shell input | Task / Adapter | `AOZ` (`monster_task.py`, `ldplayer_adapter.py`) | `FEATURE_BRANCH_NEWER` |
| `MonsterTask` dynamic MR template | Task / Pattern | `AOZ` (`monster_task.py`) | `FEATURE_BRANCH_NEWER` |
| `test_read_email_live_slice3.py` | Test Script | `AOZ_READ_EMAIL` (untracked) | `WORKTREE_UNCOMMITTED` |
| Quest validation reports (13 files) | Documentation | `AOZ_QUEST` (untracked) | `WORKTREE_UNCOMMITTED` |
| `RESOURCE_SEARCH_BASE` symbol | Concept / State | All worktrees (`gather_task`, `monster_task`) | `CONSISTENT_ACROSS_BRANCHES` |
| `MAIN_CITY` concept | Concept | All worktrees | `CONSISTENT_ACROSS_BRANCHES` |
| `MAIN_CITY` landmark (`event_menu` vs `map_menu`) | Landmark | `Navigator.py` vs `gather/read_email/quest` | `CONFLICTING_ACROSS_BRANCHES` |
| `Frame` abstraction classes (3 variants) | Architecture | `Navigator.py`, `gather_task.py`, `quest_task.py` | `CONFLICTING_ACROSS_BRANCHES` |
| Reward dialog landmark naming | Landmark / State | `ReadEmailTask` vs `QuestTask` | `CONFLICTING_ACROSS_BRANCHES` |
| Task entry state flexibility | Workflow Contract | `ReadEmailTask` vs `QuestTask` vs `MonsterTask` | `CONFLICTING_ACROSS_BRANCHES` |
| Full E2E integration runner | Architecture | None (all branches lack this) | `UNKNOWN` |

---

## 7. Deferred Integration Questions vs User Decisions

### 7.1. Questions to Defer Until Phase 3 (Branch Integration / Code Merging)
*These are technical and implementation questions to be resolved by the integration agent during branch merging:*
1. **Three-Way Git Merge**: `feature/monster-task` and `feature/quest-task` branched from `fcfe7e6`, while `integration/aoz` has `feature/read-email-task` merged. Merging requires resolving parallel edits to `ldplayer_adapter.py` and pattern directories.
2. **Shared Frame Consolidation**: Consolidate `aooutils.Navigator.Frame`, `gather_task.GatherFrame`, and `quest_task.QuestFrame` into a single canonical `Frame` class in `aooutils/`.
3. **Decoupling Task Imports**: Remove `from gather_task import GatherFrame` from `monster_task.py` and `read_email_task.py` once the shared Frame is extracted.
4. **Landmark Asset Deduplication**: Merge duplicate assets for the "Congratulations, you got" popup.
5. **Standardized Diagnostic Logging**: Unify screenshot debug dumping across tasks (`debug/monster`, `debug/quest`, `debug/read_email_live_slice3`).

### 7.2. Questions Requiring User Clarification / Decision
*These are architectural and business policy choices requiring User direction:*
1. **Standard Input Method for Android/LDPlayer**:
   - *Option A*: Adopt direct Android ADB shell commands (`android_long_press`, `android_input_text`, `android_keyevent`) across all tasks as implemented in `feature/monster-task`.
   - *Option B*: Retain Win32 API keyboard emulation (`keybd_event` / `SendInput`).
   - *Recommendation*: **Option A**. Android ADB shell is immune to Windows focus stealing, foreground window occlusion, and typing timing glitches.
2. **QuestTask Entry Precondition**:
   - *Option A*: Strict fail-closed — `QuestTask` requires `MAIN_CITY` at entry; if on `WORLD_MAP_READY`, return `TRANSITION_FAILED`.
   - *Option B*: Adaptive navigation — If `QuestTask` detects `WORLD_MAP_READY`, it clicks the City button in the bottom-left to enter `MAIN_CITY` before proceeding.
   - *Recommendation*: **Option B** (aligns with ReadEmailTask's user-friendly multi-entry model).
3. **Growth Quest Claim Safety Limit**:
   - In `quest_task.py`, `GROWTH_LOOP_MAX = 200` is used as an emergency infinite-loop guard.
   - *User Decision*: Is 200 iterations acceptable as the default technical guard, or should a lower configurable ceiling (e.g. max 50 claims) be enforced?
4. **Canonical Naming for the Shared Reward Popup**:
   - Should the "Congratulations, you got" dialog be canonically named `REWARD_POPUP`, `CONGRATULATIONS_DIALOG`, or task-prefixed (`READ_EMAIL_REWARD_POPUP` / `QUEST_REWARD_POPUP`)?
   - *Recommendation*: `REWARD_POPUP` as a generic, reusable modal state.

---

## 8. Completion Safety Verification

- [x] No source file modified (`*.py`).
- [x] No test file modified (`test_*.py`).
- [x] No external worktree file modified (`AOZ_INTEGRATION`, `AOZ_QUEST`, `AOZ_READ_EMAIL`, `AOZ`).
- [x] Documentation registries (`docs/knowledge/**`) untouched.
- [x] Agent policies (`.agents/policies/**`) untouched.
- [x] Phase 2B baseline artifacts (`docs/bootstrap/*-v1.yaml`, `knowledge-inventory-v1.md`) untouched.
- [x] Only requested artifacts created under `docs/bootstrap/`.
