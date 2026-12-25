"""Phone/LDPlayer compatibility regressions for Task 8 (Read Email)."""

from unittest.mock import Mock, call

import os
import cv2
import numpy as np

import read_email_task
from read_email_task import (
    ReadEmailConfig,
    ReadEmailGameState,
    ReadEmailResult,
    ReadEmailTask,
)


class _Adapter:
    def __init__(self, screenshot=None):
        self.screenshot = screenshot
        self.clicks = []
        self.keys = []

    def capture_game_area(self):
        return self.screenshot

    def click(self, x, y):
        self.clicks.append((x, y))

    def send_key(self, key):
        self.keys.append(key)


def _bare_task(adapter, *, screenshot_dir=None):
    """Build a task without loading production pattern assets."""
    task = ReadEmailTask.__new__(ReadEmailTask)
    task.adapter = adapter
    task.config = ReadEmailConfig(
        transition_timeout=0.01,
        poll_interval=0.0,
        screenshot_dir=screenshot_dir,
    )
    task.screenshot_dir = screenshot_dir
    task.frames = {}
    task.main_city_frame = None
    task.world_map_frame = None
    task.screenshot_count = 0
    task.last_result = None
    return task


def _screen_with_badge(height):
    screen = np.zeros((height, 400, 3), dtype=np.uint8)
    x1, x2 = int(0.635 * 400), int(0.690 * 400)
    y1, y2 = int(0.900 * height), int(0.940 * height)
    screen[y1:y2, x1:x2] = (0, 0, 255)  # native BGR red
    screen[y1 + 3:y1 + 7, x1 + 8:x1 + 12] = (255, 255, 255)
    return screen


def test_capture_screenshot_keeps_phone_native_bgr_channels_intact():
    native_bgr = np.zeros((822, 400, 3), dtype=np.uint8)
    native_bgr[10, 10] = (7, 23, 241)
    adapter = _Adapter(native_bgr)
    adapter.serial = "phone-01"  # This triggered the former double channel swap.
    task = _bare_task(adapter)

    captured = task._capture_screenshot()

    assert captured is native_bgr
    assert captured[10, 10].tolist() == [7, 23, 241]
    assert task.screenshot_count == 1


def test_detect_mail_badge_on_phone_400x822_native_bgr():
    task = _bare_task(_Adapter())

    detected, score = task._detect_mail_badge(_screen_with_badge(822))

    assert detected is True
    assert score == 0.05


def test_detect_mail_badge_on_ldplayer_400x652_native_bgr():
    task = _bare_task(_Adapter())

    detected, score = task._detect_mail_badge(_screen_with_badge(652))

    assert detected is True
    assert score == 0.05


def test_click_mail_preserves_ldplayer_bottom_bar_coordinate():
    adapter = _Adapter()
    task = _bare_task(adapter)

    assert task._click_mail(np.zeros((652, 400, 3), dtype=np.uint8)) is True
    assert adapter.clicks == [(245, 625)]


def test_click_mail_adapts_phone_bottom_bar_coordinate():
    adapter = _Adapter()
    task = _bare_task(adapter)

    assert task._click_mail(np.zeros((822, 400, 3), dtype=np.uint8)) is True
    assert adapter.clicks == [(245, 795)]


def test_phone_frame_detection_uses_adapter_and_measured_threshold():
    adapter = _Adapter()
    task = _bare_task(adapter)
    dots = Mock()
    dots.detect.return_value = (True, 0.1720)
    task.frames = {"mail_dots_button": dots}
    phone = np.zeros((822, 400, 3), dtype=np.uint8)

    assert task._detect_mail_screen(phone) == (True, 0.1720)
    dots.detect.assert_called_once_with(phone, threshold=0.20, adapter=adapter)


def test_select_all_keeps_ldplayer_threshold_and_relaxes_phone_threshold():
    adapter = _Adapter()
    task = _bare_task(adapter)
    select_all = Mock()
    select_all.detect.return_value = (True, 0.1720)
    select_all.click_box.return_value = True
    task.frames = {"mail_select_all": select_all}

    ldplayer = np.zeros((652, 400, 3), dtype=np.uint8)
    phone = np.zeros((822, 400, 3), dtype=np.uint8)
    assert task._click_select_all(ldplayer) is True
    assert task._click_select_all(phone) is True

    assert select_all.detect.call_args_list == [
        call(ldplayer, threshold=0.15, adapter=adapter),
        call(phone, threshold=0.20, adapter=adapter),
    ]


def test_run_claims_reward_dismisses_popup_and_returns_to_main_city(monkeypatch):
    adapter = Mock()
    task = _bare_task(adapter)
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)

    task._capture_screenshot = Mock(return_value=screenshot)
    task._detect_game_state = Mock(side_effect=[
        ReadEmailGameState.MAIN_CITY,
        ReadEmailGameState.UNKNOWN,
        ReadEmailGameState.MAIN_CITY,
    ])
    task._detect_mail_badge = Mock(return_value=(True, 0.05))
    task._click_mail = Mock(return_value=True)
    task._wait_for_state = Mock(side_effect=[
        (True, 0.05),  # MAIL_SCREEN
        (True, 0.05),  # MAIL_SELECTION_MODE
        (True, 0.05),  # MAIL_ALL_SELECTED
        (True, 0.05),  # CONGRATULATIONS_REWARD
    ])
    task._detect_mail_screen = Mock(return_value=(True, 0.05))
    task._detect_reward_mail_available = Mock(return_value=(True, 0.05))
    task._detect_mail_selection_mode = Mock(side_effect=[
        (False, 1.0),
        (True, 0.05),
    ])
    task._detect_mail_all_selected = Mock(side_effect=[
        (False, 1.0),
        (False, 1.0),
        (True, 0.05),
    ])
    task._click_dots = Mock(return_value=True)
    task._click_select_all = Mock(return_value=True)
    task._detect_congratulations_reward = Mock(return_value=(False, 1.0))
    task._click_read_all_claim_all = Mock(return_value=True)
    monkeypatch.setattr(read_email_task.time, "sleep", Mock())

    result = task.run()

    assert result is ReadEmailResult.CONGRATULATIONS_REWARD_REACHED
    assert task.last_result is ReadEmailResult.CONGRATULATIONS_REWARD_REACHED
    adapter.click.assert_called_once_with(200, 500)
    adapter.send_key.assert_called_once_with("{ESC}")
    assert task._detect_game_state.call_args_list == [
        call(screenshot),
        call(screenshot),
        call(screenshot),
    ]


def test_mail_screen_is_found_while_a_system_broadcast_covers_its_header():
    path = os.path.join(os.path.dirname(__file__), "fixtures", "mail_under_broadcast_note10.png")
    screen = cv2.imread(path)
    task = _bare_task(_Adapter())
    task._load_frames()

    assert task._detect_mail_screen(screen)[0] is True
    assert task._detect_reward_mail_available(screen)[0]

    city = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "city_fog_edge.png"))
    assert task._detect_mail_screen(city)[0] is False
    dimmed = (screen * 0.5).astype(np.uint8)                     # a reward popup over the mail list
    assert task._detect_mail_screen(dimmed)[0] is False
