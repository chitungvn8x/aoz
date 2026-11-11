"""Regression coverage for the P0 Gather rerun/capacity bugs and UI fixes."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from aoz_desktop.core.task_adapter import TaskExecutionResult, UnifiedTaskAdapter
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from gather_task import GatherConfig, GatherResult, GatherTask, GameState


ROOT = Path(__file__).resolve().parents[2]


class MapAdapter:
    def __init__(self):
        self.clicks = []

    def click(self, x, y):
        self.clicks.append((x, y))

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)


def test_scheduler_dynamic_wake_and_queue_are_deduplicated():
    scheduler = PriorityScheduler()
    wake = time.time() + 900

    scheduler.record_gather_wake("profile", "account", "script", 0, wake)
    scheduler.record_gather_wake("profile", "account", "script", 0, wake)
    scheduler.requeue_after_completion(
        "profile", "account", "script", schedule_mode="GATHER"
    )

    matching = [
        item for item in scheduler._queue
        if (item.profile_id, item.account_id, item.script_id)
        == ("profile", "account", "script")
    ]
    assert len(matching) == 1
    assert matching[0].due_timestamp == wake
    assert matching[0].source == "GATHER"
    assert scheduler._dynamic_wakes[("profile", "account", "script")] == wake


@pytest.mark.parametrize(
    ("active_fleets", "expected_dispatches", "expect_run"),
    [(0, 2, True), (1, 1, True), (2, 0, False)],
)
def test_fleet_count_two_enforces_remaining_capacity(
    active_fleets, expected_dispatches, expect_run
):
    adapter = UnifiedTaskAdapter("gather_task", MapAdapter())

    with patch("gather_task.GatherTask") as gather_cls, patch(
        "fleet_tracker.FleetTracker"
    ) as tracker_cls:
        task = MagicMock()
        task._detect_state.return_value = GameState.WORLD_MAP_READY
        task.run.return_value = GatherResult.TEST_LIMIT_REACHED
        task.dispatched_fleets = []
        task.last_travel_time_seconds = None
        gather_cls.return_value = task
        tracker_cls.return_value.count_active_fleets.return_value = active_fleets

        result = adapter.execute(
            {
                "resource_type": "food",
                "fleet_count": 2,
                "estimated_gather_time": "00:00:30",
            }
        )

        if expect_run:
            task.run.assert_called_once_with()
            assert gather_cls.call_args.args[1].max_dispatches == expected_dispatches
            assert result.telemetry["dispatched_slots"] == expected_dispatches
        else:
            task.run.assert_not_called()
            assert result.result_type == "QUEUE_FULL"
            assert result.telemetry["active_fleets"] == 2


def test_main_city_frame_is_never_sent_to_fleet_tracker():
    adapter = UnifiedTaskAdapter("gather_task", MapAdapter())

    with patch("gather_task.GatherTask") as gather_cls, patch(
        "fleet_tracker.FleetTracker"
    ) as tracker_cls:
        task = MagicMock()
        task._detect_state.side_effect = [GameState.MAIN_CITY, GameState.UNKNOWN]
        task._ensure_world_map.return_value = (False, GameState.MAIN_CITY)
        gather_cls.return_value = task

        result = adapter.execute({"resource_type": "food", "fleet_count": 2})

        tracker_cls.return_value.count_active_fleets.assert_not_called()
        task.run.assert_not_called()
        assert result.result_type == "UNKNOWN_STATE"
        assert result.telemetry["active_fleets"] is None


def test_use_preset_false_keeps_100_percent_and_clicks_set_out_directly():
    task = GatherTask(
        MapAdapter(),
        GatherConfig(
            resource_type="farmstead",
            fleet_count=2,
            max_dispatches=2,
            use_preset=False,
        ),
    )
    formation = MagicMock()
    formation.boxes = {"set_out": [100, 100, 200, 200]}
    formation.click_box.return_value = True
    task.frames = {"gather_formation": formation}
    task.set_out_button_vn = None
    screenshot = np.zeros((652, 400, 3), dtype=np.uint8)

    with patch("gather_task.calculate_fleet_ratio") as calculate, patch(
        "gather_task.apply_formation_ratio"
    ) as apply_ratio, patch("gather_task.select_formation_preset") as select, patch(
        "gather_task.save_formation_preset"
    ) as save, patch(
        "gather_scheduler.read_formation_travel_time", return_value=30
    ):
        assert task._click_set_out(screenshot) is True

    calculate.assert_not_called()
    apply_ratio.assert_not_called()
    select.assert_not_called()
    save.assert_not_called()
    formation.click_box.assert_called_once_with("set_out", task.adapter, screenshot)


@pytest.mark.parametrize("terminal_result", ["QUEUE_FULL", "NO_TROOPS_AVAILABLE"])
def test_engine_does_not_retry_terminal_gather_results(terminal_result):
    profile_service = MagicMock()
    script_service = MagicMock()
    script_service.get_effective_task_config.return_value = {}
    runner = ProfileRunner(
        "profile",
        profile_service,
        script_service,
        PriorityScheduler(),
        startup_orchestrator=MagicMock(),
    )
    runner._device_adapter = MagicMock()
    runner._emit = MagicMock()
    runner._safe_skip_to_main_city = MagicMock(return_value=True)
    result = TaskExecutionResult(
        task_key="gather_task",
        success=False,
        status="FAILED",
        result_type=terminal_result,
        summary=terminal_result,
    )

    with patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter") as adapter_cls, patch(
        "aoz_desktop.runtime.engine.time.sleep"
    ) as sleep:
        adapter_cls.return_value.execute.return_value = result
        returned = runner._execute_single_task_with_recovery(
            MagicMock(id="profile"), "account", "script", 0, "gather_task"
        )

    assert returned is False
    adapter_cls.return_value.execute.assert_called_once_with({})
    sleep.assert_not_called()
    runner._safe_skip_to_main_city.assert_not_called()
    assert not any(
        "Executing Retry 1" in str(call)
        for call in runner._emit.call_args_list
    )


def _run_duration_formatter(values):
    renderer = ROOT / "aoz_desktop" / "web" / "scripts" / "task_config_renderer.js"
    node_script = (
        "global.window = {}; "
        f"const r = require({json.dumps(str(renderer))}).TaskConfigRenderer; "
        f"console.log(JSON.stringify({json.dumps(values)}.map(v => r.formatDurationLossless(v))));"
    )
    completed = subprocess.run(
        ["node", "-e", node_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(completed.stdout)


def test_lossless_duration_formatter_and_five_line_gather_summary():
    assert _run_duration_formatter(
        ["00:00:30", "30", "01:30:00", "01:30:15", ""]
    ) == ["30 giây", "30 giây", "01h30'", "01h30'15\"", "Tự động đọc tại mỏ"]

    renderer = (ROOT / "aoz_desktop/web/scripts/task_config_renderer.js").read_text(
        encoding="utf-8"
    )
    html = (ROOT / "aoz_desktop/web/index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "aoz_desktop/web/scripts/app.js").read_text(encoding="utf-8")
    assert "`• Loại tài nguyên:" in renderer
    assert "`• Quân trên các xe bằng nhau:" in renderer
    assert ".join('\\n')" in renderer
    assert "white-space: pre-line" in html
    assert html.count('id="btn-reset-account-schedule-override"') == 1
    assert "Khôi phục kế thừa Profile/Kịch bản" in html
    assert "resetScriptToProfile" not in app_js
    assert "resetScriptToDefault" not in app_js
    assert "resetAccountScheduleOverride" in app_js

