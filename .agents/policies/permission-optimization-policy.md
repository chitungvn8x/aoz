# AOZ Permission Optimization Policy V1

## Purpose

Minimize repetitive user approval prompts for routine, read-only, and offline diagnostics while maintaining strict fail-closed safety and architectural governance.

---

## Core Rules

### 1. Prohibition of Dynamic Inline Commands
- **Do NOT** execute arbitrary, long, or dynamically generated `python -c` snippets for repetitive diagnostic or inspection tasks.
- All repetitive inspection must be encapsulated into dedicated, version-controlled utility scripts located directly inside the corresponding Task workspace.

### 2. Dedicated Fixed Inspection Utilities
Each Task subsystem must maintain fixed, deterministic inspection utilities:
- QuestTask: `inspect_quest_screenshots.py`
- MonsterTask: `inspect_monster_screenshots.py`
- GatherTask / Future Tasks: `inspect_<task>_screenshots.py`

### 3. Strict Read-Only Contract for Auto-Approved Utilities
Any utility designated for narrow auto-approval **MUST** satisfy all of the following:
1. **READ-ONLY execution**: only reads memory, files, or screen buffer.
2. **NO input simulation**:
   - Zero mouse clicks (`mouse_event`, `click`, etc.)
   - Zero swipes (`drag`, `swipe`)
   - Zero key events (`keybd_event`, `send_key`, `{ESC}`, `{ENTER}`)
3. **NO shell mutations**: zero Android shell (`adb shell`, `ldconsole adb`, etc.) write/input commands.
4. **NO file mutations**: does not create, modify, or delete project source, data, or config files.
5. **NO Git mutations**: does not stage, commit, reset, branch, or push.
6. **NO network calls**: does not make outbound network requests unless explicitly documented and required.
7. **NO live game interaction**: does not change game state on the emulator in any way.

### 4. Deterministic Reuse
- Once a utility script has been reviewed, tested, and verified as strictly read-only, all subsequent inspections must invoke that exact utility script.
- Agents must not generate new command variants when an established utility exists.

### 5. Prohibited Wildcards & Broad Auto-Allow
The following MUST NEVER be auto-approved or proposed for broad auto-allow:
- `python` (broad executable)
- `python -c` (dynamic code execution)
- `powershell` / `powershell.exe`
- `cmd` / `cmd.exe`
- `git`
- Any broad wildcard matching arbitrary scripts (e.g., `python *.py`)

### 6. Narrow Permission Proposal for Sandbox Bypass
When an inspection utility must run outside the sandbox (e.g., via `BypassSandbox: true` to attach to Windows interactive desktop `Default` and capture the LDPlayer DirectX/OpenGL render window):
- Propose a **strictly scoped, narrow permission rule** targeting ONLY that exact utility file and its standard arguments:
  - Example: `python inspect_monster_screenshots.py*`
  - Example: `python inspect_quest_screenshots.py*`

### 7. Actions Requiring Mandatory User Approval (L2)
The following actions remain governed by `authority-policy.md` and **ALWAYS** require explicit User L2 approval:
1. **Controlled live interaction**: Any script that simulates mouse, swipe, or keyboard input on the live emulator.
2. **New live behavior**: Introducing untested action sequences or altered timing to live interaction.
3. **Shared-locked code modification**: Any edits to files under shared locks (e.g., `patterns/Gather/frame_resource_search.pickle`).
4. **Integration**: Merging feature branches into `integration/aoz` or production release.
5. **Destructive Git operations**: `git reset --hard`, `git push --force`, branch deletion, etc.
6. **Landmark creation / modification**: Introducing new visual templates or altering match thresholds.
7. **Scope expansion**: Work outside the approved Task objective and boundaries.
