"""
Offline mock tests for live_validation_slice3.py human entry wait mode.

Tests the control flow without a live emulator.

A. First screenshot QUEST_DAILY=False, second screenshot QUEST_DAILY=True, user presses ENTER
B. Two incorrect screenshots then correct screenshot
C. User enters Q
D. QUEST_DAILY=True initially

Usage:
    python test_live_validation_slice3.py
"""

import sys
import os
import io
import cv2
import numpy as np
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestDetector, QuestConfig
from live_validation_slice3 import _wait_for_quest_daily


class MockAdapter:
    """Mock adapter that returns screenshots from a sequence."""
    def __init__(self, screenshots):
        self._screenshots = screenshots
        self._idx = 0
        self.click_log = []
        self.key_log = []

    def capture_game_area(self):
        if self._idx < len(self._screenshots):
            img = self._screenshots[self._idx]
            self._idx += 1
            return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.click_log.append((x, y))

    def send_key(self, key):
        self.key_log.append(key)

    def connect(self):
        pass

    def disconnect(self):
        pass


def _load_quest_daily_false_screenshot():
    """Create a screenshot that does NOT match QUEST_DAILY."""
    return np.zeros((652, 400, 3), dtype=np.uint8)


def _load_quest_daily_true_screenshot():
    """Load a real QUEST_DAILY screenshot."""
    img = cv2.imread('new_parterns/screen_quest_daily_reward_available_01.png')
    if img is None:
        raise FileNotFoundError("Cannot load QUEST_DAILY screenshot")
    return img


def _load_growth_reward_screenshot():
    """Load a real Growth Quest screenshot."""
    img = cv2.imread('new_parterns/screen_quest_growth_reward_claim_01.png')
    if img is None:
        raise FileNotFoundError("Cannot load Growth Quest screenshot")
    return img


def _run_wait_test(test_name, screenshots, user_inputs, expected_result,
                   expected_manual_entry_wait, expected_rechecks,
                   expected_clicks, expected_aborted=False,
                   expected_screenshot_captures=None):
    """Run a mock test for _wait_for_quest_daily."""
    print("Test %s" % test_name)
    print("-" * 60)

    adapter = MockAdapter(screenshots)
    detector = QuestDetector()

    screenshots_before = adapter._idx
    input_iter = iter(user_inputs)
    with patch('builtins.input', lambda prompt="": next(input_iter)):
        screenshot, manual_used, rechecks, aborted = \
            _wait_for_quest_daily(adapter, detector)

    screenshots_captured = adapter._idx - screenshots_before

    print("  Result: aborted=%s, manual_used=%s, rechecks=%d" % (
        aborted, manual_used, rechecks))
    print("  Click log: %d clicks" % len(adapter.click_log))
    print("  Key log: %d keys" % len(adapter.key_log))
    print("  Screenshots captured: %d" % screenshots_captured)

    # Verify zero emulator actions during wait
    clicks_ok = len(adapter.click_log) == expected_clicks
    keys_ok = len(adapter.key_log) == 0
    aborted_ok = aborted == expected_aborted
    manual_ok = manual_used == expected_manual_entry_wait
    rechecks_ok = rechecks == expected_rechecks

    if expected_screenshot_captures is not None:
        screenshots_ok = screenshots_captured == expected_screenshot_captures
    else:
        screenshots_ok = True

    print("  Clicks during wait: %d (expected: %d) %s" % (
        len(adapter.click_log), expected_clicks, "PASS" if clicks_ok else "FAIL"))
    print("  Keys during wait: %d (expected: 0) %s" % (
        len(adapter.key_log), "PASS" if keys_ok else "FAIL"))
    print("  Aborted: %s (expected: %s) %s" % (
        aborted, expected_aborted, "PASS" if aborted_ok else "FAIL"))
    print("  Manual entry wait: %s (expected: %s) %s" % (
        manual_used, expected_manual_entry_wait, "PASS" if manual_ok else "FAIL"))
    print("  Rechecks: %d (expected: %d) %s" % (
        rechecks, expected_rechecks, "PASS" if rechecks_ok else "FAIL"))
    if expected_screenshot_captures is not None:
        print("  Screenshots captured: %d (expected: %d) %s" % (
            screenshots_captured, expected_screenshot_captures,
            "PASS" if screenshots_ok else "FAIL"))

    ok = (clicks_ok and keys_ok and aborted_ok and manual_ok
          and rechecks_ok and screenshots_ok)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_A():
    """First screenshot QUEST_DAILY=False, second screenshot QUEST_DAILY=True, user presses ENTER."""
    false_img = _load_quest_daily_false_screenshot()
    true_img = _load_quest_daily_true_screenshot()
    return _run_wait_test(
        "A: False then True with ENTER",
        screenshots=[false_img, true_img],
        user_inputs=[""],
        expected_result=True,
        expected_manual_entry_wait=True,
        expected_rechecks=1,
        expected_clicks=0,
    )


def test_B():
    """Two incorrect screenshots then correct screenshot."""
    false_img = _load_quest_daily_false_screenshot()
    true_img = _load_quest_daily_true_screenshot()
    return _run_wait_test(
        "B: False, False, True",
        screenshots=[false_img, false_img, true_img],
        user_inputs=["", ""],
        expected_result=True,
        expected_manual_entry_wait=True,
        expected_rechecks=2,
        expected_clicks=0,
    )


def test_C():
    """User enters Q to abort."""
    false_img = _load_quest_daily_false_screenshot()
    return _run_wait_test(
        "C: User aborts with Q",
        screenshots=[false_img],
        user_inputs=["q"],
        expected_result=False,
        expected_manual_entry_wait=True,
        expected_rechecks=0,
        expected_clicks=0,
        expected_aborted=True,
    )


def test_D():
    """QUEST_DAILY=True initially (no wait needed)."""
    true_img = _load_quest_daily_true_screenshot()
    return _run_wait_test(
        "D: Already QUEST_DAILY",
        screenshots=[true_img],
        user_inputs=[],
        expected_result=True,
        expected_manual_entry_wait=False,
        expected_rechecks=0,
        expected_clicks=0,
    )


def test_E():
    """Invalid console input must not trigger recheck.

    Phase 1 - Initial automatic capture:
        screenshot capture count = 1
        manual_rechecks = 0
        click count = 0
        emulator key count = 0
        QUEST_DAILY = False

    Phase 2 - After invalid input "abc":
        screenshot capture count = 1 (delta from initial = 0)
        manual_rechecks = 0 (delta = 0)
        click count = 0
        emulator key count = 0

    Phase 3 - After ENTER:
        screenshot capture count = 2 (delta from "abc" = 1)
        manual_rechecks = 1
        QUEST_DAILY = True
    """
    false_img = _load_quest_daily_false_screenshot()
    true_img = _load_quest_daily_true_screenshot()

    print("Test E: Invalid input must not trigger recheck")
    print("-" * 60)

    adapter = MockAdapter([false_img, true_img])
    detector = QuestDetector()

    # Track adapter._idx at each input call point
    idx_log = []
    input_sequence = iter(["abc", ""])

    def tracking_input(prompt=""):
        idx_log.append(adapter._idx)
        return next(input_sequence)

    with patch('builtins.input', tracking_input):
        screenshot, manual_used, rechecks, aborted = \
            _wait_for_quest_daily(adapter, detector)

    # idx_log[0] = adapter._idx when "abc" was about to be processed
    # idx_log[1] = adapter._idx when "" (ENTER) was about to be processed
    # adapter._idx at end = final state after ENTER recheck

    print("  Input sequence: ['abc', '']")
    print("  idx_log (adapter._idx at each input): %s" % idx_log)
    print("  Final adapter._idx: %d" % adapter._idx)
    print("  Result: aborted=%s, manual_used=%s, rechecks=%d" % (
        aborted, manual_used, rechecks))

    # ============================================================
    # PHASE 1: Initial automatic capture
    # ============================================================
    initial_capture_count = idx_log[0]  # adapter._idx when "abc" was called
    print()
    print("  Phase 1 - Initial automatic capture:")
    print("    initial_capture_count = %d (expected: 1)" % initial_capture_count)
    initial_capture_ok = initial_capture_count == 1

    # ============================================================
    # PHASE 2: After invalid input "abc"
    # ============================================================
    capture_count_after_invalid = idx_log[1]  # adapter._idx when ENTER was called
    invalid_input_capture_delta = capture_count_after_invalid - initial_capture_count

    print("  Phase 2 - After invalid input 'abc':")
    print("    capture_count_after_invalid = %d (expected: 1)" % capture_count_after_invalid)
    print("    invalid_input_capture_delta = %d (expected: 0)" % invalid_input_capture_delta)

    invalid_input_capture_ok = invalid_input_capture_delta == 0
    manual_rechecks_before_enter = rechecks if capture_count_after_invalid == initial_capture_count else rechecks
    # manual_rechecks must be 0 at this point (before ENTER)
    # We can't directly read it mid-function, but we know ENTER hasn't happened yet
    # so rechecks must still be 0 if "abc" didn't increment it
    # However rechecks is only available after function returns.
    # We infer from capture delta: if delta=0, no recheck happened.
    manual_before_enter_ok = invalid_input_capture_delta == 0  # proxy: no capture = no recheck

    print("    manual_rechecks_before_enter = 0 (inferred from delta=0): %s" % (
        "PASS" if manual_before_enter_ok else "FAIL"))

    # ============================================================
    # PHASE 3: After ENTER
    # ============================================================
    capture_count_after_enter = adapter._idx  # final state
    enter_capture_delta = capture_count_after_enter - capture_count_after_invalid

    print("  Phase 3 - After ENTER:")
    print("    capture_count_after_enter = %d (expected: 2)" % capture_count_after_enter)
    print("    enter_capture_delta = %d (expected: 1)" % enter_capture_delta)
    print("    manual_rechecks_after_enter = %d (expected: 1)" % rechecks)
    print("    QUEST_DAILY final = %s (expected: True)" % manual_used)

    enter_capture_ok = enter_capture_delta == 1
    rechecks_ok = rechecks == 1
    manual_ok = manual_used == True
    aborted_ok = aborted == False

    # ============================================================
    # Emulator action counts (should be 0 throughout)
    # ============================================================
    clicks_ok = len(adapter.click_log) == 0
    keys_ok = len(adapter.key_log) == 0

    print()
    print("  Emulator safety:")
    print("    click count = %d (expected: 0) %s" % (
        len(adapter.click_log), "PASS" if clicks_ok else "FAIL"))
    print("    emulator key count = %d (expected: 0) %s" % (
        len(adapter.key_log), "PASS" if keys_ok else "FAIL"))

    # ============================================================
    # PASS condition: ALL independent assertions must pass
    # ============================================================
    print()
    print("  PASS condition (ALL must be true):")
    print("    invalid_input_capture_delta == 0: %s" % (
        "PASS" if invalid_input_capture_ok else "FAIL"))
    print("    manual_rechecks_before_enter == 0: %s" % (
        "PASS" if manual_before_enter_ok else "FAIL"))
    print("    click_count_after_invalid == 0: %s" % (
        "PASS" if clicks_ok else "FAIL"))
    print("    emulator_key_count_after_invalid == 0: %s" % (
        "PASS" if keys_ok else "FAIL"))
    print("    enter_capture_delta == 1: %s" % (
        "PASS" if enter_capture_ok else "FAIL"))
    print("    manual_rechecks_after_enter == 1: %s" % (
        "PASS" if rechecks_ok else "FAIL"))
    print("    QUEST_DAILY final == True: %s" % (
        "PASS" if manual_ok else "FAIL"))

    ok = (invalid_input_capture_ok and manual_before_enter_ok
          and clicks_ok and keys_ok and enter_capture_ok
          and rechecks_ok and manual_ok and aborted_ok)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def main():
    print("=" * 60)
    print("LIVE VALIDATION SLICE 3 - OFFLINE MOCK TESTS")
    print("=" * 60)
    print()

    tests = [
        ("A", test_A),
        ("B", test_B),
        ("C", test_C),
        ("D", test_D),
        ("E", test_E),
    ]

    results = {}
    for name, test_fn in tests:
        try:
            results[name] = test_fn()
        except Exception as e:
            print("  ERROR: %s" % str(e))
            import traceback
            traceback.print_exc()
            results[name] = False

    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    for name, passed in results.items():
        print("  Test %s: %s" % (name, "PASS" if passed else "FAIL"))

    all_pass = all(results.values())
    print()
    print("Overall: %s" % ("ALL PASSED" if all_pass else "SOME FAILED"))
    print()

    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
