# AOZ Phase 2C — Authoritative Bootstrap Review Report

**Document ID:** `AOZ-REVIEW-2C-V1`  
**Date:** 2026-09-17  
**Status:** DRAFT / AUTHORITATIVE BOOTSTRAP REVIEW (Non-Canonical)  
**Author:** `aoz-doc-agent`  
**Primary Workspace:** `D:\Automation AI Tool\AOZ_ORCHESTRATION`  
**Active Branch:** `feature/multi-agent-bootstrap`  
**Execution Mode:** OFFLINE / STRICT READ-ONLY  
**Policy Compliance:** Policies 1 through 6 under `.agents/policies/`  
**Integrity Rule:** No concepts marked CONFIRMED; no landmarks marked USER_CONFIRMED; no production code modified; no external worktree modified.

---

## 1. Executive Summary

Phase 2C executes the **Authoritative Bootstrap Review** for the AOZ Automation repository, systematically evaluating and adjudicating all unresolved questions, semantic tensions, architectural couplings, and cross-worktree divergences identified in Phase 2B (`docs/bootstrap/*-v1.yaml`) and Phase 2B.5 (`docs/bootstrap/cross-worktree-evidence-v1.md`, `cross-worktree-delta-v1.yaml`).

The fundamental directive of Phase 2C is **not** to freeze or prematurely canonicalize knowledge, but to establish with evidentiary rigor:
1. Which ambiguities are already uniquely resolved by codebase and commit history evidence;
2. Which items can be resolved autonomously by `aoz-doc-agent` through documentation and registry structuring;
3. Which technical and architectural decisions fall within the operational authority of `AOZ Manager` (L1 authority);
4. Which lifecycle and interface specifications belong to `Application Integration Agent`;
5. Which internal implementation details belong to relevant `Worker Agents` (L0 scope);
6. Whether any issue genuinely requires escalation to `User` (L2 authority) at this bootstrap juncture.

### Key Adjudication Findings
1. **User Decisions Required Now = Zero (`[]`)**:
   Applying the strict four-part test defined in project policies, **no issue** currently meets the threshold for immediate User escalation. Every unresolved item identified in previous phases either:
   - is already uniquely answered by repository evidence (`MAIN_CITY` semantic separation, `RESOURCE_SEARCH_BASE` code reality, `QuestTask` feature maturity), or
   - is an implementation detail within Worker authority (`GROWTH_LOOP_MAX = 200` technical ceiling), or
   - is a modular architecture decision within Manager authority (shared `Frame` extraction, landmark asset deduplication), or
   - is a future interface specification owned by Application Integration Agent (task lifecycle contract).
2. **`MAIN_CITY` Disambiguation**:
   Repository evidence clearly reveals that `MAIN_CITY` is **not** a single monolith, but two fundamentally distinct concepts:
   - **`MAIN_CITY` (UI State)**: The player's home city screen view, recognized consistently across all modern tasks (`GatherTask`, `ReadEmailTask`, `QuestTask`) via the bottom-left `map_menu` button.
   - **`PLAYER_CITY` (Domain / Database Entity)**: The account stronghold profile (level, BP, kills, losses, merit, luxuriousness) stored in SQLite by the legacy ranking scraper.
   They must not be conflated into a single canonical concept.
3. **`RESOURCE_BASE` Adjudication**:
   The literal token `RESOURCE_BASE` does not exist anywhere in source code across any branch. The universal, active code symbol is `RESOURCE_SEARCH_BASE`. `RESOURCE_BASE` is formally classified as a `DOCUMENTATION_ONLY_TERM` and `LEGACY_ALIAS_CANDIDATE` aliased to `RESOURCE_SEARCH_BASE`.
4. **`WORLD_MAP_READY` Detector Harmonization**:
   Represents a **single shared semantic state** (the wilderness map) with inconsistent detector implementations due to historical slicing drift. Harmonizing these into a shared composite detector (radar + castle) is an L1 technical task owned by `AOZ Manager` and relevant Workers during integration.
5. **Frame Abstraction Coupling**:
   The triplication of `Frame` classes (`aooutils.Navigator.Frame`, `gather_task.GatherFrame`, `quest_task.QuestFrame`) and direct imports into `gather_task.py` from external tasks represent an architectural `MODULE_OWNERSHIP_PROBLEM` and `DUPLICATED_ABSTRACTION`. Extraction into a shared vision/frame service is assigned to `AOZ Manager` and Infrastructure.
6. **Input Delivery Strategy (Android ADB vs Win32)**:
   The Android ADB shell input capability introduced in `feature/monster-task` is an unmerged feature-local enhancement. Adopting it across all tasks does not require User approval now; it will be reviewed as an L1 platform enhancement by `AOZ Manager` and `Application Integration Agent` during integration.
7. **Git Status Terminology Correction**:
   The description of `AOZ_ORCHESTRATION` in Phase 2B.5 is corrected from "clean working tree" to **"NO PRODUCTION CODE MODIFICATIONS / ONLY APPROVED BOOTSTRAP FILES PRESENT"**.

---

## 2. Cross-Worktree Evidence Status

All five AOZ workspaces participate in a unified underlying Git repository (`D:\Automation AI Tool\AOZ\.git`) using Git worktrees. Cross-worktree inspection in Phase 2B.5 and Phase 2C establishes the following baseline:

| Workspace Path | Active Branch | HEAD Commit | Working Tree Reality | Authoritative Role |
| :--- | :--- | :--- | :--- | :--- |
| `D:\Automation AI Tool\AOZ_ORCHESTRATION` | `feature/multi-agent-bootstrap` | `2fb599c` | Only approved bootstrap files present (`.agents/`, `docs/`, `orchestration/`). No production code modified. | Primary multi-agent orchestration and documentation workspace. |
| `D:\Automation AI Tool\AOZ_INTEGRATION` | `integration/aoz` | `2fb599c` | Clean working tree (`git status --short` empty). | Official integration baseline and regression target. |
| `D:\Automation AI Tool\AOZ_QUEST` | `feature/quest-task` | `aa5a07f` | 10 commits ahead of baseline; 13 untracked validation reports. | Quest subsystem feature branch (candidate mature implementation). |
| `D:\Automation AI Tool\AOZ_READ_EMAIL` | `feature/read-email-task` | `0631786` | Committed code 100% merged into `2fb599c`; untracked diagnostic assets. | ReadEmail feature workspace (fully merged baseline). |
| `D:\Automation AI Tool\AOZ` | `feature/monster-task` | `8bd1a45` | 2 commits ahead of baseline; untracked diagnostic screenshots. | MonsterTask feature workspace (candidate ADB shell input). |

### Worktree Baseline Adjudication
- **`AOZ_INTEGRATION`** remains the official repository baseline.
- **`AOZ_QUEST`** and **`AOZ` (`feature/monster-task`)** represent `FEATURE_BRANCH_NEWER` candidates containing tested features awaiting formal integration.
- Untracked files in feature worktrees are classified as `WORKTREE_UNCOMMITTED` developer diagnostics.

---

## 3. Special Review A — MAIN_CITY

### 3.1. Problem Statement
Phase 2B noted two conflicting semantic uses (UI screen vs database entity) and conflicting detection landmarks (`event_menu` in `Navigator.py` vs `map_menu` in `gather_task.py`).

### 3.2. Evidence Reviewed
1. `gather_task.py` (lines 25, 221): Defines `GameState.MAIN_CITY`, loads `patterns/Gather/frame_main_city_map_menu.png` (`ref_box: map_menu`).
2. `read_email_task.py` (lines 31, 163): Defines `ReadEmailGameState.MAIN_CITY`, loads `patterns/Gather/frame_main_city_map_menu.png` (`ref_box: map_menu`).
3. `quest_task.py` (lines 67, 696-697, 710-720): Defines `QuestGameState.MAIN_CITY`, explicitly instantiates `Frame("main_city", "map_menu")` via `patterns/Navigator/frame_main_city.png` and `.pickle` (which contains `map_menu`).
4. `aooutils/Navigator.py` (lines 35, 67-80): Defines `frame_main_city = Frame("main_city", "event_menu")`; checks absence of `back_arrow` to confirm Main City.
5. `NAVIGATOR_TEMPLATE_UPDATE.md` (lines 51-60, 81-89): Demonstrates that `patterns/Navigator/frame_main_city.pickle` was updated to contain normalized coordinates for BOTH `event_menu` ((0.0463, 0.6344), (0.1056, 0.6625)) AND `map_menu` ((0.0315, 0.9042), (0.1907, 0.9844)).
6. `insert_rankings_to_db.py` (lines 62-85) & `processAllianceMembersPage.py` (line 59): Defines `city` as a player account record possessing level, BP, kills, merit, and alliance ID.

### 3.3. Semantic Disambiguation
The evidence demonstrates that `MAIN_CITY` is **not a single concept**. Attempting to force these disparate domain entities into one concept creates severe semantic confusion. They must be explicitly distinguished:
1. **`MAIN_CITY` (UI State / Screen)**:
   - **Semantic**: The home city view in the game client where buildings, city wall, and bottom navigation HUD are rendered.
   - **Role in State Machine**: Operational UI state; valid entry state for tasks; recovery destination.
   - **Canonical Candidate**: `STATE_MAIN_CITY` (in State Registry) / `MAIN_CITY_UI` (in Concept Registry).
2. **`PLAYER_CITY` (Domain / Database Entity)**:
   - **Semantic**: An individual player account's stronghold profile in a given nation realm. Possesses attributes: Commander Name, City Level (1–38), Battle Power, Kills, Losses, Merit, Luxuriousness, Alliance Rank.
   - **Role**: Data record scraped from rankings and inserted into SQLite.
   - **Canonical Candidate**: `PLAYER_CITY` (in Concept Registry).
3. **`WORLD_MAP_CITY_NODE` (World Map Navigation Entity)**:
   - **Semantic**: The physical visual stronghold graphic situated at coordinate `(x, y)` on the world map grid. Can be scouted, attacked, or reinforced.
   - **Role**: Map entity, visually recognized via `frame_world_map_castle.png`.

### 3.4. Landmark Adjudication
- **Modern Task Consensus**: All three operational task implementations—`GatherTask`, `ReadEmailTask`, and `QuestTask` (on `feature/quest-task`)—unanimously agree on using the **`map_menu`** landmark (the circular globe/map button at bottom-left `(17, 868)-(103, 945)` in 540x960 canvas).
- **Legacy Navigator Outlier**: `aooutils/Navigator.py` line 35 uses `event_menu`. Event banners rotate weekly with game promotions, making `event_menu` fragile and prone to false negatives.
- **Adjudication**:
  - `map_menu` is the **CANDIDATE_CANONICAL** landmark for recognizing the `MAIN_CITY` UI screen.
  - `event_menu` is classified as `LEGACY_LANDMARK_DEPRECATE_AS_PRIMARY`.
- **Authority**: `DOC_AGENT` structures the conceptual separation in documentation; `AOZ_MANAGER` formalizes the `map_menu` landmark adoption across tasks. No User decision is required.

---

## 4. Special Review B — RESOURCE_BASE / RESOURCE_SEARCH_BASE

### 4.1. Problem Statement
Phase 2B classified `RESOURCE_BASE` as `MULTIPLE_INTERPRETATIONS` because policies referenced `RESOURCE_BASE` while the codebase uses `RESOURCE_SEARCH_BASE`.

### 4.2. Evidence Reviewed
- Systematic ripgrep across all worktrees (`AOZ_ORCHESTRATION`, `AOZ_INTEGRATION`, `AOZ_QUEST`, `AOZ_READ_EMAIL`, `AOZ`) confirms that the literal token `RESOURCE_BASE` appears **zero times** in any Python file (`*.py`).
- In `gather_task.py` (lines 40, 433-500, 614), the symbol is `GameState.RESOURCE_SEARCH_BASE` and `_wait_for_clean_resource_search_base()`.
- In `monster_task.py` (line 42), the symbol is `MonsterGameState.RESOURCE_SEARCH_BASE`.
- In visual assets, `patterns/Gather/frame_resource_search.png` and `.pickle` detect the search panel.
- In game domain semantics, world map resource gathering tiles are termed `farmstead`, `oil_field`, `steel_mill`, `mineral_mine`, and `gold_mine` (`VALID_GATHER_RESOURCES`).

### 4.3. Authoritative Determination
1. The term `RESOURCE_BASE` arose as an informal, colloquial documentation shorthand for the resource search dialog on the world map.
2. There is no evidence in game design or code supporting a distinct domain entity named `RESOURCE_BASE`.
3. Classification:
   - `RESOURCE_SEARCH_BASE`: **READY_FOR_CANONICAL_DRAFT** (active code and state symbol).
   - `RESOURCE_BASE`: **DOCUMENTATION_ONLY_TERM** / **LEGACY_ALIAS_CANDIDATE** (aliased to `RESOURCE_SEARCH_BASE`).
4. **Authority**: `DOC_AGENT` resolves this directly in documentation registries. No User decision is required.

---

## 5. Special Review C — WORLD_MAP_READY

### 5.1. Problem Statement
`GatherTask` and `MonsterTask` require a composite detector (radar + castle) to identify `WORLD_MAP_READY`, while `ReadEmailTask` uses radar alone, and `QuestTask` omits `WORLD_MAP_READY` entirely.

### 5.2. Evidence Reviewed
1. `gather_task.py` (lines 363-379):
   ```python
   # Composite detection: radar AND castle
   radar_detected, radar_score = self.radar_frame.detect(screenshot)
   castle_detected, castle_score = self.castle_frame.detect(screenshot)
   return radar_detected and castle_detected
   ```
   *Rationale in comments:* The radar icon is a circular HUD graphic in the bottom-left. Circular buttons also exist in Main City. Requiring both radar AND the world map castle graphic completely prevents false-positive detection while inside Main City.
2. `monster_task.py` (lines 151-165): Uses the exact same composite check (`radar` and `castle`).
3. `read_email_task.py` (lines 192-205): Checks `radar_frame.detect(screenshot)` alone. It relies on its priority detection chain (checking `MAIN_CITY` before `WORLD_MAP_READY`) to avoid false positives.
4. `quest_task.py`: Has no `WORLD_MAP_READY` state in `QuestGameState`. If started on the world map, it fails immediately with `TRANSITION_FAILED`.

### 5.3. Authoritative Determination
1. **Single Semantic State**: `WORLD_MAP_READY` represents a single, uniform game state across all tasks: the wilderness map ready to receive interactions.
2. **Inconsistent Detectors**: The difference in detection logic is an artifact of sequential implementation and local worker choices, not an intentional domain distinction.
3. **Harmonization Target**: The composite detector (radar + castle) is demonstrably superior because it is self-contained and does not rely on fragile priority ordering.
4. **Adjudication**:
   - `WORLD_MAP_READY`: **READY_FOR_CANONICAL_DRAFT**.
   - Extraction of a shared composite detector into `aooutils.vision` is assigned to Phase 3 integration.
5. **Authority**: `AOZ_MANAGER` (schedules shared detector refactoring) and `WORKER_AGENT` (adopts shared detector). No User decision is required.

---

## 6. Special Review D — GatherFrame / Frame Abstraction

### 6.1. Problem Statement
Three independent `Frame` implementations exist across branches, and `GatherFrame` (located in `gather_task.py`) is imported directly by external tasks (`monster_task.py`, `read_email_task.py`).

### 6.2. Evidence Reviewed
1. `aooutils/Navigator.py` (lines 8-33): `class Frame`:
   - Loads `patterns/Navigator/frame_{name}.png` and `.pickle`.
   - Uses `utils.find_max_pattern` and `utils.is_in_box`.
2. `gather_task.py` (lines 71-171): `class GatherFrame`:
   - Loads PNG and pickle; executes `cv2.matchTemplate` with `cv2.TM_SQDIFF_NORMED`; provides bounding box center calculations and click dispatch.
   - Directly imported by:
     - `monster_task.py` (line 25): `from gather_task import GatherFrame, GameState`
     - `read_email_task.py` (line 51): `from gather_task import GatherFrame`
3. `AOZ_QUEST/quest_task.py` (lines 105-166): `class QuestFrame`:
   - Re-implements `cv2.TM_SQDIFF_NORMED` logic locally for `patterns/Quest/` assets, while simultaneously importing `from aooutils.Navigator import Frame` for Main City detection.

### 6.3. Authoritative Determination
1. **Classification**:
   - **`MODULE_OWNERSHIP_PROBLEM`**: A generic visual template matching engine is misplaced inside `gather_task.py`, forcing sibling domain tasks to depend on GatherTask.
   - **`DUPLICATED_ABSTRACTION`**: Three separate classes perform nearly identical OpenCV operations.
   - **`TRUE_SHARED_COMPONENT`**: A visual frame abstraction is a foundational platform capability.
2. **Impact**: Violates shared-lock boundaries and module isolation. A change to `gather_task.py` risks breaking `MonsterTask` and `ReadEmailTask`.
3. **Remediation**: In Phase 3, extract a single canonical `Frame` class into a shared package (e.g. `aooutils.vision.frame` or `aooutils.frame`), and update all tasks to import from there.
4. **Authority**: `AOZ_MANAGER` (architectural decomposition) and `APPLICATION_INTEGRATION_AGENT` / Infrastructure. No User decision is required.

---

## 7. Special Review E — Reward Popup Duplication

### 7.1. Problem Statement
Both `ReadEmailTask` and `QuestTask` detect and handle the modal reward dialog containing "Congratulations, you got", but implement separate template assets and state identifiers.

### 7.2. Evidence Reviewed
1. `read_email_task.py` (lines 75, 360-386):
   - Result enum: `ReadEmailResult.CONGRATULATIONS_REWARD_REACHED`.
   - Asset: `patterns/ReadEmailTask/` modal dialog template.
   - Flow: Detects popup after clicking "Read All + Claim All"; dismissal was left unhandled in Slice 3.
2. `quest_task.py` (lines 212, 339-355, 830-855):
   - Detector: `detect_quest_reward_popup()` using `patterns/Quest/template_quest_reward_popup.png`.
   - Text anchor: "Congratulations, you got".
   - Flow: Detects popup after clicking Daily Quest chest; dispatches ESC keypress to dismiss and verifies `QUEST_DAILY` is restored.
3. Game Engine Mechanics: In Age of Origins, the modal popup with header text "Congratulations, you got" is a universal game engine dialog triggered whenever any reward bundle is granted (mail rewards, daily quest chests, growth quest milestones, event prizes, pack purchases).

### 7.3. Authoritative Determination
1. **Classification**: **SAME_SHARED_STATE** (UI modal) with task-specific origins and restore transitions.
2. **Deduplication Target**:
   - The visual pattern represents a single shared UI state: `REWARD_POPUP` (or `MODAL_REWARD_POPUP`).
   - The ESC dismissal logic implemented in `QuestTask._dismiss_popup()` is the correct, proven game interaction for clearing this modal.
   - Duplicate template assets should be consolidated into a shared directory during integration.
3. **Authority**: `DOC_AGENT` registers `REWARD_POPUP` as a canonical draft state; `AOZ_MANAGER` oversees asset consolidation during integration. No User decision is required.

---

## 8. Special Review F — Android ADB vs Win32 Input

### 8.1. Problem Statement
`feature/monster-task` (`AOZ` worktree) introduced Android ADB shell input commands (`android_long_press`, `android_input_text`, `android_keyevent`) into `ldplayer_adapter.py`. Does adopting this as a shared standard require User approval?

### 8.2. Evidence Reviewed
1. Baseline `ldplayer_adapter.py` (`integration/aoz`): Implements mouse events via `win32api.SendMessage` / `PostMessage` and keyboard events via `win32api.keybd_event` / `SendInput`. Requires active window focus for keystroke delivery.
2. Feature branch `ldplayer_adapter.py` (`AOZ`): Adds `_run_android_shell()`, executing `ldconsole adb --index <idx> --command "shell <command>"`.
   - `android_long_press(x, y, duration_ms=1800)`: ADB swipe-in-place for text selection.
   - `android_input_text(text)`: ADB text injection with shell escaping.
   - `android_keyevent(keycode)`: Direct Android key event injection (e.g. keycode 66 for Enter).
3. Test Coverage: `test_adapter_android_shell.py` (21.6 KB) provides full unit test coverage validating shell escaping, error handling, and instance index isolation.

### 8.3. Authoritative Determination
1. **Status**: **FEATURE_LOCAL_ONLY**. This capability is currently confined to `feature/monster-task` and has not been merged into `integration/aoz`.
2. **Safety & Runtime Contract**:
   - Direct Android shell injection via `ldconsole adb` is strictly instance-safe (tied to `--index`).
   - It significantly enhances runtime safety by eliminating Windows focus-stealing issues, background window occlusion failures, and keystroke race conditions.
   - `live-test-policy.md` explicitly lists "Android shell input" as a governed interaction category, confirming that the policy architecture already accommodates it.
3. **User Decision Adjudication**:
   - User approval is **NOT required now** because no shared adoption is currently taking place.
   - When proposed during integration, adopting this capability within `LDPlayerAdapter` is an **L1 architectural decision** owned by `AOZ Manager` and reviewed by `Application Integration Agent`. It does not change domain semantics or project scope.
4. **Authority**: `WORKER_AGENT` (current feature-branch scope); `AOZ_MANAGER` (integration decision). User decision required now = **FALSE**.

---

## 9. Special Review G — Quest Entry Behavior

### 9.1. Problem Statement
Evaluate QuestTask's entry assumptions involving `MAIN_CITY`, `WORLD_MAP_READY`, and determine whether it contains an architectural conflict requiring User decision.

### 9.2. Evidence Reviewed
1. `quest_task.py` (lines 1041-1046):
   ```python
   screenshot = self._capture_screenshot()
   is_main_city = self._detect_main_city(screenshot)
   if not is_main_city:
       print("[QuestTask] Entry state is not MAIN_CITY")
       return QuestResult.TRANSITION_FAILED, None
   ```
2. `read_email_task.py` (lines 115-135): Accepts either `MAIN_CITY` or `WORLD_MAP_READY` at entry, and navigates appropriately.
3. `gather_task.py` (lines 350-380): Requires `WORLD_MAP_READY`; if in `MAIN_CITY`, clicks `map_menu` to enter the world map.

### 9.3. Authoritative Determination
1. **Current Implementation**: `QuestTask` strictly requires `MAIN_CITY` at entry. If executed on `WORLD_MAP_READY`, it immediately fails closed without performing unauthorized clicks.
2. **Architectural Evaluation**:
   - While `ReadEmailTask` is more flexible, `QuestTask`'s fail-closed behavior complies fully with `live-test-policy.md` (mandatory declared entry state).
   - Whether `QuestTask` should add adaptive navigation from `WORLD_MAP_READY` (clicking the City button) or whether higher-level orchestration should ensure `MAIN_CITY` before invoking `QuestTask` is an L1 design choice.
3. **User Decision Adjudication**:
   - Neither approach changes approved safety rules or production semantics.
   - This does not require User decision.
4. **Authority**: `APPLICATION_INTEGRATION_AGENT` (defines task entry contracts) and `AOZ_MANAGER` (workflow orchestration). User decision required now = **FALSE**.

---

## 10. Special Review H — GROWTH_LOOP_MAX = 200

### 10.1. Problem Statement
Phase 2B.5 suggested asking User if `GROWTH_LOOP_MAX = 200` in `quest_task.py` is an acceptable ceiling. Evaluate whether this is a domain semantic or a technical guardrail.

### 10.2. Evidence Reviewed
In `AOZ_QUEST/quest_task.py` (lines 38-46, 968, 1034-1036):
```python
# Emergency infinite-loop safety guard.
# This is NOT a business reward limit.
# Normal Growth completion is determined ONLY by:
#   Claim count == 0 AND gift count == 0
# Current known legitimate workload ceiling:
#   Construction Quest: ~18 claims, Armaments Quest: ~14, Other: ~10
#   Total ~42 claims + group transitions.
# 200 is a conservative technical ceiling well above legitimate workload.
GROWTH_LOOP_MAX = 200
```

### 10.3. Authoritative Determination
1. **Classification**: **TECHNICAL_GUARDRAIL**.
2. **Rationale**:
   - The developer's inline documentation explicitly affirms: "This is NOT a business reward limit."
   - It functions identically to `MAX_BACK_CLICKS = 10` in `Navigator.py` or transition timeout loops across all tasks.
   - It protects against infinite execution in the event of an undetected visual loop.
3. **User Decision Adjudication**:
   - Escalating a technical loop guard to the User violates the Authority Policy principle: "Worker may perform local refactors that do not alter external contracts."
   - If user configurability is desired, it can be added to `QuestConfig` by the Worker.
4. **Authority**: `WORKER_AGENT` (owns technical constant) with `AOZ_MANAGER` oversight. User decision required now = **FALSE**.

---

## 11. Special Review I — Application Integration Readiness

For each task subsystem, future integration work is mapped to specific contract domains owned by `Application Integration Agent`:

| Task Subsystem | Applicable Contract Domains | Description of Future Application Integration Work |
| :--- | :--- | :--- |
| **GatherTask** | `TASK_ADAPTER`, `CONFIGURATION_CONTRACT`, `LIFECYCLE_CONTRACT`, `STATUS_INTERFACE`, `EVENT_INTERFACE`, `RESULT_CONTRACT`, `ERROR_CONTRACT`, `CROSS_TASK_DEPENDENCY` | Wrap synchronous `run()` in `TaskInterface`; expose stop/cancel token; expose progress status (cycle, dispatch count, queue full); replace stdout prints with structured event emitter; map `GatherResult` to standard completion model; declare `WORLD_MAP_READY` dependency. |
| **MonsterTask** | `TASK_ADAPTER`, `CONFIGURATION_CONTRACT`, `LIFECYCLE_CONTRACT`, `STATUS_INTERFACE`, `EVENT_INTERFACE`, `RESULT_CONTRACT`, `ERROR_CONTRACT`, `CROSS_TASK_DEPENDENCY` | Wrap in standard adapter; provide cancellation hook; expose search status and level progression; emit structured search events; map `MonsterResult` to standard model; coordinate fleet dispatch with GatherTask. |
| **ReadEmailTask** | `TASK_ADAPTER`, `CONFIGURATION_CONTRACT`, `LIFECYCLE_CONTRACT`, `STATUS_INTERFACE`, `EVENT_INTERFACE`, `RESULT_CONTRACT`, `ERROR_CONTRACT`, `CROSS_TASK_DEPENDENCY` | Standardize multi-slice configuration; provide stop hooks; provide modal cleanup routine on abort; emit mail/reward claim events; map `ReadEmailResult`; define multi-entry (`MAIN_CITY` / `WORLD_MAP_READY`) contract. |
| **QuestTask** | `TASK_ADAPTER`, `CONFIGURATION_CONTRACT`, `LIFECYCLE_CONTRACT`, `STATUS_INTERFACE`, `EVENT_INTERFACE`, `RESULT_CONTRACT`, `ERROR_CONTRACT`, `CROSS_TASK_DEPENDENCY` | Prepare adapter upon integration; configure slice execution (Daily, Growth, both); cancellation hook for Growth claim loop; status reporting for chest milestones; emit reward events; map `QuestResult` (12 terminal states); declare entry state contract. |
| **Navigator** | `TASK_ADAPTER`, `CONFIGURATION_CONTRACT`, `LIFECYCLE_CONTRACT`, `STATUS_INTERFACE`, `EVENT_INTERFACE`, `RESULT_CONTRACT`, `ERROR_CONTRACT`, `CROSS_TASK_DEPENDENCY` | Convert into a shared Navigation Service; define timeout configuration; support external cancellation; expose current screen and path telemetry; provide structured navigation outcomes to caller tasks. |
| **NationRankingScraper** | `TASK_ADAPTER`, `CONFIGURATION_CONTRACT`, `LIFECYCLE_CONTRACT`, `STATUS_INTERFACE`, `EVENT_INTERFACE`, `RESULT_CONTRACT`, `ERROR_CONTRACT`, `CROSS_TASK_DEPENDENCY` | Complete headless decoupling from tkinter and pywinauto; wrap in background runner; expose page progress and OCR status; emit data ingestion events; map database/report results; declare `MAIN_CITY` -> Ranking navigation dependency. |

---

## 12. Special Review J — Git Status Terminology Correction

Phase 2B.5 referred to `AOZ_ORCHESTRATION` as a "clean working tree". In strict Git semantics, a working tree is only clean when `git status --short` outputs zero lines. In `AOZ_ORCHESTRATION`, untracked and staged files exist because the bootstrap policies, agent definitions, and bootstrap documentation are being actively established.

**Authoritative Correction:**
- The working tree status of `AOZ_ORCHESTRATION` is formally designated as:  
  **`NO PRODUCTION CODE MODIFICATIONS / ONLY APPROVED BOOTSTRAP FILES PRESENT`**.
- The designation **`CLEAN WORKING TREE`** is strictly reserved for workspaces where `git status --short` is completely empty (such as `AOZ_INTEGRATION`).

---

## 13. Authority Allocations & Actionable Distributions

### 13.1. Items `aoz-doc-agent` Can Resolve (Documentation Work)
1. Register `MAIN_CITY` (UI state) and `PLAYER_CITY` (database entity) as distinct concepts in `concepts.yaml`.
2. Register `RESOURCE_SEARCH_BASE` as the candidate canonical term and mark `RESOURCE_BASE` as a documentation alias in `terminology_aliases.yaml`.
3. Document `REWARD_POPUP` as a single shared UI state with dual consumers (`ReadEmailTask`, `QuestTask`) in `states.yaml`.
4. Register `patterns/Quest/` (24 files) and `patterns/Monster/monster_report_icon.png` in `landmarks.yaml` as candidate landmarks with status `PROPOSED`.
5. Reconcile resolution notation across documentation, establishing `540x960` as native LDPlayer canvas and `400x652` as legacy mock fixture.

### 13.2. Items `AOZ Manager` Can Decide (L1 Authority)
1. Authorize extraction of shared `Frame` service from `gather_task.py` to `aooutils.vision` during Phase 3.
2. Authorize consolidation of duplicate "Congratulations, you got" popup templates between ReadEmail and Quest.
3. Direct harmonization of `WORLD_MAP_READY` detector to the composite (radar + castle) implementation across all tasks.
4. Schedule and coordinate the three-way Git integration merge of `feature/quest-task` and `feature/monster-task` into `integration/aoz`.
5. Authorize adoption of Android ADB shell input as an available adapter capability for LDPlayer 9.

### 13.3. Items `Application Integration Agent` Must Review
1. Review task entry contracts: determine whether `QuestTask` should retain strict `MAIN_CITY` entry or adopt adaptive entry from `WORLD_MAP_READY`.
2. Define the standard `TaskInterface` lifecycle contract (start, stop token, pause/resume, status, events, result, error).
3. Review `NationRankingScraper` headless decoupling plan.
4. Define standard event schemas for task progress reporting to future GUI.

### 13.4. Items `Worker Agents` Must Review (L0 Scope)
1. **MonsterTask Worker**: Dynamic template matching for Monster Report tab is already verified in branch; review unit test coverage before integration.
2. **QuestTask Worker**: Add optional user configurability to `GROWTH_LOOP_MAX` via `QuestConfig` if desired; maintain technical guardrail.
3. **ReadEmailTask Worker**: Implement ESC modal dismissal for `CONGRATULATIONS_REWARD` aligned with QuestTask's implementation.
4. **All Workers**: Replace local `Frame` implementations with the shared Frame service once extracted.

---

## 14. Items Genuinely Requiring User Decision

Applying the strict policy filter:
1. Does repository evidence fail to resolve the question? No.
2. Does an accepted decision or established implementation resolve it? Yes.
3. Does the issue change business scope, unique landmark identity, safety rules, or produce irreversible changes? No.
4. Can the issue safely be handled by Manager, Worker, Doc Agent, or Application Integration Agent? Yes.

**Conclusion:**  
**`USER_DECISIONS_REQUIRED_NOW: []`**  
No issue requires immediate User escalation. Premature escalation for issues solvable by evidence and existing authority is explicitly rejected.

---

## 15. Blocking vs Non-Blocking Issue Assessment

| Issue ID | Subject | Status | Blocking? | Rationale |
| :--- | :--- | :--- | :--- | :--- |
| `ISSUE-001` | `MAIN_CITY` Semantic Separation & Landmark | Resolved by Evidence | **Non-blocking** | Distinct concepts registered; `map_menu` recognized as consensus landmark. |
| `ISSUE-002` | `RESOURCE_BASE` vs `RESOURCE_SEARCH_BASE` | Resolved by Evidence | **Non-blocking** | `RESOURCE_SEARCH_BASE` canonicalized; `RESOURCE_BASE` aliased. |
| `ISSUE-003` | `GatherFrame` Module Coupling | Identified & Assigned | **Non-blocking for Phase 2; Blocks Phase 3 Integration** | Does not block bootstrap documentation; must be refactored before clean multi-task integration. |
| `ISSUE-004` | Quest Subsystem Implementation Status | Resolved by Evidence | **Non-blocking** | Code and 22 test suites exist in `AOZ_QUEST`. |
| `ISSUE-005` | `WORLD_MAP_READY` Detector Inconsistency | Assigned to Manager | **Non-blocking** | Technical harmonization scheduled for integration. |
| `ISSUE-006` | MonsterTask Hardcoded Click Coordinates | Resolved in Branch | **Non-blocking** | Remediated in `feature/monster-task` via dynamic template matching. |
| `ISSUE-007` | Screen Resolution Documentation Discrepancy | Resolved by Evidence | **Non-blocking** | Clarified: 540x960 is native LDPlayer; 400x652 is mock test fixture. |
| `ISSUE-008` | Application Lifecycle Contract | Assigned to App Agent | **Non-blocking for Phase 2; Blocks GUI Orchestration** | Does not block bootstrap knowledge canonicalization. |
| `ISSUE-009` | Reward Popup Asset & State Duplication | Assigned to Manager/Doc | **Non-blocking** | Deduplication to occur during branch integration. |
| `ISSUE-010` | Android ADB Shell Input Standard | Assigned to Manager | **Non-blocking** | Feature-local capability to be evaluated during integration. |
| `ISSUE-011` | QuestTask Entry Navigation Choice | Assigned to App Agent | **Non-blocking** | Fail-closed behavior currently safe; adaptive entry is an enhancement. |
| `ISSUE-012` | Growth Quest Loop Ceiling (`GROWTH_LOOP_MAX`) | Resolved as Guardrail | **Non-blocking** | Technical guardrail within Worker scope. |
| `ISSUE-013` | Frame Abstraction Triplication | Assigned to Manager | **Non-blocking for Phase 2; Blocks Phase 3 Integration** | Scheduled for shared component extraction. |
| `ISSUE-014` | Git Status Terminology Correction | Resolved in Report | **Non-blocking** | Corrected terminology adopted. |

---

## 16. Recommended Phase 2D Scope

With all bootstrap ambiguities adjudicated and distributed to proper authorities, the recommended scope for **Phase 2D (Draft Canonical Knowledge Population)** is:
1. **Populate Canonical Knowledge Registries (`docs/knowledge/**`) in DRAFT status**:
   - `concepts.yaml`: Populate reconciled concepts (`MAIN_CITY_UI`, `PLAYER_CITY`, `RESOURCE_SEARCH_BASE`, `WORLD_MAP_READY`, `FORMATION`, `QUEUE_FULL`, `NO_TROOPS_AVAILABLE`, `SEARCH_FAILED`, `HUMAN_ENTRY_WAIT`, `IN_GAME_MAIL`).
   - `states.yaml`: Populate verified UI states across Gather, Monster, ReadEmail, and Quest subsystems.
   - `actions.yaml`: Populate verified operational actions and transitions.
   - `landmarks.yaml`: Populate landmark candidates with status `PROPOSED` (linking to verified template patterns).
   - `components.yaml`: Populate shared components, adapters, and ownership boundaries.
   - `terminology_aliases.yaml`: Formalize aliases (`RESOURCE_BASE` -> `RESOURCE_SEARCH_BASE`, `mail` -> `IN_GAME_MAIL`, `city` -> `PLAYER_CITY`).
2. **Draft Initial Architecture Decision Records (ADRs)**:
   - `ADR-001`: Semantic Separation of `MAIN_CITY` UI Screen and `PLAYER_CITY` Domain Entity.
   - `ADR-002`: Adoption of `RESOURCE_SEARCH_BASE` as Canonical Symbol and Deprecation of `RESOURCE_BASE`.
   - `ADR-003`: Extraction of Unified `Frame` Detection Service to Eliminate Module Coupling.
3. **Prepare for Phase 3 Integration Preflight**:
   - Ensure documentation quality gate (`DOC_CHECK`) passes cleanly for bootstrap artifacts.
