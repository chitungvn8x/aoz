"""
Comprehensive Integration Tests for Failed Task Handling, Failure Policy,
Disabled Task Skipping, Dashboard Task State, and Script -> Scheduler Handoff.

Covers User Specification:
1. Monster FAILED -> Safe-Skip Main City SUCCESS -> City Harvest SKIPPED (disabled) ->
   Alliance Tech RUNNING -> Script COMPLETED -> WAITING (Schedule countdown).
2. Monster FAILED -> Safe-Skip FAILED -> Profile BLOCKED (does not run Alliance Tech).
3. Runner ends script -> timer reset / stops, does not continue increasing, UI shows WAITING with countdown.
4. Empty queue -> shows "Chưa có lịch tiếp theo".
5. Dashboard task state: No fallback to Task 0 during task transition or after failure.
"""

import os
import json
import time
import tempfile
import threading
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.models import Profile, FarmAccount, SavedScript, ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import (
    UnifiedTaskAdapter,
    TaskExecutionResult,
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.bridge.aoz_bridge import (
    ExecutionBridge,
    build_dashboard_data,
    TASK_TITLE_MAP,
)
from device_adapter import DeviceAdapter


class MockHardwareAdapter(DeviceAdapter):
    """Mock hardware adapter for desktop runner tests."""
    def __init__(self):
        self.actions = []
        self._connected = True

    def connect(self):
        self.actions.append("connect")

    def capture(self):
        self.check_cancelled()
        self.actions.append("capture")
        import numpy as np
        return np.zeros((800, 400, 3), dtype=np.uint8)

    def capture_raw(self):
        self.check_cancelled()
        self.actions.append("capture_raw")
        import numpy as np
        return np.zeros((1600, 800, 3), dtype=np.uint8)

    def click(self, norm_x: int, norm_y: int):
        self.check_cancelled()
        self.actions.append(f"click:{norm_x},{norm_y}")

    def swipe(self, x1, y1, x2, y2, duration_ms=500):
        self.check_cancelled()
        self.actions.append(f"swipe:{x1},{y1}->{x2},{y2}")

    def send_key(self, key: str):
        self.check_cancelled()
        self.actions.append(f"key:{key}")

    def android_keyevent(self, keycode: int):
        self.check_cancelled()
        self.actions.append(f"keyevent:{keycode}")

    def input_text(self, text: str):
        self.check_cancelled()
        self.actions.append(f"text:{text}")

    def get_scale(self) -> float:
        return 0.5

    def get_normalized_dimensions(self):
        return (400, 800)

    def get_device_dimensions(self):
        return (800, 1600)


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_failed_task.enc")
        storage = EncryptedLocalStorage(storage_path=storage_path)
        profile_service = ProfileService(storage=storage)
        script_service = ScriptService(storage=storage)
        scheduler = PriorityScheduler()

        p1 = profile_service.create_profile(
            name="Farm_01",
            device_type="PHONE",
            device_id="device_test_01"
        )
        p1.status = "READY"
        p1.is_connected = True
        profile_service.update_profile(p1)

        acc1 = profile_service.add_farm_account(p1.id, "Aphrodite", "aphrodite@farm.com", "secret")

        script = script_service.create_script(
            name="DAILY HARVEST AND COMBAT",
            schedule_mode="USER",
            schedule_config={"ui_mode": "INTERVAL", "interval": 7200, "jitter": 0}
        )
        script.tasks = [
            ScriptTaskItem(task_key="monster_task", enabled=True),
            ScriptTaskItem(task_key="city_harvest_task", enabled=False),
            ScriptTaskItem(task_key="alliance_tech_task", enabled=True),
        ]
        script_service.update_script(script)

        mock_adapter = MockHardwareAdapter()

        engine = ExecutionEngine(
            profile_service=profile_service,
            script_service=script_service,
            scheduler=scheduler,
            device_adapter_factory=lambda prof: mock_adapter,
        )
        bridge = ExecutionBridge(engine=engine)

        yield {
            "storage": storage,
            "profile_service": profile_service,
            "script_service": script_service,
            "scheduler": scheduler,
            "engine": engine,
            "bridge": bridge,
            "profile": p1,
            "acc1": acc1,
            "script": script,
            "adapter": mock_adapter,
        }


def test_monster_failed_safe_skip_success_flow(env):
    """
    Test Case 1:
    Monster FAILED (Attempt 1 + Retry 1) ->
    Safe-Skip Main City SUCCESS ->
    City Harvest SKIPPED (disabled, Task Adapter NOT called) ->
    Alliance Tech RUNNING & SUCCESS ->
    Script COMPLETED ->
    WAITING (Schedule countdown active).
    """
    engine = env["engine"]
    p = env["profile"]
    acc1 = env["acc1"]
    script = env["script"]

    engine.arm_profile(p.id)
    p.last_known_account_id = acc1.id

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=engine,
    )
    runner._current_account_id = acc1.id

    executed_tasks = []

    def mock_adapter_execute(self_adapter, cfg=None):
        task_key = getattr(self_adapter, "raw_task_key", None) or getattr(self_adapter, "canonical_key", "")
        executed_tasks.append(task_key)
        if task_key == "monster_task":
            return TaskExecutionResult(
                task_key="monster_task",
                success=False,
                status="FAILED",
                error_code="COMBAT_FAILED",
                summary="Quái vật đánh bại hoặc không tìm thấy",
                result_type="COMBAT_FAILED",
                elapsed_seconds=2.0
            )
        elif task_key == "alliance_tech_task":
            return TaskExecutionResult(
                task_key="alliance_tech_task",
                success=True,
                status="COMPLETED",
                summary="Quyên góp khoa học thành công",
                result_type="SUCCESS",
                elapsed_seconds=1.5
            )
        else:
            return TaskExecutionResult(
                task_key=task_key,
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary="Thành công"
            )

    with patch.object(UnifiedTaskAdapter, "execute", side_effect=mock_adapter_execute, autospec=True), \
         patch.object(runner, "_safe_skip_to_main_city", return_value=True) as mock_safe_skip:

        runner._execute_script_pipeline(p, acc1.id, script.id, 0)

        # 1. Verify Attempt 1 + Retry 1 for monster_task, then alliance_tech_task executed
        assert executed_tasks == ["monster_task", "monster_task", "alliance_tech_task"]

        # 2. Verify city_harvest_task was NEVER executed by Task Adapter
        assert "city_harvest_task" not in executed_tasks

        # 3. Verify _safe_skip_to_main_city was invoked once after Retry 1
        mock_safe_skip.assert_called_once()

        # 4. Verify task_history records
        assert len(runner.task_history) == 3

        # Task 1: monster_task FAILED
        assert runner.task_history[0]["task_key"] == "monster_task"
        assert runner.task_history[0]["status"] == "FAILED"
        assert "Quái vật đánh bại" in runner.task_history[0]["error"]

        # Task 2: city_harvest_task SKIPPED
        assert runner.task_history[1]["task_key"] == "city_harvest_task"
        assert runner.task_history[1]["status"] == "SKIPPED"
        assert runner.task_history[1]["error"] is None

        # Task 3: alliance_tech_task SUCCESS
        assert runner.task_history[2]["task_key"] == "alliance_tech_task"
        assert runner.task_history[2]["status"] == "SUCCESS"

        # 5. Verify Script completed and Profile transitioned to WAITING
        assert runner._task_status in ("COMPLETED", "COMPLETED_WITH_ERRORS")
        assert runner._is_executing_script is False
        assert runner._started_ts is None

        p_updated = env["profile_service"].get_profile(p.id)
        assert p_updated.status == "WAITING"
        assert engine.is_armed(p.id) is True

        # 6. Verify Dashboard displays WAITING with countdown
        engine._runners[p.id] = runner
        data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
        row = next(r for r in data["rows"] if r["id"] == p.id)

        assert row["bot_status"] == "WAITING"
        assert row["state"] == "waiting"
        assert row["start"] is None
        assert row["next_run_at"] is not None
        assert row["next"] is not None
        assert row["next_account_name"] == acc1.account_name
        assert row["next_script_name"] == script.name


def test_monster_failed_safe_skip_failed_blocks_profile(env):
    """
    Test Case 2:
    Monster FAILED (Attempt 1 + Retry 1) ->
    Safe-Skip Main City FAILED ->
    Profile marked BLOCKED ->
    Script stopped immediately ->
    Alliance Tech is NOT executed.
    """
    engine = env["engine"]
    p = env["profile"]
    acc1 = env["acc1"]
    script = env["script"]

    engine.arm_profile(p.id)
    p.last_known_account_id = acc1.id

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=engine,
    )
    runner._current_account_id = acc1.id

    executed_tasks = []

    def mock_adapter_execute(self_adapter, cfg=None):
        task_key = getattr(self_adapter, "raw_task_key", None) or getattr(self_adapter, "canonical_key", "")
        executed_tasks.append(task_key)
        if task_key == "monster_task":
            return TaskExecutionResult(
                task_key="monster_task",
                success=False,
                status="FAILED",
                error_code="STUCK_IN_COMBAT",
                summary="Kẹt trong màn hình chiến đấu",
                result_type="FAILED",
                elapsed_seconds=1.8
            )
        return TaskExecutionResult(
            task_key=task_key,
            success=True,
            status="COMPLETED",
            result_type="SUCCESS",
            summary="Thành công"
        )

    blocked_events = []
    runner.profile_blocked.connect(lambda pid, reason: blocked_events.append((pid, reason)))

    with patch.object(UnifiedTaskAdapter, "execute", side_effect=mock_adapter_execute, autospec=True), \
         patch.object(runner, "_safe_skip_to_main_city", return_value=False) as mock_safe_skip:

        runner._execute_script_pipeline(p, acc1.id, script.id, 0)

        # 1. Verify Attempt 1 + Retry 1 for monster_task only
        assert executed_tasks == ["monster_task", "monster_task"]

        # 2. Verify alliance_tech_task was NOT executed!
        assert "alliance_tech_task" not in executed_tasks

        # 3. Verify _safe_skip_to_main_city was invoked
        mock_safe_skip.assert_called_once()

        # 4. Verify Profile marked BLOCKED and disarmed
        assert p.status == "BLOCKED"
        p_updated = env["profile_service"].get_profile(p.id)
        assert p_updated.status == "BLOCKED"
        assert engine.is_armed(p.id) is False

        # 5. Verify alert/block signal emitted
        assert len(blocked_events) == 1
        assert "Safe-skip" in blocked_events[0][1]

        # 6. Verify task_history contains only monster_task with FAILED status
        assert len(runner.task_history) == 1
        assert runner.task_history[0]["task_key"] == "monster_task"
        assert runner.task_history[0]["status"] == "FAILED"

        # 7. Verify Dashboard displays ERROR/BLOCKED with error message
        engine._runners[p.id] = runner
        data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
        row = next(r for r in data["rows"] if r["id"] == p.id)

        assert row["bot_status"] == "ERROR"
        assert row["start"] is None
        # Shows task name with error, NOT Task 0
        assert "Tiêu diệt quái vật" in row["current_task"]
        assert "Lỗi" in row["current_task"]


def test_runner_ends_script_timer_resets_and_ui_shows_waiting_with_countdown(env):
    """
    Test Case 3:
    Runner ends script ->
    timer reset (_started_ts = None, row["start"] = None), does not tick,
    UI displays WAITING with next run countdown.
    """
    engine = env["engine"]
    p = env["profile"]
    acc1 = env["acc1"]
    script = env["script"]

    engine.arm_profile(p.id)
    p.last_known_account_id = acc1.id

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=engine,
    )
    runner._current_account_id = acc1.id

    # Successful execution of enabled tasks
    dummy_res = TaskExecutionResult(
        task_key="dummy",
        success=True,
        status="COMPLETED",
        result_type="SUCCESS",
        summary="Thành công"
    )
    with patch.object(UnifiedTaskAdapter, "execute", return_value=dummy_res):
        runner._execute_script_pipeline(p, acc1.id, script.id, 0)

    # Verify runtime lifecycle flags
    assert runner._is_executing_script is False
    assert runner._started_ts is None
    assert runner._task_status == "COMPLETED"

    # Dashboard display verification
    engine._runners[p.id] = runner
    data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row = next(r for r in data["rows"] if r["id"] == p.id)

    assert row["bot_status"] == "WAITING"
    assert row["state"] == "waiting"
    # start ms MUST BE None (timer stopped)
    assert row["start"] is None
    # Countdown is active
    assert row["next_run_at"] is not None
    assert row["next"] is not None
    assert row["next_run_at"] > time.time()


def test_empty_queue_displays_no_next_schedule(env):
    """
    Test Case 4:
    Empty scheduler queue ->
    Dashboard displays 'Chưa có lịch tiếp theo', next_run_at = None, next = None.
    """
    engine = env["engine"]
    p = env["profile"]
    p.status = "WAITING"
    env["profile_service"].update_profile(p)
    engine.arm_profile(p.id)

    # Ensure queue is empty
    env["scheduler"].clear()

    data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row = next(r for r in data["rows"] if r["id"] == p.id)

    assert row["next_script_name"] == "Chưa có lịch tiếp theo"
    assert row["next_task_name"] == "—"
    assert row["next_account_name"] == "—"
    assert row["next_run_at"] is None
    assert row["next"] is None


def test_dashboard_task_state_no_fallback_to_task_0(env):
    """
    Test Case 5:
    Verify that dashboard NEVER falls back to Task 0 (target_eff["task"])
    when current_task_key is None during execution or when task FAILED.
    """
    engine = env["engine"]
    p = env["profile"]
    p.status = "RUNNING"
    env["profile_service"].update_profile(p)

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=engine,
    )
    engine._runners[p.id] = runner

    # 1. Runner is actively executing script, but between tasks (_current_task_key is None)
    runner._is_executing_script = True
    runner._started_ts = time.time() - 30.0
    runner._current_task_key = None
    runner._current_task_name = None
    runner._current_step_text = "Task 2/3"

    data1 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row1 = next(r for r in data1["rows"] if r["id"] == p.id)

    assert row1["bot_status"] == "RUNNING"
    assert row1["state"] == "running"
    # Must show step text "Task 2/3", NEVER Task 0 ("Tiêu diệt quái vật")
    assert row1["current_task"] == "Task 2/3"
    assert row1["current_task_name"] == "Task 2/3"

    # 2. Runner is running but transitioning without step text -> "Đang chuyển task"
    runner._current_step_text = ""
    data2 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row2 = next(r for r in data2["rows"] if r["id"] == p.id)
    assert row2["current_task"] == "Đang chuyển task"

    # 3. Runner has a failed task
    runner._task_status = "FAILED"
    runner._current_task_name = "Tiêu diệt quái vật"
    runner._last_task_error = "Hết thể lực (AP)"
    data3 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row3 = next(r for r in data3["rows"] if r["id"] == p.id)

    assert row3["current_task"] == "Tiêu diệt quái vật (Lỗi: Hết thể lực (AP))"
    assert row3["current_task_name"] == "Tiêu diệt quái vật (Lỗi: Hết thể lực (AP))"
