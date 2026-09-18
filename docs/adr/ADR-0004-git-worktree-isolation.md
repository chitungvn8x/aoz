# ADR-0004: Git Worktree Isolation and integration/aoz Integration Model

- **ID:** ADR-0004
- **Title:** Git Worktree Isolation and integration/aoz Integration Model
- **Status:** PROPOSED
- **Date:** 2026-09-17
- **Authors:** aoz-doc-agent
- **Supersedes:** None
- **Superseded By:** None

---

## 1. Context

In a multi-agent development environment, multiple subagents concurrently inspect, test, and develop discrete features. Operating on a single shared Git checkout directory creates severe failure modes:
1. File collision and race conditions when multiple agents modify files simultaneously.
2. Contaminated working trees where diagnostic artifacts, logs, or uncommitted code from one task break deterministic tests in another.
3. Branch switching friction: switching branches in a shared directory disrupts running emulator tests or long-running diagnostic processes.
4. Premature leakage of incomplete feature branch changes into the baseline.

---

## 2. Decision Candidate

Adopt a physical workspace isolation model utilizing **Git Worktrees** linked to a single central repository (`.git`):

1. **Physical Workspace Isolation:**
   - `AOZ_ORCHESTRATION` (`feature/multi-agent-bootstrap`): Dedicated workspace for orchestration, policy governance, and documentation. Contains zero production code modifications.
   - `AOZ_INTEGRATION` (`integration/aoz`): The official baseline workspace. Must maintain a strictly clean working tree (`git status --short` empty). Acts as the target for all regression testing and production releases.
   - Dedicated Feature Worktrees: Assigned to specific feature branches and Worker Agents (e.g. `AOZ_QUEST` on `feature/quest-task`, `AOZ_READ_EMAIL` on `feature/read-email-task`, `AOZ` on `feature/monster-task`).

2. **Integration Merge Pipeline:**
   - Worker Agents are strictly forbidden from committing or merging into `integration/aoz` directly.
   - Integration merges are exclusively executed by `aoz-git-manager` under `AOZ Manager` direction.
   - Pre-merge requirements: All unit tests pass, no working tree contamination, and an approved `DOC_CHECK PASS` issued by `aoz-doc-agent`.
   - Post-merge baseline verification: Full regression suite executed in `AOZ_INTEGRATION` prior to closing tasks.

---

## 3. Evidence / Approved Design Basis

- `.agents/policies/git-policy.md` (Governing worktree boundaries, branching strategies, and commit rules).
- Phase 2B.5 Cross-Worktree Evidence Report (`docs/bootstrap/cross-worktree-evidence-v1.md`) validating that all 5 active workspaces correctly participate in the unified Git object database.
- Proven isolation between `AOZ_QUEST` (10 commits ahead of baseline with 22 test suites) and `AOZ_INTEGRATION` baseline.

---

## 4. Consequences

### Positive
- Total physical isolation: workers cannot accidentally overwrite sibling tasks or disrupt baseline testing.
- Eliminates branch-switching downtime and emulator test interference.
- Enables parallel execution of unit and live tests across multiple feature branches.

### Negative / Trade-offs
- Increased disk space utilization across multiple checked-out worktrees.
- Requires Git Manager coordination to synchronize and merge branches into baseline.

---

## 5. Affected Agents

- Git Manager (`aoz-git-manager`)
- AOZ Manager
- All Worker Agents (`aoz-worker-*`)
- Doc Agent (`aoz-doc-agent`)

---

## 6. Affected Tasks or Components

- Git worktrees under `D:\Automation AI Tool\*`
- Branch integration pipeline (`integration/aoz`)
- Repository maintenance scripts

---

## 7. Related Policies

- `.agents/policies/git-policy.md`
- `.agents/policies/authority-policy.md`
- `.agents/policies/documentation-policy.md`

---

## 8. Open Implementation Questions

1. Automated pruning and cleanup policy for temporary worktrees once feature branches are integrated.
2. Management of untracked developer diagnostic assets (`.png`, `.pickle`) across worktree lifecycles.
