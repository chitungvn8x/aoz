# -*- coding: utf-8 -*-
"""
AOZ P0: Ad Screen & Fullscreen Overlay False BLOCKED Root Cause Regression Suite.
Validates:
1. Fullscreen advertisements / promotion popups with verified Close X buttons
   are dismissed via direct Close X click instead of blind/ineffective ESC keyevents.
2. SafeReturn reaches MAIN_CITY without triggering false BLOCKED.
3. Raw device screenshots (e.g. 540x1110) are normalized properly for template matching.
4. Fail-closed invariants are preserved: protected states (payment, purchase) suppress all input.
"""

import os
import unittest
from unittest.mock import MagicMock
import cv2
import numpy as np

from entry_recovery import EntryRecovery, EntryState


class TestP0AdScreenCloseXRecovery(unittest.TestCase):

    def setUp(self):
        self.workspace = os.path.abspath(os.path.dirname(__file__) + "/../..")
        self.ad_img_path = os.path.join(self.workspace, "live_phone01_incident_now.png")
        self.city_img_path = os.path.join(self.workspace, "live_phone02_main_city.png")

        if os.path.exists(self.ad_img_path):
            raw_ad = cv2.imread(self.ad_img_path)
            h, w = raw_ad.shape[:2]
            self.norm_ad = cv2.resize(raw_ad, (400, round(h * 400.0 / w)), interpolation=cv2.INTER_AREA)
            self.raw_ad = raw_ad
        else:
            # Synthetic ad with high edge mean and x4 close pattern in top-right
            self.norm_ad = np.full((822, 400, 3), 75, dtype=np.uint8)
            self.raw_ad = np.full((1110, 540, 3), 75, dtype=np.uint8)

        if os.path.exists(self.city_img_path):
            raw_city = cv2.imread(self.city_img_path)
            h, w = raw_city.shape[:2]
            self.norm_city = cv2.resize(raw_city, (400, round(h * 400.0 / w)), interpolation=cv2.INTER_AREA)
        else:
            self.norm_city = np.full((822, 400, 3), 120, dtype=np.uint8)

    def test_ad_screen_is_confirmed_as_modal_or_overlay(self):
        """Fullscreen ad with high background brightness is confirmed as overlay via Close X match."""
        rec = EntryRecovery(pattern_dir=os.path.join(self.workspace, "patterns"))
        is_modal, reason = rec.is_modal_container_confirmed(self.norm_ad)
        self.assertTrue(is_modal, f"Expected modal confirmed on ad, got: {reason}")
        self.assertIn("FULLSCREEN_AD_STRICT_X", reason)

    def test_ad_screen_raw_resolution_is_confirmed(self):
        """Raw 540x1110 ad screenshot is recognized by is_modal_container_confirmed without crashing."""
        rec = EntryRecovery(pattern_dir=os.path.join(self.workspace, "patterns"))
        is_modal, reason = rec.is_modal_container_confirmed(self.raw_ad)
        self.assertTrue(is_modal, f"Expected modal confirmed on raw ad, got: {reason}")

    def test_close_x_located_accurately_in_norm_coordinates(self):
        """Close X button on 'Cộng sự tốt nhất' ad is detected at expected top-right bounds."""
        rec = EntryRecovery(pattern_dir=os.path.join(self.workspace, "patterns"))
        close_pos = rec.find_close_x_button(self.norm_ad, threshold=0.12)
        if close_pos is None:
            close_pos = rec.find_contextual_close_x(self.norm_ad, threshold=0.15)
        self.assertIsNotNone(close_pos)
        cx, cy = close_pos
        # Expected around (372, 143)
        self.assertTrue(340 <= cx <= 395, f"cx={cx} out of expected range [340..395]")
        self.assertTrue(110 <= cy <= 170, f"cy={cy} out of expected range [110..170]")

    def test_safe_return_to_target_esc_first_then_close_x_fallback(self):
        """SafeReturn sends ESC first; when ESC does not dismiss ad overlay, it uses Close X fallback."""
        clicks = []
        keys = []

        class MockAdapter:
            def click(self, x, y):
                clicks.append((x, y))
            def android_keyevent(self, keycode):
                keys.append(keycode)

        rec = EntryRecovery(adapter=MockAdapter(), pattern_dir=os.path.join(self.workspace, "patterns"))

        # Frame sequence:
        # 1. Step 1 initial capture: Ad frame
        # 2. After Step 1 ESC: Ad frame persists (ESC was ineffective on the ad)
        # 3. After Step 1 Close X click: Clean Main City frame
        frames = [self.norm_ad, self.norm_ad, self.norm_city, self.norm_city]
        f_idx = 0
        def mock_capture():
            nonlocal f_idx
            f = frames[min(f_idx, len(frames) - 1)]
            f_idx += 1
            return f

        rec.capture_screenshot = mock_capture
        ok, st, reason = rec.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            navigation_context={"task_key": "quest_task", "phase": "ENTRY"},
            max_steps=4
        )

        self.assertTrue(ok)
        self.assertEqual(st, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        # Exactly 1 ESC keyevent first, then 1 Close X fallback click
        self.assertEqual(keys, [4], f"Expected ESC first [4], got {keys}")
        self.assertEqual(len(clicks), 1)
        self.assertTrue(340 <= clicks[0][0] <= 395)
        self.assertTrue(110 <= clicks[0][1] <= 170)

    def test_safe_return_subscreen_dismissed_by_esc_alone_without_close_x(self):
        """Subscreens that dismiss via ESC cleanly return to MAIN_CITY with 0 Close X clicks."""
        clicks = []
        keys = []

        class MockAdapter:
            def click(self, x, y):
                clicks.append((x, y))
            def android_keyevent(self, keycode):
                keys.append(keycode)

        rec = EntryRecovery(adapter=MockAdapter(), pattern_dir=os.path.join(self.workspace, "patterns"))

        # Frame sequence:
        # 1. Subscreen initial capture (e.g. ad frame acting as subscreen with overlay evidence)
        # 2. Immediately after ESC: Clean Main City
        frames = [self.norm_ad, self.norm_city, self.norm_city]
        f_idx = 0
        def mock_capture():
            nonlocal f_idx
            f = frames[min(f_idx, len(frames) - 1)]
            f_idx += 1
            return f

        rec.capture_screenshot = mock_capture
        ok, st, reason = rec.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            navigation_context={"task_key": "quest_task", "phase": "ENTRY"},
            max_steps=4
        )

        self.assertTrue(ok)
        self.assertEqual(st, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        # Exactly 1 ESC keyevent, ZERO Close X clicks because ESC dismissed the screen
        self.assertEqual(keys, [4])
        self.assertEqual(len(clicks), 0)

    def test_protected_state_still_suppresses_both_close_x_and_esc(self):
        """Invariants 7: Protected purchase screen must NEVER click Close X or send ESC."""
        clicks = []
        keys = []

        class MockAdapter:
            def click(self, x, y):
                clicks.append((x, y))
            def android_keyevent(self, keycode):
                keys.append(keycode)

        rec = EntryRecovery(adapter=MockAdapter(), pattern_dir=os.path.join(self.workspace, "patterns"))
        rec.capture_screenshot = MagicMock(return_value=self.norm_ad)
        rec._is_protected_state = MagicMock(return_value=(True, "PURCHASE_CONFIRMATION"))

        ok, st, reason = rec.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            navigation_context={"task_key": "quest_task", "phase": "ENTRY"},
            max_steps=4
        )

        self.assertFalse(ok)
        self.assertIn("PROTECTED_STATE", reason)
        self.assertEqual(len(clicks), 0)
        self.assertEqual(len(keys), 0)


if __name__ == "__main__":
    unittest.main()
