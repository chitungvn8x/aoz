"""
Test Monster Task Console to Dashboard Parity and Integration.
"""
import numpy as np
import cv2
import pytest
from unittest.mock import MagicMock, patch

from monster_task import MonsterTask, MonsterConfig, MonsterResult, MonsterGameState, MonsterLoopResult
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.runtime.quality_gate_evaluator import (
    QualityGateEvaluator,
    QualityGateVerdict,
    QualityGateStage,
)
from roi_adapter import AnchorType, adapt_box_center


class MockPhoneAdapter:
    def __init__(self, width=540, height=822):
        self.width = width
        self.height = height
        self.clicks = []
        self.keyevents = []
        self.text_inputs = []
        self.long_presses = []

    def capture_game_area(self):
        return np.zeros((self.height, self.width, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((x, y))

    def android_keyevent(self, keycode):
        self.keyevents.append(keycode)

    def android_input_text(self, text):
        self.text_inputs.append(text)

    def android_long_press(self, norm_x, norm_y, duration_ms=1800):
        self.long_presses.append((norm_x, norm_y, duration_ms))

    def send_key(self, key):
        pass


def test_monster_set_level_bottom_anchor_coords_phone():
    dev = MockPhoneAdapter(540, 822)
    cfg = MonsterConfig(configured_level=8, fleet_count=2, max_dispatches=2)
    task = MonsterTask(dev, cfg)

    box = task.frames["monster_search_base"].boxes["level_input"]
    expected_cx, expected_cy = adapt_box_center(
        box,
        540,
        822,
        anchor=AnchorType.BOTTOM,
    )
    assert (expected_cx, expected_cy) == (242, 751)

    with patch("time.sleep"):
        task._set_level(8)

    assert (expected_cx, expected_cy) in dev.clicks
    # Selection presses on the numeric text before the cursor in the bottom input bar.
    assert (20, 618, 1800) in dev.long_presses
    assert 67 not in dev.keyevents
    assert "8" in dev.text_inputs
    assert 66 in dev.keyevents
    assert task.configured_level == 8
    assert task.search_level == 8


def test_monster_level_slider_visual_verification():
    screen = np.zeros((822, 400, 3), dtype=np.uint8)
    # Validated level-8 knob center on the Phone 02 normalized screenshot.
    cv2.circle(screen, (149, 773), 12, (0, 0, 210), thickness=-1)

    assert MonsterTask._detect_level_from_slider(screen) == 8


def test_adapter_propagation_and_multi_dispatch_loop():
    dev = MockPhoneAdapter(540, 822)
    adapter = UnifiedTaskAdapter("monster_task", dev)

    mock_task = MagicMock()
    mock_loop_result = MonsterLoopResult(
        total_dispatches=2,
        terminal_reason=MonsterResult.SUCCESS,
    )
    mock_task.run_loop.return_value = mock_loop_result
    mock_task.configured_level = 8
    mock_task.search_level = 8
    mock_task.found_level = 8
    mock_task.attacked_level = 8

    with patch("monster_task.MonsterTask", return_value=mock_task) as mock_cls:
        res = adapter._run_monster_task(
            {
                "level": 8,
                "max_dispatches": 2,
                "fleet_count": 2,
                "use_preset": True,
                "override_preset": True,
                "continuous_mode": False,
            },
        )

        assert mock_cls.call_count == 1
        created_cfg = mock_cls.call_args[0][1]
        assert created_cfg.configured_level == 8
        assert created_cfg.max_dispatches == 2
        assert created_cfg.fleet_count == 2
        assert created_cfg.use_preset is True
        assert created_cfg.override_preset is True

        mock_task.run_loop.assert_called_once_with(max_dispatches=2)
        assert res.success is True
        assert res.telemetry["dispatched_fleets"] == 2
        assert res.telemetry["attacked_level"] == 8
        assert res.telemetry["configured_level"] == 8
        assert res.telemetry["troop_distribution"] == "ACTIVE_EQUAL_2_FLEETS"


def test_adapter_does_not_derive_fleet_count_from_max_dispatches():
    dev = MockPhoneAdapter(540, 822)
    adapter = UnifiedTaskAdapter("monster_task", dev)

    mock_task = MagicMock()
    mock_loop_result = MonsterLoopResult(
        total_dispatches=2,
        terminal_reason=MonsterResult.SUCCESS,
    )
    mock_task.run_loop.return_value = mock_loop_result
    mock_task.configured_level = 7
    mock_task.search_level = 7
    mock_task.found_level = 7
    mock_task.attacked_level = 7

    with patch("monster_task.MonsterTask", return_value=mock_task) as mock_cls:
        res = adapter._run_monster_task({"level": 7, "max_dispatches": 3})
        created_cfg = mock_cls.call_args[0][1]
        assert created_cfg.fleet_count == 2
        assert res.telemetry["troop_distribution"] == "ACTIVE_EQUAL_2_FLEETS"

    with patch("monster_task.MonsterTask", return_value=mock_task) as mock_cls:
        res = adapter._run_monster_task({"level": 7, "fleet_count": 3})
        created_cfg = mock_cls.call_args[0][1]
        assert created_cfg.fleet_count == 3
        assert res.telemetry["troop_distribution"] == "ACTIVE_EQUAL_3_FLEETS"


def test_quality_gate_rejects_level_mismatch_false_pass():
    evaluator = QualityGateEvaluator()
    verdict, is_pass, msg, ev = evaluator.verify_business_result(
        task_key="monster_task",
        raw_result="SUCCESS",
        business_metrics={
            "configured_level": 8,
            "search_level": 8,
            "attacked_level": 1,
            "dispatched_fleets": 1,
            "march_dispatched": True,
        },
    )
    assert verdict == QualityGateVerdict.BUSINESS_NOT_VERIFIED
    assert is_pass is False


def test_quality_gate_accepts_verified_multi_dispatch():
    evaluator = QualityGateEvaluator()
    verdict, is_pass, msg, ev = evaluator.verify_business_result(
        task_key="monster_task",
        raw_result="SUCCESS",
        business_metrics={
            "configured_level": 8,
            "search_level": 8,
            "attacked_level": 8,
            "dispatched_fleets": 2,
            "march_dispatched": True,
            "troop_distribution": "ACTIVE_EQUAL_2_FLEETS",
        },
    )
    assert verdict == QualityGateVerdict.PASS
    assert is_pass is True


def test_formation_screen_detected_on_phone_resolution():
    """Verify formation screen detection on Phone resolution (540x822) matches with adaptive threshold."""
    dev = MockPhoneAdapter(400, 822)
    task = MonsterTask(dev, MonsterConfig())
    # Create synthetic phone screen with formation pattern embedded at (281, 758)
    phone_screen = np.zeros((822, 400, 3), dtype=np.uint8)
    gf = task.frames.get("gather_formation")
    assert gf is not None
    th, tw = gf.pattern.shape[:2]
    phone_screen[758:758+th, 281:281+tw] = gf.pattern

    form_matched, score, center = task._detect_formation_screen(phone_screen)
    assert form_matched is True
    assert score <= 0.25
    assert center is not None


def test_monster_level_decrease_clicks_minus_button_not_castle():
    """Verify level decrease clicks btn_level_decrease landmark and never hits Castle icon area (x < 72)."""
    dev = MockPhoneAdapter(400, 822)
    task = MonsterTask(dev, MonsterConfig())

    # Mock screenshot with btn_level_decrease template embedded at correct minus button position (96, 773)
    screen = np.zeros((822, 400, 3), dtype=np.uint8)
    if task.btn_level_decrease_template is not None:
        th, tw = task.btn_level_decrease_template.shape[:2]
        screen[760:760+th, 85:85+tw] = task.btn_level_decrease_template

    with patch.object(task, "_capture_screenshot", return_value=screen), patch("time.sleep"):
        res = task._click_level_decrease()

    assert res is True
    assert len(dev.clicks) == 1
    click_x, click_y = dev.clicks[0]
    # Guard: Castle icon is in x < 72 (or x < 0.18 * w)
    assert click_x >= 72, f"Click x={click_x} falls inside bottom-left Castle icon area!"
    # Must be near the minus button around x in [80, 110]
    assert 80 <= click_x <= 120
    assert 750 <= click_y <= 790


def test_profile_runner_current_task_key_tracking():
    """Verify ProfileRunner sets and clears _current_task_key during task execution."""
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.core.models import Profile, FarmAccount, SavedScript, ScriptTaskItem
    from unittest.mock import MagicMock

    profile = Profile(id="prof_01", name="Farm 01", device_type="PHONE", device_id="246928cdd11c7ece", resolution="540x822", dpi=160)
    p_svc = MagicMock()
    s_svc = MagicMock()
    sched = MagicMock()
    runner = ProfileRunner("prof_01", p_svc, s_svc, sched)

    assert runner._current_task_key is None

    # Simulate task execution lifecycle
    captured_keys = []
    def fake_execute(cfg):
        captured_keys.append(runner._current_task_key)
        res = MagicMock()
        res.success = True
        res.next_wake_at = None
        return res

    with patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter") as mock_adapter_cls:
        mock_adapter_instance = MagicMock()
        mock_adapter_instance.execute.side_effect = fake_execute
        mock_adapter_cls.return_value = mock_adapter_instance

        runner._execute_single_task_with_recovery(profile, "acc_01", "script_01", 0, "monster_task")

    assert captured_keys == ["monster_task"], "Runner must expose _current_task_key during task run"
    assert runner._current_task_key is None, "Runner must clear _current_task_key when task completes"

