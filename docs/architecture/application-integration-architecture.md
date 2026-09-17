# AOZ Application Integration Architecture V1

## Purpose & Scope

This document specifies the architectural foundation governing how domain automation tasks in AOZ Automation interface with external software runtimes, desktop user interfaces (GUI), background execution daemons, and multi-task schedulers.

The **AOZ Application Integration Agent** (`aoz-application-integration-agent`) owns this boundary. It defines the formal programmatic contracts, deterministic lifecycle state machine, real-time telemetry events, and standardized execution results necessary to decouple Worker automation logic from the software layers that invoke and observe it.

---

## 1. Why the Application Integration Agent Exists

Historically, automation tasks in the AOZ repository (`GatherTask`, `MonsterTask`, `ReadEmailTask`, `QuestTask`) evolved as standalone command-line scripts. While effective for isolated developer testing, they exhibit fundamental limitations when integrated into a modern desktop application or multi-task automation pipeline:

1. **Synchronous Blocking Execution:** Tasks run in blocking loops on the main calling thread. Calling `task.run()` occupies execution indefinitely without yielding control.
2. **Absence of Cooperative Cancellation:** Tasks lack external stop or cancel hooks. Halting an ongoing task historically required force-terminating the Python process or resetting the emulator, leaving in-game actions in indeterminate states (e.g., stranded marches or uncompleted quest loops).
3. **Unstructured Telemetry:** Operational feedback was printed directly to stdout via `print()`, preventing GUI progress meters, status badges, or telemetry aggregators from observing task progress programmatically.
4. **Lack of Lifecycle Contracts:** Concepts such as initialization, pause, resume, reset, and graceful shutdown had no standardized interface across tasks.
5. **Coupled Configurations:** Configurations were often read directly from hardcoded files or environment defaults without validated schemas or runtime overrides.

The Application Integration Agent exists to establish and govern a clean, standardized, and language-native programmatic abstraction layer. It ensures that every task operates as a modular, observable, and controllable software component.

---

## 2. Worker Layer vs. Application Layer

The architecture enforces a strict separation of concerns between domain automation and application integration:

| Dimension | Worker Task Layer | Application Layer |
|---|---|---|
| **Primary Responsibility** | Domain automation (game mechanics, vision, navigation, combat, OCR). | Orchestration, user presentation, scheduling, telemetry aggregation. |
| **Execution Focus** | How to navigate screens, identify game elements, and interact with the emulator. | When to run tasks, how to configure them, how to handle stops/cancels, and how to report outcomes. |
| **Output Format** | In-game actions, domain-specific state transitions, local verification. | Structured events, progress percentages, UI notifications, persistent result artifacts. |
| **Direct Hardware/ADB Access** | Yes (interacts with emulator via ADB/screencap). | No (interacts exclusively with the Task's programmatic contract). |
| **Error Handling** | Local retry strategies, landmark detection recovery. | High-level categorization (recoverable vs. fatal), alerting, scheduling backoff. |
| **Governing Entity** | Domain Worker Agents (`aoz-worker-*`). | Application Integration Agent (`aoz-application-integration-agent`). |

```mermaid
flowchart TD
    subgraph AppLayer ["Application & Presentation Layer"]
        GUI["Desktop GUI / Dashboard"]
        Scheduler["Scheduled Daemon / Orchestrator"]
        CLI["Application CLI Runner"]
    end

    subgraph ContractBoundary ["Programmatic Contract Boundary (Governed by App Integration Agent)"]
        Contract["TaskInterface / Application Contract"]
        Lifecycle["Lifecycle State Machine (START/STOP/PAUSE)"]
        Events["Event Stream (STATE_CHANGED, PROGRESS, ERROR)"]
        Results["Structured Task Result & Error Taxonomy"]
    end

    subgraph WorkerLayer ["Worker Domain Layer"]
        Worker1["GatherTask Engine"]
        Worker2["MonsterTask Engine"]
        Worker3["QuestTask Engine"]
        Worker4["ReadEmailTask Engine"]
    end

    GUI -->|Configure & Execute| Contract
    Scheduler -->|Schedule & Supervise| Contract
    CLI -->|Invoke Headless| Contract

    Contract -->|Controls Lifecycle| WorkerLayer
    WorkerLayer -->|Emits Events| Events
    WorkerLayer -->|Returns Outcome| Results
    Events -->|Subscribe & Render| GUI
    Events -->|Log & Monitor| Scheduler
```

---

## 3. Future GUI & Software Relationship

Future desktop GUI applications (e.g., PySide6 / PyQt / web-based UI) and background software services interact with AOZ tasks exclusively across the programmatic contract boundary.

### 3.1. Threading & Asynchronous Boundaries
To ensure that GUI applications remain responsive (maintaining 60 FPS UI rendering without freezing), tasks must not block the GUI event loop:
- Tasks execute in dedicated background worker threads or worker processes managed by an application task runner.
- Communication from the GUI to the task occurs via thread-safe lifecycle control methods (`start()`, `pause()`, `resume()`, `stop()`, `cancel()`).
- Communication from the task to the GUI occurs via thread-safe event emitters or signal/slot mechanisms delivering structured event payloads (`task-event`).

### 3.2. Cooperative Cancellation Mechanism
When a user clicks "Stop" or "Cancel" in the GUI:
1. The application signals the task's `CancellationToken`.
2. The task inspects the token at the beginning of each major operational step or state machine loop.
3. Upon detecting a cancellation request, the task transitions internally to `STOPPING`, safely finishes or safely aborts the active atomic sub-action (e.g., withdrawing an army, closing an open popup), and transitions to `STOPPED` or `CANCELLED`.
4. The GUI receives a `STATE_CHANGED` event indicating completion of the graceful stop, updating the UI accordingly.

---

## 4. Task Contract Model

The generic task contract is defined formally in [`orchestration/schema/application-contract.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/application-contract.schema.yaml).

Every application-ready task defines eight standard sections:
1. **Identity (`task_id`, `task_type`, `name`, `description`, `version`):** Canonical metadata uniquely identifying the task module.
2. **Lifecycle:** Explicit method declarations indicating support, timeouts, and grace periods for `initialize`, `start`, `pause`, `resume`, `stop`, `cancel`, `reset`, and `shutdown`.
3. **Configuration:** Strongly-typed schema defining accepted initialization parameters, default values, and dynamic runtime parameters.
4. **Execution:** Formal input request structure (`execute_request`) and injected runtime dependencies (`execution_context` including cancellation tokens, logger handles, and session IDs).
5. **Status:** Read-only inspection interface exposing current state, operational progress percentage, step descriptions, and operational timestamps.
6. **Result:** Structured execution outcome containing boolean success, category, domain payload, and human-readable summary.
7. **Error:** Diagnostic structure standardizing error codes, messages, recoverability flags, and remediation steps.
8. **Events:** Observable event models emitted over callback or listener channels.
9. **Dependencies:** Declarative manifest of required infrastructure services (e.g. ADB, OCR) and system capabilities (e.g. screen capture, touch input).

---

## 5. Lifecycle Model

Task lifecycle states and transitions are formally governed by [`orchestration/schema/task-lifecycle.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/task-lifecycle.schema.yaml).

### 5.1. The Ten Lifecycle States
- `CREATED`: Task instance created in memory; unconfigured and uninitialized.
- `INITIALIZED`: Configuration validated and required resources bound.
- `READY`: Preflight checks passed; task is standing by for execution command.
- `RUNNING`: Active execution loop running.
- `PAUSED`: Execution temporarily suspended; internal state held in memory.
- `STOPPING`: Graceful termination requested; completing or aborting active atomic step.
- `STOPPED`: Execution halted gracefully prior to normal goal completion.
- `COMPLETED`: Execution finished normally having achieved its objective.
- `FAILED`: Execution terminated due to a fatal, unrecoverable error.
- `CANCELLED`: Execution aborted immediately by user or supervisor request.

### 5.2. State Transition Machine

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> INITIALIZED: initialize()
    INITIALIZED --> READY: preflight passed
    INITIALIZED --> FAILED: initialization error

    READY --> RUNNING: start()
    READY --> CANCELLED: cancel()

    RUNNING --> PAUSED: pause()
    PAUSED --> RUNNING: resume()

    RUNNING --> STOPPING: stop()
    PAUSED --> STOPPING: stop()

    STOPPING --> STOPPED: clean shutdown
    STOPPING --> FAILED: shutdown failure

    RUNNING --> COMPLETED: target achieved
    RUNNING --> FAILED: fatal error
    RUNNING --> CANCELLED: cancel()
    PAUSED --> CANCELLED: cancel()

    STOPPED --> INITIALIZED: reset()
    COMPLETED --> INITIALIZED: reset()
    FAILED --> INITIALIZED: reset()
    CANCELLED --> INITIALIZED: reset()

    STOPPED --> [*]: shutdown()
    COMPLETED --> [*]: shutdown()
    FAILED --> [*]: shutdown()
    CANCELLED --> [*]: shutdown()
```

### 5.3. Guardrails Against Arbitrary Transitions
Arbitrary or jumping transitions (such as `CREATED` → `RUNNING` or `COMPLETED` → `RUNNING` without a reset) are strictly illegal. The lifecycle controller enforces valid transitions and rejects unauthorized state jumps with an error.

---

## 6. Event Model

Application tasks emit structured telemetry events conforming to [`orchestration/schema/task-event.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/task-event.schema.yaml).

### 6.1. Event Types
- `STATE_CHANGED`: Emitted whenever the task transitions between lifecycle states.
- `PROGRESS_UPDATED`: Emitted periodically or upon milestone completion to update progress bars (0-100%).
- `WARNING`: Emitted when recoverable anomalies occur (e.g. search retry, temporary UI obstruction).
- `ERROR`: Emitted when an exception occurs (includes recoverability flag and error code).
- `COMPLETED`: Emitted when the execution terminates, providing the final summary.

### 6.2. Event Payload Structure
Every event includes:
- `event_id`: Globally unique identifier (`EVT-...`).
- `task_id`: Identifier of emitting task.
- `execution_id`: Identifier of current execution run (`EXEC-...`).
- `timestamp`: ISO 8601 UTC timestamp.
- `event_type`: Categorization enum.
- `state`: Current lifecycle state.
- `message`: Narrative message.
- `progress`: Percentage and step details.
- `metadata`: Context-specific telemetry.

---

## 7. Result Model

Upon terminating execution, every task generates an authoritative result record conforming to [`orchestration/schema/task-result.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/task-result.schema.yaml).

### 7.1. Structure & Fields
- `task_id`: Calling task identifier.
- `execution_id`: Execution run identifier.
- `status`: Final lifecycle state (`COMPLETED`, `FAILED`, `STOPPED`, `CANCELLED`).
- `success`: Boolean indicating objective achievement.
- `started_at` & `finished_at`: Execution timing.
- `summary`: Concise outcome narrative.
- `payload`: Domain data output (e.g. count of resources gathered, email messages processed).
- `metrics`: Standard operational telemetry (`duration_seconds`, `cycles_completed`, `retries_attempted`).
- `artifacts`: List of generated files (screenshots, export CSVs, diagnostic traces).
- `errors`: Chronological list of errors encountered.

---

## 8. Migration Strategy

To transition the existing codebase from standalone scripts to application-ready modules without destabilizing ongoing work, the architecture adopts a 4-phase migration strategy:

### Phase 1: Contract Definition (Current Phase 3B)
- Formulate all schemas, lifecycle specifications, event structures, and agent boundaries.
- Define application readiness criteria.
- Perform offline schema validation and simulation tests.
- Zero modification to existing Worker scripts.

### Phase 2: New Tasks Implement Contract First
- Any newly created task or utility created after Phase 3B must implement the application contract natively from day one.
- New tasks expose typed configs, lifecycle hooks, and structured event emitters.
- AOZ Manager enforces `APPLICATION_REVIEW` before integrating new tasks.

### Phase 3: Existing Workers Migrate Gradually
- Existing tasks (`GatherTask`, `MonsterTask`, `QuestTask`, `ReadEmailTask`, `NationRankingScraper`) are refactored incrementally in dedicated feature worktrees.
- Migration options:
  - **Option A (Adapter Wrapper):** Create a non-intrusive programmatic wrapper around the legacy task that implements `TaskInterface` and translates cancellation tokens and status logs.
  - **Option B (Native Refactoring):** Refactor the worker's internal run loop to check cancellation tokens and invoke event callbacks directly.
- Existing CLI entry points (`python gather_task.py`) remain functional as thin CLI runners wrapping the programmatic contract.

### Phase 4: GUI / Application Consumes Task Contracts
- The desktop GUI or background orchestrator consumes tasks strictly through the published contracts and task registry.
- GUI components bind to standardized `task-event` feeds for UI updates.
- Central scheduler chains tasks sequentially via programmatic lifecycle hooks without relying on shell commands or subprocess hacks.

---

## 9. Responsibilities Matrix

| Entity | Primary Responsibilities in Application Integration | Prohibitions / Constraints |
|---|---|---|
| **AOZ Manager** | Central orchestrator; routes tasks to `APPLICATION_REVIEW`; consumes `APPLICATION_CONTRACT_RESULT`; enforces quality gates before integration. | Must not implement task contracts or worker logic directly. |
| **Doc Agent** | Maintains knowledge registries, concept mappings, and architectural documentation for contracts; verifies `DOC_CHECK`. | Must not write code or define runtime interface contracts. |
| **Application Integration Agent** | Owns contract schemas, lifecycle rules, event/result standards; reviews worker changes via `APPLICATION_CONTRACT_REVIEW`; verifies backward compatibility. | Must not implement worker business logic or modify production tasks directly. |
| **Git Manager** | Enforces worktree isolation, branch hygiene, preflight checks, and safe integration merges into `integration/aoz`. | Must not resolve semantic or contract discrepancies independently. |
| **Worker Agents** | Implement domain automation logic inside assigned tasks; implement the programmatic contract; expose lifecycle hooks and event emitters. | Must not bypass contract schemas or introduce incompatible API changes without review. |
