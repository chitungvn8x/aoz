"""
test_roi_adapter.py - Unit test suite for ROI Adapter & AnchorType.CENTER
"""
import unittest
import os
import cv2
import numpy as np

from roi_adapter import (
    AnchorType,
    get_anchor_for_box,
    get_anchor_for_frame,
    adapt_box_pixel,
    adapt_box_center,
    FRAME_ANCHOR_MAP,
)


class TestRoiAdapter(unittest.TestCase):
    """Test suite verifying ROI adaptation formulas and AnchorType.CENTER."""

    def test_center_anchor_baseline_identity(self):
        """When actual_height == baseline_height (652), CENTER anchor must return exact baseline coords."""
        box = ((0.615, 0.4294), (0.765, 0.4678))
        (x1, y1), (x2, y2) = adapt_box_pixel(box, actual_width=400, actual_height=652, anchor=AnchorType.CENTER)
        
        expected_x1 = int(0.615 * 400)
        expected_x2 = int(0.765 * 400)
        expected_y1 = int(0.4294 * 652)
        expected_y2 = int(0.4678 * 652)

        self.assertEqual(x1, expected_x1)
        self.assertEqual(x2, expected_x2)
        self.assertEqual(y1, expected_y1)
        self.assertEqual(y2, expected_y2)

    def test_center_anchor_formula_note10(self):
        """On Note10+ (822px), CENTER anchor shifts by (822/2 - 652/2) = +85px, preserving box height and X."""
        box = ((0.615, 0.4294), (0.765, 0.4678))
        (x1_652, y1_652), (x2_652, y2_652) = adapt_box_pixel(box, 400, 652, anchor=AnchorType.CENTER)
        (x1_822, y1_822), (x2_822, y2_822) = adapt_box_pixel(box, 400, 822, anchor=AnchorType.CENTER)

        # X must be identical
        self.assertEqual(x1_652, x1_822)
        self.assertEqual(x2_652, x2_822)

        # Box height must be preserved
        height_652 = y2_652 - y1_652
        height_822 = y2_822 - y1_822
        self.assertEqual(height_652, height_822)

        # Shift must be exactly (822/2 - 652/2) = 411 - 326 = 85
        center_offset = (822 / 2.0) - (652 / 2.0)
        self.assertEqual(y1_822 - y1_652, int(center_offset))
        self.assertEqual(y2_822 - y2_652, int(center_offset))

    def test_get_anchor_for_frame_registry(self):
        """Verified frames must resolve to their explicit assigned anchor."""
        self.assertEqual(get_anchor_for_frame("resource_action_menu"), AnchorType.CENTER)
        self.assertEqual(get_anchor_for_frame("monster_action_menu"), AnchorType.CENTER)
        self.assertEqual(get_anchor_for_frame("world_map_castle"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("world_map_ready"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("mail_dots_button"), AnchorType.TOP)
        self.assertEqual(get_anchor_for_frame("slot_logistics_center"), AnchorType.CENTER)
        self.assertEqual(get_anchor_for_frame("header_hospital_recovery"), AnchorType.TOP)
        self.assertEqual(get_anchor_for_frame("btn_hospital_recover_green"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("slot_officer_recruit_center"), AnchorType.CENTER)
        self.assertEqual(get_anchor_for_frame("header_officer_recruit"), AnchorType.TOP)
        self.assertEqual(get_anchor_for_frame("btn_officer_recruit_free"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("btn_officer_recruit_10_normal"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("badge_officer_recruit_normal_order"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("btn_officer_recruit_10_elite"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("badge_officer_recruit_elite_order"), AnchorType.BOTTOM)
        self.assertEqual(get_anchor_for_frame("btn_congrats_confirm_green"), AnchorType.CENTER)
        self.assertEqual(get_anchor_for_frame("badge_alliance_help"), AnchorType.BOTTOM)

    def test_adapt_box_center_center_anchor(self):
        """adapt_box_center must match the center of adapt_box_pixel."""
        box = ((0.615, 0.4294), (0.765, 0.4678))
        (x1, y1), (x2, y2) = adapt_box_pixel(box, 400, 822, anchor=AnchorType.CENTER)
        cx, cy = adapt_box_center(box, 400, 822, anchor=AnchorType.CENTER)

        self.assertEqual(cx, (x1 + x2) // 2)
        self.assertEqual(cy, (y1 + y2) // 2)

    def test_offline_action_menu_detection(self):
        """e2e_final.png must detect resource_action_menu when CENTER anchor is applied."""
        img_path = r"C:\Users\chitu\.gemini\antigravity\brain\0af31068-35cc-47c9-8e62-8253c627cc94\e2e_final.png"
        if not os.path.exists(img_path):
            self.skipTest("e2e_final.png not found")

        from gather_task import GatherFrame
        gf = GatherFrame("resource_action_menu")
        self.assertEqual(gf.anchor, AnchorType.CENTER)

        img = cv2.imread(img_path)
        det, score = gf.detect(img, threshold=0.26)
        self.assertTrue(det, f"Action menu should be detected, got score={score}")
        self.assertLessEqual(score, 0.26)

    def test_offline_action_menu_no_false_positive_on_clean_screen(self):
        """Clean screens must NOT detect resource_action_menu."""
        for p in [
            r"C:\Users\chitu\.gemini\antigravity\brain\0af31068-35cc-47c9-8e62-8253c627cc94\after_back.png",
            r"C:\Users\chitu\.gemini\antigravity\brain\0af31068-35cc-47c9-8e62-8253c627cc94\quest_before.png",
        ]:
            if os.path.exists(p):
                from gather_task import GatherFrame
                gf = GatherFrame("resource_action_menu")
                img = cv2.imread(p)
                det, score = gf.detect(img, threshold=0.26)
                self.assertFalse(det, f"Clean screen {p} false detected action menu, score={score}")
                self.assertGreater(score, 0.40)


if __name__ == "__main__":
    unittest.main()
