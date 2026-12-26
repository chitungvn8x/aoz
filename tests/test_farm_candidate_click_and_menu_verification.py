"""
test_farm_candidate_click_and_menu_verification.py

Comprehensive offline test suite verifying:
1. Candidate #1 click non-response (CLICK_NOT_CONFIRMED, single retry, clean rejection).
2. Candidate #2 menu opened with weak full-template match (Tier-2 secondary core-arrow recognition).
3. Candidate #3 successful click and UP (Tier-1 primary match).
4. Building-aware safe target positioning (grounding offset for farm/refinery, zero offset for main hall/academy).
5. Fresh-frame click retry on non-response.
6. Strict suppression of retry once menu has opened.
7. Distinct candidate rejection classifications.
8. City Hall dependency skip and blacklisting.
9. Phone Farm and LDPlayer coordinate mapping.
10. Building upgrade end-to-end multi-candidate flow with MAX_UPGRADE_STARTED = 1.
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
    CandidateRejectionReason,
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
# Test 01: Safe target positioning (Building-aware vs Generic)
# ---------------------------------------------------------------------------
def test_01_safe_target_positioning_building_aware():
    # 1. Farm candidate with bbox (w=46, h=41)
    cand_farm = CandidateBuilding(
        building_type="building_farm",
        norm_x=0.22,
        norm_y=0.45,
        screen_x=88,
        screen_y=370,
        confidence=0.60,
        pass_index=0,
        bbox=(64, 349, 46, 41),
    )
    nx, ny, sx, sy = cand_farm.get_safe_click_point(viewport_w=400, viewport_h=822)
    # Expected vertical offset: int(41 * 0.35) = 14 px
    assert sx == 88
    assert sy == 370 + 14
    assert sy == 384
    assert abs(nx - (88 / 400.0)) < 1e-4
    assert abs(ny - (384 / 822.0)) < 1e-4

    # 2. Generic candidate (City Hall or Academy) -> zero offset
    cand_hall = CandidateBuilding(
        building_type="building_main_hall",
        norm_x=0.50,
        norm_y=0.50,
        screen_x=200,
        screen_y=411,
        confidence=0.80,
        pass_index=0,
        bbox=(150, 360, 100, 102),
    )
    nx_h, ny_h, sx_h, sy_h = cand_hall.get_safe_click_point(viewport_w=400, viewport_h=822)
    assert sx_h == 200
    assert sy_h == 411
    assert abs(nx_h - 0.50) < 1e-4
    assert abs(ny_h - (411 / 822.0)) < 1e-4


# ---------------------------------------------------------------------------
# Test 02: Candidate #1 click non-response (CLICK_NOT_CONFIRMED, retry 1x, reject)
# ---------------------------------------------------------------------------
def test_02_candidate_1_click_non_response_and_single_retry(store):
    adapter = MockDeviceAdapter()
    config = BuildingUpgradeConfig(target_building="building_farm")
    task = BuildingUpgradeTask(adapter=adapter, config=config, sleep_fn=lambda _: None)

    # Frame before and after click are identical (non-response)
    static_frame = np.full((822, 400, 3), 120, dtype=np.uint8)
    adapter.set_frames([
        static_frame,  # pre-click
        static_frame,  # post-click 1 (no change)
        static_frame,  # pre-retry
        static_frame,  # post-retry (no change)
    ])

    cand = CandidateBuilding(
        building_type="building_farm",
        norm_x=0.22,
        norm_y=0.45,
        screen_x=88,
        screen_y=370,
        confidence=0.60,
        pass_index=0,
        bbox=(64, 349, 46, 41),
    )

    viable, res = task._evaluate_candidate(cand, zone_id="ZONE_05_RESOURCE_A")

    assert viable is False
    assert res == BuildingUpgradeResult.TECHNICAL_FAILURE
    assert cand.rejection_reason == CandidateRejectionReason.CLICK_NOT_CONFIRMED.value
    # Exactly 2 clicks (1 initial + 1 controlled retry)
    assert cand.click_attempts == 2
    assert len(adapter.clicks) == 2
    # ESC key pressed on safe exit
    assert "escape" in adapter.keys
    # Blacklisted in scanner
    assert task.scanner.is_visited_or_blacklisted(cand.norm_x, cand.norm_y, zone_id="ZONE_05_RESOURCE_A")


# ---------------------------------------------------------------------------
# Test 03: Candidate #2 menu opened with weak full match -> Secondary Core-Arrow PASS
# ---------------------------------------------------------------------------
def test_03_candidate_2_secondary_core_arrow_recognition(store):
    adapter = MockDeviceAdapter()
    config = BuildingUpgradeConfig(target_building="building_farm")
    task = BuildingUpgradeTask(adapter=adapter, config=config, sleep_fn=lambda _: None)

    # Base frame
    frame_init = np.full((822, 400, 3), 100, dtype=np.uint8)

    # Post click frame: Action menu pops up with significant difference
    frame_post = frame_init.copy()
    cv2.circle(frame_post, (132, 404), 25, (200, 200, 200), -1)
    cv2.circle(frame_post, (208, 407), 25, (150, 180, 220), -1)

    # Paste real building_action_upgrade template with altered background to simulate Candidate 2
    up_tmpl = store.get_template("building_action_upgrade")
    assert up_tmpl is not None
    th, tw = up_tmpl.shape[:2]

    degraded_up = up_tmpl.copy()
    degraded_up[30:, :] = cv2.add(degraded_up[30:, :], 70)
    frame_post[381:381+th, 186:186+tw] = degraded_up

    # Panel frame
    frame_panel = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(frame_panel, store, "building_upgrade_panel")

    adapter.set_frames([
        frame_init,   # pre-click
        frame_post,   # post-click (secondary match passes)
        frame_panel,  # upgrade panel verify
        frame_panel,  # dependency check
    ])

    cand = CandidateBuilding(
        building_type="building_farm",
        norm_x=0.432,
        norm_y=0.415,
        screen_x=173,
        screen_y=341,
        confidence=0.53,
        pass_index=0,
        bbox=(150, 321, 46, 41),
    )

    viable, res = task._evaluate_candidate(cand, zone_id="ZONE_05_RESOURCE_A")

    assert viable is True
    assert res == BuildingUpgradeResult.SUCCESS
    assert cand.click_confirmed is True
    assert cand.menu_confirmed is True
    assert cand.up_confirmed is True
    # Initial click on building + 1 click on UP menu
    assert len(adapter.clicks) == 2


# ---------------------------------------------------------------------------
# Test 04: Candidate #3 successful click and primary UP match
# ---------------------------------------------------------------------------
def test_04_candidate_3_primary_up_match(store):
    adapter = MockDeviceAdapter()
    config = BuildingUpgradeConfig(target_building="building_farm")
    task = BuildingUpgradeTask(adapter=adapter, config=config, sleep_fn=lambda _: None)

    frame_init = np.full((822, 400, 3), 100, dtype=np.uint8)
    frame_post = frame_init.copy()
    paste_landmark(frame_post, store, "building_action_upgrade", norm_x=0.357, norm_y=0.732)

    frame_panel = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(frame_panel, store, "building_upgrade_panel")

    adapter.set_frames([
        frame_init,   # pre-click
        frame_post,   # post-click
        frame_panel,  # upgrade panel
        frame_panel,  # dependency check
    ])

    cand = CandidateBuilding(
        building_type="building_farm",
        norm_x=0.260,
        norm_y=0.645,
        screen_x=104,
        screen_y=530,
        confidence=0.52,
        pass_index=0,
        bbox=(78, 507, 53, 47),
    )

    viable, res = task._evaluate_candidate(cand, zone_id="ZONE_05_RESOURCE_A")

    assert viable is True
    assert res == BuildingUpgradeResult.SUCCESS
    assert cand.up_confirmed is True


# ---------------------------------------------------------------------------
# Test 05: No retry after menu opened (MENU_OPEN_BUT_UP_NOT_MATCHED)
# ---------------------------------------------------------------------------
def test_05_no_retry_after_menu_opened_when_up_not_matched(store):
    adapter = MockDeviceAdapter()
    config = BuildingUpgradeConfig(target_building="building_farm")
    task = BuildingUpgradeTask(adapter=adapter, config=config, sleep_fn=lambda _: None)

    frame_init = np.full((822, 400, 3), 100, dtype=np.uint8)
    frame_post = frame_init.copy()
    # Menu opens (large change), but only shows Info "i" icon, NO UP arrow (e.g. max level or busy)
    cv2.circle(frame_post, (173, 400), 30, (255, 255, 255), -1)
    icon = store.get_template("building_action_detail")          # "Chi tiet", on the menu of every building
    frame_post[385:385 + icon.shape[0], 100:100 + icon.shape[1]] = icon

    adapter.set_frames([
        frame_init,
        frame_post,
    ])

    cand = CandidateBuilding(
        building_type="building_farm",
        norm_x=0.432,
        norm_y=0.415,
        screen_x=173,
        screen_y=341,
        confidence=0.53,
        pass_index=0,
        bbox=(150, 321, 46, 41),
    )

    viable, res = task._evaluate_candidate(cand, zone_id="ZONE_05_RESOURCE_A")

    assert viable is False
    assert res == BuildingUpgradeResult.TECHNICAL_FAILURE
    assert cand.rejection_reason == CandidateRejectionReason.MENU_OPEN_BUT_UP_NOT_MATCHED.value
    # STRICT RULE: No retry when menu opened! Clicks must be exactly 1
    assert cand.click_attempts == 1
    assert len(adapter.clicks) == 1
    # Menu closed safely via ESC
    assert "escape" in adapter.keys


# ---------------------------------------------------------------------------
# Test 06: City Hall dependency skips candidate and blacklists it
# ---------------------------------------------------------------------------
def test_06_city_hall_dependency_skip_and_blacklist(store):
    adapter = MockDeviceAdapter()
    config = BuildingUpgradeConfig(target_building="building_farm")
    task = BuildingUpgradeTask(adapter=adapter, config=config, sleep_fn=lambda _: None)

    frame_init = np.full((822, 400, 3), 100, dtype=np.uint8)
    frame_post = frame_init.copy()
    paste_landmark(frame_post, store, "building_action_upgrade", norm_x=0.35, norm_y=0.70)

    frame_panel = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(frame_panel, store, "building_upgrade_panel")
    paste_landmark(frame_panel, store, "building_requirement_forward")
    paste_landmark(frame_panel, store, "building_requirement_city")

    adapter.set_frames([
        frame_init,   # pre-click
        frame_post,   # post-click (UP menu visible)
        frame_post,   # action screen before clicking UP
        frame_panel,  # panel opened
        frame_panel,  # dependency check
    ])

    cand = CandidateBuilding(
        building_type="building_farm",
        norm_x=0.26,
        norm_y=0.64,
        screen_x=104,
        screen_y=530,
        confidence=0.52,
        pass_index=0,
        bbox=(78, 507, 53, 47),
    )

    viable, res = task._evaluate_candidate(cand, zone_id="ZONE_05_RESOURCE_A")

    assert viable is False
    assert res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert cand.rejection_reason == CandidateRejectionReason.BLOCKED_BY_CITY_HALL.value
    assert task.scanner.is_visited_or_blacklisted(cand.norm_x, cand.norm_y, zone_id="ZONE_05_RESOURCE_A")


# ---------------------------------------------------------------------------
# Test 07: Phone Farm / LDPlayer coordinate mapping
# ---------------------------------------------------------------------------
def test_07_device_coordinate_mapping():
    # Farm Phone: raw 540x1110, logical norm 400x822, scale = 400 / 540 = 0.7407407
    raw_w, raw_h = 540, 1110
    norm_w, norm_h = 400, 822
    scale = norm_w / float(raw_w)

    cand = CandidateBuilding(
        building_type="building_farm",
        norm_x=88 / 400.0,
        norm_y=370 / 822.0,
        screen_x=88,
        screen_y=370,
        confidence=0.60,
        pass_index=0,
        bbox=(64, 349, 46, 41),
    )

    nx, ny, sx, sy = cand.get_safe_click_point(norm_w, norm_h)
    dev_x = round(sx / scale)
    dev_y = round(sy / scale)

    assert dev_x == round(88 / scale)
    assert dev_y == round(384 / scale)
    assert 0 <= dev_x < raw_w
    assert 0 <= dev_y < raw_h


# ---------------------------------------------------------------------------
# Test 08: End-to-End flow: Skip Candidate 1 -> Accept Candidate 2 -> STOP (MAX_UPGRADE_STARTED=1)
# ---------------------------------------------------------------------------
def test_08_e2e_flow_skip_cand1_accept_cand2_stop_at_one(store):
    adapter = MockDeviceAdapter()
    config = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_upgrade_started=1, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=config, sleep_fn=lambda _: None)
    task.navigator.building_to_zones[BuildingType.FARM.value] = ["ZONE_05_RESOURCE_A"]

    # 1. Entry state: Main City
    frame_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(frame_city, store, "building_queue_idle")
    paste_landmark(frame_city, store, "building_main_hall")

    # 2. Zone 05 frame with 2 farm candidates
    frame_z5 = frame_city.copy()
    paste_landmark(frame_z5, store, "building_farm", norm_x=0.22, norm_y=0.45)
    paste_landmark(frame_z5, store, "building_farm", norm_x=0.43, norm_y=0.41)

    # Cand 1 post-click: static (non-response)
    frame_c1_post = frame_z5.copy()

    # Cand 2 post-click: shows UP menu with secondary arrow match
    frame_c2_post = frame_z5.copy()
    up_tmpl = store.get_template("building_action_upgrade")
    th, tw = up_tmpl.shape[:2]
    degraded_up = up_tmpl.copy()
    degraded_up[30:, :] = cv2.add(degraded_up[30:, :], 70)
    frame_c2_post[381:381+th, 186:186+tw] = degraded_up
    cv2.circle(frame_c2_post, (173, 341), 25, (200, 200, 200), -1)

    # Upgrade Detail Panel
    frame_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(frame_panel, store, "building_upgrade_panel")
    paste_landmark(frame_panel, store, "building_upgrade_confirm")

    # Post upgrade: busy queue
    frame_busy = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(frame_busy, store, "building_queue_busy")

    adapter.set_frames([
        frame_city,     # 1. Entry check
        frame_city,     # 2. Queue check
        frame_z5,       # 3. Zone view / candidate scan
        # Cand 1:
        frame_z5,       # 4. Cand 1 pre-click
        frame_c1_post,  # 5. Cand 1 post-click 1 (non-response)
        frame_z5,       # 6. Cand 1 pre-retry
        frame_c1_post,  # 7. Cand 1 post-retry (non-response -> skip Cand 1)
        # Cand 2:
        frame_z5,       # 8. Cand 2 pre-click
        frame_c2_post,  # 9. Cand 2 post-click (UP matched via secondary!)
        frame_panel,    # 10. Panel check
        frame_panel,    # 11. Dependency check
        frame_panel,    # 12. Resource check
        frame_panel,    # 13. Confirm upgrade
        frame_busy,     # 14. Post-ESC queue verify
        frame_busy,     # 15. Help check
    ])

    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task.upgrades_started_count == 1
    assert any(c.rejection_reason == CandidateRejectionReason.CLICK_NOT_CONFIRMED.value for c in task._rejected_candidates)

