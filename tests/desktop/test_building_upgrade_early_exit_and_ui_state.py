"""Tests for Building Upgrade Early Exit, Task Localization, and UI State Transitions."""

import sys
from pathlib import Path
import time
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

# Ensure AOZ_DEVICE_ISOLATION is first in sys.path
ISOLATION_DIR = Path("d:/Automation AI Tool/AOZ_DEVICE_ISOLATION").resolve()
if str(ISOLATION_DIR) not in sys.path:
    sys.path.insert(0, str(ISOLATION_DIR))

# Remove any previously cached aoz_desktop modules from other workspaces
for mod_name in list(sys.modules.keys()):
    if mod_name.startswith("aoz_desktop") or mod_name.startswith("building_upgrade_task"):
        del sys.modules[mod_name]

from aoz_desktop.bridge.aoz_bridge import TASK_TITLE_MAP, build_dashboard_data
from aoz_desktop.core.models import FarmAccount, Profile, Device
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import TaskRegistry, get_available_tasks, FALLBACK_SCHEMAS
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from building_upgrade_task import (
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeState,
    BuildingUpgradeTask,
    CandidateBuilding,
)


@pytest.fixture
def mock_storage(tmp_path):
    storage_path = tmp_path / "test_storage.enc"
    storage = EncryptedLocalStorage(str(storage_path), machine_id="test_early_exit")
    return storage


def test_issue_2_task_title_map_localization():
    """Verify building_upgrade_task maps to Vietnamese 'Nâng cấp công trình' in TASK_TITLE_MAP."""
    assert "building_upgrade_task" in TASK_TITLE_MAP
    assert TASK_TITLE_MAP["building_upgrade_task"] == "Nâng cấp công trình"
    assert "building_upgrade" in TASK_TITLE_MAP
    assert TASK_TITLE_MAP["building_upgrade"] == "Nâng cấp công trình"


def test_issue_2_task_registry_metadata():
    """Verify task metadata catalog provides correct localized name."""
    tasks = get_available_tasks()
    bu_task = next((t for t in tasks if t.key == "building_upgrade_task"), None)
    assert bu_task is not None
    assert bu_task.name_vi == "Nâng cấp công trình"


def test_issue_3_default_dependency_policy():
    """Verify default dependency_policy in config and task adapter is AUTO_UPGRADE_DEPENDENCY."""
    cfg = BuildingUpgradeConfig()
    assert cfg.dependency_policy == "AUTO_UPGRADE_DEPENDENCY"

    # Schema in task registry
    assert "dependency_policy" in FALLBACK_SCHEMAS["building_upgrade_task"]
    assert FALLBACK_SCHEMAS["building_upgrade_task"]["dependency_policy"]["default"] == "AUTO_UPGRADE_DEPENDENCY"


def test_issue_3_task_adapter_passes_auto_upgrade_dependency():
    """Verify UnifiedTaskAdapter passes AUTO_UPGRADE_DEPENDENCY by default."""
    adapter = UnifiedTaskAdapter(task_key="building_upgrade_task", adapter=MagicMock())
    with patch("building_upgrade_task.BuildingUpgradeTask.run", return_value=BuildingUpgradeResult.SUCCESS):
        res = adapter.execute({})
        assert res.success is True
        assert adapter._task_instance.config.dependency_policy == "AUTO_UPGRADE_DEPENDENCY"


def test_safe_stop_before_confirm_records_duration_and_never_clicks_confirm():
    """The live-verification stop point must exit after all pre-confirm gates."""
    mock_adapter = MagicMock()
    mock_adapter.target_width = 400
    mock_adapter.norm_height = 822
    progress = []
    task = BuildingUpgradeTask(
        adapter=mock_adapter,
        config=BuildingUpgradeConfig(
            target_building="building_oil_refinery",
            use_resources=False,
            safe_stop_before_confirm=True,
        ),
        on_progress=lambda step, message: progress.append((step, message)),
    )
    frame = np.zeros((822, 400, 3), dtype=np.uint8)
    candidate = CandidateBuilding(
        candidate_id="oil_refinery_safe_stop",
        norm_x=.5,
        norm_y=.5,
        screen_x=200,
        screen_y=411,
        confidence=.95,
        pass_index=0,
        building_type="building_oil_refinery",
    )

    with patch.object(task, "_capture_screen", return_value=frame), \
         patch.object(task, "_normalize_entry_state", return_value=(True, "MAIN_CITY", frame)), \
         patch.object(task, "_detect_queue_status", side_effect=[
             ("IDLE", "10:00", {"reason": "ok"}),
             ("IDLE", "10:00", {"reason": "ok"}),
         ]), \
         patch.object(task, "reset_to_main_zone", return_value=True), \
         patch.object(task.navigator, "navigate_to_zone", return_value=True), \
         patch.object(task.scanner, "scan_current_view", return_value=[candidate]), \
         patch.object(task, "_evaluate_candidate", return_value=(True, BuildingUpgradeResult.SUCCESS)), \
         patch.object(task, "read_upgrade_duration", return_value=18000), \
         patch.object(task, "_handle_resource_guard", return_value=BuildingUpgradeResult.SUCCESS), \
         patch.object(task, "_match_landmark", return_value=(.7, .85, .95)), \
         patch.object(task, "_click_norm", return_value=True) as click_mock, \
         patch.object(task, "_safe_close_panel", return_value=True) as close_mock:
        result = task.run()

    assert result is BuildingUpgradeResult.SAFE_STOP_BEFORE_CONFIRM
    assert task._state == BuildingUpgradeState.SAFE_STOP_BEFORE_CONFIRM
    assert task._duration_seconds == 18000
    assert task._construction_started_at is None
    assert task._building_due_at is None
    assert task._confirm_clicks == 0
    click_mock.assert_not_called()
    close_mock.assert_called_once_with(frame)
    assert task.last_result().payload["building_due_at"] is None
    steps = [s for s, _ in progress]
    assert "PRE_CONFIRM_CHECK" in steps
    assert "READY_TO_CONFIRM" in steps
    assert "UPGRADE_CONFIRMED" not in steps
    assert progress[-1] == (
        "SAFE_STOP_BEFORE_CONFIRM",
        "[SAFE_STOP_BEFORE_CONFIRM] Safe stop reached before Upgrade Confirm. "
        "Duration: 18000s. Terminating safely without clicking Confirm.",
    )


def test_task_adapter_passes_safe_stop_before_confirm():
    adapter = UnifiedTaskAdapter(task_key="building_upgrade_task", adapter=MagicMock())
    with patch("building_upgrade_task.BuildingUpgradeTask.run", return_value=BuildingUpgradeResult.SUCCESS):
        result = adapter.execute({"safe_stop_before_confirm": True})
    assert result.success is True
    assert adapter._task_instance.config.safe_stop_before_confirm is True


def test_issue_1_build_dashboard_data_during_startup_orchestration(mock_storage):
    """Verify build_dashboard_data marks runner active during startup/account verification."""
    prof = Profile(
        id="profile_phone_06",
        name="Farm_Phone_06",
        device_type="PHONE",
        device_id="R58M3717TZZ",
        resolution="1080x2400",
        dpi=420,
        status="RUNNING",
        is_connected=True,
    )
    mock_storage.save_profile(prof)
    mock_storage.save_device(Device(
        device_id="R58M3717TZZ",
        device_type="PHONE",
        display_name="Farm_Phone_06",
        status="ONLINE",
        profile_id="profile_phone_06",
        resolution="1080x2400",
        dpi=420,
    ))
    acc = FarmAccount(
        id="acc_phone_06",
        profile_id="profile_phone_06",
        account_name="Aphrodite",
        username="phone06",
        encrypted_password="pwd",
    )
    mock_storage.save_account(acc)

    prof_service = ProfileService(mock_storage)
    script_service = ScriptService(mock_storage, registry=TaskRegistry())

    mock_engine = MagicMock()
    mock_engine.is_armed.return_value = True

    mock_runner = MagicMock()
    mock_runner.isRunning.return_value = True
    mock_runner._is_starting_up = True
    mock_runner._is_executing_script = False
    mock_runner._current_task_name = None
    mock_runner._current_task_key = None
    mock_runner.current_task = None
    mock_runner.current_script = None
    mock_engine._runners = {"profile_phone_06": mock_runner}

    data = build_dashboard_data(prof_service, script_service, mock_engine)
    rows = data.get("rows", [])
    assert len(rows) == 1
    row = rows[0]

    # Must be RUNNING, not IDLE or offline
    assert row["bot_status"] == "RUNNING"
    assert row["state"] == "running"
    # Current task name reflects account/connection checking
    assert row["current_task_name"] == "Đang kiểm tra tài khoản & kết nối"


def test_issue_3_recon_center_auto_upgrade_dependency_flow():
    """Verify building_upgrade_task with AUTO_UPGRADE_DEPENDENCY continues past prerequisite leaf."""
    mock_adapter = MagicMock()
    mock_adapter.target_width = 400
    mock_adapter.norm_height = 822

    config = BuildingUpgradeConfig(
        target_building="building_recon_center",
        dependency_policy="AUTO_UPGRADE_DEPENDENCY",
        max_dependency_depth=3,
    )
    task = BuildingUpgradeTask(adapter=mock_adapter, config=config)

    dummy_frame = np.zeros((822, 400, 3), dtype=np.uint8)
    candidate = CandidateBuilding(
        candidate_id="recon_cand_1",
        norm_x=0.5,
        norm_y=0.5,
        screen_x=200,
        screen_y=411,
        confidence=0.9,
        pass_index=0,
        building_type="building_recon_center",
    )

    with patch.object(task, "_capture_screen", return_value=dummy_frame), \
         patch.object(task, "_normalize_entry_state", return_value=(True, "MAIN_CITY", dummy_frame)), \
         patch.object(task, "_detect_queue_status", side_effect=[
             ("IDLE", "10:00", {"reason": "ok"}),   # Initial entry
             ("IDLE", "10:00", {"reason": "ok"}),   # Leaf check
             ("BUSY", None, {"reason": "busy"}),    # Post confirm
         ]), \
         patch.object(task, "reset_to_main_zone", return_value=True), \
         patch.object(task.navigator, "navigate_to_zone", return_value=True), \
         patch.object(task.scanner, "scan_current_view", return_value=[candidate]), \
         patch.object(task, "_evaluate_candidate", return_value=(True, BuildingUpgradeResult.SUCCESS)), \
         patch.object(task, "read_upgrade_duration", return_value=18000), \
         patch.object(task, "_handle_resource_guard", return_value=BuildingUpgradeResult.SUCCESS), \
         patch.object(task, "_match_landmark", return_value=(0.7, 0.85, 0.95)), \
         patch.object(task, "_click_norm", return_value=True), \
         patch.object(task, "check_and_send_alliance_help", return_value=("SUCCESS", (0.5, 0.5))):

        res = task.run()
        assert res == BuildingUpgradeResult.SUCCESS
        assert task._duration_seconds == 18000
        assert task._building_due_at is not None
        assert task._building_due_at >= time.time() + 17990
