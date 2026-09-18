# AOZ Safe Auto-Approval & Command Normalization Policy V1

## Purpose

Minimize repetitive user approval popups for frequent routine read-only and offline tasks while rigorously preserving the fail-closed safety gates, architectural integrity, and authority boundaries of AOZ Automation.

---

## A. Commands Approved for Project-Level Auto-Allow (Group A)

The following commands are classified as safe, read-only, and deterministic. When Antigravity requests approval for these commands in the AOZ workspaces, Manager recommends the User select **"Always allow in this project"**:

### 1. Git Read-Only Operations
- `git status`
- `git status --short`
- `git status --porcelain`
- `git log` (and bounded variants, e.g. `git log -n <N> --oneline`)
- `git diff`
- `git diff --name-only`
- `git diff --stat`
- `git diff --cached --name-only`
- `git show`
- `git rev-parse`
- `git rev-list`
- `git merge-base`
- `git branch --show-current`
- `git branch --contains`
- `git ls-files`
- `git worktree list`

### 2. Workspace & File Inspection Read-Only
- `Get-ChildItem` / `ls` / `dir`
- `Get-Content` / `cat` / `type`
- `Select-String`
- `Test-Path`
- `Get-FileHash`
- `rg` (ripgrep)
- `findstr`

*Constraint:* Strictly restricted to assigned AOZ workspaces (`AOZ`, `AOZ_QUEST`, `AOZ_INTEGRATION`, `AOZ_ORCHESTRATION`, `AOZ_READ_EMAIL`).

### 3. Environment Inspection
- `git --version`
- `python --version`
- `where.exe python` / `where python`
- Equivalent read-only host environment inspection queries.

### 4. Offline Validation
Exact, deterministic commands known to be strictly offline with zero emulator or live interaction:
- `python -m py_compile <specific AOZ file>`
- `python <specific offline test file>` (e.g., `python test_monster_task.py`, `python test_quest_task.py`, `python -m unittest test_live_validation_final_exit.py`)

*Constraint:* No broad-allow for `python` or `pytest` globally.

### 5. Repeated Screenshot & Diagnostic Inspection
For repeated read-only screen analysis:
- **Do NOT** generate arbitrary or varying `python -c` snippets.
- Use dedicated, version-controlled utility scripts in the corresponding Task workspace:
  - `python inspect_monster_screenshots.py*`
  - `python inspect_quest_screenshots.py*`
  - Future: `python inspect_<task>_screenshots.py*`
- Utilities must be verified strictly read-only prior to reuse.
- Once verified, reuse the exact utility command so the User can safely grant project-level always-allow.

---

## B. Prohibited Broad Auto-Allow (MUST NOT)

Under no circumstances may the Manager propose or configure broad or unbounded auto-allow for:
- `git`
- `python`
- `python -c`
- `powershell` / `pwsh`
- `cmd`
- `adb`
- `ldconsole`
- Any unbounded wildcard pattern matching arbitrary commands or paths.

---

## C. Mandatory Approval Gates (User L2 Required)

The following operations carry potential side effects, state mutations, or repository modifications and **ALWAYS** require explicit User approval:

1. **Git Mutations:**
   - `git add`
   - `git commit`
   - `git merge`
   - `git cherry-pick`
   - `git checkout` / `git switch` with mutations
   - `git reset` (soft, mixed, or hard)
   - `git clean`
   - `git stash`
   - `git restore`
   - `git revert`
   - `git push`
   - `git pull`
   - `git worktree add` / `git worktree remove`
2. **Environment & Dependency Mutations:**
   - Package installation or downloads (`pip install`, etc.)
   - Network mutations or external requests.
3. **Architectural & Safety Boundaries:**
   - Modifications to shared-locked files (e.g., `patterns/Gather/frame_resource_search.pickle`).
   - Creation or modification of visual landmarks.
   - Task scope expansions.
   - Integration into `integration/aoz` or production release merges.
4. **Live Game & Emulator Actions:**
   - Controlled live test execution (`click`, `swipe`, `send_key`, `{ESC}`, `{ENTER}`).
   - Android shell mutations (`adb shell input`, `ldconsole adb`, etc.).
   - Any live game state progression.
5. **Destructive & Irreversible Operations:**
   - Deleting files, branches, or data without recoverable checkpoints.

---

## D. Rules When Antigravity Displays an Approval Popup

1. **If command belongs to Group A (Read-Only / Offline):**
   - Propose that the User choose **"Always allow in this project"** (project-level scope).
   - Never recommend global allow if only AOZ requires it.
   - If the current command is too dynamic to permit clean reuse, normalize it into a stable, versioned utility first.
2. **If command does NOT belong to Group A or involves mutations/side effects:**
   - Preserve the explicit **Ask / Approval** gate.
   - Never attempt to bypass or suppress the approval.

---

## E. Manager Autonomous Operation & Boundary Rules

1. **Autonomous Execution (L0 / L1):**
   - Manager executes read-only and offline diagnostic workflows permitted by this policy autonomously without querying the User, provided Antigravity does not require an approval popup.
   - Do NOT burden the User with selecting Workers or manually classifying routine technical commands.
2. **Fail-Closed Principle:**
   - If there is any uncertainty about whether a command has side effects or mutates state: **FAIL CLOSED** and escalate to the User for approval.

---

## F. Scope of Application

This policy is immediately active and strictly governs:
- `QuestTask`
- `MonsterTask`
- `GatherTask`
- `ReadEmailTask`
- All future AOZ automation tasks and subsystems.
