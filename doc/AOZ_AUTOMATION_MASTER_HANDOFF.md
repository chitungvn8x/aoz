# AOZ AUTOMATION MASTER HANDOFF

**Project:** AOZ Automation  
**Purpose:** Source-of-truth handoff for transition from manual/chat-driven development to multi-agent automation  
**Status date:** 2026-09-18  
**Primary orchestrator target:** `aoz-manager`

---

# 1. PURPOSE OF THIS FILE

This file is the authoritative project handoff for AOZ Automation.

It exists to prevent autonomous agents from:

- guessing the current project state;
- mixing Task scopes;
- modifying shared files without approval;
- losing existing Git checkpoints;
- treating dirty working trees as clean baselines;
- running live game interaction from an invalid entry state;
- creating new UI landmarks/templates without explicit approval;
- merging feature branches directly into each other;
- assuming that automated tests alone mean a Task is complete.

Every agent working on AOZ must read this file before making changes.

If this file conflicts with local Git state, the agent must STOP, perform a read-only audit, and report the discrepancy.

Do not silently "fix" the discrepancy.

---

# 2. PROJECT ARCHITECTURE

AOZ Automation is organized as independent Tasks.

Current Tasks include:

- `MonsterTask`
- `QuestTask`
- `GatherTask`
- `ReadEmailTask`

Future Tasks must follow the same architectural rules.

Each Task should eventually expose a reusable application-level lifecycle instead of existing only as a standalone script.

Preferred long-term lifecycle:

```text
validate_entry
    ↓
execute
    ↓
recover_or_exit
    ↓
return structured result
```

This is required so `AOZ Application Integration Agent` can later combine independent Tasks into one GUI/application layer.

---

# 3. AUTOMATION / AGENT OPERATING MODEL

Recommended operating model:

```text
Antigravity
    = IDE / workspace / human control surface

OpenCode or equivalent agent runtime
    = agent execution layer

aoz-manager
    = primary orchestrator / project manager

specialist subagents
    ├── Git Manager
    ├── MonsterTask Agent
    ├── QuestTask Agent
    ├── ReadEmailTask Agent
    ├── GatherTask Agent
    ├── Documentation Agent
    └── AOZ Application Integration Agent
```

`aoz-manager` should coordinate work.

It should NOT blindly edit every file itself.

Its responsibilities include:

- determine the correct Task;
- determine the correct worktree;
- verify branch and HEAD;
- verify ownership;
- determine whether shared-lock approval is required;
- split work into small slices;
- delegate implementation to the proper specialist;
- require targeted automated validation;
- stop at human approval gates;
- route Git mutations through Git Manager;
- route cross-Task application work through Application Integration Agent;
- maintain current project state.

---

# 4. CURRENT GIT / WORKTREE TOPOLOGY

## 4.1 Main branches

```text
main
└── fcfe7e6
```

```text
integration/aoz
└── 2fb599c merge: integrate ReadEmailTask
```

Feature branches:

```text
feature/monster-task
feature/quest-task
feature/read-email-task
```

Integration path is strictly:

```text
feature/<task>
    ↓
integration/aoz
    ↓
post-merge regression
    ↓
main
```

Do NOT merge feature branches directly into each other.

---

# 5. CURRENT WORKTREES

## 5.1 MonsterTask

```text
Workspace:
D:\Automation AI Tool\AOZ

Branch:
feature/monster-task

HEAD:
f09363f fix: detect Monster search found via cyan verification
```

Important:

This worktree is NOT clean.

It still contains broader experimental/diagnostic/unrelated changes.

Do NOT:

- reset it;
- stash it automatically;
- clean it automatically;
- switch branch casually;
- run `git add .`;
- assume all dirty files belong to the next checkpoint.

---

## 5.2 QuestTask

```text
Workspace:
D:\Automation AI Tool\AOZ_QUEST

Branch:
feature/quest-task

HEAD:
8acdfdf feat: add QuestTask final exit navigation
```

Tracked working tree was clean immediately after this checkpoint.

Known untracked reports/diagnostic/source files remain.

Do not stage them automatically.

---

## 5.3 ReadEmailTask

```text
Workspace:
D:\Automation AI Tool\AOZ_READ_EMAIL

Branch:
feature/read-email-task

HEAD:
0631786 fix: resolve ReadEmailTask neutral state correctly
```

Tracked worktree was clean at final checkpoint.

Intentional untracked diagnostics/live utilities remain.

---

## 5.4 Integration

```text
Workspace:
D:\Automation AI Tool\AOZ_INTEGRATION

Branch:
integration/aoz

HEAD:
2fb599c merge: integrate ReadEmailTask
```

This worktree is for integration only.

Do NOT perform Task business development here.

---

# 6. CURRENT TASK STATUS SUMMARY

| Task | Feature HEAD | Development State | Live State | Integration State |
|---|---|---|---|---|
| ReadEmailTask | `0631786` | COMPLETE | validated | Integrated into `integration/aoz` |
| QuestTask | `8acdfdf` | Final exit checkpoint complete | final-exit live validation NOT YET EXECUTED | NOT integrated |
| MonsterTask | `f09363f` | FOUND-path checkpoint complete; broader Task still in progress | FOUND path live PASS | NOT integrated |
| GatherTask | existing baseline/shared dependency | existing | existing | existing baseline |

Do NOT describe QuestTask or MonsterTask as fully complete.

---

# 7. READEMAILTASK — AUTHORITATIVE STATUS

Workspace:

```text
D:\Automation AI Tool\AOZ_READ_EMAIL
```

Feature branch:

```text
feature/read-email-task
```

Feature HEAD:

```text
0631786 fix: resolve ReadEmailTask neutral state correctly
```

Integration result:

```text
PASS
```

Integrated into:

```text
integration/aoz
```

Integration HEAD:

```text
2fb599c merge: integrate ReadEmailTask
```

Post-merge regression:

```text
55 passed
0 failed
ALL TESTS PASSED
```

Conflict:

```text
NONE
```

Shared-lock violation:

```text
NONE
```

Feature branch is preserved.

Intentional untracked diagnostics/live utilities remain.

Never stage those automatically.

ReadEmailTask is the best current reference Task for a completed Task lifecycle.

---

# 8. QUESTTASK — AUTHORITATIVE STATUS

Workspace:

```text
D:\Automation AI Tool\AOZ_QUEST
```

Branch:

```text
feature/quest-task
```

Current HEAD:

```text
8acdfdf feat: add QuestTask final exit navigation
```

Previous important checkpoint:

```text
aaf1daa feat: finalize QuestTask growth pass scope
```

---

## 8.1 Final Growth semantics

Current finalized Growth behavior:

- only the currently auto-expanded Growth reward group is processed;
- Claim loop is allowed;
- Gift icon is NOT clicked;
- `GROWTH_COMPLETE` means current group processing is complete;
- remaining collapsed groups are intentionally left for future runs.

Do not reintroduce Gift expansion without a new approved business requirement.

---

## 8.2 Final exit behavior

After:

```text
GROWTH_COMPLETE
```

QuestTask automatically exits until one of these terminal states is reached:

```text
MAIN_CITY
WORLD_MAP
```

Both are valid success terminals.

Results:

```text
SUCCESS_MAIN_CITY
SUCCESS_WORLD_MAP
FINAL_EXIT_FAILED
```

Technical guard:

```text
FINAL_EXIT_MAX_STEPS = 8
```

This is a technical safety guard, not a business assumption.

Final-exit algorithm:

```text
capture fresh screenshot
→ detect MAIN_CITY
→ detect WORLD_MAP
→ if either terminal:
     STOP SUCCESS
→ otherwise:
     ESC exactly once
→ repeat
```

No blind multi-ESC is allowed.

Guard exhaustion:

```text
FINAL_EXIT_FAILED
```

and STOP.

---

## 8.3 Reused terminal detectors

MAIN_CITY:

Existing QuestTask detection using existing shared `Frame` architecture.

No new MAIN_CITY template was created.

WORLD_MAP:

Reuses existing Gather detection assets:

```text
GatherFrame("world_map_ready")
GatherFrame("world_map_castle")
```

Existing assets:

```text
patterns/Gather/frame_world_map_ready.png
patterns/Gather/frame_world_map_castle.png
```

WORLD_MAP confirmation is composite:

```text
radar/ready evidence
AND
castle evidence
```

No new WORLD_MAP template was created.

No shared file was modified for this checkpoint.

---

## 8.4 Final exit offline validation

Checkpoint regression:

```text
48 passed
0 failed
0 skipped
```

Validated scenarios:

```text
Already MAIN_CITY
→ SUCCESS_MAIN_CITY
→ 0 final-exit ESC

Already WORLD_MAP
→ SUCCESS_WORLD_MAP
→ 0 final-exit ESC

1 ESC → MAIN_CITY
PASS

1 ESC → WORLD_MAP
PASS

multiple intermediate screens → MAIN_CITY
PASS

multiple intermediate screens → WORLD_MAP
PASS

fresh screenshot between ESC actions
PASS

guard exhaustion
→ exactly 8 ESC
→ FINAL_EXIT_FAILED
PASS

full QuestTask.run() → SUCCESS_MAIN_CITY
PASS

full QuestTask.run() → SUCCESS_WORLD_MAP
PASS
```

Git checkpoint:

```text
8acdfdf feat: add QuestTask final exit navigation
```

Committed files only:

```text
quest_task.py
test_quest_task.py
```

Patterns/assets committed:

```text
NONE
```

Shared-lock violation:

```text
NONE
```

Integration:

```text
NOT APPROVED
NOT PERFORMED
```

Live status:

```text
CONTROLLED FINAL-EXIT LIVE VALIDATION NOT YET EXECUTED
```

This is the next logical Quest business validation.

---

# 9. MONSTERTASK — AUTHORITATIVE STATUS

Workspace:

```text
D:\Automation AI Tool\AOZ
```

Branch:

```text
feature/monster-task
```

Current HEAD:

```text
f09363f fix: detect Monster search found via cyan verification
```

Important previous checkpoints:

```text
adb4337 feat: improve shared LDPlayer input handling
8bd1a45 feat: add instance-safe Android shell input
28bdbe8 feat: implement MonsterTask Android level setter
```

---

## 9.1 Monster FOUND-path checkpoint

Checkpoint:

```text
f09363f fix: detect Monster search found via cyan verification
```

Committed files only:

```text
monster_task.py
patterns/Monster/frame_monster_search_found.png
```

Explicitly excluded:

```text
test_monster_task.py
test_monster_live_transitions.py
patterns/Monster/frame_monster_search_found.pickle
patterns/Monster/frame_monster_search_base.*
patterns/Gather/**
new_parterns/**
patterns/Monster/monster_report_icon.png
Monster Report / remembered-tab changes
_click_go changes
_click_level_decrease changes
other experimental/diagnostic changes
```

---

## 9.2 FOUND detector

Production detector uses:

```text
_detect_msf_multimatch(...)
```

Behavior:

- full-image matching;
- multi-match;
- cyan/light-blue arrow verification;
- `_detect_state()` invokes the new detector.

The dirty `frame_monster_search_found.pickle` contains an experimental tighter `ref_box`.

That dirty `ref_box` is NOT required by production `_detect_msf_multimatch()`.

Therefore:

```text
patterns/Monster/frame_monster_search_found.pickle
```

must remain outside the FOUND checkpoint unless a future independent requirement justifies it.

---

## 9.3 Controlled live FOUND validation

Command previously used:

```text
python test_monster_live_transitions.py --test 4 --level 8
```

Required entry:

```text
WORLD_MAP_READY
```

Observed flow:

```text
WORLD_MAP_READY
→ Radar
→ Monster Report already active (remembered tab)
→ MONSTER_SEARCH_BASE
→ production _set_level(8)
→ Level 8
→ Go
→ MONSTER_SEARCH_FOUND
```

Live log included:

```text
[MonsterTask] Monster Report already active (remembered tab)
[MonsterTask] MONSTER_SEARCH_BASE detected (score=0.0000)
[MonsterTask] Level set to 8
[MonsterTask] Searching at level 8
[MonsterTask] FOUND at level 8 (score=0.0381)
```

Result:

```text
Terminal:
FOUND

Final level:
8

End state:
MONSTER_SEARCH_FOUND

Status:
PASS
```

Safety confirmation:

```text
No level decrease after FOUND
No monster click
No Attack
No Formation
No Set Out
No combat interaction
```

---

## 9.4 Monster regression caveat

Earlier detector-validation evidence reported:

```text
Episode recall:
8/8 = 100%

Frame precision:
100%

False positives:
0

Automated suite:
148/148 PASS
```

However, Git Manager later reran the current broader dirty `test_monster_task.py` working tree and observed:

```text
105/117 PASS
```

Therefore:

Do NOT describe `f09363f` as a full 148/148 regression-clean checkpoint.

The checkpoint is accepted because of:

- isolated committed diff;
- targeted detector evidence;
- controlled live FOUND-path PASS.

The broader Monster worktree is still dirty and must be treated carefully.

---

## 9.5 Next Monster scope

The next separate candidate scope is:

```text
Monster Report / remembered-tab entry flow
```

Potential production pieces already identified in dirty `monster_task.py`:

```text
Monster Report template initialization
_open_resource_search remembered-tab handling
_locate_monster_report
_select_monster_report
run/execute remembered-tab branch
```

Potential asset:

```text
patterns/Monster/monster_report_icon.png
```

Do NOT automatically include:

```text
patterns/Gather/frame_resource_search.pickle
patterns/Monster/frame_monster_search_base.*
patterns/Monster/frame_monster_search_found.pickle
new_parterns/**
test_monster_live_transitions.py
_click_go
_click_level_decrease
unrelated test hunks
```

`test_monster_task.py` contains a large mixed accumulated diff.

Any future checkpoint must audit and selectively stage only directly relevant test hunks.

---

# 10. FILE OWNERSHIP MODEL

Every Task must classify files into:

```text
OWN
READ-ONLY
SHARED/LOCKED
```

before coding.

---

## 10.1 Typical OWN files

Task-owned examples:

```text
monster_task.py
test_monster_task.py
patterns/Monster/**

quest_task.py
test_quest_task.py
Quest-specific patterns/assets

read_email_task.py
test_read_email_task.py
ReadEmail-specific patterns/assets
```

Diagnostic/live utilities are normally Task-owned but are NOT automatically committed.

---

## 10.2 READ-ONLY examples

A Task must not modify another Task's business files.

Examples:

```text
MonsterTask agent must not modify QuestTask files.
QuestTask agent must not modify MonsterTask files.
```

`new_parterns/**` should normally be treated as source/reference material, not casually modified by coding agents.

---

## 10.3 SHARED/LOCKED examples

The following categories are shared/locked:

```text
ldplayer_adapter.py
shared/base Task infrastructure
shared state/result definitions
Navigator/shared navigation
shared detector/helper modules
Task registry
Script Runner
global config
workflow/handoff files
cross-Task integration infrastructure
```

If a Task requires a shared modification:

```text
STOP
→ report exact file
→ report exact reason
→ report exact proposed API/change
→ report affected Tasks
→ wait for approval
```

Do not modify shared files first and ask later.

---

# 11. LANDMARK / TEMPLATE RULE

Before implementing any new state/action target:

The user must explicitly confirm the unique landmark.

Required sequence:

```text
business semantic confirmed
→ exact unique UI landmark confirmed
→ source screenshot supplied
→ template/detector work allowed
```

Do NOT proceed from vague semantics alone.

Example:

```text
"Attack button is the unique landmark for MONSTER_ACTION_MENU"
```

is acceptable because the exact UI element is identified.

---

# 12. SOURCE SCREENSHOT RULE

Preferred workflow for a new UI landmark/template:

```text
1. user places source screenshot into designated project source folder
2. agent reads that supplied image
3. agent crops/builds template
4. agent validates positive/negative behavior
```

Do NOT ask the coding agent to capture a new source image itself unless the user explicitly requests that.

Source screenshots and production templates are different artifact classes.

Do not automatically commit source screenshots with implementation.

---

# 13. LIVE TEST SAFETY CONTRACT

Before any controlled live test or live validation, the agent must state:

```text
required entry state
preconditions
allowed actions
forbidden actions
expected transition/result
stop condition
recovery/fail-closed rule
```

Do not start if the required entry state is not confirmed.

---

# 14. HUMAN ENTRY WAIT

If the emulator is not at the required entry state, only these approaches are allowed:

1. Ask the user to manually move the game to the required entry state.

OR

2. Use a HUMAN ENTRY WAIT utility.

During HUMAN ENTRY WAIT:

Allowed:

```text
display required entry state
wait passively
user manually navigates
user presses Enter
capture fresh screenshot
recheck
continue waiting if not correct
Q/q abort
```

Forbidden during HUMAN ENTRY WAIT:

```text
click
ESC
send key
swipe
Android shell action
automatic game navigation
```

HUMAN ENTRY WAIT is only for controlled live validation/diagnostic utilities.

Production flow must NOT depend on manual human navigation between internal states.

---

# 15. LIVE-INTERACTION WARNING RULE

If a prompt to an agent contains direct game interaction such as:

```text
click
ESC
keyboard input
swipe
ADB action
live test
```

the prompt must clearly warn the human at the beginning that the agent may interact with the game/emulator.

The human should release the game and not manually interfere while the agent acts.

Exception:

During an approved HUMAN ENTRY WAIT, manual navigation is expected until handoff.

---

# 16. GIT MUTATION POLICY

Read-only Git audit does not require approval.

Examples:

```text
git status
git diff
git log
git show
git branch --show-current
git diff --cached
```

Mutating operations require approval before the exact command is issued.

Examples:

```text
git add
git commit
git merge
git reset
git restore
git stash
git checkout/switch if it changes worktree state
git clean
```

Once the exact mutating command has already been approved and issued, do not ask approval again merely to repeat it.

---

# 17. GIT HARD RULES

Never use:

```text
git add .
```

Prefer exact file staging:

```text
git add -- file1 file2
```

For mixed files, use selective/patch staging.

Do not:

```text
reset dirty worktrees casually
stash dirty worktrees automatically
clean untracked files automatically
switch dirty feature worktrees casually
```

Do not interpret PowerShell prompt/transcript text as repository errors.

---

# 18. PAGER RULE

For potentially long Git output, set:

```powershell
$env:GIT_PAGER = "cat"
$env:PAGER = "cat"
```

Use:

```text
git --no-pager ...
```

Prefer short commands.

The human has difficulty with very long pasted PowerShell scripts.

Give one or a few simple commands at a time.

---

# 19. WINDOWS PATH RULE

Prefer commands such as:

```powershell
git -C "D:\Automation AI Tool\AOZ_QUEST" status --short
```

instead of assuming the terminal is already in the correct directory.

---

# 20. TESTING RULE

A passing automated suite is necessary but not always sufficient.

A Task or slice may additionally require:

```text
detector validation
controlled live transition
business terminal validation
recovery validation
integration regression
```

Do not declare Task COMPLETE solely because unit/offline tests pass.

---

# 21. CONTROLLED LIVE TEST RULE

A controlled live test must have:

```text
known entry state
known parameters
allowed branches
action budget
expected terminal
recovery
stop condition
```

Do not let an agent "explore" the live game freely.

---

# 22. RECOVERY RULE

Recovery must be deterministic.

Preferred:

```text
ESC once
→ fresh screenshot
→ verify target state
```

If an explicitly approved safe fallback exists:

```text
safe deterministic click once
→ verify
```

Do NOT:

```text
spam ESC
random click
try many points
continue after recovery cannot be verified
```

Unknown recovery state:

```text
FAIL CLOSED
```

---

# 23. QUEUE_FULL SPECIAL RULE

For AOZ `QUEUE_FULL` recovery:

Primary recovery:

```text
ESC
```

Approved fallback:

A deterministic screen corner click.

Any of the four corners is known safe.

Do not click randomly.

Use one deterministic selected corner.

---

# 24. SEARCH FAILED SPECIAL RULE

For Gather flow:

When resource search fails:

```text
RESOURCE_ACTION_MENU does NOT appear
```

Therefore:

If search failure is visually confirmed and `RESOURCE_ACTION_MENU` also appears detected, treat the action-menu detection as a false positive.

Do not treat them as simultaneous valid states.

---

# 25. MONSTER ACTION MENU LANDMARK

Approved unique landmark:

```text
Attack button
```

This is the unique landmark for:

```text
MONSTER_ACTION_MENU
```

Do not redefine this without new user approval.

---

# 26. MONSTER FORMATION DETECTOR

Monster formation screen is visually the same structural formation screen as Gather.

Existing Set Out-based formation detector may be reused unless a future live case proves otherwise.

Do not create a duplicate formation detector without evidence.

---

# 27. TASK CHECKPOINT WORKFLOW

Each small Task slice should follow:

```text
1. map state → action → expected state
2. confirm semantic
3. confirm exact unique landmark
4. confirm ownership
5. implement narrow scope
6. automated validation
7. human review
8. controlled live validation if required
9. Git checkpoint
10. only then proceed to next slice
```

Do not implement an entire new Task in one large autonomous patch.

---

# 28. GIT CHECKPOINT REVIEW

Before any checkpoint:

```text
git status
git diff
git diff --cached
untracked file audit
ownership audit
shared-lock audit
```

After staging:

```text
git diff --cached --name-status
git diff --cached --check
git diff --cached
```

After commit:

```text
git log -1 --oneline --decorate
git show --name-status --format="" HEAD
git diff --cached --name-status
git status --short
```

The commit must match the approved slice exactly.

---

# 29. INTEGRATION RULE

Do not integrate a Task merely because a feature commit exists.

Integration requires appropriate readiness:

```text
feature checkpoint
required live validation
recovery validation
regression
shared-lock review
```

Then:

```text
feature branch
→ integration/aoz
→ post-merge regression
→ main
```

Do not merge Task branches into each other.

---

# 30. TASK COMPLETE CRITERIA

Only declare:

```text
TASK COMPLETE
```

when required evidence for that Task is satisfied.

Typical criteria:

```text
automated tests PASS
detector validation PASS
required live transitions PASS
business terminal branches validated
final recovery PASS
regression PASS
feature checkpoint PASS
integration/aoz merge PASS
post-merge regression PASS
conflict NONE
shared-lock violation NONE
```

Not every internal slice must satisfy full Task-complete criteria.

---

# 31. APPLICATION INTEGRATION REQUIREMENT

`AOZ Application Integration Agent` owns the future application layer.

Its responsibility is to combine independent Worker Tasks such as:

```text
MonsterTask
QuestTask
GatherTask
ReadEmailTask
future Tasks
```

into a unified callable application system.

Task implementations should not be tightly coupled to CLI-only execution.

Each Task should move toward a common contract such as:

```python
result = task.run(context)
```

with structured:

```text
input/config
entry validation
result enum
terminal state
failure reason
action counts/diagnostics where useful
```

Application Integration must not duplicate Task business logic.

---

# 32. FIRST ACTION FOR AOZ-MANAGER

The first action after agent automation is enabled must be READ-ONLY.

Do NOT start coding immediately.

Recommended first assignment:

```text
Audit the AOZ project using this handoff as the expected source-of-truth.

Verify:

- worktrees
- branches
- HEADs
- tracked dirty state
- untracked files
- staged indexes
- current Task status
- ownership boundaries
- shared-lock boundaries
- integration state

Do not modify files.
Do not stage.
Do not commit.
Do not merge.
Do not stash.
Do not reset.
Do not clean.
Do not run live game interaction.

Return discrepancies only.
```

Only if the audit matches this handoff should autonomous development continue.

---

# 33. RECOMMENDED NEXT WORK ORDER

Recommended sequence:

```text
1. Freeze current project
2. aoz-manager read-only audit
3. reconcile any mismatch
4. QuestTask controlled final-exit live validation
5. QuestTask Git/integration readiness review
6. MonsterTask dirty-worktree inventory
7. isolate Monster Report / remembered-tab scope
8. targeted Monster offline tests
9. controlled live validation
10. Monster checkpoint
11. integration readiness review
12. Application Integration contract normalization
```

---

# 34. QUEST NEXT ACTION

Next Quest business action:

```text
Controlled final-exit live validation
```

Baseline:

```text
8acdfdf feat: add QuestTask final exit navigation
```

Do not modify code before live validation unless a new issue is discovered.

Before executing live:

The agent must state:

```text
required entry state
preconditions
allowed actions
forbidden actions
expected terminal
stop condition
fail-closed behavior
```

Integration remains NOT APPROVED until validation returns to Git Manager.

---

# 35. MONSTER NEXT ACTION

Do NOT start by "cleaning" the Monster worktree.

First run a read-only inventory.

Classify remaining dirty/untracked files as:

```text
CANDIDATE NEXT CHECKPOINT
DIAGNOSTIC
SOURCE
UNRELATED
SHARED-LOCK RISK
UNKNOWN
```

Then isolate only the Monster Report / remembered-tab scope.

Current likely candidate production scope:

```text
monster_task.py selected hunks only:
- Monster Report template init
- _open_resource_search remembered-tab logic
- _locate_monster_report
- _select_monster_report
- run/execute remembered-tab branch

patterns/Monster/monster_report_icon.png
```

Do not include other dirty Monster changes unless separately reviewed.

---

# 36. AGENT STOP CONDITIONS

Any agent must STOP immediately if:

```text
wrong branch
wrong worktree
unexpected HEAD
shared file change required
new landmark required
business semantics unclear
live entry state not confirmed
test failure outside current scope
unexpected dirty shared file
merge conflict
multiple plausible recovery behaviors
unapproved Git mutation required
```

Report the exact blocker.

Do not improvise.

---

# 37. HUMAN APPROVAL BOUNDARIES

Human approval is required when:

```text
changing scope
adding a new landmark
modifying SHARED/LOCKED file
introducing new live behavior
running risky live interaction
performing a new Git mutation
merging/integrating
choosing between multiple plausible business behaviors
```

Human approval is NOT required for:

```text
read-only audit
continuing an already-approved exact command/workflow
re-running a previously approved corrective workflow where only one reasonable action remains
```

---

# 38. EXPECTED AOZ-MANAGER REPORT FORMAT

For each delegated slice, report:

```text
TASK:
WORKSPACE:
BRANCH:
BASE HEAD:

SCOPE:
OWN FILES:
READ-ONLY FILES:
SHARED/LOCKED FILES:

ENTRY STATE:
LANDMARK:
ALLOWED ACTIONS:
FORBIDDEN ACTIONS:

IMPLEMENTED:
TEST RESULT:
LIVE RESULT:
GIT STATUS:
SHARED-LOCK STATUS:

NEXT REQUIRED APPROVAL:
```

This makes multi-agent coordination auditable.

---

# 39. DO NOT LOSE THESE CURRENT CHECKPOINTS

Authoritative checkpoints as of this handoff:

```text
main
fcfe7e6

integration/aoz
2fb599c merge: integrate ReadEmailTask

ReadEmailTask
0631786 fix: resolve ReadEmailTask neutral state correctly

QuestTask
8acdfdf feat: add QuestTask final exit navigation

MonsterTask
f09363f fix: detect Monster search found via cyan verification

Monster shared adapter checkpoints
adb4337 feat: improve shared LDPlayer input handling
8bd1a45 feat: add instance-safe Android shell input

Monster Android level setter
28bdbe8 feat: implement MonsterTask Android level setter
```

Do not rewrite these histories unless an explicit Git recovery plan is approved.

---

# 40. FINAL OPERATING PRINCIPLE

The project should optimize for:

```text
deterministic state transitions
small isolated changes
explicit UI landmarks
fail-closed behavior
fresh screenshot verification
strict ownership
reproducible Git checkpoints
safe live validation
clear human approval gates
agent specialization
application-level composability
```

The goal of automation is not maximum autonomy.

The goal is reliable autonomous execution inside explicit boundaries.

---

# 41. BOOTSTRAP PROMPT FOR AOZ-MANAGER

Use the following as the first instruction to the manager agent:

```text
You are aoz-manager for the AOZ Automation project.

Read AOZ_AUTOMATION_MASTER_HANDOFF.md completely before doing anything.

Your first task is READ-ONLY project reconciliation.

Verify all documented:
- worktrees
- branches
- HEADs
- dirty tracked files
- untracked files
- staged indexes
- Task status
- shared-lock boundaries
- integration state

Do not modify code.
Do not stage files.
Do not commit.
Do not merge.
Do not stash.
Do not reset.
Do not clean.
Do not switch dirty branches.
Do not run live game interaction.

If the local repository state differs from the handoff:
STOP and report the exact discrepancy.

If everything matches:
report PROJECT STATE VERIFIED and propose the next Task according to the handoff.

All future work must preserve:
- Task ownership
- shared-lock approval
- landmark approval
- controlled live-test entry-state rules
- Git approval rules
- feature → integration/aoz → main flow
- no git add .
```

---

# END OF HANDOFF
