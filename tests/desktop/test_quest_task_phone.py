"""Phone/LDPlayer regressions for Task 9 (Quest)."""

from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import cv2
import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quest_task import DailyChestTarget, QuestConfig, QuestDetector, QuestResult, QuestTask


class _Adapter:
    def __init__(self, height=822):
        self.image = np.zeros((height, 400, 3), dtype=np.uint8)
        self.clicks = []
        self.keys = []

    def capture_game_area(self):
        return self.image.copy()

    def click(self, x, y):
        self.clicks.append((x, y))

    def send_key(self, key):
        self.keys.append(key)


def _detector_without_templates():
    detector = QuestDetector()
    detector.frames = {}
    return detector


def _tab_frame(height, active):
    image = np.zeros((height, 400, 3), dtype=np.uint8)
    y1, y2 = (55, 95) if height > 700 else (45, 85)
    image[y1:y2, 55:195] = 190 if active == "daily" else 45
    image[y1:y2, 205:345] = 190 if active == "growth" else 45
    return image


def test_import_does_not_load_legacy_navigator_or_missing_screenshot():
    command = (
        "import sys; import quest_task; "
        "assert 'aooutils.Navigator' not in sys.modules; "
        "assert not hasattr(quest_task, 'Frame')"
    )
    completed = subprocess.run(
        [sys.executable, "-c", command],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize(
    ("height", "expected_box", "expected_center"),
    [
        (652, (90, 594, 140, 650), (115, 622)),
        (822, (90, 749, 140, 819), (115, 784)),
        (844, (90, 769, 140, 841), (115, 805)),
    ],
)
def test_detect_quest_button_uses_bottom_anchored_box(height, expected_box, expected_center):
    detector = _detector_without_templates()
    image = np.zeros((height, 400, 3), dtype=np.uint8)

    with patch("quest_task.os.path.exists", return_value=False):
        detected, score, box = detector.detect_quest_button(image)

    assert detected is True
    assert score == pytest.approx(0.05)
    assert box == expected_box
    assert ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2) == expected_center


@pytest.mark.parametrize("height", [652, 822, 844])
def test_detect_daily_tab_state_at_both_normalized_heights(height):
    detector = _detector_without_templates()
    daily = _tab_frame(height, "daily")
    growth = _tab_frame(height, "growth")

    assert detector.detect_quest_daily(daily)[0] is True
    assert detector.detect_quest_daily(growth)[0] is False


@pytest.mark.parametrize("height", [652, 822, 844])
def test_detect_growth_tab_state_at_both_normalized_heights(height):
    detector = _detector_without_templates()
    daily = _tab_frame(height, "daily")
    growth = _tab_frame(height, "growth")

    with patch("quest_task.os.path.exists", return_value=False):
        assert detector.detect_quest_growth(growth)[0] is True
        assert detector.detect_quest_growth(daily)[0] is False


@pytest.mark.parametrize("active", ["daily", "growth"])
def test_tab_brightness_does_not_detect_quest_on_bright_main_city_header(active):
    detector = _detector_without_templates()
    main_city = _tab_frame(822, active)
    main_city[0:45, 100:300] = 100

    with patch("quest_task.os.path.exists", return_value=False):
        assert detector.detect_quest_daily(main_city) == (False, 1.0)
        assert detector.detect_quest_growth(main_city) == (False, 1.0)


def test_phone_daily_chests_are_top_anchored_not_vertically_stretched():
    detector = _detector_without_templates()

    assert detector.get_daily_chest_positions(822)[0] == (57, 139)
    assert detector.get_daily_chest_crops(822)[0] == (30, 125, 90, 180)


def test_vietnamese_growth_claim_boxes_are_normalized_click_targets():
    fixture = cv2.imread(str(ROOT / "new_parterns" / "screen_quest_growth_reward_claim_01.png"))
    assert fixture is not None
    phone_frame = np.zeros((822, 400, 3), dtype=np.uint8)
    phone_frame[: fixture.shape[0]] = fixture

    detected, score, boxes = QuestDetector().detect_growth_claim_action(phone_frame)

    assert detected is True
    assert score <= 0.15
    assert boxes
    x1, y1, x2, y2 = boxes[0]
    center = (int((x1 + x2) // 2), int((y1 + y2) // 2))
    assert 260 <= center[0] < 400
    assert 120 <= center[1] < 760


def test_main_city_gather_frame_receives_phone_adapter():
    adapter = _Adapter()
    task = QuestTask(adapter, QuestConfig(screenshot_dir=str(ROOT / "debug")))

    class _Frame:
        def __init__(self):
            self.adapter = None

        def detect(self, screenshot, threshold=0.15, adapter=None):
            self.adapter = adapter
            return True, 0.01

    frame = _Frame()
    task._main_city_frame = frame
    with patch("entry_recovery.EntryRecovery.detect_state", side_effect=RuntimeError):
        assert task._detect_main_city(adapter.image) is True
    assert frame.adapter is adapter


def test_mock_quest_run_finishes_in_main_city():
    adapter = _Adapter()
    task = QuestTask(adapter, QuestConfig(screenshot_dir=str(ROOT / "debug")))

    with (
        patch("quest_task.cv2.imwrite", return_value=True),
        patch.object(task, "_detect_main_city", return_value=True),
        patch.object(task, "_detect_world_map", return_value=False),
        patch.object(task, "_open_quest", return_value=True),
        patch.object(task.detector, "detect_mc_quest_reward", return_value=(True, 50.0)),
        patch.object(task.detector, "detect_quest_daily", return_value=(True, 0.01)),
        patch.object(task.detector, "detect_quest_growth", return_value=(False, 1.0)),
        patch.object(
            task.detector,
            "analyze_daily_chests",
            return_value=DailyChestTarget(has_reward=False),
        ),
        patch.object(task, "_run_slice3_growth_quest", return_value=QuestResult.GROWTH_COMPLETE),
        patch.object(task, "_run_final_exit", return_value=(QuestResult.SUCCESS_MAIN_CITY, 1)),
    ):
        result, target = task.run()

    assert result is QuestResult.SUCCESS_MAIN_CITY
    assert target is not None
    assert target.has_reward is False


def test_final_exit_clicks_safe_island_then_reaches_main_city():
    adapter = _Adapter()
    task = QuestTask(adapter, QuestConfig(screenshot_dir=str(ROOT / "debug")))

    with (
        patch.object(task, "_capture_screenshot", return_value=adapter.image),
        patch.object(task, "_detect_main_city", side_effect=[False, True]),
        patch.object(task, "_detect_world_map", return_value=False),
        patch("quest_task.time.sleep"),
    ):
        result, action_count = task._run_final_exit()

    assert result is QuestResult.SUCCESS_MAIN_CITY
    assert action_count == 1
    assert adapter.clicks == [(27, 23)]
    assert adapter.keys == []


@pytest.mark.parametrize(("height", "top", "expected"), [(822, 0, (115, 784)), (844, 39, (115, 807))])
def test_open_quest_taps_the_button_and_knows_the_dialog(height, top, expected):
    # S10+ hides the camera cutout behind a 39 px black bar, so the whole
    # dialog sits lower than on the 822-high phones.
    adapter = _Adapter(height)
    task = QuestTask(adapter, QuestConfig())
    task.detector.frames = {}
    click = adapter.click

    def open_dialog(x, y):
        click(x, y)
        adapter.image[top + 45:top + 75, 55:195] = 190
        adapter.image[top + 45:top + 75, 205:345] = 45

    adapter.click = open_dialog
    with patch.object(task, "_detect_main_city", return_value=True) as city, \
         patch.object(task, "_detect_world_map", return_value=False), \
         patch.object(task.detector, "detect_mc_quest_reward", return_value=(True, 123)), \
         patch("quest_task.time.sleep"):
        assert task._open_quest() is True
    assert adapter.clicks == [expected]
    assert city.call_args[0][0].shape[0] == height
