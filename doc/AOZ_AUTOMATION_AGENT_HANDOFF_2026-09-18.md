# AOZ AUTOMATION — AGENT HANDOFF

**Handoff date:** 2026-09-18  
**Purpose:** Chuyển dự án AOZ Automation từ workflow điều phối thủ công sang workflow multi-agent trên Antigravity/OpenCode, đồng thời giữ nguyên Git discipline, ownership, live-test safety và các business decision đã chốt.

---

## 1. Mục tiêu chuyển giao

Mô hình mong muốn:

```text
User
  ↓
aoz-manager
  ├─ Quest Worker
  ├─ Monster Worker
  ├─ Gather Worker
  ├─ ReadEmail Worker
  ├─ Git Manager
  ├─ Documentation / Context Agent
  └─ AOZ Application Integration Agent
       ↓
   integration/aoz
```

`aoz-manager` là orchestrator chính. Không recreate các Task đã tồn tại. Không bootstrap lại source từ đầu.

Việc đầu tiên khi agent nhận handoff này phải là **READ-ONLY RECOVERY / PREFLIGHT** trên toàn bộ AOZ worktrees.

---

# 2. Recovery / Preflight bắt buộc

Trước khi bất kỳ agent nào sửa code, stage, commit, live test hoặc integrate:

1. Liệt kê toàn bộ worktrees thực tế.
2. Đọc branch + HEAD của từng worktree.
3. Đọc `git status --short`.
4. Đọc staged index.
5. Xác định tracked/untracked changes.
6. Xác định Task ownership.
7. Xác định SHARED-LOCKED files.
8. Xác định checkpoint nào đã hoàn tất.
9. Xác định live validation / integration nào còn pending.
10. So sánh trạng thái thực tế với handoff này.

Trong recovery tuyệt đối không:

```text
git reset
git stash
git clean
git restore
git checkout -- <file>
git rebase
git merge
git add
git commit
discard work
overwrite untracked diagnostics
```

Nếu handoff khác repository, **repository state là nguồn sự thật**, nhưng agent phải report discrepancy trước khi sửa.

---

# 3. Tooling / Runtime

```text
IDE:
Antigravity IDE 2.x

Agent runtime:
OpenCode

Primary orchestrator:
aoz-manager

Implementation model thường dùng:
MiMo v2.5 Free
```

Hướng triển khai:

- Antigravity tiếp tục là IDE.
- OpenCode là agent runtime.
- `aoz-manager` là primary/default agent.
- Git Manager, Documentation, Task Workers, Application Integration là specialists/subagents.
- Worker không tự bypass Git Manager cho integration-sensitive work.

---

# 4. Kiến trúc Task

Nguyên tắc:

> **Một business flow = một Task.**

Các Task hiện có/đã biết:

```text
MonsterTask
QuestTask
GatherTask
ReadEmailTask
```

Không gom các flow thành một script automation lớn.

Mỗi Task về sau cần có khả năng gọi programmatically để phục vụ application/GUI layer.

`AOZ Application Integration Agent` chịu trách nhiệm gom các Worker Task thành application layer thống nhất. Các khái niệm nên hướng tới:

```text
start()
run()
status
result
events
config
terminal states
fail-closed behavior
```

Không tự ý đổi shared Task interface nếu chưa qua shared-lock/Git review.

---

# 5. Git / Ownership

## 5.1 Quy tắc chung

- Mỗi Task phát triển trên branch/worktree riêng.
- Worker chỉ sửa file thuộc OWN scope.
- Business logic Task khác là READ-ONLY.
- Shared framework là SHARED-LOCKED.
- Không `git add .`.
- Không merge trực tiếp feature Task này vào feature Task khác.
- Integration qua Git Manager và `integration/aoz`.

---

## 5.2 QuestTask

Known worktree:

```text
D:\Automation AI Tool\AOZ_QUEST
```

Known branch:

```text
feature/quest-task
```

Known committed HEAD tại thời điểm handoff:

```text
8acdfdf feat: add QuestTask final exit navigation
```

**Phải verify lại bằng Git trước khi làm tiếp.**

### OWN

```text
quest_task.py
Quest-specific tests
patterns/Quest/**
Quest-specific live/diagnostic utilities
Quest-specific reports khi được scope
```

### READ-ONLY

```text
business logic Task khác
tests Task khác
patterns Task khác
new_parterns/**
```

### SHARED-LOCKED

Ví dụ:

```text
ldplayer_adapter.py
shared/base Task
shared Task state/result
Navigator/shared detectors/helpers
Task registry
Script Runner
global config
shared integration contracts
shared workflow/handoff files
```

Nếu cần shared change:

```text
STOP
→ báo aoz-manager
→ Git Manager review
→ Worker không tự sửa
```

---

# 6. Source Screenshot Policy

`new_parterns/**` là nguồn ảnh thật do user cung cấp và **READ-ONLY**.

Agent được phép:

```text
read
measure
crop
build derived template/pattern
hash
offline validate
```

Không được:

```text
modify
overwrite
rename
move
delete
replace
tạo placeholder giả
```

Khi cần landmark/template mới:

1. Yêu cầu user đặt ảnh thật vào đúng `new_parterns`.
2. Agent đọc/crop/build template từ ảnh đó.
3. Source ảnh giữ nguyên.

Không tự capture source ảnh nếu user chưa yêu cầu.

---

# 7. Detection Convention

Project convention:

```text
cv2.TM_SQDIFF_NORMED
lower score = better
standard threshold = 0.15
```

Không hạ threshold chỉ để ép PASS.

Detector phải ưu tiên:

- positive validation,
- negative validation,
- false-positive review,
- real-screen evidence khi có.

---

# 8. Landmark Confirmation Rule

Trước khi code/delegate bất kỳ **state/action target mới**, phải chốt **exact unique landmark** với user.

Không chỉ chốt semantic như:

```text
"mở Growth"
"thoát Quest"
"reward group"
```

Phải xác định UI element cụ thể.

Nếu project đã có validated/shared detector thì reuse, không tạo landmark mới.

---

# 9. GLOBAL AOZ LIVE TEST POLICY

Áp dụng cho toàn bộ dự án AOZ hiện tại và Task tương lai.

Trước mọi controlled live test / live validation phải nêu:

```text
Required entry state
Preconditions
Allowed actions
Forbidden actions
Expected transition/result
Stop condition
Recovery / fail-closed rule
```

Không bắt đầu live test khi entry state chưa được xác nhận.

Có hai cách hợp lệ:

### A. User tự đưa game về entry trước khi chạy

hoặc:

### B. HUMAN ENTRY WAIT

```text
display required entry
wait passively
user manually navigates
ENTER → fresh screenshot + re-detect
sai → tiếp tục wait
Q/q → abort
```

Trong HUMAN ENTRY WAIT:

```text
click = 0
ESC = 0
game key = 0
swipe = 0
Android shell = 0
automatic navigation = 0
```

Invalid console input:

```text
no screenshot
no recheck increment
no emulator interaction

print:
Press ENTER to recheck, or Q to abort.
```

Production không được phụ thuộc user điều hướng giữa internal states.

HUMAN ENTRY WAIT chỉ dùng cho controlled validation / diagnostics.

---

# 10. Live Interaction Warning

Nếu prompt/lệnh sẽ tương tác trực tiếp với LDPlayer/game:

- Cảnh báo rõ ngay đầu.
- Sau khi entry được xác nhận, yêu cầu user nhả game.
- User không click/ESC/key/swipe/navigate cho đến khi test dừng.

Offline/read-only prompt phải nói rõ không tương tác game.

---

# 11. Approval Rule

Không hỏi approve lại nếu:

- workflow đã approve,
- chỉ còn một corrective hợp lý,
- bước tiếp theo chỉ tiếp tục/fix workflow cùng scope.

Phải hỏi approve nếu:

```text
scope thay đổi
new landmark
shared-lock change
new live behavior
nhiều phương án hợp lý
new risky/destructive action
```

---

# 12. QuestTask — Current Business State

QuestTask đã hoàn thành production qua:

```text
Slice 1
Slice 2
Growth current-group pass
Final exit navigation
```

Known production checkpoint:

```text
Workspace:
D:\Automation AI Tool\AOZ_QUEST

Branch:
feature/quest-task

HEAD:
8acdfdf feat: add QuestTask final exit navigation
```

Integration:

```text
NOT APPROVED
NOT MERGED
NOT INTEGRATED
```

---

# 13. QuestTask — Confirmed Landmarks / Semantics

## MAIN_CITY

Reuse shared detector.

Confirmed landmark:

```text
map_menu
```

bottom-left.

Last known shared implementation:

```text
aozutils/Navigator.py
Frame("main_city", "map_menu")
```

Không duplicate.

## WORLD_MAP

Reuse existing project detection.

Confirmed visual landmark:

```text
Castle icon bottom-left
```

Last reviewed implementation reuse:

```text
world_map_ready
world_map_castle
```

từ existing Gather patterns/detectors.

Không tạo detector WORLD_MAP mới nếu existing detector còn tồn tại.

## QUEST_BUTTON

Unique landmark:

```text
actual bottom navigation Quest icon + visible "Quest" label
```

Không nhầm floating Event/gift icon bên trái.

Click target phải detector-derived. Không hard-code coordinate.

## MC_QUEST_REWARD

Blue circular badge phía trên Quest bottom-nav button.

Nó quyết định **có nên mở Quest hay không**, không quyết định click ở đâu.

Không badge:

```text
NO_QUEST_REWARD_AVAILABLE
remain MAIN_CITY
```

## QUEST_DAILY

Daily Quest tab selected.

## DAILY_HAS_REWARD

Circular notification indicator trên Daily Quest tab.

## Daily Chest

Nếu no Daily badge → skip.

Nếu có reward:

```text
detect opened prefix
target first closed chest immediately to the right
click one valid chest
```

Không loop hết chest.

## QUEST_REWARD_POPUP

Unique landmark:

```text
"Congratulations, you got"
```

Behavior:

```text
detect
ESC exactly once
fresh screenshot
verify popup closed
verify QUEST_DAILY
```

## GROWTH_TAB_ACTION

Unique landmark:

```text
visible text "Growth Quest"
```

## QUEST_GROWTH

Growth Quest selected state.

## GROWTH_CLAIM_ACTION

Unique landmark:

```text
green Claim button
```

## GROWTH_GROUP_HAS_REWARD

Unique landmark:

```text
gift icon on Growth group header
```

Dynamic `xN` không thuộc landmark.

Detector này giữ lại cho diagnostics/future use nhưng **không còn nằm trong finalized production Growth flow**.

---

# 14. Final Growth Business Rule

Growth production đã chốt scope đơn giản:

```text
QUEST_DAILY
→ detect Growth tab
→ click once
→ fresh screenshot
→ verify QUEST_GROWTH

while Claim exists:
    select topmost Claim
    click once
    fresh screenshot
    verify QUEST_GROWTH
    re-detect Claim

when Claim = 0:
    GROWTH_COMPLETE
```

Semantic chính thức:

> `GROWTH_COMPLETE` = current auto-expanded Growth reward group của lần chạy hiện tại đã được xử lý và không còn Claim.

Không có nghĩa là đã vét hết Growth reward toàn game.

Production Growth không:

```text
scan remaining gift groups
click Gift group khác
scroll Growth list
exhaust all Growth rewards
use ">" fallback
```

Production Growth Gift clicks:

```text
0
```

---

# 15. Final Quest Exit Production Rule

Sau:

```text
GROWTH_COMPLETE
```

QuestTask tự thoát intermediate UI đến một trong hai terminal:

```text
MAIN_CITY
WORLD_MAP
```

Cả hai đều hợp lệ.

Algorithm:

```text
fresh screenshot
detect MAIN_CITY
detect WORLD_MAP

if MAIN_CITY:
    SUCCESS_MAIN_CITY
    STOP

if WORLD_MAP:
    SUCCESS_WORLD_MAP
    STOP

otherwise:
    ESC exactly once

fresh screenshot
re-detect terminals

repeat only while both false
```

Không blind multi-ESC.

Mỗi ESC phải có fresh screenshot + terminal detection trước ESC tiếp theo.

Known technical guard:

```text
FINAL_EXIT_MAX_STEPS = 8
```

Guard exhausted:

```text
FINAL_EXIT_FAILED
```

Không force:

```text
WORLD_MAP → MAIN_CITY
MAIN_CITY → WORLD_MAP
```

Production final exit không dùng HUMAN ENTRY WAIT.

---

# 16. Quest Automated Status at Current Checkpoint

Report tại final-exit checkpoint:

```text
48 passed
0 failed
0 skipped
```

Git checkpoint:

```text
Previous HEAD:
aaf1daa feat: finalize QuestTask growth pass scope

New HEAD:
8acdfdf feat: add QuestTask final exit navigation
```

Committed:

```text
quest_task.py
test_quest_task.py
```

Shared-lock violation:

```text
NONE
```

Patterns/assets changed:

```text
NONE
```

Staged index:

```text
EMPTY
```

Phải verify lại trước khi agent dựa vào các giá trị này.

---

# 17. QuestTask — Immediate Pending Work

Production Final Exit đã implement + commit.

Pending chính:

> **Controlled live validation riêng cho Final Exit slice.**

Không redesign QuestTask trước bước này nếu recovery không phát hiện inconsistency thật.

Preferred validation files:

```text
live_validation_final_exit.py
test_live_validation_final_exit.py
```

Có thể chưa tồn tại. Verify trước.

---

# 18. Final Exit Live Validation Design

Utility chỉ validate:

```text
QuestTask._run_final_exit()
```

Không rerun full QuestTask.

Required controlled entry:

```text
QUEST_GROWTH
```

Expected purpose:

```text
QUEST_GROWTH / intermediate Quest screen
→ ESC
→ fresh terminal detection
→ MAIN_CITY or WORLD_MAP
```

Sai entry → HUMAN ENTRY WAIT.

---

# 19. Final Exit Utility Instrumentation

Record:

```text
capture sequence
ESC attempts
ESC real-adapter delegation
click attempts
non-ESC key attempts
MAIN_CITY observations
WORLD_MAP observations
```

Allowed game action:

```text
ESC only
```

Forbidden:

```text
click
Claim
Gift
Quest button
Daily chest
Back-arrow click
swipe
Android shell navigation
non-ESC game key
blind multi-ESC
automatic recovery
```

Mỗi ESC cần evidence:

```text
ESC sequence number
pre-ESC capture sequence
underlying adapter delegated once
next fresh capture sequence
MAIN_CITY result
WORLD_MAP result
```

---

# 20. Final Exit Utility — Offline Tests First

Trước live:

```text
production _run_final_exit() actually invoked
QUEST_GROWTH entry accepted
HUMAN ENTRY WAIT works
ESC delegates once
click blocked
non-ESC key blocked
SUCCESS_MAIN_CITY → exit 0
SUCCESS_WORLD_MAP → exit 0
FINAL_EXIT_FAILED → non-zero
fresh capture between ESC #1 and ESC #2
```

Offline commands:

```powershell
python -m py_compile live_validation_final_exit.py
python -m py_compile test_live_validation_final_exit.py
python test_live_validation_final_exit.py
```

Không connect emulator trong offline tests.

Sau offline PASS:

```text
Git review/checkpoint utility
→ explicit live approval
→ controlled live validation
```

---

# 21. Final Exit Live Preconditions

Trước future live execution phải state rõ:

```text
Required entry:
QUEST_GROWTH

Preconditions:
- correct worktree/branch/HEAD
- emulator connected
- render 400x652
- game at QUEST_GROWTH or HUMAN ENTRY WAIT
- no unrelated controller on same emulator
- production _run_final_exit() is code under test

Allowed:
- fresh screenshots
- MAIN_CITY/WORLD_MAP detection
- ESC if neither terminal detected

Forbidden:
- click
- non-ESC key
- swipe
- shell navigation
- manual interaction after entry confirmed
- arbitrary recovery
- code/pattern changes during live

Success:
SUCCESS_MAIN_CITY
or
SUCCESS_WORLD_MAP

Failure:
FINAL_EXIT_FAILED
BLOCKED_BY_USER
safety violation
unexpected exception
```

---

# 22. Quest Integration Gate

Chưa integrate QuestTask.

Expected sequence:

```text
1. Build/review Final Exit live utility
2. Offline utility PASS
3. Git checkpoint utility
4. Controlled Final Exit live validation
5. Live PASS
6. Git Manager review
7. Explicit integration approval
8. Integrate feature/quest-task via Git Manager
9. Post-merge regression
```

Không skip trực tiếp tới integration.

---

# 23. Other AOZ Tasks — Recovery Notes

## ReadEmailTask

Last known historical state:

```text
Workspace:
D:\Automation AI Tool\AOZ_READ_EMAIL

Branch:
feature/read-email-task

Feature HEAD:
0631786 fix: resolve ReadEmailTask neutral state correctly
```

Last known integration result:

```text
Integrated into:
integration/aoz

Integration HEAD at that time:
2fb599c merge: integrate ReadEmailTask

Regression:
55 passed
0 failed
```

Historical only. Recover actual current state.

## MonsterTask

Known workspace:

```text
D:\Automation AI Tool\AOZ
```

Known branch:

```text
feature/monster-task
```

MonsterTask vẫn là existing work. Không recreate.

Confirmed landmark:

```text
Attack button = unique landmark for MONSTER_ACTION_MENU
```

Monster formation có thể reuse existing Set Out-based formation detector nếu real live case không chứng minh ngược lại.

## GatherTask

Existing Gather code cung cấp một số reusable world-map patterns/detectors.

Known rules:

- Search Failed → Resource Action Menu không được xuất hiện.
- RESOURCE_ACTION_MENU detection trong visually confirmed Search Failed là false positive.
- `QUEUE_FULL` recovery: primary ESC, deterministic corner fallback nếu cần.
- Source image policy giống toàn dự án.

Recover actual current branch/worktree trước khi sửa.

---

# 24. Integration Branch / Worktree

Historically:

```text
integration/aoz
D:\Automation AI Tool\AOZ_INTEGRATION
```

Không assume historical HEAD còn current.

Git Manager phải inspect actual integration state.

---

# 25. Source Synchronization Before Agent Automation

Trước autonomous multi-agent execution:

1. Enumerate all worktrees.
2. Record current HEAD từng worktree.
3. Record uncommitted tracked changes.
4. Record untracked diagnostics/source files.
5. Record staged index.
6. Record feature branch divergence vs integration.
7. Không auto pull/rebase/merge feature worktree.
8. Git Manager quyết định sync/integration.
9. Agent làm trong assigned worktree, không copy source thủ công giữa directories.

Nguồn sự thật:

```text
Git + assigned worktree
```

không phải chat memory.

---

# 26. Recommended Agent Queue

Sau khi `aoz-manager` trả RESUME STATE:

```text
Priority 1 — QuestTask
verify HEAD 8acdfdf
→ create/review Final Exit live utility
→ offline PASS
→ Git checkpoint utility
→ controlled live validation
→ Git Manager review
→ integrate only after approval

Priority 2 — MonsterTask
recover current checkpoint
→ continue unfinished slices
→ do not recreate

Priority 3 — Application Integration
review Task interfaces
→ design/common lifecycle
→ no shared contract modification without review

Priority 4 — Gather / ReadEmail / future Tasks
→ same ownership + live-safety workflow
```

---

# 27. aoz-manager Bootstrap / Resume Prompt

```text
AOZ MANAGER — RESUME PROJECT FROM EXISTING WORKTREES

Do not recreate any Task.

First perform a READ-ONLY recovery/preflight across all existing AOZ
worktrees.

Recover and report:

- worktree paths
- current branches
- current HEADs
- tracked modifications
- untracked files
- staged index
- Task ownership
- SHARED-LOCKED files
- completed checkpoints
- pending validations
- pending integrations
- integration/aoz current state

Do NOT:

- reset
- stash
- discard
- rebase
- merge
- stage
- commit
- modify files

during recovery.

Current QuestTask anchor to verify:

Workspace:
D:\Automation AI Tool\AOZ_QUEST

Branch:
feature/quest-task

Expected HEAD:
8acdfdf feat: add QuestTask final exit navigation

Expected Quest status:

- Slice 1 implemented/validated
- Slice 2 implemented/validated
- Growth finalized to current auto-expanded group only
- Final Exit production implemented
- automated regression at checkpoint: 48/48 PASS
- integration NOT approved

QuestTask next pending work:

1. Prepare a Quest-specific Final Exit controlled live validation utility.
2. Utility must call real production:
   QuestTask._run_final_exit()
3. Required controlled entry:
   QUEST_GROWTH
4. HUMAN ENTRY WAIT only when entry is wrong.
5. Offline validation first.
6. Git review/checkpoint utility.
7. Request explicit live approval.
8. Controlled Final Exit live validation.
9. After live PASS, return to Git Manager for integration review.

Also recover MonsterTask, GatherTask, ReadEmailTask, and integration/aoz
from the repository instead of recreating or guessing their state.

Use existing AOZ ownership/shared-lock rules.

Return a RESUME STATE report and proposed execution queue BEFORE making
changes.
```

---

# 28. Escalation Rules

Worker phải STOP + escalate khi:

```text
shared-file change required
global detector change required
integration conflict
file owned by another Task
source screenshot missing
new landmark required
live state differs materially from approved semantics
unexpected emulator interaction needed
destructive Git operation would be required
```

Không tự widen scope.

---

# 29. Business vs Technical Failure

Phân biệt business terminals:

```text
NO_QUEST_REWARD_AVAILABLE
GROWTH_COMPLETE
SUCCESS_MAIN_CITY
SUCCESS_WORLD_MAP
```

với technical failures:

```text
detector failure
unexpected state
guard exhaustion
adapter failure
safety violation
```

Không biến technical failure thành business success chỉ vì không còn tìm được action.

Fail closed.

---

# 30. QuestTask Completion Definition

QuestTask chỉ ready for integration khi:

```text
[ ] Production HEAD recovered
[ ] Final Exit validation utility implemented
[ ] Offline utility tests PASS
[ ] Utility Git checkpoint PASS
[ ] Controlled Final Exit live PASS
[ ] SUCCESS_MAIN_CITY or SUCCESS_WORLD_MAP observed live
[ ] No blind multi-ESC
[ ] No unauthorized click/key/swipe/shell
[ ] Production regression PASS
[ ] Git Manager integration review PASS
[ ] Integration explicitly approved
```

Hiện tại:

```text
QuestTask production implemented
Final Exit controlled live validation pending
```

---

# 31. Handoff Principle

Không restart completed analysis.

Không recreate existing Tasks.

Không rewrite validated detectors nếu chưa có evidence.

Không tự “clean” worktree.

Recover actual state trước, sau đó tiếp tục đúng missing checkpoint tiếp theo.

Mục tiêu của agent system là giảm manual orchestration nhưng vẫn giữ nguyên Git discipline, ownership, validation quality và live-test safety của AOZ.
