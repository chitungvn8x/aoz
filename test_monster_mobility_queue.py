"""
Unit tests for MonsterTask Slice 1: Mobility & Queue Guards.
(task_id: MONSTER-LOOP-DISPATCH-001)

Tests cover:
1. test_detect_out_of_mobility_real_toast: Uses new_parterns/not_enough_mobility.png -> returns True, "toast".
2. test_detect_out_of_mobility_real_pixel_check: Masks out toast on not_enough_mobility.png -> returns True, "mobility_under_10".
3. test_detect_out_of_mobility_sufficient: Synthetic image with 2 digits after slash (e.g. 10/25) -> returns False, "ok".
4. test_detect_out_of_mobility_not_detected: Blank image -> returns False, "not_detected".
5. test_detect_queue_full_mock: Mock queue_full frame detect returning True -> returns True.
6. test_handle_queue_full: Tests ESC and recovery to WORLD_MAP_READY -> returns MonsterResult.QUEUE_FULL.
7. test_handle_attack_out_of_mobility_flow: Tests _handle_attack_and_march when mobility depleted -> returns MonsterResult.OUT_OF_MOBILITY and verifies ESC was sent.
8. test_handle_attack_queue_full_flow: Tests _handle_attack_and_march when queue full popup appears -> returns MonsterResult.QUEUE_FULL and verifies ESC was sent.
9. test_handle_set_out_out_of_mobility_flow: Tests _handle_attack_and_march when out of mobility appears after Set Out -> returns MonsterResult.OUT_OF_MOBILITY.
"""

import os
import sys
import time
from unittest.mock import MagicMock, patch
import cv2
import numpy as np

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from monster_task import (
    MonsterTask,
    MonsterConfig,
    MonsterResult,
    MonsterGameState,
)
from gather_task import GatherFrame


class MockAdapter:
    """Mock adapter simulating LDPlayerAdapter interactions."""

    def __init__(self):
        self.clicks = []
        self.keys = []
        self.swipes = []
        self.screenshots = []
        self.is_mock = True

    def capture_game_area(self):
        if self.screenshots:
            return self.screenshots.pop(0)
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((int(x), int(y)))

    def send_key(self, key):
        self.keys.append(str(key))

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2), duration_ms))

    def android_long_press(self, x, y, duration_ms=1800):
        pass

    def android_input_text(self, text):
        pass

    def android_keyevent(self, keycode):
        pass


def test_detect_out_of_mobility_real_toast():
    """1. Detect out of mobility via real toast banner on not_enough_mobility.png."""
    print("Test 1: Detect Out of Mobility via Real Toast Banner")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    img_path = os.path.join("new_parterns", "not_enough_mobility.png")
    assert os.path.exists(img_path), f"Fixture missing: {img_path}"
    sc = cv2.imread(img_path)

    detected, reason = task._detect_out_of_mobility(sc)
    print(f"  detected: {detected}, reason: {reason}")
    ok = (detected is True) and (reason == "toast")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_detect_out_of_mobility_real_pixel_check():
    """2. Detect out of mobility via Formation header blue pixels when toast is masked."""
    print("Test 2: Detect Out of Mobility via Real Pixel Check (Toast Masked)")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    img_path = os.path.join("new_parterns", "not_enough_mobility.png")
    assert os.path.exists(img_path), f"Fixture missing: {img_path}"
    sc = cv2.imread(img_path)

    # Mask out the toast region (y: [130, 270], x: [120, 280])
    sc_masked = sc.copy()
    sc_masked[130:270, 120:280] = 0

    detected, reason = task._detect_out_of_mobility(sc_masked)
    print(f"  detected: {detected}, reason: {reason}")
    ok = (detected is True) and (reason == "mobility_under_10")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_detect_out_of_mobility_sufficient():
    """3. Verify sufficient mobility (remaining >= 10, e.g. 10/25) returns False, 'ok'."""
    print("Test 3: Sufficient Mobility Check (Remaining >= 10)")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    img_path = os.path.join("new_parterns", "not_enough_mobility.png")
    assert os.path.exists(img_path), f"Fixture missing: {img_path}"
    sc = cv2.imread(img_path)

    # Mask out toast
    sc_synth = sc.copy()
    sc_synth[130:270, 120:280] = 0

    # Draw additional bright blue pixels representing second digit extending >= x=293 (e.g. 293..297)
    # Bright blue in BGR: B > 160, R < 100, G < 100
    sc_synth[70:86, 293:297] = [220, 40, 40]

    detected, reason = task._detect_out_of_mobility(sc_synth)
    print(f"  detected: {detected}, reason: {reason}")
    ok = (detected is False) and (reason == "ok")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_detect_out_of_mobility_not_detected():
    """4. Verify blank image returns (False, 'not_detected')."""
    print("Test 4: Clean Fallback on Blank Image")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    blank = np.zeros((652, 400, 3), dtype=np.uint8)
    detected, reason = task._detect_out_of_mobility(blank)
    print(f"  detected: {detected}, reason: {reason}")
    ok = (detected is False) and (reason == "not_detected")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_detect_queue_full_mock():
    """5. Detect Queue Full popup dialog using GatherFrame."""
    print("Test 5: Detect Queue Full Popup Dialog")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    # Test with mock frame returning True
    mock_frame = MagicMock()
    mock_frame.detect.return_value = (True, 0.05)
    task.frames["queue_full"] = mock_frame

    dummy_sc = np.zeros((652, 400, 3), dtype=np.uint8)
    res_true = task._detect_queue_full(dummy_sc)

    # Test with mock frame returning False
    mock_frame.detect.return_value = (False, 1.0)
    res_false = task._detect_queue_full(dummy_sc)

    # Test with real screen fixture if present
    qf_fixture = os.path.join("new_parterns", "screen_queue_full_01.png")
    real_ok = True
    if os.path.exists(qf_fixture):
        task.frames["queue_full"] = GatherFrame("queue_full")
        sc_qf = cv2.imread(qf_fixture)
        res_real = task._detect_queue_full(sc_qf)
        real_ok = (res_real is True)
        print(f"  Real fixture screen_queue_full_01 detected: {res_real}")

    ok = (res_true is True) and (res_false is False) and real_ok
    print(f"  Mock detected True: {res_true}")
    print(f"  Mock detected False: {res_false}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_handle_queue_full():
    """6. Handle Queue Full: presses ESC and waits for WORLD_MAP_READY."""
    print("Test 6: Handle Queue Full Recovery Flow")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    with patch.object(task, "_wait_for_state", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as mock_wait:
        res = task._handle_queue_full()
        ok_res = (res == MonsterResult.QUEUE_FULL)
        ok_esc = ("{ESC}" in adapter.keys)
        mock_wait.assert_called_with(MonsterGameState.WORLD_MAP_READY, timeout=5.0)

    # Also test safe corner fallback when initial ESC does not recover
    adapter2 = MockAdapter()
    task2 = MonsterTask(adapter2, config)
    with patch.object(task2, "_wait_for_state", side_effect=[(False, MonsterGameState.UNKNOWN), (True, MonsterGameState.WORLD_MAP_READY)]), patch("time.sleep"):
        res2 = task2._handle_queue_full()
        ok_fallback_res = (res2 == MonsterResult.QUEUE_FULL)
        ok_fallback_click = ((10, 10) in adapter2.clicks)

    ok = ok_res and ok_esc and ok_fallback_res and ok_fallback_click
    print(f"  Result is QUEUE_FULL: {ok_res}")
    print(f"  ESC was pressed: {ok_esc}")
    print(f"  Safe corner fallback works: {ok_fallback_click}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_handle_attack_out_of_mobility_flow():
    """7. Test _handle_attack_and_march when Out of Mobility is detected on Formation Screen."""
    print("Test 7: Attack -> Formation Screen OUT_OF_MOBILITY Guard Flow")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    with patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
         patch.object(task, "_detect_out_of_mobility", return_value=(True, "mobility_under_10")), \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch("time.sleep"):
        res = task._handle_attack_and_march()

        ok_res = (res == MonsterResult.OUT_OF_MOBILITY)
        ok_esc = ("{ESC}" in adapter.keys)
        # Verify Set Out was never clicked
        ok_no_set_out = ((333, 623) not in adapter.clicks)
        # Verify Attack button was clicked
        ok_attack_clicked = ((200, 438) in adapter.clicks)

    ok = ok_res and ok_esc and ok_no_set_out and ok_attack_clicked
    print(f"  Result is OUT_OF_MOBILITY: {ok_res}")
    print(f"  ESC was pressed: {ok_esc}")
    print(f"  Set Out was NOT clicked: {ok_no_set_out}")
    print(f"  Attack button was clicked: {ok_attack_clicked}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_handle_attack_queue_full_flow():
    """8. Test _handle_attack_and_march when Queue Full dialog appears."""
    print("Test 8: Attack -> QUEUE_FULL Guard Flow (After Attack & After Set Out)")
    print("-" * 60)

    # Sub-case A: Queue Full appears immediately after Attack click
    adapter_a = MockAdapter()
    config_a = MonsterConfig(configured_level=8)
    task_a = MonsterTask(adapter_a, config_a)

    with patch.object(task_a, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task_a, "_detect_queue_full", return_value=True), \
         patch.object(task_a, "_wait_for_state", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch("time.sleep"):
        res_a = task_a._handle_attack_and_march()

        ok_res_a = (res_a == MonsterResult.QUEUE_FULL)
        ok_esc_a = ("{ESC}" in adapter_a.keys)
        ok_no_set_out_a = ((333, 623) not in adapter_a.clicks)

    # Sub-case B: Queue Full appears after Set Out click (formation was opened, then dispatch rejected)
    adapter_b = MockAdapter()
    config_b = MonsterConfig(configured_level=8)
    task_b = MonsterTask(adapter_b, config_b)

    # Queue full returns False while opening formation, then True after Set Out click
    qf_seq = [False, False, True]
    with patch.object(task_b, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task_b, "_detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
         patch.object(task_b, "_detect_out_of_mobility", return_value=(False, "ok")), \
         patch.object(task_b, "_detect_queue_full", side_effect=lambda sc: qf_seq.pop(0) if qf_seq else False), \
         patch.object(task_b, "_wait_for_state", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch("time.sleep"):
        res_b = task_b._handle_attack_and_march()

        ok_res_b = (res_b == MonsterResult.QUEUE_FULL)
        ok_esc_b = ("{ESC}" in adapter_b.keys)
        ok_set_out_b = ((333, 623) in adapter_b.clicks)

    ok = ok_res_a and ok_esc_a and ok_no_set_out_a and ok_res_b and ok_esc_b and ok_set_out_b
    print(f"  Case A: QUEUE_FULL={ok_res_a}, ESC={ok_esc_a}, no Set Out={ok_no_set_out_a}")
    print(f"  Case B: QUEUE_FULL={ok_res_b}, ESC={ok_esc_b}, Set Out clicked={ok_set_out_b}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_handle_set_out_out_of_mobility_flow():
    """9. Test _handle_attack_and_march when Out of Mobility appears after Set Out."""
    print("Test 9: Attack -> Set Out -> OUT_OF_MOBILITY Guard Flow")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8)
    task = MonsterTask(adapter, config)

    oom_seq = [(False, "not_detected"), (True, "toast")]
    with patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
         patch.object(task, "_detect_out_of_mobility", side_effect=lambda sc: oom_seq.pop(0) if oom_seq else (False, "not_detected")), \
         patch.object(task, "_detect_queue_full", return_value=False), \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch("time.sleep"):
        res = task._handle_attack_and_march()

        ok_res = (res == MonsterResult.OUT_OF_MOBILITY)
        ok_esc = ("{ESC}" in adapter.keys)
        ok_set_out = ((333, 623) in adapter.clicks)

    ok = ok_res and ok_esc and ok_set_out
    print(f"  Result is OUT_OF_MOBILITY: {ok_res}")
    print(f"  ESC was pressed: {ok_esc}")
    print(f"  Set Out was clicked: {ok_set_out}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


if __name__ == "__main__":
    print("=" * 60)
    print("MONSTER MOBILITY & QUEUE GUARDS TEST SUITE")
    print("=" * 60)
    print()
    tests = [
        ("test_detect_out_of_mobility_real_toast", test_detect_out_of_mobility_real_toast),
        ("test_detect_out_of_mobility_real_pixel_check", test_detect_out_of_mobility_real_pixel_check),
        ("test_detect_out_of_mobility_sufficient", test_detect_out_of_mobility_sufficient),
        ("test_detect_out_of_mobility_not_detected", test_detect_out_of_mobility_not_detected),
        ("test_detect_queue_full_mock", test_detect_queue_full_mock),
        ("test_handle_queue_full", test_handle_queue_full),
        ("test_handle_attack_out_of_mobility_flow", test_handle_attack_out_of_mobility_flow),
        ("test_handle_attack_queue_full_flow", test_handle_attack_queue_full_flow),
        ("test_handle_set_out_out_of_mobility_flow", test_handle_set_out_out_of_mobility_flow),
    ]

    results = []
    for name, fn in tests:
        try:
            passed = fn()
            results.append((name, passed))
        except Exception as e:
            print(f"  EXCEPTION: {e}")
            results.append((name, False))
        print()

    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    total = len(results)
    passed_count = sum(1 for _, p in results if p)
    for name, p in results:
        status = "PASS" if p else "FAIL"
        print(f"  {name}: {status}")

    print()
    print(f"Result: {passed_count}/{total} tests passed")
    print(f"Overall: {'ALL PASSED' if passed_count == total else 'SOME FAILED'}")
    sys.exit(0 if passed_count == total else 1)

