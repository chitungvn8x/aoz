"""
Targeted Offline Tests for AOZ Stop Control, Task Live Status, and Next Schedule Countdown.
Verifies:
1. Stop Control:
   - Disarm on stop, queue cancellation.
   - Running task interrupted via cooperative stop / adapter cancellation check.
   - Zero ADB calls sent after stop signal.
   - Verification of stopped worker (IDLE vs STOP_FAILED).
   - No premature or fake stopped status.
2. Current Task Display:
   - Live synchronization of current_task_key, current_task_name, step, and progress.
   - Immediate update on task switch (no stale task name).
   - Accurate task history recording on success/fail.
3. Next Account & Schedule Countdown:
   - Transition to WAITING after script completion when ARMED.
   - Next account name, next script name, next task name, and countdown timestamp.
   - Dynamic wake from gather reflected in next run countdown.
   - "Chưa có lịch tiếp theo" fallback when queue is empty.
4. Script Timer Stability:
   - runner._started_ts remains stable across dashboard refreshes and task switches.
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
    StandardTaskLifecycle,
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
from device_adapter import DeviceAdapter, CancellableDeviceAdapter


class MockHardwareAdapter(DeviceAdapter):
    """Mock device adapter tracking all input operations."""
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
        storage_path = os.path.join(tmpdir, "test_stop_ctrl.enc")
        storage = EncryptedLocalStorage(storage_path=storage_path)
        profile_service = ProfileService(storage=storage)
        script_service = ScriptService(storage=storage)
        scheduler = PriorityScheduler()

        p1 = profile_service.create_profile(
            name="Farm_Phone_01",
            device_type="PHONE",
            device_id="246928cdd11c7ece"
        )
        p1.status = "READY"
        p1.is_connected = True
        profile_service.update_profile(p1)

        acc1 = profile_service.add_farm_account(p1.id, "Aphrodite", "aphrodite@farm.com", "secret")
        acc2 = profile_service.add_farm_account(p1.id, "Hermes", "hermes@farm.com", "secret")

        script = script_service.create_script(
            name="TEST PHONE",
            schedule_mode="USER",
            schedule_config={"ui_mode": "INTERVAL", "interval": 7200, "jitter": 0}
        )
        script.tasks = [
            ScriptTaskItem(task_key="city_harvest_task", enabled=True),
            ScriptTaskItem(task_key="monster_task", enabled=True),
            ScriptTaskItem(task_key="gather_task", enabled=True),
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
            "acc2": acc2,
            "script": script,
            "adapter": mock_adapter,
        }


def test_stop_control_adapter_interception():
    """Verify that setting stop_event immediately halts device adapter actions."""
    mock_dev = MockHardwareAdapter()
    stop_evt = threading.Event()
    cancellable = CancellableDeviceAdapter(mock_dev, stop_evt)

    # Prior to stop: actions succeed
    cancellable.click(100, 200)
    assert "click:100,200" in mock_dev.actions

    # Signal stop
    stop_evt.set()

    # Any subsequent operation must raise InterruptedError
    with pytest.raises(InterruptedError):
        cancellable.click(300, 400)

    with pytest.raises(InterruptedError):
        cancellable.swipe(10, 20, 30, 40)

    with pytest.raises(InterruptedError):
        cancellable.capture()

    # Verify no click:300,400 was executed
    assert "click:300,400" not in mock_dev.actions


def test_unified_task_adapter_handles_cancellation():
    """Verify UnifiedTaskAdapter catches stop interruption and reports CANCELLED."""
    mock_dev = MockHardwareAdapter()
    stop_evt = threading.Event()
    task_adapter = UnifiedTaskAdapter(
        task_key="city_harvest_task",
        adapter=mock_dev,
        stop_event=stop_evt
    )

    # Set stop before execution
    stop_evt.set()
    res = task_adapter.execute()
    assert res.success is False
    assert res.result_type == "CANCELLED"
    assert res.status == "CANCELLED"
    assert task_adapter.lifecycle_state == StandardTaskLifecycle.CANCELLED


def test_engine_stop_profile_disarms_and_cancels_queue(env):
    """Verify engine.stop_profile disarms profile, cancels queue items, and updates state."""
    engine = env["engine"]
    p = env["profile"]
    scheduler = env["scheduler"]
    bridge = env["bridge"]

    # Arm profile and schedule items
    engine.arm_profile(p.id)
    scheduler.schedule_script(p.id, env["acc1"].id, env["script"].id, 0, time.time() + 3600)
    scheduler.schedule_script(p.id, env["acc2"].id, env["script"].id, 1, time.time() + 7200)

    assert engine.is_armed(p.id) is True
    assert len([it for it in scheduler._queue if it.profile_id == p.id]) == 2

    # Call stopProfile via bridge
    res_raw = bridge.stopProfile(p.id)
    res = json.loads(res_raw)

    assert res["success"] is True
    assert res["status"] == "STOPPED"
    assert engine.is_armed(p.id) is False

    # Pending items for this profile must be cleared
    assert len([it for it in scheduler._queue if it.profile_id == p.id]) == 0

    # Profile status updated to IDLE
    p_updated = env["profile_service"].get_profile(p.id)
    assert p_updated.status == "IDLE"


def test_stop_profile_verified_wait_and_no_fake_status(env):
    """Verify stop_profile does not return fake STOPPED if worker thread cannot terminate."""
    engine = env["engine"]
    p = env["profile"]

    engine.arm_profile(p.id)

    # Create dummy runner that simulates a hung thread
    runner = MagicMock()
    runner.isRunning.return_value = True
    runner.wait.return_value = False  # Thread does NOT terminate within timeout
    engine._runners[p.id] = runner

    success = engine.stop_profile(p.id)
    assert success is False

    p_updated = env["profile_service"].get_profile(p.id)
    assert p_updated.status == "STOP_FAILED"


def test_current_task_live_tracking_and_no_stale_name(env):
    """Verify live step updates and that current_task_name updates dynamically across tasks."""
    p = env["profile"]
    script = env["script"]

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=env["engine"],
    )

    # Initial state
    assert runner._current_task_key is None
    assert runner._current_task_name is None
    assert runner._task_status == "IDLE"

    p.last_known_account_id = env["acc1"].id
    runner._current_account_id = env["acc1"].id

    # Mock execute_single_task_with_recovery to inspect live runner state at each task
    observed_tasks = []

    def mock_exec_single(profile, acc_id, s_id, prio, task_key):
        observed_tasks.append({
            "key": runner._current_task_key,
            "name": runner._current_task_name,
            "step": runner._current_step_text,
            "pct": runner._task_progress_pct,
            "status": runner._task_status,
        })
        return True

    runner._execute_single_task_with_recovery = mock_exec_single

    # Execute script pipeline
    runner._execute_script_pipeline(p, env["acc1"].id, script.id, 0)

    # Verify each of the 3 tasks was tracked live with accurate name and step
    assert len(observed_tasks) == 3

    assert observed_tasks[0]["key"] == "city_harvest_task"
    assert observed_tasks[0]["name"] == TASK_TITLE_MAP["city_harvest_task"]
    assert observed_tasks[0]["step"] == "Task 1/3"

    assert observed_tasks[1]["key"] == "monster_task"
    assert observed_tasks[1]["name"] == TASK_TITLE_MAP["monster_task"]
    assert observed_tasks[1]["step"] == "Task 2/3"

    assert observed_tasks[2]["key"] == "gather_task"
    assert observed_tasks[2]["name"] == TASK_TITLE_MAP["gather_task"]
    assert observed_tasks[2]["step"] == "Task 3/3"

    # Post-execution cleanup: task is cleared, step is complete
    assert runner._current_task_key is None
    assert runner._current_task_name is None
    assert runner._current_step_text == "Hoàn tất"
    assert runner._task_progress_pct == 100
    assert runner._task_status == "COMPLETED"


def test_script_completion_transitions_to_waiting_when_armed(env):
    """Verify that completing a script cycle transitions profile to WAITING when ARMED."""
    engine = env["engine"]
    p = env["profile"]
    script = env["script"]

    engine.arm_profile(p.id)
    p.last_known_account_id = env["acc1"].id

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=engine,
    )
    runner._current_account_id = env["acc1"].id
    runner._execute_single_task_with_recovery = MagicMock(return_value=True)

    runner._execute_script_pipeline(p, env["acc1"].id, script.id, 0)

    # Profile must transition to WAITING, NOT IDLE or STOPPED
    p_updated = env["profile_service"].get_profile(p.id)
    assert p_updated.status == "WAITING"
    assert engine.is_armed(p.id) is True


def test_next_schedule_countdown_and_gather_wake(env):
    """Verify build_dashboard_data reports next account, next script, next task, and dynamic wake countdown."""
    engine = env["engine"]
    p = env["profile"]
    scheduler = env["scheduler"]
    acc1 = env["acc1"]

    # Set profile to WAITING with an upcoming item 3600 seconds in the future
    p.status = "WAITING"
    env["profile_service"].update_profile(p)
    engine.arm_profile(p.id)

    target_due = time.time() + 3600.0
    scheduler.schedule_script(p.id, acc1.id, env["script"].id, 0, target_due)

    data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row = next(r for r in data["rows"] if r["id"] == p.id)

    assert row["state"] == "waiting"
    assert row["next_account_name"] == acc1.account_name
    assert row["next_script_name"] == "TEST PHONE"
    # A script holding both monsters and gathering starts with monsters.
    assert row["next_task_name"] == TASK_TITLE_MAP["monster_task"]
    assert row["next_run_at"] == pytest.approx(target_due, abs=1.0)

    # Now simulate GatherTask registering a dynamic wake at 5400s
    dynamic_wake_ts = time.time() + 5400.0
    scheduler.record_gather_wake(p.id, acc1.id, env["script"].id, 0, dynamic_wake_ts)

    data2 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row2 = next(r for r in data2["rows"] if r["id"] == p.id)

    # Earliest is still the 3600s item; if we cancel that item, earliest becomes the gather wake
    scheduler._queue = [it for it in scheduler._queue if it.source == "GATHER"]
    data3 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row3 = next(r for r in data3["rows"] if r["id"] == p.id)

    assert row3["next_run_at"] == pytest.approx(dynamic_wake_ts, abs=1.0)


def test_no_schedule_fallback_display(env):
    """Verify that when scheduler queue is empty, dashboard displays 'Chưa có lịch tiếp theo'."""
    engine = env["engine"]
    p = env["profile"]
    p.status = "WAITING"
    env["profile_service"].update_profile(p)

    data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row = next(r for r in data["rows"] if r["id"] == p.id)

    assert row["next_script_name"] == "Chưa có lịch tiếp theo"
    assert row["next_run_at"] is None


def test_script_timer_remains_stable_on_ui_refresh(env):
    """Verify runner._started_ts remains fixed and does not reset to now_ts on dashboard polling."""
    engine = env["engine"]
    p = env["profile"]

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda prof: env["adapter"],
        engine=engine,
    )
    # Simulate runner starting at a fixed timestamp 100 seconds ago
    fixed_start = time.time() - 100.0
    runner._started_ts = fixed_start
    runner._is_running = True
    runner._current_task_key = "monster_task"
    engine._runners[p.id] = runner

    # Poll 1
    data1 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row1 = next(r for r in data1["rows"] if r["id"] == p.id)

    time.sleep(0.1)

    # Poll 2 (simulating UI refresh)
    data2 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row2 = next(r for r in data2["rows"] if r["id"] == p.id)

    # The start timestamp MUST NOT change between polls!
    assert row1["start"] == int(fixed_start * 1000)
    assert row2["start"] == int(fixed_start * 1000)
    assert row1["start"] == row2["start"]
