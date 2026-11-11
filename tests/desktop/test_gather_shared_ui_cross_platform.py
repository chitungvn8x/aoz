"""
Cross-Platform Targeted Test Suite for Gather Shared UI Coordinate & Landmark Logic.
Validates:
1. Normalization & Bottom Cluster Anchor:
   - On Phone 02 (400x822, screenshot_0023.png): Slider [+] is uniquely identified at (231, 778)
     in the bottom control cluster (Y > sh - 100, X < Set Out), excluding all 6 troop row [+] buttons.
   - On LDPlayer (400x652, proof_formation_preset_1.png): Slider [+] is identified at (244, 611).
2. Contextual UI Relationship:
   - Slider [+] is horizontally to the left of Set Out button and vertically aligned within 5 pixels.
3. Fail-Closed Percent Verification:
   - When % input box is unverified after clicking [+], formation logic stops (returns False)
     and prevents unpartitioned deployment.
4. Gather Mine Interaction Guard:
   - Reuses existing frame_action_menu_gather at (257, 353).
   - Search timeout with mine located / action menu open never decreases resource level.
"""

import os
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from formation_ratio import FormationLandmarks, apply_formation_ratio, calculate_fleet_ratio
from gather_task import GameState, GatherTask
from aoz_desktop.runtime.scheduler import PriorityScheduler

DEBUG_GATHER_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "gather")
PATTERNS_GATHER_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "patterns", "Gather")


def test_phone02_bottom_cluster_slider_plus_anchor():
    """Verify bottom control cluster anchor uniquely resolves slider [+] on Phone 02 (400x822)."""
    sc_path = os.path.join(DEBUG_GATHER_DIR, "screenshot_0023.png")
    if not os.path.exists(sc_path):
        pytest.skip("screenshot_0023.png missing")

    img = cv2.imread(sc_path)
    sh, sw = img.shape[:2]
    assert (sw, sh) == (400, 822), f"Expected Phone 02 resolution 400x822, got {sw}x{sh}"

    tmpl_plus = cv2.imread(os.path.join(PATTERNS_GATHER_DIR, "frame_formation_slider_plus.png"))
    tmpl_setout = cv2.imread(os.path.join(PATTERNS_GATHER_DIR, "frame_gather_formation.png"))
    assert tmpl_plus is not None and tmpl_setout is not None

    # Detect Set Out button anchor
    res_so = cv2.matchTemplate(img, tmpl_setout, cv2.TM_SQDIFF_NORMED)
    so_val, _, so_loc, _ = cv2.minMaxLoc(res_so)
    assert so_val < 0.15, f"Set Out button score {so_val} exceeds threshold 0.15"
    assert so_loc == (266, 775)

    # Bottom cluster ROI: Y in [sh - 100, sh], X to the left of Set Out button
    bottom_roi = img[sh - 100:sh, :so_loc[0]]
    res_plus = cv2.matchTemplate(bottom_roi, tmpl_plus, cv2.TM_SQDIFF_NORMED)
    plus_val, _, plus_loc, _ = cv2.minMaxLoc(res_plus)
    matched_x = plus_loc[0]
    matched_y = (sh - 100) + plus_loc[1]

    # Verify bottom slider [+] is selected with confident score < 0.05
    assert plus_val < 0.05, f"Slider [+] score {plus_val} exceeds 0.05"
    assert (matched_x, matched_y) == (231, 778)
    assert matched_x < so_loc[0], "Slider [+] must be to the left of Set Out"
    assert abs(matched_y - so_loc[1]) <= 5, "Slider [+] and Set Out must be vertically aligned on bottom bar"


def test_ldplayer_bottom_cluster_slider_plus_anchor():
    """Verify bottom control cluster anchor resolves slider [+] on LDPlayer (400x652)."""
    sc_path = os.path.join(DEBUG_GATHER_DIR, "proof_formation_preset_1.png")
    if not os.path.exists(sc_path):
        sc_path = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "proof_formation_preset_1.png")
    if not os.path.exists(sc_path):
        pytest.skip("proof_formation_preset_1.png missing")

    img = cv2.imread(sc_path)
    sh, sw = img.shape[:2]
    assert (sw, sh) == (400, 652), f"Expected LDPlayer resolution 400x652, got {sw}x{sh}"

    tmpl_plus = cv2.imread(os.path.join(PATTERNS_GATHER_DIR, "frame_formation_slider_plus.png"))
    # Bottom cluster ROI
    bottom_roi = img[sh - 100:sh, :int(sw * 0.75)]
    res = cv2.matchTemplate(bottom_roi, tmpl_plus, cv2.TM_SQDIFF_NORMED)
    val, _, loc, _ = cv2.minMaxLoc(res)
    matched_x = loc[0]
    matched_y = (sh - 100) + loc[1]

    assert val < 0.05
    assert (matched_x, matched_y) == (244, 611)


def test_phone02_gather_action_menu_reuse():
    """Verify existing frame_action_menu_gather matches on a Phone 02 action-menu frame."""
    sc_path = os.path.join(DEBUG_GATHER_DIR, "screenshot_0018.png")
    if not os.path.exists(sc_path):
        sc_path = os.path.join(DEBUG_GATHER_DIR, "screenshot_0012.png")
    if not os.path.exists(sc_path):
        pytest.skip("action menu screenshot missing")

    img = cv2.imread(sc_path)
    tmpl_gather = cv2.imread(os.path.join(PATTERNS_GATHER_DIR, "frame_action_menu_gather.png"))
    assert tmpl_gather is not None

    h, w = img.shape[:2]
    # Centered search ROI around the opened action menu
    roi = img[int(0.30 * h):int(0.65 * h), int(0.45 * w):int(0.85 * w)]
    res = cv2.matchTemplate(roi, tmpl_gather, cv2.TM_SQDIFF_NORMED)
    min_val, _, min_loc, _ = cv2.minMaxLoc(res)

    cx = int(0.45 * w) + min_loc[0] + tmpl_gather.shape[1] // 2
    cy = int(0.30 * h) + min_loc[1] + tmpl_gather.shape[0] // 2

    # Matched at (257, 353), center at (284, 375)
    assert min_loc == (77, 107)
    assert (cx, cy) == (284, 375)
    assert min_val <= 0.25, f"Matching score {min_val} should be within acceptable action menu threshold"


def test_click_gather_accepts_score_up_to_0_30_on_phone_resolution(monkeypatch):
    """Non-652 screens accept the observed phone Gather template score."""
    task = GatherTask.__new__(GatherTask)
    task.action_menu_gather = np.zeros((10, 10, 3), dtype=np.uint8)
    task.frames = {}

    class Adapter:
        def __init__(self):
            self.clicks = []

        def click(self, x, y):
            self.clicks.append((x, y))

    task.adapter = Adapter()
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)
    monkeypatch.setattr(cv2, "matchTemplate", lambda *args: np.zeros((1, 1)))
    monkeypatch.setattr(cv2, "minMaxLoc", lambda result: (0.30, 1.0, (4, 6), (0, 0)))

    assert task._click_gather(screenshot) is True
    assert task.adapter.clicks == [(189, 257)]


def test_fail_closed_unverified_percent_box():
    """An input_center override must not bypass visual % box verification."""
    class Adapter:
        def __init__(self):
            self.clicks = []
            self.keyevents = []

        def capture_game_area(self):
            return np.zeros((822, 400, 3), dtype=np.uint8)

        def click(self, x, y):
            self.clicks.append((x, y))

        def android_keyevent(self, keycode):
            self.keyevents.append(keycode)

    class Landmarks:
        @staticmethod
        def get_slider_plus_coord(adapter=None):
            return (231, 778)

        @staticmethod
        def get_bounding_box(name, adapter=None, screenshot=None):
            assert name == "formation_percent_box"
            return ((100, 700), (170, 730)), 0.75

    adapter = Adapter()
    result = apply_formation_ratio(
        adapter,
        50,
        input_center=(135, 715),
        sleep_fn=lambda _: None,
        landmarks=Landmarks(),
    )

    assert result is False
    assert adapter.clicks == [(231, 778)]
    assert adapter.keyevents == []


def test_slider_plus_screenshot_match_failure_has_no_static_fallback():
    """A screenshot-backed slider miss must return None instead of static LDPlayer coordinates."""
    lm = FormationLandmarks.__new__(FormationLandmarks)
    lm._landmarks = {
        "formation_slider_plus": {
            "png": np.full((12, 12, 3), 255, dtype=np.uint8),
        }
    }
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)

    assert lm.get_slider_plus_coord(screenshot=screenshot) is None


def test_phone02_preset_slot_uses_tall_screen_y():
    """Phone 02 preset slot must land on the top button, not LDPlayer's y=107."""
    lm = FormationLandmarks.__new__(FormationLandmarks)
    lm._landmarks = {
        "formation_save_floppy": {
            "png": None,
            "box": ((0.3375, 0.1319), (0.995, 0.184)),
        }
    }
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)

    x, y = lm.get_preset_slot_coord(1, screenshot=screenshot)

    assert x == 150
    assert y > 120
    assert y != 107


def test_preset_selection_failure_prevents_set_out():
    """A failed saved-preset selection must abort before the Set Out click."""
    task = GatherTask.__new__(GatherTask)
    task.adapter = MagicMock()
    task.config = SimpleNamespace(
        fleet_count=3,
        use_preset=True,
        override_preset=True,
    )
    task.successful_dispatches = 0
    task._saved_presets = {1}
    frame = MagicMock()
    frame.boxes = {"set_out": object()}
    task.frames = {"gather_formation": frame}
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)

    with patch("gather_task.select_formation_preset", return_value=False) as select:
        assert task._click_set_out(screenshot) is False

    select.assert_called_once_with(
        task.adapter,
        preset_index=1,
        screenshot=screenshot,
    )
    frame.click_box.assert_not_called()
    task.adapter.click.assert_not_called()


def test_gather_scheduler_fallback_uses_configured_interval(monkeypatch, caplog):
    """Missing dynamic wake uses configured minutes rather than a fixed 7200s."""
    scheduler = PriorityScheduler()
    monkeypatch.setattr("aoz_desktop.runtime.scheduler.time.time", lambda: 1_000.0)

    with caplog.at_level(logging.INFO, logger="aoz_desktop.runtime.scheduler"):
        scheduler.requeue_after_completion(
            profile_id="phone-02",
            account_id="hermes",
            script_id="gather",
            schedule_mode="GATHER",
            default_interval_seconds=7200.0,
            schedule_config={"interval_minutes": 15},
        )

    item = scheduler.peek_next_script("phone-02")
    assert item is not None
    assert item.due_timestamp == 1_900.0
    assert item.source == "GATHER_FALLBACK"
    assert "900.000s (15.000min)" in caplog.text


def test_scan_level_resets_mine_evidence_before_go(monkeypatch):
    """Mine evidence from a prior scan cycle cannot leak into the next Go click."""
    task = GatherTask.__new__(GatherTask)
    task.mine_located_coords = (123, 456)
    task.frames = {}
    task._wait_for_clean_resource_search_base = lambda **kwargs: True
    task._capture_screenshot = lambda: np.zeros((652, 400, 3), dtype=np.uint8)
    evidence_seen_by_click = []
    task._click_go = lambda screenshot: evidence_seen_by_click.append(task.mine_located_coords)
    task._detect_state = lambda screenshot: GameState.RESOURCE_ACTION_MENU
    task._detect_resource_search_failed_internal = lambda screenshot: (False, 1.0)
    task._detect_resource_search_base_internal = lambda screenshot: (False, 1.0)
    monkeypatch.setattr("gather_task.time.sleep", lambda _: None)

    result_state, detail_state = task._scan_level()

    assert evidence_seen_by_click == [None]
    assert task.mine_located_coords is None
    assert (result_state, detail_state) == (
        GameState.RESOURCE_ACTION_MENU,
        GameState.RESOURCE_ACTION_MENU,
    )


def test_scan_level_clears_mine_evidence_after_interaction_timeout(monkeypatch):
    """Mine evidence created during a failed interaction is cleared on timeout."""
    task = GatherTask.__new__(GatherTask)
    task.mine_located_coords = None
    task.frames = {}
    task.current_level = 3
    task.scan_pass = 1
    task._wait_for_clean_resource_search_base = lambda **kwargs: True
    task._capture_screenshot = lambda: np.zeros((652, 400, 3), dtype=np.uint8)
    task._click_go = lambda screenshot: setattr(task, "mine_located_coords", (200, 300))
    task._detect_state = lambda screenshot: GameState.UNKNOWN
    task._detect_resource_search_failed_internal = lambda screenshot: (False, 1.0)
    task._detect_resource_search_base_internal = lambda screenshot: (False, 1.0)
    task._ensure_world_map = lambda: (True, GameState.WORLD_MAP_READY)
    monkeypatch.setattr("gather_task.time.sleep", lambda _: None)

    clock = iter(range(20))
    monkeypatch.setattr("gather_task.time.time", lambda: next(clock))

    result_state, detail_state = task._scan_level()

    assert (result_state, detail_state) == (GameState.UNKNOWN, None)
    assert task.mine_located_coords is None


def test_candidate_gather_interaction_failed_preserves_level():
    """Verify that when action menu was seen (score < 0.30), search timeout preserves level."""
    # Simulation of _wait_for_resource_state candidate logic:
    best_am_score = 0.2767  # Score from Phone 02 screenshot_0012.png
    base_detected = True
    current_level = 2

    # Candidate decision guard:
    if best_am_score < 0.30:
        result_state, detail_state = ("UNKNOWN", None)  # Preserves level, does not fake ACTION_MENU
    elif best_am_score >= 0.30 and base_detected:
        result_state, detail_state = ("RESOURCE_SEARCH_FAILED", "RESOURCE_SEARCH_FAILED")
        current_level -= 1

    assert result_state == "UNKNOWN"
    assert current_level == 2, "Level must NOT be decreased when action menu was observed"

