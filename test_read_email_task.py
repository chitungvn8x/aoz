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
# Test 8: Business - MAIL_BADGE=True -> click once -> MAIL_SCREEN -> Slice 2+3
# ============================================================
def test_badge_click_mail_screen():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen_screenshot = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode_screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected_screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats_screenshot = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry: MAIN_CITY with badge
        elif call_count[0] <= 4:
            return mail_screen_screenshot  # MAIL_SCREEN poll + reward gate + Slice 2 base
        elif call_count[0] <= 6:
            return sel_mode_screenshot  # SELECTION_MODE poll + Slice 2b base
        elif call_count[0] <= 8:
            return all_selected_screenshot  # ALL_SELECTED poll + Slice 3 base
        elif call_count[0] <= 11:
            return congrats_screenshot  # Popup detection and two dismiss attempts
        else:
            return badge_screenshot  # Back at MAIN_CITY; cleanup stops

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED, f"Expected CONGRATULATIONS_REWARD_REACHED, got {result}"
    assert len(adapter.click_log) == 5, f"Expected 5 clicks including popup dismiss, got {len(adapter.click_log)}"
    assert adapter.click_log[-1] == (200, 500)
    assert adapter.key_log == ["{ESC}", "{ESC}"]
    print("Test 8 PASS: MAIL_BADGE=True -> full flow -> CONGRATULATIONS_REWARD_REACHED")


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
# Test 10: Entry state from World Map + badge -> full Slice 2+3 flow
# ============================================================
def test_world_map_entry_badge():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")
    mail_screen_screenshot = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode_screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected_screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats_screenshot = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry: WORLD_MAP_READY with badge
        elif call_count[0] <= 4:
            return mail_screen_screenshot  # MAIL_SCREEN poll + reward gate + Slice 2 base
        elif call_count[0] <= 6:
            return sel_mode_screenshot  # SELECTION_MODE poll + Slice 2b base
        elif call_count[0] <= 8:
            return all_selected_screenshot  # ALL_SELECTED poll + Slice 3 base
        elif call_count[0] <= 11:
            return congrats_screenshot  # Popup detection and two dismiss attempts
        else:
            return badge_screenshot  # Back at MAIN_CITY; cleanup stops

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED, f"Expected CONGRATULATIONS_REWARD_REACHED, got {result}"
    assert len(adapter.click_log) == 5
    assert adapter.click_log[-1] == (200, 500)
    assert adapter.key_log == ["{ESC}", "{ESC}"]
    print("Test 10 PASS: World Map entry -> badge -> full flow -> CONGRATULATIONS_REWARD_REACHED")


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
# Test 19: Slice 2+3 transition mock - full flow
# ============================================================
def test_slice2_full_flow():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry: MAIN_CITY with badge
        elif call_count[0] <= 4:
            return mail_screen  # MAIL_SCREEN poll + reward gate + Slice 2 base
        elif call_count[0] <= 6:
            return sel_mode  # SELECTION_MODE poll + Slice 2b base
        elif call_count[0] <= 8:
            return all_selected  # ALL_SELECTED poll + Slice 3 base
        elif call_count[0] <= 11:
            return congrats  # Popup detection and two dismiss attempts
        else:
            return badge_screenshot  # Back at MAIN_CITY; cleanup stops

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED, f"Expected CONGRATULATIONS_REWARD_REACHED, got {result}"
    assert len(adapter.click_log) == 5, f"Expected 5 clicks including popup dismiss, got {len(adapter.click_log)}"
    assert adapter.click_log[-1] == (200, 500)
    assert adapter.key_log == ["{ESC}", "{ESC}"]
    print("Test 19 PASS: Slice 2+3 full flow -> CONGRATULATIONS_REWARD_REACHED")


# ============================================================
# Test 20: MAIL_SELECTION_MODE not detected -> no Select All click
# ============================================================
def test_selection_mode_not_detected():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen = cv2.imread("new_parterns/screen_mail_reward_available_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry
        elif call_count[0] <= 3:
            return mail_screen  # After mail click -> MAIL_SCREEN (with reward)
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
    mail_screen = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot  # Entry
        elif call_count[0] <= 4:
            return mail_screen  # MAIL_SCREEN poll + reward gate + Slice 2 base (dots click)
        return sel_mode  # Always selection mode (never all selected)

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.ALL_SELECTED_NOT_DETECTED, f"Expected ALL_SELECTED_NOT_DETECTED, got {result}"
    # 3 clicks: mail + "..." + Select All
    assert len(adapter.click_log) == 3, f"Expected 3 clicks, got {len(adapter.click_log)}"
    print("Test 21 PASS: All selected not detected -> STOP")


# ============================================================
# Test 22: CONGRATULATIONS_REWARD positive
# ============================================================
def test_congratulations_reward_positive():
    pattern, ref_box = _load_frame("mail_congratulations_reward")
    screenshot = cv2.imread("new_parterns/screen_mail_congratulations_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"CONGRATULATIONS_REWARD should be detected, score={score:.6f}"
    print("Test 22 PASS: CONGRATULATIONS_REWARD positive score=%.6f" % score)


# ============================================================
# Test 23: CONGRATULATIONS_REWARD negative on all selected
# ============================================================
def test_congratulations_reward_negative_all_selected():
    pattern, ref_box = _load_frame("mail_congratulations_reward")
    screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"CONGRATULATIONS_REWARD should NOT be detected on all selected, score={score:.6f}"
    print("Test 23 PASS: CONGRATULATIONS_REWARD negative all selected score=%.6f" % score)


# ============================================================
# Test 24: CONGRATULATIONS_REWARD negative on selection mode
# ============================================================
def test_congratulations_reward_negative_selection_mode():
    pattern, ref_box = _load_frame("mail_congratulations_reward")
    screenshot = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"CONGRATULATIONS_REWARD should NOT be detected on selection mode, score={score:.6f}"
    print("Test 24 PASS: CONGRATULATIONS_REWARD negative selection mode score=%.6f" % score)


# ============================================================
# Test 25: CONGRATULATIONS_REWARD negative on mail screen
# ============================================================
def test_congratulations_reward_negative_mail_screen():
    pattern, ref_box = _load_frame("mail_congratulations_reward")
    screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"CONGRATULATIONS_REWARD should NOT be detected on mail screen, score={score:.6f}"
    print("Test 25 PASS: CONGRATULATIONS_REWARD negative mail screen score=%.6f" % score)


# ============================================================
# Test 26: Read All + Claim All target locate
# ============================================================
def test_read_all_claim_all_locate():
    pattern, ref_box = _load_frame("mail_read_all_claim_all")
    screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"Read All + Claim All should be detected, score={score:.6f}"
    print("Test 26 PASS: Read All + Claim All locate score=%.6f" % score)


# ============================================================
# Test 27: Read All + Claim All click inside middle button
# ============================================================
def test_read_all_claim_all_click_inside_button():
    pattern, ref_box = _load_frame("mail_read_all_claim_all")
    screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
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
    # Middle button actual region: x=189-208, y=624-644
    inside_button = 189 <= click_x <= 208 and 624 <= click_y <= 644
    assert inside_button, f"Click ({click_x},{click_y}) outside actual middle button (189-208, 624-644)"
    print("Test 27 PASS: Read All + Claim All click (%d,%d) inside button" % (click_x, click_y))


# ============================================================
# Test 28: Read All + Claim All click outside Select All
# ============================================================
def test_read_all_claim_all_click_outside_select_all():
    pattern, ref_box = _load_frame("mail_read_all_claim_all")
    screenshot = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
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
    # Select All actual region: x=112-130, y=624-644
    outside_select_all = click_x < 112 or click_x > 130
    assert outside_select_all, f"Click ({click_x},{click_y}) inside Select All button (112-130)"
    print("Test 28 PASS: Read All + Claim All click (%d,%d) outside Select All" % (click_x, click_y))


# ============================================================
# Test 29: MAIL_ALL_SELECTED=False -> no Read All + Claim All click
# ============================================================
def test_no_all_selected_no_raca_click():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    # Simulate: MAIL_SCREEN -> click "..." -> MAIL_SELECTION_MODE -> click Select All -> timeout (no MAIL_ALL_SELECTED)
    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    mail_screen = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 4:
            return mail_screen  # MAIL_SCREEN poll + reward gate + Slice 2 base (dots click)
        return sel_mode  # Never reaches MAIL_ALL_SELECTED

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.ALL_SELECTED_NOT_DETECTED, f"Expected ALL_SELECTED_NOT_DETECTED, got {result}"
    # Should have 3 clicks: mail + "..." + Select All, but NO Read All + Claim All
    assert len(adapter.click_log) == 3, f"Expected 3 clicks (no RACA), got {len(adapter.click_log)}"
    print("Test 29 PASS: MAIL_ALL_SELECTED=False -> no Read All + Claim All click")


# ============================================================
# Test 30: Slice 3 full flow
# ============================================================
def test_slice3_full_flow():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return all_selected  # Verify MAIL_ALL_SELECTED
        else:
            return congrats  # After Read All + Claim All -> CONGRATULATIONS

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        # Manually set state to skip Slice 1+2
        task.last_result = ReadEmailResult.MAIL_ALL_SELECTED_REACHED
        screenshot = all_selected
        # Verify clean base
        all_sel_ok, _ = task._detect_mail_all_selected(screenshot)
        cong_already, _ = task._detect_congratulations_reward(screenshot)
        assert all_sel_ok, "MAIL_ALL_SELECTED should be True"
        assert not cong_already, "CONGRATULATIONS_REWARD should be False before click"

        # Click Read All + Claim All
        raca_ok = task._click_read_all_claim_all(screenshot)
        assert raca_ok, "Read All + Claim All click should succeed"
        assert len(adapter.click_log) == 1, f"Expected 1 click, got {len(adapter.click_log)}"

        # Wait for CONGRATULATIONS_REWARD
        cong_detected, cong_score = task._wait_for_state(
            task._detect_congratulations_reward, config.transition_timeout
        )
        assert cong_detected, "CONGRATULATIONS_REWARD should be detected"
    print("Test 30 PASS: Slice 3 flow -> Read All + Claim All -> CONGRATULATIONS_REWARD")


# ============================================================
# Test 31: Congratulations not detected -> STOP (no retry)
# ============================================================
def test_congratulations_not_detected_no_retry():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        return all_selected  # Always all selected, never congratulations

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        # Manually execute Slice 3
        screenshot = all_selected
        raca_ok = task._click_read_all_claim_all(screenshot)
        assert raca_ok, "Read All + Claim All click should succeed"

        cong_detected, _ = task._wait_for_state(
            task._detect_congratulations_reward, config.transition_timeout
        )
        assert not cong_detected, "CONGRATULATIONS_REWARD should NOT be detected"

    # Read All + Claim All click count should be exactly 1 (no retry)
    assert len(adapter.click_log) == 1, f"Expected 1 click (no retry), got {len(adapter.click_log)}"
    print("Test 31 PASS: Congratulations not detected -> STOP, no retry")


# ============================================================
# Test 32: No ESC action in Slice 3
# ============================================================
def test_no_esc_in_slice3():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return all_selected
        return congrats

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        screenshot = all_selected
        raca_ok = task._click_read_all_claim_all(screenshot)
        cong_detected, _ = task._wait_for_state(
            task._detect_congratulations_reward, config.transition_timeout
        )

    # No ESC key should have been sent
    assert len(adapter.key_log) == 0, f"Expected 0 key presses, got {len(adapter.key_log)}: {adapter.key_log}"
    print("Test 32 PASS: No ESC action in Slice 3")


# ============================================================
# Test 33: REWARD_MAIL_AVAILABLE positive
# ============================================================
def test_reward_mail_available_positive():
    pattern, ref_box = _load_frame("mail_reward_gift")
    screenshot = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert detected, f"REWARD_MAIL_AVAILABLE should be detected, score={score:.6f}"
    print("Test 33 PASS: REWARD_MAIL_AVAILABLE positive score=%.6f" % score)


# ============================================================
# Test 34: REWARD_MAIL_AVAILABLE negative (no reward)
# ============================================================
def test_reward_mail_available_negative_no_reward():
    pattern, ref_box = _load_frame("mail_reward_gift")
    screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"REWARD_MAIL_AVAILABLE should NOT be detected on no-reward, score={score:.6f}"
    print("Test 34 PASS: REWARD_MAIL_AVAILABLE negative no-reward score=%.6f" % score)


# ============================================================
# Test 35: REWARD_MAIL_AVAILABLE negative (mail screen)
# ============================================================
def test_reward_mail_available_negative_mail_screen():
    pattern, ref_box = _load_frame("mail_reward_gift")
    screenshot = cv2.imread("new_parterns/screen_mail_screen_01.png")
    score = _match(screenshot, pattern, ref_box)
    detected = score <= THRESHOLD
    assert not detected, f"REWARD_MAIL_AVAILABLE should NOT be detected on mail screen, score={score:.6f}"
    print("Test 35 PASS: REWARD_MAIL_AVAILABLE negative mail screen score=%.6f" % score)


# ============================================================
# Test 36: No reward -> dots click count = 0
# ============================================================
def test_no_reward_no_dots_click():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_reward_screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    world_map = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 3:
            return no_reward_screenshot
        else:
            return world_map

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.NO_REWARD_MAIL, f"Expected NO_REWARD_MAIL, got {result}"
    # Only 1 click (Mail), no dots click
    dots_clicks = sum(1 for x in adapter.click_log if x != adapter.click_log[0])
    assert len(adapter.click_log) == 1, f"Expected 1 click (Mail only), got {len(adapter.click_log)}"
    print("Test 36 PASS: No reward -> dots click count = 0")


# ============================================================
# Test 37: No reward -> Select All click count = 0
# ============================================================
def test_no_reward_no_select_all_click():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_reward_screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    world_map = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 3:
            return no_reward_screenshot
        else:
            return world_map

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.NO_REWARD_MAIL, f"Expected NO_REWARD_MAIL, got {result}"
    assert len(adapter.click_log) == 1, f"Expected 1 click (Mail only), got {len(adapter.click_log)}"
    print("Test 37 PASS: No reward -> Select All click count = 0")


# ============================================================
# Test 38: No reward -> Read All + Claim All click count = 0
# ============================================================
def test_no_reward_no_raca_click():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_reward_screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    world_map = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 3:
            return no_reward_screenshot
        else:
            return world_map

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.NO_REWARD_MAIL, f"Expected NO_REWARD_MAIL, got {result}"
    assert len(adapter.click_log) == 1, f"Expected 1 click (Mail only), got {len(adapter.click_log)}"
    print("Test 38 PASS: No reward -> RACA click count = 0")


# ============================================================
# Test 39: No reward -> ESC count = exactly 1
# ============================================================
def test_no_reward_esc_once():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_reward_screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    world_map = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 3:
            return no_reward_screenshot
        else:
            return world_map

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.NO_REWARD_MAIL, f"Expected NO_REWARD_MAIL, got {result}"
    assert len(adapter.key_log) == 1, f"Expected 1 ESC, got {len(adapter.key_log)}"
    assert adapter.key_log[0] == "{ESC}", f"Expected ESC, got {adapter.key_log[0]}"
    print("Test 39 PASS: No reward -> ESC count = 1")


# ============================================================
# Test 40: No reward -> neutral exit (MAIN_CITY)
# ============================================================
def test_no_reward_neutral_exit_main_city():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_reward_screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    main_city = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 3:
            return no_reward_screenshot
        else:
            return main_city

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.NO_REWARD_MAIL, f"Expected NO_REWARD_MAIL, got {result}"
    print("Test 40 PASS: No reward -> neutral exit MAIN_CITY -> NO_REWARD_MAIL")


# ============================================================
# Test 41: No reward -> neutral exit (WORLD_MAP_READY)
# ============================================================
def test_no_reward_neutral_exit_world_map():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0, poll_interval=0.2)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    no_reward_screenshot = cv2.imread("new_parterns/screen_mail_no_reward_01.png")
    world_map = cv2.imread("new_parterns/screen_world_map_mail_badge_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 3:
            return no_reward_screenshot
        else:
            return world_map

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.NO_REWARD_MAIL, f"Expected NO_REWARD_MAIL, got {result}"
    print("Test 41 PASS: No reward -> neutral exit WORLD_MAP_READY -> NO_REWARD_MAIL")


# ============================================================
# Test 42: REWARD_MAIL_AVAILABLE=True -> dots path allowed
# ============================================================
def test_reward_available_dots_path_allowed():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    reward_screenshot = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 4:
            return reward_screenshot
        elif call_count[0] <= 6:
            return sel_mode
        elif call_count[0] <= 8:
            return all_selected
        elif call_count[0] <= 11:
            return congrats  # Popup detection and two dismiss attempts
        else:
            return badge_screenshot  # Back at MAIN_CITY; cleanup stops

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED, f"Expected CONGRATULATIONS_REWARD_REACHED, got {result}"
    # Should have 4 clicks: Mail + dots + Select All + RACA
    assert len(adapter.click_log) == 5, f"Expected 5 clicks including popup dismiss, got {len(adapter.click_log)}"
    assert adapter.click_log[-1] == (200, 500)
    assert adapter.key_log == ["{ESC}", "{ESC}"]
    print("Test 42 PASS: REWARD_MAIL_AVAILABLE=True -> dots path allowed")


# ============================================================
# Test 43: Slice 2 flow with reward gate regression
# ============================================================
def test_slice2_with_reward_gate_regression():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=2.0)
    task = ReadEmailTask(adapter, config)

    badge_screenshot = cv2.imread("new_parterns/screen_main_city_mail_badge_01.png")
    reward_screenshot = cv2.imread("new_parterns/screen_mail_reward_available_01.png")
    sel_mode = cv2.imread("new_parterns/screen_mail_selection_mode_01.png")
    all_selected = cv2.imread("new_parterns/screen_mail_all_selected_01.png")
    congrats = cv2.imread("new_parterns/screen_mail_congratulations_01.png")

    call_count = [0]

    def mock_capture():
        call_count[0] += 1
        if call_count[0] <= 1:
            return badge_screenshot
        elif call_count[0] <= 4:
            return reward_screenshot
        elif call_count[0] <= 6:
            return sel_mode
        elif call_count[0] <= 8:
            return all_selected
        elif call_count[0] <= 11:
            return congrats  # Popup detection and two dismiss attempts
        else:
            return badge_screenshot  # Back at MAIN_CITY; cleanup stops

    with patch.object(task, "_capture_screenshot", side_effect=mock_capture):
        result = task.run()

    assert result == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED, f"Expected CONGRATULATIONS_REWARD_REACHED, got {result}"
    print("Test 43 PASS: Slice 2+3 with reward gate regression")


# ============================================================
# Test 44: NO_UNREAD_MAIL still zero Mail click (regression)
# ============================================================
def test_no_unread_mail_zero_click_regression():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    no_badge_screenshot = cv2.imread("new_parterns/screen_main_city_no_mail_badge_01.png")

    with patch.object(task, "_capture_screenshot", side_effect=lambda: no_badge_screenshot):
        result = task.run()

    assert result == ReadEmailResult.NO_UNREAD_MAIL, f"Expected NO_UNREAD_MAIL, got {result}"
    assert len(adapter.click_log) == 0, f"Expected 0 clicks, got {len(adapter.click_log)}"
    print("Test 44 PASS: NO_UNREAD_MAIL regression -> zero Mail click")


# ============================================================
# Test 45: Resolver MAIL_SCREEN=True overrides both neutral
# ============================================================
def test_resolver_mail_screen_overrides_both():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    # Mock all detectors to return True
    task.frames["mail_screen"].detect = lambda s, *args, **kwargs: (True, 0.0)
    task.main_city_frame.detect = lambda s, *args, **kwargs: (True, 0.0)
    task.world_map_frame.detect = lambda s, *args, **kwargs: (True, 0.0)

    fake = np.zeros((652, 400, 3), dtype=np.uint8)
    result = task._detect_game_state(fake)
    assert result == ReadEmailGameState.MAIL_SCREEN, f"Expected MAIL_SCREEN, got {result}"
    print("Test 45 PASS: MAIL_SCREEN=True overrides both neutral detectors")


# ============================================================
# Test 46: Resolver MAIN_CITY=True, WORLD_MAP_READY=True -> MAIN_CITY
# ============================================================
def test_resolver_main_city_wins_over_world_map():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    # MAIL_SCREEN=False, both neutral True
    task.frames["mail_screen"].detect = lambda s, *args, **kwargs: (False, 1.0)
    task.main_city_frame.detect = lambda s, *args, **kwargs: (True, 0.0)
    task.world_map_frame.detect = lambda s, *args, **kwargs: (True, 0.0)

    fake = np.zeros((652, 400, 3), dtype=np.uint8)
    result = task._detect_game_state(fake)
    assert result == ReadEmailGameState.MAIN_CITY, f"Expected MAIN_CITY, got {result}"
    print("Test 46 PASS: MAIN_CITY wins when both MAIN_CITY and WORLD_MAP_READY True")


# ============================================================
# Test 47: Resolver WORLD_MAP_READY only
# ============================================================
def test_resolver_world_map_only():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    task.frames["mail_screen"].detect = lambda s, *args, **kwargs: (False, 1.0)
    task.main_city_frame.detect = lambda s, *args, **kwargs: (False, 1.0)
    task.world_map_frame.detect = lambda s, *args, **kwargs: (True, 0.0)

    fake = np.zeros((652, 400, 3), dtype=np.uint8)
    result = task._detect_game_state(fake)
    assert result == ReadEmailGameState.WORLD_MAP_READY, f"Expected WORLD_MAP_READY, got {result}"
    print("Test 47 PASS: WORLD_MAP_READY returned when only WORLD_MAP_READY True")


# ============================================================
# Test 48: Resolver all False -> UNKNOWN
# ============================================================
def test_resolver_all_false_unknown():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    task.frames["mail_screen"].detect = lambda s, *args, **kwargs: (False, 1.0)
    task.main_city_frame.detect = lambda s, *args, **kwargs: (False, 1.0)
    task.world_map_frame.detect = lambda s, *args, **kwargs: (False, 1.0)

    fake = np.zeros((652, 400, 3), dtype=np.uint8)
    result = task._detect_game_state(fake)
    assert result == ReadEmailGameState.UNKNOWN, f"Expected UNKNOWN, got {result}"
    print("Test 48 PASS: UNKNOWN when all detectors False")


# ============================================================
# Test 49: Offline diagnostic_main_transition_01_entry -> MAIN_CITY
# ============================================================
def test_resolver_diag_main_entry():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    screenshot = cv2.imread("diagnostic_main_transition_01_entry.png")
    assert screenshot is not None, "diagnostic_main_transition_01_entry.png not found"
    result = task._detect_game_state(screenshot)
    assert result == ReadEmailGameState.MAIN_CITY, f"Expected MAIN_CITY, got {result}"
    print("Test 49 PASS: diagnostic_main_transition_01_entry -> MAIN_CITY")


# ============================================================
# Test 50: Offline diagnostic_main_transition_03_exit -> MAIN_CITY
# ============================================================
def test_resolver_diag_main_exit():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    screenshot = cv2.imread("diagnostic_main_transition_03_exit.png")
    assert screenshot is not None, "diagnostic_main_transition_03_exit.png not found"
    result = task._detect_game_state(screenshot)
    assert result == ReadEmailGameState.MAIN_CITY, f"Expected MAIN_CITY, got {result}"
    print("Test 50 PASS: diagnostic_main_transition_03_exit -> MAIN_CITY")


# ============================================================
# Test 51: Offline diagnostic_state_transition_01_entry -> WORLD_MAP_READY
# ============================================================
def test_resolver_diag_world_entry():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    screenshot = cv2.imread("diagnostic_state_transition_01_entry.png")
    assert screenshot is not None, "diagnostic_state_transition_01_entry.png not found"
    result = task._detect_game_state(screenshot)
    assert result == ReadEmailGameState.WORLD_MAP_READY, f"Expected WORLD_MAP_READY, got {result}"
    print("Test 51 PASS: diagnostic_state_transition_01_entry -> WORLD_MAP_READY")


# ============================================================
# Test 52: Offline diagnostic_state_transition_03_exit -> WORLD_MAP_READY
# ============================================================
def test_resolver_diag_world_exit():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)

    screenshot = cv2.imread("diagnostic_state_transition_03_exit.png")
    assert screenshot is not None, "diagnostic_state_transition_03_exit.png not found"
    result = task._detect_game_state(screenshot)
    assert result == ReadEmailGameState.WORLD_MAP_READY, f"Expected WORLD_MAP_READY, got {result}"
    print("Test 52 PASS: diagnostic_state_transition_03_exit -> WORLD_MAP_READY")


# ============================================================
# Tests 53-55: S10+ 400x844 HSV Mail Badge Threshold & Guards
# ============================================================
_S10_PRE_LIVE_PATH = (
    r"C:\Users\chitu\.gemini\antigravity\brain\e25e308b-beee-4cd9-963c-6c2198beaf06\s10_read_email_pre_live.png"
)


def _load_or_synth_s10_badge_image() -> np.ndarray:
    if os.path.exists(_S10_PRE_LIVE_PATH):
        img = cv2.imread(_S10_PRE_LIVE_PATH)
        if img is not None and img.shape[:2] == (844, 400):
            return img
    # Fallback synthetic 400x844 BGR image with red badge + white "..." in Mail ROI
    img = np.zeros((844, 400, 3), dtype=np.uint8)
    x1, x2 = int(0.635 * 400), int(0.690 * 400)
    y1, y2 = int(0.900 * 844), int(0.940 * 844)
    img[y1:y2, x1:x2] = (30, 30, 220)  # BGR red
    img[y1 + 8 : y1 + 11, x1 + 5 : x1 + 13] = (255, 255, 255)  # white "..."
    return img


def test_s10_mail_badge_positive_400x844():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)
    task.frames = {}

    screenshot = _load_or_synth_s10_badge_image()
    detected, score = task._detect_mail_badge(screenshot)
    assert detected is True, f"Expected True on S10+ 400x844 badge image, got ({detected}, {score})"
    assert score == 0.05


def test_s10_mail_badge_negative_masked_400x844():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)
    task.frames = {}

    screenshot = _load_or_synth_s10_badge_image().copy()
    h, w = screenshot.shape[:2]
    x1, x2 = int(0.635 * w), int(0.690 * w)
    y1, y2 = int(0.900 * h), int(0.940 * h)
    screenshot[y1:y2, x1:x2] = (40, 40, 40)

    detected, score = task._detect_mail_badge(screenshot)
    assert detected is False, f"Expected False when S10+ badge ROI is masked, got ({detected}, {score})"


def test_s10_mail_badge_false_positive_guards_400x844():
    adapter = MockAdapter()
    config = ReadEmailConfig(screenshot_dir=None, transition_timeout=1.0)
    task = ReadEmailTask(adapter, config)
    task.frames = {}

    h, w = 844, 400
    x1, x2 = int(0.635 * w), int(0.690 * w)
    y1, y2 = int(0.900 * h), int(0.940 * h)

    # (1) Red-only without white digits inside ROI -> False
    red_only = np.zeros((h, w, 3), dtype=np.uint8)
    red_only[y1:y2, x1:x2] = (20, 20, 220)
    assert task._detect_mail_badge(red_only)[0] is False

    # (2) White-only without red circle inside ROI -> False
    white_only = np.zeros((h, w, 3), dtype=np.uint8)
    white_only[y1:y2, x1:x2] = (255, 255, 255)
    assert task._detect_mail_badge(white_only)[0] is False

    # (3) Below pixel-count threshold (5 red, 2 white) -> False
    below_thresh = np.zeros((h, w, 3), dtype=np.uint8)
    below_thresh[y1 : y1 + 5, x1 : x1 + 1] = (20, 20, 220)
    below_thresh[y1 + 6 : y1 + 8, x1 : x1 + 1] = (255, 255, 255)
    assert task._detect_mail_badge(below_thresh)[0] is False

    # (4) Red + white outside Mail icon ROI -> False
    outside_roi = np.zeros((h, w, 3), dtype=np.uint8)
    outside_roi[10:50, 10:50] = (20, 20, 220)
    outside_roi[20:30, 20:30] = (255, 255, 255)
    assert task._detect_mail_badge(outside_roi)[0] is False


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
        test_congratulations_reward_positive,
        test_congratulations_reward_negative_all_selected,
        test_congratulations_reward_negative_selection_mode,
        test_congratulations_reward_negative_mail_screen,
        test_read_all_claim_all_locate,
        test_read_all_claim_all_click_inside_button,
        test_read_all_claim_all_click_outside_select_all,
        test_no_all_selected_no_raca_click,
        test_slice3_full_flow,
        test_congratulations_not_detected_no_retry,
        test_no_esc_in_slice3,
        test_reward_mail_available_positive,
        test_reward_mail_available_negative_no_reward,
        test_reward_mail_available_negative_mail_screen,
        test_no_reward_no_dots_click,
        test_no_reward_no_select_all_click,
        test_no_reward_no_raca_click,
        test_no_reward_esc_once,
        test_no_reward_neutral_exit_main_city,
        test_no_reward_neutral_exit_world_map,
        test_reward_available_dots_path_allowed,
        test_slice2_with_reward_gate_regression,
        test_no_unread_mail_zero_click_regression,
        test_resolver_mail_screen_overrides_both,
        test_resolver_main_city_wins_over_world_map,
        test_resolver_world_map_only,
        test_resolver_all_false_unknown,
        test_resolver_diag_main_entry,
        test_resolver_diag_main_exit,
        test_resolver_diag_world_entry,
        test_resolver_diag_world_exit,
        test_s10_mail_badge_positive_400x844,
        test_s10_mail_badge_negative_masked_400x844,
        test_s10_mail_badge_false_positive_guards_400x844,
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
