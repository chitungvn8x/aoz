"""Regression coverage for Stop All scheduler and dashboard state."""

import json
import time
from unittest.mock import MagicMock, patch

import pytest

from aoz_desktop.bridge.aoz_bridge import (
    ExecutionBridge,
    ProfileBridge,
    build_dashboard_data,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def stop_all_env(tmp_path, qapp):
    storage = EncryptedLocalStorage(storage_path=str(tmp_path / "stop_all.enc"))
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage)
    scheduler = PriorityScheduler()

    profile = profile_service.create_profile(
        name="Stop All Profile",
        device_type="LDPLAYER",
        device_id="emulator-stop-all",
    )
    profile.is_connected = True
    profile_service.update_profile(profile)
    account = profile_service.add_farm_account(
        profile.id, "Stop All Farm", "stop-all@aoz.local", "password"
    )
    from aoz_desktop.core.models import ScriptTaskItem
    script = script_service.create_script(
        name="Recurring Script",
        schedule_mode="USER",
        schedule_config={"ui_mode": "INTERVAL", "interval": 60, "jitter": 0},
        tasks=[ScriptTaskItem(task_key="gather_task", enabled=True, config={})],
    )
    script_service.set_profile_script_toggle(profile.id, script.id, True)

    engine = ExecutionEngine(profile_service, script_service, scheduler)
    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "scheduler": scheduler,
        "profile": profile,
        "account": account,
        "script": script,
        "engine": engine,
    }


def _set_status(env, status):
    profile = env["profile_service"].get_profile(env["profile"].id)
    profile.status = status
    env["profile_service"].update_profile(profile)


def _queue_future_item(env):
    env["scheduler"].schedule_script(
        env["profile"].id,
        env["account"].id,
        env["script"].id,
        due_timestamp=time.time() + 3600,
    )


def test_stop_all_disarms_waiting_profile_and_preserves_pending_schedule(stop_all_env):
    env = stop_all_env
    _set_status(env, "WAITING")
    _queue_future_item(env)
    env["engine"].arm_profile(env["profile"].id)

    env["engine"].stop_all()

    assert env["engine"].is_armed(env["profile"].id) is False
    assert env["profile_service"].get_profile(env["profile"].id).status == "IDLE"
    assert env["scheduler"].has_queued_item(
        env["profile"].id, env["account"].id, env["script"].id
    ) is True
    row = build_dashboard_data(
        env["profile_service"], env["script_service"], env["engine"]
    )["rows"][0]
    assert row["bot_status"] == "IDLE"
    assert row["armed"] is False


def test_stop_all_stops_running_runner_and_sets_idle(stop_all_env):
    env = stop_all_env
    _set_status(env, "RUNNING")
    env["engine"].arm_profile(env["profile"].id)
    runner = MagicMock()
    runner.wait.return_value = True
    env["engine"]._runners[env["profile"].id] = runner

    env["engine"].stop_all()

    runner.request_stop.assert_called_once_with()
    runner.wait.assert_called_once_with(5000)
    assert env["profile"].id not in env["engine"]._runners
    assert env["engine"].is_armed(env["profile"].id) is False
    assert env["profile_service"].get_profile(env["profile"].id).status == "IDLE"


def test_stop_all_truthful_when_runner_refuses_to_stop(stop_all_env):
    env = stop_all_env
    profile_id = env["profile"].id
    _set_status(env, "RUNNING")
    env["engine"].arm_profile(profile_id)
    runner = MagicMock()
    runner.wait.return_value = False
    runner.isRunning.return_value = True
    env["engine"]._runners[profile_id] = runner

    assert env["engine"].stop_all() is False
    assert env["profile_service"].get_profile(profile_id).status == "STOP_FAILED"

    bridge = ExecutionBridge(env["engine"])
    statuses = []
    bridge.statusChanged.connect(lambda payload: statuses.append(json.loads(payload)))
    bridge.stopAll()

    assert statuses[-1] == {
        "is_running": True,
        "state": "STOP_FAILED",
        "active_runners": [profile_id],
    }
    assert bridge._is_running is True
    assert env["profile_service"].get_profile(profile_id).status == "STOP_FAILED"


def test_stop_all_preserves_blocked_profile(stop_all_env):
    env = stop_all_env
    _set_status(env, "BLOCKED")
    env["engine"].arm_profile(env["profile"].id)

    env["engine"].stop_all()

    assert env["engine"].is_armed(env["profile"].id) is False
    assert env["profile_service"].get_profile(env["profile"].id).status == "BLOCKED"


def test_stop_all_is_idempotent_through_engine_and_bridge(stop_all_env):
    env = stop_all_env
    _set_status(env, "WAITING")
    _queue_future_item(env)
    env["engine"].arm_profile(env["profile"].id)
    bridge = ExecutionBridge(env["engine"])

    env["engine"].stop_all()
    env["engine"].stop_all()
    bridge.stopAll()
    bridge.stopAll()

    assert env["engine"].is_armed(env["profile"].id) is False
    assert env["engine"]._runners == {}
    assert env["profile_service"].get_profile(env["profile"].id).status == "IDLE"
    assert env["scheduler"].has_queued_item(
        env["profile"].id, env["account"].id, env["script"].id
    ) is True


def test_schedule_modification_persists_after_stop_all(stop_all_env):
    env = stop_all_env
    _set_status(env, "WAITING")
    env["engine"].stop_all()
    bridge = ProfileBridge(
        env["profile_service"], env["script_service"], engine=env["engine"]
    )

    result = json.loads(bridge.setProfileScheduleOverride(
        env["profile"].id,
        env["script"].id,
        "INTERVAL",
        json.dumps({"interval": 90, "jitter": 5}),
    ))
    assert result["success"] is True
    result = json.loads(bridge.setProfileAutoScheduleToggle(
        env["profile"].id, env["script"].id, False
    ))
    assert result["success"] is True
    detail = json.loads(bridge.getProfile(env["profile"].id))
    assigned = next(s for s in detail["profile_scripts"] if s["script_id"] == env["script"].id)
    assert assigned["schedule_config"]["interval"] == 90
    assert assigned["auto_schedule_enabled"] is False

    result = json.loads(bridge.resetProfileScheduleOverride(
        env["profile"].id, env["script"].id
    ))
    assert result["success"] is True
    detail = json.loads(bridge.getProfile(env["profile"].id))
    assigned = next(s for s in detail["profile_scripts"] if s["script_id"] == env["script"].id)
    assert assigned["schedule_config"].get("interval") == 60


def test_start_all_ready_can_resume_idle_profile_after_stop_all(stop_all_env):
    env = stop_all_env
    _set_status(env, "WAITING")
    env["engine"].arm_profile(env["profile"].id)
    env["engine"].stop_all()

    with patch.object(ProfileRunner, "start", return_value=None):
        env["engine"].start_all_ready(force_run=True)

    assert env["engine"].is_armed(env["profile"].id) is True
    assert env["profile"].id in env["engine"]._runners
    assert env["scheduler"].has_queued_item(
        env["profile"].id, env["account"].id, env["script"].id
    ) is True
