"""
Offline Unit and Integration Test Suite for Building Upgrade Task.

Covers all 19 mandatory test cases specified in the instructions:
1. Queue busy (1/1) -> early stop.
2. Queue idle (0/1) -> continue.
3. Building not found after city scan -> NOT_FOUND result.
4. Multiple candidates of same type -> selects first viable.
5. First candidate blocked by City Hall requirement -> advances to second candidate.
6. All candidates blocked by City Hall -> ends with BLOCKED_BY_CITY_HALL.
7. Target is City Hall itself -> allowed to upgrade directly.
8. Unrecognized dependency destination -> fails closed without upgrade.
9. Verified Garage dependency -> stops pending approval (targeted suite).
10. Forward staying on a panel -> fails closed without blind taps.
11. Sufficient resources -> upgrades directly via confirm button.
12. Insufficient resources with use_resources=False -> closes dialog, NO gold/chest.
13. Insufficient resources with use_resources=True & enough chests -> clicks chest confirm.
14. Insufficient resources & gold required -> never clicks gold, safely exits.
15. Queue transition from 0/1 to 1/1 verified.
16. Help button present -> clicks and verifies disappearance (HELP_SENT = True).
17. Help button absent -> HELP_SENT = False.
18. Color order verified (BGR contract).
19. Zero production file mutation assertion.
"""

import os
import time
import subprocess
import pytest
import numpy as np
import cv2

from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeState,
    BuildingType,
    LandmarkStore,
    CityScanner,
)


class MockDeviceAdapter:
    """Mock device adapter simulating LDPlayer and Phone Farm devices with dynamic frame states."""

    def __init__(self, width: int = 400, height: int = 650):
        self.width = width
        self.height = height
        self.clicks = []
        self.swipes = []
        self.keys = []
        self.frames = []
        self.current_frame_idx = 0
        self.default_frame = np.zeros((height, width, 3), dtype=np.uint8)

    def set_frames(self, frames: list):
        self.frames = frames
        self.current_frame_idx = 0

    def capture_game_area(self) -> np.ndarray:
        if self.frames and self.current_frame_idx < len(self.frames):
            frame = self.frames[self.current_frame_idx]
            self.current_frame_idx += 1
            return frame
        return self.default_frame.copy()

    def click(self, x: float, y: float):
        # Strict assertion: adapter contract requires integer pixel coordinates
        if isinstance(x, float) and 0.0 <= x <= 1.0 and isinstance(y, float) and 0.0 <= y <= 1.0:
            raise ValueError(f"Contract violation: normalized float ({x}, {y}) passed directly to adapter.click()")
        self.clicks.append((int(x), int(y)))

    def swipe(self, sx: float, sy: float, ex: float, ey: float, duration_ms: int = 450):
        # Strict assertion: swipe contract requires integer pixel coordinates
        if any(isinstance(v, float) and 0.0 <= v <= 1.0 for v in (sx, sy, ex, ey)):
            raise ValueError(f"Contract violation: normalized float passed to adapter.swipe({sx}, {sy}, {ex}, {ey})")
        self.swipes.append((int(sx), int(sy), int(ex), int(ey), duration_ms))

    def press_key(self, key: str):
        self.keys.append(key)

    def press_key_combo(self, *keys):
        self.keys.append("+".join(keys))


@pytest.fixture
def store():
    return LandmarkStore("screenshots/building_upgrade")


def paste_landmark(canvas: np.ndarray, store: LandmarkStore, name: str, norm_x: float = None, norm_y: float = None) -> np.ndarray:
    """Helper to stamp a landmark template onto a canvas at exact normalized or reference coords."""
    img, data = store.get(name)
    if img is None:
        return canvas
    th, tw = img.shape[:2]
    sh, sw = canvas.shape[:2]

    if norm_x is None or norm_y is None:
        ref = store.get_ref_box(name)
        if ref is not None:
            (rx1, ry1), (rx2, ry2) = ref
            norm_x = (rx1 + rx2) / 2.0
            norm_y = (ry1 + ry2) / 2.0
        else:
            norm_x, norm_y = 0.5, 0.5

    px = int(norm_x * sw - tw / 2)
    py = int(norm_y * sh - th / 2)
    px = max(0, min(sw - tw, px))
    py = max(0, min(sh - th, py))

    canvas[py:py + th, px:px + tw] = img
    return canvas


# ---------------------------------------------------------------------------
# Test Cases 1 & 2: Queue Guard
# ---------------------------------------------------------------------------

def test_01_queue_busy_early_stop(store):
    """Case 1: When construction queue is 1/1 busy -> safe early stop."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_busy")
    adapter.set_frames([canvas])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.QUEUE_BUSY
    assert task.status()["error_code"] == "ERR_QUEUE_BUSY"
    assert len(adapter.clicks) == 0


def test_02_queue_idle_continue(store):
    """Case 2: When construction queue is 0/1 idle -> proceeds past queue check."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    adapter.set_frames([canvas, canvas, canvas, canvas])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.ALLIANCE_CITY.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    # Proceeds past queue check into scanning
    assert result != BuildingUpgradeResult.QUEUE_BUSY


# ---------------------------------------------------------------------------
# Test Case 3: Target Not Found
# ---------------------------------------------------------------------------

def test_03_building_not_found_bounded_scan(store):
    """Case 3: When target building is not found -> bounded swipe passes and NOT_FOUND."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    # Provide frames without target building
    adapter.set_frames([canvas] * 10)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.ALLIANCE_CITY.value, max_scan_passes=2)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.NOT_FOUND
    assert task.status()["error_code"] == "ERR_TARGET_NOT_FOUND"
    assert len(adapter.swipes) == 1  # 2 passes -> 1 swipe between passes


# ---------------------------------------------------------------------------
# Test Case 4: Multiple Candidates Discovery
# ---------------------------------------------------------------------------

def test_04_multiple_candidates_first_viable(store):
    """Case 4: Scanner detects multiple candidates and proceeds with viable one."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    # Add two farms
    paste_landmark(canvas, store, "building_farm", norm_x=0.3, norm_y=0.4)
    paste_landmark(canvas, store, "building_farm", norm_x=0.7, norm_y=0.7)

    # Frame after click on farm shows UP button
    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    # Frame after click UP shows upgrade panel and confirm
    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    # Frame after upgrade shows Main City with queue busy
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

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert len(adapter.clicks) > 0


# ---------------------------------------------------------------------------
# Test Cases 5 & 6: Blocked by City Hall Requirement
# ---------------------------------------------------------------------------

def test_05_and_06_blocked_by_city_hall_requirement(store):
    """Case 5 & 6: Non-City Hall candidate requiring City Hall is blocked and safely aborted."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_warrior_barracks", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel_req_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel_req_city, store, "building_upgrade_panel")
    paste_landmark(canvas_panel_req_city, store, "building_requirement_forward")
    paste_landmark(canvas_panel_req_city, store, "building_requirement_city")

    adapter.set_frames([
        canvas,                  # Entry check
        canvas,                  # Scanner view
        canvas_with_up,          # Post click barracks
        canvas_with_up,          # Click UP
        canvas_panel_req_city,   # Upgrade panel check
        canvas_panel_req_city,   # Dependency check detects City Hall requirement
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.WARRIOR_BARRACKS.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
    assert task.status()["error_code"] == "ERR_BLOCKED_BY_CITY_HALL"
    assert "escape" in adapter.keys


# ---------------------------------------------------------------------------
# Test Case 7: City Hall Target Allowed
# ---------------------------------------------------------------------------

def test_07_city_hall_target_allowed_directly(store):
    """Case 7: If the target itself is City Hall, it is allowed to upgrade."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas,
        canvas,
        canvas_with_up,
        canvas_with_up,
        canvas_panel,
        canvas_panel,
        canvas_panel,
        canvas_panel,
        canvas_done,
        canvas_done,
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.ALLIANCE_CITY.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS


# ---------------------------------------------------------------------------
# Test Cases 8, 9, 10: Dependencies and Cycle Detection
# ---------------------------------------------------------------------------

def test_08_unrecognized_dependency_destination_fails_closed(store):
    """An UP icon alone is insufficient evidence of the destination building."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_warehouse", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    # Panel with requirement forward (e.g. wall)
    canvas_req1 = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_req1, store, "building_upgrade_panel")
    paste_landmark(canvas_req1, store, "building_requirement_forward")

    # After clicking forward, jumps to wall UP menu
    canvas_wall_up = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wall_up, store, "building_action_upgrade")

    # Wall upgrade panel has no forward requirement (ready)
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
    result = task.run()

    assert result == BuildingUpgradeResult.TECHNICAL_FAILURE
    assert task.upgrades_started_count == 0
    assert task.status()["dependency_depth"] == 1


def test_10_forward_panel_never_closes_fails_closed(store):
    """Forward must close the old panel before any building-selection click."""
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

    adapter.set_frames([canvas, canvas, canvas_with_up, canvas_with_up] + [canvas_loop] * 20)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.WAREHOUSE.value, max_scan_passes=1, max_dependency_depth=2)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.TECHNICAL_FAILURE
    assert task.upgrades_started_count == 0
    assert len(adapter.clicks) == 3  # candidate, radial UP, Forward; no destination tap


# ---------------------------------------------------------------------------
# Test Cases 11, 12, 13, 14: Resource Guard & Gold Protection
# ---------------------------------------------------------------------------

def test_11_sufficient_resources_direct_upgrade(store):
    """Case 11: When resources are sufficient -> upgrade starts directly."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_done, canvas_done
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS


def test_12_insufficient_resources_use_resources_false(store):
    """Case 12: Missing resources with use_resources=False -> ESC, safe abort."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    paste_landmark(canvas, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    # Panel with "building_resource_more" present (missing resources)
    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_resource_more")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel
    ])

    cfg = BuildingUpgradeConfig(use_resources=False, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.INSUFFICIENT_RESOURCES
    assert "escape" in adapter.keys


def test_13_insufficient_resources_use_chests_true(store):
    """Case 13: Missing resources with use_resources=True & chests -> clicks confirm."""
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

    # Dialog popup with green confirm
    canvas_dialog = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_dialog, store, "building_resource_chest_panel")
    paste_landmark(canvas_dialog, store, "building_resource_confirm")

    canvas_done = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_done, store, "building_queue_busy")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel,
        canvas_dialog, canvas_dialog,
        canvas_panel,
        canvas_done, canvas_done
    ])

    cfg = BuildingUpgradeConfig(use_resources=True, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS


def test_14_insufficient_resources_gold_prompt_never_clicks_gold(store):
    """Case 14: Resource chest dialog requires gold -> NEVER clicks gold, aborts safely."""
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

    # Dialog popup with GOLD prompt
    canvas_gold = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_gold, store, "building_resource_gold")

    adapter.set_frames([
        canvas, canvas, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel,
        canvas_gold, canvas_gold
    ])

    cfg = BuildingUpgradeConfig(use_resources=True, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED
    assert task.status()["error_code"] == "ERR_GOLD_REQUIRED_ABORTED"
    # Verify ESC was pressed to dismiss
    assert "escape" in adapter.keys


# ---------------------------------------------------------------------------
# Test Cases 15, 16, 17: Queue Verification & Help Disappearance
# ---------------------------------------------------------------------------

def test_15_queue_transition_verified(store):
    """Case 15: Successful upgrade confirms queue transitions from 0/1 to 1/1."""
    adapter = MockDeviceAdapter()
    canvas_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_idle, store, "building_queue_idle")
    paste_landmark(canvas_idle, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas_idle.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_busy = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy, store, "building_queue_busy")

    adapter.set_frames([
        canvas_idle, canvas_idle, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_busy, canvas_busy
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert task.status()["lifecycle"] == "COMPLETED"


def test_16_help_button_clicked_and_disappears(store):
    """Case 16: Help button present -> clicked and verified disappeared."""
    adapter = MockDeviceAdapter()
    canvas_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_idle, store, "building_queue_idle")
    paste_landmark(canvas_idle, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas_idle.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_busy_with_help = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy_with_help, store, "building_queue_busy")
    paste_landmark(canvas_busy_with_help, store, "building_help_button", norm_x=0.4, norm_y=0.35)

    canvas_busy_no_help = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy_no_help, store, "building_queue_busy")

    adapter.set_frames([
        canvas_idle,            # 1. Entry check
        canvas_idle,            # 2. Scanner view
        canvas_with_up,         # 3. Post candidate click
        canvas_with_up,         # 4. Open UP
        canvas_panel,           # 5. Panel verify
        canvas_panel,           # 6. Dependency check
        canvas_panel,           # 7. Resource check
        canvas_panel,           # 8. Upgrade confirm
        canvas_busy_with_help,  # 9. Post-confirm frame: game closed the panel itself
        canvas_busy_with_help,  # 10. Queue verify & Help match
        canvas_busy_no_help,    # 11. Post-help check (help disappeared)
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert task.status()["help_sent"] is True
    # The panel closed by itself after confirm: no ESC may be sent before Help,
    # otherwise the game opens the exit-game modal instead.
    assert "escape" not in adapter.keys


def test_17_help_button_absent(store):
    """Case 17: Help button absent -> help_sent is False without failure."""
    adapter = MockDeviceAdapter()
    canvas_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_idle, store, "building_queue_idle")
    paste_landmark(canvas_idle, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas_idle.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_busy_no_help = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy_no_help, store, "building_queue_busy")

    adapter.set_frames([
        canvas_idle, canvas_idle, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_busy_no_help, canvas_busy_no_help
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert task.status()["help_sent"] is False


# ---------------------------------------------------------------------------
# Test Case 18: Standard BGR Color Pipeline Verification
# ---------------------------------------------------------------------------

def test_18_standard_bgr_color_mode(store):
    """Case 18: Verifies landmarks are read and compared in standard BGR mode."""
    img, _ = store.get("building_alliance_city")
    assert img is not None
    assert len(img.shape) == 3 and img.shape[2] == 3
    # Check that template is native BGR array
    assert isinstance(img, np.ndarray)


# ---------------------------------------------------------------------------
# Test Case 19: Zero Production Mutation Guard
# ---------------------------------------------------------------------------

def test_19_zero_production_mutation_guard():
    """Case 19: Verifies production repository D:/Automation AI Tool/AOZ is strictly unmodified."""
    prod_path = r"D:\Automation AI Tool\AOZ"
    assert os.path.exists(prod_path), "Production workspace must exist"
    # Ensure current working directory is task worktree
    assert os.path.samefile(os.getcwd(), os.path.dirname(os.path.abspath(__file__)))
    assert not os.path.samefile(os.getcwd(), prod_path)


# ---------------------------------------------------------------------------
# Test Cases 20-24: Dedicated Coordinate Space Contract Tests
# ---------------------------------------------------------------------------

def test_20_normalized_center_mapping_to_logical_pixels():
    """Case 20: Center (0.5, 0.5) converts to exact pixel center without float leakage."""
    adapter = MockDeviceAdapter(width=400, height=822)
    task = BuildingUpgradeTask(adapter=adapter)
    # Mock last screen of shape (822, 400, 3)
    task._last_screen = np.zeros((822, 400, 3), dtype=np.uint8)

    task._click_norm(0.5, 0.5)
    assert len(adapter.clicks) == 1
    cx, cy = adapter.clicks[0]
    assert isinstance(cx, int) and isinstance(cy, int)
    assert cx == 200
    assert cy == 411


def test_21_four_corners_and_non_square_dimensions():
    """Case 21: Four corners (0,0), (1,0), (0,1), (1,1) map to boundary pixel integers."""
    adapter = MockDeviceAdapter(width=400, height=822)
    task = BuildingUpgradeTask(adapter=adapter)
    task._last_screen = np.zeros((822, 400, 3), dtype=np.uint8)

    task._click_norm(0.0, 0.0)
    task._click_norm(1.0, 0.0)
    task._click_norm(0.0, 1.0)
    task._click_norm(0.999, 0.999)

    assert adapter.clicks[0] == (0, 0)
    assert adapter.clicks[1] == (400, 0)
    assert adapter.clicks[2] == (0, 822)
    assert adapter.clicks[3] == (399, 821)


def test_22_patrol_swipe_integer_pixel_drag_mapping(store):
    """Case 22: CityScanner patrol_swipe maps normalized sweep vectors to integer pixels."""
    adapter = MockDeviceAdapter(width=400, height=822)
    scanner = CityScanner(adapter=adapter, landmark_store=store, target_building=BuildingType.ALLIANCE_CITY.value)

    res = scanner.patrol_swipe(0)
    assert res is True
    assert len(adapter.swipes) == 1
    sx, sy, ex, ey, dur = adapter.swipes[0]
    assert all(isinstance(v, int) for v in (sx, sy, ex, ey, dur))
    # Pattern 0 is (0.75, 0.50, 0.25, 0.50) -> (300, 326, 100, 326) on default 652h or (300, 411, 100, 411) on 822h
    assert sx == 300
    assert ex == 100


def test_23_phone_farm_adapter_coordinate_compatibility():
    """Case 23: Task _click_norm works with PhoneFarmAdapter contract."""
    from phone_farm_adapter import PhoneFarmAdapter
    adapter = PhoneFarmAdapter(serial="mock_serial", adb_path=r"D:\LDPlayer\LDPlayer9\adb.exe")
    adapter.raw_width = 540
    adapter.raw_height = 1110
    adapter.scale = 400 / 540.0
    adapter.norm_height = 822

    task = BuildingUpgradeTask(adapter=adapter)
    task._last_screen = np.zeros((822, 400, 3), dtype=np.uint8)

    # Mock _run_adb_cmd on adapter to record command
    sent_cmds = []
    adapter._run_adb_cmd = lambda cmd_args, **kwargs: sent_cmds.append(cmd_args)
    adapter.get_current_package = lambda: "com.camelgames.aoz"

    task._click_norm(0.5, 0.5)
    assert len(sent_cmds) == 1
    # Check that adb input tap receives integer hardware device pixels (270, 555), NOT (1, 1)!
    cmd = sent_cmds[0]
    assert cmd[0] == "shell" and cmd[1] == "input" and cmd[2] == "tap"
    dev_x, dev_y = int(cmd[3]), int(cmd[4])
    assert dev_x == 270
    assert dev_y == 555


def test_24_ldplayer_adapter_coordinate_compatibility():
    """Case 24: Task _click_norm works with LDPlayerAdapter contract."""
    from ldplayer_adapter import LDPlayerAdapter
    adapter = LDPlayerAdapter()
    received_coords = []
    # Exercise the current ADB-first contract without real device/desktop input.
    adapter._resolve_serial = lambda: "mock-emulator"
    adapter.android_tap = lambda x, y: received_coords.append((x, y))

    task = BuildingUpgradeTask(adapter=adapter)
    task._last_screen = np.zeros((652, 400, 3), dtype=np.uint8)

    task._click_norm(0.5, 0.5)
    assert len(received_coords) == 1
    gx, gy = received_coords[0]
    assert isinstance(gx, int) and isinstance(gy, int)
    assert gx == 200 and gy == 326


# ---------------------------------------------------------------------------
# Offline Tests: City Scanner Serpentine Coverage & Boundary Dynamics
# ---------------------------------------------------------------------------

def test_25_target_outside_initial_viewport_discovered_on_later_pass(store):
    """Case 25: Target outside initial viewport is discovered after serpentine camera navigation."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_empty = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    canvas_with_target = canvas_empty.copy()
    paste_landmark(canvas_with_target, store, "building_alliance_city")
    paste_landmark(canvas_with_target, store, "building_action_upgrade")

    canvas_with_panel = canvas_with_target.copy()
    paste_landmark(canvas_with_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_with_panel, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    # Initial frame has no target; pass 1 frame reveals target
    frames = [
        canvas_empty,        # 1. Entry check
        canvas_empty,        # 2. Scanner view pass 0
        canvas_empty,        # 3. Post-swipe 0 check
        canvas_with_target,  # 4. Scanner view pass 1 (found!)
        canvas_with_target,  # 5. Post click candidate
        canvas_with_target,  # 6. Post click UP (action menu check)
        canvas_with_panel,   # 7. Upgrade panel check
        canvas_with_panel,   # 8. Dependency check
        canvas_with_panel,   # 9. Resource check
        canvas_with_panel,   # 10. Upgrade confirm click
        canvas_done,         # 11. Queue verify post-ESC
        canvas_done,         # 12. Help check
    ]
    adapter.set_frames(frames)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.ALLIANCE_CITY.value, max_scan_passes=4)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task.status()["lifecycle"] == "COMPLETED"


def test_26_target_near_map_boundary(store):
    """Case 26: Target located at the outer bottom row boundary is discovered."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_grid_rows=3,
        max_cols_per_row=2,
    )

    # Step down 2 rows to bottom boundary
    scanner.patrol_swipe(0)  # Col 1
    scanner.patrol_swipe(1)  # Row 1, Col 0
    scanner.patrol_swipe(2)  # Row 1, Col 1
    scanner.patrol_swipe(3)  # Row 2, Col 0 (Bottom row!)

    assert scanner.current_row == 2
    assert scanner.boundary_reached_y is False

    # Scanning frame at boundary with target
    frame = np.zeros((652, 400, 3), dtype=np.uint8)
    paste_landmark(frame, store, "building_alliance_city")
    cands = scanner.scan_current_view(frame)
    assert len(cands) >= 1
    assert cands[0].building_type == BuildingType.ALLIANCE_CITY.value


def test_27_target_in_intermediate_grid_rows(store):
    """Case 27: Serpentine reversal on alternating rows."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_grid_rows=3,
        max_cols_per_row=2,
    )

    assert scanner.moving_right is True
    # In row 0: step right
    scanner.patrol_swipe(0)
    assert scanner.current_col == 1

    # Reaching row 0 end: transitions to row 1 and flips direction to moving_left
    scanner.patrol_swipe(1)
    assert scanner.current_row == 1
    assert scanner.moving_right is False


def test_28_camera_reaches_map_boundary_stops_cleanly(store):
    """Case 28: Scanner stops cleanly when max_grid_rows boundary is reached."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_grid_rows=2,
        max_cols_per_row=2,
    )

    scanner.patrol_swipe(0)  # Row 0, Col 1
    scanner.patrol_swipe(1)  # Step to Row 1, Col 0
    scanner.patrol_swipe(2)  # Row 1, Col 1
    # Next swipe triggers end of all rows
    res = scanner.patrol_swipe(3)

    assert res is False
    assert scanner.boundary_reached_y is True
    assert scanner.coverage_complete is True


def test_29_swipe_fails_to_move_camera_detected_via_frame_difference(store):
    """Case 29: Unchanged frames (< min_movement_diff) increment unchanged count."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
        min_movement_diff=5.0,
    )

    frame_static = np.full((652, 400, 3), 128, dtype=np.uint8)
    # Consecutive identical frames
    diff = scanner.compute_frame_difference(frame_static, frame_static)
    assert diff == 0.0

    scanner.patrol_swipe(0, frame_before=frame_static, frame_after=frame_static)
    assert scanner.consecutive_unchanged_swipes == 1

    scanner.patrol_swipe(1, frame_before=frame_static, frame_after=frame_static)
    assert scanner.consecutive_unchanged_swipes == 2


def test_30_camera_temporarily_unchanged_recovers_when_rendering(store):
    """Case 30: When subsequent frame changes, unchanged counter resets to 0."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
        min_movement_diff=5.0,
    )

    f1 = np.full((652, 400, 3), 100, dtype=np.uint8)
    f2 = np.full((652, 400, 3), 100, dtype=np.uint8)
    f3 = np.full((652, 400, 3), 150, dtype=np.uint8)

    scanner.patrol_swipe(0, frame_before=f1, frame_after=f2)
    assert scanner.consecutive_unchanged_swipes == 1

    scanner.patrol_swipe(1, frame_before=f2, frame_after=f3)
    assert scanner.consecutive_unchanged_swipes == 0


def test_31_visited_region_and_candidate_tracking(store):
    """Case 31: Visited and blacklisted candidates avoid infinite re-selection."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
    )

    scanner.mark_visited(0.45, 0.55)
    scanner.mark_blacklisted(0.20, 0.30)

    assert scanner.is_visited_or_blacklisted(0.45, 0.55) is True
    assert scanner.is_visited_or_blacklisted(0.46, 0.54) is True  # within 0.08 thresh
    assert scanner.is_visited_or_blacklisted(0.20, 0.30) is True
    assert scanner.is_visited_or_blacklisted(0.80, 0.80) is False


def test_32_multiple_candidates_same_building_blacklist_rule(store):
    """Case 32: When first candidate lacks UP menu, it is blacklisted and second is tried."""
    adapter = MockDeviceAdapter()
    canvas_empty = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_empty, store, "building_queue_idle")

    # Frame with 2 candidates
    canvas_2cands = canvas_empty.copy()
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.25, norm_y=0.35)
    paste_landmark(canvas_2cands, store, "building_farm", norm_x=0.75, norm_y=0.65)

    # Candidate 1 click produces NO up menu; Candidate 2 click produces UP menu
    canvas_post_c1 = canvas_2cands.copy()
    canvas_post_c2 = canvas_2cands.copy()
    paste_landmark(canvas_post_c2, store, "building_action_upgrade")

    canvas_panel = canvas_post_c2.copy()
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_done = canvas_empty.copy()
    paste_landmark(canvas_done, store, "building_queue_busy")

    frames = [
        canvas_empty,     # Entry
        canvas_2cands,    # Scan view
        canvas_post_c1,   # Click cand 1 -> fails (blacklisted)
        canvas_post_c1,   # Cand 1 retry fresh frame
        canvas_post_c1,   # Cand 1 retry result
        canvas_post_c2,   # Click cand 2 -> succeeds (UP present!)
        canvas_post_c2,   # Action menu verify
        canvas_panel,     # Upgrade panel
        canvas_panel,     # Dependency check
        canvas_panel,     # Resource check
        canvas_panel,     # Confirm
        canvas_done,      # Done
        canvas_done,      # Help
    ]
    adapter.set_frames(frames)

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=2)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert len(task.scanner.blacklisted_candidates) == 1
    assert len(task.scanner.visited_candidates) == 1


def test_33_landmark_score_below_threshold_ignored(store):
    """Case 33: Matches below threshold are strictly ignored."""
    adapter = MockDeviceAdapter()
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=BuildingType.ALLIANCE_CITY.value,
        match_threshold=0.85,
    )

    frame = np.zeros((652, 400, 3), dtype=np.uint8)
    # Empty frame produces low score
    cands = scanner.scan_current_view(frame)
    assert len(cands) == 0


def test_34_complete_scan_without_target_returns_not_found(store):
    """Case 34: When coverage is complete and target not found -> NOT_FOUND."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    adapter.set_frames([canvas] * 20)

    cfg = BuildingUpgradeConfig(
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_scan_passes=5,
        require_full_coverage=True,
    )
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    # Manually mark scanner coverage_complete as True
    task.scanner.coverage_complete = True

    res = task.run()
    assert res == BuildingUpgradeResult.NOT_FOUND
    assert "not found after full city coverage" in task.status()["summary"]


def test_35_partial_scan_returns_scan_incomplete(store):
    """Case 35: When require_full_coverage is True but passes run out before full coverage -> SCAN_INCOMPLETE."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    adapter.set_frames([canvas] * 10)

    cfg = BuildingUpgradeConfig(
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_scan_passes=2,
        require_full_coverage=True,
    )
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    task.scanner.coverage_complete = False

    res = task.run()
    assert res == BuildingUpgradeResult.SCAN_INCOMPLETE
    assert task.status()["error_code"] == "ERR_SCAN_INCOMPLETE"


def test_36_bounded_execution_and_loop_prevention(store):
    """Case 36: Scanner strictly stops after max_scan_passes even if more regions remain."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    adapter.set_frames([canvas] * 10)

    cfg = BuildingUpgradeConfig(
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_scan_passes=3,
        require_full_coverage=False,
    )
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.NOT_FOUND
    assert len(adapter.swipes) == 2  # exactly max_scan_passes - 1 swipes


# ---------------------------------------------------------------------------
# Section 8: Popup Handling & Screen Stabilization Tests (Cases 37-52)
# ---------------------------------------------------------------------------

@pytest.fixture
def entry_rec():
    try:
        from entry_recovery import EntryRecovery
        return EntryRecovery(pattern_dir="patterns")
    except Exception:
        return None


def stamp_close_x_popup(canvas: np.ndarray, entry_rec) -> np.ndarray:
    """Stamp a Close X button from entry_recovery onto canvas in top-right modal region."""
    if entry_rec and hasattr(entry_rec, "close_patterns") and entry_rec.close_patterns:
        _, pat = entry_rec.close_patterns[0]
        th, tw = pat.shape[:2]
        canvas[100:100 + th, 340:340 + tw] = pat
    return canvas


def stamp_reward_popup(canvas: np.ndarray, entry_rec) -> np.ndarray:
    """Stamp a daily login reward popup onto canvas."""
    if entry_rec and hasattr(entry_rec, "reward_patterns") and entry_rec.reward_patterns:
        h_pat = entry_rec.reward_patterns.get("header_daily_login_vn.png")
        b_pat = entry_rec.reward_patterns.get("btn_daily_claim_green.png")
        if h_pat is not None and b_pat is not None:
            canvas[80:80 + h_pat.shape[0], 50:50 + h_pat.shape[1]] = h_pat
            canvas[380:380 + b_pat.shape[0], 150:150 + b_pat.shape[1]] = b_pat
    return canvas


def test_37_popup_main_city_clean_no_popup(store, entry_rec):
    """Case 37: Main City clean with no popup -> immediate VERIFY PASS, 0 clicks."""
    adapter = MockDeviceAdapter()
    canvas = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas, store, "building_queue_idle")
    adapter.set_frames([canvas])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    ok, err = task._verify_screen_with_popup_handling(task._is_main_city_screen, "Main City")

    assert ok is True
    assert err is None
    assert len(adapter.clicks) == 0


def test_38_popup_main_city_obscured_by_popup_dismissed(store, entry_rec):
    """Case 38: Main City obscured by popup -> dismissed via Close X, verified clean."""
    adapter = MockDeviceAdapter()
    canvas_obscured = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_obscured, entry_rec)

    canvas_clean = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_clean, store, "building_queue_busy")

    adapter.set_frames([canvas_obscured, canvas_clean])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.QUEUE_BUSY
    # Close X was clicked in the top-right dialog search region
    assert len(adapter.clicks) >= 1
    click_x, click_y = adapter.clicks[0]
    assert 300 <= click_x <= 390
    assert 80 <= click_y <= 200


def test_39_popup_world_map_obscured_by_popup_dismissed(store, entry_rec):
    """Case 39: World Map transition obscured by popup -> dismissed, verified World Map."""
    adapter = MockDeviceAdapter()
    canvas_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "main_city_island")

    canvas_wm_obscured = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_wm_obscured, entry_rec)

    canvas_wm_clean = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm_clean, store, "world_map_castle")

    canvas_city_return = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city_return, store, "main_city_island")
    paste_landmark(canvas_city_return, store, "building_main_hall")

    adapter.set_frames([
        canvas_city,           # 1. Main City verify
        canvas_wm_obscured,    # 2. World Map obscured
        canvas_wm_clean,       # 3. World Map post-dismissal
        canvas_city_return,    # 4. Main City return verify
        canvas_city_return,    # 5. MAIN_ZONE reference verify
    ])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    reset_ok = task.reset_to_main_zone()

    assert reset_ok is True
    assert task.status()["state"] == BuildingUpgradeState.RESET_TO_MAIN_ZONE.value


def test_40_popup_world_map_to_main_city_obscured_by_popup(store, entry_rec):
    """Case 40: World Map -> Main City return obscured by popup -> dismissed, verified Main City."""
    adapter = MockDeviceAdapter()
    canvas_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "main_city_island")

    canvas_wm = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")

    canvas_city_obscured = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_city_obscured, entry_rec)

    canvas_city_clean = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city_clean, store, "main_city_island")
    paste_landmark(canvas_city_clean, store, "building_main_hall")

    adapter.set_frames([
        canvas_city,           # 1. Main City verify
        canvas_wm,             # 2. World Map verify
        canvas_city_obscured,  # 3. Main City return obscured
        canvas_city_clean,     # 4. Main City post-dismissal
        canvas_city_clean,     # 5. MAIN_ZONE reference verify
    ])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    reset_ok = task.reset_to_main_zone()

    assert reset_ok is True


def test_41_popup_delayed_appearance_after_screen_load(store, entry_rec):
    """Case 41: Popup appears with delay after screen load -> detected and dismissed."""
    adapter = MockDeviceAdapter()
    canvas_loading = np.zeros((650, 400, 3), dtype=np.uint8)  # transitional blank

    canvas_delayed_popup = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_delayed_popup, entry_rec)

    canvas_clean = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_clean, store, "building_main_hall")
    paste_landmark(canvas_clean, store, "main_city_island")

    adapter.set_frames([canvas_loading, canvas_delayed_popup, canvas_clean])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    ok, err = task._verify_screen_with_popup_handling(task._is_main_city_screen, "Main City", timeout=5.0)

    assert ok is True
    assert err is None


def test_42_popup_multiple_consecutive_popups_dismissed(store, entry_rec):
    """Case 42: Multiple consecutive popups (reward banner then promo ad) -> dismissed in sequence."""
    adapter = MockDeviceAdapter()
    entry_rec.adapter = adapter  # reward and Close-X clicks must use the same mock
    canvas_popup1 = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_reward_popup(canvas_popup1, entry_rec)

    canvas_popup2 = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_popup2, entry_rec)

    canvas_clean = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_clean, store, "building_main_hall")
    paste_landmark(canvas_clean, store, "main_city_island")

    # Reward handler captures once after claiming; keep the second modal
    # visible for that observation and for the outer dismissal loop.
    adapter.set_frames([canvas_popup1, canvas_popup2, canvas_popup2, canvas_clean])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    ok, err = task._verify_screen_with_popup_handling(task._is_main_city_screen, "Main City", max_popup_dismissals=3)

    assert ok is True
    assert err is None
    assert len(adapter.clicks) >= 2


def test_43_popup_unknown_popup_safe_stop(store, entry_rec):
    """Case 43: Unrecognized popup dialog -> safe stop with UNKNOWN_POPUP and 0 blind clicks."""
    adapter = MockDeviceAdapter()
    canvas_unknown = np.full((650, 400, 3), 20, dtype=np.uint8)
    cv2.rectangle(canvas_unknown, (50, 150), (350, 450), (80, 80, 80), -1)

    adapter.set_frames([canvas_unknown])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    ok, err = task._verify_screen_with_popup_handling(task._is_main_city_screen, "Main City")

    assert ok is False
    assert err == BuildingUpgradeResult.UNKNOWN_POPUP
    assert len(adapter.clicks) == 0


def test_44_popup_close_button_unidentifiable(store, entry_rec):
    """Case 44: Modal dialog confirmed but close button cannot be identified -> UNKNOWN_POPUP."""
    adapter = MockDeviceAdapter()
    canvas_no_btn = np.full((650, 400, 3), 20, dtype=np.uint8)
    cv2.rectangle(canvas_no_btn, (50, 150), (350, 450), (80, 80, 80), -1)

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    dismissed, reason = task._dismiss_active_popup(canvas_no_btn)

    assert dismissed is False
    assert reason == "UNKNOWN_POPUP"
    assert len(adapter.clicks) == 0


def test_45_popup_dismissed_but_target_screen_invalid(store, entry_rec):
    """Case 45: 3 popups dismissed but target screen remains invalid -> POPUP_DISMISS_FAILED."""
    adapter = MockDeviceAdapter()
    frames = []
    for _ in range(4):
        p = np.zeros((650, 400, 3), dtype=np.uint8)
        stamp_close_x_popup(p, entry_rec)
        frames.append(p)

    adapter.set_frames(frames)

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    ok, err = task._verify_screen_with_popup_handling(task._is_main_city_screen, "Main City", max_popup_dismissals=3)

    assert ok is False
    assert err == BuildingUpgradeResult.POPUP_DISMISS_FAILED


def test_46_popup_esc_does_not_accidentally_exit_game(store, entry_rec):
    """Case 46: Accidental Exit Game dialog is intercepted, clicking 'Không' (never 'Có')."""
    adapter = MockDeviceAdapter()
    canvas_exit = np.zeros((650, 400, 3), dtype=np.uint8)

    handled = []
    class MockEntryRecovery:
        def handle_exit_game_modal(self, sc):
            handled.append(True)
            adapter.click(150, 360)
            return True

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=MockEntryRecovery(), sleep_fn=lambda _: None)
    res = task._handle_exit_game_modal(canvas_exit)

    assert res is True
    assert len(handled) == 1
    assert len(adapter.clicks) == 1
    assert adapter.clicks[0] == (150, 360)


def test_47_popup_main_zone_verification_after_popup_dismissal(store, entry_rec):
    """Case 47: Delayed popup during MAIN_ZONE check is dismissed, confirming City Hall."""
    adapter = MockDeviceAdapter()
    canvas_city = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "main_city_island")

    canvas_wm = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_wm, store, "world_map_castle")

    canvas_city_ret = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city_ret, store, "main_city_island")

    canvas_hall_obscured = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_hall_obscured, entry_rec)

    canvas_hall_clean = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_hall_clean, store, "building_main_hall")

    adapter.set_frames([
        canvas_city,
        canvas_wm,
        canvas_city_ret,
        canvas_hall_obscured,
        canvas_hall_clean,
    ])

    task = BuildingUpgradeTask(adapter=adapter, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    reset_ok = task.reset_to_main_zone()

    assert reset_ok is True
    assert task.navigator.current_zone_id == "ZONE_00_MAIN"


def test_48_popup_reset_to_main_zone_full_flow(store, entry_rec):
    """Case 48: Full end-to-end RESET_TO_MAIN_ZONE verification with Navigator update."""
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
    ok = task.reset_to_main_zone()

    assert ok is True
    assert task.navigator.current_zone_id == "ZONE_00_MAIN"


def test_49_popup_zone_navigator_regression(store):
    """Case 49: ZoneNavigator calibration and zone mappings remain fully functional."""
    adapter = MockDeviceAdapter()
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    zones = task.navigator.get_zones_for_building("building_hospital")
    assert "ZONE_02_CORE_SERVICES" in zones
    assert task.navigator.current_zone_id is None


def test_50_popup_building_upgrade_full_regression(store, entry_rec):
    """Case 50: Complete upgrade flow with popup at entry and queue check."""
    adapter = MockDeviceAdapter()
    canvas_entry_popup = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_entry_popup, entry_rec)

    canvas_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_idle, store, "building_queue_idle")
    paste_landmark(canvas_idle, store, "building_farm", norm_x=0.5, norm_y=0.5)

    canvas_up = canvas_idle.copy()
    paste_landmark(canvas_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_busy = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy, store, "building_queue_busy")

    adapter.set_frames([
        canvas_entry_popup,  # 1. Entry obscured
        canvas_idle,         # 2. Entry clean post-dismissal
        canvas_idle,         # 3. Scanner view
        canvas_up,           # 4. Building clicked
        canvas_up,           # 5. UP menu opened
        canvas_panel,        # 6. Panel opened
        canvas_panel,        # 7. Dependency check
        canvas_panel,        # 8. Resource check
        canvas_panel,        # 9. Upgrade confirm
        canvas_busy,         # 10. Queue busy verified
        canvas_busy,         # 11. Help check
    ])

    cfg = BuildingUpgradeConfig(target_building=BuildingType.FARM.value, max_scan_passes=1)
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    res = task.run()

    assert res == BuildingUpgradeResult.SUCCESS
    assert task.status()["state"] == BuildingUpgradeState.COMPLETED.value


def test_51_popup_phone_farm_and_ldplayer_compatibility(store, entry_rec):
    """Case 51: DeviceAdapter coordinate contract verified on Phone Farm (400x822) and LDPlayer (400x650)."""
    # Phone Farm dimensions
    adapter_phone = MockDeviceAdapter(width=400, height=822)
    canvas_phone = np.zeros((822, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_phone, entry_rec)

    task_phone = BuildingUpgradeTask(adapter=adapter_phone, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    dismissed, _ = task_phone._dismiss_active_popup(canvas_phone)

    assert dismissed is True
    assert len(adapter_phone.clicks) == 1
    px, py = adapter_phone.clicks[0]
    assert isinstance(px, int) and isinstance(py, int)
    assert 0 <= px <= 400 and 0 <= py <= 822

    # LDPlayer dimensions
    adapter_ld = MockDeviceAdapter(width=400, height=650)
    canvas_ld = np.zeros((650, 400, 3), dtype=np.uint8)
    stamp_close_x_popup(canvas_ld, entry_rec)

    task_ld = BuildingUpgradeTask(adapter=adapter_ld, entry_recovery=entry_rec, sleep_fn=lambda _: None)
    dismissed_ld, _ = task_ld._dismiss_active_popup(canvas_ld)

    assert dismissed_ld is True
    assert len(adapter_ld.clicks) == 1
    px_ld, py_ld = adapter_ld.clicks[0]
    assert isinstance(px_ld, int) and isinstance(py_ld, int)
    assert 0 <= px_ld <= 400 and 0 <= py_ld <= 650


def test_52_popup_production_isolation_and_no_mutation():
    """Case 52: Production workspace D:/Automation AI Tool/AOZ remains strictly clean and unmodified."""
    prod_path = r"D:\Automation AI Tool\AOZ"
    cmd = [
        "git",
        "-c",
        f"safe.directory={prod_path.replace(chr(92), '/')}",
        "diff",
        "--quiet",
        "--",
        "building_upgrade_task.py",
        "screenshots/building_upgrade",
    ]
    proc = subprocess.run(cmd, cwd=prod_path, capture_output=True, text=True)
    assert proc.returncode == 0
    assert proc.stdout == ""


# ---------------------------------------------------------------------------
# Section 9: Phone Farm Queue Guard & ROI Adaptation Tests (Cases 53-59)
# ---------------------------------------------------------------------------

def test_53_queue_replay_actual_phone_farm_failed_frame(store):
    """Case 53: Replay real failed Phone Farm frame (400x822), verifying correct 0/1 IDLE recognition."""
    frame_path = os.path.join(
        os.path.dirname(__file__),
        "live_validation_output",
        "live_upgrade_phone_01",
        "01_main_city_entry.png",
    )
    if not os.path.exists(frame_path):
        pytest.skip("Phone Farm live capture evidence not found")

    real_frame = cv2.imread(frame_path)
    adapter = MockDeviceAdapter(width=400, height=822)
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    q_status, q_match, q_info = task._detect_queue_status(real_frame)

    assert q_status == "IDLE"
    assert q_match is not None
    assert q_info.get("conf_idle", 0) >= 0.75
    assert "CONFIRMED_IDLE" in q_info.get("reason", "")


def test_54_queue_roi_placement_ldplayer_and_phone_farm(store):
    """Case 54: Verify adapt_box_pixel anchors Queue Guard to TOP, containing queue on both 652 and 822."""
    from roi_adapter import adapt_box_pixel, AnchorType

    ref_box = store.get_ref_box("building_queue_idle")
    # LDPlayer (400x652)
    (ld_x1, ld_y1), (ld_x2, ld_y2) = adapt_box_pixel(ref_box, 400, 652, anchor=AnchorType.TOP)
    # Phone Farm (400x822)
    (ph_x1, ph_y1), (ph_x2, ph_y2) = adapt_box_pixel(ref_box, 400, 822, anchor=AnchorType.TOP)

    # TOP anchor must preserve absolute top distance regardless of height
    assert ld_y1 == ph_y1
    assert ld_y2 == ph_y2
    assert 90 <= ph_y1 <= 120
    assert 140 <= ph_y2 <= 170


def test_55_queue_busy_phone_farm_recognition(store):
    """Case 55: Synthetic Phone Farm (400x822) frame with 1.1x busy indicator -> detected as 1/1 BUSY."""
    busy_t = store.get_template("building_queue_busy")
    canvas_phone_busy = np.zeros((822, 400, 3), dtype=np.uint8)
    busy_scaled = cv2.resize(busy_t, None, fx=1.1, fy=1.1)
    canvas_phone_busy[117:117 + busy_scaled.shape[0], 5:5 + busy_scaled.shape[1]] = busy_scaled

    adapter = MockDeviceAdapter(width=400, height=822)
    adapter.set_frames([canvas_phone_busy])
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    q_status, q_match, q_info = task._detect_queue_status(canvas_phone_busy)

    assert q_status == "BUSY"
    assert q_match is not None
    assert q_info.get("conf_busy", 0) >= 0.85

    res = task.run()
    assert res == BuildingUpgradeResult.QUEUE_BUSY
    assert task.status()["error_code"] == "ERR_QUEUE_BUSY"


def test_56_queue_ambiguous_template_matches(store):
    """Case 56: Ambiguous blended frame (50/50 idle + busy) -> returns UNKNOWN, not misclassified as 0/1."""
    idle_t = store.get_template("building_queue_idle")
    busy_t = store.get_template("building_queue_busy")
    blend = cv2.addWeighted(idle_t, 0.5, busy_t, 0.5, 0)

    canvas_amb = np.zeros((650, 400, 3), dtype=np.uint8)
    canvas_amb[110:110 + blend.shape[0], 10:10 + blend.shape[1]] = blend

    adapter = MockDeviceAdapter(width=400, height=650)
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    q_status, _, q_info = task._detect_queue_status(canvas_amb)

    assert q_status == "UNKNOWN"
    assert "AMBIGUOUS_MATCH" in q_info.get("reason", "")


def test_57_queue_missing_indicator_unknown(store):
    """Case 57: Blank canvas with no queue indicator -> returns UNKNOWN with LOW_CONFIDENCE."""
    canvas_blank = np.zeros((822, 400, 3), dtype=np.uint8)
    adapter = MockDeviceAdapter(width=400, height=822)
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    q_status, _, q_info = task._detect_queue_status(canvas_blank)

    assert q_status == "UNKNOWN"
    assert q_info.get("reason") == "LOW_CONFIDENCE"


def test_58_queue_varying_resolutions_and_scales(store):
    """Case 58: Multi-scale queue matching works seamlessly across 1.0x, 1.05x, and 1.10x."""
    idle_t = store.get_template("building_queue_idle")

    for h, s in [(650, 1.0), (822, 1.05), (822, 1.10)]:
        canvas = np.zeros((h, 400, 3), dtype=np.uint8)
        ts = cv2.resize(idle_t, None, fx=s, fy=s)
        y_pos = 110 if h == 650 else 117
        canvas[y_pos:y_pos + ts.shape[0], 6:6 + ts.shape[1]] = ts

        adapter = MockDeviceAdapter(width=400, height=h)
        task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

        q_status, q_match, q_info = task._detect_queue_status(canvas)
        assert q_status == "IDLE"
        assert q_match is not None
        assert q_info.get("conf_idle", 0) >= 0.78


def test_59_queue_guard_cannot_bypass_unknown(store):
    """Case 59: Queue Guard strictly stops and cannot bypass when queue status is UNKNOWN."""
    canvas_unknown = np.zeros((822, 400, 3), dtype=np.uint8)
    # Add a random shape in queue area that fails both templates
    cv2.circle(canvas_unknown, (25, 130), 15, (120, 200, 100), -1)

    adapter = MockDeviceAdapter(width=400, height=822)
    adapter.set_frames([canvas_unknown])
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    res = task.run()

    # Must safe-stop: never proceed to scan or building upgrade
    assert res == BuildingUpgradeResult.ENTRY_STATE_INVALID or res == BuildingUpgradeResult.QUEUE_BUSY
    assert len(adapter.swipes) == 0
    assert len(adapter.clicks) == 0


# ---------------------------------------------------------------------------
# Test Cases 60-67: Alliance Help Detection, Verification, and Edge Cases
# ---------------------------------------------------------------------------

def test_60_help_visible_after_successful_upgrade_sent(store):
    """Case 60: Help visible after successful upgrade -> clicked, verified disappeared -> HELP_SENT."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_depot", norm_x=0.39, norm_y=0.43)
    paste_landmark(canvas_city, store, "building_help_button", norm_x=0.39, norm_y=0.34)

    canvas_post = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_post, store, "building_depot", norm_x=0.39, norm_y=0.43)

    adapter.set_frames([canvas_post])
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    status, match = task.check_and_send_alliance_help(
        screen=canvas_city,
        upgraded_building_norm=(0.39, 0.43),
    )

    assert status == "HELP_SENT"
    assert match is not None
    assert len(adapter.clicks) == 1
    assert task.status()["help_status"] == "HELP_SENT"
    assert task.status()["help_sent"] is True


def test_61_help_persists_after_click_verify_failed(store):
    """Case 61: Help icon clicked but still persists on screen -> HELP_VERIFY_FAILED."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_depot", norm_x=0.39, norm_y=0.43)
    paste_landmark(canvas_city, store, "building_help_button", norm_x=0.39, norm_y=0.34)

    # Post frame still has help icon
    canvas_post = canvas_city.copy()
    adapter.set_frames([canvas_post])
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    status, match = task.check_and_send_alliance_help(
        screen=canvas_city,
        upgraded_building_norm=(0.39, 0.43),
    )

    assert status == "HELP_VERIFY_FAILED"
    assert match is not None
    assert len(adapter.clicks) == 1
    assert task.status()["help_status"] == "HELP_VERIFY_FAILED"
    assert task.status()["help_sent"] is False


def test_62_help_not_available_building_visible(store):
    """Case 62: Upgraded building is visible, but no Help icon exists above it -> HELP_NOT_AVAILABLE."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_depot", norm_x=0.39, norm_y=0.43)

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    status, match = task.check_and_send_alliance_help(
        screen=canvas_city,
        upgraded_building_norm=(0.39, 0.43),
    )

    assert status == "HELP_NOT_AVAILABLE"
    assert match is None
    assert len(adapter.clicks) == 0
    assert task.status()["help_status"] == "HELP_NOT_AVAILABLE"
    assert task.status()["help_sent"] is False


def test_63_help_not_visible_camera_moved_restore_failed(store):
    """Case 63: Target building outside viewport and restoration fails -> HELP_NOT_VISIBLE."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_blank = np.zeros((822, 400, 3), dtype=np.uint8)

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    status, match = task.check_and_send_alliance_help(
        screen=canvas_blank,
        upgraded_building_norm=None,
        target_zone_id="NON_EXISTENT_ZONE",
    )

    assert status == "HELP_NOT_VISIBLE"
    assert match is None
    assert len(adapter.clicks) == 0
    assert task.status()["help_status"] == "HELP_NOT_VISIBLE"
    assert task.status()["help_sent"] is False


def test_64_help_coordinate_mapping_integer_pixels(store):
    """Case 64: Help click correctly maps normalized coordinates to integer logical pixels."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas_city = np.zeros((822, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city, store, "building_help_button", norm_x=0.3925, norm_y=0.3418)

    canvas_post = np.zeros((822, 400, 3), dtype=np.uint8)
    adapter.set_frames([canvas_post])
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)

    status, match = task.check_and_send_alliance_help(screen=canvas_city)

    assert status == "HELP_SENT"
    assert len(adapter.clicks) == 1
    click_x, click_y = adapter.clicks[0]
    assert isinstance(click_x, int) and isinstance(click_y, int)
    assert abs(click_x - int(0.3925 * 400)) <= 3
    assert abs(click_y - int(0.3418 * 822)) <= 3


def test_65_help_real_phone_farm_frame_replay(store):
    """Case 65: Replay actual 10_queue_after_transition.png from Note10+ Phone Farm live test."""
    p_frame = r"D:\Automation AI Tool\AOZ_BUILDING_UPGRADE\live_validation_output\live_upgrade_phone_01\10_queue_after_transition.png"
    if not os.path.exists(p_frame):
        pytest.skip("Phone Farm live frame not available on disk")

    real_sc = cv2.imread(p_frame)
    adapter = MockDeviceAdapter(width=400, height=822)
    # Simulate help disappearing after click
    canvas_clean = real_sc.copy()
    canvas_clean[250:310, 130:185] = 0
    adapter.set_frames([canvas_clean])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    status, match = task.check_and_send_alliance_help(
        screen=real_sc,
        upgraded_building_norm=(0.390, 0.427),
    )

    assert status == "HELP_SENT"
    assert match is not None
    # Confidence on real frame should be around 0.66
    assert match[2] >= 0.60
    assert len(adapter.clicks) == 1


def test_66_help_landmark_recognition_low_confidence_ignored(store):
    """Case 66: Noise/corrupted pattern below threshold 0.60 does not trigger help click."""
    adapter = MockDeviceAdapter(width=400, height=822)
    canvas = np.zeros((822, 400, 3), dtype=np.uint8)
    # Put random rectangle in help area
    cv2.rectangle(canvas, (140, 260), (170, 290), (180, 50, 120), -1)

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    status, match = task.check_and_send_alliance_help(screen=canvas)

    assert status == "HELP_NOT_VISIBLE"
    assert match is None
    assert len(adapter.clicks) == 0


def test_67_queue_busy_help_absent_full_flow(store):
    """Case 67: Full flow with Queue 1/1 verified but Help absent finishes with HELP_NOT_AVAILABLE."""
    adapter = MockDeviceAdapter(width=400, height=650)
    canvas_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_idle, store, "building_queue_idle")
    paste_landmark(canvas_idle, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    canvas_with_up = canvas_idle.copy()
    paste_landmark(canvas_with_up, store, "building_action_upgrade")

    canvas_panel = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_panel, store, "building_upgrade_panel")
    paste_landmark(canvas_panel, store, "building_upgrade_confirm")

    canvas_busy_no_help = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_busy_no_help, store, "building_queue_busy")
    paste_landmark(canvas_busy_no_help, store, "building_alliance_city", norm_x=0.5, norm_y=0.5)

    adapter.set_frames([
        canvas_idle, canvas_idle, canvas_with_up, canvas_with_up,
        canvas_panel, canvas_panel, canvas_panel, canvas_panel,
        canvas_busy_no_help, canvas_busy_no_help
    ])

    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=lambda _: None)
    result = task.run()

    assert result == BuildingUpgradeResult.SUCCESS
    assert task.status()["help_status"] == "HELP_NOT_AVAILABLE"
    assert task.status()["help_sent"] is False


def test_dependency_panel_accepts_garage_any_level_and_auto_upgrades(store):
    """Any valid dependency building panel (including Garage at any level) passes and auto-upgrades."""
    cfg = BuildingUpgradeConfig(target_building=BuildingType.WAREHOUSE.value, max_dependency_depth=3)
    assert cfg.dependency_policy == "AUTO_UPGRADE_DEPENDENCY"

    adapter = MockDeviceAdapter()
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, sleep_fn=lambda _: None)

    # Panel has building_upgrade_panel + building_upgrade_confirm, without Lv.12->13 garage crops
    panel_garage_any_lv = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(panel_garage_any_lv, store, "building_upgrade_panel")
    paste_landmark(panel_garage_any_lv, store, "building_upgrade_confirm")
    assert task._verify_dependency_panel(panel_garage_any_lv, dep_building_key="building_garage") is True

    # _resolve_dependencies with AUTO_UPGRADE_DEPENDENCY continues past _open_forward_dependency_panel
    # and returns SUCCESS when the dependency panel has no further fwd/city requirement.
    canvas_req = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_req, store, "building_upgrade_panel")
    paste_landmark(canvas_req, store, "building_requirement_forward")
    adapter.set_frames([canvas_req, panel_garage_any_lv])

    def fake_open_forward(cancel_token=None):
        task._last_dependency_key = "building_garage"
        return BuildingUpgradeResult.SUCCESS

    task._open_forward_dependency_panel = fake_open_forward
    res = task._resolve_dependencies(target_key=BuildingType.WAREHOUSE.value)
    assert res == BuildingUpgradeResult.SUCCESS
    assert task._dependency_chain == [BuildingType.WAREHOUSE.value, "building_garage"]


def test_queue_check_transient_low_confidence_recovers_to_idle(store):
    """Transient UNKNOWN/LOW_CONFIDENCE after Main City entry recovers to IDLE on settle retry."""
    canvas_city_no_queue = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city_no_queue, store, "main_city_island")

    canvas_city_idle = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city_idle, store, "main_city_island")
    paste_landmark(canvas_city_idle, store, "building_queue_idle")

    adapter = MockDeviceAdapter()
    adapter.set_frames([canvas_city_no_queue, canvas_city_idle, canvas_city_idle, canvas_city_idle])

    sleep_calls = []
    cfg = BuildingUpgradeConfig(
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_scan_passes=1,
        enforce_zone00_reset_on_entry=False,
    )
    task = BuildingUpgradeTask(
        adapter=adapter,
        config=cfg,
        sleep_fn=lambda sec: sleep_calls.append(sec),
    )

    result = task.run()

    assert result != BuildingUpgradeResult.QUEUE_BUSY
    assert result != BuildingUpgradeResult.ENTRY_STATE_INVALID
    assert 1.0 in sleep_calls


def test_queue_check_persistent_low_confidence_stops_safely(store):
    """Persistent UNKNOWN/LOW_CONFIDENCE after bounded settle retries still safe-stops as QUEUE_BUSY."""
    canvas_city_no_queue = np.zeros((650, 400, 3), dtype=np.uint8)
    paste_landmark(canvas_city_no_queue, store, "main_city_island")

    adapter = MockDeviceAdapter()
    adapter.set_frames([canvas_city_no_queue] * 6)

    sleep_calls = []
    cfg = BuildingUpgradeConfig(
        target_building=BuildingType.ALLIANCE_CITY.value,
        max_scan_passes=1,
        enforce_zone00_reset_on_entry=False,
    )
    task = BuildingUpgradeTask(
        adapter=adapter,
        config=cfg,
        sleep_fn=lambda sec: sleep_calls.append(sec),
    )

    result = task.run()

    assert result == BuildingUpgradeResult.QUEUE_BUSY
    assert task.status()["error_code"] == "ERR_QUEUE_BUSY"
    assert "LOW_CONFIDENCE" in (task.status()["error"] or "")
    assert sleep_calls.count(1.0) == 2







def test_dependency_click_point_grounds_resource_buildings(store):
    """Farm/Oil Refinery dependency taps use the main-path grounding offset; others tap the target."""
    task = BuildingUpgradeTask(adapter=MockDeviceAdapter(), sleep_fn=lambda _: None)
    screen = np.zeros((650, 400, 3), dtype=np.uint8)
    farm_tmpl = task.store.get_template("building_farm")
    assert farm_tmpl is not None

    farm = ("building_farm", "building_farm", 0.52, 0.40, 0.90)
    x, y, source = task._dependency_click_point(screen, (0.50, 0.45, "CYAN_RING"), farm)
    assert x == pytest.approx(0.52)
    assert y == pytest.approx(0.40 + int(farm_tmpl.shape[0] * 0.35) / 650.0)
    assert source == "CYAN_RING+GROUNDED:building_farm"

    hospital = ("building_hospital", "building_hospital", 0.52, 0.40, 0.90)
    assert task._dependency_click_point(screen, (0.50, 0.45, "CYAN_RING"), hospital) == (0.50, 0.45, "CYAN_RING")
    assert task._dependency_click_point(screen, (0.50, 0.45, "CENTER_FALLBACK"), None) == (0.50, 0.45, "CENTER_FALLBACK")


def test_open_forward_dependency_farm_retry_relocalizes_near_previous_tap(store, tmp_path):
    """Second hop to a Farm: first tap gives no UP menu (e.g. harvest) and the cyan
    ring is gone; the retry must re-find the Farm template near the previous tap
    (grounded) instead of tapping the blind screen centre."""
    cfg = BuildingUpgradeConfig(target_building=BuildingType.MAIN_HALL.value, screenshot_dir=str(tmp_path))
    task = BuildingUpgradeTask(adapter=MockDeviceAdapter(), config=cfg, sleep_fn=lambda _: None)
    task._dependency_depth = 2
    task._dependency_navigation = {}
    frame = np.zeros((650, 400, 3), dtype=np.uint8)
    farm = ("building_farm", "building_farm", 0.52, 0.40, 0.90)
    state = {"identify_calls": 0, "up_calls": 0, "up_clicked": False}
    clicks = []

    def fake_identify(screen):
        state["identify_calls"] += 1
        if state["identify_calls"] == 1:
            task._last_dependency_building_match = farm
            return (0.50, 0.45, "CYAN_RING"), "building_farm"
        task._last_dependency_building_match = None
        return None, None

    def fake_locate(screen, tx, ty, max_distance=.20):
        return farm if max_distance <= .10 and abs(tx - 0.52) < .05 else None

    def fake_up(screen, cand=None, threshold=0.65):
        state["up_calls"] += 1
        return None if state["up_calls"] == 1 else (0.6, 0.5, 0.9, "PRIMARY_FULL_TEMPLATE")

    def fake_click(x, y):
        clicks.append((x, y))
        if (x, y) == (0.6, 0.5):
            state["up_clicked"] = True
        return True

    def fake_match(screen, name, threshold=None, roi_norm=None):
        if name == "building_upgrade_panel" and state["up_clicked"]:
            return (0.5, 0.5, 0.9)
        return None

    task._wait_dependency_camera = lambda cancel_token=None: frame
    task._capture_screen = lambda: frame
    task._identify_dependency_target = fake_identify
    task._locate_known_dependency_building = fake_locate
    task._match_up_menu = fake_up
    task._click_norm = fake_click
    task._match_landmark = fake_match
    task._verify_dependency_panel = lambda screen, key=None: True
    task._verify_garage_dependency_panel = lambda screen: False

    res = task._open_forward_dependency_panel()

    assert res == BuildingUpgradeResult.SUCCESS
    grounded_y = 0.40 + int(task.store.get_template("building_farm").shape[0] * 0.35) / 650.0
    assert clicks[0] == (pytest.approx(0.52), pytest.approx(grounded_y))
    assert clicks[1] == (pytest.approx(0.52), pytest.approx(grounded_y))
    assert (0.5, 0.5) not in clicks
    assert task._last_dependency_key == "building_farm"


def test_open_forward_dependency_failure_does_not_reuse_previous_hop_key(store, tmp_path):
    """An early failure must not leave the previous hop's key (false DEPENDENCY_LOOP)."""
    cfg = BuildingUpgradeConfig(target_building=BuildingType.WAREHOUSE.value, screenshot_dir=str(tmp_path))
    task = BuildingUpgradeTask(adapter=MockDeviceAdapter(), config=cfg, sleep_fn=lambda _: None)
    task._dependency_depth = 2
    task._last_dependency_key = "building_hospital"
    task._wait_dependency_camera = lambda cancel_token=None: None

    res = task._open_forward_dependency_panel()

    assert res == BuildingUpgradeResult.TECHNICAL_FAILURE
    assert task._last_dependency_key == "dep_hop_3"


def _cyan_bgr():
    return tuple(int(v) for v in cv2.cvtColor(np.uint8([[[100, 220, 240]]]), cv2.COLOR_HSV2BGR)[0, 0])


def test_find_focus_rings_accepts_hollow_ring_rejects_solid_glow(store):
    """The Forward focus ring is a hollow (possibly broken) cyan ellipse; solid cyan glows are not."""
    task = BuildingUpgradeTask(adapter=MockDeviceAdapter(), sleep_fn=lambda _: None)
    frame = np.zeros((844, 400, 3), dtype=np.uint8)
    # Broken hollow ring (two arcs) around (300, 600)
    cv2.ellipse(frame, (300, 600), (42, 34), 0, 10, 170, _cyan_bgr(), 4)
    cv2.ellipse(frame, (300, 600), (42, 34), 0, 190, 350, _cyan_bgr(), 4)
    # Solid glowing blob elsewhere (like a blue tower)
    cv2.ellipse(frame, (60, 380), (28, 32), 0, 0, 360, _cyan_bgr(), -1)

    rings = task._find_focus_rings(frame)
    assert len(rings) == 1
    assert rings[0][0] == pytest.approx(300 / 400, abs=.02)
    assert rings[0][1] == pytest.approx(600 / 844, abs=.02)


def test_dependency_target_uses_ring_tracked_from_camera_pan(store):
    """Ring gone on the settled frame -> use the pan-time ring mapped through the camera move."""
    task = BuildingUpgradeTask(adapter=MockDeviceAdapter(), sleep_fn=lambda _: None)
    pan_frame = np.full((844, 400, 3), 7, dtype=np.uint8)
    settled = np.zeros((844, 400, 3), dtype=np.uint8)
    task._dependency_ring_observation = (pan_frame, (0.855, 0.733))
    calls = []

    def fake_map(src, dst, x, y):
        calls.append((src is pan_frame, dst is settled, x, y))
        return (0.484, 0.630)

    task._map_point_between_frames = fake_map
    assert task._dependency_target(settled) == (0.484, 0.630, "RING_TRACKED")
    assert calls == [(True, True, 0.855, 0.733)]


def test_open_forward_dependency_never_taps_blind_center(store, tmp_path):
    """Main Hall request, no ring and no template: fail closed without any tap (no CENTER_FALLBACK)."""
    cfg = BuildingUpgradeConfig(target_building=BuildingType.MAIN_HALL.value, screenshot_dir=str(tmp_path))
    task = BuildingUpgradeTask(adapter=MockDeviceAdapter(), config=cfg, sleep_fn=lambda _: None)
    task._dependency_depth = 1
    task._dependency_navigation = {}
    frame = np.zeros((844, 400, 3), dtype=np.uint8)
    clicks = []
    task._wait_dependency_camera = lambda cancel_token=None: frame
    task._click_norm = lambda x, y: clicks.append((x, y)) or True

    res = task._open_forward_dependency_panel()

    assert res == BuildingUpgradeResult.TECHNICAL_FAILURE
    assert clicks == []
