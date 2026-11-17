from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from roi_adapter import adapt_box_center, adapt_box_pixel, get_anchor_for_frame
from switch_account_task import LandmarkPattern


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PATTERN_DIR = PROJECT_ROOT / "patterns" / "Switch_account"
LANDMARK_NAMES = (
    "btn_open_player_info",
    "tab_account",
    "btn_switch_account",
    "input_username",
    "input_password",
    "btn_login",
)
RESOLUTIONS = (
    (400, 652),
    (540, 1110),
    (1080, 2220),
)


def _landmark(name: str) -> LandmarkPattern:
    landmark = LandmarkPattern(name, base_dir=str(PATTERN_DIR))
    assert landmark.is_loaded() is True
    assert landmark.pattern is not None
    assert landmark.ref_box is not None
    return landmark


def _synthetic_screenshot(
    landmark: LandmarkPattern, width: int, height: int
) -> tuple[np.ndarray, tuple[int, int]]:
    screenshot = np.zeros((height, width, 3), dtype=np.uint8)
    anchor = get_anchor_for_frame(landmark.name, landmark.ref_box)
    (x1, y1), (x2, y2) = adapt_box_pixel(
        landmark.ref_box,
        actual_width=width,
        actual_height=height,
        anchor=anchor,
    )
    pattern_height, pattern_width = landmark.pattern.shape[:2]
    paste_x = max(0, min(width - pattern_width, (x1 + x2 - pattern_width) // 2))
    paste_y = max(0, min(height - pattern_height, (y1 + y2 - pattern_height) // 2))
    screenshot[
        paste_y : paste_y + pattern_height,
        paste_x : paste_x + pattern_width,
    ] = landmark.pattern
    expected_center = adapt_box_center(
        landmark.ref_box,
        actual_width=width,
        actual_height=height,
        anchor=anchor,
    )
    return screenshot, expected_center


@pytest.mark.parametrize("name", LANDMARK_NAMES)
def test_positive_match_at_expected_ref_box(name: str) -> None:
    landmark = _landmark(name)
    screenshot, expected_center = _synthetic_screenshot(landmark, 400, 652)

    matched, score, center = landmark.match(screenshot, threshold=0.70)

    assert matched is True
    assert score > 0.70
    assert center == expected_center


@pytest.mark.parametrize("name", LANDMARK_NAMES)
def test_negative_match_rejects_blank_screen(name: str) -> None:
    landmark = _landmark(name)
    blank = np.zeros((652, 400, 3), dtype=np.uint8)

    matched, score, center = landmark.match(blank, threshold=0.70)

    assert matched is False
    assert score < 0.70
    assert center is None


@pytest.mark.parametrize("name", LANDMARK_NAMES)
@pytest.mark.parametrize("width,height", RESOLUTIONS)
def test_resolution_adaptation_with_adapt_box_pixel(
    name: str, width: int, height: int
) -> None:
    landmark = _landmark(name)
    screenshot, expected_center = _synthetic_screenshot(landmark, width, height)

    matched, score, center = landmark.match(screenshot, threshold=0.70)

    assert matched is True
    assert score > 0.70
    assert center == expected_center


def test_missing_pattern_fails_closed() -> None:
    landmark = LandmarkPattern("definitely_missing_landmark", base_dir=str(PATTERN_DIR))
    assert landmark.pattern is None

    matched, score, center = landmark.match(np.zeros((652, 400, 3), dtype=np.uint8))

    assert (matched, score, center) == (False, 0.0, None)
