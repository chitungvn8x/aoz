"""
Unit tests for FleetTracker module.
(task_id: MONSTER-LOOP-DISPATCH-001 - Slice 2)

Tests cover:
1. Real image tracking_fleets.png -> count_active_fleets returns 3 (2 visible + 1 more).
2. Real image frame_world_map_ready.png -> count_active_fleets returns 0.
3. Synthetic 1 bar image -> returns 1.
4. Synthetic 2 bars image without more -> returns 2.
5. wait_for_fleet_return returns True when active fleet count decreases.
6. wait_for_fleet_return returns False on timeout when count never decreases.
7. wait_for_fleet_return handles adapter exceptions gracefully.
8. Edge cases (None, empty, small images).
"""

import os
import sys
import time
from unittest.mock import MagicMock, patch
import cv2
import numpy as np

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fleet_tracker import FleetTracker


class MockAdapter:
    """Mock adapter for simulating screen capture sequences."""

    def __init__(self, captures=None):
        self.captures = list(captures) if captures is not None else []
        self.call_count = 0
        self.is_mock = True

    def capture_game_area(self):
        self.call_count += 1
        if self.captures:
            return self.captures.pop(0)
        return np.zeros((652, 400, 3), dtype=np.uint8)


def test_real_tracking_fleets_returns_3():
    """1. Real image tracking_fleets.png has 2 visible bars + 1 More -> returns 3."""
    print("Test 1: Real tracking_fleets.png returns 3")
    print("-" * 60)
    tracker = FleetTracker()
    img_path = os.path.join("new_parterns", "tracking_fleets.png")
    assert os.path.exists(img_path), f"Fixture not found: {img_path}"
    sc = cv2.imread(img_path)

    visible = tracker.detect_visible_bars(sc)
    more = tracker.detect_more_fleets(sc)
    total = tracker.count_active_fleets(sc)

    print(f"  visible_bars: {visible} (expected 2)")
    print(f"  more_fleets:  {more} (expected 1)")
    print(f"  total active: {total} (expected 3)")

    ok = (visible == 2) and (more == 1) and (total == 3)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_real_world_map_ready_returns_0():
    """2. Real image frame_world_map_ready.png has 0 active fleets -> returns 0."""
    print("Test 2: Real frame_world_map_ready.png returns 0")
    print("-" * 60)
    tracker = FleetTracker()
    img_path = os.path.join("patterns", "Gather", "frame_world_map_ready.png")
    assert os.path.exists(img_path), f"Fixture not found: {img_path}"
    sc = cv2.imread(img_path)

    visible = tracker.detect_visible_bars(sc)
    more = tracker.detect_more_fleets(sc)
    total = tracker.count_active_fleets(sc)

    print(f"  visible_bars: {visible} (expected 0)")
    print(f"  more_fleets:  {more} (expected 0)")
    print(f"  total active: {total} (expected 0)")

    ok = (visible == 0) and (more == 0) and (total == 0)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_synthetic_1_bar_returns_1():
    """3. Synthetic 1 bar image returns 1."""
    print("Test 3: Synthetic 1 bar image returns 1")
    print("-" * 60)
    tracker = FleetTracker()
    base_path = os.path.join("patterns", "Gather", "frame_world_map_ready.png")
    btn_path = os.path.join("patterns", "Monster", "speed_up_button.png")
    assert os.path.exists(base_path) and os.path.exists(btn_path)

    sc = cv2.imread(base_path)
    btn = cv2.imread(btn_path)
    bh, bw = btn.shape[:2]

    # Paste into Bar 1 region ([108:130, 115:155])
    sc[108:108 + bh, 115:115 + bw] = btn

    visible = tracker.detect_visible_bars(sc)
    more = tracker.detect_more_fleets(sc)
    total = tracker.count_active_fleets(sc)

    print(f"  visible_bars: {visible} (expected 1)")
    print(f"  more_fleets:  {more} (expected 0)")
    print(f"  total active: {total} (expected 1)")

    ok = (visible == 1) and (more == 0) and (total == 1)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_synthetic_2_bars_no_more_returns_2():
    """4. Synthetic 2 bars image without dropdown returns 2."""
    print("Test 4: Synthetic 2 bars without dropdown returns 2")
    print("-" * 60)
    tracker = FleetTracker()
    base_path = os.path.join("patterns", "Gather", "frame_world_map_ready.png")
    btn_path = os.path.join("patterns", "Monster", "speed_up_button.png")
    assert os.path.exists(base_path) and os.path.exists(btn_path)

    sc = cv2.imread(base_path)
    btn = cv2.imread(btn_path)
    bh, bw = btn.shape[:2]

    # Paste into Bar 1 and Bar 2
    sc[108:108 + bh, 115:115 + bw] = btn
    sc[145:145 + bh, 115:115 + bw] = btn

    visible = tracker.detect_visible_bars(sc)
    more = tracker.detect_more_fleets(sc)
    total = tracker.count_active_fleets(sc)

    print(f"  visible_bars: {visible} (expected 2)")
    print(f"  more_fleets:  {more} (expected 0)")
    print(f"  total active: {total} (expected 2)")

    ok = (visible == 2) and (more == 0) and (total == 2)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_wait_for_fleet_return_success():
    """5. wait_for_fleet_return returns True when active fleet count drops from 3 to 2."""
    print("Test 5: wait_for_fleet_return succeeds when fleet returns")
    print("-" * 60)
    tracker = FleetTracker()
    tf_path = os.path.join("new_parterns", "tracking_fleets.png")
    wm_path = os.path.join("patterns", "Gather", "frame_world_map_ready.png")
    btn_path = os.path.join("patterns", "Monster", "speed_up_button.png")

    sc_3 = cv2.imread(tf_path)  # 3 fleets
    # Create 2 fleets screenshot (Bar 1 and Bar 2, no dropdown)
    sc_2 = cv2.imread(wm_path)
    btn = cv2.imread(btn_path)
    bh, bw = btn.shape[:2]
    sc_2[108:108 + bh, 115:115 + bw] = btn
    sc_2[145:145 + bh, 115:115 + bw] = btn

    adapter = MockAdapter([sc_3.copy(), sc_3.copy(), sc_2.copy()])
    sleep_calls = []

    returned, current = tracker.wait_for_fleet_return(
        adapter,
        initial_count=3,
        timeout=10.0,
        poll_interval=1.0,
        sleep_fn=lambda s: sleep_calls.append(s),
    )

    print(f"  returned: {returned} (expected True)")
    print(f"  current:  {current} (expected 2)")
    print(f"  adapter calls: {adapter.call_count} (expected 3)")
    print(f"  sleep calls:   {len(sleep_calls)} (expected 2)")

    ok = (returned is True) and (current == 2) and (adapter.call_count == 3)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_wait_for_fleet_return_timeout():
    """6. wait_for_fleet_return returns False when timeout expires without drop."""
    print("Test 6: wait_for_fleet_return returns False on timeout")
    print("-" * 60)
    tracker = FleetTracker()
    tf_path = os.path.join("new_parterns", "tracking_fleets.png")
    sc_3 = cv2.imread(tf_path)

    # Infinite stream of 3 fleets
    class EndlessAdapter:
        def __init__(self, img):
            self.img = img
            self.count = 0
            self.is_mock = True
        def capture_game_area(self):
            self.count += 1
            return self.img

    adapter = EndlessAdapter(sc_3)
    returned, current = tracker.wait_for_fleet_return(
        adapter,
        initial_count=3,
        timeout=0.2,
        poll_interval=0.05,
        sleep_fn=lambda s: time.sleep(s),
    )

    print(f"  returned: {returned} (expected False)")
    print(f"  current:  {current} (expected 3)")
    print(f"  adapter calls: {adapter.count}")

    ok = (returned is False) and (current == 3) and (adapter.count >= 2)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_wait_for_fleet_return_adapter_exception():
    """7. wait_for_fleet_return gracefully handles adapter capture exceptions."""
    print("Test 7: wait_for_fleet_return handles adapter exceptions")
    print("-" * 60)
    tracker = FleetTracker()
    wm_path = os.path.join("patterns", "Gather", "frame_world_map_ready.png")
    sc_0 = cv2.imread(wm_path)

    class FlakyAdapter:
        def __init__(self, good_img):
            self.good_img = good_img
            self.calls = 0
            self.is_mock = True
        def capture_game_area(self):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Simulated emulator capture freeze")
            return self.good_img

    adapter = FlakyAdapter(sc_0)
    returned, current = tracker.wait_for_fleet_return(
        adapter,
        initial_count=1,
        timeout=5.0,
        poll_interval=0.05,
        sleep_fn=lambda s: None,
    )

    print(f"  returned: {returned} (expected True)")
    print(f"  current:  {current} (expected 0)")
    print(f"  adapter calls: {adapter.calls} (expected 2)")

    ok = (returned is True) and (current == 0) and (adapter.calls == 2)
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_empty_and_edge_inputs():
    """8. Test empty, None, and small dimensions input."""
    print("Test 8: Empty, None, and small dimensions handling")
    print("-" * 60)
    tracker = FleetTracker()

    c_none = tracker.count_active_fleets(None)
    c_empty = tracker.count_active_fleets(np.zeros((0, 0, 3), dtype=np.uint8))
    c_small = tracker.count_active_fleets(np.zeros((50, 50, 3), dtype=np.uint8))

    ok = (c_none == 0) and (c_empty == 0) and (c_small == 0)
    print(f"  None: {c_none}, Empty: {c_empty}, Small: {c_small}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


if __name__ == "__main__":
    print("=" * 60)
    print("FLEET TRACKER TEST SUITE (Slice 2)")
    print("=" * 60)
    print()

    tests = [
        ("test_real_tracking_fleets_returns_3", test_real_tracking_fleets_returns_3),
        ("test_real_world_map_ready_returns_0", test_real_world_map_ready_returns_0),
        ("test_synthetic_1_bar_returns_1", test_synthetic_1_bar_returns_1),
        ("test_synthetic_2_bars_no_more_returns_2", test_synthetic_2_bars_no_more_returns_2),
        ("test_wait_for_fleet_return_success", test_wait_for_fleet_return_success),
        ("test_wait_for_fleet_return_timeout", test_wait_for_fleet_return_timeout),
        ("test_wait_for_fleet_return_adapter_exception", test_wait_for_fleet_return_adapter_exception),
        ("test_empty_and_edge_inputs", test_empty_and_edge_inputs),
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

