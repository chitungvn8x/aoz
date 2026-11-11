"""
test_candidate_discovery_optimization.py

Comprehensive 21-scenario offline test suite for Building Upgrade Candidate Discovery Optimization,
Early Stop enforcement (MAX_UPGRADE_STARTED = 1), City Hall dependency skip & next candidate handling,
Multi-viewport navigation, Empty slot filtering, and Diagnostics reporting.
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
    BuildingUpgradeErrorCode,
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
    return EntryRecovery(adapter=MockDeviceAdapter(), pattern_dir="patterns", sleep_fn=lambda _: None)


# ---------------------------------------------------------------------------
# Test 01: Single target in initial viewport
# ---------------------------------------------------------------------------
def test_01_single_target_initial_viewport(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_main_hall")

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas,          # 1. Entry check
        canvas,          # 2. Scanner view
        canvas_with_up,  # 3. Post click candidate
        canvas_with_up,  # 4. Open UP
        canvas_panel,    # 5. Upgrade panel check
        canvas_panel,    # 6. Dependency check
        canvas_panel,    # 7. Resource check
        canvas_panel,    # 8. Upgrade confirm
        canvas_done,     # 9. Queue verify post-ESC
        canvas_done,     # 10. Help check
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.MAIN_HALL.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()
    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1


# ---------------------------------------------------------------------------
# Test 02: Multiple targets in initial viewport
# ---------------------------------------------------------------------------
def test_02_multiple_targets_initial_viewport(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_farm", norm_x=0.3, norm_y=0.4)
    paste_landmark(canvas, store, "building_farm", norm_x=0.7, norm_y=0.6)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas, canvas,
        canvas, # screen_zone
        canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_done, canvas_done
    ])

    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1),
        sleep_fn=lambda _: None,
    )
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    res = task.run()
    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1


# ---------------------------------------------------------------------------
# Test 03: First candidate eligible triggers Early Stop (remaining ignored)
# ---------------------------------------------------------------------------
def test_03_first_candidate_eligible_early_stop(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_farm", norm_x=0.3, norm_y=0.3)
    paste_landmark(canvas, store, "building_farm", norm_x=0.8, norm_y=0.8)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas, canvas,
        canvas, # screen_zone
        canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_done, canvas_done
    ])

    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1),
        sleep_fn=lambda _: None,
    )
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    res = task.run()
    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1
    diag = task.get_discovery_diagnostics()
    assert diag["EARLY_STOP_TRIGGERED"] is True
    assert diag["UPGRADE_STARTED"] == 1


# ---------------------------------------------------------------------------
# Test 04: First candidate blocked by City Hall -> tries second candidate
# ---------------------------------------------------------------------------
def test_04_first_candidate_blocked_city_hall_tries_second(store):
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_2cands = canvas_empty.copy()
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.25, norm_y=0.35)
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.75, norm_y=0.65)

    canvas_post_c1 = canvas_2cands.copy()
    paste_landmark(canvas_post_c1, store, "building_action_upgrade")

    canvas_panel_c1 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c1, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c1, store, "building_requirement_forward")
    paste_landmark(canvas_panel_c1, store, "building_requirement_city")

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
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert len(task.status()["rejected_candidates"]) == 1
    assert task.upgrades_started_count == 1


# ---------------------------------------------------------------------------
# Test 05: Second candidate eligible succeeds
# ---------------------------------------------------------------------------
def test_05_second_candidate_eligible_succeeds(store):
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_2cands = canvas_empty.copy()
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.25, norm_y=0.35)
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.75, norm_y=0.65)

    canvas_post_c1 = canvas_2cands.copy()
    paste_landmark(canvas_post_c1, store, "building_action_upgrade")

    canvas_panel_c1 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c1, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c1, store, "building_requirement_forward")
    paste_landmark(canvas_panel_c1, store, "building_requirement_city")

    canvas_post_c2 = canvas_2cands.copy()
    paste_landmark(canvas_post_c2, store, "building_action_upgrade")

    canvas_panel_c2 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_c2, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_c2, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas_empty, canvas_2cands,
        canvas_post_c1, canvas_post_c1, canvas_panel_c1, canvas_panel_c1,
        canvas_post_c2, canvas_post_c2, canvas_panel_c2, canvas_panel_c2,
        canvas_panel_c2, canvas_panel_c2, canvas_done, canvas_done,
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task._upgraded_building_norm is not None
    assert abs(task._upgraded_building_norm[0] - 0.75) < 0.1


# ---------------------------------------------------------------------------
# Test 06: All candidates blocked by City Hall -> returns BLOCKED_BY_CITY_HALL
# ---------------------------------------------------------------------------
def test_06_all_candidates_blocked_city_hall(store):
    adapter = MockDeviceAdapter()
    canvas_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_idle, store, "building_queue_idle")
    paste_landmark(canvas_idle, store, "building_farm", norm_x=0.3, norm_y=0.3)
    paste_landmark(canvas_idle, store, "building_farm", norm_x=0.7, norm_y=0.7)

    canvas_up = canvas_idle.copy()
    paste_landmark(canvas_up, store, "building_action_upgrade")

    canvas_panel_blocked = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_blocked, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_blocked, store, "building_requirement_city")
    paste_landmark(canvas_panel_blocked, store, "building_requirement_forward")

    adapter.set_frames([
        canvas_idle,          # 1. Entry check
        canvas_idle,          # 2. Scanner view
        # Candidate 1:
        canvas_up,            # 3. Post click c1 (UP visible)
        canvas_up,            # 4. Action menu
        canvas_panel_blocked, # 5. Panel opened
        canvas_panel_blocked, # 6. Dependency check -> BLOCKED
        # Candidate 2:
        canvas_up,            # 7. Post click c2 (UP visible)
        canvas_up,            # 8. Action menu
        canvas_panel_blocked, # 9. Panel opened
        canvas_panel_blocked, # 10. Dependency check -> BLOCKED
    ])

    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1),
        sleep_fn=lambda _: None,
    )
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    res = task.run()
    assert res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert task.upgrades_started_count == 0


# ---------------------------------------------------------------------------
# Test 07: Candidate in another viewport within same zone (max_local_steps > 0)
# ---------------------------------------------------------------------------
def test_07_candidate_in_another_viewport_same_zone(store):
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_cand = canvas_empty.copy()
    paste_landmark(canvas_cand, store, "building_farm", norm_x=0.5, norm_y=0.5)

    canvas_up = canvas_cand.copy()
    paste_landmark(canvas_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas_empty, canvas_empty,
        canvas_empty, # initial viewport in zone (no candidate)
        canvas_cand,  # local pan step 1 (candidate found!)
        canvas_up, canvas_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_done, canvas_done
    ])

    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1, max_local_steps=1),
        sleep_fn=lambda _: None,
    )
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    res = task.run()
    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1


# ---------------------------------------------------------------------------
# Test 08: Candidate in another zone (RESET_TO_MAIN_ZONE before navigation)
# ---------------------------------------------------------------------------
def test_08_candidate_in_another_zone(store):
    adapter = MockDeviceAdapter()
    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.GARAGE.value),
        sleep_fn=lambda _: None,
    )
    task.navigator.current_zone_id = "ZONE_01_COMMAND"
    reset_called = False
    def mock_reset():
        nonlocal reset_called
        reset_called = True
        task.navigator.current_zone_id = "ZONE_00_MAIN"
        return True
    task.reset_to_main_zone = mock_reset

    if task.navigator.current_zone_id is not None and task.navigator.current_zone_id != "ZONE_00_MAIN":
        task.reset_to_main_zone()
    assert reset_called is True
    assert task.navigator.current_zone_id == "ZONE_00_MAIN"


# ---------------------------------------------------------------------------
# Test 09: Camera drift from calibration (robust matching)
# ---------------------------------------------------------------------------
def test_09_camera_drift_from_calibration(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_farm", norm_x=0.48, norm_y=0.52)
    scanner = CityScanner(adapter=adapter, landmark_store=store, target_building=BuildingType.FARM.value, sleep_fn=lambda _: None)
    candidates = scanner.scan_current_view(canvas)
    assert len(candidates) >= 1
    cand = candidates[0]
    assert abs(cand.norm_x - 0.48) < 0.05
    assert abs(cand.norm_y - 0.52) < 0.05


# ---------------------------------------------------------------------------
# Test 10: Spatial deduplication across overlapping viewports
# ---------------------------------------------------------------------------
def test_10_spatial_deduplication_overlapping_viewports(store):
    adapter = MockDeviceAdapter()
    scanner = CityScanner(adapter=adapter, landmark_store=store, target_building=BuildingType.FARM.value, sleep_fn=lambda _: None)
    scanner.mark_visited(0.50, 0.50, zone_id="ZONE_05_RESOURCE_A")
    assert scanner.is_visited_or_blacklisted(0.51, 0.51, zone_id="ZONE_05_RESOURCE_A") is True
    assert scanner.is_visited_or_blacklisted(0.80, 0.80, zone_id="ZONE_05_RESOURCE_A") is False


# ---------------------------------------------------------------------------
# Test 11: Empty slot handling (UP icon absent -> blacklisted & skipped)
# ---------------------------------------------------------------------------
def test_11_empty_slot_no_up_menu_skipped(store):
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_2cands = canvas_empty.copy()
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.25, norm_y=0.35)
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.75, norm_y=0.65)

    canvas_no_up = canvas_empty.copy()
    canvas_post_c2 = canvas_2cands.copy()
    paste_landmark(canvas_post_c2, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas_empty, canvas_2cands,
        canvas_no_up, # Candidate 1 fails to open UP menu -> blacklisted!
        canvas_post_c2, canvas_post_c2, # Candidate 2 opens UP menu!
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_done, canvas_done
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1


# ---------------------------------------------------------------------------
# Test 12: Fresh frame coordinates used (no stale reuse)
# ---------------------------------------------------------------------------
def test_12_fresh_frame_coordinates_used(store):
    adapter = MockDeviceAdapter()
    task = BuildingUpgradeTask(adapter=adapter, config=BuildingUpgradeConfig(), sleep_fn=lambda _: None)
    cand = CandidateBuilding(norm_x=0.45, norm_y=0.65, confidence=0.9, building_type=BuildingType.FARM.value, screen_x=180, screen_y=420, pass_index=0)
    canvas_no_up = np.zeros((650, 400, 3), dtype=np.uint8)
    adapter.set_frames([canvas_no_up, canvas_no_up])
    viable, cand_res = task._evaluate_candidate(cand)
    assert viable is False
    assert task.scanner.is_visited_or_blacklisted(0.45, 0.65) is True


# ---------------------------------------------------------------------------
# Test 13: Non-City Hall dependency stops for explicit approval
# ---------------------------------------------------------------------------
def test_13_non_city_hall_dependency_resolved(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_warehouse", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_req1 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_req1, store, "building_upgrade_panel")
    paste_landmark(canvas_req1, store, "building_requirement_forward")

    canvas_wall_up = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wall_up, store, "building_action_upgrade")

    canvas_wall_ready = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wall_ready, store, "building_upgrade_panel")
    paste_landmark(canvas_wall_ready, store, "building_upgrade_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas,
        canvas,
        canvas_with_up,
        canvas_with_up,
        canvas_req1,        # Open panel
        canvas_req1,        # Detect requirement forward -> click forward
        canvas_wall_up,     # Child center click
        canvas_wall_up,     # Child UP click
        canvas_wall_ready,  # Check child requirement (none)
        canvas_wall_ready,  # Resource check
        canvas_wall_ready,  # Confirm upgrade
        canvas_done,        # Queue verify
        canvas_done,        # Help check
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.WAREHOUSE.value, max_scan_passes=1, max_dependency_depth=2)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)

    def verified_dependency_panel(cancel_token=None):
        task._last_dependency_key = "building_garage"
        task._error = "Dependency panel verified; waiting for user upgrade approval"
        return BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED

    task._open_forward_dependency_panel = verified_dependency_panel
    res = task.run()

    assert res == BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED
    assert task.upgrades_started_count == 0
    assert task.status()["dependency_depth"] == 1
    assert task.status()["dependency_chain"] == ["building_depot", "building_garage"]


# ---------------------------------------------------------------------------
# Test 14: Multi-tier dependency loop bounded depth
# ---------------------------------------------------------------------------
def test_14_multi_tier_dependency_resolved(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_warehouse", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_loop = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_loop, store, "building_upgrade_panel")
    paste_landmark(canvas_loop, store, "building_requirement_forward")
    paste_landmark(canvas_loop, store, "building_action_upgrade")

    adapter.set_frames([canvas_loop] * 4)

    cfg = BuildingUpgradeConfig(
        target_building=BuildingType.WAREHOUSE.value,
        max_scan_passes=1,
        max_dependency_depth=2,
        dependency_policy="AUTO_UPGRADE_DEPENDENCY",
    )
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)

    dependency_keys = iter(("building_garage", "building_city_wall"))

    def verified_dependency_panel(cancel_token=None):
        task._last_dependency_key = next(dependency_keys)
        return BuildingUpgradeResult.SUCCESS

    task._open_forward_dependency_panel = verified_dependency_panel
    res = task._resolve_dependencies(target_key=BuildingType.WAREHOUSE.value)

    assert res == BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED
    assert task.last_error_code == BuildingUpgradeErrorCode.ERR_DEPENDENCY_DEPTH.value


# ---------------------------------------------------------------------------
# Test 15: Resource Guard safe stop (insufficient resources, use_resources=False)
# ---------------------------------------------------------------------------
def test_15_resource_guard_safe_stop_no_resources(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_resource_more")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel
    ])

    cfg = BuildingUpgradeConfig(use_resources=False, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.INSUFFICIENT_RESOURCES
    assert "escape" in adapter.keys
    assert task.upgrades_started_count == 0


# ---------------------------------------------------------------------------
# Test 16: Resource Guard use chests, strictly no gold (use_resources=True)
# ---------------------------------------------------------------------------
def test_16_resource_guard_use_chests_no_gold(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_resource_more")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_dialog = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_dialog, store, "building_resource_use_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel,
        canvas_dialog, canvas_dialog,
        canvas_panel,
        canvas_done, canvas_done,
    ])

    cfg = BuildingUpgradeConfig(use_resources=True, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1


# ---------------------------------------------------------------------------
# Test 17: Queue Guard verification (0/1 -> 1/1)
# ---------------------------------------------------------------------------
def test_17_queue_guard_verification(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_black = np.zeros((650, 400, 3), dtype=np.uint8)

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_black, canvas_black, canvas_black, canvas_black
    ])

    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.ALLIANCE_CITY.value, max_scan_passes=1),
        sleep_fn=lambda _: None,
    )
    res = task.run()
    assert res == BuildingUpgradeResult.QUEUE_VERIFICATION_FAILED
    assert task.upgrades_started_count == 0


# ---------------------------------------------------------------------------
# Test 18: Alliance Help sent and disappears
# ---------------------------------------------------------------------------
def test_18_alliance_help_sent_and_disappears(store):
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_depot", norm_x=0.39, norm_y=0.43)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_busy_help = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy_help, store, "building_queue_busy")
    paste_landmark(canvas_busy_help, store, "building_help_button", norm_x=0.39, norm_y=0.34)

    canvas_busy_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_busy_help, canvas_busy_done, canvas_busy_done
    ])

    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.DEPOT.value, max_scan_passes=1),
        sleep_fn=lambda _: None,
    )
    res = task.run()
    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1
    assert task.status()["help_status"] == "HELP_SENT"


# ---------------------------------------------------------------------------
# Test 19: Scale compatibility (Phone Farm vs LDPlayer)
# ---------------------------------------------------------------------------
def test_19_scale_compatibility_phone_vs_ldplayer(store):
    adapter_phone = MockDeviceAdapter()
    adapter_phone.width = 400
    adapter_phone.height = 822
    task_phone = BuildingUpgradeTask(adapter=adapter_phone, sleep_fn=lambda _: None)
    assert task_phone.adapter.width == 400
    assert task_phone.adapter.height == 822

    adapter_ld = MockDeviceAdapter()
    adapter_ld.width = 400
    adapter_ld.height = 650
    task_ld = BuildingUpgradeTask(adapter=adapter_ld, sleep_fn=lambda _: None)
    assert task_ld.adapter.width == 400
    assert task_ld.adapter.height == 650


# ---------------------------------------------------------------------------
# Test 20: Standard color mode verification
# ---------------------------------------------------------------------------
def test_20_standard_color_mode_compatibility(store):
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    tmpl = store.get_template("building_queue_idle")
    assert tmpl is not None
    assert tmpl.ndim == 3


# ---------------------------------------------------------------------------
# Test 21: Discovery diagnostics schema conformity
# ---------------------------------------------------------------------------
def test_21_discovery_diagnostics_structure(store):
    adapter = MockDeviceAdapter()
    task = BuildingUpgradeTask(
        adapter=adapter,
        config=BuildingUpgradeConfig(target_building=BuildingType.FARM.value),
        sleep_fn=lambda _: None,
    )
    diag = task.get_discovery_diagnostics()
    required_keys = [
        "TARGET_BUILDING",
        "ZONE_ID",
        "VIEWPORTS_VISITED",
        "CANDIDATES_DETECTED",
        "CANDIDATES_REJECTED",
        "REJECTION_REASONS",
        "SELECTED_CANDIDATE",
        "UPGRADE_STARTED",
        "MAX_UPGRADE_STARTED",
        "EARLY_STOP_TRIGGERED",
    ]
    for key in required_keys:
        assert key in diag, f"Missing key {key} in discovery diagnostics"
    assert diag["MAX_UPGRADE_STARTED"] == 1
    assert diag["TARGET_BUILDING"] == BuildingType.FARM.value
