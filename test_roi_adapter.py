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
    adapt_point_pixel,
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
        """Repository fixture must detect the menu with the CENTER anchor."""
        img_path = os.path.join("new_parterns", "screen_resource_action_menu_01.png")
        self.assertTrue(os.path.exists(img_path), f"Fixture not found: {img_path}")

        from gather_task import GatherFrame
        gf = GatherFrame("resource_action_menu")
        self.assertEqual(gf.anchor, AnchorType.CENTER)

        img = cv2.imread(img_path)
        det, score = gf.detect(img, threshold=0.26)
        self.assertTrue(det, f"Action menu should be detected, got score={score}")
        self.assertLessEqual(score, 0.26)

    def test_offline_action_menu_no_false_positive_on_clean_screen(self):
        """Clean screens must NOT detect resource_action_menu."""
        p = os.path.join("new_parterns", "screen_world_map_ready_01.png")
        self.assertTrue(os.path.exists(p), f"Fixture not found: {p}")
        from gather_task import GatherFrame
        gf = GatherFrame("resource_action_menu")
        img = cv2.imread(p)
        det, score = gf.detect(img, threshold=0.26)
        self.assertFalse(det, f"Clean screen {p} false detected action menu, score={score}")
        self.assertGreater(score, 0.40)

    def test_top_anchor_s10_plus_844_adds_39px_inset_and_preserves_652_822(self):
        """AnchorType.TOP adds +39px on 400x844 (S10+) while keeping 652 and 822 unchanged."""
        box = ((0.9, 0.012269938650306749), (1.0, 0.0705521472392638))
        r_652 = adapt_box_pixel(box, 400, 652, anchor=AnchorType.TOP)
        r_822 = adapt_box_pixel(box, 400, 822, anchor=AnchorType.TOP)
        r_844 = adapt_box_pixel(box, 400, 844, anchor=AnchorType.TOP)

        self.assertEqual(r_652, r_822)
        self.assertEqual(r_844[0][0], r_652[0][0])
        self.assertEqual(r_844[1][0], r_652[1][0])
        self.assertEqual(r_844[0][1], r_652[0][1] + 39)
        self.assertEqual(r_844[1][1], r_652[1][1] + 39)

        c_652 = adapt_box_center(box, 400, 652, anchor=AnchorType.TOP)
        c_844 = adapt_box_center(box, 400, 844, anchor=AnchorType.TOP)
        self.assertEqual(c_844, (c_652[0], c_652[1] + 39))

        self.assertEqual(adapt_point_pixel((20, 30), 400, 652, anchor=AnchorType.TOP), (20, 30))
        self.assertEqual(adapt_point_pixel((20, 30), 400, 822, anchor=AnchorType.TOP), (20, 30))
        self.assertEqual(adapt_point_pixel((20, 30), 400, 844, anchor=AnchorType.TOP), (20, 69))

    def test_get_anchor_for_frame_detail_back_and_mail_dots_top(self):
        """detail_back_button and mail_dots_button aliases must map to AnchorType.TOP."""
        for name in (
            "detail_back_button",
            "frame_detail_back_button",
            "mail_dots_button",
            "frame_mail_dots_button",
        ):
            self.assertEqual(get_anchor_for_frame(name), AnchorType.TOP)

    def test_s10_844_top_inset_detection_real_or_synthetic(self):
        """Verify 400x844 TOP-anchored detection on real S10+ screenshots or synthetic fallback."""
        from army_task import ArmyFrame
        from gather_task import GatherFrame

        army_frame = ArmyFrame("frame_detail_back_button", pattern_dir="patterns/Army")
        army_sc_path = r"C:\Users\chitu\.gemini\antigravity\brain\e25e308b-beee-4cd9-963c-6c2198beaf06\s10_army_post_live.png"
        if os.path.exists(army_sc_path):
            sc1 = cv2.imread(army_sc_path)
            det1, score1 = army_frame.detect(sc1)
            self.assertTrue(det1, f"frame_detail_back_button failed on S10+ 400x844, score={score1}")
        else:
            sc1 = np.zeros((844, 400, 3), dtype=np.uint8)
            box = army_frame.boxes["ref"]
            (x1, y1), (x2, y2) = adapt_box_pixel(box, 400, 844, anchor=AnchorType.TOP)
            ph, pw = army_frame.pattern.shape[:2]
            sc1[y1:y1 + ph, x1:x1 + pw] = army_frame.pattern
            det1, score1 = army_frame.detect(sc1)
            self.assertTrue(det1, f"Synthetic frame_detail_back_button failed, score={score1}")

        dots_frame = GatherFrame("mail_dots_button", pattern_dir="patterns/ReadEmailTask")
        self.assertEqual(dots_frame.anchor, AnchorType.TOP)
        email_sc_path = r"C:\Users\chitu\.gemini\antigravity\brain\e25e308b-beee-4cd9-963c-6c2198beaf06\s10_read_email_post_live.png"
        if os.path.exists(email_sc_path):
            sc2 = cv2.imread(email_sc_path)
            det2, score2 = dots_frame.detect(sc2, threshold=0.28)
            self.assertTrue(det2, f"mail_dots_button failed on S10+ 400x844, score={score2}")
        else:
            sc2 = np.zeros((844, 400, 3), dtype=np.uint8)
            box = dots_frame.boxes["ref"]
            (x1, y1), (x2, y2) = adapt_box_pixel(box, 400, 844, anchor=AnchorType.TOP)
            ph, pw = dots_frame.pattern.shape[:2]
            sc2[y1:y1 + ph, x1:x1 + pw] = dots_frame.pattern
            det2, score2 = dots_frame.detect(sc2, threshold=0.28)
            self.assertTrue(det2, f"Synthetic mail_dots_button failed, score={score2}")


if __name__ == "__main__":
    unittest.main()
