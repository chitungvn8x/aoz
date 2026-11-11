# -*- coding: utf-8 -*-
"""
AOZ P0: Incident A - Player Info Screen False BLOCKED Regression Test.
Verifies that:
1. Player Info screen is NOT falsely misclassified as LOADING_OR_SPLASH.
2. Sub-page back arrow / safe return cleanly navigates to MAIN_CITY.
3. SafeReturn does NOT abort or mark profile BLOCKED.
"""

import os
import unittest
import cv2
import numpy as np

from entry_recovery import EntryRecovery, EntryState


class TestP0PlayerInfoRecovery(unittest.TestCase):

    def setUp(self):
        self.workspace = os.path.abspath(os.path.dirname(__file__) + "/../..")
        self.player_info_path = os.path.join(
            self.workspace, "live_acceptance", "TC32", "two_phone_run_all_forensic", "phone01_initial_screen.png"
        )
        self.city_img_path = os.path.join(self.workspace, "live_phone02_main_city.png")

        if os.path.exists(self.player_info_path):
            raw_info = cv2.imread(self.player_info_path)
            h, w = raw_info.shape[:2]
            self.norm_info = cv2.resize(raw_info, (400, round(h * 400.0 / w)), interpolation=cv2.INTER_AREA)
        else:
            self.norm_info = np.full((822, 400, 3), 50, dtype=np.uint8)

        if os.path.exists(self.city_img_path):
            raw_city = cv2.imread(self.city_img_path)
            h, w = raw_city.shape[:2]
            self.norm_city = cv2.resize(raw_city, (400, round(h * 400.0 / w)), interpolation=cv2.INTER_AREA)
        else:
            self.norm_city = np.full((822, 400, 3), 120, dtype=np.uint8)

    def test_player_info_not_detected_as_loading_or_splash(self):
        """Player info screen with Thuoc tinh green book ribbon must NOT be detected as LOADING_OR_SPLASH."""
        rec = EntryRecovery(pattern_dir=os.path.join(self.workspace, "patterns"))
        is_loading = rec.is_loading_or_splash(self.norm_info)
        self.assertFalse(is_loading, "Player info screen was falsely detected as LOADING_OR_SPLASH!")

    def test_player_info_safe_return_reaches_main_city(self):
        """SafeReturn from Player Info screen cleanly returns to MAIN_CITY without false BLOCKED."""
        clicks = []
        keys = []

        class MockAdapter:
            def click(self, x, y):
                clicks.append((x, y))
            def android_keyevent(self, keycode):
                keys.append(keycode)

        rec = EntryRecovery(adapter=MockAdapter(), pattern_dir=os.path.join(self.workspace, "patterns"))

        # Frame sequence:
        # Step 1: Player Info screen -> after back arrow click / ESC -> MAIN_CITY
        frames = [self.norm_info, self.norm_city, self.norm_city]
        f_idx = 0
        def mock_capture():
            nonlocal f_idx
            f = frames[min(f_idx, len(frames) - 1)]
            f_idx += 1
            return f

        rec.capture_screenshot = mock_capture

        ok, st, reason = rec.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            navigation_context={"task_key": "officer_recruit_task", "phase": "ENTRY"},
            max_steps=4
        )

        self.assertTrue(ok, f"Expected safe return to succeed, got {reason}")
        self.assertEqual(st, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        # Assert at least one navigation action was taken (back arrow click or ESC key)
        self.assertTrue(len(clicks) > 0 or len(keys) > 0, "No navigation action was taken!")


if __name__ == "__main__":
    unittest.main()
