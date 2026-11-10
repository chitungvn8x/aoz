"""Unit tests for the approved Quest decision matrix (F1-F8)."""

from unittest.mock import patch

import numpy as np

from quest_task import (
    FINAL_EXIT_MAX_STEPS,
    DailyChestState,
    DailyChestTarget,
    QuestConfig,
    QuestDetector,
    QuestResult,
    QuestTask,
)


class MockAdapter:
    def __init__(self, screenshots=()):
        self.screenshots = list(screenshots)
        self.click_log = []
        self.key_log = []

    def capture_game_area(self):
        if self.screenshots:
            return self.screenshots.pop(0).copy()
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.click_log.append((x, y))

    def send_key(self, key):
        self.key_log.append(key)


def make_task(adapter=None, **kwargs):
    return QuestTask(adapter or MockAdapter(), QuestConfig(screenshot_dir=None), **kwargs)


def test_phone_farm_tab_rois_and_daily_tab_detection():
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)
    screenshot[45:75, 55:195] = 220
    screenshot[45:75, 205:345] = 40
    detector = object.__new__(QuestDetector)
    detector.frames = {}
    detector.daily_chest_crops = []

    left, right = detector._tab_rois(screenshot)
    assert left.shape == (30, 140, 3)
    assert right.shape == (30, 140, 3)
    assert detector._has_quest_dialog_header(screenshot)
    assert detector._active_tab(left, right, tab=1)
    assert detector.detect_quest_daily(screenshot) == (True, 0.05)


def test_phone_farm_growth_tab_detection():
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)
    screenshot[45:75, 55:195] = 40
    screenshot[45:75, 205:345] = 220
    detector = object.__new__(QuestDetector)
    detector.frames = {}

    detected, score = detector.detect_quest_growth(screenshot)
    assert detected
    assert score == 0.05


def test_phone_farm_daily_chest_layout_adaptation():
    detector = object.__new__(QuestDetector)
    detector.daily_chest_crops = [(30, 115, 90, 170), (80, 115, 135, 170)]
    detector.daily_chest_positions = [(57, 129), (105, 129)]

    assert detector.get_daily_chest_crops(652) == detector.daily_chest_crops
    assert detector.get_daily_chest_positions(652) == detector.daily_chest_positions
    assert detector.get_daily_chest_crops(822) == [
        (30, 125, 90, 180),
        (80, 125, 135, 180),
    ]
    assert detector.get_daily_chest_positions(822) == [(57, 139), (105, 139)]


def test_daily_chest_analysis_uses_phone_farm_coordinates():
    detector = object.__new__(QuestDetector)
    detector.daily_chest_crops = [(30, 115, 90, 170), (80, 115, 135, 170)]
    detector.daily_chest_positions = [(57, 129), (105, 129)]
    detector.detect_daily_has_reward = lambda screenshot: (True, 0.0)
    detector.detect_daily_chest_state = (
        lambda screenshot, crop: (DailyChestState.CLOSED, 0.0, 1.0)
    )

    target = detector.analyze_daily_chests(np.zeros((822, 400, 3), dtype=np.uint8))
    assert target.has_reward
    assert target.target_index == 0
    assert (target.target_x, target.target_y) == (57, 139)


def test_popup_primary_quest_frame_detection_wins():
    class PrimaryFrame:
        def detect(self, screenshot):
            return True, 0.01

    detector = object.__new__(QuestDetector)
    detector.frames = {"quest_reward_popup": PrimaryFrame()}
    screenshot = np.zeros((652, 400, 3), dtype=np.uint8)
    assert detector.detect_quest_reward_popup(screenshot) == (True, 0.01)


def test_popup_hsv_red_ribbon_fallback_at_threshold():
    detector = object.__new__(QuestDetector)
    detector.frames = {}
    screenshot = np.zeros((652, 400, 3), dtype=np.uint8)
    screenshot[220:250, 100:150] = (0, 0, 255)  # exactly 1,500 red pixels

    detected, score = detector.detect_quest_reward_popup(screenshot)
    assert detected
    assert score == 0.05


def test_popup_hsv_red_ribbon_rejects_below_threshold():
    detector = object.__new__(QuestDetector)
    detector.frames = {}
    screenshot = np.zeros((652, 400, 3), dtype=np.uint8)
    screenshot[220:249, 100:150] = (0, 0, 255)  # 1,450 red pixels
    assert detector.detect_quest_reward_popup(screenshot) == (False, 1.0)


def test_f7_legacy_false_flags_cannot_disable_daily_or_growth():
    task = make_task(enable_daily_quest=False, enable_growth_quest=False)
    events = []

    class Detector:
        def detect_mc_quest_reward(self, screenshot):
            return True, 100.0

        def detect_quest_daily(self, screenshot):
            return True, 0.01

        def detect_quest_growth(self, screenshot):
            return False, 1.0

        def analyze_daily_chests(self, screenshot):
            events.append("daily")
            return DailyChestTarget(has_reward=False)

    task.detector = Detector()
    task._capture_screenshot = lambda: np.zeros((652, 400, 3), dtype=np.uint8)
    task._detect_main_city = lambda screenshot: True
    task._detect_world_map = lambda screenshot: False
    task._open_quest = lambda: True

    def run_growth():
        events.append("growth")
        return QuestResult.GROWTH_COMPLETE

    def run_exit():
        events.append("exit")
        return QuestResult.SUCCESS_MAIN_CITY, 1

    task._run_slice3_growth_quest = run_growth
    task._run_final_exit = run_exit
    result, _ = task.run()

    assert task.enable_daily_quest is True
    assert task.enable_growth_quest is True
    assert events == ["daily", "growth", "exit"]
    assert result == QuestResult.SUCCESS_MAIN_CITY


def test_daily_reward_claim_path_is_preserved():
    adapter = MockAdapter()
    task = make_task(adapter)
    task._wait_for_popup = lambda timeout=5.0: (True, 0.01)
    task._dismiss_popup = lambda: (True, True)
    target = DailyChestTarget(
        has_reward=True, target_index=0, target_x=57, target_y=129
    )

    success, restored = task._run_slice2_daily_reward(target)
    assert (success, restored) == (True, True)
    assert adapter.click_log == [(57, 129)]


def test_growth_claim_completion_path_is_preserved():
    daily = np.full((652, 400, 3), 10, dtype=np.uint8)
    growth = np.full((652, 400, 3), 20, dtype=np.uint8)
    complete = np.full((652, 400, 3), 30, dtype=np.uint8)
    adapter = MockAdapter()
    task = make_task(adapter)
    screenshots = iter((daily, growth, complete))
    task._capture_screenshot = lambda: next(screenshots)

    class Detector:
        def detect_quest_growth(self, screenshot):
            return int(screenshot[0, 0, 0]) != 10, 0.01

        def detect_quest_daily(self, screenshot):
            return int(screenshot[0, 0, 0]) == 10, 0.01

        def detect_growth_tab_action(self, screenshot):
            return False, 1.0, None

        def detect_growth_claim_action(self, screenshot):
            return False, 1.0, []

        def detect_growth_group_has_reward(self, screenshot):
            return []

    task.detector = Detector()
    with patch("quest_task.time.sleep", return_value=None):
        result = task._run_slice3_growth_quest()

    assert result == QuestResult.GROWTH_COMPLETE
    assert adapter.click_log == [(270, 65)]


def test_safe_exit_clicks_island_and_never_sends_esc():
    drawer = np.full((652, 400, 3), 10, dtype=np.uint8)
    city = np.full((652, 400, 3), 20, dtype=np.uint8)
    adapter = MockAdapter((drawer, city))
    task = make_task(adapter)
    task._detect_main_city = lambda screenshot: int(screenshot[0, 0, 0]) == 20
    task._detect_world_map = lambda screenshot: False

    with patch("quest_task.time.sleep", return_value=None):
        result, action_count = task._run_final_exit()

    assert result == QuestResult.SUCCESS_MAIN_CITY
    assert action_count == 1
    assert adapter.click_log == [(40, 622)]
    assert adapter.key_log == []


def test_safe_exit_uses_note10_phone_farm_anchor():
    drawer = np.full((822, 400, 3), 10, dtype=np.uint8)
    city = np.full((822, 400, 3), 20, dtype=np.uint8)
    adapter = MockAdapter((drawer, city))
    task = make_task(adapter)
    task._detect_main_city = lambda screenshot: int(screenshot[0, 0, 0]) == 20
    task._detect_world_map = lambda screenshot: False

    with patch("quest_task.time.sleep", return_value=None):
        result, action_count = task._run_final_exit()

    assert result == QuestResult.SUCCESS_MAIN_CITY
    assert action_count == 1
    assert adapter.click_log == [(40, 792)]
    assert adapter.key_log == []


def test_safe_exit_does_nothing_when_already_in_main_city():
    city = np.full((652, 400, 3), 20, dtype=np.uint8)
    adapter = MockAdapter((city,))
    task = make_task(adapter)
    task._detect_main_city = lambda screenshot: True
    task._detect_world_map = lambda screenshot: False

    result, action_count = task._run_final_exit()
    assert result == QuestResult.SUCCESS_MAIN_CITY
    assert action_count == 0
    assert adapter.click_log == []
    assert adapter.key_log == []


def test_safe_exit_guard_fails_closed_without_esc():
    drawer = np.full((652, 400, 3), 10, dtype=np.uint8)
    adapter = MockAdapter([drawer] * FINAL_EXIT_MAX_STEPS)
    task = make_task(adapter)
    task._detect_main_city = lambda screenshot: False
    task._detect_world_map = lambda screenshot: False

    with patch("quest_task.time.sleep", return_value=None):
        result, action_count = task._run_final_exit()

    assert result == QuestResult.FINAL_EXIT_FAILED
    assert action_count == FINAL_EXIT_MAX_STEPS
    assert len(adapter.click_log) == FINAL_EXIT_MAX_STEPS
    assert adapter.key_log == []
