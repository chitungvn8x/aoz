# AOZ Manager Orchestration Flow Architecture V1

## Purpose & Scope

This document defines the operational workflow, inter-agent communication choreography, state machine transitions, authority routing, and error-recovery behaviors executed by the **AOZ Manager** (`aoz-manager`).

AOZ Manager serves as the central development orchestrator for the AOZ Automation project. It translates high-level engineering directives from the User into structured, isolated, and verifiable tasks executed by specialized agents.

AOZ Manager strictly governs process integrity and quality gates. It **does not** implement Worker business logic.

---

## 1. Multi-Agent Orchestration Topology

```mermaid
flowchart TD
    User([User / Human Engineer]) <-->|Directives & L2 Approvals| Manager[AOZ Manager<br/>Central Orchestrator]
    
    Manager <-->|TASK_CONTEXT_REQUEST / RESULT<br/>DOC_CHECK| DocAgent[Doc Agent<br/>Knowledge Steward]
    Manager <-->|TASK_REQUEST / RESULT<br/>DOC_DELTA| Workers[Worker Agents<br/>Gather, Monster, Quest, Mail]
    Manager <-->|APPLICATION_CONTRACT_REVIEW / RESULT| AppAgent[Application Agent<br/>Interface Architect]
    Manager <-->|GIT_PREFLIGHT / INTEGRATION_REQUEST| GitManager[Git Manager<br/>Repository Steward]
```

---

## 2. Interaction Flows

### 2.1. User → Manager Flow
- **Intent Ingestion:** The User submits feature requirements, bug reports, or refactoring objectives.
- **Decomposition & Registration:** Manager decomposes intent into discrete tasks, establishes explicit allowed/forbidden file scopes, generates a unique `task_id`, and registers the task in `orchestration/task_registry.yaml` with state `NEW`.
- **User Escalation:** During normal execution, Manager insulates the User from L0/L1 technical coordination. Manager engages the User only when L2 authority is triggered or upon final task completion.

### 2.2. Manager → Doc Agent Flow
- **Context Request:** Before assigning implementation work, Manager transitions task to `CONTEXT_PENDING` and emits `TASK_CONTEXT_REQUEST` to `aoz-doc-agent`.
- **Context Pack Delivery:** Doc Agent inspects the knowledge registries (`docs/knowledge/`), relevant ADRs, and symbol definitions, returning a focused Context Pack via `TASK_CONTEXT_RESULT`.
- **State Update:** Manager attaches the Context Pack to the task state, updates history, and transitions state to `CONTEXT_READY`.

### 2.3. Manager → Worker Flow
- **Assignment & Dispatch:** Manager selects the appropriate Worker agent (e.g., `aoz-worker-gather`, `aoz-worker-read-email`).
- **Task Request Packaging:** Manager packages the Context Pack, allowed write scopes, forbidden scopes, acceptance criteria, and relevant safety constraints into a formal `TASK_REQUEST`.
- **State Transition:** Task moves from `READY_FOR_IMPLEMENTATION` to `IMPLEMENTING`. Worker executes exclusively in an isolated Git worktree or feature branch.

### 2.4. Worker → Manager Result Flow
- **Worker Execution:** Worker implements the code within bounded scope, creates tests, and validates offline.
- **Result Submission:** Upon completing implementation, Worker transitions to `VALIDATING`, runs offline tests, and emits:
  1. `TASK_RESULT` (containing implementation status, test metrics, and diff summary).
  2. `DOC_DELTA` (structured manifest of touched concepts, states, actions, landmarks, or components).
- **Manager Evaluation:** Manager verifies that `TASK_RESULT` is backed by evidence. If passed, Manager transitions state to `DOC_REVIEW`.
  > [!IMPORTANT]
  > `TASK_RESULT PASS` indicates Worker implementation completion only; it does **not** make the Task `COMPLETE`.

### 2.5. Manager → Application Integration Agent Flow
- **Trigger Condition:** Evaluated whenever a task touches task interfaces, lifecycle mechanisms, telemetry events, configuration dataclasses, or cross-task dependencies.
- **Contract Review:** Manager transitions state to `APPLICATION_REVIEW` and issues `APPLICATION_CONTRACT_REVIEW` to `aoz-app-agent`.
- **Contract Evaluation:** Application Agent validates backward compatibility, interface adherence, and event models, returning `APPLICATION_CONTRACT_RESULT` (`PASS`, `FAIL`, or `NOT_APPLICABLE`).
- **Skip Condition:** If a task strictly addresses internal task-local fixes with zero interface alterations, this gate is recorded as `NOT_APPLICABLE`.

### 2.6. Manager → Git Manager Flow
- **Preflight Check:** Following successful `DOC_CHECK` (and `APPLICATION_REVIEW` if applicable), Manager transitions state to `GIT_PREFLIGHT` and sends `GIT_PREFLIGHT_REQUEST` to `aoz-git-manager`.
- **Preflight Verification:** Git Manager verifies:
  1. Correct source branch and isolated worktree.
  2. Zero unexpected modified files outside approved scope.
  3. Proper shared-lock authorizations.
  4. Repository hygiene.
- **Integration Merge:** If preflight passes, state moves to `READY_FOR_INTEGRATION` then `INTEGRATING`. Manager emits `INTEGRATION_REQUEST`. Git Manager merges the branch into `integration/aoz` and runs the full post-merge regression suite, returning `INTEGRATION_RESULT`.

---

## 3. Authority Model & Approval Routing

Per [Authority Policy V1](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/.agents/policies/authority-policy.md):

| Level | Classification | Deciding Entity | Permitted Actions |
|---|---|---|---|
| **L0** | Autonomous | Worker Agent | Local code changes within approved scope, writing/running offline tests, local non-breaking refactors. |
| **L1** | Manager Controlled | AOZ Manager | Task decomposition, worker assignment, requesting context packs, requesting rework, coordinating gates, merging to `integration/aoz`. |
| **L2** | User Approval Required | User / Human | Scope expansion, landmark confirmations, ambiguous domain semantics, safety changes, shared locks, live tests, production merges. |

### L2 Escalation Format
When an L2 event occurs, Manager transitions the task to `WAITING_APPROVAL` (or `WAITING_LANDMARK`) and presents a concise decision card to the User:

```markdown
### Decision Required: [Approval Type]
- **Task:** [Task ID] - [Title]
- **Current State:** [Current State]
- **Exact Decision Required:** [Concise statement]
- **Reason:** [Justification]
- **Affected Components / Tasks:** [Files / Subsystems]
- **Approved Scope if Accepted:** [Explicit boundaries]
- **What happens after APPROVE:** [Target state & next steps]
- **What happens after REJECT:** [Alternative path or abort steps]
```

---

## 4. Authoritative Task State Machine

### 4.1. Lifecycle Transitions

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> CONTEXT_PENDING: Manager requests context
    CONTEXT_PENDING --> CONTEXT_READY: Doc Agent returns context pack
    CONTEXT_READY --> READY_FOR_IMPLEMENTATION: Manager packages task
    READY_FOR_IMPLEMENTATION --> IMPLEMENTING: Worker dispatched
    IMPLEMENTING --> VALIDATING: Worker tests locally
    VALIDATING --> DOC_REVIEW: Worker emits TASK_RESULT & DOC_DELTA
    
    DOC_REVIEW --> APPLICATION_REVIEW: DOC_CHECK PASS (if contract affected)
    DOC_REVIEW --> GIT_PREFLIGHT: DOC_CHECK PASS (contract N/A)
    APPLICATION_REVIEW --> GIT_PREFLIGHT: APP_CONTRACT PASS
    
    GIT_PREFLIGHT --> READY_FOR_INTEGRATION: GIT_PREFLIGHT PASS
    READY_FOR_INTEGRATION --> INTEGRATING: Merge to integration/aoz
    INTEGRATING --> COMPLETE: Post-merge regression PASS
    
    %% Special State Transitions
    IMPLEMENTING --> WAITING_APPROVAL: L2 approval needed
    WAITING_APPROVAL --> IMPLEMENTING: User APPROVED
    WAITING_APPROVAL --> BLOCKED: User REJECTED
    
    IMPLEMENTING --> WAITING_LANDMARK: Visual landmark needed
    WAITING_LANDMARK --> IMPLEMENTING: User confirmed landmark
    
    IMPLEMENTING --> WAITING_USER_ENTRY: Human entry wait (live test)
    WAITING_USER_ENTRY --> IMPLEMENTING: Fresh state verified
    
    DOC_REVIEW --> BLOCKED: DOC_CHECK FAIL
    APPLICATION_REVIEW --> BLOCKED: APP_CONTRACT FAIL
    GIT_PREFLIGHT --> BLOCKED: GIT_PREFLIGHT FAIL
    INTEGRATING --> BLOCKED: Regression FAIL
    
    BLOCKED --> [*]: CANCELLED / ABORTED
    COMPLETE --> [*]
```

### 4.2. Quality Gates Required for COMPLETE

A task cannot be marked `COMPLETE` until all gates pass:
1. `implementation`: PASS
2. `tests`: PASS
3. `docs`: PASS (`DOC_CHECK PASS` issued by `aoz-doc-agent`)
4. `application`: PASS or NOT_APPLICABLE
5. `git_preflight`: PASS (Verified by `aoz-git-manager`)
6. `integration`: PASS (Merged into `integration/aoz`)
7. `regression`: PASS (Post-merge regression suite clean)
8. Zero pending approvals, zero active blockers.

---

## 5. Fail-Closed & Recovery Model

### 5.1. The Fail-Closed Principle
Whenever ambiguity arises regarding authority boundaries, file ownership, domain semantics, visual landmarks, or safety bounds:
- **Stop:** Immediately halt execution on the affected task branch.
- **Preserve:** Record captured evidence, stack traces, and message logs.
- **Block:** Move task state to `BLOCKED` with an explicit blocker record (`blocker_id`, `type`, `description`, `required_resolution`).
- **Do Not Guess:** Never infer missing requirements or assume approvals.

### 5.2. Restart & Crash Recovery
- **Stateless Agent Principle:** Agents do not maintain internal in-memory truth between sessions.
- **Authoritative Filesystem State:** All state is persisted on disk under `orchestration/tasks/<task_id>.yaml`, `orchestration/task_registry.yaml`, `orchestration/approvals/`, and `orchestration/events/`.
- **Reconciliation on Startup:** Upon system restart or session resumption:
  1. Load `task_registry.yaml` and active task files.
  2. Inspect Git working tree status via read-only check.
  3. Validate recorded state against physical working tree.
  4. If disk state and repository reality diverge, transition task to `BLOCKED`.
  5. **Never automatically resume live game actions.** Always re-establish and re-verify the active UI screen from fresh evidence.

---

## 6. Why Conversation History Is Not Authoritative State

In multi-agent and long-running software engineering systems, conversational history is fundamentally unsuitable as an authoritative source of truth:

1. **Context Window Truncation & Ephemerality:** LLM conversation contexts are subject to compaction, summarization, and token limit truncation, leading to silent loss of constraints and approval records.
2. **Lack of Concurrency Isolation:** Multiple agents operating across concurrent worktrees cannot inspect a shared in-memory conversation thread without race conditions and context contamination.
3. **Non-Machine-Readable Auditing:** Natural language transcripts cannot be verified deterministically by automated validation scripts or CI/CD pipelines.
4. **Resilience to Restarts:** Session crashes or restarts wipe conversational context. Disk-backed YAML state files (`orchestration/`) ensure persistent, auditable, and resume-safe orchestration across developer and agent lifecycles.
