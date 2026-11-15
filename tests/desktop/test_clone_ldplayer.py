"""
Test Suite for LDPlayer Instance Cloning Returncode Toleration and Progress Tracking.

Validates:
1. clone_ldplayer_instance tolerates returncode != 0 (e.g. rc=4 from LDPlayer 9)
   when the target instance is verified to exist in ldconsole list2.
2. clone_ldplayer_instance emits progress callbacks properly.
3. ProfileBridge.cloneLdplayerInstance handles returncode=4 + list2 success,
   creates new profile, and reaches 100% progress.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.device_factory import DeviceAdapterFactory
from aoz_desktop.services.device_discovery_service import DeviceDescriptor, DeviceKind, ConnectionState


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_clone_test_")
    storage_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


def test_clone_ldplayer_tolerates_rc_4_when_instance_present_in_list2():
    """Test 1: clone_ldplayer_instance succeeds even if rc=4 when list2 confirms instance exists."""
    progress_ticks = []
    def on_tick(pct, msg):
        progress_ticks.append((pct, msg))

    mock_copy_proc = subprocess.CompletedProcess(
        args=["ldconsole", "copy"],
        returncode=4,
        stdout="",
        stderr=""
    )

    # Mock list2 finding the newly created cloned instance
    mock_new_desc = DeviceDescriptor(
        device_id="emulator-5558",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Farm Clone 02",
        serial="emulator-5558",
        adb_state="device",
        instance_name="Farm Clone 02",
        is_running=False,
        resolution="540x960",
        dpi=240,
        connection_state=ConnectionState.READY,
    )

    with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value=r"C:\Fake\ldconsole.exe"), \
         patch("os.path.isfile", return_value=True), \
         patch("subprocess.run", return_value=mock_copy_proc), \
         patch("aoz_desktop.services.device_discovery_service.DeviceDiscoveryService.discover_ldplayer_instances", return_value=[mock_new_desc]):

        res = DeviceAdapterFactory.clone_ldplayer_instance(
            "LDPlayer-1",
            "Farm Clone 02",
            progress_callback=on_tick
        )

        assert res["success"] is True
        assert res["status"] == "READY"
        assert "Nhân bản thành công" in res["message"]
        assert len(progress_ticks) > 0


def test_profile_bridge_clone_rc_4_reaches_100_percent(profile_bridge, profile_service):
    """Test 2: ProfileBridge.cloneLdplayerInstance completes with 100% when rc=4 but clone succeeds."""
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])

    p = profile_service.create_profile(
        name="Source Instance",
        device_type="LDPLAYER",
        device_id="emulator-5554"
    )

    progress_events = []
    finish_events = []
    profile_bridge.cloneProgress.connect(lambda pct, msg: progress_events.append((pct, msg)))
    profile_bridge.cloneFinished.connect(lambda res: finish_events.append(json.loads(res)))

    mock_clone_result = {
        "success": True,
        "status": "READY",
        "message": "Nhân bản thành công instance 'Cloned Inst' từ 'Source Instance'.",
        "new_name": "Cloned Inst"
    }

    mock_cloned_desc = DeviceDescriptor(
        device_id="emulator-5560",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Cloned Inst",
        serial="emulator-5560",
        adb_state="device",
        instance_name="Cloned Inst",
        is_running=False,
        resolution="540x960",
        dpi=240,
        connection_state=ConnectionState.READY,
    )

    with patch("aoz_desktop.services.device_factory.DeviceAdapterFactory.clone_ldplayer_instance", return_value=mock_clone_result), \
         patch.object(profile_bridge.discovery_service, "discover_ldplayer_instances", return_value=[mock_cloned_desc]):

        profile_bridge.cloneLdplayerInstance(p.id, "Cloned Inst")

        for _ in range(50):
            app.processEvents()
            if finish_events:
                break
            time.sleep(0.05)

        assert len(finish_events) == 1
        res = finish_events[0]
        assert res["success"] is True
        assert "new_profile_id" in res

        # Verify progress reached 100%
        percentages = [pct for pct, msg in progress_events]
        assert 100 in percentages


def test_sync_discovered_clones_auto_imports_unmapped_clone(profile_bridge, profile_service):
    """Test 4: ProfileBridge.syncDiscoveredClones() auto-imports unmapped LDPlayer clone instances."""
    assert len(profile_service.list_profiles()) == 0

    mock_unmapped_clone = DeviceDescriptor(
        device_id="emulator-5562",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Farm_1_Clone_091",
        serial="emulator-5562",
        adb_state="device",
        instance_name="Farm_1_Clone_091",
        is_running=False,
        resolution="540x960",
        dpi=240,
        connection_state=ConnectionState.READY,
    )

    with patch.object(profile_bridge.discovery_service, "discover_ldplayer_instances", return_value=[mock_unmapped_clone]):
        sync_res = json.loads(profile_bridge.syncDiscoveredClones())
        assert sync_res["success"] is True
        assert sync_res["status"] == "started"
        deadline = time.perf_counter() + 2.0
        while profile_bridge._is_scanning and time.perf_counter() < deadline:
            time.sleep(0.005)
        assert profile_bridge._is_scanning is False

        profiles = json.loads(profile_bridge.getProfiles())
        assert len(profiles) == 1
        assert profiles[0]["name"] == "Farm_1_Clone_091"
        assert profiles[0]["device_id"] == "emulator-5562"
        assert len(profile_service.list_profiles()) == 1


def test_profile_bridge_get_active_clone_tasks(profile_bridge, profile_service):
    """Test 5: ProfileBridge exposes getActiveCloneTasks and getCloneStatus."""
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])

    p = profile_service.create_profile(
        name="Source P5",
        device_type="LDPLAYER",
        device_id="emulator-5554"
    )

    mock_clone_result = {
        "success": True,
        "status": "READY",
        "message": "Cloned OK",
        "new_name": "Clone_P5"
    }

    mock_desc = DeviceDescriptor(
        device_id="emulator-5570",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Clone_P5",
        serial="emulator-5570",
        adb_state="device",
        instance_name="Clone_P5",
        is_running=False,
        resolution="540x960",
        dpi=240,
        connection_state=ConnectionState.READY,
    )

    finish_events = []
    profile_bridge.cloneFinished.connect(lambda res: finish_events.append(json.loads(res)))

    with patch("aoz_desktop.services.device_factory.DeviceAdapterFactory.clone_ldplayer_instance", return_value=mock_clone_result), \
         patch.object(profile_bridge.discovery_service, "discover_ldplayer_instances", return_value=[mock_desc]):

        init_res = json.loads(profile_bridge.cloneLdplayerInstance(p.id, "Clone_P5"))
        assert init_res["status"] == "CLONING"

        # Check getCloneStatus immediately
        status_raw = profile_bridge.getCloneStatus("Clone_P5")
        status_data = json.loads(status_raw)
        assert status_data["new_name"] == "Clone_P5"
        assert "percent" in status_data

        # Wait for worker completion
        for _ in range(50):
            app.processEvents()
            if finish_events:
                break
            time.sleep(0.05)

        assert len(finish_events) == 1
        tasks_raw = profile_bridge.getActiveCloneTasks()
        tasks = json.loads(tasks_raw)
        assert "Clone_P5" in tasks
        assert tasks["Clone_P5"]["done"] is True
        assert tasks["Clone_P5"]["success"] is True



