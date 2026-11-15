"""
Authoritative Test Suite: Fix LDPlayer Ghost Profile Discovery Bug.

Validates the 6 mandatory requirements:
1. LDPlayer instance exists and ONLINE -> Classified as VALID_INSTANCE.
2. LDPlayer instance exists but stopped -> Classified as TEMPORARILY_OFFLINE, not deleted.
3. LDPlayer instance deleted from LDPlayer -> NEVER appears in scanDevices() (DISCOVERY_GHOST eliminated).
4. Profile whose physical LDPlayer was deleted -> Classified as ORPHAN_PROFILE, data/accounts/scripts preserved intact.
5. Repeated scans -> No duplicate devices or profiles created.
6. Phone Farm profiles and devices -> Preserved safely during unplug (TEMPORARILY_OFFLINE), never purged.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.core.device_descriptor import ConnectionState, DeviceDescriptor, DeviceKind
from aoz_desktop.core.models import Device, FarmAccount, Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_ghost_fix_test_")
    storage_path = os.path.join(temp_dir, "test_storage.enc")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def profile_bridge(profile_service):
    bridge = ProfileBridge(profile_service)
    yield bridge
    bridge.shutdown()


def _wait_for_scan(bridge, timeout=2.0):
    import time
    deadline = time.perf_counter() + timeout
    while bridge._is_scanning and time.perf_counter() < deadline:
        time.sleep(0.005)
    assert bridge._is_scanning is False


def _make_ld_desc(name: str, idx: int = 0, is_running: bool = True) -> DeviceDescriptor:
    serial = f"emulator-{5554 + idx * 2}"
    conn_state = ConnectionState.CONNECTED if is_running else ConnectionState.DISCOVERED
    adb_state = "device" if is_running else None
    return DeviceDescriptor(
        device_id=name,
        device_kind=DeviceKind.LDPLAYER,
        display_name=name,
        serial=serial,
        instance_index=idx,
        instance_name=name,
        is_running=is_running,
        adb_state=adb_state,
        connection_state=conn_state,
        resolution="400x652",
        dpi=120,
        metadata={"instance_name": name},
    )


def _make_phone_desc(serial: str, model: str = "SM-N975F", is_connected: bool = True) -> DeviceDescriptor:
    return DeviceDescriptor(
        device_id=serial,
        device_kind=DeviceKind.PHONE,
        display_name=model,
        serial=serial,
        adb_state="device" if is_connected else "offline",
        connection_state=ConnectionState.CONNECTED if is_connected else ConnectionState.OFFLINE,
        resolution="540x1110",
        dpi=160,
        metadata={"model": model},
    )


class TestLdplayerGhostProfileDiscoveryFix:

    def test_1_ldplayer_online_valid_instance(self, profile_bridge, profile_service):
        """LDPlayer instance exists & ONLINE is detected as VALID_INSTANCE."""
        p = profile_service.create_profile(
            name="Farm_1",
            device_type="LDPLAYER",
            device_id="emulator-5554",
        )
        desc_online = _make_ld_desc("Farm_1", idx=0, is_running=True)

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_online]):
            profile_bridge.scanNewDevices()
            _wait_for_scan(profile_bridge)
            profs_raw = profile_bridge.getProfiles()
            profs = json.loads(profs_raw)
            assert len(profs) == 1
            assert profs[0]["is_connected"] is True
            assert profs[0]["status"] == "READY"
            assert profs[0]["classification"] == "VALID_INSTANCE"
            assert profs[0]["is_orphan"] is False

    def test_2_ldplayer_stopped_temporarily_offline(self, profile_bridge, profile_service):
        """LDPlayer instance exists in list2 but stopped is TEMPORARILY_OFFLINE, not deleted."""
        p = profile_service.create_profile(
            name="Farm_2",
            device_type="LDPLAYER",
            device_id="emulator-5556",
        )
        desc_stopped = _make_ld_desc("Farm_2", idx=1, is_running=False)

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_stopped]):
            profile_bridge.scanNewDevices()
            _wait_for_scan(profile_bridge)
            profs = json.loads(profile_bridge.getProfiles())
            assert len(profs) == 1
            assert profs[0]["is_connected"] is False
            assert profs[0]["status"] == "OFFLINE"
            assert profs[0]["classification"] == "TEMPORARILY_OFFLINE"
            assert profs[0]["is_orphan"] is False

            # Inventory device remains present with status OFFLINE
            dev = profile_service.storage.get_device("emulator-5556")
            assert dev is not None
            assert dev.status == "OFFLINE"

    def test_3_deleted_ldplayer_never_appears_in_scandevices(self, profile_bridge, profile_service):
        """
        LDPlayer instance deleted from LDPlayer (disappeared from list2):
        TUYET DOI KHONG xuat hien trong ket qua scanDevices().
        """
        # Pre-seed a ghost unassigned LDPlayer in inventory from an old session
        ghost_dev = Device(
            device_id="emulator-5568",
            device_type="LDPLAYER",
            display_name="Cloned Device Old",
            serial="emulator-5568",
            status="OFFLINE",
            profile_id=None,
        )
        profile_service.storage.save_device(ghost_dev)

        # Actual hardware discovery only finds Farm_1 (idx 0)
        desc_actual = _make_ld_desc("Farm_1", idx=0, is_running=True)

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_actual]):
            scan_raw = profile_bridge.scanDevices()
            _wait_for_scan(profile_bridge)
            scanned = json.loads(scan_raw)

            scanned_ids = {d.get("device_id") or d.get("serial") for d in scanned}

            # The ghost device emulator-5568 must NOT be in scan results
            assert "emulator-5568" not in scanned_ids, (
                "Ghost LDPlayer instance emulator-5568 da bi xoa khoi LDPlayer KHONG DUOC xuat hien trong scanDevices()!"
            )

            # The unassigned ghost was purged from inventory storage
            assert profile_service.storage.get_device("emulator-5568") is None, (
                "Unassigned ghost LDPlayer record phai duoc don dep khoi inventory storage."
            )

            # Actual discovered unassigned device Farm_1 is present
            assert "emulator-5554" in scanned_ids or "Farm_1" in scanned_ids

    def test_4_orphan_profile_preserved_with_accounts_and_scripts(self, profile_bridge, profile_service):
        """
        Profile whose physical LDPlayer was deleted is classified as ORPHAN_PROFILE.
        Profile, accounts, and configuration are strictly preserved.
        """
        # Create profile and bound account
        p = profile_service.create_profile(
            name="Farm_Orphan_Clone",
            device_type="LDPLAYER",
            device_id="emulator-5562",
        )
        acc = FarmAccount(
            profile_id=p.id,
            account_name="Account_01",
            username="user@test.com",
            encrypted_password="secret_pw",
        )
        profile_service.storage.save_account(acc)

        # Physical discovery returns empty (VM deleted in LDPlayer)
        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[]):
            profile_bridge.scanNewDevices()
            _wait_for_scan(profile_bridge)

            profs = json.loads(profile_bridge.getProfiles())
            assert len(profs) == 1
            prof = profs[0]

            # Classified as ORPHAN_PROFILE, OFFLINE, NOT deleted
            assert prof["id"] == p.id
            assert prof["status"] == "OFFLINE"
            assert prof["is_connected"] is False
            assert prof["is_orphan"] is True
            assert prof["classification"] == "ORPHAN_PROFILE"

            # Account data is preserved intact
            assert prof["account_count"] == 1
            assert prof["accounts"][0]["username"] == "user@test.com"

            # Must NOT be offered as a new unassigned device in scanDevices()
            scan_raw = profile_bridge.scanDevices()
            scanned = json.loads(scan_raw)
            assert len(scanned) == 0

    def test_5_repeated_scans_do_not_duplicate_profiles_or_devices(self, profile_bridge, profile_service):
        """Repeated scan runs do not duplicate profiles or inventory devices."""
        desc = _make_ld_desc("Farm_Alpha", idx=0, is_running=True)

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc]):
            for _ in range(5):
                profile_bridge.scanNewDevices()
                _wait_for_scan(profile_bridge)
                profile_bridge.scanDevices()
                _wait_for_scan(profile_bridge)

            devices = profile_service.storage.list_devices()
            assert len(devices) == 1
            profiles = profile_service.list_profiles()
            assert len(profiles) == 0

    def test_6_phone_profiles_and_devices_protected_when_unplugged(self, profile_bridge, profile_service):
        """Phone USB unplugged is TEMPORARILY_OFFLINE, never purged from inventory."""
        phone_p = profile_service.create_profile(
            name="Phone_Farm_01",
            device_type="PHONE",
            device_id="PHONE_SERIAL_ABC",
        )
        profile_service.storage.save_device(Device(
            device_id="PHONE_SERIAL_ABC",
            device_type="PHONE",
            display_name="SM-N975F",
            serial="PHONE_SERIAL_ABC",
            status="ONLINE",
            profile_id=phone_p.id,
        ))

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[]):
            profile_bridge.scanNewDevices()
            _wait_for_scan(profile_bridge)

            profs = json.loads(profile_bridge.getProfiles())
            assert len(profs) == 1
            assert profs[0]["id"] == phone_p.id
            assert profs[0]["status"] == "OFFLINE"
            assert profs[0]["is_orphan"] is False
            assert profs[0]["classification"] == "TEMPORARILY_OFFLINE"

            dev = profile_service.storage.get_device("PHONE_SERIAL_ABC")
            assert dev is not None
            assert dev.status == "OFFLINE"
