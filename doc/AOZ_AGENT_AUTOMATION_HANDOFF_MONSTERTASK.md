# AOZ AUTOMATION — HANDOFF CHUYỂN SANG AGENT WORKFLOW

## 1. Mục đích tài liệu

Tài liệu này là handoff hiện trạng dự án **AOZ Automation / MonsterTask** để chuyển từ workflow điều khiển MiMo thủ công sang workflow **AOZ Manager + specialist agents + Git Manager**.

Mục tiêu là để agent tiếp quản đúng trạng thái hiện tại, không làm mất dirty work, không lặp lại các bước đã hoàn tất, và tiếp tục MonsterTask theo đúng các rule đã thống nhất.

---

## 2. Workspace / Branch / HEAD hiện tại

```text
Workspace:
D:\Automation AI Tool\AOZ

Branch:
feature/monster-task

Current HEAD:
f09363f fix: detect Monster search found via cyan verification
```

### Các checkpoint quan trọng đã hoàn tất

```text
Shared Checkpoint A:
adb4337 feat: improve shared LDPlayer input handling

Shared Checkpoint B:
8bd1a45 feat: add instance-safe Android shell input

Monster Android level setter:
28bdbe8 feat: implement MonsterTask Android level setter

Monster FOUND detector:
f09363f fix: detect Monster search found via cyan verification
```

### Integration status

```text
Integration:
NOT APPROVED

Merge:
NOT APPROVED
```

Không agent nào được tự merge `feature/monster-task` sang branch khác.

Integration path sau này vẫn là:

```text
feature/monster-task
→ integration/aoz
→ regression
→ main
```

Git Manager là nơi quyết định checkpoint / staging / commit / integration.

---

## 3. Cảnh báo quan trọng về working tree

Working tree hiện tại **vẫn dirty**.

Có nhiều thay đổi Monster / pattern / diagnostic / source screenshot chưa checkpoint hoặc chưa được phân loại hoàn toàn.

### Quy tắc bắt buộc

```text
DO NOT:
- reset
- stash
- discard
- checkout -- .
- clean
- git add .
- stage toàn file mixed nếu chưa audit
- commit unrelated dirty work
```

Không được giả định working tree đang clean chỉ vì HEAD đã có checkpoint mới.

Mọi checkpoint tiếp theo phải:

```text
actual git status/diff
→ ownership audit
→ dependency audit
→ selective staging
→ validation
→ commit
```

---

# 4. Agent ownership model

## 4.1 AOZ Manager

AOZ Manager là primary/default agent điều phối công việc.

Trách nhiệm:

```text
- nhận objective từ user
- xác định Task / slice
- gọi specialist phù hợp
- enforce OWN / READ-ONLY / SHARED-LOCKED
- enforce entry-state / live-test rules
- yêu cầu Git Manager khi cần checkpoint/shared review
- tổng hợp kết quả cuối
```

AOZ Manager không được tự bỏ qua Git Manager đối với shared files hoặc integration.

## 4.2 MonsterTask OWN

Monster business agent được quyền sửa trong scope:

```text
monster_task.py
Monster-specific tests
patterns/Monster/**
Monster-specific assets/templates
Monster-specific diagnostic/live validation utilities
```

Nhưng vẫn phải checkpoint cô lập nếu file đang mixed với thay đổi của slice khác.

## 4.3 READ-ONLY

Monster agent chỉ được đọc:

```text
business logic/tests/patterns của Task khác
new_parterns/** là source material
existing shared detectors/navigation APIs nếu chỉ reuse
```

## 4.4 SHARED-LOCKED

Các file/module sau là shared-locked:

```text
ldplayer_adapter.py
shared/base Task
shared state/result definitions
Navigator/shared navigation
shared detector/helper modules
Task registry
Script Runner
global config
workflow/handoff docs
```

Nếu cần sửa shared-locked:

```text
STOP
Do not commit
Report to Git Manager:
- exact file
- exact API/change
- reason
- affected Tasks
```

---

# 5. Quy tắc live validation bắt buộc

Trước mọi controlled live test phải nêu rõ:

```text
required entry state
preconditions
allowed actions
forbidden actions
expected transition/result
stop condition
recovery/fail-closed rule
```

Nếu emulator chưa ở đúng entry state:

### Cách 1
User tự đưa game về đúng state rồi mới chạy.

### Cách 2
Nếu utility có HUMAN ENTRY WAIT:

```text
ENTER:
capture FRESH screenshot
re-detect required state

Q/q:
abort

invalid input:
no screenshot
no emulator action
print instruction
continue waiting
```

Trong HUMAN ENTRY WAIT tuyệt đối không:

```text
click
ESC
key
swipe
ADB
auto-navigation
```

Production flow không được phụ thuộc HUMAN ENTRY WAIT giữa các internal state.

---

# 6. MonsterTask — business semantics đã xác nhận

## 6.1 Happy flow tổng thể

```text
WORLD_MAP_READY
→ Radar
→ RESOURCE_SEARCH_BASE hoặc MONSTER_SEARCH_BASE remembered-tab
→ Monster Report
→ MONSTER_SEARCH_BASE
→ set requested monster level
→ Go
→ MONSTER_SEARCH_FOUND
→ click found monster
→ MONSTER_ACTION_MENU
→ Attack
→ MONSTER_FORMATION
→ Set Out
→ WORLD_MAP_READY
```

Hiện tại mới hoàn tất phần tới `MONSTER_SEARCH_FOUND`.

Chưa implement/checkpoint hoàn chỉnh:

```text
click monster
Attack
Formation
Set Out
```

---

# 7. Landmark đã được user xác nhận

## MONSTER_SEARCH_BASE

Unique landmark:

```text
Auto-Kill
```

## MONSTER_SEARCH_FOUND

Unique landmark:

```text
cyan / light-blue downward-pointing arrow
directly above the monster returned by search
```

Không dùng landmark cũ “yellow arrow”.

## MONSTER_ACTION_MENU

Unique landmark:

```text
Attack button
```

## MONSTER_FORMATION

Có thể thử reuse cấu trúc formation hiện có với landmark:

```text
Set Out
```

Nhưng phải live-verify trước khi coi là production-safe.

---

# 8. Detector conventions

```text
Matching method:
cv2.TM_SQDIFF_NORMED

Lower score = better

Standard threshold:
0.15
```

Không hạ threshold chỉ để force PASS.

Render size production cố định:

```text
400x652
```

---

# 9. Android level setter — COMPLETE

Checkpoint:

```text
28bdbe8 feat: implement MonsterTask Android level setter
```

Production flow:

```text
MONSTER_SEARCH_BASE
→ use frame-derived monster_search_base["level_input"]
→ click level_input
→ android_long_press(20, 618, 1800)
→ android_input_text(str(level))
→ android_keyevent(66)
→ fresh MONSTER_SEARCH_BASE verification
→ update current_level only after successful verification
```

Old production input path đã loại khỏi `_set_level()`:

```text
press_key_combo
type_text
send_key
KEYCODE_DEL
```

### level_input

```text
Normalized box:
((0.3875, 0.8773), (0.5125, 0.908))

Pixel center at 400x652:
(179,582)
```

Production không hard-code `(179,582)`; vẫn tính center từ frame box.

### Shared Android APIs đã checkpoint

Shared adapter hiện có instance-safe Android shell input.

Production không hard-code:

```text
emulator-5554
```

Instance resolution đã được kiểm chứng bằng:

```text
adapter._hwnd
→ ldconsole list2
→ unique top-level HWND match
→ resolved LDPlayer index
```

---

# 10. MONSTER_SEARCH_FOUND detector — COMPLETE CHECKPOINT

Checkpoint:

```text
f09363f fix: detect Monster search found via cyan verification
```

Committed files only:

```text
monster_task.py
patterns/Monster/frame_monster_search_found.png
```

Production detector:

```text
_detect_msf_multimatch(...)
```

Behavior:

```text
- full-image template scan
- enumerate candidate matches below threshold
- verify cyan/light-blue arrow signature
- return best verified candidate
- MONSTER_SEARCH_FOUND priority before MONSTER_SEARCH_BASE
```

Threshold giữ nguyên:

```text
0.15
```

### Offline evidence trước live

Observed dataset:

```text
Episode recall:
8/8 = 100%

Frame recall:
211/217 = 97.2%

Frame precision:
211/211 = 100%

False positives:
0

Negative safety:
44/44 PASS
```

Một số edge-frame arrow có thể miss, nhưng trong observed dataset không có search episode nào bị miss hoàn toàn.

### Controlled live TEST 4 PASS

Command:

```powershell
python test_monster_live_transitions.py --test 4 --level 8
```

Observed live flow:

```text
WORLD_MAP_READY
→ Radar
→ Monster Report already active (remembered tab)
→ MONSTER_SEARCH_BASE
→ _set_level(8)
→ Go
→ MONSTER_SEARCH_FOUND
```

Live log:

```text
[MonsterTask] Monster Report already active (remembered tab)
[MonsterTask] MONSTER_SEARCH_BASE detected (score=0.0000)
[MonsterTask] Level set to 8
[MonsterTask] Searching at level 8
[MonsterTask] FOUND at level 8 (score=0.0381)
```

Result:

```text
Terminal: FOUND
Final level: 8
End state: MONSTER_SEARCH_FOUND
Status: PASS
```

Không level decrease sau FOUND.

Không click monster / Attack / Formation / Set Out.

---

# 11. Regression caveat quan trọng

Không được mô tả commit `f09363f` là “full regression-clean”.

Lý do:

Một thời điểm Git Manager re-run broader dirty `test_monster_task.py` working tree thấy:

```text
105/117 PASS
```

Trong khi các offline detector validations riêng có lúc đạt:

```text
148/148 PASS
```

Acceptance của `f09363f` dựa trên:

```text
isolated committed diff
+ detector evidence
+ controlled live FOUND-path PASS
```

Không được dùng `148/148` như commit-wide checkpoint proof.

---

# 12. Pending scope đầu tiên khi chuyển sang agents

## MONSTER REPORT / REMEMBERED-TAB ENTRY HANDLING

Đây là task đầu tiên AOZ Manager nên dispatch.

### Business behavior cần checkpoint

Sau Radar có 2 state hợp lệ:

### Branch A — generic Resource Search

```text
WORLD_MAP_READY
→ Radar
→ RESOURCE_SEARCH_BASE
→ dynamic locate Monster Report
→ bounded horizontal swipe if needed
→ click Monster Report
→ MONSTER_SEARCH_BASE
```

### Branch B — remembered Monster tab

```text
WORLD_MAP_READY
→ Radar
→ MONSTER_SEARCH_BASE
→ Monster Report already active
→ skip locator
→ zero Monster Report click
→ zero icon-row swipe
→ continue
```

Unknown/unrelated state:

```text
fail closed
TRANSITION_FAILED
```

---

# 13. Dynamic Monster Report locator — known design

Current dirty implementation đã từng live-PASS.

Template:

```text
patterns/Monster/monster_report_icon.png
```

Known template size:

```text
~46x30
```

Search region:

```text
icon row near lower part of Resource Search
```

Known swipe:

```text
(340,528) → (60,528)
```

Bounded retries:

```text
max swipes = 2
```

Locator phải:

```text
- dynamic visual localization
- no fixed slot
- no fixed fallback coordinate
```

Game event icons có thể làm Monster Report icon bị shift sang phải, nên fixed position không an toàn.

---

# 14. Pending audit — FIRST AGENT TASK

AOZ Manager nên dispatch đúng audit sau trước khi code thêm:

```text
MONSTERTASK — MONSTER REPORT / REMEMBERED-TAB ENTRY CHECKPOINT AUDIT
```

Mục tiêu audit:

```text
1. isolate exact monster_task.py entry hunks
2. determine monster_report_icon.png dependency
3. determine MSB detector dependency
4. determine whether dirty frame_monster_search_base.* is actually required
5. determine whether patterns/Gather/frame_resource_search.pickle is required
6. isolate entry-specific tests
7. classify current broad dirty regression failures
8. produce selective-staging manifest for Git Manager
```

Audit phải:

```text
READ-ONLY
OFFLINE
NO GAME INTERACTION
NO FILE MODIFICATION
NO STAGE
NO COMMIT
```

---

# 15. Exact first instruction for AOZ Manager

```text
AOZ MANAGER — CONTINUE MONSTERTASK

Workspace:
D:\Automation AI Tool\AOZ

Branch:
feature/monster-task

HEAD:
f09363f fix: detect Monster search found via cyan verification

First objective:
Complete the pending Monster Report / remembered-tab entry checkpoint.

First action:
Dispatch a READ-ONLY MonsterTask audit for:

MONSTER REPORT / REMEMBERED-TAB ENTRY CHECKPOINT

Requirements:
- no game interaction
- no code modification during audit
- inspect exact entry hunks/dependencies/tests
- classify current broad dirty regression failures
- produce selective-staging manifest
- return result to Git Manager

After Git Manager checkpoints that scope:
STOP and report back to AOZ Manager.

Do NOT start Attack/Formation/Set Out yet.
Do NOT integrate.
Do NOT modify shared-locked files without Git Manager approval.
```

---

# 16. Sau khi entry checkpoint hoàn tất

## Slice kế tiếp: FOUND → MONSTER_ACTION_MENU

Required entry state:

```text
MONSTER_SEARCH_FOUND
```

Approved landmark:

```text
Attack button
```

Scope của slice này:

```text
MONSTER_SEARCH_FOUND
→ click found monster
→ verify MONSTER_ACTION_MENU
→ STOP
```

Chưa bấm Attack trong slice này nếu scope chỉ là transition verification.

Trước khi code/live phải xác nhận exact click target / unique landmark theo rule hiện tại.

---

# 17. Slice kế tiếp nữa: Action Menu → Formation

```text
MONSTER_ACTION_MENU
→ click Attack
→ MONSTER_FORMATION
→ STOP
```

Landmark:

```text
Attack
```

Formation verification:

```text
Set Out
```

Nếu reuse detector cũ, vẫn phải controlled live verify.

---

# 18. Slice sau: Formation → Dispatch

```text
MONSTER_FORMATION
→ Set Out
→ WORLD_MAP_READY
```

Success chỉ được count sau khi verified:

```text
WORLD_MAP_READY
```

---

# 19. Monster NOT_FOUND semantics

Configured level hợp lệ:

```text
1..35
```

Search chain:

```text
8 → 7 → 6 → ... → 1
```

Nếu current level fail và >1:

```text
click level_decrease exactly once
current_level -= 1
ensure clean MONSTER_SEARCH_BASE
Go again
```

Nếu level 1 cũng fail:

```text
MONSTER_NOT_FOUND
```

Đây là business terminal hợp lệ.

Lưu ý:

Lần TEST 4 trước đây trả `MONSTER_NOT_FOUND` nhưng detector FOUND khi đó bị false-negative, nên run đó **không còn là bằng chứng live hợp lệ cho NOT_FOUND terminal**.

Cần một live case phù hợp sau này mới xác nhận terminal này.

---

# 20. Current level semantics

Ở đầu Task mới:

```text
configured_level
→ set trực tiếp bằng Android level setter
→ current_level = configured_level
```

Trong cùng Task run:

```text
current_level
```

phải phản ánh level thực tế đang search/found.

Nếu giảm level trong search:

```text
current_level -= 1
```

Future cycle restoration toward configured level sẽ xử lý ở slice phù hợp sau.

---

# 21. Không được tự động hóa live vô điều kiện

Agents chỉ được chạy live nếu objective/prompt đã được user approve.

Prompt live phải nêu rõ:

```text
⚠️ LIVE GAME INTERACTION APPROVED
```

và list action được phép.

Nếu chỉ offline/read-only phải ghi rõ:

```text
NO GAME INTERACTION
```

---

# 22. Source screenshot workflow

Khi cần landmark/template mới:

```text
1. user đặt source screenshot vào designated source folder
2. semantic landmark phải được user xác nhận
3. agent chỉ read/crop/build template từ source đó
4. không tự capture source screenshot trừ khi user yêu cầu
```

Preferred source folder:

```text
D:\Automation AI Tool\AOZ\new_parterns
```

---

# 23. Không OCR trừ khi thật sự cần

Ưu tiên:

```text
template matching
state detector
known UI control boxes
deterministic geometry
```

Không dùng OCR để giải quyết vấn đề đã có visual landmark ổn định.

---

# 24. Shared adapter live safety

Current render:

```text
400x652
```

Physical monitor resolution không phải vấn đề chính nếu RenderWindow giữ đúng size.

DPI / RenderWindow size change có thể ảnh hưởng.

Future improvement có thể thêm fail-closed render-size guard, nhưng chưa phải priority hiện tại.

---

# 25. Git workflow sau mỗi slice

Mỗi slice phải đi theo:

```text
business implementation
→ automated offline validation
→ controlled live validation nếu cần
→ Git checkpoint request
→ Git Manager actual status/diff audit
→ selective staging
→ commit
```

Không dùng:

```text
git add .
```

Không merge trực tiếp feature branch sang Task khác.

---

# 26. Application Integration Agent — sau khi MonsterTask ổn định

Khi MonsterTask business flow đã hoàn chỉnh, Application Integration Agent sẽ đưa Task vào application layer chung.

Mỗi Task phải có contract/lifecycle có thể gọi programmatically.

Dự kiến cần các thành phần:

```text
accepted_entry_states
expected_exit_states
business terminal results
technical failures
end state
parameters
programmatic invocation
```

MonsterTask không được tồn tại chỉ như script diagnostic.

Future Script Runner:

```text
task + params + order
```

Runner không hard-code order.

---

# 27. Agents đề xuất

## AOZ Manager
Primary coordinator.

## MonsterTask Agent
Monster business implementation / tests / patterns.

## Git Manager
Git/worktree/checkpoint/integration/shared review.

## Documentation Agent
Update handoff/spec after stable checkpoints.

## Application Integration Agent
Task contract / registry / runner / GUI integration.

Các specialist khác chỉ gọi khi cần.

---

# 28. Stop rules

Agent phải STOP và trả về Manager nếu:

```text
- cần sửa SHARED-LOCKED
- cần landmark mới chưa được user xác nhận
- live entry state không đúng
- live step vượt approved action scope
- test result mâu thuẫn với visual evidence
- detector chỉ PASS nhờ hạ threshold
- git diff chứa unrelated mixed changes
- integration cần Git Manager approval
```

---

# 29. Current recommended next action

Không chạy thêm live test ngay.

Việc tiếp theo:

```text
AOZ Manager
→ dispatch Monster Report / remembered-tab READ-ONLY checkpoint audit
→ send result to Git Manager
→ checkpoint isolated entry scope
→ STOP
```

Sau đó mới mở slice:

```text
MONSTER_SEARCH_FOUND
→ click found monster
→ MONSTER_ACTION_MENU
```

---

# 30. Handoff status

```text
Monster Android level setter:
COMPLETE

Monster FOUND detector:
COMPLETE

FOUND live branch:
PASS

Monster Report dynamic locator:
implemented in dirty work / previously live-PASS
NOT YET independently checkpointed

Remembered-tab entry:
implemented in dirty work / live-PASS
NOT YET independently checkpointed

Attack transition:
NOT STARTED in new agent workflow

Formation:
NOT STARTED

Set Out:
NOT STARTED

Integration:
NOT APPROVED

Working tree:
DIRTY — PRESERVE
```

---

## END OF HANDOFF
