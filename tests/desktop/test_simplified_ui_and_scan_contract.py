"""
Simplified UI & Device Scan Contract Test Suite.

Authoritative Verification Suite for:
- TEST A: App startup: Profile list displays properly, NO LONGER has Device Inventory area on UI HTML (#card-device-inventory absent).
- TEST B: Scan Devices: Device with already assigned Profile (ASSIGNED) does NOT appear in scan results.
- TEST C: Device without Profile (UNASSIGNED): Appears in scan results.
- TEST D: Batch create 3 Profiles: Success, properly bound 1:1.
- TEST E: Rescan after batch create: 3 newly created devices NO LONGER appear in scan popup results.
- TEST F: Delete 1 Profile: That device returns to UNASSIGNED and reappears upon Scan.
- TEST G: Clone LDPlayer: Newly cloned instance appears upon Scan as UNASSIGNED.
- TEST H: Bug DeviceDescriptor.model: Ensure 0 exception 'has no attribute model' when scanning devices.

ADR Reference: ADR-0005 (Programmatic Task Contract)
Owner: Application Integration Agent (aoz-application-integration-agent)
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.core.device_descriptor import ConnectionState, DeviceDescriptor, DeviceKind
from aoz_desktop.core.models import Device, Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_simp_ui_test_")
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


def _make_phone_desc(serial: str, model: str = "Samsung Galaxy S20") -> DeviceDescriptor:
    return DeviceDescriptor(
        device_id=serial,
        device_kind=DeviceKind.PHONE,
        display_name=model,
        serial=serial,
        adb_state="device",
        connection_state=ConnectionState.CONNECTED,
        resolution="1080x2400",
        dpi=420,
        metadata={"model": model},
    )


def _make_ldplayer_desc(name: str, idx: int = 0) -> DeviceDescriptor:
    return DeviceDescriptor(
        device_id=name,
        device_kind=DeviceKind.LDPLAYER,
        display_name=name,
        serial=f"emulator-{5554 + idx * 2}",
        instance_index=idx,
        instance_name=name,
        is_running=True,
        connection_state=ConnectionState.CONNECTED,
        resolution="540x960",
        dpi=240,
        metadata={"instance_name": name},
    )


# ==============================================================================
# 8 MANDATORY VERIFICATION TESTS (TEST A to TEST H)
# ==============================================================================

class TestSimplifiedUiAndScanContract:

    def test_test_a_device_inventory_area_absent_from_ui_html(self):
        """
        TEST A: App startup: Profile list hiển thị chuẩn, KHÔNG CÒN khu vực
        Device Inventory trên UI HTML (#card-device-inventory absent).
        """
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        index_html_path = os.path.join(repo_root, "aoz_desktop", "web", "index.html")
        assert os.path.isfile(index_html_path), "index.html must exist"

        with open(index_html_path, "r", encoding="utf-8") as f:
            html = f.read()

        # Check #card-device-inventory is absent from HTML layout
        assert 'id="card-device-inventory"' not in html, (
            "Khu vực #card-device-inventory phải được gỡ bỏ khỏi HTML UI."
        )

        # Profile list and management components must remain present and intact
        assert "profile-list" in html or "profiles-table" in html or "profiles" in html.lower(), (
            "Giao diện danh sách Profile phải vẫn tồn tại đầy đủ."
        )

    def test_test_b_and_c_scan_devices_filters_assigned_and_shows_unassigned(self, profile_bridge, profile_service):
        """
        TEST B: Scan Devices: Device đã có Profile (ASSIGNED) KHÔNG xuất hiện trong kết quả quét.
        TEST C: Device chưa có Profile (UNASSIGNED): Xuất hiện trong kết quả quét.
        """
        # Given: Device 1 has a profile (ASSIGNED), Device 2 has NO profile (UNASSIGNED)
        p1 = profile_service.create_profile(
            name="Farm_Assigned",
            device_type="PHONE",
            device_id="PHONE_ASSIGNED_01",
        )
        profile_service.storage.save_device(Device(
            device_id="PHONE_ASSIGNED_01",
            device_type="PHONE",
            display_name="Samsung S20",
            serial="PHONE_ASSIGNED_01",
            status="ONLINE",
            profile_id=p1.id,
        ))

        # Discovered hardware devices contains both PHONE_ASSIGNED_01 and PHONE_UNASSIGNED_02
        desc_assigned = _make_phone_desc("PHONE_ASSIGNED_01")
        desc_unassigned = _make_phone_desc("PHONE_UNASSIGNED_02")

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_assigned, desc_unassigned]):
            raw_scan = profile_bridge.scanDevices()
            scan_results = json.loads(raw_scan)

            returned_ids = {d.get("device_id") or d.get("serial") for d in scan_results}

            # TEST B verification: ASSIGNED device must NOT be returned in scan results
            assert "PHONE_ASSIGNED_01" not in returned_ids, (
                "Device đã có Profile (ASSIGNED) KHÔNG được xuất hiện trong kết quả quét thiết bị."
            )

            # TEST C verification: UNASSIGNED device MUST appear in scan results
            assert "PHONE_UNASSIGNED_02" in returned_ids, (
                "Device chưa có Profile (UNASSIGNED) PHẢI xuất hiện trong kết quả quét."
            )

    def test_test_d_batch_create_three_profiles(self, profile_bridge, profile_service):
        """
        TEST D: Batch create 3 Profile: Thành công, gán đúng 1:1.
        """
        # Setup 3 devices in inventory
        for i in range(1, 4):
            profile_service.storage.save_device(Device(
                device_id=f"DEV_BATCH_{i}",
                device_type="PHONE",
                display_name=f"Device {i}",
                serial=f"DEV_BATCH_{i}",
                status="ONLINE",
                profile_id=None,
            ))

        items = [
            {"device_id": f"DEV_BATCH_{i}", "name": f"Farm_Batch_{i}", "device_type": "PHONE"}
            for i in range(1, 4)
        ]

        raw_res = profile_bridge.batchCreateProfiles(json.dumps(items))
        res = json.loads(raw_res)
        assert res.get("success") is True, f"Batch create failed: {res}"

        profiles = profile_service.list_profiles()
        assert len(profiles) == 3, f"Expected 3 profiles, found {len(profiles)}"

        for i in range(1, 4):
            dev = profile_service.storage.get_device(f"DEV_BATCH_{i}")
            assert dev is not None
            assert dev.is_assigned is True, f"Device DEV_BATCH_{i} must be assigned"
            assert dev.profile_id is not None
            prof = profile_service.get_profile(dev.profile_id)
            assert prof is not None
            assert prof.device_id == f"DEV_BATCH_{i}"

    def test_test_e_rescan_after_batch_create_hides_newly_created_devices(self, profile_bridge, profile_service):
        """
        TEST E: Scan lại sau batch create: 3 device vừa tạo KHÔNG còn xuất hiện trong popup quét.
        """
        # 3 devices batch created
        for i in range(1, 4):
            profile_service.storage.save_device(Device(
                device_id=f"DEV_BATCH_{i}",
                device_type="PHONE",
                display_name=f"Device {i}",
                serial=f"DEV_BATCH_{i}",
                status="ONLINE",
                profile_id=None,
            ))

        items = [
            {"device_id": f"DEV_BATCH_{i}", "name": f"Farm_Batch_{i}", "device_type": "PHONE"}
            for i in range(1, 4)
        ]
        profile_bridge.batchCreateProfiles(json.dumps(items))

        # Hardware scan still sees DEV_BATCH_1..3 and a new unassigned DEV_NEW_04
        descriptors = [
            _make_phone_desc(f"DEV_BATCH_{i}") for i in range(1, 4)
        ] + [_make_phone_desc("DEV_NEW_04")]

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=descriptors):
            raw_scan = profile_bridge.scanDevices()
            scan_results = json.loads(raw_scan)

            returned_ids = {d.get("device_id") or d.get("serial") for d in scan_results}

            # None of the 3 batch-created devices should appear
            for i in range(1, 4):
                assert f"DEV_BATCH_{i}" not in returned_ids, (
                    f"DEV_BATCH_{i} đã có Profile, không được xuất hiện trong kết quả quét."
                )

            # Only unassigned DEV_NEW_04 appears
            assert "DEV_NEW_04" in returned_ids

    def test_test_f_delete_one_profile_reappears_in_scan(self, profile_bridge, profile_service):
        """
        TEST F: Delete 1 Profile: Device đó trở về UNASSIGNED và xuất hiện lại khi Scan.
        """
        p = profile_service.create_profile(
            name="Farm_To_Delete",
            device_type="PHONE",
            device_id="DEV_REAPPEAR_01",
        )
        profile_service.storage.save_device(Device(
            device_id="DEV_REAPPEAR_01",
            device_type="PHONE",
            display_name="Device Reappear",
            serial="DEV_REAPPEAR_01",
            status="ONLINE",
            profile_id=p.id,
        ))

        desc = _make_phone_desc("DEV_REAPPEAR_01")

        # Before deletion: Scan does NOT show DEV_REAPPEAR_01
        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc]):
            raw_scan_1 = profile_bridge.scanDevices()
            assert "DEV_REAPPEAR_01" not in {d.get("device_id") or d.get("serial") for d in json.loads(raw_scan_1)}

        # Delete profile
        profile_bridge.deleteProfileWithDeviceOption(p.id, False)

        # Device is now UNASSIGNED
        dev = profile_service.storage.get_device("DEV_REAPPEAR_01")
        assert dev is not None
        assert dev.is_assigned is False
        assert dev.profile_id is None

        # After deletion: Scan DOES show DEV_REAPPEAR_01 again
        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc]):
            raw_scan_2 = profile_bridge.scanDevices()
            returned_ids_2 = {d.get("device_id") or d.get("serial") for d in json.loads(raw_scan_2)}
            assert "DEV_REAPPEAR_01" in returned_ids_2, (
                "Device sau khi xóa Profile phải trở về UNASSIGNED và xuất hiện lại khi quét."
            )

    def test_test_g_clone_ldplayer_appears_in_scan_as_unassigned(self, profile_bridge, profile_service):
        """
        TEST G: Clone LDPlayer: Instance clone mới xuất hiện khi Scan dưới dạng UNASSIGNED.
        """
        # Instance A has Profile A
        p_a = profile_service.create_profile(
            name="LD_Alpha",
            device_type="LDPLAYER",
            device_id="LDPlayer_Alpha",
        )
        profile_service.storage.save_device(Device(
            device_id="LDPlayer_Alpha",
            device_type="LDPLAYER",
            display_name="LDPlayer_Alpha",
            status="ONLINE",
            profile_id=p_a.id,
        ))

        # Discovered instances: Instance A + newly cloned Instance B
        desc_a = _make_ldplayer_desc("LDPlayer_Alpha", idx=0)
        desc_b = _make_ldplayer_desc("LDPlayer_Alpha_clone_1", idx=1)

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_a, desc_b]):
            raw_scan = profile_bridge.scanDevices()
            scan_results = json.loads(raw_scan)

            returned_names = {d.get("instance_name") or d.get("device_id") for d in scan_results}

            # Instance A (ASSIGNED) must not appear
            assert "LDPlayer_Alpha" not in returned_names

            # Cloned Instance B (UNASSIGNED) must appear
            assert "LDPlayer_Alpha_clone_1" in returned_names, (
                "Máy ảo nhân bản mới phải xuất hiện trong kết quả quét dưới dạng UNASSIGNED."
            )

    def test_test_h_no_device_descriptor_model_attribute_error(self, profile_bridge, profile_service):
        """
        TEST H: Lỗi DeviceDescriptor.model: Đảm bảo 0 exception 'has no attribute model' khi quét thiết bị.
        """
        # Create standard DeviceDescriptor instances without explicitly adding .model
        desc_phone = DeviceDescriptor(
            device_id="PHONE_TEST_01",
            device_kind=DeviceKind.PHONE,
            display_name="SM-G981B",
            serial="PHONE_TEST_01",
            resolution="1080x2400",
            dpi=420,
            connection_state=ConnectionState.CONNECTED,
            metadata={"model": "SM-G981B"},
        )
        desc_ld = DeviceDescriptor(
            device_id="LDPlayer_Test",
            device_kind=DeviceKind.LDPLAYER,
            display_name="LDPlayer_Test",
            serial="emulator-5554",
            instance_name="LDPlayer_Test",
            resolution="540x960",
            dpi=240,
            connection_state=ConnectionState.CONNECTED,
        )

        with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[desc_phone, desc_ld]):
            # Test 1: scanNewDevices (which updates inventory)
            raw_sync = profile_bridge.scanNewDevices()
            sync_res = json.loads(raw_sync)
            assert sync_res.get("success") is True, f"scanNewDevices raised error: {sync_res}"

            # Test 2: scanDevices
            raw_scan = profile_bridge.scanDevices()
            scan_res = json.loads(raw_scan)
            assert isinstance(scan_res, list)

            # Test 3: refreshDeviceStatus
            raw_refresh = profile_bridge.refreshDeviceStatus()
            ref_res = json.loads(raw_refresh)
            assert ref_res.get("success") is True

        # Ensure devices in storage were saved with model safely extracted
        dev_phone = profile_service.storage.get_device("PHONE_TEST_01")
        assert dev_phone is not None
        assert dev_phone.model == "SM-G981B"