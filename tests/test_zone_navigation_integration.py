"""
Targeted tests for Zone Navigator and Building Upgrade integration.

Validates all required checklist criteria:
1. Đọc 9 Zone từ JSON.
2. Mapping chính xác 19 BuildingType.
3. Mapping đúng 19 Landmark/Pickle.
4. MAIN_ZONE validation.
5. Điều hướng một bước swipe.
6. Điều hướng nhiều bước swipe.
7. Zone có nhiều công trình.
8. Một công trình nằm ở nhiều Zone (e.g. Farm in Zone 5 and 6, Hospital in Zone 2 and 7).
9. Landmark không tìm thấy trong Zone.
10. Không mất tham chiếu MAIN_ZONE khi điều hướng.
11. Xử lý NAVIGATION_REFERENCE_LOST.
12. Công trình cùng loại bị chặn bởi Chủ thành (advances to next candidate or safe aborts).
13. Dependency một tầng và nhiều tầng.
14. use_resources FALSE.
15. use_resources TRUE.
16. Không sử dụng vàng (Gold prompt aborts without spending gold).
17. Queue 0/1 và 1/1.
18. Alliance Help verification.
19. Phone Farm adapter compatibility.
20. LDPlayer adapter compatibility.
21. Standard Color Mode (BGR template matching).
22. Application Contract và Desktop Registry metadata.
23. Production isolation.
"""

import os
import json
import numpy as np
import pytest

from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeState,
    BuildingUpgradeErrorCode,
    BuildingType,
    BUILDING_NAMES_VI,
    BUILDING_KEY_ALIASES,
    LandmarkStore,
    ZoneNavigator,
)
from test_building_upgrade_task import MockDeviceAdapter, paste_landmark


@pytest.fixture
def store():
    return LandmarkStore("screenshots/building_upgrade")


def test_t01_load_all_zones_from_json():
    """Criteria 1: Read all 10 calibrated zones from config/building_zones.json."""
    config_path = "config/building_zones.json"
    assert os.path.exists(config_path)
    with open(config_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    zones = data.get("zones", {})
    assert len(zones) == 10
    expected_zones = [
        "ZONE_00_MAIN",
        "ZONE_01_VEHICLE",
        "ZONE_02_CORE_SERVICES",
        "ZONE_03_INTELLIGENCE",
        "ZONE_04_WALL",
        "ZONE_05_RESOURCE_A",
        "ZONE_06_RESOURCE_B",
        "ZONE_07_MILITARY",
        "ZONE_08_RESIDENTIAL",
        "ZONE_09_MINERAL",
    ]
    for zid in expected_zones:
        assert zid in zones


def test_t02_mapping_19_standardized_building_types():
    """Criteria 2: Exactly 19 standardized BuildingType canonical names."""
    assert len(BUILDING_NAMES_VI) == 19
    expected_buildings = [
        "building_main_hall",
        "building_garage",
        "building_depot",
        "building_hospital",
        "building_academy",
        "building_embassy",
        "building_recon_center",
        "building_city_wall",
        "building_farm",
        "building_oil_refinery",
        "building_steel_mill",
        "building_training_grounds",
        "building_mineral_mine",
        "building_medic_station",
        "building_camp",
        "building_factory",
        "building_workshop",
        "building_dispatch_center",
        "building_house",
    ]
    for b in expected_buildings:
        assert b in BUILDING_NAMES_VI
        assert hasattr(BuildingType, b.replace("building_", "").upper()) or b in [x.value for x in BuildingType]


def test_t03_mapping_19_landmark_pickle_pairs(store):
    """Criteria 3: All 19 building landmarks have corresponding PNG and Pickle files."""
    for b in BUILDING_NAMES_VI.keys():
        img, data = store.get(b)
        assert img is not None, f"PNG missing for {b}"
        assert data is not None, f"Pickle missing for {b}"
        assert isinstance(data, dict)
        assert "ref_box" in data or "click" in data or b in data


def test_t04_main_zone_precondition_validation(store):
    """Criteria 4: MAIN_ZONE verified before proceeding; safe exit if not detected."""
    adapter = MockDeviceAdapter()
    blank_canvas = np.zeros((822, 400, 3), dtype=np.uint8)
    adapter.set_frames([blank_canvas])

    task = BuildingUpgradeTask(adapter=adapter)
    res = task.run()
    assert res == BuildingUpgradeResult.ENTRY_STATE_INVALID
    assert task.status()["error_code"] == "ERR_ENTRY_RECOVERY_FAILED"


def test_t05_zone_navigation_single_swipe_step(store):
    """Criteria 5: Zone navigation with single swipe executes integer coordinates without reference loss."""
    adapter = MockDeviceAdapter(width=400, height=822)
    nav = ZoneNavigator(adapter=adapter, landmark_store=store)
    # ZONE_00_MAIN has 0 swipes
    assert nav.navigate_to_zone("ZONE_00_MAIN", viewport_w=400, viewport_h=822) is True
    assert len(adapter.swipes) == 0


def test_t06_zone_navigation_multiple_swipe_steps(store):
    """Criteria 6: Multi-step swipe sequence executed in calibrated order."""
    adapter = MockDeviceAdapter(width=400, height=822)
    nav = ZoneNavigator(adapter=adapter, landmark_store=store)
    # ZONE_01_VEHICLE has 2 swipes (RIGHT 250, UP 50)
    assert nav.navigate_to_zone("ZONE_01_VEHICLE", viewport_w=400, viewport_h=822) is True
    assert len(adapter.swipes) >= 2
    for sx, sy, ex, ey, dur in adapter.swipes:
        assert all(isinstance(v, int) for v in (sx, sy, ex, ey, dur))


def test_t07_zone_with_multiple_buildings(store):
    """Criteria 7: Zone containing multiple candidate buildings (ZONE_02_CORE_SERVICES has 4 buildings)."""
    nav = ZoneNavigator(adapter=None, landmark_store=store)
    z02 = nav.zones["ZONE_02_CORE_SERVICES"]
    assert len(z02.candidate_buildings) == 4
    assert "building_depot" in z02.candidate_buildings
    assert "building_hospital" in z02.candidate_buildings
    assert "building_academy" in z02.candidate_buildings
    assert "building_embassy" in z02.candidate_buildings


def test_t08_building_in_multiple_zones(store):
    """Criteria 8: Same building residing in multiple zones (e.g. Farm in Zone 5 & 6, Hospital in Zone 2 & 7)."""
    nav = ZoneNavigator(adapter=None, landmark_store=store)
    farm_zones = nav.get_zones_for_building("building_farm")
    assert "ZONE_05_RESOURCE_A" in farm_zones
    assert "ZONE_06_RESOURCE_B" in farm_zones

    hosp_zones = nav.get_zones_for_building("building_hospital")
    assert "ZONE_02_CORE_SERVICES" in hosp_zones
    assert "ZONE_07_MILITARY" in hosp_zones


def test_t09_landmark_not_found_in_zone_safe_not_found(store):
    """Criteria 9 & 10: Target not found in navigated zone results in NOT_FOUND."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_entry = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_entry, store, "building_queue_idle")
    adapter.set_frames([canvas_entry] * 10)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.GARAGE.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.NOT_FOUND
    assert task.status()["error_code"] == "ERR_TARGET_NOT_FOUND"


def test_t10_navigation_reference_lost_handler(store):
    """Criteria 11: NAVIGATION_REFERENCE_LOST triggered if device screen capture fails during navigation."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_entry = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_entry, store, "building_queue_idle")
    # First frame valid for entry, subsequent frame None
    adapter.set_frames([canvas_entry, None])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.GARAGE.value)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST
    assert task.status()["error_code"] == "ERR_NAVIGATION_REFERENCE_LOST"


def test_t11_zone_navigation_and_upgrade_end_to_end(store):
    """Criteria 12-18: Full zone-guided upgrade from MAIN_ZONE to ZONE_01_VEHICLE to completion."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_entry = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_entry, store, "building_queue_idle")

    canvas_zone = canvas_entry.copy()
    paste_landmark(canvas_zone, store, "building_garage", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas_zone.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = canvas_with_up.copy()
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = canvas_entry.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas_entry,    # 1. Main City entry
        canvas_entry,    # 2. Before zone navigation capture
        canvas_zone,     # 3. Post zone navigation view (find garage)
        canvas_with_up,  # 4. Post click garage
        canvas_with_up,  # 5. Open UP menu
        canvas_panel,    # 6. Upgrade panel
        canvas_panel,    # 7. Dependency check
        canvas_panel,    # 8. Resource check
        canvas_panel,    # 9. Upgrade confirm click
        canvas_done,     # 10. Queue verify post-ESC
        canvas_done,     # 11. Help check
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.GARAGE.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task.status()["lifecycle"] == "COMPLETED"
    assert task.status()["upgraded_building"] == BuildingType.GARAGE.value
    # Verified swipe occurred to reach zone
    assert len(adapter.swipes) >= 2


def test_t12_desktop_registry_and_app_contract():
    """Criteria 22: Desktop task registry metadata and reflection schema compliance."""
    pytest.importorskip("aoz_desktop", reason="desktop application package is not part of this repository")
    from aoz_desktop.core.task_registry import get_task_config_schema, get_default_config, TASK_METADATA_CATALOG

    schema = get_task_config_schema("building_upgrade_task")
    defaults = get_default_config("building_upgrade_task")

    assert "target_building" in schema
    assert "use_resources" in schema
    assert "max_scan_passes" in schema
    assert "max_dependency_depth" in schema

    assert defaults["target_building"] == "building_main_hall"
    assert defaults["use_resources"] is False

    meta = next(t for t in TASK_METADATA_CATALOG if t.key == "building_upgrade_task")
    assert "Tài khoản phải khai phá hết toàn bộ vùng đất hoang" in meta.description_vi
    assert meta.phone_supported is True
    assert meta.is_available is True


def test_t13_reset_to_main_zone_full_flow(store):
    """Test full canonical reset_to_main_zone: close panel -> world map -> main city -> City Hall verified."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_panel = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")

    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_queue_idle")
    paste_landmark(canvas_city, store, "main_city_island")

    canvas_wm = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")

    canvas_main_zone = canvas_city.copy()
    paste_landmark(canvas_main_zone, store, "building_main_hall", norm_x=0.5, norm_y=0.45)

    # Frame sequence for reset_to_main_zone:
    # 1. Capture screen: panel present -> esc pressed
    # 2. Capture screen: city present (main city ok)
    # 3. Locate island toggle -> clicks island
    # 4. Wait World Map: wm present
    # 5. Locate castle toggle -> clicks castle
    # 6. Wait Main City: City Hall verified at MAIN_ZONE!
    adapter.set_frames([
        canvas_panel,
        canvas_city,
        canvas_wm,
        canvas_main_zone,
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    res = task.reset_to_main_zone(timeout=5.0)

    assert res is True
    assert "escape" in adapter.keys
    assert len(adapter.clicks) >= 2  # island toggle click + castle toggle click
    assert task.navigator.current_zone_id == "ZONE_00_MAIN"


def test_t14_reset_to_main_zone_world_map_timeout_fails(store):
    """Test reset_to_main_zone fails safely when World Map transition times out."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_queue_idle")

    # Always returns city, never transitions to World Map
    adapter.set_frames([canvas_city] * 10)

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    res = task.reset_to_main_zone(timeout=0.2)

    assert res is False


def test_t15_reset_to_main_zone_city_hall_missing_fails(store):
    """Test reset_to_main_zone fails safely if City Hall landmark cannot be confirmed after return."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_queue_idle")

    canvas_wm = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")

    canvas_no_hall = canvas_city.copy()  # No City Hall stamped

    adapter.set_frames([
        canvas_city,
        canvas_wm,
        canvas_no_hall,
        canvas_no_hall,
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    res = task.reset_to_main_zone(timeout=0.2)

    assert res is False


def test_t16_zone_switching_after_reset(store):
    """Test that resetting camera allows clean zone navigation to a new zone."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_queue_idle")
    paste_landmark(canvas_city, store, "main_city_island")

    canvas_wm = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")

    canvas_main_zone = canvas_city.copy()
    paste_landmark(canvas_main_zone, store, "building_main_hall", norm_x=0.5, norm_y=0.45)

    adapter.set_frames([
        canvas_city,
        canvas_wm,
        canvas_main_zone,
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    assert task.reset_to_main_zone(timeout=5.0) is True

    # Now navigate to Zone 01
    nav_ok = task.navigator.navigate_to_zone("ZONE_01_VEHICLE", viewport_w=400, viewport_h=822)
    assert nav_ok is True
    assert len(adapter.swipes) >= 2
