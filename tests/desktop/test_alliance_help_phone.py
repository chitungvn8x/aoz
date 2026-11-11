"""Phone-specific Alliance Help badge detection regression tests."""

import cv2
import numpy as np

from alliance_help_task import AllianceHelpConfig, AllianceHelpTask
from roi_adapter import adapt_box_pixel, get_anchor_for_frame


def _pattern() -> np.ndarray:
    """Small, non-uniform BGR fixture shaped like the production badge."""
    pattern = np.zeros((31, 28, 3), dtype=np.uint8)
    pattern[2:27, 3:25] = (35, 170, 235)
    pattern[6:22, 7:21] = (210, 225, 245)
    pattern[11:17, 1:27] = (80, 105, 150)
    pattern[3:8, 11:17] = (245, 245, 245)
    return pattern


def _task(pattern: np.ndarray) -> AllianceHelpTask:
    return AllianceHelpTask(
        config=AllianceHelpConfig(
            custom_badge_pattern=pattern,
            custom_ref_box=AllianceHelpTask.DEFAULT_REF_BOX,
        )
    )


def _badge_origin(height: int) -> tuple[int, int]:
    (x1, y1), _ = adapt_box_pixel(
        AllianceHelpTask.DEFAULT_REF_BOX,
        400,
        height,
        anchor=get_anchor_for_frame("badge_alliance_help"),
    )
    return x1, y1


def test_phone_400x822_detects_scaled_badge_with_marquee_overlap():
    pattern = _pattern()
    screen = np.zeros((822, 400, 3), dtype=np.uint8)
    scaled = cv2.resize(pattern, (31, 34), interpolation=cv2.INTER_CUBIC)
    x, y = _badge_origin(822)
    screen[y : y + 34, x : x + 31] = scaled
    # Reproduce the moving chat marquee contaminating the badge's bottom tip.
    screen[y + 29 : y + 34, x - 8 : x + 39] = (115, 115, 115)

    detected, score, center = _task(pattern)._detect_badge(screen)

    assert detected is True
    assert score <= 0.35
    assert center is not None
    assert abs(center[0] - (x + 15)) <= 2
    assert abs(center[1] - (y + 17)) <= 2


def test_phone_400x822_rejects_non_badge_scene():
    pattern = _pattern()
    rng = np.random.default_rng(20261017)
    screen = rng.integers(0, 70, size=(822, 400, 3), dtype=np.uint8)

    detected, _, center = _task(pattern)._detect_badge(screen)

    assert detected is False
    assert center is None


def test_ldplayer_400x652_keeps_strict_single_scale_threshold():
    pattern = _pattern()
    task = _task(pattern)
    x, y = _badge_origin(652)

    exact = np.zeros((652, 400, 3), dtype=np.uint8)
    exact[y : y + 31, x : x + 28] = pattern
    detected, score, center = task._detect_badge(exact)
    assert detected is True
    assert score <= task.config.match_threshold
    assert center == (x + 14, y + 15)

    # A scaled phone rendering must not gain the phone-only scale/CCOEFF
    # fallback merely because it appears in the LDPlayer ROI.
    scaled_only = np.zeros((652, 400, 3), dtype=np.uint8)
    scaled = cv2.resize(pattern, (31, 34), interpolation=cv2.INTER_CUBIC)
    scaled_only[y : y + 34, x : x + 31] = scaled
    detected, score, center = task._detect_badge(scaled_only)
    assert score > task.config.match_threshold
    assert detected is False
    assert center is None
