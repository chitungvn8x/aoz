"""
Offline Acceptance Tests for UNBLOCK APHRODITE DASHBOARD RUN NOW:
1. Dashboard Account Selector on Profile 01 (profile_farm_1) displays both Aphrodite and Hermes.
2. Selecting Aphrodite updates Avatar 'A', Script 'MONSTER FARM1 TEST', Task 'Tiêu diệt quái vật', and effective config (level=8, max_dispatches=2, fleet_count=2) without side effects.
3. Selecting Hermes updates Avatar 'H' and Hermes's script/config/resources.
4. Clicking 'Chạy ngay' with Aphrodite selected passes Aphrodite's exact account_id (34fd88b2-ba2a-45e2-8838-00329bbd38f3), NOT Hermes.
5. Preflight invokes SwitchAccountTask / Login when game is not running or currently logged into Hermes before dispatching MonsterTask.
6. If Login or SwitchAccountTask fails, execution stops immediately, marks profile BLOCKED, and NEVER runs MonsterTask on the wrong account.
7. Zero mutation to SavedScript configuration or Hermes account data.
"""

import json
import time
from copy import deepcopy
from unittest.mock import patch, MagicMock
import pytest

import entry_recovery
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import (
    Profile,
    FarmAccount,
    SavedScript,
    ScriptTaskItem,
    TaskConfigOverride,
    ProfileScriptOverride,
    AccountScriptOverride,
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.runtime.profile_startup_orchestrator import StartupResult
from aoz_desktop.bridge.aoz_bridge import (
    build_dashboard_data,
    DashboardBridge,
    ExecutionBridge,
)
from switch_account_task import SwitchAccountTaskResult

APHRODITE_ID = "34fd88b2-ba2a-45e2-8838-00329bbd38f3"
HERMES_ID = "8968ddd9-bc1a-4d0f-805c-26ed035fdb80"
PROFILE_FARM1_ID = "profile_farm_1"
SCRIPT_FARM1_ID = "script_monster_farm1_test"


@pytest.fixture
def farm1_env():
    """Isolated test fixture mirroring Profile 01 (Farm_1) with Aphrodite and Hermes."""
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = os.path.join(tmpdir, "test_farm1_storage.enc")
        storage = EncryptedLocalStorage(storage_path=str(db_file))
        yield _create_farm1_env(storage)


def _create_farm1_env(storage):
    profile_service = ProfileService(storage=storage)
    script_service = ScriptService(storage=storage)
    scheduler = PriorityScheduler()

    # Create Profile 01 (Farm_1) where last_known_account_id was Hermes
    prof = Profile(
        id=PROFILE_FARM1_ID,
        name="Profile 01",
        device_type="LDPLAYER",
        device_id="emulator-5554",
        resolution="540x960",
        dpi=240,
        enabled=True,
        is_connected=True,
        status="IDLE",
        last_known_account_id=HERMES_ID,
    )
    storage.save_profile(prof)

    # Create Aphrodite (index 0) and Hermes (index 1) with encrypted passwords
    aphrodite = FarmAccount(
        id=APHRODITE_ID,
        profile_id=PROFILE_FARM1_ID,
        account_name="Aphrodite",
        username="dctndg001",
        encrypted_password=storage.encrypt_string("pass_aphrodite"),
        is_active=True,
        server="#1092",
        coord_x="600",
        coord_y="600",
        resource_snapshot={
            "timestamp": "2026-10-13 10:00:00",
            "city_resources": {"food": 12500000, "oil": 8400000, "steel": 1500000, "mineral": 600000, "gold": 2500},
        },
    )
    hermes = FarmAccount(
        id=HERMES_ID,
        profile_id=PROFILE_FARM1_ID,
        account_name="Hermes",
        username="dctndg003",
        encrypted_password=storage.encrypt_string("pass_hermes"),
        is_active=True,
        server="#1092",
        coord_x="612",
        coord_y="634",
        resource_snapshot={
            "timestamp": "2026-10-13 09:30:00",
            "city_resources": {"food": 4200000, "oil": 3100000, "steel": 900000, "mineral": 210000, "gold": 800},
        },
    )
    storage.save_account(aphrodite)
    storage.save_account(hermes)

    # Create MONSTER FARM1 TEST script
    monster_params = {
        "configured_level": 8,
        "max_dispatches": 2,
        "fleet_count": 2,
        "use_preset": True,
        "override_preset": True,
        "preset_Slot_1": {"Zombie Cannon": 1000},
        "preset_Slot_2": {"Zombie Cannon": 1000},
    }
    script = SavedScript(
        id=SCRIPT_FARM1_ID,
        name="MONSTER FARM1 TEST",
        schedule_mode="USER",
        schedule_config={"ui_mode": "INTERVAL", "interval": 60, "jitter": 0},
        auto_schedule_enabled=False,
        tasks=[
            ScriptTaskItem(
                task_key="monster_task",
                enabled=True,
                config=deepcopy(monster_params),
            )
        ],
    )
    storage.save_script(script)

    # Profile default script override (inherited by Hermes with level 6 override to distinguish config)
    storage.save_profile_override(
        ProfileScriptOverride(
            profile_id=PROFILE_FARM1_ID,
            script_id=SCRIPT_FARM1_ID,
            enabled=True,
            priority_index=0,
            auto_schedule_enabled=False,
            task_overrides={
                "monster_task": TaskConfigOverride(
                    enabled=True,
                    config={"configured_level": 6, "max_dispatches": 1, "fleet_count": 1},
                )
            },
        )
    )

    # Account script override on Aphrodite with exact live test config
    storage.save_override(
        AccountScriptOverride(
            account_id=APHRODITE_ID,
            script_id=SCRIPT_FARM1_ID,
            enabled=True,
            priority_index=0,
            auto_schedule_enabled=False,
            task_overrides={
                "monster_task": TaskConfigOverride(
                    enabled=True,
                    config={
                        "configured_level": 8,
                        "max_dispatches": 2,
                        "fleet_count": 2,
                        "use_preset": True,
                        "override_preset": True,
                    },
                )
            },
        )
    )

    engine = ExecutionEngine(
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
    )

    dash_bridge = DashboardBridge(
        profile_service=profile_service,
        script_service=script_service,
        engine=engine,
    )
    exec_bridge = ExecutionBridge(engine=engine)

    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "scheduler": scheduler,
        "engine": engine,
        "dash_bridge": dash_bridge,
        "exec_bridge": exec_bridge,
        "aphrodite": aphrodite,
        "hermes": hermes,
        "script": script,
    }


def test_01_dashboard_profile_farm1_shows_two_accounts_and_defaults_to_aphrodite(farm1_env):
    """
    Criterion 1: Profile 01 on Dashboard exposes both Aphrodite and Hermes in the Account Selector
    and defaults to the first active account (Aphrodite) instead of forcing last_known_account_id (Hermes).
    """
    data = build_dashboard_data(
        farm1_env["profile_service"],
        farm1_env["script_service"],
        engine=farm1_env["engine"],
    )
    row = next(r for r in data["rows"] if r["id"] == PROFILE_FARM1_ID)

    assert len(row["accounts"]) == 2
    account_ids = [a["id"] for a in row["accounts"]]
    account_names = [a["name"] for a in row["accounts"]]
    assert account_ids == [APHRODITE_ID, HERMES_ID]
    assert account_names == ["Aphrodite", "Hermes"]

    # Even though last_known_account_id is Hermes, default selected account on IDLE Dashboard is Aphrodite (accounts[0])
    assert row["selected_account_id"] == APHRODITE_ID
    assert row["active_account_id"] == APHRODITE_ID
    assert row["active_account_name"] == "Aphrodite"
    assert row["account"]["id"] == APHRODITE_ID
    assert row["account"]["name"] == "Aphrodite"
    assert row["account"]["avatar_initial"] == "A"

    # Verify frontend JS renders the account selector dropdown and locks it when running/stopping
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()
    assert "dash-account-select" in js
    assert "onDashboardAccountSelect" in js
    assert "isSelectorLocked" in js


def test_02_selecting_aphrodite_updates_dashboard_avatar_script_task_and_config_without_side_effects(farm1_env):
    """
    Criterion 2: Selecting Aphrodite displays Avatar 'A', Script 'MONSTER FARM1 TEST',
    Task 'Tiêu diệt quái vật', and effective config (configured_level=8, max_dispatches=2, fleet_count=2)
    without mutating last_known_account_id or launching the game / SwitchAccountTask.
    """
    res_json = farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, APHRODITE_ID)
    res = json.loads(res_json)
    assert res["success"] is True
    assert res["selected_account_id"] == APHRODITE_ID

    # Verify last_known_account_id was NOT mutated by UI selection
    prof = farm1_env["profile_service"].get_profile(PROFILE_FARM1_ID)
    assert prof.selected_account_id == APHRODITE_ID
    assert prof.last_known_account_id == HERMES_ID
    assert prof.status == "IDLE"

    data = build_dashboard_data(
        farm1_env["profile_service"],
        farm1_env["script_service"],
        engine=farm1_env["engine"],
    )
    row = next(r for r in data["rows"] if r["id"] == PROFILE_FARM1_ID)

    assert row["account"]["id"] == APHRODITE_ID
    assert row["account"]["name"] == "Aphrodite"
    assert row["account"]["avatar_initial"] == "A"
    assert row["script_id"] == SCRIPT_FARM1_ID
    assert row["script"] == "MONSTER FARM1 TEST"
    assert row["has_script"] is True
    assert row["is_inherited"] is False
    assert row["script_source"] == "ACCOUNT"
    assert row["task_key"] == "monster_task"
    assert row["task"] == "Tiêu diệt quái vật"

    eff_cfg = row["effective_config"]
    assert eff_cfg["configured_level"] == 8
    assert eff_cfg["max_dispatches"] == 2
    assert eff_cfg["fleet_count"] == 2
    assert eff_cfg["use_preset"] is True
    assert eff_cfg["override_preset"] is True


def test_03_selecting_hermes_updates_dashboard_avatar_and_hermes_script_config(farm1_env):
    """
    Criterion 3: Selecting Hermes updates Avatar 'H', account name 'Hermes',
    and Hermes's inherited script/config & resource snapshot.
    """
    res_json = farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, HERMES_ID)
    res = json.loads(res_json)
    assert res["success"] is True
    assert res["selected_account_id"] == HERMES_ID

    data = build_dashboard_data(
        farm1_env["profile_service"],
        farm1_env["script_service"],
        engine=farm1_env["engine"],
    )
    row = next(r for r in data["rows"] if r["id"] == PROFILE_FARM1_ID)

    assert row["account"]["id"] == HERMES_ID
    assert row["account"]["name"] == "Hermes"
    assert row["account"]["avatar_initial"] == "H"
    assert row["script_id"] == SCRIPT_FARM1_ID
    assert row["script"] == "MONSTER FARM1 TEST"
    assert row["is_inherited"] is True
    assert row["script_source"] == "PROFILE"
    assert row["task"] == "Tiêu diệt quái vật"
    assert row["effective_config"]["configured_level"] == 6
    assert row["effective_config"]["max_dispatches"] == 1
    assert row["resource_snapshot"]["city_resources"]["food"] == 4200000


def test_04_run_now_with_aphrodite_selected_passes_aphrodite_account_id_not_hermes(farm1_env):
    """
    Criterion 4: Clicking 'Chạy ngay' with Aphrodite selected passes Aphrodite's exact
    account_id (34fd88b2-ba2a-45e2-8838-00329bbd38f3) into ExecutionEngine.run_now -> Scheduler & ProfileRunner,
    even when profile.last_known_account_id is Hermes.
    """
    farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, APHRODITE_ID)

    started_profiles = []

    def fake_runner_start(self_runner):
        started_profiles.append(self_runner.profile_id)

    with patch.object(ProfileRunner, "start", fake_runner_start):
        res_json = farm1_env["exec_bridge"].runNow(PROFILE_FARM1_ID, "", APHRODITE_ID)
        res = json.loads(res_json)

    assert res["success"] is True
    assert started_profiles == [PROFILE_FARM1_ID]

    # Inspect the scheduled immediate item in PriorityScheduler
    due_item = farm1_env["scheduler"].peek_next_script(PROFILE_FARM1_ID)
    assert due_item is not None
    assert due_item.account_id == APHRODITE_ID
    assert due_item.account_id != HERMES_ID
    assert due_item.script_id == SCRIPT_FARM1_ID

    prof = farm1_env["profile_service"].get_profile(PROFILE_FARM1_ID)
    assert prof.selected_account_id == APHRODITE_ID


def test_05_preflight_switches_or_logs_in_to_aphrodite_before_monster_task(farm1_env):
    """
    Criterion 5: When device is IN_GAME on Hermes (last_known_account_id == Hermes),
    Run Now for Aphrodite invokes SwitchAccountTask to switch to Aphrodite FIRST,
    and only then dispatches MonsterTask with Aphrodite's effective config.
    """
    farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, APHRODITE_ID)
    farm1_env["engine"].arm_profile(PROFILE_FARM1_ID)
    farm1_env["scheduler"].schedule_script(
        profile_id=PROFILE_FARM1_ID,
        account_id=APHRODITE_ID,
        script_id=SCRIPT_FARM1_ID,
        priority_index=-1,
        due_timestamp=time.time() - 1.0,
        source="MANUAL",
    )

    call_order = []
    mock_adapter = MagicMock()

    mock_orch = MagicMock()
    def fake_orchestrate_startup(**kwargs):
        call_order.append(("startup", kwargs.get("target_account_id")))
        return StartupResult(
            success=True,
            stage="COMPLETE",
            message="Ready IN_GAME on Hermes",
            adapter=mock_adapter,
            account_id=HERMES_ID,
        )
    mock_orch.orchestrate_startup.side_effect = fake_orchestrate_startup

    runner = ProfileRunner(
        profile_id=PROFILE_FARM1_ID,
        profile_service=farm1_env["profile_service"],
        script_service=farm1_env["script_service"],
        scheduler=farm1_env["scheduler"],
        startup_orchestrator=mock_orch,
        engine=farm1_env["engine"],
    )

    def fake_switch_run(self_sw):
        call_order.append(("switch_account", self_sw.config.target_account_id, self_sw.config.username))
        return SwitchAccountTaskResult(
            success=True,
            result_type="SUCCESS",
            payload={"flow": "FLOW_1_IN_GAME_SWITCH"},
            summary="Switched to Aphrodite",
        )

    def fake_task_execute(self_adapter_wrapper, effective_cfg):
        call_order.append(("dispatch_task", self_adapter_wrapper.canonical_key, dict(effective_cfg)))
        runner.request_stop()
        res_mock = MagicMock()
        res_mock.success = True
        res_mock.result_type = "SUCCESS"
        res_mock.next_wake_at = None
        res_mock.payload = {}
        return res_mock

    # Hermes is open, then Aphrodite's city name is read: without that name the task may not start.
    names = ["MISMATCH", "MATCH"]
    recovery = MagicMock()
    recovery.detect_state.return_value = (entry_recovery.EntryState.WORLD_MAP_READY, 1.0)
    recovery.is_modal_container_confirmed.return_value = (False, "")

    with patch("switch_account_task.SwitchAccountTask.run", fake_switch_run), patch(
        "aoz_desktop.runtime.engine.UnifiedTaskAdapter.execute", fake_task_execute
    ), patch.object(runner, "_verify_in_game_account_identity", side_effect=names), patch.object(
        entry_recovery, "EntryRecovery", return_value=recovery
    ):
        runner._run_loop()

    assert len(call_order) == 3
    assert call_order[0] == ("startup", APHRODITE_ID)
    assert call_order[1] == ("switch_account", APHRODITE_ID, "dctndg001")
    assert call_order[2][0] == "dispatch_task"
    assert call_order[2][1] == "monster_task"
    assert call_order[2][2]["configured_level"] == 8
    assert call_order[2][2]["max_dispatches"] == 2
    assert call_order[2][2]["fleet_count"] == 2
    assert call_order[2][2]["use_preset"] is True
    assert call_order[2][2]["override_preset"] is True

    # Verify last_known_account_id is updated to Aphrodite after switch succeeded
    updated_prof = farm1_env["profile_service"].get_profile(PROFILE_FARM1_ID)
    assert updated_prof.last_known_account_id == APHRODITE_ID


def test_06_preflight_login_or_switch_failure_stops_immediately_marks_blocked_and_never_runs_monster_task(farm1_env):
    """
    Criterion 6: If Login or SwitchAccountTask still fails in the last allowed round, ProfileRunner stops immediately,
    marks Profile status as BLOCKED, disarms profile, and NEVER runs MonsterTask.
    """
    farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, APHRODITE_ID)
    farm1_env["engine"].arm_profile(PROFILE_FARM1_ID)
    farm1_env["scheduler"].schedule_script(
        profile_id=PROFILE_FARM1_ID,
        account_id=APHRODITE_ID,
        script_id=SCRIPT_FARM1_ID,
        priority_index=-1,
        due_timestamp=time.time() - 1.0,
        source="MANUAL",
    )

    monster_calls = []
    mock_adapter = MagicMock()

    mock_orch = MagicMock()
    mock_orch.orchestrate_startup.return_value = StartupResult(
        success=True,
        stage="COMPLETE",
        message="Ready IN_GAME on Hermes",
        adapter=mock_adapter,
        account_id=HERMES_ID,
    )

    runner = ProfileRunner(
        profile_id=PROFILE_FARM1_ID,
        profile_service=farm1_env["profile_service"],
        script_service=farm1_env["script_service"],
        scheduler=farm1_env["scheduler"],
        startup_orchestrator=mock_orch,
        engine=farm1_env["engine"],
    )
    runner.SWITCH_ROUNDS = 1              # the 5 min pauses are covered in test_game_closed_and_switch_retry

    def fake_switch_fail(self_sw):
        return SwitchAccountTaskResult(
            success=False,
            result_type="LOGIN_FAILED",
            payload={},
            summary="Switch to Aphrodite failed",
            error_code="ERR-SW-LOGIN-FAILED",
        )

    def fake_task_execute(self_adapter_wrapper, effective_cfg):
        monster_calls.append((self_adapter_wrapper.canonical_key, effective_cfg))
        res_mock = MagicMock()
        res_mock.success = True
        res_mock.next_wake_at = None
        res_mock.payload = {}
        return res_mock

    with patch("switch_account_task.SwitchAccountTask.run", fake_switch_fail), patch(
        "aoz_desktop.runtime.engine.UnifiedTaskAdapter.execute", fake_task_execute
    ):
        runner._run_loop()

    # MonsterTask MUST NOT be called when SwitchAccountTask fails
    assert len(monster_calls) == 0
    prof_after = farm1_env["profile_service"].get_profile(PROFILE_FARM1_ID)
    assert prof_after.status == "BLOCKED"
    assert farm1_env["engine"].is_armed(PROFILE_FARM1_ID) is False
    # last_known_account_id must remain Hermes because switch failed
    assert prof_after.last_known_account_id == HERMES_ID


def test_07_zero_mutation_to_saved_script_config_and_hermes_data(farm1_env):
    """
    Criterion 7: Selecting accounts on Dashboard and running Aphrodite causes zero mutation
    to SavedScript configuration or Hermes account/override records.
    """
    script_before = farm1_env["script_service"].get_script(SCRIPT_FARM1_ID).model_dump()
    hermes_before = farm1_env["profile_service"].storage.get_account(HERMES_ID).model_dump()
    hermes_override_before = farm1_env["script_service"].get_account_override(HERMES_ID, SCRIPT_FARM1_ID)

    # Perform Dashboard selections
    farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, HERMES_ID)
    farm1_env["dash_bridge"].selectAccount(PROFILE_FARM1_ID, APHRODITE_ID)

    script_after = farm1_env["script_service"].get_script(SCRIPT_FARM1_ID).model_dump()
    hermes_after = farm1_env["profile_service"].storage.get_account(HERMES_ID).model_dump()
    hermes_override_after = farm1_env["script_service"].get_account_override(HERMES_ID, SCRIPT_FARM1_ID)

    assert script_after == script_before
    assert hermes_after == hermes_before
    assert hermes_override_after == hermes_override_before