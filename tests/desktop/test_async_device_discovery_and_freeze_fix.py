"""Regression coverage for non-blocking desktop device discovery."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from PyQt6.QtCore import QEventLoop, QTimer

from aoz_desktop.bridge.aoz_bridge import ProfileBridge
from aoz_desktop.core.device_descriptor import ConnectionState, DeviceDescriptor, DeviceKind
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import GAMEPLAY_TASK_KEYS, TASK_CLASS_MAPPING, TaskRegistry
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
from aoz_desktop.services.profile_service import ProfileService


def _bridge(tmp_path: Path) -> ProfileBridge:
    storage = EncryptedLocalStorage(tmp_path / "async-discovery.enc", machine_id="async-test")
    return ProfileBridge(ProfileService(storage))


def _wait_for_scan(bridge: ProfileBridge, timeout: float = 2.0) -> None:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        with bridge._scan_lock:
            if not bridge._is_scanning:
                return
        time.sleep(0.005)
    pytest.fail("background discovery did not finish")


def _phone(serial: str, port: int = 5038) -> DeviceDescriptor:
    return DeviceDescriptor(
        device_id=serial,
        device_kind=DeviceKind.PHONE,
        display_name="Test Phone",
        serial=serial,
        connection_state=ConnectionState.CONNECTED,
        adb_state="device",
        resolution="540x1110",
        dpi=160,
        metadata={"adb_port": port, "model": "Test Phone"},
    )


def _emulator(name: str = "LDPlayer_1") -> DeviceDescriptor:
    return DeviceDescriptor(
        device_id=name,
        device_kind=DeviceKind.LDPLAYER,
        display_name=name,
        serial="emulator-5554",
        instance_index=0,
        instance_name=name,
        connection_state=ConnectionState.CONNECTED,
        adb_state="device",
        is_running=True,
    )


def test_offline_reproduction_and_main_thread_responsiveness(tmp_path):
    bridge = _bridge(tmp_path)
    release = threading.Event()
    with patch.object(bridge.discovery_service, "discover_all", side_effect=lambda: (release.wait(1), [])[1]):
        started = time.perf_counter()
        result = json.loads(bridge.scanNewDevices())
        elapsed = time.perf_counter() - started
        assert result == {"success": True, "status": "started"}
        assert elapsed < 0.05
        release.set()
        _wait_for_scan(bridge)
    bridge.shutdown()


def test_adb_timeout_graceful_handling(qapp, tmp_path):
    service = DeviceDiscoveryService()
    service._adb_path = "adb"
    service._ldconsole_path = ""
    timeout = subprocess.TimeoutExpired(["adb", "devices"], 3)
    with patch("aoz_desktop.services.device_discovery_service.subprocess.run", side_effect=timeout):
        assert service.discover_phone_devices() == []
    assert service.last_port_errors == {5037: "timeout", 5038: "timeout"}

    bridge = _bridge(tmp_path)
    bridge.discovery_service = service
    statuses = []
    bridge.discoveryStatusChanged.connect(lambda payload: statuses.append(json.loads(payload)))
    assert json.loads(bridge.scanNewDevices())["success"] is True
    _wait_for_scan(bridge)
    qapp.processEvents()
    assert any(item["status"] == "completed" for item in statuses)
    bridge.shutdown()


def test_ldplayer_unavailable_handling():
    service = DeviceDiscoveryService()
    with patch.object(service, "_get_ldconsole", return_value=None):
        assert service.discover_ldplayer_instances() == []


def test_adb_port_5037_unavailable_conflict():
    service = DeviceDiscoveryService()
    service._adb_path = "adb"
    states = lambda port=5037, **_: {} if port == 5037 else {"PHONE_5038": "device"}
    with patch.object(service, "_get_all_adb_states", side_effect=states), patch.object(
        service, "_get_phone_info", return_value=("SM-N975F", "540x1110", 160)
    ):
        phones = service.discover_phone_devices()
    assert [phone.serial for phone in phones] == ["PHONE_5038"]
    assert phones[0].metadata["adb_port"] == 5038


def test_multiple_device_discovery():
    service = DeviceDiscoveryService()
    emulators = [_emulator("LD_A"), _emulator("LD_B")]
    phones = [_phone("PHONE_A"), _phone("PHONE_B")]
    with patch.object(service, "discover_ldplayer_instances", return_value=emulators), patch.object(
        service, "discover_phone_devices", return_value=phones
    ):
        found = service.discover_all()
    assert {device.device_id for device in found} == {"LD_A", "LD_B", "PHONE_A", "PHONE_B"}


def test_repeated_refresh_no_overlapping_scans(tmp_path):
    bridge = _bridge(tmp_path)
    release = threading.Event()
    calls = 0

    def slow_discovery():
        nonlocal calls
        calls += 1
        release.wait(1)
        return []

    with patch.object(bridge.discovery_service, "discover_all", side_effect=slow_discovery):
        assert json.loads(bridge.scanNewDevices())["status"] == "started"
        duplicates = [json.loads(bridge.scanNewDevices()) for _ in range(5)]
        assert all(item.get("already_running") is True for item in duplicates)
        assert calls == 1
        release.set()
        _wait_for_scan(bridge)
    bridge.shutdown()


def test_app_shutdown_while_scan_running(tmp_path):
    bridge = _bridge(tmp_path)
    release = threading.Event()
    with patch.object(bridge.discovery_service, "discover_all", side_effect=lambda: (release.wait(1), [])[1]):
        bridge.scanNewDevices()
        started = time.perf_counter()
        bridge.shutdown()
        assert time.perf_counter() - started < 0.5
        assert bridge._shutdown_event.is_set()
        release.set()
        _wait_for_scan(bridge)
        assert json.loads(bridge.scanNewDevices())["status"] == "shutdown"


def test_qt_main_thread_responsiveness(qapp, tmp_path):
    bridge = _bridge(tmp_path)
    release = threading.Event()
    fired = []
    with patch.object(bridge.discovery_service, "discover_all", side_effect=lambda: (release.wait(1), [])[1]):
        bridge.scanNewDevices()
        loop = QEventLoop()
        QTimer.singleShot(20, lambda: (fired.append(True), loop.quit()))
        QTimer.singleShot(250, loop.quit)
        loop.exec()
        assert fired == [True]
        release.set()
        _wait_for_scan(bridge)
    bridge.shutdown()


def test_real_desktop_startup_timing(qapp, tmp_path, monkeypatch):
    from aoz_desktop.shell import main_window as shell_window

    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
    storage = EncryptedLocalStorage(tmp_path / "startup.enc", machine_id="startup-test")
    # Some Windows CI images have QtWidgets but not the QtWebEngine DLL. The
    # shell module intentionally supplies its fallback view there; bypass only
    # the QWidget type check while still constructing the production window.
    with patch.object(shell_window.AOZMainWindow, "setCentralWidget", lambda self, widget: None), patch.object(
        DeviceDiscoveryService, "discover_all", side_effect=lambda: (time.sleep(0.2), [])[1]
    ):
        started = time.perf_counter()
        window = shell_window.AOZMainWindow(storage=storage)
        assert time.perf_counter() - started < 5
        frontend = Path(__file__).parents[2] / "aoz_desktop" / "web" / "index.html"
        assert frontend.is_file()
        qapp.processEvents()
        window.webview.profile_bridge.shutdown()
        window.webview.device_bridge.shutdown()
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_app_close_restart(qapp, tmp_path):
    from aoz_desktop.shell import main_window as shell_window

    with patch.object(shell_window.AOZMainWindow, "setCentralWidget", lambda self, widget: None):
        for index in range(2):
            storage = EncryptedLocalStorage(tmp_path / f"restart-{index}.enc", machine_id=f"restart-{index}")
            window = shell_window.AOZMainWindow(storage=storage)
            window.webview.profile_bridge.shutdown()
            window.webview.device_bridge.shutdown()
            window.close()
            window.deleteLater()
            qapp.processEvents()
            assert window.webview.profile_bridge._shutdown_event.is_set()


def test_scheduler_mock_e2e_regression():
    scheduler = PriorityScheduler()
    due = time.time()
    scheduler.schedule_script("profile", "account", "script-a", 0, due, "USER")
    scheduler.schedule_script("profile", "account", "script-b", 1, due, "USER")
    first = scheduler.pop_due_script("profile", current_time=due)
    second = scheduler.pop_due_script("profile", current_time=due)
    assert (first.script_id, second.script_id) == ("script-a", "script-b")
    assert scheduler.pop_due_script("profile", current_time=due) is None


def test_task_registry_regression():
    registry = TaskRegistry()
    catalog = registry.get_available_tasks()
    keys = {metadata.key for metadata in catalog}
    assert keys == set(GAMEPLAY_TASK_KEYS)
    assert len(keys) == len(GAMEPLAY_TASK_KEYS) == 13
    assert all(key in TASK_CLASS_MAPPING for key in keys)
    assert all(metadata.name_en and metadata.name_vi and metadata.category for metadata in catalog)
