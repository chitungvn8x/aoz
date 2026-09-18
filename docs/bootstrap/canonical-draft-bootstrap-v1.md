# AOZ Phase 2D — Canonical Draft Knowledge Bootstrap Report

**Document ID:** `AOZ-REPORT-2D-V1`  
**Date:** 2026-09-17  
**Status:** DRAFT / CANONICAL DRAFT BASELINE  
**Author:** `aoz-doc-agent`  
**Primary Workspace:** `D:\Automation AI Tool\AOZ_ORCHESTRATION`  
**Active Branch:** `feature/multi-agent-bootstrap`  
**Execution Mode:** OFFLINE / DOCUMENTATION WRITE ONLY  
**Policy Compliance:** Policies 1 through 6 under `.agents/policies/`  
**Integrity Rule:** Zero records marked CONFIRMED; zero landmarks marked USER_CONFIRMED or VALIDATED; zero production code modifications; zero external worktree modifications.

---

## 1. Files Updated

The following 12 files were created or updated during Phase 2D:

### Canonical Registries (`docs/knowledge/`)
1. [`docs/knowledge/concepts.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/concepts.yaml) — Populated with 18 canonical concepts (status: `DRAFT`).
2. [`docs/knowledge/states.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/states.yaml) — Populated with 22 canonical runtime and UI states (status: `DRAFT`).
3. [`docs/knowledge/actions.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/actions.yaml) — Populated with 24 canonical actions (status: `DRAFT`).
4. [`docs/knowledge/landmarks.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/landmarks.yaml) — Populated with 32 visual landmarks (status: `PROPOSED`).
5. [`docs/knowledge/components.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/components.yaml) — Populated with 12 shared components and domain tasks (status: `DRAFT`).
6. [`docs/knowledge/terminology_aliases.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/terminology_aliases.yaml) — Populated with 20 terminology alias mappings.

### Architecture Decision Records (`docs/adr/`)
7. [`docs/adr/ADR-0001-multi-agent-orchestration.md`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0001-multi-agent-orchestration.md) — AOZ Multi-Agent Development Orchestration Architecture (status: `PROPOSED`).
8. [`docs/adr/ADR-0002-structured-documentation-quality-gate.md`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0002-structured-documentation-quality-gate.md) — Structured Documentation and Knowledge Registries as a Development Quality Gate (status: `PROPOSED`).
9. [`docs/adr/ADR-0003-fail-closed-live-test-safety.md`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0003-fail-closed-live-test-safety.md) — Fail-Closed Live Test Policy and HUMAN ENTRY WAIT Safety Model (status: `PROPOSED`).
10. [`docs/adr/ADR-0004-git-worktree-isolation.md`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0004-git-worktree-isolation.md) — Git Worktree Isolation and integration/aoz Integration Model (status: `PROPOSED`).
11. [`docs/adr/ADR-0005-task-programmatic-application-integration.md`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0005-task-programmatic-application-integration.md) — Programmatic Application Integration Contracts for AOZ Tasks (status: `PROPOSED`).

### Bootstrap Milestone Report (`docs/bootstrap/`)
12. [`docs/bootstrap/canonical-draft-bootstrap-v1.md`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/bootstrap/canonical-draft-bootstrap-v1.md) — Exactly this Phase 2D canonical draft bootstrap milestone report.

---

## 2. Number of DRAFT Concepts Created: 18

All 18 concepts were classified as `READY_FOR_CANONICAL_DRAFT` in Phase 2C and hold status `DRAFT` in [`docs/knowledge/concepts.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/concepts.yaml):

1. **`MAIN_CITY_UI`** — The primary inner city screen view in the game client; verified via bottom-left `map_menu` landmark; distinct from database player stronghold.
2. **`PLAYER_CITY`** — An individual player account stronghold profile within a Nation realm, tracking Level (1–38), BP, Kills, Losses, and Merit.
3. **`WORLD_MAP_CITY_NODE`** — The physical visual stronghold graphic at coordinates (X, Y) on the world map grid, co-detecting `WORLD_MAP_READY`.
4. **`RESOURCE_SEARCH_BASE`** — The opened resource search dialog on the world map; verified via `frame_resource_search.png`.
5. **`WORLD_MAP_READY`** — The global wilderness map screen ready to accept interactions; requires radar + castle composite detection.
6. **`FORMATION`** — The march configuration screen for assigning troops, officers, and commanders prior to dispatching with 'Set Out'.
7. **`QUEUE_FULL`** — System modal dialog indicating all fleet march slots are dispatched; recovered via ESC key.
8. **`NO_TROOPS_AVAILABLE`** — Condition on formation screen where available troops are zero, displaying a 'Recruit' button; aborts fail-closed via ESC.
9. **`SEARCH_FAILED`** — Transient notification banner overlay indicating no resource tile matching search criteria was found within radius.
10. **`HUMAN_ENTRY_WAIT`** — Controlled passive diagnostic pause protocol (max 120s) for manual positioning; strictly forbidden in production.
11. **`IN_GAME_MAIL`** — The in-game messaging interface containing system notifications, reward packages, and battle reports.
12. **`RESOURCE_TYPE`** — Standard taxonomy of 5 gatherable world map resources: `farmstead`, `oil_field`, `steel_mill`, `mineral_mine`, `gold_mine`.
13. **`STRONGEST_COMMANDER`** — Bi-weekly cross-nation competitive tournament tracking Gathering, Building, Monster Killing, and Void/Kill Event phases.
14. **`NATION`** — Distinct game server / realm instance (e.g. World 385, Nation 520) hosting player cities and alliances.
15. **`ALLIANCE`** — Collaborative player guild / clan entity containing member rank hierarchy (R1 to R5/Leader).
16. **`BATTLE_POWER`** — Scalar combat strength score of a player account or alliance, read via `ReaderLargeNumbers` OCR.
17. **`MERIT`** — Warfare casualty and combat experience score governing player military rank, read via `ReaderMeritProgression` OCR.
18. **`LUXURIOUSNESS`** — City aesthetic and development score read from player profile via `ReaderLuxuriousness` OCR.

---

## 3. Number of DRAFT States Created: 22

All 22 states hold status `DRAFT` in [`docs/knowledge/states.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/states.yaml):

1. **`MAIN_CITY`** — Home city view detected via `MAIN_CITY_MAP_MENU` landmark.
2. **`WORLD_MAP_READY`** — Global map view detected via composite `WORLD_MAP_RADAR` and `WORLD_MAP_CASTLE`.
3. **`RESOURCE_SEARCH_BASE`** — Resource search dialog open; detected via `RESOURCE_SEARCH_PANEL`.
4. **`RESOURCE_SEARCH_FAILED`** — Search failure overlay banner detected via `RESOURCE_SEARCH_FAILED_BANNER`.
5. **`RESOURCE_ACTION_MENU`** — World map tile popup menu detected via `RESOURCE_ACTION_GATHER_BUTTON`.
6. **`GATHER_FORMATION`** — Gather march formation screen detected via `QUEST_GROWTH_CLAIM_BUTTON` / formation frame.
7. **`QUEUE_FULL`** — Dispatched fleet limit modal detected via `QUEUE_FULL_MODAL`.
8. **`NO_TROOPS_AVAILABLE`** — Formation screen recruit state detected via `NO_TROOPS_RECRUIT_BUTTON`.
9. **`MONSTER_SEARCH_BASE`** — Monster search panel open; detected via `MONSTER_SEARCH_AUTO_KILL`.
10. **`MONSTER_SEARCH_FOUND`** — Located monster on world map detected via `MONSTER_SEARCH_FOUND_ARROW`.
11. **`MAIL_SCREEN`** — In-game mailbox screen detected via `MAIL_SCREEN_SYSTEM_HEADER`.
12. **`MAIL_SELECTION_MODE`** — Mail action bar active detected via `MAIL_SELECT_ALL_BUTTON`.
13. **`MAIL_ALL_SELECTED`** — All mail items marked; detected via `MAIL_GREEN_CHECKMARK` HSV ratio analysis.
14. **`QUEST_DAILY`** — Daily quest screen detected via `QUEST_DAILY_HEADER`.
15. **`QUEST_GROWTH`** — Growth quest screen detected via `QUEST_GROWTH_HEADER_ACTIVE`.
16. **`REWARD_POPUP`** — Shared modal reward dialog ('Congratulations, you got') detected via `REWARD_CONGRATULATIONS_POPUP`.
17. **`DAILY_CHEST_OPENED`** — Claimed milestone chest graphic detected via `QUEST_DAILY_CHEST_OPENED`.
18. **`DAILY_CHEST_CLOSED`** — Unopened milestone chest graphic detected via `QUEST_DAILY_CHEST_CLOSED`.
19. **`MY_INFO`** — Commander profile panel detected via `NAVIGATOR_MY_INFO_RANKING`.
20. **`RANKING_GLOBE`** — Top-level ranking selection menu detected via `NAVIGATOR_RANKING_GLOBE`.
21. **`RANKING_NATION`** — Nation ranking category hub detected via `NAVIGATOR_RANKING_NATION`.
22. **`EVENT_MENU`** — Promotional events screen detected via `NAVIGATOR_EVENT_MENU`.

---

## 4. Number of DRAFT Actions Created: 24

All 24 actions hold status `DRAFT` in [`docs/knowledge/actions.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/actions.yaml):

1. **`OPEN_WORLD_MAP`** — Clicks `map_menu` in Main City to enter World Map.
2. **`OPEN_RESOURCE_SEARCH`** — Clicks green radar icon on World Map to open search dialog.
3. **`SELECT_RESOURCE_TYPE`** — Clicks designated resource category tab.
4. **`RESET_RESOURCE_LEVEL`** — Clicks level increase button up to 5x to reset search level to 6.
5. **`SEARCH_GO`** — Clicks 'Go' button on search panel to initiate map scanning.
6. **`DECREASE_SEARCH_LEVEL`** — Clicks level decrease button to decrement search level following failure.
7. **`GATHER_RESOURCE_CLICK`** — Verified double-click routine on Gather button in resource action menu.
8. **`DISPATCH_MARCH_SET_OUT`** — Clicks 'Set Out' button on formation screen to launch fleet.
9. **`RECOVER_QUEUE_FULL`** — Sends ESC key with safe-corner fallback (10, 10) to dismiss Queue Full modal.
10. **`RECOVER_NO_TROOPS`** — Sends ESC key to abort march on No Troops Available without clicking Recruit.
11. **`SELECT_MONSTER_REPORT`** — Selects Monster Report tab via dynamic template matching with swipe retry.
12. **`INPUT_MONSTER_LEVEL`** — Types desired target monster level into search input field.
13. **`OPEN_MAIL_SCREEN`** — Clicks mail button in bottom HUD toolbar.
14. **`ENTER_MAIL_SELECTION_MODE`** — Clicks '...' options button in mail screen.
15. **`SELECT_ALL_MAILS`** — Clicks 'Select All' button on mail selection action bar.
16. **`CLAIM_ALL_REWARDS`** — Clicks 'Read All + Claim All' button to batch-collect mail rewards.
17. **`OPEN_QUEST_SCREEN`** — Clicks 'Quest' button in bottom HUD toolbar.
18. **`CLICK_DAILY_CHEST`** — Clicks eligible unopened daily quest milestone chest.
19. **`DISMISS_REWARD_POPUP`** — Sends ESC key to dismiss 'Congratulations, you got' dialog and verifies return state.
20. **`SWITCH_TO_GROWTH_TAB`** — Clicks Growth Quest tab header to switch quest views.
21. **`EXECUTE_GROWTH_CLAIM`** — Clicks topmost visible green 'Claim' button in expanded Growth group.
22. **`EXPAND_GROWTH_GIFT_GROUP`** — Clicks gift reward icon on collapsed Growth group accordion.
23. **`NAVIGATE_BACK_TO_MAIN_CITY`** — Repeatedly clicks back arrow at (24, 17) up to 10x until Main City is restored.
24. **`NAVIGATE_TO`** — Forward screen transition across UI navigation graph via ROI clicks.

---

## 5. Number of PROPOSED Landmarks Created: 32

All 32 landmarks hold status `PROPOSED` in [`docs/knowledge/landmarks.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/landmarks.yaml). None are marked `USER_CONFIRMED` or `VALIDATED`:

1. `MAIN_CITY_MAP_MENU` (`patterns/Gather/frame_main_city_map_menu.png`)
2. `WORLD_MAP_RADAR` (`patterns/Gather/frame_world_map_ready.png`)
3. `WORLD_MAP_CASTLE` (`patterns/Gather/frame_world_map_castle.png`)
4. `RESOURCE_SEARCH_PANEL` (`patterns/Gather/frame_resource_search.png`)
5. `RESOURCE_SEARCH_FAILED_BANNER` (`patterns/Gather/frame_resource_search_failed.png`)
6. `RESOURCE_ACTION_GATHER_BUTTON` (`patterns/Gather/frame_resource_action_menu.png`)
7. `QUEUE_FULL_MODAL` (`patterns/Gather/frame_queue_full.png`)
8. `NO_TROOPS_RECRUIT_BUTTON` (`patterns/Gather/frame_no_troops_available.png`)
9. `MONSTER_SEARCH_AUTO_KILL` (`patterns/Monster/frame_monster_search_base.png`)
10. `MONSTER_SEARCH_FOUND_ARROW` (`patterns/Monster/frame_monster_search_found.png`)
11. `MONSTER_REPORT_TAB_ICON` (`patterns/Monster/monster_report_icon.png` from `feature/monster-task`)
12. `MAIL_NOTIFICATION_BADGE` (`patterns/ReadEmailTask/frame_mail_badge.png`)
13. `MAIL_SCREEN_SYSTEM_HEADER` (`patterns/ReadEmailTask/frame_mail_screen.png`)
14. `MAIL_REWARD_GIFT_ICON` (`patterns/ReadEmailTask/frame_mail_gift.png`)
15. `MAIL_SELECTION_OPTIONS_BUTTON` (`patterns/ReadEmailTask/frame_mail_dots_button.png`)
16. `MAIL_SELECT_ALL_BUTTON` (`patterns/ReadEmailTask/frame_mail_select_all.png`)
17. `MAIL_GREEN_CHECKMARK` (`patterns/ReadEmailTask/frame_mail_green_check.png`)
18. `MAIL_READ_CLAIM_ALL_BUTTON` (`patterns/ReadEmailTask/frame_mail_read_all_claim_all.png`)
19. `REWARD_CONGRATULATIONS_POPUP` (Shared dialog `patterns/ReadEmailTask/` & `AOZ_QUEST/patterns/Quest/`)
20. `QUEST_BOTTOM_BAR_BUTTON` (`AOZ_QUEST/patterns/Quest/template_quest_button.png`)
21. `QUEST_DAILY_HEADER` (`AOZ_QUEST/patterns/Quest/template_quest_daily.png`)
22. `QUEST_DAILY_CHEST_CLOSED` (`AOZ_QUEST/patterns/Quest/template_daily_chest_closed_small.png`)
23. `QUEST_DAILY_CHEST_OPENED` (`AOZ_QUEST/patterns/Quest/template_daily_chest_opened_small.png`)
24. `QUEST_GROWTH_TAB_INACTIVE` (`AOZ_QUEST/patterns/Quest/template_growth_tab_action.png`)
25. `QUEST_GROWTH_HEADER_ACTIVE` (`AOZ_QUEST/patterns/Quest/template_quest_growth.png`)
26. `QUEST_GROWTH_GIFT_ICON` (`AOZ_QUEST/patterns/Quest/template_growth_group_has_reward.png`)
27. `QUEST_GROWTH_CLAIM_BUTTON` (`AOZ_QUEST/patterns/Quest/template_growth_claim_action.png`)
28. `NAVIGATOR_BACK_ARROW` (`patterns/Navigator/back_arrow_pattern.png`)
29. `NAVIGATOR_MY_INFO_RANKING` (`patterns/Navigator/frame_my_info.png`)
30. `NAVIGATOR_RANKING_GLOBE` (`patterns/Navigator/frame_ranking_globe.png`)
31. `NAVIGATOR_RANKING_NATION` (`patterns/Navigator/frame_ranking_nation.png`)
32. `NAVIGATOR_EVENT_MENU` (`patterns/Navigator/frame_event_menu.png`)

---

## 6. Number of DRAFT Components Created: 12

All 12 components hold status `DRAFT` in [`docs/knowledge/components.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/components.yaml):

1. **`LDPlayerAdapter`** (`ldplayer_adapter.py`) — Low-level Win32 ctypes bridge to LDPlayer 9 emulator (540x960 canvas).
2. **`EmulatorAdapterInterface`** (`emulator_adapter.py`) — Abstract emulator interface decoupling automation logic from backend.
3. **`GatherTask`** (`gather_task.py`) — Autonomous world map resource gathering state machine.
4. **`MonsterTask`** (`monster_task.py`) — Autonomous monster search and target acquisition state machine.
5. **`ReadEmailTask`** (`read_email_task.py`) — Autonomous mailbox checking and batch reward collection state machine.
6. **`QuestTask`** (`AOZ_QUEST/quest_task.py`) — Autonomous Daily and Growth quest reward processing state machine.
7. **`Navigator`** (`aooutils/Navigator.py`) — Screen transition graph navigator between top-level UI states.
8. **`NationRankingScraper`** (`main.py`, `processRankingPage.py`, `processAllianceMembersPage.py`) — Legacy data scraper and SQLite ingestion pipeline.
9. **`SharedNavigationTemplates`** (`patterns/Gather/*`) — Shared navigation template and pickle assets.
10. **`OCRSuite`** (`aooutils/ocr.py`) — Specialized EasyOCR readers (numbers, text, ranks, merit, luxuriousness).
11. **`ImageProcessingHelpers`** (`aooutils/image.py`) — Low-level OpenCV pattern matching, rescaling, and padding helpers.
12. **`ConfigurationStore`** (`conf.json`, `emulator_config.json`) — Flat JSON environment and emulator configuration store.

---

## 7. Alias Mappings Added: 20

All 20 alias mappings are formalized in [`docs/knowledge/terminology_aliases.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/knowledge/terminology_aliases.yaml):

1. `RESOURCE_BASE` -> `RESOURCE_SEARCH_BASE` (`DOCUMENTATION_ONLY_TERM`)
2. `MAIN_CITY` -> `MAIN_CITY_UI` (`DOMAIN_SYNONYM`)
3. `city` -> `PLAYER_CITY` (`CONTEXTUAL_OVERLOAD`)
4. `main_city` -> `MAIN_CITY_UI` (`CODE_SYMBOL`)
5. `world_map` -> `WORLD_MAP_READY` (`DOMAIN_SYNONYM`)
6. `resource_search` -> `RESOURCE_SEARCH_BASE` (`CODE_SYMBOL`)
7. `email` -> `IN_GAME_MAIL` (`DOMAIN_SYNONYM`)
8. `mail` -> `IN_GAME_MAIL` (`DOMAIN_SYNONYM`)
9. `gather_formation` -> `FORMATION` (`CODE_SYMBOL`)
10. `all_queues_busy` -> `QUEUE_FULL` (`DOMAIN_SYNONYM`)
11. `no_troops` -> `NO_TROOPS_AVAILABLE` (`DOMAIN_SYNONYM`)
12. `human_entry_wait` -> `HUMAN_ENTRY_WAIT` (`DOMAIN_SYNONYM`)
13. `WAITING_USER_ENTRY` -> `HUMAN_ENTRY_WAIT` (`CODE_SYMBOL`)
14. `SC` -> `STRONGEST_COMMANDER` (`DOMAIN_SYNONYM`)
15. `void_event` -> `STRONGEST_COMMANDER` (`DOMAIN_SYNONYM`)
16. `BP` -> `BATTLE_POWER` (`DOMAIN_SYNONYM`)
17. `commander_merit` -> `MERIT` (`DOMAIN_SYNONYM`)
18. `luxuriousness` -> `LUXURIOUSNESS` (`CODE_SYMBOL`)
19. `guild` -> `ALLIANCE` (`DOMAIN_SYNONYM`)
20. `server` -> `NATION` (`DOMAIN_SYNONYM`)

---

## 8. ADRs Created: 5

All 5 foundational Architecture Decision Records were drafted with status `PROPOSED` under [`docs/adr/`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/):

- [`ADR-0001: AOZ Multi-Agent Development Orchestration Architecture`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0001-multi-agent-orchestration.md)
- [`ADR-0002: Structured Documentation and Knowledge Registries as a Development Quality Gate`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0002-structured-documentation-quality-gate.md)
- [`ADR-0003: Fail-Closed Live Test Policy and HUMAN ENTRY WAIT Safety Model`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0003-fail-closed-live-test-safety.md)
- [`ADR-0004: Git Worktree Isolation and integration/aoz Integration Model`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0004-git-worktree-isolation.md)
- [`ADR-0005: Programmatic Application Integration Contracts for AOZ Tasks`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/adr/ADR-0005-task-programmatic-application-integration.md)

---

## 9. Items Deliberately Not Canonicalized

In accordance with Phase 2C authoritative review classifications, the following candidate items were **not** promoted to canonical registries:

1. **`RESOURCE_BASE`** (`DO_NOT_CANONICALIZE` as concept):
   - *Rationale:* Systematic analysis confirmed zero occurrences in Python source code. The universal code symbol is `RESOURCE_SEARCH_BASE`. Formalized strictly as a documentation alias in `terminology_aliases.yaml`.
2. **`GROWTH_LOOP_MAX`** (`DO_NOT_CANONICALIZE` as concept):
   - *Rationale:* Classified as a technical guardrail constant (`GROWTH_LOOP_MAX = 200`) within Worker implementation scope, not a game domain concept.
3. **`MONSTER_ACTION_MENU`** (`NEEDS_WORKER_REVIEW`):
   - *Rationale:* Not yet implemented in `MonsterGameState` enum in production code; exists only as negative unit test and uncommitted template. Retained as an unresolved reference under `MONSTER_SEARCH_FOUND`.
4. **`ANDROID_SHELL_INPUT`** (`NEEDS_APPLICATION_REVIEW`):
   - *Rationale:* Feature-local capability on `feature/monster-task`; pending Manager review during integration. Not promoted to standard adapter concept.
5. **`MAIN_CITY_EVENT_MENU`** (`DO_NOT_CANONICALIZE` as primary landmark):
   - *Rationale:* Fragile seasonal event banner landmark in legacy Navigator; deprecated as primary in favor of unanimous modern consensus landmark `map_menu`.
6. **`SharedFrameService`** (`NEEDS_MANAGER_DECISION`):
   - *Rationale:* Extraction of unified Frame engine from `gather_task.py` is pending Manager architectural decision MD-001 in Phase 3.
7. **`LegacyUtils`** (`DO_NOT_CANONICALIZE` as component):
   - *Rationale:* Legacy monolith scheduled for modularization and retirement; excluded from canonical component baseline.

---

## 10. Manager Decisions Still Pending

The following 5 Manager decisions (L1 authority) remain scheduled for Phase 3:

- **MD-001:** Extraction of Unified Frame Service (`aooutils.vision.frame`) to eliminate module coupling between `gather_task.py`, `monster_task.py`, and `read_email_task.py`.
- **MD-002:** Consolidation of Duplicate Reward Modal Templates between `patterns/ReadEmailTask/` and `AOZ_QUEST/patterns/Quest/` into a shared `REWARD_POPUP` asset.
- **MD-003:** Harmonization of `WORLD_MAP_READY` Detection Architecture across all tasks to the composite (radar + castle) detector.
- **MD-004:** Adoption of Android ADB Shell Input as a shared capability in baseline `LDPlayerAdapter`.
- **MD-005:** Formalization of `map_menu` as the canonical landmark for `MAIN_CITY` and formal deprecation of `event_menu` in `aooutils/Navigator.py`.

---

## 11. Application Integration Items Still Pending

The following 3 application integration contracts remain assigned to `Application Integration Agent` for Phase 3:

- **AI-001:** Task Lifecycle Interface Contract (`TaskInterface` / `TaskRunner`, stop/cancellation tokens, telemetry status polling, structured progress event callbacks).
- **AI-002:** Task Entry State and Workflow Navigation Contracts (evaluating QuestTask adaptive entry from World Map vs pre-navigation by orchestrator).
- **AI-003:** Headless `NationRankingScraper` Decoupling Architecture (decoupling scraper logic from Tkinter GUI and PyWinAuto for background execution).

---

## 12. Worker Reviews Still Pending

The following 3 implementation items remain assigned to respective Worker Agents (L0 scope):

- **WR-001 (MonsterTask Agent):** Validate dynamic template matching and row swipe retry unit test coverage in `test_monster_task.py` (112 KB) prior to integration merge.
- **WR-002 (QuestTask Agent):** Add optional user configurability to `GROWTH_LOOP_MAX` via `QuestConfig` dataclass while preserving technical guardrail.
- **WR-003 (ReadEmailTask Agent):** Implement ESC modal dismissal and post-condition verification in `ReadEmailTask` Slice 3 following claim-all execution.

---

## 13. User Decisions Required Now

Applying the strict four-part authority filter:
1. Does repository evidence fail to resolve the question? No.
2. Does an accepted decision or established implementation resolve it? Yes.
3. Does the issue change business scope, unique landmark identity, safety rules, or produce irreversible changes? No.
4. Can the issue safely be handled by Manager, Worker, Doc Agent, or Application Integration Agent? Yes.

**Conclusion:**  
`USER_DECISIONS_REQUIRED_NOW: []` (Zero).  
No issue requires immediate User escalation. All remaining items fall within Manager, Application Integration, or Worker authority.

---

## 14. Recommended Next Phase

With the canonical DRAFT knowledge baseline fully established and validated, the recommended next phase is:  
**AOZ PHASE 3 — MULTI-AGENT INTEGRATION & APPLICATION CONTRACT DEFINITION**

Phase 3 priority sequence:
1. **Phase 3A:** Application Integration Agent defines `TaskInterface` lifecycle schema and progress event specifications (AI-001).
2. **Phase 3B:** AOZ Manager authorizes extraction of unified `Frame` service (MD-001) and asset consolidation (MD-002).
3. **Phase 3C:** Git Manager coordinates preflight verification and three-way integration merges of `feature/quest-task` and `feature/monster-task` into `integration/aoz`.
4. **Phase 3D:** Worker Agents implement required follow-ups (WR-001, WR-002, WR-003) and adopt unified Frame service.
5. **Phase 3E:** Doc Agent verifies `DOC_CHECK PASS` across all integrated subsystems.
