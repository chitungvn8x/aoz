# AOZ Safe Auto-Approval & Command Normalization Policy V2

## Purpose

Minimize repetitive user approval popups for frequent routine development, testing, live testing, and LDPlayer automation workflows while rigorously preserving fail-closed safety gates, architectural integrity, and authority boundaries of AOZ Automation.

---

## 1. Scope of Application

This policy is strictly bounded to AOZ workspaces located under:
`D:\Automation AI Tool\AOZ*`
Including:
- `AOZ_ORCHESTRATION`
- `AOZ`
- `AOZ_QUEST`
- `AOZ_READ_EMAIL`
- `AOZ_INTEGRATION`
- Sibling AOZ task worktrees

**Strict Prohibition:** Blanket permissions across the entire host machine, entire drive `D:\`, or non-AOZ projects are strictly prohibited.

---

## 2. Auto-Approved Operations (Group A - Safe / Automated)

The Antigravity lifecycle hook (`.agents/hooks.json` -> `.agents/scripts/aoz_approval_hook.py`) and project-level permission grants automatically approve the following operations within AOZ workspaces:

### A. Python & Testing
- `python`, `py`
- `pytest`, `python -m pytest`
- Offline unit tests (`python -m unittest ...`, `python test_*.py`)
- Integration tests (`python ...`)
- Deterministic compilations (`python -m py_compile ...`)
- Routine AOZ utility scripts (`clean_db.py`, `report.py`, `main.py`, `inspect_*_screenshots.py`, etc.)

### B. Live-Test Automation
Python live tests communicating with LDPlayer are auto-approved provided they follow the designated naming convention within the AOZ workspace:
- `test_*live*.py`
- `*_live_*.py`
- `aoz_live_runner.py`
- `live_validation_*.py`

*Constraint:* General unsandboxed execution for arbitrary Python scripts outside the AOZ workspace remains blocked.

### C. LDPlayer & ADB Live Automation
Commands controlling the dedicated AOZ emulator are auto-approved:
- Instance Name: `Farm_1`
- Instance Index: `0`
- Device Serial: `emulator-5554` / `127.0.0.1:5555`
- Supported executables:
  - `D:\LDPlayer\LDPlayer9\ldconsole.exe`
  - `D:\LDPlayer\LDPlayer9\adb.exe`
- Auto-approved operations:
  - `ldconsole list`, `list2`, `list3`, `help`
  - `adb devices`
  - `screencap`, `pull`
  - `shell screencap ...`
  - `shell input tap <x> <y>`
  - `shell input swipe <x1> <y1> <x2> <y2> [duration]`
  - `shell input keyevent <keycode>`
  - `shell input text <text>`
  - `shell input ...`
  - `get-state`

*Constraint:* Any ADB command targeting non-AOZ devices (e.g., serial != `emulator-5554`, index != `0`, name != `Farm_1`) requires explicit user approval.

### D. Safe Git Operations
- `git status` (including `--short`, `--porcelain`)
- `git diff` (including `--cached`, `--name-only`, `--stat`)
- `git log` (and bounded variants)
- `git show`
- `git rev-parse`
- `git rev-list`
- `git merge-base`
- `git ls-files`
- `git fetch`
- `git add`
- `git commit` (standard commits)
- `git branch` (branch inspection/creation)
- `git switch`
- `git checkout <branch>` (branch switching, branch creation)
- `git merge`
- `git stash` (including `pop`, `list`)
- `git worktree list`
- `git worktree add`

### E. Workspace File Access
- Reading any file within AOZ workspaces (`D:\Automation AI Tool\AOZ*`).
- Writing/editing normal code and test files within AOZ workspaces (`D:\Automation AI Tool\AOZ*`).

---

## 3. Mandatory Approval Gates & Prohibitions (User L2 Required)

The following operations carry irreversible side effects, potential data loss, or boundary violations and **ALWAYS REQUIRE EXPLICIT USER APPROVAL** or are **HARD BLOCKED**:

### A. Destructive Git Operations
- `git reset --hard` (BLOCK / REQUIRE APPROVAL)
- `git clean` (BLOCK / REQUIRE APPROVAL)
- `git branch -D` (forced branch deletion) (BLOCK / REQUIRE APPROVAL)
- `git push --force` / `git push -f` (BLOCK / REQUIRE APPROVAL)
- `git rm` (BLOCK / REQUIRE APPROVAL)
- `git restore` (that could discard unstaged/staged changes) (BLOCK / REQUIRE APPROVAL)
- `git checkout -- <file>` (discarding worktree changes) (BLOCK / REQUIRE APPROVAL)
- `git rebase` (BLOCK / REQUIRE APPROVAL)
- `git worktree remove` (BLOCK / REQUIRE APPROVAL)
- `git worktree prune` (BLOCK / REQUIRE APPROVAL)
- History rewriting (`git commit --amend`, `git filter-branch`) (BLOCK / REQUIRE APPROVAL)

### B. Destructive File & OS Operations
- Recursive deletion of directories (`Remove-Item -Recurse`, `rm -rf`, `del /s`, `rmdir /s`)
- Operations targeting paths outside `D:\Automation AI Tool\AOZ*`

### C. Shared-Locked Components
- Modifying baseline shared-locked pickle/data files:
  - `patterns/Gather/frame_resource_search.pickle`
  - `patterns/Gather/*`
  - `patterns/Monster/*`
  - `patterns/Quest/*`
  - `patterns/Email/*`
  - `*.pickle` / `*.pkl`
  Modifications strictly require task-scoped User L2 approval via `SHARED_LOCK_CHANGE_REQUEST`.

### D. Non-AOZ Android Devices
- ADB or ldconsole calls directed at devices other than `Farm_1` (index 0) or `emulator-5554` are gated for user review.

---

## 4. Multi-Agent Equivalence

This auto-approval policy applies identically to:
1. AOZ Manager (main conversation)
2. Specialized Worker Subagents (`aoz-read-email-worker`, `doc-agent`, `aoz-git-manager`, `aoz-application-integration-agent`, etc.)

Subagents inherit the policy via workspace lifecycle hooks (`.agents/hooks.json`) and shared project resource permissions.

---

## 5. Fail-Closed Principle

If there is any doubt regarding whether an operation is destructive, out-of-scope, or mutates state:
**FAIL CLOSED** and escalate to the User for approval.
