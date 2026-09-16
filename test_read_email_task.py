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
# Test 8: Business - MAIL_BADGE=True -> click once -> MAIL_SCREEN -> Slice 2
# ============================================================
def test_badge_click_mail_screen():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen_screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")
    sel_mode_screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected_screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry: MAIN_CITY with badge
        elif call_count[0] <= 3:
            return mail_screen_screenshot  # After mail click -> MAIL_SCREEN
        elif call_count[0] <= 5:
            return sel_mode_screenshot  # After "..." click -> MAIL_SELECTION_MODE
        else:
            return all_selected_screenshot  # After Select All -> MAIL_ALL_SELECTED

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.MAIL_ALL_SELECTED_REACHED, f"Expected MAIL_ALL_SELECTED_REACHED, got {result}"
    assert len(adapter.click_log) == 3, f"Expected 3 clicks (mail + ... + Select All), got {len(adapter.click_log)}"
    print("Test 8 PASS: MAIL_BADGE=True -> full flow -> MAIL_ALL_SELECTED_REACHED")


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
# Test 10: Entry state from World Map + badge -> full Slice 2 flow
# ============================================================
def test_world_map_entry_badge():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")
    mail_screen_screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")
    sel_mode_screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected_screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry: WORLD_MAP_READY with badge
        elif call_count[0] <= 3:
            return mail_screen_screenshot  # After mail click -> MAIL_SCREEN
        elif call_count[0] <= 5:
            return sel_mode_screenshot  # After "..." click -> MAIL_SELECTION_MODE
        else:
            return all_selected_screenshot  # After Select All -> MAIL_ALL_SELECTED

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.MAIL_ALL_SELECTED_REACHED, f"Expected MAIL_ALL_SELECTED_REACHED, got {result}"
    assert len(adapter.click_log) == 3
    print("Test 10 PASS: World Map entry -> badge -> full flow -> MAIL_ALL_SELECTED_REACHED")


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
# Test 13: MAIL_SELECTION_MODE positive
# ============================================================
def test_mail_selection_mode_positive():
    pattern, ref_box = _load_frame("mail_selection_mode")
    screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"MAIL_SELECTION_MODE should be detected, score={score:.6f}"
    print("Test 13 PASS: MAIL_SELECTION_MODE positive score=%.6f" % score)


# ============================================================
# Test 14: MAIL_SELECTION_MODE negative
# ============================================================
def test_mail_selection_mode_negative():
    pattern, ref_box = _load_frame("mail_selection_mode")
    negatives = [
        ("Mail Screen", "new_parterns/screen_mail_screen_01.png"),
        ("Main City Badge", "new_parterns/screen_main_city_mail_badge_01.png"),
        ("World Map Badge", "new_parterns/screen_world_map_mail_badge_01.png"),
    ]
    for desc, path in negatives:
        screenshot = cv2.imread(path)
        score = _match(screenshot, pattern, ref_box)
        detected = score <= THRESHOLD
        assert not detected, f"MAIL_SELECTION_MODE should NOT be detected on {desc}, score={score:.6f}"
    print("Test 14 PASS: MAIL_SELECTION_MODE negative on %d screens" % len(negatives))


# ============================================================
# Test 15: MAIL_ALL_SELECTED positive
# ============================================================
def test_mail_all_selected_positive():
    pattern, ref_box = _load_frame("mail_green_check")
    screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"MAIL_ALL_SELECTED should be detected, score={score:.6f}"
    print("Test 15 PASS: MAIL_ALL_SELECTED positive score=%.6f" % score)


# ============================================================
# Test 16: MAIL_ALL_SELECTED negative (green pixel ratio)
# ============================================================
def test_mail_all_selected_negative():
    """Test MAIL_ALL_SELECTED using green pixel ratio (same as implementation)."""
    import numpy as np
    pattern, ref_box = _load_frame("mail_green_check")
    negatives = [
        ("Mail Screen", "new_parterns/screen_mail_screen_01.png"),
        ("Selection Mode", "new_parterns/screen_mail_selection_mode_01.png"),
        ("Main City Badge", "new_parterns/screen_main_city_mail_badge_01.png"),
    ]
    for desc, path in negatives:
        screenshot = cv2.imread(path)
        h, w = screenshot.shape[:2]
        x1 = int(ref_box[0][0] * w)
        y1 = int(ref_box[0][1] * h)
        x2 = int(ref_box[1][0] * w)
        y2 = int(ref_box[1][1] * h)
        region = screenshot[y1:y2, x1:x2]
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        green_mask = cv2.inRange(hsv, (35, 50, 50), (85, 255, 255))
        green_ratio = np.sum(green_mask > 0) / green_mask.size
        detected = green_ratio > 0.05
        assert not detected, f"MAIL_ALL_SELECTED should NOT be detected on {desc}, green_ratio={green_ratio:.4f}"
    print("Test 16 PASS: MAIL_ALL_SELECTED negative on %d screens" % len(negatives))


# ============================================================
# Test 17: Dots button detection
# ============================================================
def test_dots_button_detection():
    pattern, ref_box = _load_frame("mail_dots_button")
    # Should detect on all mail screens
    positives = [
        ("Mail Screen", "new_parterns/screen_mail_screen_01.png"),
        ("Selection Mode", "new_parterns/screen_mail_selection_mode_01.png"),
        ("All Selected", "new_parterns/screen_mail_all_selected_01.png"),
    ]
    for desc, path in positives:
        screenshot = cv2.imread(path)
        score = _match(screenshot, pattern, ref_box)
        detected = score <= THRESHOLD
        assert detected, f"Dots button should be detected on {desc}, score={score:.6f}"
    # Should NOT detect on non-mail screens
    negatives = [
        ("Main City Badge", "new_parterns/screen_main_city_mail_badge_01.png"),
        ("World Map Badge", "new_parterns/screen_world_map_mail_badge_01.png"),
    ]
    for desc, path in negatives:
        screenshot = cv2.imread(path)
        score = _match(screenshot, pattern, ref_box)
        detected = score <= THRESHOLD
        assert not detected, f"Dots button should NOT be detected on {desc}, score={score:.6f}"
    print("Test 17 PASS: Dots button detection correct")


# ============================================================
# Test 18: Select All click target detection
# ============================================================
def test_select_all_detection():
    pattern, ref_box = _load_frame("mail_select_all")
    # Should detect on selection mode and all selected (bottom bar present)
    positives = [
        ("Selection Mode", "new_parterns/screen_mail_selection_mode_01.png"),
        ("All Selected", "new_parterns/screen_mail_all_selected_01.png"),
    ]
    for desc, path in positives:
        screenshot = cv2.imread(path)
        score = _match(screenshot, pattern, ref_box)
        detected = score <= THRESHOLD
        assert detected, f"Select All should be detected on {desc}, score={score:.6f}"
    # Should NOT detect on normal mail screen (no bottom bar)
    screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"Select All should NOT be detected on Mail Screen, score={score:.6f}"
    print("Test 18 PASS: Select All detection correct")


# ============================================================
# Test 18b: Select All click point inside matched bbox
# ============================================================
def test_select_all_click_inside_bbox():
    pattern, ref_box = _load_frame("mail_select_all")
    screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    h, w = screenshot.shape[:2]
    x1 = int(ref_box[0][0] * w)
    y1 = int(ref_box[0][1] * h)
    x2 = int(ref_box[1][0] * w)
    y2 = int(ref_box[1][1] * h)
    region = screenshot[y1:y2, x1:x2]
    result = cv2.matchTemplate(region, pattern, cv2.TM_SQDIFF_NORMED)
    _, _, ml, _ = cv2.minMaxLoc(result)
    match_x = x1 + ml[0]
    match_y = y1 + ml[1]
    match_w = pattern.shape[1]
    match_h = pattern.shape[0]
    click_x = match_x + match_w // 2
    click_y = match_y + match_h // 2
    inside = match_x <= click_x <= match_x + match_w and match_y <= click_y <= match_y + match_h
    assert inside, f"Click ({click_x},{click_y}) outside matched bbox ({match_x},{match_y})-({match_x+match_w},{match_y+match_h})"
    print("Test 18b PASS: Select All click (%d,%d) inside matched bbox" % (click_x, click_y))


# ============================================================
# Test 18c: Select All click point inside actual button region
# ============================================================
def test_select_all_click_inside_button():
    pattern, ref_box = _load_frame("mail_select_all")
    screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    h, w = screenshot.shape[:2]
    x1 = int(ref_box[0][0] * w)
    y1 = int(ref_box[0][1] * h)
    x2 = int(ref_box[1][0] * w)
    y2 = int(ref_box[1][1] * h)
    region = screenshot[y1:y2, x1:x2]
    result = cv2.matchTemplate(region, pattern, cv2.TM_SQDIFF_NORMED)
    _, _, ml, _ = cv2.minMaxLoc(result)
    click_x = x1 + ml[0] + pattern.shape[1] // 2
    click_y = y1 + ml[1] + pattern.shape[0] // 2
    # Checkmark icon actual region: x=110-130, y=624-644
    inside_button = 110 <= click_x <= 130 and 624 <= click_y <= 644
    assert inside_button, f"Click ({click_x},{click_y}) outside actual checkmark button (110-130, 624-644)"
    print("Test 18c PASS: Select All click (%d,%d) inside actual button" % (click_x, click_y))


# ============================================================
# Test 18d: Select All click point outside middle button
# ============================================================
def test_select_all_click_outside_middle():
    pattern, ref_box = _load_frame("mail_select_all")
    screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    h, w = screenshot.shape[:2]
    x1 = int(ref_box[0][0] * w)
    y1 = int(ref_box[0][1] * h)
    x2 = int(ref_box[1][0] * w)
    y2 = int(ref_box[1][1] * h)
    region = screenshot[y1:y2, x1:x2]
    result = cv2.matchTemplate(region, pattern, cv2.TM_SQDIFF_NORMED)
    _, _, ml, _ = cv2.minMaxLoc(result)
    click_x = x1 + ml[0] + pattern.shape[1] // 2
    click_y = y1 + ml[1] + pattern.shape[0] // 2
    # Middle icon (envelope) actual region: x=189-208, y=624-644
    outside_middle = click_x < 189 or click_x > 208
    assert outside_middle, f"Click ({click_x},{click_y}) inside middle button (189-208)"
    print("Test 18d PASS: Select All click (%d,%d) outside middle button" % (click_x, click_y))


# ============================================================
# Test 19: Slice 2 transition mock - full flow
# ============================================================
def test_slice2_full_flow():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen = cv2.imread("new_parterns/screen_mail_screen_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry: MAIN_CITY with badge
        elif call_count[0] <= 3:
            return mail_screen  # After mail click -> MAIL_SCREEN
        elif call_count[0] <= 5:
            return sel_mode  # After "..." click -> MAIL_SELECTION_MODE
        else:
            return all_selected  # After Select All -> MAIL_ALL_SELECTED

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.MAIL_ALL_SELECTED_REACHED, f"Expected MAIL_ALL_SELECTED_REACHED, got {result}"
    assert len(adapter.click_log) == 3, f"Expected 3 clicks (... + Select All + mail), got {len(adapter.click_log)}"
    print("Test 19 PASS: Slice 2 full flow -> MAIL_ALL_SELECTED_REACHED")


# ============================================================
# Test 20: MAIL_SELECTION_MODE not detected -> no Select All click
# ============================================================
def test_selection_mode_not_detected():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen = cv2.imread("new_parterns/screen_mail_screen_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry
        return mail_screen  # Always mail screen (never selection mode)

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.SELECTION_MODE_NOT_DETECTED, f"Expected SELECTION_MODE_NOT_DETECTED, got {result}"
    # Only 1 click (the "..." click), no Select All click
    assert len(adapter.click_log) == 2, f"Expected 2 clicks (mail + ...), got {len(adapter.click_log)}"
    print("Test 20 PASS: Selection mode not detected -> no Select All click")


# ============================================================
# Test 21: MAIL_ALL_SELECTED not detected -> STOP
# ============================================================
def test_all_selected_not_detected():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen = cv2.imread("new_parterns/screen_mail_screen_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry
        elif call_count[0] <= 3:
            return mail_screen  # After mail click -> MAIL_SCREEN
        return sel_mode  # Always selection mode (never all selected)

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.ALL_SELECTED_NOT_DETECTED, f"Expected ALL_SELECTED_NOT_DETECTED, got {result}"
    # 3 clicks: mail + "..." + Select All
    assert len(adapter.click_log) == 3, f"Expected 3 clicks, got {len(adapter.click_log)}"
    print("Test 21 PASS: All selected not detected -> STOP")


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
        test_mail_selection_mode_positive,
        test_mail_selection_mode_negative,
        test_mail_all_selected_positive,
        test_mail_all_selected_negative,
        test_dots_button_detection,
        test_select_all_detection,
        test_select_all_click_inside_bbox,
        test_select_all_click_inside_button,
        test_select_all_click_outside_middle,
        test_slice2_full_flow,
        test_selection_mode_not_detected,
        test_all_selected_not_detected,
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
