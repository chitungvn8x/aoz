"""
test_entry_recovery.py - Unit test suite for EntryRecovery and Ads Dismissal.
"""

import glob
import os
import unittest
from unittest.mock import MagicMock

import cv2
import numpy as np

from entry_recovery import EntryRecovery, EntryState, ensure_entry_state


class MockAdapter:
    """Mock emulator adapter tracking clicks, keyevents, and input calls."""

    def __init__(self):
        self.clicks = []
        self.keyevents = []
        self.keys = []

    def click(self, x: int, y: int):
        self.clicks.append((x, y))

    def android_keyevent(self, keycode: int):
        self.keyevents.append(keycode)

    def send_key(self, key: str):
        self.keys.append(key)


class TestEntryRecovery(unittest.TestCase):
    """Test suite verifying EntryRecovery behavior."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,  # no-op sleep for instant tests
        )

    def test_detect_state_none_screenshot(self):
        """None screenshot returns UNKNOWN."""
        state, score = self.recovery.detect_state(None)
        self.assertEqual(state, EntryState.UNKNOWN)
        self.assertEqual(score, 1.0)

    def test_detect_state_world_map_ready(self):
        """Both radar and castle detected -> WORLD_MAP_READY."""
        mock_radar = MagicMock()
        mock_radar.detect.return_value = (True, 0.02)
        mock_castle = MagicMock()
        mock_castle.detect.return_value = (True, 0.03)

        self.recovery.frames["world_map_ready"] = mock_radar
        self.recovery.frames["world_map_castle"] = mock_castle

        dummy_img = np.zeros((652, 400, 3), dtype=np.uint8)
        state, score = self.recovery.detect_state(dummy_img)

        self.assertEqual(state, EntryState.WORLD_MAP_READY)
        self.assertAlmostEqual(score, 0.02)

    def test_detect_state_world_map_panned_castle_missing(self):
        """Radar detected but castle missing -> WORLD_MAP_READY (camera panned away from castle)."""
        mock_radar = MagicMock()
        mock_radar.detect.return_value = (True, 0.04)
        mock_castle = MagicMock()
        mock_castle.detect.return_value = (False, 0.50)

        self.recovery.frames["world_map_ready"] = mock_radar
        self.recovery.frames["world_map_castle"] = mock_castle

        dummy_img = np.zeros((652, 400, 3), dtype=np.uint8)
        state, score = self.recovery.detect_state(dummy_img)

        self.assertEqual(state, EntryState.WORLD_MAP_READY)

    def test_detect_state_main_city_via_menu(self):
        """Radar missing, but main_city_map_menu detected -> MAIN_CITY."""
        mock_radar = MagicMock()
        mock_radar.detect.return_value = (False, 0.50)
        mock_menu = MagicMock()
        mock_menu.detect.return_value = (True, 0.05)

        self.recovery.frames["world_map_ready"] = mock_radar
        self.recovery.frames["main_city_map_menu"] = mock_menu

        dummy_img = np.zeros((652, 400, 3), dtype=np.uint8)
        state, score = self.recovery.detect_state(dummy_img)

        self.assertEqual(state, EntryState.MAIN_CITY)

    def test_detect_state_unknown(self):
        """Neither radar nor city menu detected -> UNKNOWN."""
        mock_radar = MagicMock()
        mock_radar.detect.return_value = (False, 0.50)
        mock_menu = MagicMock()
        mock_menu.detect.return_value = (False, 0.50)

        self.recovery.frames["world_map_ready"] = mock_radar
        self.recovery.frames["main_city_map_menu"] = mock_menu

        dummy_img = np.zeros((652, 400, 3), dtype=np.uint8)
        state, score = self.recovery.detect_state(dummy_img)

        self.assertEqual(state, EntryState.UNKNOWN)

    def test_find_close_x_on_real_ads_banners(self):
        """Verify that all real ads banner samples match Close X within top-right ROI."""
        ads_files = sorted(glob.glob("new_parterns/ads_*.png"))
        if not ads_files:
            self.skipTest("No ads banner patterns found in new_parterns/")

        for ads_path in ads_files:
            img = cv2.imread(ads_path)
            self.assertIsNotNone(img, f"Failed to load {ads_path}")
            center = self.recovery.find_close_x_button(img, threshold=0.06)
            self.assertIsNotNone(center, f"Failed to detect close X on {ads_path}")

            cx, cy = center
            # X button must be in top-right modal region: x in [320, 375], y in [95, 175]
            self.assertTrue(320 <= cx <= 375, f"{ads_path}: cx {cx} out of expected [320, 375]")
            self.assertTrue(95 <= cy <= 175, f"{ads_path}: cy {cy} out of expected [95, 175]")

    def test_ensure_entry_already_at_world_map(self):
        """If already at WORLD_MAP_READY, returns True immediately with 0 clicks and 0 ESCs."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.WORLD_MAP_READY, 0.01))
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY)

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(len(self.adapter.clicks), 0)
        self.assertEqual(len(self.adapter.keyevents), 0)

    def test_ensure_entry_toggle_from_main_city(self):
        """If starting at MAIN_CITY and target is WORLD_MAP_READY, clicks (45, 620) and toggles."""
        states = [
            EntryState.MAIN_CITY,        # initial check
            EntryState.WORLD_MAP_READY,  # after click toggle
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY)

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertIn((45, 620), self.adapter.clicks)
        self.assertEqual(len(self.adapter.keyevents), 0)  # No ESC needed

    def test_capture_screenshot_supports_capture_game_area(self):
        """Verify capture_screenshot works when adapter only provides capture_game_area."""
        dummy_adapter = MagicMock()
        dummy_img = np.zeros((652, 400, 3), dtype=np.uint8)
        dummy_adapter.capture_game_area.return_value = dummy_img

        rec = EntryRecovery(adapter=dummy_adapter, pattern_dir="patterns", sleep_fn=lambda _: None)
        sc = rec.capture_screenshot()
        self.assertIsNotNone(sc)
        dummy_adapter.capture_game_area.assert_called_once()

    def test_ensure_entry_from_unknown_via_esc_when_allowed(self):
        """If starting at UNKNOWN and allow_esc=True, sends ESC once, reaches WORLD_MAP_READY."""
        states = [
            EntryState.UNKNOWN,          # initial check
            EntryState.WORLD_MAP_READY,  # after 1 ESC
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, allow_esc=True)

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(self.adapter.keyevents, [4])  # exactly 1 ESC
        self.assertEqual(len(self.adapter.clicks), 0)

    def test_ensure_entry_from_ads_via_close_x_no_esc(self):
        """If ads banner present, clicks Close X immediately without sending ESC."""
        states = [
            EntryState.UNKNOWN,          # initial check
            EntryState.WORLD_MAP_READY,  # after Close X clicked
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(side_effect=[(352, 112), None, None, None])

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, allow_esc=False)

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(len(self.adapter.keyevents), 0)  # 0 ESC sent!
        self.assertIn((352, 112), self.adapter.clicks)  # clicked Close X

    def test_ensure_entry_fail_closed_bounded(self):
        """If screen stays UNKNOWN after max_attempts, stops safely and returns False without ESC."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(return_value=None)

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=3, allow_esc=False)

        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(len(self.adapter.keyevents), 0)  # No blind ESC sent at Entry

    def test_dismiss_all_popups_already_clean(self):
        """If already at MAIN_CITY or WORLD_MAP_READY, returns immediately with 0 clicks and 0 ESCs."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.MAIN_CITY, 0.02))
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=3)
        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.MAIN_CITY)
        self.assertEqual(len(self.adapter.clicks), 0)
        self.assertEqual(len(self.adapter.keyevents), 0)

    def test_dismiss_all_popups_via_close_x(self):
        """If Close X detected on ads popup, clicks Close X button and stops once clean."""
        states = [
            EntryState.UNKNOWN,
            EntryState.MAIN_CITY,
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(side_effect=[(352, 112), None, None, None])

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=3)
        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.MAIN_CITY)
        self.assertEqual(self.adapter.clicks, [(352, 112)])
        self.assertEqual(len(self.adapter.keyevents), 0)

    def test_dismiss_all_popups_never_sends_esc(self):
        """dismiss_all_popups never sends ESC even if screen is UNKNOWN, protecting against exit dialog."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(return_value=None)

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=3)
        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(len(self.adapter.keyevents), 0)  # NEVER send ESC

    def test_dismiss_all_popups_real_ads_samples(self):
        """Verify dismiss_all_popups clicks close X on actual ads banner images."""
        ads_files = sorted(glob.glob("new_parterns/ads_*.png"))
        if not ads_files:
            self.skipTest("No ads banner patterns found in new_parterns/")

        for ads_path in ads_files:
            img = cv2.imread(ads_path)
            self.assertIsNotNone(img, f"Failed to load {ads_path}")

            mock_adapter = MockAdapter()
            rec = EntryRecovery(adapter=mock_adapter, pattern_dir="patterns", sleep_fn=lambda _: None)

            # Attempt 0: return ads screenshot and UNKNOWN state
            # Attempt 1: return clean screenshot and MAIN_CITY state
            rec.capture_screenshot = MagicMock(side_effect=[img, np.zeros((652, 400, 3)), np.zeros((652, 400, 3))])
            rec.detect_state = MagicMock(side_effect=[
                (EntryState.UNKNOWN, 1.0),
                (EntryState.MAIN_CITY, 0.02),
                (EntryState.MAIN_CITY, 0.02),
            ])

            success, state = rec.dismiss_all_popups(max_attempts=3)
            self.assertTrue(success, f"Failed on {ads_path}")
            self.assertEqual(state, EntryState.MAIN_CITY)
            self.assertEqual(len(mock_adapter.clicks), 1, f"Expected 1 click on {ads_path}")
            cx, cy = mock_adapter.clicks[0]
            self.assertTrue(320 <= cx <= 375, f"{ads_path}: cx {cx} out of bounds")
            self.assertTrue(95 <= cy <= 175, f"{ads_path}: cy {cy} out of bounds")
            self.assertEqual(len(mock_adapter.keyevents), 0, f"Expected 0 ESC on {ads_path}")

    def test_dismiss_all_popups_fail_closed_bounded(self):
        """If screen remains UNKNOWN after max_attempts, stops without infinite loop."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(return_value=None)

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=3)
        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(len(self.adapter.keyevents), 0)


class TestHandleLoginRewardAllowEsc(unittest.TestCase):
    """D3 regression: allow_esc=False must suppress ALL ESC emission in handle_login_reward_or_modal."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,
        )
        # Deterministic pattern set: only the sub-page back arrow can match,
        # so the back-arrow branch is the only branch that can fire.
        self.back_pat = np.full((8, 8, 3), 255, dtype=np.uint8)
        self.recovery.reward_patterns = {"top_left_back_arrow.png": self.back_pat}
        # Deterministic sub-page/back-arrow-style screenshot
        self.screenshot = np.zeros((652, 400, 3), dtype=np.uint8)
        self.screenshot[15:23, 15:23] = self.back_pat
        # Neutralize unrelated detections so only branch 4 can trigger
        self.recovery.find_close_x_button = MagicMock(return_value=None)

    def _assert_back_arrow_detected(self, handled):
        """Back-arrow branch must be reached and still return handled=True."""
        self.assertTrue(handled)

    def test_back_arrow_allow_esc_false_sends_zero_esc(self):
        """allow_esc=False -> branch handled, but ZERO keyevents recorded."""
        handled = self.recovery.handle_login_reward_or_modal(self.screenshot, allow_esc=False)

        self._assert_back_arrow_detected(handled)
        self.assertEqual(self.adapter.keyevents, [])
        self.assertEqual(self.adapter.keys, [])

    def test_back_arrow_allow_esc_true_sends_esc(self):
        """allow_esc=True (default) -> ESC keyevent 4 IS sent (gating proven both ways)."""
        handled = self.recovery.handle_login_reward_or_modal(self.screenshot, allow_esc=True)

        self._assert_back_arrow_detected(handled)
        self.assertEqual(self.adapter.keyevents, [4])

    def test_back_arrow_default_allows_esc(self):
        """Backward compatibility: omitted allow_esc defaults to True -> ESC sent."""
        handled = self.recovery.handle_login_reward_or_modal(self.screenshot)

        self._assert_back_arrow_detected(handled)
        self.assertEqual(self.adapter.keyevents, [4])

    def test_ensure_entry_state_allow_esc_false_propagates_no_esc(self):
        """ensure_entry_state(allow_esc=False) propagates -> sub-page branch emits no ESC."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.screenshot)
        self.recovery.detect_state = MagicMock(
            side_effect=[
                (EntryState.UNKNOWN, 1.0),
                (EntryState.WORLD_MAP_READY, 0.01),
            ]
        )

        success, final_state = self.recovery.ensure_entry_state(
            EntryState.WORLD_MAP_READY, allow_esc=False
        )

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(self.adapter.keyevents, [])

    def test_ensure_entry_state_allow_esc_true_propagates_esc(self):
        """ensure_entry_state(allow_esc=True) propagates -> sub-page branch sends ESC."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.screenshot)
        self.recovery.detect_state = MagicMock(
            side_effect=[
                (EntryState.UNKNOWN, 1.0),
                (EntryState.WORLD_MAP_READY, 0.01),
            ]
        )

        success, final_state = self.recovery.ensure_entry_state(
            EntryState.WORLD_MAP_READY, allow_esc=True
        )

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(self.adapter.keyevents, [4])

    def test_dismiss_all_popups_back_arrow_never_sends_esc(self):
        """dismiss_all_popups passes allow_esc=False -> back-arrow branch emits no ESC."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.screenshot)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=2)

        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(self.adapter.keyevents, [])


    def test_find_close_x_suppressed_on_clean_world_map(self):
        """Clean World Map with HUD event icons MUST NOT detect close X (zero false positives)."""
        wm_path = r"C:\Users\chitu\.gemini\antigravity\brain\0af31068-35cc-47c9-8e62-8253c627cc94\after_back.png"
        if os.path.exists(wm_path):
            img = cv2.imread(wm_path)
            pos = self.recovery.find_close_x_button(img)
            self.assertIsNone(pos, f"Expected None on clean World Map, got {pos}")

    def test_find_close_x_suppressed_on_clean_main_city(self):
        """Clean Main City with floating icons MUST NOT detect close X."""
        city_path = r"C:\Users\chitu\.gemini\antigravity\brain\0af31068-35cc-47c9-8e62-8253c627cc94\quest_before.png"
        if os.path.exists(city_path):
            img = cv2.imread(city_path)
            pos = self.recovery.find_close_x_button(img)
            self.assertIsNone(pos, f"Expected None on clean Main City, got {pos}")

    def test_hud_exclusion_zones_enforced(self):
        """Coordinates inside HUD exclusion zones must be rejected."""
        w, h = 400, 822
        # Header
        ex, reason = self.recovery.is_in_hud_exclusion_zone(200, 40, w, h)
        self.assertTrue(ex)
        self.assertEqual(reason, "TOP_HEADER_HUD")

        # Bottom nav bar
        ex, reason = self.recovery.is_in_hud_exclusion_zone(200, 780, w, h)
        self.assertTrue(ex)
        self.assertEqual(reason, "BOTTOM_NAV_BAR")

        # Floating HUD event icons without modal
        ex, reason = self.recovery.is_in_hud_exclusion_zone(350, 150, w, h, modal_confirmed=False)
        self.assertTrue(ex)
        self.assertEqual(reason, "FLOATING_EVENT_HUD_WITHOUT_MODAL")

    def test_no_blind_clicks_on_unknown_non_modal(self):
        """When screen is UNKNOWN and no modal confirmed, zero blind clicks must be issued."""
        dummy_clean_sc = np.full((822, 400, 3), 100, dtype=np.uint8)  # bright, no dim backdrop
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=dummy_clean_sc)

        success, final_state = self.recovery.ensure_entry_state(
            EntryState.WORLD_MAP_READY, max_attempts=2, allow_esc=False
        )
        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(len(self.adapter.clicks), 0, "Blind clicks must be 0!")


if __name__ == "__main__":
    unittest.main()


