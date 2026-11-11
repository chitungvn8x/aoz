"""
Test Script Delete Stale State Fix and Synchronous Lifecycle.

Validates:
- Test 1 (Normal delete): deleteScriptSafe returns {"success": True, "status": "DELETED"},
  emits scriptsChanged, and removes script from storage.
- Test 2 (Delete already-absent): deleteScriptSafe on absent ID returns {"success": True, "status": "ALREADY_ABSENT"},
  emits scriptsChanged, and causes no collateral data loss.
- Test 3 (Double delete): Consecutive calls return DELETED then ALREADY_ABSENT, no crash/exception.
- Test 4 (Delete last script): Storage becomes empty, frontend resets to empty selection.
- Test 5 (Restart persistence): App restart simulation (EncryptedLocalStorage reload from disk)
  confirms deleted script remains gone.
- Test 6 (Real backend error): Mocked exception returns {"success": False, "status": "ERROR"} safely.
- Test 7 (Idempotent forceDeleteScript): forceDeleteScript on absent script emits scriptsChanged and returns True.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.bridge.aoz_bridge import ScriptBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_sync_test_")
    storage_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def script_service(temp_storage):
    registry = TaskRegistry()
    return ScriptService(temp_storage, registry)


@pytest.fixture
def script_bridge(script_service):
    bridge = ScriptBridge(script_service)
    return bridge


def test_normal_delete_script_safe(script_bridge, script_service):
    """Test 1: Normal delete - deleteScriptSafe returns DELETED, emits scriptsChanged, and removes from storage."""
    s = script_service.create_script("Daily Farm Routine", "USER")
    script_id = s.id

    signal_received = []
    script_bridge.scriptsChanged.connect(lambda: signal_received.append(True))

    raw_res = script_bridge.deleteScriptSafe(script_id)
    res = json.loads(raw_res)

    assert res["success"] is True
    assert res["status"] == "DELETED"
    assert res["script_id"] == script_id
    assert res["message"] == "Đã xóa vĩnh viễn Kịch bản!"
    assert len(signal_received) == 1
    assert script_service.get_script(script_id) is None


def test_delete_already_absent_script_safe(script_bridge, script_service):
    """Test 2: Delete already-absent - returns ALREADY_ABSENT, emits scriptsChanged, no collateral data loss."""
    # Create another script to verify no collateral loss
    keep = script_service.create_script("Keep Alive Routine", "USER")

    signal_received = []
    script_bridge.scriptsChanged.connect(lambda: signal_received.append(True))

    ghost_id = "non-existent-script-uuid"
    raw_res = script_bridge.deleteScriptSafe(ghost_id)
    res = json.loads(raw_res)

    assert res["success"] is True
    assert res["status"] == "ALREADY_ABSENT"
    assert res["script_id"] == ghost_id
    assert res["message"] == "Kịch bản đã được xóa trước đó. Danh sách đã được cập nhật."
    assert len(signal_received) == 1

    # Verify existing script is completely unharmed
    surviving = script_service.get_script(keep.id)
    assert surviving is not None
    assert surviving.name == "Keep Alive Routine"


def test_double_delete_script_safe(script_bridge, script_service):
    """Test 3: Double delete - consecutive calls return DELETED then ALREADY_ABSENT without exception."""
    s = script_service.create_script("Double Delete Target", "USER")
    script_id = s.id

    signal_received = []
    script_bridge.scriptsChanged.connect(lambda: signal_received.append(True))

    # First call -> DELETED
    res1 = json.loads(script_bridge.deleteScriptSafe(script_id))
    assert res1["success"] is True
    assert res1["status"] == "DELETED"
    assert len(signal_received) == 1

    # Second call -> ALREADY_ABSENT
    res2 = json.loads(script_bridge.deleteScriptSafe(script_id))
    assert res2["success"] is True
    assert res2["status"] == "ALREADY_ABSENT"
    assert len(signal_received) == 2


def test_delete_last_script_safe_and_frontend_reset(script_bridge, script_service):
    """Test 4: Delete last script - storage becomes empty and frontend state simulation resets."""
    s = script_service.create_script("Sole Script", "USER")
    script_id = s.id

    # Simulated frontend state tracking
    frontend_state = {
        "selectedScriptId": script_id,
        "selectedScript": script_service.get_script(script_id).to_dict(),
        "scriptCount": 1,
    }

    def simulate_frontend_handle_result(res):
        if res.get("status") in ("ALREADY_ABSENT", "DELETED") or res.get("success"):
            frontend_state["selectedScriptId"] = None
            frontend_state["selectedScript"] = None
            frontend_state["scriptCount"] = len(json.loads(script_bridge.getScripts()))

    res = json.loads(script_bridge.deleteScriptSafe(script_id))
    simulate_frontend_handle_result(res)

    assert res["success"] is True
    assert frontend_state["selectedScriptId"] is None
    assert frontend_state["selectedScript"] is None
    assert frontend_state["scriptCount"] == 0
    assert len(script_service.list_scripts()) == 0


def test_restart_persistence_deleted_script(temp_storage, script_service):
    """Test 5: Restart persistence - reloading storage from disk confirms deleted script remains gone."""
    bridge = ScriptBridge(script_service)
    s1 = script_service.create_script("Persistent A", "USER")
    s2 = script_service.create_script("To Be Deleted", "USER")

    res = json.loads(bridge.deleteScriptSafe(s2.id))
    assert res["status"] == "DELETED"

    # Simulate app restart by instantiating new storage pointing to the same file
    storage_path = temp_storage.storage_path
    restarted_storage = EncryptedLocalStorage(storage_path=storage_path)
    restarted_service = ScriptService(restarted_storage, TaskRegistry())

    assert restarted_service.get_script(s2.id) is None
    assert restarted_service.get_script(s1.id) is not None
    assert len(restarted_service.list_scripts()) == 1


def test_backend_error_handling_script_safe(script_bridge, script_service):
    """Test 6: Real backend error - mocked exception returns {"success": False, "status": "ERROR"} safely."""
    s = script_service.create_script("Error Test Script", "USER")
    script_id = s.id

    with patch.object(script_service, "delete_script", side_effect=IOError("Disk write failure")):
        raw_res = script_bridge.deleteScriptSafe(script_id)
        res = json.loads(raw_res)

        assert res["success"] is False
        assert res["status"] == "ERROR"
        assert res["script_id"] == script_id
        assert "Disk write failure" in res["error"]


def test_idempotent_force_delete_script(script_bridge, script_service):
    """Test 7: Idempotent forceDeleteScript - calling on absent script emits scriptsChanged and returns True."""
    signal_received = []
    script_bridge.scriptsChanged.connect(lambda: signal_received.append(True))

    ghost_id = "ghost-script-force-delete"
    result = script_bridge.forceDeleteScript(ghost_id)

    assert result is True
    assert len(signal_received) == 1

