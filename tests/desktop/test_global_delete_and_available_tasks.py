"""
Test Suite for Global Delete State Sync and Available Task Single Column Layout.

Validates:
- Test A (Delete Profile): Create sample profile, call deleteProfileSafe -> DELETED, emits profilesChanged,
  profile disappears from storage. Restart storage confirms deletion persistence.
- Test B (Delete Profile BLOCKED): Profile with status="RUNNING" or is_running=True -> deleteProfileSafe
  returns {"success": False, "status": "BLOCKED"} and does not delete profile.
- Test C (Delete Account): Create account, call deleteFarmAccountSafe -> DELETED, account disappears from storage.
- Test D (Delete Script): Create script, call deleteScriptSafe -> DELETED, script disappears from storage.
- Test E (Remove Script from Profile): Create profile override, call removeProfileScriptSafe -> DELETED,
  override disappears from storage.
- Test F (Remove Script from Account): Create account override, call removeAccountScriptSafe -> DELETED,
  override disappears from storage.
- Test G (ALREADY_ABSENT reconciliation): Calling deleteProfileSafe, deleteFarmAccountSafe,
  removeProfileScriptSafe, removeAccountScriptSafe with non-existent IDs returns status: "ALREADY_ABSENT",
  emits sync signal, raises no exception, causes no collateral data loss.
- Test H (Available Tasks Single Column & Auto-Hide):
  - Validates index.html and app.css: #available-tasks-grid is single column flex-direction: column (no repeat(2, 1fr)).
  - Validates renderAvailableTasksWarehouse in app.js: filters out tasks already present in selectedScript.tasks.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import ProfileScriptOverride, AccountScriptOverride
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_global_del_test_")
    storage_path = os.path.join(temp_dir, "test_global_del_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def script_service(temp_storage):
    registry = TaskRegistry()
    return ScriptService(temp_storage, registry)


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


@pytest.fixture
def script_bridge(script_service):
    return ScriptBridge(script_service)


def test_a_delete_profile_safe_and_restart_persistence(temp_storage, profile_service, profile_bridge):
    """Test A: deleteProfileSafe returns DELETED, emits profilesChanged, profile deleted, persists on restart."""
    p = profile_service.create_profile(
        name="Device A",
        device_type="LDPLAYER",
        device_id="emulator-5554",
    )
    profile_id = p.id
    assert profile_service.get_profile(profile_id) is not None

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    res_raw = profile_bridge.deleteProfileSafe(profile_id)
    res = json.loads(res_raw)

    assert res["success"] is True
    assert res["status"] == "DELETED"
    assert len(signals) == 1
    assert profile_service.get_profile(profile_id) is None

    # Restart storage simulation
    restarted_storage = EncryptedLocalStorage(storage_path=temp_storage.storage_path)
    restarted_service = ProfileService(restarted_storage)
    assert restarted_service.get_profile(profile_id) is None


def test_b_delete_profile_blocked_when_running(profile_service, profile_bridge):
    """Test B: Profile with status='RUNNING' or is_running=True returns BLOCKED and is not deleted."""
    # Case 1: status == 'RUNNING'
    p1 = profile_service.create_profile(name="Running Device 1", device_id="emu-1")
    p1.status = "RUNNING"
    profile_service.storage.save_profile(p1)

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    res1 = json.loads(profile_bridge.deleteProfileSafe(p1.id))
    assert res1["success"] is False
    assert res1["status"] == "BLOCKED"
    assert "RUNNING" in res1["reason"]
    assert profile_service.get_profile(p1.id) is not None
    assert len(signals) == 0

    # Case 2: is_running flag detected via duck-typing or mock
    p2 = profile_service.create_profile(name="Running Device 2", device_id="emu-2")
    p2_id = p2.id
    from unittest.mock import patch, MagicMock
    mock_p2 = MagicMock()
    mock_p2.status = "IDLE"
    mock_p2.is_running = True

    with patch.object(profile_service, "get_profile", return_value=mock_p2):
        res2 = json.loads(profile_bridge.deleteProfileSafe(p2_id))
        assert res2["success"] is False
        assert res2["status"] == "BLOCKED"
        assert len(signals) == 0

    assert profile_service.get_profile(p2_id) is not None


def test_c_delete_account_safe(profile_service, profile_bridge):
    """Test C: deleteFarmAccountSafe returns DELETED, emits profilesChanged, account removed from storage."""
    p = profile_service.create_profile(name="Profile With Account", device_id="emu-acc")
    acc = profile_service.add_farm_account(
        profile_id=p.id,
        account_name="Farm Acc 1",
        username="farm1@aoz.local",
        password_plain="Secret123"
    )
    acc_id = acc.id
    assert profile_service.storage.get_account(acc_id) is not None

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    res_raw = profile_bridge.deleteFarmAccountSafe(acc_id)
    res = json.loads(res_raw)

    assert res["success"] is True
    assert res["status"] == "DELETED"
    assert len(signals) == 1
    assert profile_service.storage.get_account(acc_id) is None


def test_d_delete_script_safe(script_service, script_bridge):
    """Test D: deleteScriptSafe returns DELETED, emits scriptsChanged, script removed from storage."""
    s = script_service.create_script("Script To Delete", "USER")
    script_id = s.id
    assert script_service.get_script(script_id) is not None

    signals = []
    script_bridge.scriptsChanged.connect(lambda: signals.append(True))

    res_raw = script_bridge.deleteScriptSafe(script_id)
    res = json.loads(res_raw)

    assert res["success"] is True
    assert res["status"] == "DELETED"
    assert len(signals) == 1
    assert script_service.get_script(script_id) is None


def test_e_remove_profile_script_safe(profile_service, profile_bridge, script_service):
    """Test E: removeProfileScriptSafe returns DELETED, emits profilesChanged, override removed."""
    p = profile_service.create_profile(name="Device Override", device_id="emu-ovr")
    s = script_service.create_script("Override Script", "USER")

    # Save profile override
    ovr = ProfileScriptOverride(
        profile_id=p.id,
        script_id=s.id,
        enabled=True,
        priority_index=1,
        schedule_mode="INTERVAL"
    )
    profile_service.storage.save_profile_override(ovr)
    assert profile_service.get_profile_override(p.id, s.id) is not None

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    res_raw = profile_bridge.removeProfileScriptSafe(p.id, s.id)
    res = json.loads(res_raw)

    assert res["success"] is True
    assert res["status"] == "DELETED"
    assert len(signals) == 1
    assert profile_service.get_profile_override(p.id, s.id) is None


def test_f_remove_account_script_safe(profile_service, profile_bridge, script_service):
    """Test F: removeAccountScriptSafe returns DELETED, emits profilesChanged, override removed."""
    p = profile_service.create_profile(name="Dev Acc Ovr", device_id="emu-acc-ovr")
    acc = profile_service.add_farm_account(
        profile_id=p.id,
        account_name="Acc Ovr",
        username="accovr@aoz.local",
        password_plain="Secret123"
    )
    s = script_service.create_script("Acc Script", "USER")

    # Save account override
    acc_ovr = AccountScriptOverride(
        account_id=acc.id,
        script_id=s.id,
        enabled=True,
        priority_index=2,
        schedule_mode="CRON"
    )
    profile_service.storage.save_override(acc_ovr)
    assert profile_service.storage.get_override(acc.id, s.id) is not None

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    res_raw = profile_bridge.removeAccountScriptSafe(acc.id, s.id)
    res = json.loads(res_raw)

    assert res["success"] is True
    assert res["status"] == "DELETED"
    assert len(signals) == 1
    assert profile_service.storage.get_override(acc.id, s.id) is None


def test_g_already_absent_reconciliation(profile_service, profile_bridge, script_service, script_bridge):
    """Test G: All *Safe delete/remove methods on non-existent IDs return ALREADY_ABSENT, emit signal, no collateral loss."""
    # Create baseline real entities to verify zero collateral loss
    p_real = profile_service.create_profile(name="Real Profile", device_id="emu-real")
    acc_real = profile_service.add_farm_account(
        profile_id=p_real.id,
        account_name="Real Acc",
        username="real@aoz.local",
        password_plain="Pass123"
    )
    s_real = script_service.create_script("Real Script", "USER")

    # 1. Profile delete on ghost ID
    p_signals = []
    profile_bridge.profilesChanged.connect(lambda: p_signals.append(True))
    res_p = json.loads(profile_bridge.deleteProfileSafe("ghost-profile-id"))
    assert res_p["success"] is True
    assert res_p["status"] == "ALREADY_ABSENT"
    assert len(p_signals) == 1

    # 2. Account delete on ghost ID
    res_acc = json.loads(profile_bridge.deleteFarmAccountSafe("ghost-account-id"))
    assert res_acc["success"] is True
    assert res_acc["status"] == "ALREADY_ABSENT"
    assert len(p_signals) == 2

    # 3. Profile override remove on ghost ID
    res_povr = json.loads(profile_bridge.removeProfileScriptSafe(p_real.id, "ghost-script-id"))
    assert res_povr["success"] is True
    assert res_povr["status"] == "ALREADY_ABSENT"
    assert len(p_signals) == 3

    # 4. Account override remove on ghost ID
    res_aovr = json.loads(profile_bridge.removeAccountScriptSafe(acc_real.id, "ghost-script-id"))
    assert res_aovr["success"] is True
    assert res_aovr["status"] == "ALREADY_ABSENT"
    assert len(p_signals) == 4

    # 5. Script delete on ghost ID
    s_signals = []
    script_bridge.scriptsChanged.connect(lambda: s_signals.append(True))
    res_s = json.loads(script_bridge.deleteScriptSafe("ghost-script-id"))
    assert res_s["success"] is True
    assert res_s["status"] == "ALREADY_ABSENT"
    assert len(s_signals) == 1

    # Verify real entities remain 100% intact
    assert profile_service.get_profile(p_real.id) is not None
    assert profile_service.storage.get_account(acc_real.id) is not None
    assert script_service.get_script(s_real.id) is not None


def test_h_available_tasks_single_column_and_auto_hide():
    """Test H: Available tasks layout is single column vertical flex and app.js auto-hides present tasks."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    index_html_path = os.path.join(repo_root, "aoz_desktop", "web", "index.html")
    app_css_path = os.path.join(repo_root, "aoz_desktop", "web", "styles", "app.css")
    app_js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "app.js")

    with open(index_html_path, "r", encoding="utf-8") as f:
        html_content = f.read()

    with open(app_css_path, "r", encoding="utf-8") as f:
        css_content = f.read()

    with open(app_js_path, "r", encoding="utf-8") as f:
        js_content = f.read()

    # 1. Check index.html container for #available-tasks-grid has flex-direction: column
    assert 'id="available-tasks-grid"' in html_content
    # Confirm index.html defines column flex styling on available-tasks-grid
    assert 'display: flex; flex-direction: column; gap: 8px;' in html_content

    # 2. Check app.css for #available-tasks-grid has display: flex, flex-direction: column
    assert '#available-tasks-grid' in css_content
    assert 'flex-direction: column;' in css_content
    # Ensure obsolete 2-column grid is NOT used on #available-tasks-grid
    assert 'grid-template-columns: repeat(2, 1fr)' not in css_content

    # 3. Check .available-task-row styles in app.css (single column row layout)
    assert '.available-task-row' in css_content

    # 4. Check app.js renderAvailableTasksWarehouse has auto-hide mechanism
    assert 'renderAvailableTasksWarehouse' in js_content
    assert 'currentScriptTasks' in js_content
    assert 'currentScriptTasks.has(task.key)' in js_content
    assert 'AOZApp.addTaskToCurrentScript' in js_content

