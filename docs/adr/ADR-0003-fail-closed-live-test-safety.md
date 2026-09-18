# ADR-0003: Fail-Closed Live Test Policy and HUMAN ENTRY WAIT Safety Model

- **ID:** ADR-0003
- **Title:** Fail-Closed Live Test Policy and HUMAN ENTRY WAIT Safety Model
- **Status:** PROPOSED
- **Date:** 2026-09-17
- **Authors:** aoz-doc-agent
- **Supersedes:** None
- **Superseded By:** None

---

## 1. Context

Game automation interacts directly with live game state running inside an Android emulator (LDPlayer 9). In a persistent multiplayer online strategy game such as Age of Origins, unauthorized, erroneous, or speculative interactions can cause permanent and irreversible damage:
1. Accidental expenditure of premium currency (Bio-caps / Gems), resource tokens, or speedups.
2. Inadvertent fleet dispatch resulting in catastrophic troop loss during Kill Events or attacking superior players.
3. Unintended alliance actions (leaving an alliance, demoting members, or declaring war).
4. Runaway click loops caused by misidentified visual screens or lagging emulator frames.

Historically, ad-hoc test scripts lacked formal safety constraints and occasionally attempted blind recovery clicks on unrecognized screens.

---

## 2. Decision Candidate

Adopt a strict **fail-closed live test safety policy** and a formalized **HUMAN ENTRY WAIT** protocol across all automation tasks:

1. **Fail-Closed Execution Model:**
   - Every task state machine must declare its required valid entry states (e.g. `MAIN_CITY` or `WORLD_MAP_READY`).
   - If the game client is not in a verified, expected state, automation must immediately abort without performing speculative clicks.
   - On unknown screens or unrecognized modal dialogs, the agent must send safe escape keypresses (`ESC`) or abort to idle; it must never click unknown dialog buttons (e.g. never click 'Recruit' or 'Confirm' blind).
   - All state transitions must enforce timeout guardrails and maximum retry counters (e.g. `MAX_BACK_CLICKS = 10`, `GROWTH_LOOP_MAX = 200`).

2. **`HUMAN_ENTRY_WAIT` Protocol:**
   - A controlled operational state used exclusively during live diagnostic and template calibration procedures.
   - The automated agent passively pauses and emits zero inputs (mouse or keyboard) to the emulator window.
   - A human operator is granted a strictly bounded window (maximum 120 seconds) to manually position the game client to a required test state.
   - If the operator fails to position the game or verify readiness before the timeout expires, the test runner aborts fail-closed.
   - **Strict Invariant:** `HUMAN_ENTRY_WAIT` is strictly prohibited during unattended production execution.

---

## 3. Evidence / Approved Design Basis

- `.agents/policies/live-test-policy.md` (Governing all emulator and game interactions).
- `.agents/policies/task-state-policy.md` (Section on `WAITING_USER_ENTRY`).
- Proven safe implementations in codebase:
  - `gather_task.py`: `_handle_no_troops()` aborts immediately via ESC rather than clicking Recruit.
  - `test_gather_live_transitions.py`: lines 1486-1500 practicing safe passive human entry waits.
  - `AOZ_QUEST/quest_task.py`: lines 1041-1046 aborting with `TRANSITION_FAILED` if entry state is not `MAIN_CITY`.

---

## 4. Consequences

### Positive
- Completely eliminates the risk of account damage, resource waste, or unwanted military conflicts during automated runs.
- Prevents infinite loops and runaway click storms caused by emulator lag or visual mismatch.
- Enables safe human-in-the-loop diagnostics without compromising production safety.

### Negative / Trade-offs
- Tasks fail more frequently when encountering unexpected transient dialogs (e.g. game promotion banners), requiring explicit modal dismissal handlers.
- Slower initial test execution due to strict post-condition visual verification after every action.

---

## 5. Affected Agents

- Worker Agents (`aoz-worker-*`)
- Application Integration Agent (`aoz-app-agent`)
- AOZ Manager

---

## 6. Affected Tasks or Components

- `LDPlayerAdapter`
- `GatherTask`
- `MonsterTask`
- `ReadEmailTask`
- `QuestTask`
- `Navigator`
- All live test suites (`test_*_live*.py`)

---

## 7. Related Policies

- `.agents/policies/live-test-policy.md`
- `.agents/policies/task-state-policy.md`
- `.agents/policies/authority-policy.md`

---

## 8. Open Implementation Questions

1. Designing an automated visual watchdog service that monitors emulator frame differentials and aborts if mouse actions loop without UI state changes.
2. Standardizing GUI prompt and desktop notification hooks for `HUMAN_ENTRY_WAIT` calibration runs.
