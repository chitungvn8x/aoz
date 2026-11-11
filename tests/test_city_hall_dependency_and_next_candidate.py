"""
test_city_hall_dependency_and_next_candidate.py

Comprehensive offline targeted test suite for City Hall dependency skip,
candidate blacklisting, next candidate selection across zones, zone safety,
and real evidence validation conforming to user prompt sections 5, 6, 7, 8.
"""

import os
import sys
import cv2
import numpy as np
import pytest

from test_building_upgrade_task import MockDeviceAdapter, paste_landmark

from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeState,
    BuildingType,
    CandidateBuilding,
    CityScanner,
    LandmarkStore,
)
from entry_recovery import EntryRecovery


@pytest.fixture
def store():
    return LandmarkStore()


@pytest.fixture
def entry_rec(store):
    return EntryRecovery(adapter=MockDeviceAdapter(), pattern_dir="patterns")


# ---------------------------------------------------------------------------
# Test 1: Single candidate blocked by City Hall
# ---------------------------------------------------------------------------
def test_01_single_candidate_blocked_by_city_hall(store):
    """Target has 1 candidate. Upgrade panel has City Hall dependency. Aborts safely with BLOCKED_BY_CITY_HALL."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_warrior_barracks", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_requirement_forward")
    paste_landmark(canvas_panel, store, "building_requirement_city")

    adapter.set_frames([
        canvas,          # 1. Entry check
        canvas,          # 2. Scanner view
        canvas_with_up,  # 3. Post click candidate
        canvas_with_up,  # 4. Action menu
        canvas_panel,    # 5. Panel opened
        canvas_panel,    # 6. Dependency check (City Hall blocked)
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.WARRIOR_BARRACKS.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.WARRIOR_BARRACKS.value] = ["ZONE_07_MILITARY"]
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert task.status()["error_code"] == "ERR_BLOCKED_BY_CITY_HALL"
    assert "escape" in adapter.keys
    assert len(task.status()["rejected_candidates"]) == 1


# ---------------------------------------------------------------------------
# Test 2: Candidate 1 blocked, Candidate 2 eligible (Same Zone)
# ---------------------------------------------------------------------------
def test_02_first_blocked_second_eligible(store):
    """First candidate blocked by City Hall; second candidate is eligible and selected for upgrade."""
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    # 2 farms in view
    canvas_2cands = canvas_empty.copy()
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.25, norm_y=0.35)
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.75, norm_y=0.65)

    # Cand 1 has UP and panel with City Hall requirement
    canvas_post_c1 = canvas_2cands.copy()
    paste_landmark(canvas_post_c1, store, "building_action_upgrade")

    canvas_panel_c1 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c1, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c1, store, "building_requirement_forward")
    paste_landmark(canvas_panel_c1, store, "building_requirement_city")

    # Cand 2 has UP and clean panel (eligible)
    canvas_post_c2 = canvas_2cands.copy()
    paste_landmark(canvas_post_c2, store, "building_action_upgrade")

    canvas_panel_c2 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c2, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c2, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas_empty,     # 1. Entry check
        canvas_2cands,    # 2. Scanner view
        # Candidate 1 evaluation:
        canvas_post_c1,   # 3. Post click c1 (UP visible)
        canvas_post_c1,   # 4. Action menu
        canvas_panel_c1,  # 5. Panel opened
        canvas_panel_c1,  # 6. Dependency check -> BLOCKED BY CITY HALL -> ESC!
        # Candidate 2 evaluation:
        canvas_post_c2,   # 7. Post click c2 (UP visible)
        canvas_post_c2,   # 8. Action menu
        canvas_panel_c2,  # 9. Panel opened
        canvas_panel_c2,  # 10. Dependency check -> SUCCESS!
        # Next steps on candidate 2:
        canvas_panel_c2,  # 11. Resource check
        canvas_panel_c2,  # 12. Confirm
        canvas_done,      # 13. Queue verify
        canvas_done,      # 14. Help
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert len(task.status()["rejected_candidates"]) == 1
    # Verify candidate 2 was the upgraded candidate
    upgraded_norm = task._upgraded_building_norm
    assert upgraded_norm is not None
    assert abs(upgraded_norm[0] - 0.75) < 0.1
    assert abs(upgraded_norm[1] - 0.65) < 0.1


# ---------------------------------------------------------------------------
# Test 3: Two candidates, both blocked by City Hall
# ---------------------------------------------------------------------------
def test_03_two_candidates_both_blocked(store):
    """Both candidates in zone require City Hall; task returns BLOCKED_BY_CITY_HALL (not NOT_FOUND)."""
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_2cands = canvas_empty.copy()
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.25, norm_y=0.35)
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.75, norm_y=0.65)

    canvas_post = canvas_2cands.copy()
    paste_landmark(canvas_post, store, "building_action_upgrade")

    canvas_panel_blocked = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_blocked, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_blocked, store, "building_requirement_forward")
    paste_landmark(canvas_panel_blocked, store, "building_requirement_city")

    adapter.set_frames([
        canvas_empty,          # 1. Entry check
        canvas_2cands,         # 2. Scanner view
        # Candidate 1:
        canvas_post,           # 3. Post click c1
        canvas_post,           # 4. Action menu
        canvas_panel_blocked,  # 5. Panel
        canvas_panel_blocked,  # 6. Dependency check (blocked)
        # Candidate 2:
        canvas_post,           # 7. Post click c2
        canvas_post,           # 8. Action menu
        canvas_panel_blocked,  # 9. Panel
        canvas_panel_blocked,  # 10. Dependency check (blocked)
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert task.status()["error_code"] == "ERR_BLOCKED_BY_CITY_HALL"
    assert len(task.status()["rejected_candidates"]) == 2


# ---------------------------------------------------------------------------
# Test 4: Only one candidate and blocked
# ---------------------------------------------------------------------------
def test_04_only_one_candidate_and_blocked(store):
    """Single candidate detected and blocked by City Hall; terminates BLOCKED_BY_CITY_HALL."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_hospital", norm_x=0.45, norm_y=0.55)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_requirement_forward")
    paste_landmark(canvas_panel, store, "building_requirement_city")

    adapter.set_frames([
        canvas,
        canvas,
        canvas_with_up,
        canvas_with_up,
        canvas_panel,
        canvas_panel,
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.HOSPITAL.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.HOSPITAL.value] = ["ZONE_02_CORE_SERVICES"]
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert len(task.status()["rejected_candidates"]) == 1


# ---------------------------------------------------------------------------
# Test 5: Candidate 1 blocked in Zone 1, Candidate 2 in Zone 2
# ---------------------------------------------------------------------------
def test_05_candidate_1_in_zone_1_candidate_2_in_zone_2(store, entry_rec):
    """Candidate 1 in Zone 1 blocked by City Hall; task resets to MAIN_ZONE, navigates to Zone 2, succeeds on Candidate 2."""
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    # Zone 1 view: Hospital cand 1
    canvas_z1 = canvas_empty.copy()
    paste_landmark(canvas_z1, store, "building_hospital", norm_x=0.4, norm_y=0.4)
    canvas_post_c1 = canvas_z1.copy()
    paste_landmark(canvas_post_c1, store, "building_action_upgrade")

    canvas_panel_c1 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c1, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c1, store, "building_requirement_forward")
    paste_landmark(canvas_panel_c1, store, "building_requirement_city")

    # Reset frames between zones:
    canvas_panel_esc = np.zeros((650, 400, 3), dtype=np.uint8)
    canvas_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "main_city_island")
    canvas_wm = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")
    canvas_ret = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_ret, store, "main_city_island")
    canvas_hall = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_hall, store, "building_main_hall")

    # Zone 2 view: Hospital cand 2
    canvas_z2 = canvas_empty.copy()
    paste_landmark(canvas_z2, store, "building_hospital", norm_x=0.6, norm_y=0.6)
    canvas_post_c2 = canvas_z2.copy()
    paste_landmark(canvas_post_c2, store, "building_action_upgrade")

    canvas_panel_c2 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c2, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c2, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    frames = [
        canvas_empty,      # Entry
        # Zone 1:
        canvas_z1,         # Zone 1 view
        canvas_post_c1,    # Click cand 1
        canvas_post_c1,    # Action menu
        canvas_panel_c1,   # Panel opened
        canvas_panel_c1,   # City Hall blocked!
        # Reset to MAIN_ZONE before Zone 2:
        canvas_panel_esc,
        canvas_city,
        canvas_wm,
        canvas_ret,
        canvas_hall,
        # Zone 2:
        canvas_z2,         # Zone 2 view
        canvas_post_c2,    # Click cand 2
        canvas_post_c2,    # Action menu
        canvas_panel_c2,   # Panel opened
        canvas_panel_c2,   # Dependency OK
        canvas_panel_c2,   # Resource OK
        canvas_panel_c2,   # Confirm
        canvas_done,       # Queue busy
        canvas_done,       # Help
    ]
    adapter.set_frames(frames)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.HOSPITAL.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    # Configure 2 valid registered zones for Hospital
    task.navigator.building_to_zones[BuildingType.HOSPITAL.value] = ["ZONE_02_CORE_SERVICES", "ZONE_07_MILITARY"]

    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert len(task.status()["rejected_candidates"]) == 1
    assert task._upgraded_zone_id == "ZONE_07_MILITARY"


# ---------------------------------------------------------------------------
# Test 6: Multiple candidates of same type in same zone
# ---------------------------------------------------------------------------
def test_06_multiple_candidates_same_zone(store):
    """Zone contains 3 farms. Candidates 1 & 2 are blocked; Candidate 3 is eligible."""
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_3cands = canvas_empty.copy()
    paste_landmark(canvas_3cands, store, "building_farm", norm_x=0.2, norm_y=0.3)
    paste_landmark(canvas_3cands, store, "building_farm", norm_x=0.5, norm_y=0.5)
    paste_landmark(canvas_3cands, store, "building_farm", norm_x=0.8, norm_y=0.7)

    canvas_post = canvas_3cands.copy()
    paste_landmark(canvas_post, store, "building_action_upgrade")

    canvas_panel_blocked = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_blocked, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_blocked, store, "building_requirement_forward")
    paste_landmark(canvas_panel_blocked, store, "building_requirement_city")

    canvas_panel_ok = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_ok, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_ok, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas_empty,          # Entry
        canvas_3cands,         # View with 3 farms
        # Cand 1 (blocked):
        canvas_post,
        canvas_post,
        canvas_panel_blocked,
        canvas_panel_blocked,
        # Cand 2 (blocked):
        canvas_post,
        canvas_post,
        canvas_panel_blocked,
        canvas_panel_blocked,
        # Cand 3 (ok):
        canvas_post,
        canvas_post,
        canvas_panel_ok,
        canvas_panel_ok,
        canvas_panel_ok,       # Resource check
        canvas_panel_ok,       # Confirm
        canvas_done,           # Queue verify
        canvas_done,           # Help
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert len(task.status()["rejected_candidates"]) == 2


# ---------------------------------------------------------------------------
# Test 7: Candidate blacklist prevents re-selecting rejected candidate
# ---------------------------------------------------------------------------
def test_07_no_reselection_of_rejected_candidate(store):
    """Rejected candidate is blacklisted and never re-selected on repeated scan or query."""
    scanner = CityScanner(adapter=MockDeviceAdapter(), landmark_store=store, target_building="building_farm")

    # Initially not blacklisted
    assert scanner.is_visited_or_blacklisted(0.35, 0.45, zone_id="ZONE_01") is False

    # Mark blacklisted
    scanner.mark_blacklisted(0.35, 0.45, zone_id="ZONE_01")

    # Now verified blacklisted
    assert scanner.is_visited_or_blacklisted(0.35, 0.45, zone_id="ZONE_01") is True
    assert scanner.is_visited_or_blacklisted(0.36, 0.46, zone_id="ZONE_01") is True  # within 0.08 threshold


# ---------------------------------------------------------------------------
# Test 8: No forward click when City Hall blocked
# ---------------------------------------------------------------------------
def test_08_no_forward_click_when_city_hall_blocked(store):
    """When City Hall dependency is matched, FORWARD_CLICK_COUNT is exactly 0."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_academy", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_requirement_forward", norm_x=0.85, norm_y=0.62)
    paste_landmark(canvas_panel, store, "building_requirement_city", norm_x=0.5, norm_y=0.62)

    adapter.set_frames([canvas, canvas, canvas_with_up, canvas_with_up, canvas_panel, canvas_panel])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.ACADEMY.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.ACADEMY.value] = ["ZONE_02_CORE_SERVICES"]
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    # Verify forward button was never clicked
    for click_x, click_y in adapter.clicks:
        norm_x = click_x / float(adapter.width)
        norm_y = click_y / float(adapter.height)
        # Forward button was at (0.85, 0.62)
        assert not (abs(norm_x - 0.85) < 0.05 and abs(norm_y - 0.62) < 0.05)


# ---------------------------------------------------------------------------
# Test 9: No upgrade of City Hall
# ---------------------------------------------------------------------------
def test_09_no_upgrade_city_hall(store):
    """Task never upgrades City Hall when target is another building blocked by City Hall."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_depot", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_requirement_city")

    adapter.set_frames([canvas, canvas, canvas_with_up, canvas_with_up, canvas_panel, canvas_panel])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.DEPOT.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.DEPOT.value] = ["ZONE_02_CORE_SERVICES"]
    task.run()

    assert task._upgraded_building != BuildingType.MAIN_HALL.value


# ---------------------------------------------------------------------------
# Test 10: No infinite loop
# ---------------------------------------------------------------------------
def test_10_no_infinite_loop(store):
    """Task finishes deterministically without infinite loop when multiple candidates are blocked."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_farm", norm_x=0.3, norm_y=0.3)

    canvas_up = canvas.copy()
    paste_landmark(canvas_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_requirement_city")

    # Supply limited frames
    adapter.set_frames([canvas, canvas, canvas_up, canvas_up, canvas_panel, canvas_panel])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL


# ---------------------------------------------------------------------------
# Test 11: Candidate identity across camera movements
# ---------------------------------------------------------------------------
def test_11_candidate_identity_not_confused_by_camera_movement(store):
    """Candidate identity distinguishes candidates with same screen coordinate across different zones."""
    cand_z1 = CandidateBuilding(building_type="building_farm", norm_x=0.4, norm_y=0.5, screen_x=160, screen_y=200, confidence=0.8, pass_index=0, zone_id="ZONE_01")
    cand_z2 = CandidateBuilding(building_type="building_farm", norm_x=0.4, norm_y=0.5, screen_x=160, screen_y=200, confidence=0.8, pass_index=0, zone_id="ZONE_02")

    assert cand_z1.candidate_id != cand_z2.candidate_id
    assert "ZONE_01" in cand_z1.candidate_id
    assert "ZONE_02" in cand_z2.candidate_id


# ---------------------------------------------------------------------------
# Test 12: RESET_TO_MAIN_ZONE between two zones
# ---------------------------------------------------------------------------
def test_12_reset_to_main_zone_between_zones(store, entry_rec):
    """When switching zones, reset_to_main_zone() is invoked and updates current_zone_id to ZONE_00_MAIN."""
    adapter = MockDeviceAdapter()
    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    canvas_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "main_city_island")
    canvas_wm = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")
    canvas_ret = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_ret, store, "main_city_island")
    canvas_hall = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_hall, store, "building_main_hall")

    adapter.set_frames([canvas_panel, canvas_city, canvas_wm, canvas_ret, canvas_hall])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    task.navigator.current_zone_id = "ZONE_01"

    ok = task.reset_to_main_zone()
    assert ok is True
    assert task.navigator.current_zone_id == "ZONE_00_MAIN"


# ---------------------------------------------------------------------------
# Test 13: Popup handling during reset
# ---------------------------------------------------------------------------
def test_13_popup_handling_during_reset(store, entry_rec):
    """Popup appearing during reset_to_main_zone is dismissed cleanly by EntryRecovery."""
    adapter = MockDeviceAdapter()
    canvas_popup = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_popup, store, "entry_popup_close")

    canvas_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "main_city_island")
    canvas_wm = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")
    canvas_ret = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_ret, store, "main_city_island")
    canvas_hall = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_hall, store, "building_main_hall")

    adapter.set_frames([canvas_popup, canvas_city, canvas_wm, canvas_ret, canvas_hall])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    ok = task.reset_to_main_zone()
    assert ok is True
    assert task.navigator.current_zone_id == "ZONE_00_MAIN"


# ---------------------------------------------------------------------------
# Test 14: Scan incomplete when coverage boundary not reached
# ---------------------------------------------------------------------------
def test_14_scan_incomplete_when_coverage_boundary_not_reached(store):
    """When require_full_coverage=True and coverage incomplete, returns SCAN_INCOMPLETE."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    adapter.set_frames([canvas] * 10)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1, require_full_coverage=True)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = []
    task.scanner.coverage_complete = False

    result = task.run()
    assert result == BuildingUpgradeResult.SCAN_INCOMPLETE


# ---------------------------------------------------------------------------
# Test 15: Eligible candidate transitions to Resource Guard
# ---------------------------------------------------------------------------
def test_15_eligible_candidate_transitions_to_resource_guard(store):
    """Viable candidate with satisfied dependencies transitions directly to CHECKING_RESOURCES state."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_farm", norm_x=0.5, norm_y=0.5)

    canvas_up = canvas.copy()
    paste_landmark(canvas_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_resource_more")  # triggers resource guard safe exit

    adapter.set_frames([
        canvas,
        canvas,
        canvas_up,
        canvas_up,
        canvas_panel,  # Panel check
        canvas_panel,  # Dependency check (no forward -> SUCCESS)
        canvas_panel,  # Resource check (more button detected)
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1, use_resources=False)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    result = task.run()

    # Handled by Resource Guard: use_resources=False with missing resources -> INSUFFICIENT_RESOURCES
    assert result == BuildingUpgradeResult.INSUFFICIENT_RESOURCES
    assert any(e.get("to_state") == BuildingUpgradeState.CHECKING_RESOURCES.value for e in task.events)


# ---------------------------------------------------------------------------
# Test 16: Queue Guard enforces max one upgrade
# ---------------------------------------------------------------------------
def test_16_queue_guard_enforces_max_one_upgrade(store):
    """When queue is 1/1 busy initially, stops immediately with QUEUE_BUSY and 0 upgrade clicks."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_busy")
    adapter.set_frames([canvas, canvas])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.QUEUE_BUSY
    assert len(adapter.clicks) == 0


# ---------------------------------------------------------------------------
# Test 17: Real evidence from Live Test building_academy Lv.13 blocked by City Hall
# ---------------------------------------------------------------------------
def test_17_real_evidence_building_academy_lv13_blocked_by_city_hall(store):
    """Uses real screenshot from Live Test to verify building_academy Lv.13 is correctly blocked by City Hall Lv.14."""
    live_frame_path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "live_validation_output",
        "live_dependency_test",
        "05_upgrade_panel_opened.png",
    )
    if not os.path.exists(live_frame_path):
        pytest.skip(f"Live evidence screenshot not found at {live_frame_path}")

    real_sc = cv2.imread(live_frame_path)
    assert real_sc is not None

    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_academy", norm_x=0.5, norm_y=0.5)

    canvas_up = canvas.copy()
    paste_landmark(canvas_up, store, "building_action_upgrade")

    adapter.set_frames([
        canvas,    # Entry
        canvas,    # Scanner
        canvas_up, # Candidate click
        canvas_up, # UP action menu
        real_sc,   # Upgrade panel opened (Real screenshot from Farm_Phone_01)
        real_sc,   # Dependency check on real screenshot
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.ACADEMY.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.ACADEMY.value] = ["ZONE_02_CORE_SERVICES"]
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert task.status()["error_code"] == "ERR_BLOCKED_BY_CITY_HALL"
    assert "escape" in adapter.keys
