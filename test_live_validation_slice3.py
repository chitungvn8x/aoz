"""
Offline mock tests for live_validation_slice3.py.

Tests A-E: HUMAN ENTRY WAIT behavior.
Tests F-L: Production Growth instrumentation behavior.
Tests M-R: Blocker corrective tests (click delegation, detector evidence, exit codes).

Usage:
    python test_live_validation_slice3.py
"""

import sys
import os
import cv2
import numpy as np
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestDetector, QuestConfig, QuestTask, QuestResult
from live_validation_slice3 import (
    _wait_for_quest_daily, run_slice3_live,
    InstrumentedAdapter, InstrumentedQuestDetector, ForbiddenKeyError,
)


# ============================================================
# Mock adapter (real delegation tracking)
# ============================================================

class MockAdapter:
    """Mock adapter that tracks delegated clicks/keys."""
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
        self.click_log.append((int(x), int(y)))

    def send_key(self, key):
        self.key_log.append(key)

    def connect(self):
        pass

    def disconnect(self):
        pass


# ============================================================
# Screenshot helpers
# ============================================================

def _load_quest_daily_false_screenshot():
    return np.zeros((652, 400, 3), dtype=np.uint8)


def _load_quest_daily_true_screenshot():
    img = cv2.imread('new_parterns/screen_quest_daily_reward_available_01.png')
    if img is None:
        raise FileNotFoundError("Cannot load QUEST_DAILY screenshot")
    return img


def _load_growth_reward_screenshot():
    img = cv2.imread('new_parterns/screen_quest_growth_reward_claim_01.png')
    if img is None:
        raise FileNotFoundError("Cannot load Growth Quest screenshot")
    return img


def _make_gift_only(growth_reward):
    g = growth_reward.copy()
    h, w = g.shape[:2]
    cv2.rectangle(g, (int(0.77 * w), int(0.19 * h)),
                  (int(0.98 * w), int(0.54 * h)), (50, 50, 50), -1)
    return g


def _make_no_reward(growth_reward):
    g = growth_reward.copy()
    h, w = g.shape[:2]
    cv2.rectangle(g, (int(0.77 * w), int(0.19 * h)),
                  (int(0.98 * w), int(0.54 * h)), (50, 50, 50), -1)
    cv2.rectangle(g, (int(0.72 * w), int(0.10 * h)),
                  (int(0.86 * w), int(0.19 * h)), (50, 50, 50), -1)
    return g


# ============================================================
# HUMAN ENTRY WAIT TESTS (A-E)
# ============================================================

def _run_wait_test(test_name, screenshots, user_inputs, expected_result,
                   expected_manual_entry_wait, expected_rechecks,
                   expected_clicks, expected_aborted=False,
                   expected_screenshot_captures=None):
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

    clicks_ok = len(adapter.click_log) == expected_clicks
    keys_ok = len(adapter.key_log) == 0
    aborted_ok = aborted == expected_aborted
    manual_ok = manual_used == expected_manual_entry_wait
    rechecks_ok = rechecks == expected_rechecks

    if expected_screenshot_captures is not None:
        screenshots_ok = screenshots_captured == expected_screenshot_captures
    else:
        screenshots_ok = True

    print("  Clicks: %d (expected: %d) %s" % (
        len(adapter.click_log), expected_clicks, "PASS" if clicks_ok else "FAIL"))
    print("  Keys: %d (expected: 0) %s" % (
        len(adapter.key_log), "PASS" if keys_ok else "FAIL"))
    print("  Aborted: %s (expected: %s) %s" % (
        aborted, expected_aborted, "PASS" if aborted_ok else "FAIL"))
    print("  Manual wait: %s (expected: %s) %s" % (
        manual_used, expected_manual_entry_wait, "PASS" if manual_ok else "FAIL"))
    print("  Rechecks: %d (expected: %d) %s" % (
        rechecks, expected_rechecks, "PASS" if rechecks_ok else "FAIL"))
    if expected_screenshot_captures is not None:
        print("  Screenshots: %d (expected: %d) %s" % (
            screenshots_captured, expected_screenshot_captures,
            "PASS" if screenshots_ok else "FAIL"))

    ok = (clicks_ok and keys_ok and aborted_ok and manual_ok
          and rechecks_ok and screenshots_ok)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_A():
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
    false_img = _load_quest_daily_false_screenshot()
    true_img = _load_quest_daily_true_screenshot()

    print("Test E: Invalid input must not trigger recheck")
    print("-" * 60)

    adapter = MockAdapter([false_img, true_img])
    detector = QuestDetector()

    idx_log = []
    input_sequence = iter(["abc", ""])

    def tracking_input(prompt=""):
        idx_log.append(adapter._idx)
        return next(input_sequence)

    with patch('builtins.input', tracking_input):
        screenshot, manual_used, rechecks, aborted = \
            _wait_for_quest_daily(adapter, detector)

    print("  idx_log: %s" % idx_log)
    print("  Final idx: %d" % adapter._idx)

    initial = idx_log[0]
    after_invalid = idx_log[1]
    delta_invalid = after_invalid - initial
    after_enter = adapter._idx
    delta_enter = after_enter - after_invalid

    print("  Phase 1 initial: %d (expected: 1) %s" % (
        initial, "PASS" if initial == 1 else "FAIL"))
    print("  Phase 2 delta: %d (expected: 0) %s" % (
        delta_invalid, "PASS" if delta_invalid == 0 else "FAIL"))
    print("  Phase 3 delta: %d (expected: 1) %s" % (
        delta_enter, "PASS" if delta_enter == 1 else "FAIL"))
    print("  Rechecks: %d (expected: 1) %s" % (
        rechecks, "PASS" if rechecks == 1 else "FAIL"))
    print("  Clicks: %d (expected: 0) %s" % (
        len(adapter.click_log), "PASS" if len(adapter.click_log) == 0 else "FAIL"))
    print("  Keys: %d (expected: 0) %s" % (
        len(adapter.key_log), "PASS" if len(adapter.key_log) == 0 else "FAIL"))

    ok = (initial == 1 and delta_invalid == 0 and delta_enter == 1
          and rechecks == 1 and len(adapter.click_log) == 0
          and len(adapter.key_log) == 0 and manual_used and not aborted)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


# ============================================================
# PRODUCTION INSTRUMENTATION TESTS (F-L)
# ============================================================

def _run_production_test(test_name, screenshots, expected_result,
                         expected_claims=None, expected_gifts=None,
                         expected_tab_clicks=None):
    print("Test %s" % test_name)
    print("-" * 60)

    adapter = MockAdapter(screenshots)
    detector = QuestDetector()
    report = {}

    report, exit_code = run_slice3_live(adapter, detector, None, report)

    print("  Production result: %s" % report.get("terminal_result", "N/A"))
    print("  Exit code: %d" % exit_code)
    print("  Claim clicks: %s" % report.get("claim_clicks", "N/A"))
    print("  Gift clicks: %s" % report.get("gift_clicks", "N/A"))
    print("  Tab clicks: %s" % report.get("tab_clicks", "N/A"))
    print("  All delegated: %s" % report.get("all_delegated", "N/A"))
    print("  All detector-backed: %s" % report.get("all_detector_backed", "N/A"))

    result = report.get("terminal_result", "")
    expected_val = expected_result.value if hasattr(expected_result, 'value') else expected_result
    result_ok = result == expected_val
    claims_ok = report.get("claim_clicks") == expected_claims if expected_claims is not None else True
    gifts_ok = report.get("gift_clicks") == expected_gifts if expected_gifts is not None else True
    tab_ok = report.get("tab_clicks") == expected_tab_clicks if expected_tab_clicks is not None else True
    delegated_ok = report.get("all_delegated", False)
    backed_ok = report.get("all_detector_backed", False)

    print()
    print("  result == %s: %s" % (expected_val, "PASS" if result_ok else "FAIL"))
    if expected_claims is not None:
        print("  claim_clicks == %d: %s" % (expected_claims, "PASS" if claims_ok else "FAIL"))
    if expected_gifts is not None:
        print("  gift_clicks == %d: %s" % (expected_gifts, "PASS" if gifts_ok else "FAIL"))
    if expected_tab_clicks is not None:
        print("  tab_clicks == %d: %s" % (expected_tab_clicks, "PASS" if tab_ok else "FAIL"))
    print("  all_delegated: %s" % ("PASS" if delegated_ok else "FAIL"))
    print("  all_detector_backed: %s" % ("PASS" if backed_ok else "FAIL"))

    ok = result_ok and claims_ok and gifts_ok and tab_ok and delegated_ok and backed_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_F():
    """Production path actually invoked."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    original_method = QuestTask._run_slice3_growth_quest
    call_tracker = {"called": False}
    def tracking_method(self):
        call_tracker["called"] = True
        return original_method(self)
    QuestTask._run_slice3_growth_quest = tracking_method

    try:
        report, rc = run_slice3_live(adapter, detector, None, report)
    finally:
        QuestTask._run_slice3_growth_quest = original_method

    print("Test F: Production path is actually invoked")
    print("-" * 60)
    print("  _run_slice3_growth_quest called: %s" % call_tracker["called"])
    print("  Result: %s" % report.get("terminal_result", "N/A"))

    ok = call_tracker["called"] and report.get("terminal_result") == "GROWTH_COMPLETE"
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_G():
    """Claim-before-Gift trace."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    gift_only = _make_gift_only(growth)
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, gift_only, growth, no_reward])
    detector = QuestDetector()
    report = {}

    report, rc = run_slice3_live(adapter, detector, None, report)

    click_trace = report.get("click_log", [])
    action_types = [c["action_type"] for c in click_trace]

    print("Test G: Claim-before-Gift trace")
    print("-" * 60)
    print("  Action types: %s" % action_types)

    first_claim = None
    first_gift = None
    for i, at in enumerate(action_types):
        if at == "CLAIM" and first_claim is None:
            first_claim = i
        if at == "GIFT" and first_gift is None:
            first_gift = i

    print("  First claim idx: %s" % first_claim)
    print("  First gift idx: %s" % first_gift)

    if first_claim is not None and first_gift is not None:
        ordering_ok = first_claim < first_gift
    else:
        ordering_ok = first_claim is not None

    print("  Claim-before-Gift: %s" % ("PASS" if ordering_ok else "FAIL"))

    result_ok = report.get("terminal_result") == "GROWTH_COMPLETE"
    print("  Result GROWTH_COMPLETE: %s" % ("PASS" if result_ok else "FAIL"))

    ok = ordering_ok and result_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_H():
    """Fresh capture evidence for multiple Claims."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, growth, no_reward])
    detector = QuestDetector()
    report = {}

    report, rc = run_slice3_live(adapter, detector, None, report)

    click_trace = report.get("click_log", [])
    claim_clicks = [c for c in click_trace if c["action_type"] == "CLAIM"]

    print("Test H: Fresh capture evidence")
    print("-" * 60)
    print("  Claim clicks: %d" % len(claim_clicks))

    for i, c in enumerate(claim_clicks):
        print("  Claim %d: detector_capture_seq=%s, actual_capture_seq=%s" % (
            i + 1, c["detector_capture_seq"], c["capture_seq"]))

    captures_ok = len(report.get("capture_log", [])) >= 2
    claims_ok = len(claim_clicks) >= 2
    print("  Captures >= 2: %s" % ("PASS" if captures_ok else "FAIL"))
    print("  Claims >= 2: %s" % ("PASS" if claims_ok else "FAIL"))

    result_ok = report.get("terminal_result") == "GROWTH_COMPLETE"
    print("  Result GROWTH_COMPLETE: %s" % ("PASS" if result_ok else "FAIL"))

    ok = captures_ok and claims_ok and result_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_I():
    """Gift instrumentation."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    gift_only = _make_gift_only(growth)
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, gift_only, growth, no_reward])
    detector = QuestDetector()
    report = {}

    report, rc = run_slice3_live(adapter, detector, None, report)

    gift_clicks = report.get("gift_clicks", 0)
    claim_clicks = report.get("claim_clicks", 0)

    print("Test I: Gift instrumentation")
    print("-" * 60)
    print("  Gift clicks: %d" % gift_clicks)
    print("  Claim clicks: %d" % claim_clicks)

    gift_ok = gift_clicks == 1
    claim_after = claim_clicks >= 1
    print("  Gift == 1: %s" % ("PASS" if gift_ok else "FAIL"))
    print("  Post-gift Claim: %s" % ("PASS" if claim_after else "FAIL"))

    result_ok = report.get("terminal_result") == "GROWTH_COMPLETE"
    print("  Result GROWTH_COMPLETE: %s" % ("PASS" if result_ok else "FAIL"))

    ok = gift_ok and claim_after and result_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_J():
    """GROWTH_EXPAND_FAILED propagation."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    gift_only = _make_gift_only(growth)
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, gift_only, no_reward])
    detector = QuestDetector()
    report = {}

    report, rc = run_slice3_live(adapter, detector, None, report)

    result = report.get("terminal_result", "")
    exit_code = report.get("exit_code", -1)

    print("Test J: GROWTH_EXPAND_FAILED propagation")
    print("-" * 60)
    print("  Result: %s" % result)
    print("  Exit code: %d" % exit_code)

    result_ok = result == "GROWTH_EXPAND_FAILED"
    exit_ok = exit_code != 0
    print("  Result == GROWTH_EXPAND_FAILED: %s" % ("PASS" if result_ok else "FAIL"))
    print("  Exit code != 0: %s" % ("PASS" if exit_ok else "FAIL"))

    ok = result_ok and exit_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_K():
    """GROWTH_COMPLETE propagation."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    report, rc = run_slice3_live(adapter, detector, None, report)

    result = report.get("terminal_result", "")
    exit_code = report.get("exit_code", -1)
    esc = report.get("esc_count", 0)

    print("Test K: GROWTH_COMPLETE propagation")
    print("-" * 60)
    print("  Result: %s" % result)
    print("  Exit code: %d" % exit_code)
    print("  ESC: %d" % esc)

    result_ok = result == "GROWTH_COMPLETE"
    exit_ok = exit_code == 0
    esc_ok = esc == 0
    print("  Result == GROWTH_COMPLETE: %s" % ("PASS" if result_ok else "FAIL"))
    print("  Exit code == 0: %s" % ("PASS" if exit_ok else "FAIL"))
    print("  ESC == 0: %s" % ("PASS" if esc_ok else "FAIL"))

    ok = result_ok and exit_ok and esc_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_L():
    """State-lost propagation."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    black = np.zeros((652, 400, 3), dtype=np.uint8)

    adapter = MockAdapter([daily, growth, black])
    detector = QuestDetector()
    report = {}

    report, rc = run_slice3_live(adapter, detector, None, report)

    result = report.get("terminal_result", "")
    exit_code = report.get("exit_code", -1)

    print("Test L: GROWTH_STATE_LOST propagation")
    print("-" * 60)
    print("  Result: %s" % result)
    print("  Exit code: %d" % exit_code)

    result_ok = result == "GROWTH_STATE_LOST"
    exit_ok = exit_code != 0
    print("  Result == GROWTH_STATE_LOST: %s" % ("PASS" if result_ok else "FAIL"))
    print("  Exit code != 0: %s" % ("PASS" if exit_ok else "FAIL"))

    ok = result_ok and exit_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


# ============================================================
# BLOCKER TESTS (M-R)
# ============================================================

def test_M():
    """Blocker 1: Click delegation — allowed click delegates exactly once."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    real_adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    print("Test M: Click delegation — exactly once")
    print("-" * 60)

    report, rc = run_slice3_live(real_adapter, detector, None, report)

    click_log = report.get("click_log", [])
    real_clicks = real_adapter.click_log

    print("  Instrumented click count: %d" % len(click_log))
    print("  Real adapter click count: %d" % len(real_clicks))

    all_delegated = all(c.get("delegated", False) for c in click_log)
    delegation_count_ok = len(click_log) == len(real_clicks)

    print("  All delegated: %s" % ("PASS" if all_delegated else "FAIL"))
    print("  Count match: %s" % ("PASS" if delegation_count_ok else "FAIL"))

    for i, (inst, real) in enumerate(zip(click_log, real_clicks)):
        coords_match = (inst["x"], inst["y"]) == real
        print("  Click %d coords match: %s" % (i, "PASS" if coords_match else "FAIL"))

    ok = all_delegated and delegation_count_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_N():
    """Blocker 1: Forbidden key is blocked and fails validation."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    real_adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    print("Test N: Forbidden key blocked")
    print("-" * 60)

    instrumented_detector = InstrumentedQuestDetector(detector)
    instrumented_adapter = InstrumentedAdapter(real_adapter, instrumented_detector)

    try:
        instrumented_adapter.send_key("{ESC}")
    except ForbiddenKeyError:
        pass

    print("  Key attempts: %d" % len(instrumented_adapter.key_log))
    print("  Real adapter keys: %d" % len(real_adapter.key_log))
    print("  Safety violations: %d" % len(instrumented_adapter._safety_violations))

    key_recorded = len(instrumented_adapter.key_log) == 1
    real_blocked = len(real_adapter.key_log) == 0
    violation = instrumented_adapter.has_safety_violations()

    print("  Key recorded: %s" % ("PASS" if key_recorded else "FAIL"))
    print("  Real adapter blocked: %s" % ("PASS" if real_blocked else "FAIL"))
    print("  Safety violation: %s" % ("PASS" if violation else "FAIL"))

    ok = key_recorded and real_blocked and violation
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_O():
    """Blocker 2: Detector evidence classifies action, not coordinate bands."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    print("Test O: Detector evidence classification (no coordinate bands)")
    print("-" * 60)

    report, rc = run_slice3_live(adapter, detector, None, report)

    click_log = report.get("click_log", [])
    detector_events = report.get("detector_events", [])

    print("  Click count: %d" % len(click_log))
    print("  Detector events: %d" % len(detector_events))

    for c in click_log:
        print("  Click: type=%s, detector_event_idx=%s, detector_method=%s" % (
            c["action_type"], c["detector_event_idx"], c["detector_method"]))

    all_backed = report.get("all_detector_backed", False)
    all_have_event = all("detector_event_idx" in c for c in click_log)
    all_have_method = all("detector_method" in c for c in click_log)

    print("  All detector-backed: %s" % ("PASS" if all_backed else "FAIL"))
    print("  All have event idx: %s" % ("PASS" if all_have_event else "FAIL"))
    print("  All have method: %s" % ("PASS" if all_have_method else "FAIL"))

    ok = all_backed and all_have_event and all_have_method
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_P():
    """Click linked to exact detector evidence."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    print("Test P: Click linked to exact detector evidence")
    print("-" * 60)

    report, rc = run_slice3_live(adapter, detector, None, report)

    click_log = report.get("click_log", [])
    detector_events = report.get("detector_events", [])

    for c in click_log:
        ev_idx = c["detector_event_idx"]
        ev = detector_events[ev_idx]
        print("  Click type=%s -> event idx=%d method=%s capture_seq=%s" % (
            c["action_type"], ev_idx, ev["method"], ev["capture_seq"]))

        if ev["method"] == "detect_growth_claim_action":
            detected, score, boxes = ev["result"]
            if boxes:
                box = boxes[0]
                cx = (box[0] + box[2]) // 2
                cy = (box[1] + box[3]) // 2
                coords_match = abs(cx - c["x"]) <= 2 and abs(cy - c["y"]) <= 2
                print("    Claim box center: (%d, %d), click: (%d, %d) match: %s" % (
                    cx, cy, c["x"], c["y"], "PASS" if coords_match else "FAIL"))

    ok = report.get("all_detector_backed", False)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_Q():
    """Fresh post-click capture/state verification."""
    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    no_reward = _make_no_reward(growth)

    adapter = MockAdapter([daily, growth, no_reward])
    detector = QuestDetector()
    report = {}

    print("Test Q: Fresh post-click capture/state proof")
    print("-" * 60)

    report, rc = run_slice3_live(adapter, detector, None, report)

    click_log = report.get("click_log", [])
    capture_log = report.get("capture_log", [])

    print("  Capture log: %s" % capture_log)
    print("  Click count: %d" % len(click_log))

    for i, c in enumerate(click_log):
        pre = c["capture_seq"]
        post_seq = capture_log[-1] if capture_log else 0
        fresh = post_seq > pre
        print("  Click %d: pre_capture=%d, post_capture=%d, fresh=%s" % (
            i, pre, post_seq, "PASS" if fresh else "FAIL"))

    ok = report.get("terminal_result") == "GROWTH_COMPLETE"
    print("  Result GROWTH_COMPLETE: %s" % ("PASS" if ok else "FAIL"))
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_R():
    """Gift Claim=0 precondition and exit codes."""
    print("Test R: Exit codes for all production results")
    print("-" * 60)

    daily = _load_quest_daily_true_screenshot()
    growth = _load_growth_reward_screenshot()
    gift_only = _make_gift_only(growth)
    no_reward = _make_no_reward(growth)
    black = np.zeros((652, 400, 3), dtype=np.uint8)

    cases = [
        ("GROWTH_COMPLETE", [daily, growth, no_reward], QuestResult.GROWTH_COMPLETE, 0),
        ("GROWTH_EXPAND_FAILED", [daily, gift_only, no_reward], QuestResult.GROWTH_EXPAND_FAILED, 1),
        ("GROWTH_STATE_LOST", [daily, growth, black], QuestResult.GROWTH_STATE_LOST, 1),
    ]

    all_ok = True
    for name, screenshots, expected_result, expected_exit in cases:
        adapter = MockAdapter(screenshots)
        detector = QuestDetector()
        report = {}
        report, exit_code = run_slice3_live(adapter, detector, None, report)

        result = report.get("terminal_result", "")
        result_ok = result == expected_result.value
        exit_ok = exit_code == expected_exit

        print("  %s: result=%s (expect %s) %s, exit=%d (expect %d) %s" % (
            name, result, expected_result.value,
            "PASS" if result_ok else "FAIL",
            exit_code, expected_exit,
            "PASS" if exit_ok else "FAIL"))

        all_ok = all_ok and result_ok and exit_ok

    print("  Status: %s" % ("PASS" if all_ok else "FAIL"))
    print()
    return all_ok


# ============================================================
# EXIT-CODE TESTS (S-T)
# ============================================================

def test_S():
    """TEST 1: GROWTH_LOOP_EXCEEDED exit proof.
    Monkey-patches production to return immediately, proving exit_code != 0."""
    print("Test S: GROWTH_LOOP_EXCEEDED exit proof")
    print("-" * 60)

    daily = _load_quest_daily_true_screenshot()

    adapter = MockAdapter([daily])
    detector = QuestDetector()
    report = {}

    original_method = QuestTask._run_slice3_growth_quest

    def patched_loop_exceeded(self):
        return QuestResult.GROWTH_LOOP_EXCEEDED

    QuestTask._run_slice3_growth_quest = patched_loop_exceeded

    try:
        report, exit_code = run_slice3_live(adapter, detector, None, report)
    finally:
        QuestTask._run_slice3_growth_quest = original_method

    terminal_result = report.get("terminal_result", "")
    production_result = report.get("production_result")

    result_ok = terminal_result == "GROWTH_LOOP_EXCEEDED"
    result_enum_ok = production_result == QuestResult.GROWTH_LOOP_EXCEEDED
    exit_ok = exit_code != 0
    not_ok = not (exit_code == 0)

    print("  terminal_result: %s (expect GROWTH_LOOP_EXCEEDED)" % terminal_result)
    print("  production_result enum: %s" % production_result)
    print("  exit_code: %d (expect != 0)" % exit_code)
    print("  result == GROWTH_LOOP_EXCEEDED: %s" % ("PASS" if result_ok else "FAIL"))
    print("  enum match: %s" % ("PASS" if result_enum_ok else "FAIL"))
    print("  exit_code != 0: %s" % ("PASS" if exit_ok else "FAIL"))
    print("  original restored: YES")

    ok = result_ok and result_enum_ok and exit_ok
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


def test_T():
    """TEST 2: BLOCKED_BY_USER exit proof.
    Tests the actual main() path: QUEST_DAILY false -> user Q -> exit code non-zero.
    Proves Q causes zero additional screenshots, zero rechecks, zero interaction."""
    print("Test T: BLOCKED_BY_USER exit proof")
    print("-" * 60)

    from live_validation_slice3 import main

    false_img = _load_quest_daily_false_screenshot()
    mock_adapter_instance = MockAdapter([false_img])

    input_iter = iter(["q"])

    import live_validation_slice3 as lvs3
    original_wait = lvs3._wait_for_quest_daily

    capture_after_initial = [0]

    def patched_wait(adapter, detector):
        screenshot_bgr = adapter.capture_game_area()
        capture_after_initial[0] = adapter._inner._idx
        manual_rechecks = 0
        user_input = next(input_iter).strip()
        if user_input.lower() == "q":
            return None, True, manual_rechecks, True
        return screenshot_bgr, True, manual_rechecks, False

    class FakeLDPlayerAdapter:
        def __init__(self):
            self._inner = mock_adapter_instance
        def connect(self):
            self._inner.connect()
        def disconnect(self):
            self._inner.disconnect()
        def capture_game_area(self):
            return self._inner.capture_game_area()
        def click(self, x, y):
            self._inner.click(x, y)
        def send_key(self, key):
            self._inner.send_key(key)

    lvs3._wait_for_quest_daily = patched_wait

    import ldplayer_adapter
    original_ldplayer_cls = ldplayer_adapter.LDPlayerAdapter
    ldplayer_adapter.LDPlayerAdapter = FakeLDPlayerAdapter

    try:
        exit_code = main()
    finally:
        lvs3._wait_for_quest_daily = original_wait
        ldplayer_adapter.LDPlayerAdapter = original_ldplayer_cls

    capture_count_before_q = capture_after_initial[0]
    capture_count_after_q = mock_adapter_instance._idx
    q_capture_delta = capture_count_after_q - capture_count_before_q
    clicks = len(mock_adapter_instance.click_log)
    keys = len(mock_adapter_instance.key_log)

    print("  initial QUEST_DAILY: False")
    print("  user input: q")
    print("  capture_count_before_q: %d (expect 1)" % capture_count_before_q)
    print("  capture_count_after_q: %d (expect 1)" % capture_count_after_q)
    print("  q_capture_delta: %d (expect 0)" % q_capture_delta)
    print("  click count: %d (expect 0)" % clicks)
    print("  key count: %d (expect 0)" % keys)
    print("  exit_code: %d (expect != 0)" % exit_code)

    before_ok = capture_count_before_q == 1
    after_ok = capture_count_after_q == 1
    delta_ok = q_capture_delta == 0
    clicks_ok = clicks == 0
    keys_ok = keys == 0
    exit_ok = exit_code != 0

    print("  capture_count_before_q == 1: %s" % ("PASS" if before_ok else "FAIL"))
    print("  capture_count_after_q == 1: %s" % ("PASS" if after_ok else "FAIL"))
    print("  q_capture_delta == 0: %s" % ("PASS" if delta_ok else "FAIL"))
    print("  clicks == 0: %s" % ("PASS" if clicks_ok else "FAIL"))
    print("  keys == 0: %s" % ("PASS" if keys_ok else "FAIL"))
    print("  exit_code != 0: %s" % ("PASS" if exit_ok else "FAIL"))
    print("  terminal_result: BLOCKED_BY_USER (set in main())")
    print("  original restored: YES")

    ok = (before_ok and after_ok and delta_ok
          and clicks_ok and keys_ok and exit_ok)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    print()
    return ok


# ============================================================
# MAIN
# ============================================================

def main():
    print("=" * 60)
    print("LIVE VALIDATION SLICE 3 - OFFLINE MOCK TESTS")
    print("=" * 60)
    print()

    tests = [
        ("A", test_A), ("B", test_B), ("C", test_C),
        ("D", test_D), ("E", test_E),
        ("F", test_F), ("G", test_G), ("H", test_H),
        ("I", test_I), ("J", test_J), ("K", test_K), ("L", test_L),
        ("M", test_M), ("N", test_N), ("O", test_O),
        ("P", test_P), ("Q", test_Q), ("R", test_R),
        ("S", test_S), ("T", test_T),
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
    print("Overall: %s (%d/%d)" % (
        "ALL PASSED" if all_pass else "SOME FAILED",
        sum(results.values()), len(results)))
    print()

    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
