"""
Test Suite: Phone Farm Discovery and Real LDPlayer Online/Offline Status Contract.

Validates:
1. LDPlayer instance that is NOT running (is_running=False, adb_state=None) is marked OFFLINE, NOT ONLINE.
2. getProfiles() returns status="OFFLINE" and is_connected=False for stopped emulators.
3. Phone farm devices with identical model names (e.g. SM-N975F) are NOT suppressed or collided.
4. Creating a profile for 1 phone farm does NOT hide the remaining phones from subsequent scans.
5. Online devices (connected phones or running emulators) are accurately marked ONLINE/READY.
"""

import json
import time
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind, ConnectionState
from aoz_desktop.core.models import Profile, Device
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge


@pytest.fixture
def mock_storage(tmp_path):
    storage_path = str(tmp_path / "test_storage.enc")
    storage = EncryptedLocalStorage(storage_path)
    return storage


@pytest.fixture
def profile_service(mock_storage):
    return ProfileService(mock_storage)


@pytest.fixture
def profile_bridge(profile_service):
    bridge = ProfileBridge(profile_service)
    yield bridge
    bridge.shutdown()


def _wait_for_scan(bridge, timeout=2.0):
    deadline = time.perf_counter() + timeout
    while bridge._is_scanning and time.perf_counter() < deadline:
        time.sleep(0.005)
    assert bridge._is_scanning is False


def test_ldplayer_stopped_marked_offline(profile_bridge, profile_service):
    """Stopped LDPlayer instance must be marked OFFLINE in inventory and getProfiles."""
    # Create profile for an LDPlayer instance
    p = profile_service.create_profile(
        name="Farm_1",
        device_type="LDPLAYER",
        device_id="emulator-5554",
    )

    # Mock discovery returning stopped LDPlayer
    desc_stopped = DeviceDescriptor(
        device_id="Farm_1",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Farm_1",
        serial="emulator-5554",
        instance_name="Farm_1",
        is_running=False,
        adb_state=None,
        connection_state=ConnectionState.DISCOVERED,
    )

    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_stopped]):
        res_json = profile_bridge.scanNewDevices()
        res = json.loads(res_json)
        assert res["success"] is True
        _wait_for_scan(profile_bridge)

        # Check inventory device status
        dev = profile_service.storage.get_device("emulator-5554")
        assert dev is not None
        assert dev.status == "OFFLINE", "Stopped LDPlayer must have status OFFLINE"

        # Check getProfiles()
        profiles_json = profile_bridge.getProfiles()
        profiles = json.loads(profiles_json)
        assert len(profiles) == 1
        prof = profiles[0]
        assert prof["is_connected"] is False, "Stopped LDPlayer profile must have is_connected=False"
        assert prof["status"] == "OFFLINE", "Stopped LDPlayer profile must have status=OFFLINE"


def test_phone_farm_multiple_phones_same_model_no_collision(profile_bridge, profile_service):
    """Multiple phone farm devices sharing model SM-N975F must all be discovered without collision."""
    phones = [
        DeviceDescriptor(
            device_id="phone_serial_01",
            device_kind=DeviceKind.PHONE,
            display_name="SM-N975F",
            serial="phone_serial_01",
            adb_state="device",
            connection_state=ConnectionState.CONNECTED,
            resolution="1440x2960",
            dpi=420,
        ),
        DeviceDescriptor(
            device_id="phone_serial_02",
            device_kind=DeviceKind.PHONE,
            display_name="SM-N975F",
            serial="phone_serial_02",
            adb_state="device",
            connection_state=ConnectionState.CONNECTED,
            resolution="1440x2960",
            dpi=420,
        ),
        DeviceDescriptor(
            device_id="phone_serial_03",
            device_kind=DeviceKind.PHONE,
            display_name="SM-N975F",
            serial="phone_serial_03",
            adb_state="device",
            connection_state=ConnectionState.CONNECTED,
            resolution="1440x2960",
            dpi=420,
        ),
    ]

    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=phones):
        devices_json = profile_bridge.scanDevices()
        _wait_for_scan(profile_bridge)
        devices = json.loads(devices_json)

        assert len(devices) == 3
        serials = [d["serial"] for d in devices]
        assert "phone_serial_01" in serials
        assert "phone_serial_02" in serials
        assert "phone_serial_03" in serials

        # All connected phones should be ONLINE / READY
        for d in devices:
            assert d["status"] == "ONLINE"
            assert d["is_running"] is True
            assert d["connection_state"] == "READY"


def test_creating_phone_profile_preserves_remaining_phones(profile_bridge, profile_service):
    """Creating a profile for 1 phone farm must NOT hide the remaining phones from subsequent scans."""
    phones = [
        DeviceDescriptor(
            device_id="phone_serial_01",
            device_kind=DeviceKind.PHONE,
            display_name="SM-N975F",
            serial="phone_serial_01",
            adb_state="device",
            connection_state=ConnectionState.CONNECTED,
        ),
        DeviceDescriptor(
            device_id="phone_serial_02",
            device_kind=DeviceKind.PHONE,
            display_name="SM-N975F",
            serial="phone_serial_02",
            adb_state="device",
            connection_state=ConnectionState.CONNECTED,
        ),
    ]

    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=phones):
        # 1. First scan discovers both phones
        devices_json = profile_bridge.scanDevices()
        _wait_for_scan(profile_bridge)
        devices = json.loads(devices_json)
        assert len(devices) == 2

        # 2. Create profile for phone 1, named "SM-N975F" (exact same name as model!)
        batch_items = json.dumps([{
            "device_id": "phone_serial_01",
            "name": "SM-N975F",
            "device_type": "PHONE",
        }])
        batch_res = json.loads(profile_bridge.batchCreateProfiles(batch_items))
        assert batch_res["success"] is True

        # 3. Rescan: phone 1 must be excluded, but phone 2 MUST STILL BE DISCOVERED!
        devices_json_2 = profile_bridge.scanDevices()
        _wait_for_scan(profile_bridge)
        devices_2 = json.loads(devices_json_2)
        assert len(devices_2) == 1
        assert devices_2[0]["serial"] == "phone_serial_02"
        assert devices_2[0]["display_name"] == "SM-N975F"


def test_phone_farm_reboot_disconnect_and_reconnect_sync(profile_bridge, profile_service):
    """Test full reboot lifecycle: online -> offline on reboot -> auto online on reconnect."""
    # 1. Create phone profile
    p = profile_service.create_profile(
        name="Farm_Phone_01",
        device_type="PHONE",
        device_id="phone_serial_reboot",
    )

    phone_online = DeviceDescriptor(
        device_id="phone_serial_reboot",
        device_kind=DeviceKind.PHONE,
        display_name="SM-N975F",
        serial="phone_serial_reboot",
        adb_state="device",
        connection_state=ConnectionState.CONNECTED,
    )

    # Initial state: phone online
    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[phone_online]):
        res = json.loads(profile_bridge.refreshDeviceStatus())
        assert res["success"] is True
        _wait_for_scan(profile_bridge)
        profs = json.loads(profile_bridge.getProfiles())
        assert profs[0]["is_connected"] is True
        assert profs[0]["status"] == "READY"

    # Step 2: Phone reboots -> disappears from discover_all
    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[]):
        res = json.loads(profile_bridge.refreshDeviceStatus())
        assert res["success"] is True
        _wait_for_scan(profile_bridge)
        profs = json.loads(profile_bridge.getProfiles())
        assert profs[0]["is_connected"] is False
        assert profs[0]["status"] == "OFFLINE"
        dev = profile_service.storage.get_device("phone_serial_reboot")
        assert dev.status == "OFFLINE"

    # Step 3: Phone boots up -> reappears in discover_all
    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[phone_online]):
        res = json.loads(profile_bridge.refreshDeviceStatus())
        assert res["success"] is True
        _wait_for_scan(profile_bridge)
        profs = json.loads(profile_bridge.getProfiles())
        assert profs[0]["is_connected"] is True
        assert profs[0]["status"] == "READY"
        dev = profile_service.storage.get_device("phone_serial_reboot")
        assert dev.status == "ONLINE"


def test_check_connection_synchronizes_inventory_device(profile_bridge, profile_service):
    """Calling checkConnection must update both Profile and inventory Device records."""
    p = profile_service.create_profile(
        name="Farm_Phone_02",
        device_type="PHONE",
        device_id="phone_serial_chk",
    )
    # Seed device in inventory as OFFLINE
    d = Device(
        device_id="phone_serial_chk",
        device_type="PHONE",
        display_name="Farm_Phone_02",
        status="OFFLINE",
        profile_id=p.id,
        serial="phone_serial_chk",
    )
    profile_service.storage.save_device(d)

    with patch("aoz_desktop.services.device_factory.DeviceAdapterFactory.test_connection", return_value={"success": True}):
        res_json = profile_bridge.checkConnection(p.id)
        res = json.loads(res_json)
        assert res["success"] is True

        # Check that Profile is READY
        prof = profile_service.get_profile(p.id)
        assert prof.status == "READY"
        assert prof.is_connected is True

        # Check that inventory Device is also ONLINE
        dev = profile_service.storage.get_device("phone_serial_chk")
        assert dev.status == "ONLINE"

        # Check getProfiles() reflects READY without being overridden by stale OFFLINE
        profs = json.loads(profile_bridge.getProfiles())
        assert profs[0]["is_connected"] is True
        assert profs[0]["status"] == "READY"

