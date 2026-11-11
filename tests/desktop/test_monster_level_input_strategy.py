"""Offline verification for the fail-closed Monster level input strategy."""

from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from monster_task import MonsterConfig, MonsterGameState, MonsterResult, MonsterTask
from phone_farm_adapter import PhoneFarmAdapter
from roi_adapter import AnchorType, adapt_box_center


class MockLevelAdapter:
    """In-memory adapter: records intent and never reaches ADB or a device."""

    def __init__(self):
        self.clicks = []
        self.keyevents = []
        self.text_inputs = []
        self.long_presses = []
        self.clear_calls = 0

    def capture_game_area(self):
        return np.zeros((822, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((x, y))

    def android_keyevent(self, keycode):
        self.keyevents.append(keycode)

    def android_input_text(self, text):
        self.text_inputs.append(text)

    def android_long_press(self, x, y, duration_ms=1800):
        self.long_presses.append((x, y, duration_ms))

    def select_all_text(self, x, y, duration_ms=1800):
        self.android_long_press(x, y, duration_ms)

    def clear_field(self):
        self.clear_calls += 1
        raise AssertionError("MonsterTask must never clear the level field")

    def send_key(self, key):
        return None


def _level_screen(level=None, width=400, height=822):
    screen = np.zeros((height, width, 3), dtype=np.uint8)
    if level is not None:
        min_x = 0.30875 * width
        max_x = 0.61825 * width
        knob_x = round(min_x + (int(level) - 1) * (max_x - min_x) / 34)
        cv2.circle(screen, (knob_x, height - 49), 12, (0, 0, 210), thickness=-1)
    return screen


def _task(tmp_path, level=8):
    adapter = MockLevelAdapter()
    task = MonsterTask(
        adapter,
        MonsterConfig(configured_level=level, fleet_count=2, screenshot_dir=str(tmp_path)),
    )
    return task, adapter


def _run_set_level(task, screens, level):
    with (
        patch.object(task, "_capture_screenshot", side_effect=screens),
        patch.object(task, "_detect_state", return_value=(MonsterGameState.MONSTER_SEARCH_BASE, 0.0)),
        patch("monster_task.time.sleep"),
    ):
        return task._set_level(level)


def test_set_level_uses_dynamic_center_for_focus_and_text_position_for_selection(tmp_path):
    task, adapter = _task(tmp_path)
    frame_box = task.frames["monster_search_base"].boxes["level_input"]
    expected = adapt_box_center(frame_box, 400, 822, anchor=AnchorType.BOTTOM)

    assert _run_set_level(task, [_level_screen(), _level_screen(8)], 8) is True
    assert adapter.clicks[0] == expected
    assert adapter.long_presses == [(20, 618, 1800)]


def test_set_level_never_calls_clear_field(tmp_path):
    task, adapter = _task(tmp_path)
    assert _run_set_level(task, [_level_screen(), _level_screen(8)], 8) is True
    assert adapter.clear_calls == 0


def test_phone_long_press_maps_bottom_input_bar_to_text_before_cursor():
    adapter = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
    adapter.scale = 1.0
    adapter.norm_height = 822
    adapter.raw_width = 400
    adapter.raw_height = 1110
    adapter._run_adb_cmd = MagicMock()

    adapter.android_long_press(20, 618, 1800)

    adapter._run_adb_cmd.assert_called_once_with(
        ["shell", "input", "swipe", "35", "1005", "35", "1005", "1800"]
    )

    toolbar = np.zeros((822, 400, 3), dtype=np.uint8)
    toolbar[692:711, 12:112] = 255
    selected = toolbar.copy()
    selected[730:750, 10:30] = (255, 180, 0)
    adapter.capture_game_area = MagicMock(side_effect=[toolbar, selected])
    adapter._run_adb_cmd.reset_mock()
    with patch("phone_farm_adapter.time.sleep"):
        assert adapter.select_all_text(20, 618, 1800) is True
    assert adapter._run_adb_cmd.call_args_list[0].args[0] == [
        "shell", "input", "swipe", "35", "1005", "35", "1005", "1800"
    ]
    assert adapter._run_adb_cmd.call_args_list[1].args[0] == [
        "shell", "input", "tap", "58", "713"
    ]


@pytest.mark.parametrize("level", [1, 8, 10, 19, 30, 35])
def test_primary_level_inputs(tmp_path, level):
    task, adapter = _task(tmp_path, level)
    assert _run_set_level(task, [_level_screen(), _level_screen(level)], level) is True
    assert adapter.text_inputs == [str(level)]
    assert adapter.keyevents == [66]
    assert task.configured_level == task.current_level == task.search_level == level


def test_level_eight_auto_fill_eighteen_fails_closed(tmp_path):
    task, _ = _task(tmp_path, 8)
    task._click_level_decrease = MagicMock()
    task._click_level_increase = MagicMock()

    assert _run_set_level(task, [_level_screen(), _level_screen(18)], 8) is False
    task._click_level_decrease.assert_not_called()
    task._click_level_increase.assert_not_called()


@pytest.mark.parametrize("delta", [-2, -1, 1, 2])
def test_bounded_fallback_success_within_bound(tmp_path, delta):
    target = 8
    detected = target + delta
    direction = -1 if delta > 0 else 1
    steps = [detected + direction * index for index in range(1, abs(delta) + 1)]
    task, _ = _task(tmp_path, target)
    task._click_level_decrease = MagicMock(return_value=True)
    task._click_level_increase = MagicMock(return_value=True)
    screens = [_level_screen(), _level_screen(detected), *[_level_screen(value) for value in steps]]

    assert _run_set_level(task, screens, target) is True
    expected_clicks = abs(delta)
    if delta > 0:
        assert task._click_level_decrease.call_count == expected_clicks
        task._click_level_increase.assert_not_called()
    else:
        assert task._click_level_increase.call_count == expected_clicks
        task._click_level_decrease.assert_not_called()


@pytest.mark.parametrize("delta", [-3, 3, 10])
def test_bounded_fallback_rejects_exceeding_bound(tmp_path, delta):
    target = 8
    task, _ = _task(tmp_path, target)
    task._click_level_decrease = MagicMock()
    task._click_level_increase = MagicMock()

    assert _run_set_level(task, [_level_screen(), _level_screen(target + delta)], target) is False
    task._click_level_decrease.assert_not_called()
    task._click_level_increase.assert_not_called()


def test_unreadable_level_fails_closed(tmp_path):
    task, _ = _task(tmp_path, 8)
    task._click_level_decrease = MagicMock()
    task._click_level_increase = MagicMock()

    assert _run_set_level(task, [_level_screen(), _level_screen()], 8) is False
    task._click_level_decrease.assert_not_called()
    task._click_level_increase.assert_not_called()


def test_quality_gate_blocks_scan_on_level_mismatch(tmp_path):
    task, _ = _task(tmp_path, 8)
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._open_resource_search = MagicMock(return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE))
    task._verify_monster_search_base = MagicMock(return_value=(True, 0.0))
    task._set_level = MagicMock(return_value=True)
    task._verify_exact_search_level = MagicMock(return_value=False)
    task._scan_level = MagicMock()

    assert task.run() == MonsterResult.TRANSITION_FAILED
    task._scan_level.assert_not_called()


def test_descending_search_verifies_exact_level(tmp_path):
    task, _ = _task(tmp_path, 8)
    task.config.search_only = True
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._open_resource_search = MagicMock(return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE))
    task._verify_monster_search_base = MagicMock(return_value=(True, 0.0))
    task._set_level = MagicMock(return_value=True)
    task._verify_exact_search_level = MagicMock(return_value=True)
    task._scan_level = MagicMock(
        side_effect=[
            (MonsterGameState.MONSTER_SEARCH_BASE, 1.0),
            (MonsterGameState.MONSTER_SEARCH_BASE, 1.0),
            (MonsterGameState.MONSTER_SEARCH_FOUND, 0.0),
        ]
    )
    task._click_level_decrease = MagicMock(return_value=True)
    task._wait_for_clean_base = MagicMock(return_value=True)
    task._capture_screenshot = MagicMock(side_effect=[_level_screen(8), _level_screen(7)])
    task._detect_state = MagicMock(return_value=(MonsterGameState.MONSTER_SEARCH_BASE, 0.0))

    assert task.run() == MonsterResult.FOUND
    assert task.search_level == 7
    task._click_level_decrease.assert_called_once_with()
    task._set_level.assert_called_once_with(8)

