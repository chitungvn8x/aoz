"""
ReadEmailTask Tests - Deterministic tests for Slice 1.

Tests cover:
  - MAIL_BADGE detector: positive/negative on Main City and World Map
  - MAIL_SCREEN detector: positive and negative
  - Business behavior: NO_UNMAIL path (zero click)
  - Business behavior: MAIL_BADGE=True path (click once -> MAIL_SCREEN)
"""

import cv2
import numpy as np
import os
import sys
import pickle
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from read_email_task import (
    ReadEmailTask,
    ReadEmailConfig,
    ReadEmailResult,
    ReadEmailGameState,
)


THRESHOLD = 0.15


class MockAdapter:
    """Mock emulator adapter for testing."""

    def __init__(self):
        self.click_log = []
        self.key_log = []

    def capture_game_area(self) -> np.ndarray:
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x: int, y: int) -> None:
        self.click_log.append((x, y))

    def send_key(self, key: str) -> None:
        self.key_log.append(key)

    def focus(self) -> None:
        pass

    def get_window_rect(self) -> tuple:
        return (0, 0, 400, 652)

    def get_screenshot_size(self) -> tuple:
        return (400, 652)


def _load_frame(name):
    pattern = cv2.imread(f"patterns/ReadEmailTask/frame_{name}.png")
    with open(f"patterns/ReadEmailTask/frame_{name}.pickle", "rb") as f:
        data = pickle.load(f)
    ref_box = data["rectangles"]["ref"]
    return pattern, ref_box


def _match(screenshot, pattern, ref_box):
    h, w = screenshot.shape[:2]
    x1 = int(ref_box[0][0] * w)
    y1 = int(ref_box[0][1] * h)
    x2 = int(ref_box[1][0] * w)
    y2 = int(ref_box[1][1] * h)
    ref_region = screenshot[y1:y2, x1:x2]
    result = cv2.matchTemplate(ref_region, pattern, cv2.TM_SQDIFF_NORMED)
    return result.min()


# ============================================================
# Test 1: MAIL_BADGE positive on Main City
# ============================================================
def test_mail_badge_positive_main_city():
    pattern, ref_box = _load_frame("mail_badge")
    screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"MAIL_BADGE should be detected on Main City, score={score:.6f}"
    print(f"Test 1 PASS: MAIL_BADGE positive Main City score={score:.6f}")


# ============================================================
# Test 2: MAIL_BADGE negative on Main City
# ============================================================
def test_mail_badge_negative_main_city():
    pattern, ref_box = _load_frame("mail_badge")
    screenshot = cv2.imread("new_parterns/screen_main_city_no_mail_badge_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"MAIL_BADGE should NOT be detected on Main City (no badge), score={score:.6f}"
    print(f"Test 2 PASS: MAIL_BADGE negative Main City score={score:.6f}")


# ============================================================
# Test 3: MAIL_BADGE positive on World Map
# ============================================================
def test_mail_badge_positive_world_map():
    pattern, ref_box = _load_frame("mail_badge")
    screenshot = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"MAIL_BADGE should be detected on World Map, score={score:.6f}"
    print(f"Test 3 PASS: MAIL_BADGE positive World Map score={score:.6f}")


# ============================================================
# Test 4: MAIL_BADGE negative on World Map
# ============================================================
def test_mail_badge_negative_world_map():
    pattern, ref_box = _load_frame("mail_badge")
    screenshot = cv2.imread("new_parterns/screen_world_map_no_mail_badge_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"MAIL_BADGE should NOT be detected on World Map (no badge), score={score:.6f}"
    print(f"Test 4 PASS: MAIL_BADGE negative World Map score={score:.6f}")


# ============================================================
# Test 5: MAIL_SCREEN positive
# ============================================================
def test_mail_screen_positive():
    pattern, ref_box = _load_frame("mail_screen")
    screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"MAIL_SCREEN should be detected, score={score:.6f}"
    print(f"Test 5 PASS: MAIL_SCREEN positive score={score:.6f}")


# ============================================================
# Test 6: MAIL_SCREEN negative (other screens)
# ============================================================
def test_mail_screen_negative():
    pattern, ref_box = _load_frame("mail_screen")
    negatives = [
        ("Main City + Badge", "new_parterns/screen_main_city_mail_badge_01.png"),
        ("Main City + No Badge", "new_parterns/screen_main_city_no_mail_badge_01.png"),
        ("World Map + Badge", "new_parterns/screen_world_map_mail_badge_01.png"),
        ("World Map + No Badge", "new_parterns/screen_world_map_no_mail_badge_01.png"),
    ]
    for desc, path in negatives:
        screenshot = cv2.imread(path)
        score = _match(screenshot, pattern, ref_box)
        detected = score <= THRESHOLD
        assert not detected, f"MAIL_SCREEN should NOT be detected on {desc}, score={score:.6f}"
    print(f"Test 6 PASS: MAIL_SCREEN negative on {len(negatives)} screens")


# ============================================================
# Test 7: Business - MAIL_BADGE=False -> NO_UNREAD_MAIL, zero click
# ============================================================
def test_no_badge_no_click():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None)
    task = ReadEmailTask(adapter, config)

    screenshot = cv2.imread("new_parterns/screen_main_city_no_mail_badge_01.png")

    with patch.object(task, "_capture_screenshot", return_value=screenshot):
        result = task.run()

    assert result == ReadEmailResult.NO_UNREAD_MAIL, f"Expected NO_UNREAD_MAIL, got {result}"
    assert len(adapter.click_log) == 0, f"Expected zero clicks, got {len(adapter.click_log)}"
    print("Test 7 PASS: NO_UNREAD_MAIL with zero Mail click")


# ============================================================
# Test 8: Business - MAIL_BADGE=True -> click once -> MAIL_SCREEN
# ============================================================
def test_badge_click_mail_screen():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen_screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        return mail_screen_screenshot

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.MAIL_SCREEN_REACHED, f"Expected MAIL_SCREEN_REACHED, got {result}"
    assert len(adapter.click_log) == 1, f"Expected exactly 1 click, got {len(adapter.click_log)}"
    print("Test 8 PASS: MAIL_BADGE=True -> click once -> MAIL_SCREEN_REACHED")


# ============================================================
# Test 9: MAIL_SCREEN not detected -> MAIL_SCREEN_NOT_DETECTED
# ============================================================
def test_badge_click_no_mail_screen():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_badge_screenshot = cv2.imread("new_parterns/screen_main_city_no_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        return no_badge_screenshot

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.MAIL_SCREEN_NOT_DETECTED, f"Expected MAIL_SCREEN_NOT_DETECTED, got {result}"
    assert len(adapter.click_log) == 1, f"Expected exactly 1 click, got {len(adapter.click_log)}"
    print("Test 9 PASS: Click but MAIL_SCREEN not detected -> MAIL_SCREEN_NOT_DETECTED")


# ============================================================
# Test 10: Entry state from World Map + badge -> MAIL_SCREEN
# ============================================================
def test_world_map_entry_badge():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")
    mail_screen_screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        return mail_screen_screenshot

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.MAIL_SCREEN_REACHED, f"Expected MAIL_SCREEN_REACHED, got {result}"
    assert len(adapter.click_log) == 1
    print("Test 10 PASS: World Map entry -> badge -> click -> MAIL_SCREEN")


# ============================================================
# Test 11: Entry state from World Map + no badge -> NO_UNREAD_MAIL
# ============================================================
def test_world_map_entry_no_badge():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None)
    task = ReadEmailTask(adapter, config)

    screenshot = cv2.imread("new_parterns/screen_world_map_no_mail_badge_01.png")

    with patch.object(task, "_capture_screenshot", return_value=screenshot):
        result = task.run()

    assert result == ReadEmailResult.NO_UNREAD_MAIL, f"Expected NO_UNREAD_MAIL, got {result}"
    assert len(adapter.click_log) == 0
    print("Test 11 PASS: World Map entry -> no badge -> NO_UNREAD_MAIL")


# ============================================================
# Test 12: Live badge "2" regression (digit-independent)
# ============================================================
def test_live_badge_digit_2():
    pattern, ref_box = _load_frame("mail_badge")
    screenshot = cv2.imread("debug/read_email_live/main_city_entry.png")
    if screenshot is None:
        print("Test 12 SKIP: live diagnostic screenshot unavailable")
        return
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"MAIL_BADGE should detect live badge '2', score={score:.6f}"
    print("Test 12 PASS: Live badge '2' detected score=%.6f" % score)


# ============================================================
# Run all tests
# ============================================================
if __name__ == "__main__":
    tests = [
        test_mail_badge_positive_main_city,
        test_mail_badge_negative_main_city,
        test_mail_badge_positive_world_map,
        test_mail_badge_negative_world_map,
        test_mail_screen_positive,
        test_mail_screen_negative,
        test_no_badge_no_click,
        test_badge_click_mail_screen,
        test_badge_click_no_mail_screen,
        test_world_map_entry_badge,
        test_world_map_entry_no_badge,
        test_live_badge_digit_2,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"FAIL: {test.__name__}: {e}")
            failed += 1
        except Exception as e:
            print(f"ERROR: {test.__name__}: {e}")
            failed += 1

    print(f"\n{'='*50}")
    print(f"Results: {passed} passed, {failed} failed, {len(tests)} total")
    if failed == 0:
        print("ALL TESTS PASSED")
    else:
        print("SOME TESTS FAILED")
        sys.exit(1)
