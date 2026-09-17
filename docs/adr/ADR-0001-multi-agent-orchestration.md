# ADR-0001: AOZ Multi-Agent Development Orchestration Architecture

- **ID:** ADR-0001
- **Title:** AOZ Multi-Agent Development Orchestration Architecture
- **Status:** PROPOSED
- **Date:** 2026-09-17
- **Authors:** aoz-doc-agent
- **Supersedes:** None
- **Superseded By:** None

---

## 1. Context

The Age of Origins (AOZ) automation codebase encompasses diverse subsystems: low-level emulator Win32/ADB adapters, computer vision template matching engines, optical character recognition pipelines, complex finite state machines for multiple in-game tasks (gathering, monster hunting, mail collection, quest claiming), database persistence, and legacy desktop GUIs.

Historically, development performed across multiple concurrent features by a single monolithic agent or uncoordinated developers suffered from:
1. Context contamination and token bloat across unrelated task domains.
2. Git working tree collisions, race conditions, and merge overwrites.
3. Rapid documentation drift where code implementation diverged from documented state machines.
4. Ambiguous authority boundaries regarding who approves architectural refactors versus task-local fixes.

To scale automation development safely, a structured multi-agent architecture with specialized agent roles and strict authority boundaries is required.

---

## 2. Decision Candidate

Adopt a hierarchical, role-specialized multi-agent development orchestration model consisting of:

1. **AOZ Manager (Lead Orchestrator / L1 Authority):**
   - Owns high-level development lifecycle, phase transitions, and cross-subsystem scheduling.
   - Adjudicates architectural decisions, module ownership boundaries, and shared component refactors.
   - Acts as the primary interface for user escalation (L2 authority) when required.

2. **Doc Agent (`aoz-doc-agent` / Knowledge Steward):**
   - Maintains canonical project knowledge under `docs/knowledge/` (concepts, states, actions, landmarks, components, terminology aliases).
   - Maintains Architecture Decision Records (ADRs) and Task Context Packs.
   - Enforces documentation quality gates (`DOC_CHECK PASS/FAIL`) prior to implementation and integration.
   - Strictly forbidden from modifying production code.

3. **Git Manager (`aoz-git-manager` / Repository Steward):**
   - Owns Git worktree lifecycle, branch management, and workspace hygiene.
   - Executes integration merges into `integration/aoz` following strict preflight validation.
   - Enforces the branch isolation model and protects baseline stability.

4. **Application Integration Agent (`aoz-app-agent` / Interface Architect):**
   - Designs and standardizes programmatic application contracts (`TaskInterface`, lifecycle, events, status, configuration).
   - Bridges worker domain tasks with the future graphical user interface (GUI) and application orchestrator.
   - Governs headless decoupling of legacy scrapers.

5. **Worker Agents (`aoz-worker-*` / Task Specialists / L0 Scope):**
   - Dedicated specialists for individual domain state machines (e.g. Gather Worker, Monster Worker, Quest Worker, ReadEmail Worker).
   - Operate in isolated Git worktrees within bounded write scopes.
   - Deliver implementation diffs with accompanying `DOC_DELTA` documentation impact reports.

---

## 3. Evidence / Approved Design Basis

- Multi-Agent Orchestration Architecture approved during AOZ Phase 1 and Phase 2 bootstrap.
- Governance policies established under `.agents/policies/`:
  - `authority-policy.md` (Authority levels L0, L1, L2).
  - `communication-protocol.md` (Structured inter-agent messaging protocol).
  - `task-state-policy.md` (Task lifecycle state machine).
- Phase 2C Authoritative Review (`docs/bootstrap/authoritative-review-v1.md`) validating authority distributions.

---

## 4. Consequences

### Positive
- Strict domain isolation prevents cross-task context contamination.
- Clear separation of concerns between code implementation (Workers), knowledge preservation (Doc Agent), repository integrity (Git Manager), and architecture governance (Manager).
- Eliminates silent architectural drift and uncoordinated shared-component edits.

### Negative / Trade-offs
- Introduces coordination overhead: inter-agent communication requires formal messaging protocols and structured handoffs.
- Requires strict adherence to policies and documentation gates before implementation may commence.

---

## 5. Affected Agents

- AOZ Manager
- Doc Agent (`aoz-doc-agent`)
- Git Manager (`aoz-git-manager`)
- Application Integration Agent (`aoz-app-agent`)
- All Worker Agents (`aoz-worker-*`)

---

## 6. Affected Tasks or Components

- All repository subsystems, orchestration workflows, and documentation directories.

---

## 7. Related Policies

- `.agents/policies/authority-policy.md`
- `.agents/policies/communication-protocol.md`
- `.agents/policies/task-state-policy.md`
- `.agents/policies/documentation-policy.md`
- `.agents/policies/git-policy.md`

---

## 8. Open Implementation Questions

1. Tuning inter-agent messaging timeout parameters and watchdog alert thresholds.
2. Determining optimal concurrency limits for simultaneous subagent invocations.
