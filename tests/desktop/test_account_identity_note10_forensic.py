from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from roi_adapter import adapt_box_center, adapt_box_pixel, get_anchor_for_frame
from switch_account_task import LandmarkPattern

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PATTERN_DIR = PROJECT_ROOT / "patterns" / "Switch_account"
MANIFEST_PATH = PROJECT_ROOT / "AOZ_RUNTIME_ASSET_MANIFEST.json"


def test_note10_live_screen_landmark_match():
    """Verify btn_open_player_info matches live Note10+ screen with high confidence (>= 0.85)."""
    candidate_paths = [
        PROJECT_ROOT / "live_forensic_screen.png",
        Path(r"C:\Users\chitu\.gemini\antigravity\brain\e25e308b-beee-4cd9-963c-6c2198beaf06\live_forensic_screen.png"),
    ]
    forensic_screen_path = next((p for p in candidate_paths if p.exists()), None)
    if forensic_screen_path is None:
        pytest.skip("live_forensic_screen.png not present in candidate paths")

    raw_screen = cv2.imread(str(forensic_screen_path))
    assert raw_screen is not None
    h, w = raw_screen.shape[:2]
    norm_screen = cv2.resize(raw_screen, (400, round(h * 400.0 / w)), interpolation=cv2.INTER_AREA)

    lp = LandmarkPattern("btn_open_player_info", str(PATTERN_DIR))
    assert lp.is_loaded() is True

    matched, score, coords = lp.match(norm_screen, threshold=0.50)
    assert matched is True
    assert score >= 0.85
    assert coords == (369, 793)


def test_note10_negative_rejection():
    """Verify negative match rejection on blank, noise, and non-target areas."""
    lp = LandmarkPattern("btn_open_player_info", str(PATTERN_DIR))
    assert lp.is_loaded() is True

    blank = np.zeros((822, 400, 3), dtype=np.uint8)
    matched, score, coords = lp.match(blank, threshold=0.50)
    assert matched is False
    assert score == 0.0
    assert coords is None

    noise = np.random.RandomState(42).randint(0, 256, (822, 400, 3), dtype=np.uint8)
    matched, score, coords = lp.match(noise, threshold=0.50)
    assert matched is False
    assert score < 0.20
    assert coords is None


@pytest.mark.parametrize("width,height", [(400, 652), (540, 1110), (1080, 2220)])
def test_note10_synthetic_resolution_adaptation(width: int, height: int):
    """Verify pattern adaptation across varying device resolutions."""
    lp = LandmarkPattern("btn_open_player_info", str(PATTERN_DIR))
    assert lp.is_loaded() is True

    screenshot = np.zeros((height, width, 3), dtype=np.uint8)
    anchor = get_anchor_for_frame(lp.name, lp.ref_box)
    (x1, y1), (x2, y2) = adapt_box_pixel(lp.ref_box, actual_width=width, actual_height=height, anchor=anchor)
    pattern_height, pattern_width = lp.pattern.shape[:2]
    paste_x = max(0, min(width - pattern_width, (x1 + x2 - pattern_width) // 2))
    paste_y = max(0, min(height - pattern_height, (y1 + y2 - pattern_height) // 2))
    screenshot[paste_y : paste_y + pattern_height, paste_x : paste_x + pattern_width] = lp.pattern

    expected_center = adapt_box_center(lp.ref_box, actual_width=width, actual_height=height, anchor=anchor)
    matched, score, center = lp.match(screenshot, threshold=0.70)
    assert matched is True
    assert score > 0.95
    assert center == expected_center


def test_manifest_entry_matches_actual_asset():
    """Verify AOZ_RUNTIME_ASSET_MANIFEST.json has matching sha256 and size_bytes for btn_open_player_info.png."""
    assert MANIFEST_PATH.exists()
    with MANIFEST_PATH.open("r", encoding="utf-8") as f:
        manifest = json.load(f)

    target_entry = next(
        (a for a in manifest["assets"] if a["path"] == "patterns/Switch_account/btn_open_player_info.png"),
        None,
    )
    assert target_entry is not None

    asset_file = PROJECT_ROOT / target_entry["path"]
    assert asset_file.exists()

    actual_size = asset_file.stat().st_size
    assert actual_size == target_entry["size_bytes"]

    with asset_file.open("rb") as f:
        actual_sha = hashlib.sha256(f.read()).hexdigest()
    assert actual_sha == target_entry["sha256"]
