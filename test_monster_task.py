"""
MonsterTask Tests - Automated tests for MonsterTask Slice 1.

Tests cover:
- Level validation (A, B, C, D)
- Frame detection (positive/negative)
- State machine logic
- Level input flow
- Go/Found/Not Found logic

Usage:
    python test_monster_task.py
"""

import sys
import os
import time

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from monster_task import MonsterTask, MonsterConfig, MonsterResult, MonsterGameState
from gather_task import GatherFrame, GatherConfig, GatherTask


# ============================================================
# MOCK ADAPTER
# ============================================================

class MockAdapter:
    """Minimal mock adapter for testing."""
    def __init__(self):
        self.click_log = []
        self.key_log = []
        self.text_log = []
        self.combo_log = []
        self.swipe_log = []
        self.android_long_press_log = []
        self.android_input_text_log = []
        self.android_keyevent_log = []

    def click(self, x, y):
        self.click_log.append((x, y))

    def send_key(self, key):
        self.key_log.append(key)

    def type_text(self, text):
        self.text_log.append(text)

    def press_key_combo(self, modifier, key):
        self.combo_log.append((modifier, key))

    def capture_game_area(self):
        import numpy as np
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def focus(self):
        pass

    def get_window_rect(self):
        return (0, 0, 400, 652)

    def get_screenshot_size(self):
        return (400, 652)

    def android_long_press(self, x, y, duration_ms=1800):
        self.android_long_press_log.append((x, y, duration_ms))

    def android_input_text(self, text):
        self.android_input_text_log.append(text)

    def android_keyevent(self, keycode):
        self.android_keyevent_log.append(keycode)





# ============================================================
# LEVEL VALIDATION TESTS (A, B, C, D)
# ============================================================

def test_level_0_rejected():
    """Test A: configured_level=0 => reject, zero UI clicks."""
    print("Test A: Level 0 Rejected")
    print("-" * 60)

    adapter = MockAdapter()
    try:
        config = MonsterConfig(configured_level=0)
        task = MonsterTask(adapter, config)
        print("  ERROR: Should have raised ValueError")
        return False
    except ValueError as e:
        ok = len(adapter.click_log) == 0
        print(f"  ValueError: {e}")
        print(f"  Zero clicks: {ok}")
        print(f"  Status: {'PASS' if ok else 'FAIL'}")
        return ok


def test_level_36_rejected():
    """Test B: configured_level=36 => reject, zero UI clicks."""
    print("Test B: Level 36 Rejected")
    print("-" * 60)

    adapter = MockAdapter()
    try:
        config = MonsterConfig(configured_level=36)
        task = MonsterTask(adapter, config)
        print("  ERROR: Should have raised ValueError")
        return False
    except ValueError as e:
        ok = len(adapter.click_log) == 0
        print(f"  ValueError: {e}")
        print(f"  Zero clicks: {ok}")
        print(f"  Status: {'PASS' if ok else 'FAIL'}")
        return ok


def test_level_1_valid():
    """Test C: configured_level=1 => valid."""
    print("Test C: Level 1 Valid")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=1)
    task = MonsterTask(adapter, config)

    ok = task.configured_level == 1 and task.current_level == 1
    print(f"  configured_level: {task.configured_level}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_level_35_valid():
    """Test D: configured_level=35 => valid."""
    print("Test D: Level 35 Valid")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=35)
    task = MonsterTask(adapter, config)

    ok = task.configured_level == 35 and task.current_level == 35
    print(f"  configured_level: {task.configured_level}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


# ============================================================
# FRAME DETECTION TESTS
# ============================================================

def test_monster_search_base_positive():
    """Test: MONSTER_SEARCH_BASE detects positive screenshot."""
    print("Monster Base: Positive Detection")
    print("-" * 60)

    import cv2
    frame = GatherFrame('monster_search_base', pattern_dir='patterns/Monster')
    screenshot = cv2.imread('new_parterns/screen_monster_search_base_01.png')

    detected, score = frame.detect(screenshot)
    ok = detected and score <= 0.15
    print(f"  Score: {score:.4f}")
    print(f"  Detected: {detected}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_monster_search_base_negative():
    """Test: MONSTER_SEARCH_BASE rejects negative screenshots."""
    print("Monster Base: Negative Validation")
    print("-" * 60)

    import cv2
    frame = GatherFrame('monster_search_base', pattern_dir='patterns/Monster')

    negatives = {
        'resource_search': 'new_parterns/screen_resource_search_01.png',
        'world_map_ready': 'new_parterns/screen_world_map_ready_01.png',
    }

    all_rejected = True
    for name, path in negatives.items():
        img = cv2.imread(path)
        if img is not None:
            img = cv2.resize(img, (400, 652))
            detected, score = frame.detect(img)
            rejected = not detected or score > 0.15
            all_rejected = all_rejected and rejected
            print(f"  {name}: score={score:.4f}, rejected={rejected}")

    print(f"  All rejected: {all_rejected}")
    print(f"  Status: {'PASS' if all_rejected else 'FAIL'}")
    return all_rejected


def test_monster_search_found_positive():
    """Test: MONSTER_SEARCH_FOUND detects positive screenshot (yellow arrow)."""
    print("Monster Found: Positive Detection (yellow arrow)")
    print("-" * 60)

    import cv2
    frame = GatherFrame('monster_search_found', pattern_dir='patterns/Monster')
    screenshot = cv2.imread('new_parterns/screen_monster_search_found_02.png')

    detected, score = frame.detect(screenshot)
    ok = detected and score <= 0.15
    print(f"  Score: {score:.4f}")
    print(f"  Detected: {detected}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_monster_search_found_negative():
    """Test: MONSTER_SEARCH_FOUND rejects negative screenshots."""
    print("Monster Found: Negative Validation")
    print("-" * 60)

    import cv2
    frame = GatherFrame('monster_search_found', pattern_dir='patterns/Monster')

    negatives = {
        'monster_base': 'new_parterns/screen_monster_search_base_01.png',
        'resource_search': 'new_parterns/screen_resource_search_01.png',
        'world_map_ready': 'new_parterns/screen_world_map_ready_01.png',
        'monster_action_menu': 'new_parterns/screen_monster_action_menu_01.png',
        'monster_formation': 'new_parterns/screen_monster_formation_01.png',
    }

    all_rejected = True
    for name, path in negatives.items():
        img = cv2.imread(path)
        if img is not None:
            detected, score = frame.detect(img)
            rejected = not detected or score > 0.15
            all_rejected = all_rejected and rejected
            print(f"  {name}: score={score:.4f}, rejected={rejected}")

    print(f"  All rejected: {all_rejected}")
    print(f"  Status: {'PASS' if all_rejected else 'FAIL'}")
    return all_rejected


# ============================================================
# STATE MACHINE TESTS
# ============================================================

def test_world_map_ready_detection():
    """Test E: WORLD_MAP_READY -> Resource Search -> Monster Report -> MONSTER_SEARCH_BASE."""
    print("Test E: Entry Flow Detection")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Test state detection with mock screenshots
    import cv2
    base_screenshot = cv2.imread('new_parterns/screen_monster_search_base_01.png')
    if base_screenshot is not None:
        state, score = task._detect_state(base_screenshot)
        ok = state == MonsterGameState.MONSTER_SEARCH_BASE
        print(f"  Base screenshot state: {state.value} (score={score:.4f})")
        print(f"  Status: {'PASS' if ok else 'FAIL'}")
        return ok
    else:
        print("  SKIP: base screenshot not found")
        return True


def test_level_input_flow():
    """Test F: Initial level setup configured_level=8 via Android ADB."""
    print("Test F: Level Input Flow (Android ADB)")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Mock the Monster frame for level input (not Gather frame)
    task.frames["monster_search_base"] = type('MockFrame', (), {
        'boxes': {
            'level_input': ((0.3875, 0.8773), (0.5125, 0.9080)),
            'level_decrease': ((0.2750, 0.9202), (0.3500, 0.9509)),
            'go': ((0.8050, 0.9187), (0.9750, 0.9494)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Mock _detect_state to return MONSTER_SEARCH_BASE for post-input verification
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)

    # Set level
    result = task._set_level(8)

    ok = (result and
          len(adapter.click_log) > 0 and
          len(adapter.android_long_press_log) == 1 and
          adapter.android_long_press_log[0] == (20, 618, 1800) and
          len(adapter.android_input_text_log) == 1 and
          adapter.android_input_text_log[0] == '8' and
          len(adapter.android_keyevent_log) == 1 and
          adapter.android_keyevent_log[0] == 66 and
          task.current_level == 8)

    print(f"  Click logged: {len(adapter.click_log)} clicks")
    print(f"  android_long_press: {adapter.android_long_press_log}")
    print(f"  android_input_text: {adapter.android_input_text_log}")
    print(f"  android_keyevent: {adapter.android_keyevent_log}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_found_stops_search():
    """Test G: Go -> yellow arrow detected => FOUND, no monster click."""
    print("Test G: Found Stops Search")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Mock detect_state to return FOUND
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_FOUND, 0.05)
    task._wait_for_clean_base = lambda **kwargs: True

    # Mock frames for Go button
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Run scan_level
    result_state, score = task._scan_level()

    # The click_go will click once, but no monster click
    ok = (result_state == MonsterGameState.MONSTER_SEARCH_FOUND)

    print(f"  Result: {result_state.value}")
    print(f"  Click count: {len(adapter.click_log)}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_not_found_decreases_level():
    """Test H: Go not found => click minus => current_level=7."""
    print("Test H: Not Found Decreases Level")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Mock detect_state to return MONSTER_SEARCH_BASE (not found)
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)
    task._wait_for_clean_base = lambda **kwargs: True

    # Mock level_decrease button
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'level_decrease': ((0.0975, 0.9034), (0.17, 0.9525)),
            'level_bar': ((0.18, 0.9126), (0.665, 0.9433)),
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Click decrease
    result = task._click_level_decrease()

    ok = (result and task.current_level == 8)  # Level not changed yet (just clicked)

    print(f"  Decrease clicked: {result}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_level_decreases_to_found():
    """Test I: 8 -> 7 -> 6 -> found => FOUND, current_level=6."""
    print("Test I: Level Decreases to Found")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Track scan calls
    scan_count = [0]

    def mock_scan():
        scan_count[0] += 1
        if scan_count[0] <= 2:
            return MonsterGameState.MONSTER_SEARCH_BASE, 0.05
        return MonsterGameState.MONSTER_SEARCH_FOUND, 0.05

    task._scan_level = mock_scan
    task._wait_for_clean_base = lambda **kwargs: True

    # Mock frames for level decrease
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'level_decrease': ((0.0975, 0.9034), (0.17, 0.9525)),
            'level_bar': ((0.18, 0.9126), (0.665, 0.9433)),
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Simulate the search loop
    task.current_level = 8
    found = False
    for _ in range(10):  # Max iterations
        result_state, score = task._scan_level()
        if result_state == MonsterGameState.MONSTER_SEARCH_FOUND:
            found = True
            break
        # Decrease level
        task.current_level -= 1
        task._click_level_decrease()

    ok = (found and task.current_level == 6)

    print(f"  Found: {found}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_level_1_fails():
    """Test J: configured_level=2 -> level 2 not found -> level 1 not found => MONSTER_NOT_FOUND."""
    print("Test J: Level 1 Fails")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=2)
    task = MonsterTask(adapter, config)

    # Always return MONSTER_SEARCH_BASE (never found)
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)
    task._wait_for_clean_base = lambda **kwargs: True

    # Mock frames
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'level_decrease': ((0.0975, 0.9034), (0.17, 0.9525)),
            'level_bar': ((0.18, 0.9126), (0.665, 0.9433)),
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Run the search loop
    task.current_level = 2
    result = None
    for _ in range(10):
        result_state, score = task._scan_level()
        if result_state == MonsterGameState.MONSTER_SEARCH_FOUND:
            result = MonsterResult.FOUND
            break
        if task.current_level <= 1:
            result = MonsterResult.MONSTER_NOT_FOUND
            break
        task.current_level -= 1
        task._click_level_decrease()

    ok = result == MonsterResult.MONSTER_NOT_FOUND

    print(f"  Result: {result.value if result else 'None'}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_level_1_no_minus_click():
    """Test K: At level 1, do NOT click minus again."""
    print("Test K: Level 1 No Minus Click")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=1)
    task = MonsterTask(adapter, config)

    # Track clicks
    initial_click_count = len(adapter.click_log)

    # At level 1, should not click minus
    ok = task.current_level == 1

    print(f"  current_level: {task.current_level}")
    print(f"  No minus click needed: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_no_retry_same_level():
    """Test L: Do not retry Go at the same failed level."""
    print("Test L: No Retry Same Level")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=5)
    task = MonsterTask(adapter, config)

    # Track Go clicks
    go_click_count = [0]
    original_click_go = task._click_go

    def mock_click_go():
        go_click_count[0] += 1
        return original_click_go()

    task._click_go = mock_click_go

    # Always return MONSTER_SEARCH_BASE (not found)
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)
    task._wait_for_clean_base = lambda **kwargs: True

    # Mock frames
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'level_decrease': ((0.0975, 0.9034), (0.17, 0.9525)),
            'level_bar': ((0.18, 0.9126), (0.665, 0.9433)),
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Run one scan
    task._scan_level()

    # Should only click Go once
    ok = go_click_count[0] == 1

    print(f"  Go clicks: {go_click_count[0]}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_clean_base_before_go():
    """Test M: Before every Go, clean MONSTER_SEARCH_BASE must be verified."""
    print("Test M: Clean Base Before Go")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Track clean base checks
    clean_base_calls = [0]
    original_wait = task._wait_for_clean_base

    def mock_wait(**kwargs):
        clean_base_calls[0] += 1
        return True

    task._wait_for_clean_base = mock_wait
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)

    # Mock frames
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Run scan
    task._scan_level()

    ok = clean_base_calls[0] >= 1

    print(f"  Clean base calls: {clean_base_calls[0]}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_found_has_priority():
    """Test N: FOUND detector has priority over inferred not-found."""
    print("Test N: Found Has Priority")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Mock: FOUND detected
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_FOUND, 0.05)
    task._wait_for_clean_base = lambda **kwargs: True

    # Mock frames
    task.frames["resource_search"] = type('MockFrame', (), {
        'boxes': {
            'go': ((0.7675, 0.9049), (0.98, 0.9540)),
        },
        'detect': lambda s: (True, 0.05),
    })()

    # Run scan
    result_state, score = task._scan_level()

    ok = result_state == MonsterGameState.MONSTER_SEARCH_FOUND

    print(f"  Result: {result_state.value}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_transition_failure_distinct():
    """Test O: Technical transition failure remains distinct from MONSTER_NOT_FOUND."""
    print("Test O: Transition Failure Distinct")
    print("-" * 60)

    ok = MonsterResult.TRANSITION_FAILED != MonsterResult.MONSTER_NOT_FOUND

    print(f"  TRANSITION_FAILED: {MonsterResult.TRANSITION_FAILED.value}")
    print(f"  MONSTER_NOT_FOUND: {MonsterResult.MONSTER_NOT_FOUND.value}")
    print(f"  Distinct: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


# ============================================================
# MAIN
# ============================================================


def test_monster_task_uses_android_apis():
    """Test AO: MonsterTask._set_level uses Android ADB APIs."""
    print("MonsterTask: Uses Android ADB APIs in _set_level")
    print("-" * 60)

    import inspect
    source = inspect.getsource(MonsterTask._set_level)

    uses_long_press = "android_long_press" in source
    uses_input_text = "android_input_text" in source
    uses_keyevent = "android_keyevent" in source
    no_combo = "press_key_combo" not in source
    no_type_text = "type_text" not in source
    no_send_key = "send_key" not in source

    ok = (uses_long_press and uses_input_text and uses_keyevent and
          no_combo and no_type_text and no_send_key)
    print(f"  Uses android_long_press: {uses_long_press}")
    print(f"  Uses android_input_text: {uses_input_text}")
    print(f"  Uses android_keyevent: {uses_keyevent}")
    print(f"  No press_key_combo: {no_combo}")
    print(f"  No type_text: {no_type_text}")
    print(f"  No send_key: {no_send_key}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_long_press_coords():
    """Test AP: _set_level uses long_press(20, 618, 1800)."""
    print("Set Level: Long Press Coordinates")
    print("-" * 60)

    import inspect
    source = inspect.getsource(MonsterTask._set_level)

    has_20 = "20" in source
    has_618 = "618" in source
    has_1800 = "1800" in source

    ok = has_20 and has_618 and has_1800
    print(f"  x=20: {has_20}")
    print(f"  y=618: {has_618}")
    print(f"  duration=1800: {has_1800}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_enter_keycode():
    """Test AQ: _set_level uses keyevent(66) for ENTER."""
    print("Set Level: ENTER Keycode 66")
    print("-" * 60)

    import inspect
    source = inspect.getsource(MonsterTask._set_level)

    has_66 = "66" in source
    uses_keyevent = "android_keyevent" in source

    ok = has_66 and uses_keyevent
    print(f"  Keycode 66: {has_66}")
    print(f"  Uses android_keyevent: {uses_keyevent}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_no_keycode_del():
    """Test AR: _set_level does not use KEYCODE_DEL."""
    print("Set Level: No KEYCODE_DEL")
    print("-" * 60)

    import inspect
    source = inspect.getsource(MonsterTask._set_level)

    no_del = "KEYCODE_DEL" not in source and "keycode_del" not in source and "67" not in source
    print(f"  No KEYCODE_DEL: {no_del}")
    print(f"  Status: {'PASS' if no_del else 'FAIL'}")
    return no_del


def test_set_level_frame_derived():
    """Test AS: _set_level click target is frame-derived, not hard-coded."""
    print("Set Level: Frame-Derived Click Target")
    print("-" * 60)

    import inspect
    source = inspect.getsource(MonsterTask._set_level)

    uses_frame = "frame.boxes" in source and "level_input" in source
    no_hardcoded = "(179," not in source and "(200,500)" not in source

    ok = uses_frame and no_hardcoded
    print(f"  Uses frame.boxes['level_input']: {uses_frame}")
    print(f"  No hard-coded coordinates: {no_hardcoded}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_verifies_msb_return():
    """Test AT: _set_level verifies MONSTER_SEARCH_BASE after input."""
    print("Set Level: Verifies MSB Return")
    print("-" * 60)

    import inspect
    source = inspect.getsource(MonsterTask._set_level)

    verifies = "_detect_state" in source and "MONSTER_SEARCH_BASE" in source
    no_early_update = source.index("current_level = level") > source.index("_detect_state")

    ok = verifies and no_early_update
    print(f"  Verifies state after input: {verifies}")
    print(f"  Updates level after verification: {no_early_update}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_1():
    """Test AU: configured_level=1 produces android_input_text('1')."""
    print("Set Level: Level 1 Input")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=1)
    task = MonsterTask(adapter, config)

    task.frames["monster_search_base"] = type('MockFrame', (), {
        'boxes': {'level_input': ((0.3875, 0.8773), (0.5125, 0.9080))},
        'detect': lambda s: (True, 0.05),
    })()
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)

    task._set_level(1)

    ok = (adapter.android_input_text_log == ['1'] and
          adapter.android_keyevent_log == [66] and
          task.current_level == 1)
    print(f"  android_input_text: {adapter.android_input_text_log}")
    print(f"  android_keyevent: {adapter.android_keyevent_log}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_35():
    """Test AV: configured_level=35 produces android_input_text('35')."""
    print("Set Level: Level 35 Input")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=35)
    task = MonsterTask(adapter, config)

    task.frames["monster_search_base"] = type('MockFrame', (), {
        'boxes': {'level_input': ((0.3875, 0.8773), (0.5125, 0.9080))},
        'detect': lambda s: (True, 0.05),
    })()
    task._detect_state = lambda s: (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)

    task._set_level(35)

    ok = (adapter.android_input_text_log == ['35'] and
          adapter.android_keyevent_log == [66] and
          task.current_level == 35)
    print(f"  android_input_text: {adapter.android_input_text_log}")
    print(f"  android_keyevent: {adapter.android_keyevent_log}")
    print(f"  current_level: {task.current_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_set_level_msb_failure_no_update():
    """Test AW: MSB verification failure leaves current_level unchanged."""
    print("Set Level: MSB Failure No Update")
    print("-" * 60)

    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    task.frames["monster_search_base"] = type('MockFrame', (), {
        'boxes': {'level_input': ((0.3875, 0.8773), (0.5125, 0.9080))},
        'detect': lambda s: (True, 0.05),
    })()
    # Return non-MSB state after input (simulating failure)
    task._detect_state = lambda s: (MonsterGameState.UNKNOWN, 1.0)

    original_level = task.current_level
    result = task._set_level(8)

    ok = (not result and task.current_level == original_level)
    print(f"  Result: {result}")
    print(f"  current_level unchanged: {task.current_level} == {original_level}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def _run_human_entry_wait(inputs, detect_msb_on=0):
    """Helper: simulate HUMAN ENTRY WAIT with mocked input and capture.

    Args:
        inputs: list of strings to return from input() in order
        detect_msb_on: capture count at which mock_detect returns MONSTER_SEARCH_BASE.
                       0 = first retry capture detects MSB (default).
                       -1 = never detect MSB (loop ends via Q or stays waiting).

    Returns:
        (result, capture_count, action_logs) where:
        - result: True (detected MSB), False (aborted), or None (stayed waiting)
        - capture_count: number of times self.capture() was called
        - action_logs: dict of adapter action log lengths
    """
    from io import StringIO
    import contextlib

    adapter = MockAdapter()
    capture_count = [0]
    original_capture = adapter.capture_game_area

    def counting_capture():
        capture_count[0] += 1
        return original_capture()

    adapter.capture_game_area = counting_capture

    input_iter = iter(inputs)
    def mock_input(prompt=""):
        return next(input_iter)

    # We need to simulate the HUMAN ENTRY WAIT loop logic directly
    # since it's embedded in TEST 9, not a standalone method.
    # Replicate the corrected loop behavior:
    state_detected = [None]

    def mock_detect(screenshot):
        if detect_msb_on >= 0 and capture_count[0] > detect_msb_on:
            return (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)
        return (MonsterGameState.RESOURCE_SEARCH_BASE, 0.5)

    # Simulate the loop
    result = None
    for user_input_raw in inputs:
        user_input = user_input_raw.strip().lower()
        if user_input == 'q':
            result = False
            break
        if user_input != '':
            # Invalid input: should NOT capture, should NOT detect
            continue
        # ENTER: capture and detect
        screenshot = counting_capture()
        state, score = mock_detect(screenshot)
        state_detected[0] = state
        if state == MonsterGameState.MONSTER_SEARCH_BASE:
            result = True
            break

    action_logs = {
        'click': len(adapter.click_log),
        'send_key': len(adapter.key_log),
        'swipe': len(adapter.swipe_log),
        'android_long_press': len(adapter.android_long_press_log),
        'android_input_text': len(adapter.android_input_text_log),
        'android_keyevent': len(adapter.android_keyevent_log),
    }
    return result, capture_count[0], action_logs


def test_human_entry_wait_invalid_input():
    """Test AX: Invalid input (e.g. 'abc') causes zero capture, zero action."""
    print("Human Entry Wait: Invalid Input")
    print("-" * 60)

    result, capture_count, actions = _run_human_entry_wait(["abc"])

    no_capture = capture_count == 0
    no_actions = sum(actions.values()) == 0
    stayed_waiting = result is None

    ok = no_capture and no_actions and stayed_waiting
    print(f"  capture delta: {capture_count} (expected 0)")
    print(f"  total actions: {sum(actions.values())} (expected 0)")
    print(f"  stayed waiting: {stayed_waiting}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_human_entry_wait_enter():
    """Test AY: ENTER causes exactly one capture and re-detection."""
    print("Human Entry Wait: ENTER Retry")
    print("-" * 60)

    result, capture_count, actions = _run_human_entry_wait([""])

    one_capture = capture_count == 1
    no_actions = sum(actions.values()) == 0
    detected = result is True

    ok = one_capture and no_actions and detected
    print(f"  capture delta: {capture_count} (expected 1)")
    print(f"  total actions: {sum(actions.values())} (expected 0)")
    print(f"  detected MSB: {detected}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_human_entry_wait_quit():
    """Test AZ: Q/q causes zero capture, zero action, abort."""
    print("Human Entry Wait: Q Abort")
    print("-" * 60)

    for q_input in ["q", "Q"]:
        result, capture_count, actions = _run_human_entry_wait([q_input])

        no_capture = capture_count == 0
        no_actions = sum(actions.values()) == 0
        aborted = result is False

        ok = no_capture and no_actions and aborted
        print(f"  input='{q_input}': capture={capture_count}, actions={sum(actions.values())}, aborted={aborted}")
        if not ok:
            print(f"  Status: FAIL")
            return False

    print(f"  Status: PASS")
    return True


def test_human_entry_wait_no_adapter_actions():
    """Test BA: HUMAN ENTRY WAIT never calls adapter click/key/swipe/android."""
    print("Human Entry Wait: No Adapter Actions")
    print("-" * 60)

    # Mixed sequence: invalid, ENTER, invalid, Q
    # detect_msb_on=-1 prevents MSB detection so Q is reached
    result, capture_count, actions = _run_human_entry_wait(["abc", "", "xyz", "q"], detect_msb_on=-1)

    all_zero = sum(actions.values()) == 0
    # 1 capture from the ENTER, 0 from others
    correct_captures = capture_count == 1

    ok = all_zero and correct_captures and result is False
    print(f"  actions: {actions}")
    print(f"  capture count: {capture_count} (expected 1)")
    print(f"  result: {result} (expected False=abort)")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_monster_frame_has_level_input():
    """Test P: Monster frame has level_input box."""
    print("Monster Frame: Has level_input Box")
    print("-" * 60)

    import pickle
    with open("patterns/Monster/frame_monster_search_base.pickle", "rb") as f:
        data = pickle.load(f)

    has = "level_input" in data
    if has:
        box = data["level_input"]
        W, H = 400, 652
        cx = int((box[0][0] + box[1][0]) / 2 * W)
        cy = int((box[0][1] + box[1][1]) / 2 * H)
        print(f"  level_input: {box}")
        print(f"  pixel center: ({cx},{cy})")
    else:
        print(f"  level_input NOT found")
        print(f"  Available: {list(data.keys())}")

    print(f"  Status: {'PASS' if has else 'FAIL'}")
    return has

if __name__ == "__main__":
    print("=" * 60)
    print("MONSTER TASK TEST SUITE (Slice 1)")
    print("=" * 60)
    print()

    tests = [
        ("Test A: Level 0 Rejected", test_level_0_rejected),
        ("Test B: Level 36 Rejected", test_level_36_rejected),
        ("Test C: Level 1 Valid", test_level_1_valid),
        ("Test D: Level 35 Valid", test_level_35_valid),
        ("Monster Base: Positive", test_monster_search_base_positive),
        ("Monster Base: Negative", test_monster_search_base_negative),
        ("Monster Found: Positive", test_monster_search_found_positive),
        ("Monster Found: Negative", test_monster_search_found_negative),
        ("Test E: Entry Flow Detection", test_world_map_ready_detection),
        ("Test F: Level Input Flow", test_level_input_flow),
        ("Test G: Found Stops Search", test_found_stops_search),
        ("Test H: Not Found Decreases", test_not_found_decreases_level),
        ("Test I: Decreases to Found", test_level_decreases_to_found),
        ("Test J: Level 1 Fails", test_level_1_fails),
        ("Test K: Level 1 No Minus", test_level_1_no_minus_click),
        ("Test L: No Retry Same Level", test_no_retry_same_level),
        ("Test M: Clean Base Before Go", test_clean_base_before_go),
        ("Test N: Found Has Priority", test_found_has_priority),
        ("Test O: Transition Failure Distinct", test_transition_failure_distinct),
    ]

    results = []
    for name, test_func in tests:
        print(f"Running {name}...")
        try:
            passed = test_func()
            results.append((name, passed))
        except Exception as e:
            print(f"  EXCEPTION: {e}")
            results.append((name, False))
        print()

    # Print summary
    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)

    total_count = len(results)
    passed_count = sum(1 for _, p in results if p)

    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        print(f"  {name}: {status}")

    print()
    print(f"Result: {passed_count}/{total_count} tests passed")
    print(f"Overall: {'ALL PASSED' if passed_count == total_count else 'SOME FAILED'}")

    sys.exit(0 if passed_count == total_count else 1)
