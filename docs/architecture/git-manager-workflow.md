# AOZ Git Manager Architecture & Workflow V1

## Purpose & Scope

This document specifies the operational architecture, lifecycle workflows, repository verification protocols, and safety guardrails executed by the **AOZ Git Manager** (`aoz-git-manager`).

Git Manager serves as the repository governance and integration steward for the AOZ Automation project. It provides repository state inspection, worktree topology management, shared-lock governance, preflight validation, deterministic operation planning, merge safety enforcement, and post-integration regression coordination.

Git Manager strictly maintains repository integrity. It **does not** implement Worker business logic, decide domain semantics, or modify application contracts.

---

## 1. AOZ Manager → Git Manager Flow

The operational relationship between AOZ Manager and Git Manager adheres strictly to the hub-and-spoke multi-agent governance model defined in [Manager Orchestration Flow Architecture V1](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/docs/architecture/manager-orchestration-flow.md).

```mermaid
sequenceDiagram
    autonumber
    participant M as AOZ Manager
    participant G as aoz-git-manager
    participant R as Git Repository / Worktrees
    participant T as Regression Test Suite

    Note over M: Task reaches DOC_REVIEW / APPLICATION_REVIEW PASS
    M->>G: GIT_PREFLIGHT_REQUEST
    G->>R: Read-only inspection (status, branch, diff, merge-base)
    R-->>G: Factual repo state
    G-->>M: GIT_PREFLIGHT_RESULT (PASS / FAIL / BLOCKED)

    alt Preflight BLOCKED / FAIL
        M->>M: Transition task state to BLOCKED
    else Preflight PASS
        M->>M: Transition task state to READY_FOR_INTEGRATION
        M->>G: INTEGRATION_REQUEST
        G->>G: Formulate git-operation-plan (DRAFT -> READY)
        G->>R: Execute non-destructive integration (e.g. merge / fast-forward)
        G->>T: Execute post-merge regression suite in AOZ_INTEGRATION
        T-->>G: Regression test verdict
        alt Regression PASS
            G-->>M: INTEGRATION_RESULT (PASS + Commit SHA + Evidence)
            M->>M: Transition task state to COMPLETE
        else Regression FAIL
            G->>R: Execute rollback commands from plan
            G-->>M: INTEGRATION_RESULT (FAIL / BLOCKED + Diagnostic Evidence)
            M->>M: Transition task state to BLOCKED
        end
    end
```

### Communication Protocol
All interactions use structured message envelopes conforming to [`AOZ_AGENT_PROTOCOL_V1`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/.agents/policies/communication-protocol.md):
- **Inbound:** `GIT_PREFLIGHT_REQUEST`, `INTEGRATION_REQUEST`, `SHARED_LOCK_CHANGE_REQUEST`.
- **Outbound:** `GIT_PREFLIGHT_RESULT`, `INTEGRATION_RESULT`, `BLOCKED`, `INVALID_MESSAGE`.

---

## 2. Git Preflight Verification

Before any branch can be considered for integration, Git Manager conducts an exhaustive, read-only preflight evaluation conforming to [`orchestration/schema/git-preflight.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/git-preflight.schema.yaml).

Preflight evaluates three tiers of evidence:
1. **Repository & Worktree Reality:** Active branches, HEAD commit SHAs, and clean status across both source and target directories.
2. **Commit Topology & Scope:** Merge-base discovery, commit divergence (ahead/behind counts), staged/untracked file analysis, and modified path boundaries.
3. **Upstream Quality Gates:** Confirmation that `TASK_RESULT`, `DOC_CHECK`, and `APPLICATION_CONTRACT_RESULT` (if applicable) are certified PASS.

---

## 3. Source Worktree Checks

When inspecting the source feature worktree (e.g., `AOZ_QUEST` on `feature/quest-task`), Git Manager executes deterministic read-only checks:

1. **Worktree Existence:** Verifies the physical worktree directory exists and is recognized in `git worktree list`.
2. **Branch Match:** Ensures `git branch --show-current` exactly matches the requested source branch.
3. **HEAD Match:** Ensures `git rev-parse HEAD` matches the expected HEAD commit SHA submitted in the request.
4. **Working Tree Cleanliness:** Executes `git status --short` to confirm zero uncommitted, unstaged, or untracked changes. Uncommitted changes in a source worktree invalidate preflight.
5. **Commit Provenance:** Inspects `git log <merge-base>..HEAD` to verify all commits belong to the task and that commit messages meet project conventions.
6. **Scope Boundary Verification:** Compares `git diff --name-only <merge-base>..HEAD` against the task's authorized `allowed_paths` and `forbidden_paths`. Any modified file outside `allowed_paths` triggers an immediate `BLOCKED` verdict.

---

## 4. Target Integration Worktree Checks

The target workspace (typically `AOZ_INTEGRATION` on `integration/aoz`) is the official baseline staging area. Git Manager validates:

1. **Target Branch Verification:** Verifies the target worktree is checked out to `integration/aoz`.
2. **Absolute Clean Status:** `git status --short` must return completely empty. The target worktree is strictly reserved for integration and regression; it must never contain uncommitted artifacts, temporary files, or ongoing manual edits.
3. **Target HEAD Stability:** Target HEAD SHA must match the expected baseline SHA. If target has advanced since the task branched, behind-count is quantified.
4. **Dry-Run Conflict Assessment:** Evaluates merge compatibility using read-only merge inspection (e.g., `git merge-base` and read-only tree comparisons).

---

## 5. Shared-Lock Governance

Shared components—such as `core/`, `core_actions/`, `config/`, ADB connection managers, and OCR vision engines—are designated as **shared-locked**.

Modifying shared-locked code presents high systemic risk of cascading regressions across parallel Worker branches. Git Manager enforces the following governance pipeline:

```mermaid
flowchart TD
    Inspect[Inspect Source Diff Paths] --> CheckLock{Any file in shared-locked path?}
    CheckLock -- No --> PassScope[Scope Check PASS]
    CheckLock -- Yes --> CheckAuth{Valid task-scoped Approval APP-* exists?}
    CheckAuth -- Yes --> VerifyScope{Change within approved approval scope?}
    VerifyScope -- Yes --> PassAuth[Shared-Lock Check PASS]
    VerifyScope -- No --> BlockExceed[Return BLOCKED: Exceeded Approved Scope]
    CheckAuth -- No --> BlockNoAuth[Return BLOCKED: Unauthorized Shared Modification]
```

### Shared-Lock Rules:
1. **No Implicit Permission:** Git Manager must never infer permission or correctness simply because Git is capable of auto-merging a shared file without conflict.
2. **Explicit Approval Record:** The request must reference an authoritative approval record (`orchestration/approvals/APP-*.yaml`) specifically authorizing the file, the requesting task, and the explicit delta.
3. **Cross-Task Impact Analysis:** Git Manager logs affected components and identifies potential cross-task impacts in the preflight report.

---

## 6. Integration Request Validation

An integration request ([`orchestration/schema/integration-request.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/integration-request.schema.yaml)) sent by AOZ Manager is **authorization context**, not proof that execution is safe.

Git Manager validates:
1. **Envelope Authenticity:** Verifies message protocol, sender (`aoz-manager`), and task ID against orchestration records.
2. **Quality Gate Completeness:** Validates that `implementation == PASS`, `tests == PASS`, `docs == PASS`, and `application == PASS | NOT_APPLICABLE`.
3. **Strategy Whitelist:** Only non-destructive strategies are permitted:
   - `MERGE`: Standard merge commit preserving branch topology.
   - `FAST_FORWARD`: Linear fast-forward when source is strictly ahead of target.
   - Destructive strategies (`REBASE_ON_TARGET`, `SQUASH_FORCE`, `RESET_MERGE`) are strictly forbidden.

---

## 7. Git Operation Planning

To maintain complete auditability and prevent unintended repository mutations, Git Manager **never executes raw ad-hoc Git commands**. Instead, it generates a formal, machine-readable **Git Operation Plan** ([`orchestration/schema/git-operation-plan.schema.yaml`](file:///D:/Automation%20AI%20Tool/AOZ_ORCHESTRATION/orchestration/schema/git-operation-plan.schema.yaml)).

### Separation of Request vs. Plan
- **Integration Request:** Business-level authorization from AOZ Manager certifying that the task is approved for integration.
- **Git Operation Plan:** Engineering-level execution plan generated by Git Manager detailing exact commands, directories, expected exit codes, expected post-conditions, and deterministic rollback commands.

### Lifecycle of an Operation Plan:
`DRAFT` → `READY` → `EXECUTED` (or `FAILED` / `BLOCKED` / `CANCELLED`).

---

## 8. Actual Execution Boundary

Execution of an approved operation plan occurs strictly within the designated target worktree (`AOZ_INTEGRATION`).

### Execution Constraints:
1. Operations execute sequentially as enumerated in the plan.
2. Every command's exit code and stdout/stderr are captured as factual evidence.
3. If any command yields a non-zero exit code or unexpected output, execution halts immediately and invokes the plan's `rollback_or_recovery` procedure.

> [!IMPORTANT]
> **Phase 3C Boundary:**  
> During Phase 3C (including Phase 3C.1 and Phase 3C.2), Git Manager operates in **READ-ONLY / SIMULATION ONLY** mode. No real Git mutations may be executed.

---

## 9. Post-Merge Regression Model

A clean Git merge establishes only syntactic reconciliation; it does not guarantee that integrated components function correctly together.

### Regression Pipeline:
1. **Immediate Execution:** Following a successful merge into `integration/aoz`, Git Manager immediately triggers the configured post-merge regression suite (e.g., `pytest tests/offline`).
2. **Execution Environment:** Regression executes strictly inside the clean target worktree (`AOZ_INTEGRATION`).
3. **Verdict Determination:**
   - If regression suite returns exit code 0: Integration is certified `PASS`.
   - If any regression test fails: Integration is declared `FAIL`.
4. **Automatic Rollback:** Upon regression failure, Git Manager executes the rollback sequence (e.g. `git reset --hard HEAD~1`), returning the baseline to its pristine pre-merge commit, and reports `BLOCKED` to AOZ Manager with full test failure diagnostics.

---

## 10. Business-Semantic Conflict Handling

When a Git conflict arises during integration, it falls into one of two categories:

### 10.1. Mechanical / Formatting Conflicts
Whitespace, import sorting, or minor comment offsets that have zero semantic impact on execution logic. These may be resolved mechanically only when explicitly permitted by policy.

### 10.2. Semantic / Behavioral Conflicts
Any conflict touching function signatures, control flow logic, state machine transitions, coordinate handling, or domain data models:
- **Git Manager MUST NOT resolve semantic conflicts independently.**
- Git Manager has no authority to guess which Worker's business logic is preferred or how features should be reconciled.
- **Action:** Git Manager halts the merge, restores clean target state, and returns `BLOCKED` to AOZ Manager with a detailed conflict report.
- AOZ Manager re-assigns the conflict to the responsible Worker agent for resolution in the feature worktree.

---

## 11. Fail-Closed & Recovery Rules

Git Manager operates under a strict **fail-closed** paradigm:

1. **Uncertainty Halts Execution:** If branch identity, working tree state, commit provenance, or file boundaries cannot be verified with absolute certainty, halt and return `BLOCKED`.
2. **Preserve Evidence:** Every blocker must capture diagnostic command output, diff excerpts, and timestamped error details.
3. **No Phantom Repositories:** Never guess directory paths. Discover actual worktree topology dynamically using `git worktree list`.
4. **Deterministic Rollback:** Every mutating plan must define an explicit rollback sequence to ensure the baseline repository can always be returned to a known clean state.

---

## 12. Production & Release Approval Boundary

Integration into `integration/aoz` is governed by Level 1 (L1) Manager authority when all quality gates pass.

However, moving changes beyond `integration/aoz` into production (`main` / `master`) or release branches crosses the **Level 2 (L2) User Approval Boundary**:
- Git Manager **must never** merge into production or release branches without an explicit, recorded User approval reference (`APP-*`).
- Any operation plan targeting production without User approval is marked `BLOCKED` immediately.

---

## 13. Why Git Manager Is Not a Worker

In the AOZ Automation multi-agent architecture, the Git Manager occupies a distinct structural role:

1. **Separation of Implementation vs. Governance:** Workers are creative domain agents tasked with solving automation challenges (game OCR, pathfinding, quest logic). Git Manager is a custodial governor tasked with protecting repository health.
2. **Cross-Worktree Authority:** Workers operate exclusively inside their bounded feature worktree. Git Manager inspects across worktree boundaries, evaluating relationships between feature branches and the integration baseline.
3. **Neutral Quality Gate Enforcement:** A Worker cannot impartially judge whether its own branch is safe to integrate into the baseline. Git Manager provides independent, evidence-based verification.

---

## 14. Why a Clean Git Merge Does Not Prove Behavioral Correctness

A successful, conflict-free `git merge` is a purely textual and syntactic event:
- Git evaluates lines of text, character diffs, and abstract syntax chunks. It has no understanding of runtime semantics, asynchronous timing, game state machines, or shared memory structures.
- Two branches can merge with zero Git conflicts while introducing fatal behavioral defects (e.g., Worker A renames a method called by Worker B, or Worker A alters a coordinate system assumed by Worker B).
- Therefore, in the AOZ architecture:
  > **Textual merge is merely a technical prerequisite. Integration completeness is established exclusively by post-merge regression testing and quality gate verification.**
