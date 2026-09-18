# ADR-0005: Programmatic Application Integration Contracts for AOZ Tasks

- **ID:** ADR-0005
- **Title:** Programmatic Application Integration Contracts for AOZ Tasks
- **Status:** PROPOSED
- **Date:** 2026-09-17
- **Authors:** aoz-doc-agent
- **Supersedes:** None
- **Superseded By:** None

---

## 1. Context

All modern automation tasks in the AOZ repository (`GatherTask`, `MonsterTask`, `ReadEmailTask`, `QuestTask`, `NationRankingScraper`) originated as standalone command-line scripts. Phase 2B and 2C analysis (`docs/bootstrap/application-readiness-v1.yaml` and `authoritative-review-v1.md` Section 11) identified that across all tasks:
1. Entry execution is synchronous and blocking: each task executes a `run()` loop that occupies the thread until completion or error.
2. No stop mechanisms or cancellation tokens exist: once launched, a task cannot be gracefully halted from outside without killing the process or emulator.
3. Telemetry and progress reporting rely primarily on console stdout prints (`print()`), offering no structured event callbacks for a UI or external supervisor.
4. Pause and resume capabilities are completely absent.
5. The legacy ranking scraper is tightly coupled to Tkinter GUI and PyWinAuto, preventing headless scheduled execution.

To integrate these standalone scripts into a cohesive desktop application, background daemon, or multi-instance orchestrator, they must adhere to a standardized programmatic application contract.

---

## 2. Decision Candidate

Mandate that all AOZ automation tasks support a standardized **Programmatic Application Contract** defined and governed by the `Application Integration Agent`:

1. **`TaskInterface` Specification:**
   - Every domain task must implement a standard abstract interface (e.g. `TaskInterface` or be wrapped by a `TaskRunner`).
   - Standalone CLI execution (`python gather_task.py`) must remain supported as a thin, non-intrusive wrapper over the underlying programmatic task.

2. **Standard Contract Domains:**
   - **Configuration Contract:** Tasks must accept strongly-typed configuration dataclasses (e.g. `GatherConfig`, `QuestConfig`, `MonsterConfig`, `EmailConfig`) with validation on entry.
   - **Lifecycle Contract:** Non-blocking execution support, accepting an explicit `CancellationToken` / `stop_requested` flag checked at every state loop iteration.
   - **Status Interface:** Expose structured read-only telemetry properties (current state, active cycle count, elapsed duration, last error).
   - **Event Interface:** Structured event emitter callbacks (`on_state_change`, `on_progress`, `on_item_collected`, `on_error`) allowing GUI progress bars and log panels to subscribe.
   - **Result Contract:** Consistent return types utilizing enum values and structured summary dataclasses across all tasks.
   - **Error Contract:** Standardized categorization of fatal errors (e.g. emulator disconnected, account barred) versus recoverable errors (e.g. queue full, search timeout).
   - **Cross-Task Dependencies:** Explicit declaration of predecessor state requirements (e.g. `MAIN_CITY` vs `WORLD_MAP_READY`) and shared lock constraints.

3. **Headless Scraper Decoupling:**
   - `NationRankingScraper` must decouple business extraction logic from Tkinter GUI widgets and pywinauto, exposing a clean programmatic runner.

---

## 3. Evidence / Approved Design Basis

- `.agents/policies/documentation-policy.md` (Section 18: Application Integration Knowledge).
- `docs/bootstrap/application-readiness-v1.yaml` (Documenting lifecycle gaps across all 6 subsystems).
- Phase 2C Authoritative Review (`docs/bootstrap/authoritative-review-v1.md` Section 11: Special Review I).
- Items AI-001, AI-002, and AI-003 in `docs/bootstrap/authority-resolution-v1.yaml`.

---

## 4. Consequences

### Positive
- Enables rich desktop GUI development (progress meters, start/stop buttons, queue monitors, multi-instance tabs).
- Allows external orchestrators to chain tasks sequentially (e.g. `ReadEmailTask` -> `QuestTask` -> `GatherTask`) with clean error boundaries.
- Graceful cancellation prevents orphaned fleet marches or half-claimed quest groups upon abort.

### Negative / Trade-offs
- Requires refactoring task execution loops to periodically inspect cancellation flags and emit events.
- Additional test coverage needed to validate lifecycle hooks (cancel during formation, cancel during search).

---

## 5. Affected Agents

- Application Integration Agent (`aoz-app-agent`)
- AOZ Manager
- All Worker Agents (`aoz-worker-*`)

---

## 6. Affected Tasks or Components

- `GatherTask`
- `MonsterTask`
- `ReadEmailTask`
- `QuestTask`
- `Navigator`
- `NationRankingScraper`

---

## 7. Related Policies

- `.agents/policies/documentation-policy.md`
- `.agents/policies/task-state-policy.md`
- `.agents/policies/authority-policy.md`

---

## 8. Open Implementation Questions

1. Choosing between threading (worker threads with cancellation events) versus Python `asyncio` for the task execution runtime.
2. Standardizing the JSON schema for progress event payloads emitted to the GUI layer.
