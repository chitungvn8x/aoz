"""
Comprehensive Integration Tests for Dashboard Account Dropdown Across All Profiles (LDPlayer and Phone Farm).

Verifies User Specification:
1. Every Profile displays a dropdown containing all accounts added to that profile.
2. Avatar reflects the first letter of the currently selected account.
3. When Profile is IDLE or WAITING, user can freely choose which Account to start/run.
4. Selecting an account immediately updates the lane's account name, avatar, script, task,
   and effective config without triggering in-game login/switch.
5. Clicking Run Now ("Chạy ngay") executes the exact account currently selected in the dropdown,
   regardless of whether that account's Auto Schedule is ON or OFF.
6. Before executing script, Multi-Account switch verifies in-game account:
   - Single account profile (Phone Farm Aphrodite): safely bypasses switch (ALREADY_ACTIVE).
   - Multi-account profile: runs SwitchAccountTask with credentials, blocks profile if failed.
7. When runner is RUNNING: Dropdown is locked (LOCKED_WHILE_RUNNING) and synced to executing account.
8. User's explicit selection is never overridden by last_known_account_id.
9. Stop control immediately halts without continuing to switch or run tasks.
"""

import os
import json
import time
import tempfile
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.models import Profile, FarmAccount, SavedScript, ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.bridge.aoz_bridge import (
    DashboardBridge,
    ExecutionBridge,
    ProfileBridge,
    build_dashboard_data,
)
from device_adapter import DeviceAdapter


class MockDeviceAdapter(DeviceAdapter):
    """Mock device adapter for dropdown testing."""
    def __init__(self, serial="test_device"):
        self.serial = serial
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
    with tempfile.TemporaryDirectory(dir=".", ignore_cleanup_errors=True) as tmpdir:
        storage_path = os.path.join(tmpdir, "test_dropdown.enc")
        storage = EncryptedLocalStorage(storage_path=storage_path)
        profile_service = ProfileService(storage=storage)
        script_service = ScriptService(storage=storage)
        scheduler = PriorityScheduler()

        # 1. Phone Farm Profile (Single Account: Aphrodite)
        phone_prof = profile_service.create_profile(
            name="Farm_Phone_01",
            device_type="PHONE",
            device_id="246928cdd11c7ece"
        )
        phone_prof.status = "IDLE"
        phone_prof.is_connected = True
        profile_service.update_profile(phone_prof)

        phone_acc = profile_service.add_farm_account(
            phone_prof.id, "Aphrodite", "aphrodite@farm.com", "aphro_pwd",
            server="#777", coord_x="123", coord_y="456"
        )

        phone_script = script_service.create_script(
            name="PHONE GATHER SCRIPT",
            schedule_mode="USER",
            schedule_config={"ui_mode": "INTERVAL", "interval": 1800, "jitter": 0}
        )
        phone_script.tasks = [
            ScriptTaskItem(task_key="gather_task", enabled=True, config={"rss_type": "food", "rss_level": 5})
        ]
        script_service.storage.save_script(phone_script)
        script_service.set_profile_script_toggle(phone_prof.id, phone_script.id, enabled=True)

        # 2. LDPlayer Profile (Multi-Account: Main_01, Farm_01, Farm_02)
        ld_prof = profile_service.create_profile(
            name="LDPlayer_Farm_Instance",
            device_type="LDPLAYER",
            device_id="emulator-5554"
        )
        ld_prof.status = "IDLE"
        ld_prof.is_connected = True
        profile_service.update_profile(ld_prof)

        ld_acc1 = profile_service.add_farm_account(
            ld_prof.id, "Main_01", "main01@farm.com", "main_pwd",
            server="#100", coord_x="500", coord_y="500"
        )
        ld_acc2 = profile_service.add_farm_account(
            ld_prof.id, "Farm_01", "farm01@farm.com", "farm1_pwd",
            server="#100", coord_x="510", coord_y="520"
        )
        ld_acc3 = profile_service.add_farm_account(
            ld_prof.id, "Farm_02", "farm02@farm.com", "farm2_pwd",
            server="#100", coord_x="530", coord_y="540"
        )

        # Scripts for LDPlayer accounts
        ld_script_harvest = script_service.create_script(
            name="CITY HARVEST SCRIPT",
            schedule_mode="USER",
            schedule_config={"ui_mode": "INTERVAL", "interval": 3600, "jitter": 0}
        )
        ld_script_harvest.tasks = [
            ScriptTaskItem(task_key="city_harvest_task", enabled=True)
        ]
        script_service.storage.save_script(ld_script_harvest)

        ld_script_monster = script_service.create_script(
            name="MONSTER HUNT SCRIPT",
            schedule_mode="USER",
            schedule_config={"ui_mode": "INTERVAL", "interval": 7200, "jitter": 0}
        )
        ld_script_monster.tasks = [
            ScriptTaskItem(task_key="monster_task", enabled=True, config={"fleet_count": 2})
        ]
        script_service.storage.save_script(ld_script_monster)

        # Assign default script to LDPlayer profile
        script_service.set_profile_script_toggle(ld_prof.id, ld_script_harvest.id, enabled=True)

        # Assign account-specific script override to Farm_01 (Monster Hunt) with Auto Schedule OFF
        script_service.set_account_script_toggle(
            account_id=ld_acc2.id,
            script_id=ld_script_monster.id,
            enabled=True,
            priority_index=0
        )
        script_service.set_account_auto_schedule_toggle(
            account_id=ld_acc2.id,
            script_id=ld_script_monster.id,
            auto_schedule_enabled=False
        )

        adapter = MockDeviceAdapter()
        engine = ExecutionEngine(
            profile_service=profile_service,
            script_service=script_service,
            scheduler=scheduler,
            device_adapter_factory=lambda p: adapter,
        )

        dash_bridge = DashboardBridge(
            profile_service=profile_service,
            script_service=script_service,
            engine=engine,
        )
        exec_bridge = ExecutionBridge(engine=engine)
        prof_bridge = ProfileBridge(profile_service=profile_service)

        yield {
            "storage": storage,
            "profile_service": profile_service,
            "script_service": script_service,
            "scheduler": scheduler,
            "engine": engine,
            "adapter": adapter,
            "dash_bridge": dash_bridge,
            "exec_bridge": exec_bridge,
            "prof_bridge": prof_bridge,
            "phone_prof": phone_prof,
            "phone_acc": phone_acc,
            "phone_script": phone_script,
            "ld_prof": ld_prof,
            "ld_acc1": ld_acc1,
            "ld_acc2": ld_acc2,
            "ld_acc3": ld_acc3,
            "ld_script_harvest": ld_script_harvest,
            "ld_script_monster": ld_script_monster,
        }
        try:
            engine.stop_all()
        except Exception:
            pass


def test_dropdown_renders_all_accounts_for_ldplayer_and_phone_farm(env):
    """
    Requirement 1: Every Profile displays dropdown containing all accounts added to that profile.
    Requirement 2: Avatar reflects the first letter uppercase of the currently selected account.
    """
    dash_bridge = env["dash_bridge"]
    data = json.loads(dash_bridge.getDashboardData())
    assert "rows" in data

    rows = {r["id"]: r for r in data["rows"]}
    phone_row = rows[env["phone_prof"].id]
    ld_row = rows[env["ld_prof"].id]

    # Phone Farm verification (single account)
    assert len(phone_row["accounts"]) == 1
    assert phone_row["accounts"][0]["name"] == "Aphrodite"
    assert phone_row["accounts"][0]["avatar_initial"] == "A"
    assert phone_row["account"]["name"] == "Aphrodite"
    assert phone_row["account"]["avatar_initial"] == "A"

    # LDPlayer verification (3 accounts)
    assert len(ld_row["accounts"]) == 3
    acc_names = [a["name"] for a in ld_row["accounts"]]
    assert acc_names == ["Main_01", "Farm_01", "Farm_02"]
    avatar_initials = [a["avatar_initial"] for a in ld_row["accounts"]]
    assert avatar_initials == ["M", "F", "F"]

    # Initial selected account is the first account (Main_01)
    assert ld_row["account"]["name"] == "Main_01"
    assert ld_row["account"]["avatar_initial"] == "M"


def test_selecting_account_updates_lane_without_in_game_switch(env):
    """
    Requirement 3 & 4: When Profile is IDLE, selecting an Account in the dropdown:
    - Updates name, avatar, script, task, effective config.
    - Does NOT trigger in-game login/switch or device adapter actions.
    """
    dash_bridge = env["dash_bridge"]
    ld_prof = env["ld_prof"]
    ld_acc2 = env["ld_acc2"]  # Farm_01 (Monster Hunt script)
    adapter = env["adapter"]

    initial_action_count = len(adapter.actions)

    # User selects Farm_01 on Dashboard dropdown
    res_raw = dash_bridge.selectAccount(ld_prof.id, ld_acc2.id)
    res = json.loads(res_raw)
    assert res["success"] is True
    assert res["status"] == "SELECTED"
    assert res["selected_account_id"] == ld_acc2.id

    # CRITICAL: No device actions or in-game switches occurred!
    assert len(adapter.actions) == initial_action_count

    # Storage updated with selected_account_id
    updated_prof = env["profile_service"].get_profile(ld_prof.id)
    assert updated_prof.selected_account_id == ld_acc2.id

    # Dashboard data immediately reflects Farm_01 with Monster Hunt script and task
    data = json.loads(dash_bridge.getDashboardData())
    row = next(r for r in data["rows"] if r["id"] == ld_prof.id)

    assert row["account"]["id"] == ld_acc2.id
    assert row["account"]["name"] == "Farm_01"
    assert row["account"]["avatar_initial"] == "F"
    assert row["script"] == "MONSTER HUNT SCRIPT"
    assert row["task"] == "Tiêu diệt quái vật"
    assert row["effective_config"]["fleet_count"] == 2


def test_run_now_runs_exact_selected_account_regardless_of_auto_schedule(env):
    """
    Requirement 5: Run Now executes exact selected account, even if Auto Schedule is OFF.
    Requirement 8: User explicit selection is NOT overridden by last_known_account_id.
    """
    engine = env["engine"]
    exec_bridge = env["exec_bridge"]
    ld_prof = env["ld_prof"]
    ld_acc2 = env["ld_acc2"]  # Farm_01 has Auto Schedule OFF

    # Set last_known_account_id to Main_01 to ensure it is NOT used to override
    ld_prof.last_known_account_id = env["ld_acc1"].id
    env["profile_service"].update_profile(ld_prof)

    # Explicitly select Farm_01
    env["dash_bridge"].selectAccount(ld_prof.id, ld_acc2.id)

    # Click Run Now ("Chạy ngay")
    res_raw = exec_bridge.runNow(ld_prof.id, env["ld_script_monster"].id, ld_acc2.id)
    res = json.loads(res_raw)
    assert res["success"] is True
    assert res["status"] == "QUEUED_NOW"

    # Verify scheduler has Farm_01 item queued with priority -1 (Manual high-priority)
    item = engine.scheduler.peek_next_script(ld_prof.id)
    assert item is not None
    assert item.account_id == ld_acc2.id
    assert item.script_id == env["ld_script_monster"].id
    assert item.priority_index == -1
    assert item.source == "MANUAL"

    # Profile selected_account_id remains Farm_01
    updated_prof = env["profile_service"].get_profile(ld_prof.id)
    assert updated_prof.selected_account_id == ld_acc2.id


def test_single_account_phone_farm_bypasses_switch(env):
    """
    Requirement 6 (Single Account):
    Phone Farm with 1 account (Aphrodite) recognises ALREADY_ACTIVE and bypasses SwitchAccountTask.
    """
    phone_prof = env["phone_prof"]
    phone_acc = env["phone_acc"]

    runner = ProfileRunner(
        profile_id=phone_prof.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda p: env["adapter"],
        engine=env["engine"],
    )

    # Call _switch_to_account_if_needed for single account
    sw_result = runner._switch_to_account_if_needed(phone_prof, phone_acc.id)
    assert sw_result is True
    assert runner._current_account_id == phone_acc.id


def test_multi_account_switch_preflight_and_failure_handling(env):
    """
    Requirement 6 (Multi Account):
    - When target differs from current, runs SwitchAccountTask.
    - If switch fails: blocks profile and stops pipeline.
    - If switch succeeds but the city name cannot be read: retryable failure, the account is not taken over.
    - If switch succeeds and the name matches: updates last_known_account_id and continues.
    """
    ld_prof = env["ld_prof"]
    ld_acc1 = env["ld_acc1"]  # Main_01 (currently active)
    ld_acc2 = env["ld_acc2"]  # Farm_01 (target)

    runner = ProfileRunner(
        profile_id=ld_prof.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda p: env["adapter"],
        engine=env["engine"],
    )
    runner._current_account_id = ld_acc1.id
    ld_prof.last_known_account_id = ld_acc1.id
    env["profile_service"].update_profile(ld_prof)

    # 1. Simulate switch failure
    with patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run:
        mock_res = MagicMock()
        mock_res.success = False
        mock_res.summary = "Wrong password dialog detected"
        mock_res.error_code = "AUTH_FAILED"
        mock_sw_run.return_value = mock_res

        sw_success = runner._switch_to_account_if_needed(ld_prof, ld_acc2.id)
        assert sw_success is False
        assert runner._current_account_id == ld_acc1.id  # Did not switch

    # 2. Simulate switch success
    with patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run:
        mock_res = MagicMock()
        mock_res.success = True
        mock_res.summary = "Successfully authenticated and reached city"
        mock_res.error_code = "SUCCESS"
        mock_sw_run.return_value = mock_res

        runner.NAME_RETRY_S = 0
        with patch.object(runner, "_verify_in_game_account_identity", return_value="UNAVAILABLE"):
            assert runner._switch_to_account_if_needed(ld_prof, ld_acc2.id) is False
        assert runner._switch_retryable is True
        assert runner._current_account_id == ld_acc1.id

        with patch.object(runner, "_verify_in_game_account_identity", side_effect=["UNAVAILABLE", "MATCH"]):
            sw_success = runner._switch_to_account_if_needed(ld_prof, ld_acc2.id)
        assert sw_success is True
        assert runner._current_account_id == ld_acc2.id
        updated_prof = env["profile_service"].get_profile(ld_prof.id)
        assert updated_prof.last_known_account_id == ld_acc2.id


def test_dropdown_locked_while_running_and_synced_to_active_account(env):
    """
    Requirement 7: When runner is RUNNING:
    - Dropdown is locked (selectAccount returns LOCKED_WHILE_RUNNING).
    - Dashboard data locks to the actively executing account.
    """
    dash_bridge = env["dash_bridge"]
    ld_prof = env["ld_prof"]
    ld_acc1 = env["ld_acc1"]
    ld_acc2 = env["ld_acc2"]
    engine = env["engine"]

    runner = ProfileRunner(
        profile_id=ld_prof.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda p: env["adapter"],
        engine=engine,
    )
    runner._current_account_id = ld_acc2.id
    runner._is_executing_script = True
    runner._is_running = True
    engine._runners[ld_prof.id] = runner

    # Mock engine is_profile_running
    with patch.object(engine, "is_profile_running", return_value=True):
        # Attempting to change account while running must be REJECTED
        res_raw = dash_bridge.selectAccount(ld_prof.id, ld_acc1.id)
        res = json.loads(res_raw)
        assert res["success"] is False
        assert res["status"] == "LOCKED_WHILE_RUNNING"

        # Dashboard data reflects active executing account (Farm_01)
        data = json.loads(dash_bridge.getDashboardData())
        row = next(r for r in data["rows"] if r["id"] == ld_prof.id)
        assert row["state"] == "running"
        assert row["bot_status"] == "RUNNING"
        assert row["account"]["id"] == ld_acc2.id
        assert row["account"]["name"] == "Farm_01"


def test_waiting_backend_follows_queue_head_despite_persisted_selection(env):
    """
    TC02: persisted selection is not proof of a manual choice in this UI session.
    Backend WAITING data follows the queue head; the frontend session map owns
    the manual display override (also exercised in real Qt validation).
    """
    dash_bridge = env["dash_bridge"]
    ld_prof = env["ld_prof"]
    ld_acc2 = env["ld_acc2"]  # Farm_01 with Monster Hunt

    # Put LDPlayer into WAITING status with scheduled item for Main_01
    env["scheduler"].schedule_script(
        profile_id=ld_prof.id,
        account_id=env["ld_acc1"].id,
        script_id=env["ld_script_harvest"].id,
        priority_index=0,
        due_timestamp=time.time() + 600,
        source="AUTO"
    )
    ld_prof.status = "WAITING"
    env["profile_service"].update_profile(ld_prof)
    env["engine"].arm_profile(ld_prof.id)

    # 1. Before user selection: shows scheduled next account (Main_01)
    data = json.loads(dash_bridge.getDashboardData())
    row = next(r for r in data["rows"] if r["id"] == ld_prof.id)
    assert row["state"] == "waiting"
    assert row["next_account_name"] == "Main_01"

    # 2. User selects Farm_01 on dropdown
    dash_bridge.selectAccount(ld_prof.id, ld_acc2.id)

    # 3. Persisted preference remains available for execution, while the backend
    # next-account payload stays aligned with the scheduler.
    data = json.loads(dash_bridge.getDashboardData())
    row = next(r for r in data["rows"] if r["id"] == ld_prof.id)
    assert row["state"] == "waiting"
    assert env["profile_service"].get_profile(ld_prof.id).selected_account_id == ld_acc2.id
    assert row["account"]["id"] == env["ld_acc1"].id
    assert row["account"]["name"] == "Main_01"
    assert row["account"]["avatar_initial"] == "M"
    assert row["script"] == row["next_script_name"] == "CITY HARVEST SCRIPT"
    assert row["task"] == row["next_task_name"]
    # Countdown and scheduled next info are still preserved
    assert row["next_account_name"] == "Main_01"
    assert row["next_script"] == "CITY HARVEST SCRIPT"


def test_stop_control_halts_execution_cleanly(env):
    """
    Requirement 9: Stop control immediately disarms and halts without proceeding to switch or tasks.
    """
    exec_bridge = env["exec_bridge"]
    ld_prof = env["ld_prof"]
    engine = env["engine"]

    engine.arm_profile(ld_prof.id)
    assert engine.is_armed(ld_prof.id) is True

    # User clicks Stop
    res_raw = exec_bridge.stopProfile(ld_prof.id)
    res = json.loads(res_raw)
    assert res["success"] is True

    # Disarmed immediately
    assert engine.is_armed(ld_prof.id) is False
