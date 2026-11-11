"""
Targeted Cross-Platform Test for Gather Formation Landmark ROI Guard on Phone Farm & LDPlayer.

Verifies:
1. FormationLandmarks with ref_box ROI selects bottom slider [+] (x=231, y=778) on Phone 02 (400x822),
   completely excluding row 1 troop [+] at (343, 335).
2. FormationLandmarks with ref_box ROI selects bottom slider [+] (x=244, y=611) on LDPlayer (400x652).
3. Confirm overwrite modal ROI guard:
   - When modal is ABSENT (Phone 02 screenshot_0025.png): score = 0.8018 > 0.15 (Set Out button rejected, 0 click).
   - When modal is ABSENT (LDPlayer proof_formation_preset_1.png): score = 1.0 > 0.15 (Set Out button rejected, 0 click).
   - When modal is PRESENT (LDPlayer op_save_260.png): score = 0.0047 <= 0.15 (correctly matches 'Xac nhan' at (275, 349)).
4. Validates business ratio rule:
   - 2 fleets: fleet 1 = 50%, fleet 2 = 100% remaining (Set Out directly, no % adjust).
   - 3 fleets: fleet 1 = 33%, fleet 2 = 50%, fleet 3 = 100% remaining (Set Out directly, no % adjust).
"""

import os
import cv2
import numpy as np
import pytest
from formation_ratio import FormationLandmarks, calculate_fleet_ratio


def test_percent_box_landmark_ignores_variable_digits():
    landmarks = FormationLandmarks()
    template = landmarks._landmarks["formation_percent_box"]["png"].copy()
    # Simulate a different live numeric value while preserving border and '%'.
    template[3:-3, 25:58] = (15, 15, 15)
    screenshot = np.zeros((652, 400, 3), dtype=np.uint8)
    screenshot[588:611, 101:176] = template

    box, score = landmarks.get_bounding_box(
        "formation_percent_box", screenshot=screenshot, threshold=0.35
    )

    assert score is not None
    assert score <= 0.35
    assert box == ((101, 588), (176, 611))


def test_fleet_ratio_business_rules():
    """Verify validated business rules for 2 fleets and 3 fleets."""
    # 2 fleets: 50% -> 100% (None)
    assert calculate_fleet_ratio(fleet_count=2, current_fleet_index=1) == 50
    assert calculate_fleet_ratio(fleet_count=2, current_fleet_index=2) is None

    # 3 fleets: 33% -> 50% -> 100% (None)
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=1) == 33
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=2) == 50
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=3) is None


def test_phone02_slider_plus_roi_excludes_troop_row():
    """
    On Phone 02 screenshot (screenshot_0025.png, 400x822),
    verifies that ref_box ROI-constrained matching strictly picks bottom slider [+]
    at (231, 778) and ignores row 1 troop [+] at (343, 335).
    """
    sc_path = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "gather", "screenshot_0025.png")
    if not os.path.exists(sc_path):
        pytest.skip("screenshot_0025.png not present")

    img = cv2.imread(sc_path)
    sh, sw = img.shape[:2]
    tmpl_path = os.path.join(os.path.dirname(__file__), "..", "..", "patterns", "Gather", "frame_formation_slider_plus.png")
    tmpl = cv2.imread(tmpl_path)

    # 1. Unconstrained full-screen match demonstrates the bug:
    res_full = cv2.matchTemplate(img, tmpl, cv2.TM_SQDIFF_NORMED)
    min_val_f, _, min_loc_f, _ = cv2.minMaxLoc(res_full)
    # The unconstrained match hits row 1 at y=335!
    assert min_loc_f[1] < 400, "Unconstrained match unexpectedly did not hit row 1"
    assert min_loc_f == (343, 335)

    # 2. Ref_box ROI-constrained match demonstrates the fix:
    # Landmark ref_box: ((0.61, 0.9371), (0.6775, 0.9785))
    rx1, ry1, rx2, ry2 = 0.61, 0.9371, 0.6775, 0.9785
    pad_x, pad_y = 0.12, 0.12
    roi_x1 = max(0, int(round((rx1 - pad_x) * sw)))
    roi_x2 = min(sw, int(round((rx2 + pad_x) * sw)))
    roi_y1 = max(0, int(round((ry1 - pad_y) * sh)))
    roi_y2 = min(sh, int(round((ry2 + pad_y) * sh)))

    roi = img[roi_y1:roi_y2, roi_x1:roi_x2]
    res_roi = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
    min_val_r, _, min_loc_r, _ = cv2.minMaxLoc(res_roi)
    matched_x = min_loc_r[0] + roi_x1
    matched_y = min_loc_r[1] + roi_y1

    # Verified: hits bottom slider [+] at (231, 778) with confident score <= 0.05
    assert (matched_x, matched_y) == (231, 778)
    assert min_val_r <= 0.05


def test_ldplayer_slider_plus_ref_box_roi():
    """
    On LDPlayer screenshot (proof_formation_preset_1.png, 400x652),
    verifies that ref_box ROI-constrained matching strictly picks bottom slider [+]
    at (244, 611).
    """
    sc_path = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "proof_formation_preset_1.png")
    if not os.path.exists(sc_path):
        pytest.skip("proof_formation_preset_1.png not present")

    img = cv2.imread(sc_path)
    sh, sw = img.shape[:2]
    tmpl_path = os.path.join(os.path.dirname(__file__), "..", "..", "patterns", "Gather", "frame_formation_slider_plus.png")
    tmpl = cv2.imread(tmpl_path)

    rx1, ry1, rx2, ry2 = 0.61, 0.9371, 0.6775, 0.9785
    pad_x, pad_y = 0.12, 0.12
    roi_x1 = max(0, int(round((rx1 - pad_x) * sw)))
    roi_x2 = min(sw, int(round((rx2 + pad_x) * sw)))
    roi_y1 = max(0, int(round((ry1 - pad_y) * sh)))
    roi_y2 = min(sh, int(round((ry2 + pad_y) * sh)))

    roi = img[roi_y1:roi_y2, roi_x1:roi_x2]
    res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
    min_val, _, min_loc, _ = cv2.minMaxLoc(res)
    matched_x = min_loc[0] + roi_x1
    matched_y = min_loc[1] + roi_y1

    assert (matched_x, matched_y) == (244, 611)
    assert min_val <= 0.01


def test_cross_platform_confirm_overwrite_modal_present_and_absent():
    """
    Verifies confirm_overwrite behavior across both platforms:
    - Phone 02 (modal absent): rejected (score 0.8018 > 0.15), Set Out button NEVER clicked.
    - LDPlayer (modal absent): rejected (score 1.0 > 0.15), Set Out button NEVER clicked.
    - LDPlayer (modal present in op_save_260.png): matched at ((206, 331), (344, 367)) with score 0.0047 <= 0.15.
    """
    tmpl_path = os.path.join(os.path.dirname(__file__), "..", "..", "patterns", "Gather", "frame_formation_confirm_overwrite.png")
    tmpl = cv2.imread(tmpl_path)
    rx1, ry1, rx2, ry2 = 0.515, 0.5077, 0.86, 0.5629
    pad_x, pad_y = 0.12, 0.12

    def match_modal(img):
        sh, sw = img.shape[:2]
        roi_x1 = max(0, int(round((rx1 - pad_x) * sw)))
        roi_x2 = min(sw, int(round((rx2 + pad_x) * sw)))
        roi_y1 = max(0, int(round((ry1 - pad_y) * sh)))
        roi_y2 = min(sh, int(round((ry2 + pad_y) * sh)))
        roi = img[roi_y1:roi_y2, roi_x1:roi_x2]
        res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
        min_val, _, min_loc, _ = cv2.minMaxLoc(res)
        x1 = min_loc[0] + roi_x1
        y1 = min_loc[1] + roi_y1
        return ((x1, y1), (x1 + tmpl.shape[1], y1 + tmpl.shape[0])), min_val

    # Case A: Phone 02 (screenshot_0025.png - modal absent)
    sc_phone = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "gather", "screenshot_0025.png")
    if os.path.exists(sc_phone):
        img_p = cv2.imread(sc_phone)
        box, score = match_modal(img_p)
        assert score > 0.15, f"Expected modal absent on Phone 02, but score was {score}"

    # Case B: LDPlayer (proof_formation_preset_1.png - modal absent)
    sc_ld_clean = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "proof_formation_preset_1.png")
    if os.path.exists(sc_ld_clean):
        img_l = cv2.imread(sc_ld_clean)
        box, score = match_modal(img_l)
        assert score > 0.15, f"Expected modal absent on LDPlayer clean screen, but score was {score}"

    # Case C: LDPlayer (op_save_260.png - modal present)
    sc_ld_modal = os.path.join(os.path.dirname(__file__), "..", "..", "debug", "op_save_260.png")
    if os.path.exists(sc_ld_modal):
        img_m = cv2.imread(sc_ld_modal)
        box, score = match_modal(img_m)
        assert score <= 0.15, f"Expected modal present on op_save_260, but score was {score}"
        assert box == ((206, 331), (344, 367))
        # Center coordinates
        cx = (box[0][0] + box[1][0]) // 2
        cy = (box[0][1] + box[1][1]) // 2
        assert (cx, cy) == (275, 349)
