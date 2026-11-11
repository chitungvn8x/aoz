"""
Test Suite: Phone Farm Device Scan Repair & Multi-Port ADB Verification.

Validates:
1. Robust parsing of ADB devices output ignoring daemon startup messages and warnings.
2. Auto-recovery and verification when ADB server needs to start or retry.
3. Multi-port phone farm discovery across ports 5037 and 5038.
4. Correct unassigned filtering and online sorting in ProfileBridge.scanDevices().
5. Proper default names, resolution, and DPI for Phone Farm Note10+.
"""

import json
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind, ConnectionState
from aoz_desktop.core.models import Profile, Device
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge


@pytest.fixture
def mock_storage(tmp_path):
    storage_path = str(tmp_path / "test_storage_scan_repair.enc")
    return EncryptedLocalStorage(storage_path)


@pytest.fixture
def profile_service(mock_storage):
    return ProfileService(mock_storage)


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


def test_adb_output_parser_strips_daemon_logs():
    """Parser must safely ignore daemon logs and extract only valid devices."""
    service = DeviceDiscoveryService()
    raw_output = """* daemon not running; starting now at tcp:5038
* daemon started successfully
List of devices attached
246928cdd11c7ece\tdevice
24c1eb9c021c7ece\tdevice
24c8d454800d7ece\tunauthorized
dummy_offline\toffline
* warning: device offline
"""
    states = service._parse_adb_devices_output(raw_output)
    assert len(states) == 4
    assert states["246928cdd11c7ece"] == "device"
    assert states["24c1eb9c021c7ece"] == "device"
    assert states["24c8d454800d7ece"] == "unauthorized"
    assert states["dummy_offline"] == "offline"
    assert "*" not in states
    assert "List" not in states


def test_discover_phones_multi_port(profile_bridge):
    """Phones on both ports 5037 and 5038 must be discovered without dropping either port."""
    service = profile_bridge.discovery_service

    def mock_get_all_states(port=5037, allow_retry=True):
        if port == 5037:
            return {"phone_port_5037": "device"}
        elif port == 5038:
            return {"phone_port_5038_a": "device", "phone_port_5038_b": "device"}
        return {}

    with patch.object(service, "_get_all_adb_states", side_effect=mock_get_all_states), \
         patch.object(service, "_get_phone_info", return_value=("SM-N975F", "540x1110", 160)):
        phones = service.discover_phone_devices()
        assert len(phones) == 3
        serials = [p.serial for p in phones]
        assert "phone_port_5037" in serials
        assert "phone_port_5038_a" in serials
        assert "phone_port_5038_b" in serials
        for p in phones:
            assert p.resolution == "540x1110"
            assert p.dpi == 160
            assert p.connection_state == ConnectionState.CONNECTED


def test_scan_devices_prioritizes_online_devices(profile_bridge, profile_service):
    """scanDevices must sort online devices first and include correct defaults."""
    # Setup 1 offline emulator and 2 online phones
    dev_ld = Device(
        device_id="emulator-5556",
        device_type="LDPLAYER",
        display_name="Farm_2",
        status="OFFLINE",
        profile_id=None,
    )
    dev_phone = Device(
        device_id="246928cdd11c7ece",
        device_type="PHONE",
        display_name="SM-N975F",
        model="SM-N975F",
        serial="246928cdd11c7ece",
        status="ONLINE",
        profile_id=None,
    )
    profile_service.storage.save_device(dev_ld)
    profile_service.storage.save_device(dev_phone)

    desc_phone = DeviceDescriptor(
        device_id="246928cdd11c7ece",
        device_kind=DeviceKind.PHONE,
        display_name="SM-N975F",
        serial="246928cdd11c7ece",
        adb_state="device",
        connection_state=ConnectionState.CONNECTED,
    )
    desc_ld = DeviceDescriptor(
        device_id="emulator-5556",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Farm_2",
        serial="emulator-5556",
        is_running=False,
        adb_state="offline",
        connection_state=ConnectionState.OFFLINE,
    )
    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_phone, desc_ld]):
        res_raw = profile_bridge.scanDevices()
        devices = json.loads(res_raw)
        assert len(devices) == 2
        # Online phone must appear before offline emulator
        assert devices[0]["device_id"] == "246928cdd11c7ece"
        assert devices[0]["is_running"] is True
        assert devices[0]["status"] == "ONLINE"
        assert devices[0]["resolution"] == "540x1110"
        assert devices[0]["dpi"] == 160

        assert devices[1]["device_id"] == "emulator-5556"
        assert devices[1]["is_running"] is False
        assert devices[1]["status"] == "OFFLINE"
