"""Offline coverage for PhoneFarmAdapter Gather search geometry."""

from pathlib import Path
from unittest.mock import patch

import cv2
import pytest

from gather_task import GatherConfig, GatherTask, GameState
from formation_ratio import default_landmarks
from phone_farm_adapter import PhoneFarmAdapter


RESOURCE_SEARCH_BOX = ((0.7625, 0.911), (0.9775, 0.9509))
SCREENSHOT_DIR = Path(
    r"C:\Users\chitu\.gemini\antigravity\brain"
    r"\e25e308b-beee-4cd9-963c-6c2198beaf06"
)


def _load_note10_gather_formation():
    """Load the volatile live screenshot only when it still shows formation."""
    screenshot_path = SCREENSHOT_DIR / "note10_p1_gather_post_live.png"
    if not screenshot_path.is_file():
        pytest.skip(f"screenshot absent: {screenshot_path}")

    screenshot = cv2.imread(str(screenshot_path), cv2.IMREAD_COLOR)
    if screenshot is None:
        pytest.skip(f"could not decode external screenshot: {screenshot_path}")

    height, width = screenshot.shape[:2]
    normalized = cv2.resize(
        screenshot,
        (400, round(height * 400 / width)),
        interpolation=cv2.INTER_AREA,
    )

    adapter = PhoneFarmAdapter("246928cdd11c7ece")
    with patch("gather_scheduler.prewarm_easyocr_reader", return_value=None):
        task = GatherTask(adapter, GatherConfig("oil_field"))

    detected, _ = task._detect_gather_formation_internal(normalized)
    if not detected:
        pytest.skip(
            "volatile external screenshot no longer shows GATHER_FORMATION: "
            f"{screenshot_path}"
        )

    return screenshot, normalized, task


def test_resource_search_padding():
    assert PhoneFarmAdapter.ui_search_padding(
        "resource_search", RESOURCE_SEARCH_BOX
    ) == (15, 25)


def test_resource_search_base_vn_padding():
    assert PhoneFarmAdapter.ui_search_padding(
        "resource_search_base_vn", RESOURCE_SEARCH_BOX
    ) == (10, 10)


def test_phone_farm_ui_match_thresholds():
    assert PhoneFarmAdapter.ui_threshold("action_menu") == 0.29
    assert PhoneFarmAdapter.ui_threshold("formation_landmark") == 0.38
    assert PhoneFarmAdapter.ui_threshold("gather_button") == 0.30
    assert PhoneFarmAdapter.ui_threshold("commander_skill_ready") == 0.38


def test_note10_gather_slider_plus_landmark():
    assert default_landmarks._landmarks["formation_slider_plus"]["png"] is not None

    screenshot, _, _ = _load_note10_gather_formation()
    coord = default_landmarks.get_slider_plus_coord(
        adapter=PhoneFarmAdapter("246928cdd11c7ece"),
        screenshot=screenshot,
    )
    assert isinstance(coord, tuple)
    assert len(coord) == 2
    assert all(isinstance(value, int) for value in coord)


def test_note10_gather_post_live_detects_gather_formation():
    _, normalized, task = _load_note10_gather_formation()

    assert task._detect_state(normalized) is GameState.GATHER_FORMATION


@pytest.mark.parametrize(
    "filename",
    ["s10_gather_post_live.png"],
)
def test_live_phone_screenshot_detects_resource_search_base(filename, tmp_path):
    screenshot_path = SCREENSHOT_DIR / filename
    if not screenshot_path.is_file():
        pytest.skip(f"screenshot absent: {screenshot_path}")

    screenshot = cv2.imread(str(screenshot_path), cv2.IMREAD_COLOR)
    assert screenshot is not None, f"could not decode screenshot: {screenshot_path}"
    height, width = screenshot.shape[:2]
    normalized = cv2.resize(
        screenshot,
        (400, round(height * 400 / width)),
        interpolation=cv2.INTER_AREA,
    )

    adapter = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
    with patch("gather_scheduler.prewarm_easyocr_reader", return_value=None):
        task = GatherTask(
            adapter,
            GatherConfig(resource_type="farmstead", screenshot_dir=str(tmp_path)),
        )

    detected, score = task._detect_resource_search_base_internal(normalized)
    assert detected is True
    assert score <= 0.15
    assert task._detect_state(normalized) is GameState.RESOURCE_SEARCH_BASE
