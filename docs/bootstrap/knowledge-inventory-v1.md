# AOZ Knowledge Inventory V1 (Draft Bootstrap)

**Document Status:** DRAFT BOOTSTRAP (Discovery Phase Only)  
**Agent:** `aoz-doc-agent`  
**Date:** 2026-09-17  
**Workspace:** `D:\Automation AI Tool\AOZ_ORCHESTRATION`  
**Branch:** `feature/multi-agent-bootstrap`  
**Policy Compliance:** Policies 1 through 6 under `.agents/policies/`  
**Integrity Rule:** No concepts marked CONFIRMED; no landmarks marked USER_CONFIRMED.

---

## 1. Executive Summary & Repository Evolution

The AOZ Automation repository represents an evolving code base with two distinct architectural epochs:
1. **Legacy Epoch (Age of Origins BlueStacks Data Scraper):**
   - Originally created as an automated data scraper for "Age of Origins" (AOO) on BlueStacks using Windows UI automation (`pywinauto`), `win32api`, and `EasyOCR`.
   - Core files: `main.py`, `processRankingPage.py`, `processAllianceMembersPage.py`, `nation_ranking_processing.py`, `insert_rankings_to_db.py`, `clean_db.py`, `void_stats.py`, `report.py`, `pocGUI.py`, `web_gui.py`, `RectangleEditor.py`, and `utils.py`.
   - Primary mission: Scrape nation rankings, alliance rosters, player city stats (Battle Power, kills, losses, merit, city level, luxuriousness), merge data into SQLite databases, and generate progression/void HTML reports.
2. **Modern Task Automation Epoch (LDPlayer 9 Task Automation):**
   - Initiated on 2026-09-12 with the port to LDPlayer 9 (`PORT_LDPLAYER_PLAN.md`, `ldplayer_adapter.py`, `emulator_adapter.py`).
   - Implemented modular, state-machine driven automation tasks:
     - `GatherTask` (`gather_task.py`): Full resource search, scan, level fallback, formation dispatch, and queue/troop recovery.
     - `MonsterTask` (`monster_task.py`): Monster search, Auto-Kill detection, level setting, and yellow arrow target verification (Slice 1).
     - `ReadEmailTask` (`read_email_task.py`): Unread badge detection, mail screen navigation, reward detection gate, selection mode, select all, and claim all rewards (Slices 1–3).
     - `Navigator` (`aooutils/Navigator.py`): Hierarchical UI screen navigation between main city and ranking frames.
     - `Quest Subsystem`: Only discovered as raw screenshot assets (`new_parterns/screen_quest_daily_*.png`); no Python implementation exists.

---

## 2. Discovery A — Task Inventory

### 2.1. GatherTask
- **Task Name:** `GatherTask`
- **Source Files:** `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/gather_task.py`
- **Test Files:**
  - Unit/Mock Tests: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_gather_task.py` (78 KB, ~1500 lines)
  - Live Transition Tests: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_gather_live_transitions.py` (68 KB, 1743 lines, Tests 1–14)
- **Entry Points:**
  - Class: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/gather_task.py#L173-L200` (`GatherTask`)
  - Execution: `GatherTask(adapter, config: GatherConfig).run() -> GatherResult`
- **Dependencies:** `cv2`, `pickle`, `time`, `os`, `enum`, `dataclasses`, `datetime`, `typing`, `ldplayer_adapter.LDPlayerAdapter`
- **Shared Components:**
  - Exports `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/gather_task.py#L71-L171` (`GatherFrame`), consumed directly by `MonsterTask` and `ReadEmailTask`.
  - Consumes visual assets from `patterns/Gather/` and `patterns/Navigator/frame_main_city`.
- **Observed Responsibility:**
  - Automates resource gathering cycles for 5 resource types: `farmstead`, `oil_field`, `steel_mill`, `mineral_mine`, `gold_mine`.
  - Ensures initial `WORLD_MAP_READY` state using composite detection (radar + castle). Recovers from `MAIN_CITY` via map button or ESC.
  - Opens `RESOURCE_SEARCH_BASE`, selects resource type, resets level to maximum (6), scans levels down to minimum (1).
  - Handles `RESOURCE_SEARCH_FAILED` by decrementing level.
  - On `RESOURCE_ACTION_MENU`, executes verified double-click gather routine.
  - Handles `QUEUE_FULL` popup via ESC with top-left safe corner fallback `(10, 10)`.
  - On `GATHER_FORMATION`, checks `NO_TROOPS_AVAILABLE` (Recruit button landmark); if clean, clicks `set_out` and verifies `WORLD_MAP_READY`.
  - Repeats cycles up to `max_dispatches` or returns terminal results (`QUEUE_FULL`, `RESOURCE_NOT_FOUND`, `NO_TROOPS_AVAILABLE`, etc.).
- **Evidence:** `gather_task.py:1-1209`, `test_gather_task.py`, `test_gather_live_transitions.py`.

### 2.2. MonsterTask
- **Task Name:** `MonsterTask`
- **Source Files:** `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/monster_task.py`
- **Test Files:**
  - Unit/Mock Tests: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_monster_task.py` (22 KB, 670 lines)
  - Live Transition Tests: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_monster_live_transitions.py` (23 KB)
- **Entry Points:**
  - Class: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/monster_task.py#L56-L120` (`MonsterTask`)
  - Execution: `MonsterTask(adapter, config: MonsterConfig).run() -> MonsterResult`
- **Dependencies:** `cv2`, `pickle`, `time`, `os`, `enum`, `dataclasses`, `datetime`, `typing`, `gather_task.GatherFrame`, `gather_task.GameState`
- **Shared Components:**
  - Imports `GatherFrame` directly from `gather_task.py`.
  - Reuses `patterns/Gather/frame_world_map_ready`, `frame_world_map_castle`, and `frame_resource_search`.
  - Uses `patterns/Monster/frame_monster_search_base` and `patterns/Monster/frame_monster_search_found`.
- **Observed Responsibility:**
  - Implements Monster Search Slice 1 (search only; does not implement attack, rally, formation, or troop dispatch).
  - Validates requested monster level (1–35).
  - Ensures `WORLD_MAP_READY` via radar + castle composite check (attempts ESC recovery).
  - Clicks radar to open resource search, then clicks Monster Report tab (currently hardcoded coordinate `adapter.click(200, 100)`).
  - Verifies `MONSTER_SEARCH_BASE` using Auto-Kill landmark.
  - Inputs level into search bar (`ctrl+a`, text input, Enter).
  - Clicks Go, polls for `MONSTER_SEARCH_FOUND` (yellow indicator arrow on world map). If not found, clicks level decrease and retries down to level 1.
- **Evidence:** `monster_task.py:1-478`, `test_monster_task.py:1-670`.

### 2.3. ReadEmailTask
- **Task Name:** `ReadEmailTask`
- **Source Files:** `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/read_email_task.py`
- **Test Files:**
  - Unit/Mock Tests: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_read_email_task.py` (62 KB, 1369 lines)
  - Live Validation Slice 1: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_read_email_live.py` (6 KB)
  - Live Validation Slice 2/3: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/test_read_email_live_slice2.py` (20 KB, 492 lines)
- **Entry Points:**
  - Class: `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/read_email_task.py#L93-L121` (`ReadEmailTask`)
  - Execution: `ReadEmailTask(adapter, config: Optional[ReadEmailConfig]).run() -> ReadEmailResult`
- **Dependencies:** `cv2`, `numpy`, `time`, `os`, `enum`, `dataclasses`, `typing`, `gather_task.GatherFrame`
- **Shared Components:**
  - Imports `GatherFrame` directly from `gather_task.py`.
  - Reuses `patterns/Gather/frame_main_city_map_menu` and `patterns/Gather/frame_world_map_ready`.
  - Consumes visual assets from `patterns/ReadEmailTask/` (10 template/pickle pairs).
- **Observed Responsibility:**
  - Automates email checking and reward claiming across Slices 1, 2, and 3.
  - Accepts entry from either `MAIN_CITY` or `WORLD_MAP_READY`.
  - Detects `MAIL_BADGE` (red notification badge); returns `NO_UNREAD_MAIL` without clicking if absent.
  - Clicks Mail icon, verifies `MAIL_SCREEN` via "System" landmark.
  - Reward Gate: checks `REWARD_MAIL_AVAILABLE` (gift icon in mail list); if absent, presses ESC to neutral and returns `NO_REWARD_MAIL`.
  - Slice 2: clicks `...` (options dots button), verifies `MAIL_SELECTION_MODE`, clicks "Select All", verifies `MAIL_ALL_SELECTED` using HSV green pixel ratio of the checkmark box.
  - Slice 3: clicks "Read All + Claim All", detects `CONGRATULATIONS_REWARD` modal.
  - Note: Closing congratulations modal and returning to neutral is not yet implemented.
- **Evidence:** `read_email_task.py:1-464`, `test_read_email_task.py:1-1369`.

### 2.4. Quest Subsystem (Unimplemented)
- **Task Name:** `Quest Subsystem`
- **Source Files:** None (`quest_task.py` does not exist).
- **Test Files:** None.
- **Entry Points:** None.
- **Dependencies:** None.
- **Shared Components:** None.
- **Observed Responsibility:**
  - Raw visual captures exist in `new_parterns/screen_quest_daily_opened_chest_01.png` and `new_parterns/screen_quest_daily_reward_available_01.png`.
  - No Python code, state models, or test scripts exist in the repository.
- **Evidence:** Filesystem inspection; `grep_search` confirmed zero references in `.py` files.

### 2.5. Navigator Subsystem
- **Task Name:** `Navigator`
- **Source Files:** `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/aooutils/Navigator.py`
- **Test Files:**
  - `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/navigator_flow_test.py`
  - `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/template_test.py`
- **Entry Points:**
  - `Navigator.go_to_main_city() -> bool`
  - `Navigator.navigate_to(target_name) -> bool`
- **Dependencies:** `utils.py`, `cv2`, `pickle`, `time`, `patterns/Navigator/`
- **Shared Components:** `patterns/Navigator/` (`frame_main_city`, `frame_my_info`, `frame_ranking_globe`, `frame_ranking_nation`, `frame_event_menu`, `back_arrow_pattern.png`).
- **Observed Responsibility:**
  - Implements screen-to-screen navigation between main city and ranking frames.
  - Employs a back-arrow matching loop (`back_arrow_pos = (24, 17)`) to retreat to `main_city`.
  - Navigates forward from `main_city` to `my_info`, `event_menu`, `ranking_globe`, and `ranking_nation` by clicking pre-calibrated bounding boxes.
- **Evidence:** `aooutils/Navigator.py:1-145`, `NAVIGATOR_TEMPLATE_MEANING.md`, `NAVIGATOR_TEMPLATE_UPDATE.md`.

### 2.6. NationRankingScraper (Legacy Bot Subsystem)
- **Task Name:** `NationRankingScraper`
- **Source Files:** `file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/main.py`, `processRankingPage.py`, `processAllianceMembersPage.py`, `nation_ranking_processing.py`, `insert_rankings_to_db.py`, `clean_db.py`, `void_stats.py`, `report.py`, `pocGUI.py`, `web_gui.py`
- **Test Files:** `test_main_debug.py`
- **Entry Points:** `main.py:main()`, `pocGUI.py:main()`
- **Dependencies:** `pywinauto`, `EasyOCR` (`aooutils.ocr`), `OpenCV`, `sqlite3`, `pandas`, `higra`, `pyperclip`, `PIL`, `numpy`
- **Shared Components:** `utils.py`, `aooutils/ocr.py`, `aooutils/image.py`, `patterns/nation_ranking_*.png`, `patterns/alliance_members_frame*.png`, root `.pickle` ROI files.
- **Observed Responsibility:**
  - Legacy desktop scraping tool for BlueStacks: connects to emulator, scrolls ranking lists, segments cells, extracts commander/alliance data via EasyOCR, queries alliance member detail screens (BP, kills, losses, merit, officer), merges and stores in SQLite, and generates HTML reports.
- **Evidence:** `main.py`, `Readme.md`, `SOURCE_ANALYSIS.md`, `PORT_LDPLAYER_PLAN.md`.

---

## 3. Discovery B — Terminology & Domain Concepts Summary

Comprehensive terminology records are cataloged in `docs/bootstrap/terminology-candidates-v1.yaml`. Key highlights:

1. **`MAIN_CITY` (MULTIPLE_INTERPRETATIONS — UNRESOLVED):**
   - Distinct semantic meanings: (1) The home city screen view in the game client; (2) An individual player's city data entity in ranking tables and databases.
   - Distinct detection methods: `Navigator.py` detects it via `event_menu` icon or absence of back arrow; `gather_task.py` and `read_email_task.py` detect it via `main_city_map_menu` (bottom-left map button).
   - Safety rule applied: Must remain unresolved until User decision.

2. **`RESOURCE_BASE` (MULTIPLE_INTERPRETATIONS — UNRESOLVED):**
   - The literal string `RESOURCE_BASE` does not exist in the code base. Code uses `RESOURCE_SEARCH_BASE` for the search UI panel. It could mean: (1) an alias for the search panel; (2) a resource gathering node on the world map; (3) a player's resource base.
   - Safety rule applied: Must remain unresolved until User decision.

3. **`MONSTER_ACTION_MENU` (SUPPORTED_BY_TEST):**
   - Circular action menu that appears when a monster on the world map is selected. Negative test exists in `test_monster_task.py:216`, asset exists in `new_parterns/screen_monster_action_menu_01.png`, not yet implemented in `monster_task.py` Slice 1.

4. **`QUEUE_FULL` (VERIFIED_FROM_CODE):**
   - State and result enum in `gather_task.py:25, 43`, template `patterns/Gather/frame_queue_full.*`. Indicates all march queues are busy. Handled by ESC with safe-corner fallback.

5. **`HUMAN_ENTRY_WAIT` (VERIFIED_FROM_CODE):**
   - Passive waiting protocol defined in policies and test scripts (`test_gather_live_transitions.py:1486`, `capture_no_troops_template.py:5`) where the utility halts and allows a human operator to position the game to a required entry state before continuing. Strictly prohibited in production flows.

6. **`FORMATION` (VERIFIED_FROM_CODE):**
   - Troop and commander march preparation screen (`gather_formation` in GatherTask, `monster_formation` asset). Contains "Set Out" dispatch button.

7. **`SEARCH_FAILED` (VERIFIED_FROM_CODE):**
   - Temporary notification banner indicating no resource tile of requested level was found (`frame_resource_search_failed.*`).

8. **`WORLD_MAP_READY` (VERIFIED_FROM_CODE):**
   - Outside world map screen. In GatherTask and MonsterTask, verified via composite radar + castle check.

9. **`NO_TROOPS_AVAILABLE` (VERIFIED_FROM_CODE):**
   - State on formation screen detected via Recruit button landmark (`frame_no_troops_available.*`). Blocks dispatch and triggers immediate ESC recovery.

---

## 4. Discovery C — States Summary

Detailed state specifications are recorded in `docs/bootstrap/state-action-inventory-v1.yaml`. Discovered state categories:

- **World Navigation States:**
  - `MAIN_CITY`: Home city screen.
  - `WORLD_MAP_READY`: World map ready for actions (composite radar + castle).
- **Gathering Subsystem States:**
  - `RESOURCE_SEARCH_BASE`: Search panel open.
  - `RESOURCE_SEARCH_FAILED`: Search failed overlay banner.
  - `RESOURCE_ACTION_MENU`: Circular menu on found resource tile.
  - `GATHER_FORMATION`: March formation screen for gathering.
  - `QUEUE_FULL`: All march fleets deployed modal.
  - `NO_TROOPS_AVAILABLE`: Formation screen shows Recruit button.
- **Monster Subsystem States:**
  - `MONSTER_SEARCH_BASE`: Monster search panel (Auto-Kill landmark).
  - `MONSTER_SEARCH_FOUND`: Yellow target pointer/arrow acquired on world map.
  - `MONSTER_ACTION_MENU` (Candidate / Slice 2): Circular monster action menu.
- **Mail Subsystem States:**
  - `MAIL_SCREEN`: In-game mailbox screen ("System" landmark).
  - `MAIL_SELECTION_MODE`: Mail list in selection mode with bottom action bar.
  - `MAIL_ALL_SELECTED`: All emails selected (green checkmark verified by HSV analysis).
  - `CONGRATULATIONS_REWARD`: Reward modal dialog ("Congratulations, you got").
- **Legacy Navigation States:**
  - `MY_INFO`: Player avatar info screen (`ranking` landmark).
  - `RANKING_GLOBE`: Global ranking screen (`globe_ranking` landmark).
  - `RANKING_NATION`: Nation ranking screen (`nation_ranking` landmark).
  - `EVENT_MENU`: Event menu screen (`event_menu` landmark).

---

## 5. Discovery D — Actions Summary

Detailed action specifications are recorded in `docs/bootstrap/state-action-inventory-v1.yaml`. Key observed action categories:
- **Navigation Actions:** `OPEN_WORLD_MAP` (click map menu), `NAVIGATE_BACK_TO_MAIN_CITY` (back arrow loop), `NAVIGATE_TO` (Navigator forward clicks).
- **Search Actions:** `OPEN_RESOURCE_SEARCH` (click green radar), `SELECT_RESOURCE_TYPE`, `RESET_RESOURCE_LEVEL`, `SEARCH_GO`, `DECREASE_SEARCH_LEVEL`, `SELECT_MONSTER_REPORT` (hardcoded click), `INPUT_MONSTER_LEVEL` (`ctrl+a` + type + Enter).
- **Dispatch Actions:** `GATHER_RESOURCE_CLICK` (verified double click), `DISPATCH_MARCH_SET_OUT` (click set out).
- **Recovery Actions:** `RECOVER_QUEUE_FULL` (ESC + fallback corner click), `RECOVER_NO_TROOPS` (ESC + fallback corner click).
- **Mail Actions:** `OPEN_MAIL_SCREEN` (click mail icon), `ENTER_MAIL_SELECTION_MODE` (click `...`), `SELECT_ALL_MAILS` (click select all), `CLAIM_ALL_REWARDS` (click read all + claim all).

---

## 6. Discovery E — Visual Assets & Landmark Candidates Summary

Visual assets are cataloged in `docs/bootstrap/state-action-inventory-v1.yaml`. All are classified as either `LANDMARK_CANDIDATE` or `OBSERVED_ASSET`. No asset is marked `USER_CONFIRMED` as no explicit repository approval record exists.

- **`patterns/Gather/` (20 files):** Contains templates and normalized pickle boxes for radar, castle, search, search failed, action menu, queue full, formation, and no troops available.
- **`patterns/Monster/` (4 files):** Contains templates and pickle boxes for monster search base (Auto-Kill) and monster search found (yellow arrow).
- **`patterns/ReadEmailTask/` (20 files):** Contains templates and pickle boxes for mail badge, icon, screen, gift, dots, selection mode, select all, green check, read/claim all, and congratulations modal.
- **`patterns/Navigator/` (18 files):** Contains full screenshots (540x960) and normalized pickle boxes for main city, my info, ranking globe, ranking nation, event menu, and back arrow pattern.
- **`new_parterns/` (48 files):** Diagnostic screenshots and candidate templates for live testing, including quest daily screenshots (`screen_quest_daily_*.png`) and monster action menu (`screen_monster_action_menu_01.png`).

---

## 7. Discovery F — Shared Components Summary

Detailed component records are cataloged in `docs/bootstrap/component-inventory-v1.yaml`. Primary architectural findings:

1. **`ldplayer_adapter.py` / `LDPlayerAdapter`:**
   - Central emulator adapter connecting to LDPlayer 9 `RenderWindow` child handle (540x960).
   - Consumed by all modern tasks, live tests, and Navigator.
   - High shared risk; modifications affect the entire automation stack.

2. **`GatherFrame` (Architectural Coupling Smell):**
   - Defined in `gather_task.py:71-171`.
   - Directly imported by `monster_task.py` and `read_email_task.py`.
   - Coupling violation: `MonsterTask` and `ReadEmailTask` should not depend on `gather_task.py`. Needs extraction into a shared detection module (e.g. `aooutils.frame` or `aooutils.detector`).

3. **`patterns/Gather/` Shared Templates:**
   - Templates for `world_map_ready`, `world_map_castle`, and `main_city_map_menu` are stored under `patterns/Gather/` but are core world/city navigation landmarks consumed by other tasks.

4. **`utils.py` Legacy Dependencies:**
   - Monolithic utility retaining active imports of `pywinauto` and `win32api`.

---

## 8. Discovery G — Legacy Decisions Summary

1. **Adapter Pattern Adoption (`PORT_LDPLAYER_PLAN.md`):** CURRENTLY_SUPPORTED in modern tasks; pending for legacy scraper.
2. **Direct `RenderWindow` Capture (540x960) (`PORT_LDPLAYER_PLAN.md`, `ldplayer_adapter.py`):** CURRENTLY_SUPPORTED.
3. **Full Screenshot Frame Templates in Navigator (`NAVIGATOR_TEMPLATE_UPDATE.md`):** CURRENTLY_SUPPORTED for main city, my info, ranking globe, ranking nation.
4. **Composite Detection for `WORLD_MAP_READY` (`gather_task.py`, `monster_task.py`):** CURRENTLY_SUPPORTED in Gather and Monster tasks; omitted in ReadEmailTask.
5. **Clean-Base Guard Before Go (`gather_task.py`, `monster_task.py`):** CURRENTLY_SUPPORTED.
6. **HSV Green Checkmark Analysis (`read_email_task.py`):** CURRENTLY_SUPPORTED.
7. **BlueStacks Fixed Window 504x927 (`main.py`, `Readme.md`):** POSSIBLY_STALE (legacy BlueStacks only).

---

## 9. Discovery H — Application Integration Readiness Summary

Detailed readiness records are cataloged in `docs/bootstrap/application-readiness-v1.yaml`.
- All modern tasks (`GatherTask`, `MonsterTask`, `ReadEmailTask`) have clean config dataclasses and programmatic entry points (`run()`), returning structured Enum results.
- However, all modern tasks currently execute synchronously in blocking loops. None provide:
  - Stop mechanism / cancellation token.
  - Pause / resume controls.
  - Formal status query interface.
  - Event listener / progress callback interface (all output via `print()`).
- All modern tasks are classified as `NEEDS_LIFECYCLE_CONTRACT`.
- Legacy scraper (`NationRankingScraper`) is classified as `NEEDS_ADAPTER`.
- Quest Subsystem is classified as `UNKNOWN` (unimplemented).

---

## 10. Open Questions & Recommendations for AOZ Manager

A comprehensive registry of 8 unresolved questions is documented in `docs/bootstrap/unresolved-questions-v1.yaml`:
1. `UQ-001`: Semantic ambiguity and conflicting detection landmarks for `MAIN_CITY` (Authority: USER).
2. `UQ-002`: Semantic scope and canonical definition of `RESOURCE_BASE` (Authority: USER).
3. `UQ-003`: Module coupling: `GatherFrame` in `gather_task.py` imported by `MonsterTask` and `ReadEmailTask` (Authority: AOZ_MANAGER).
4. `UQ-004`: Quest Subsystem implementation status and roadmap (Authority: AOZ_MANAGER).
5. `UQ-005`: `WORLD_MAP_READY` landmark inconsistency (composite vs radar-only) (Authority: WORKER_AGENT).
6. `UQ-006`: Hardcoded click coordinates `(200, 100)` in `monster_task.py` (Authority: WORKER_AGENT).
7. `UQ-007`: Resolution notation discrepancies (540x960 vs 400x652) (Authority: DOC_AGENT_FURTHER_RESEARCH).
8. `UQ-008`: Definition of common Application Lifecycle Contract for Tasks (Authority: APPLICATION_INTEGRATION_AGENT).
