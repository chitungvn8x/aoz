"""
test_entry_recovery.py - Unit test suite for EntryRecovery and Ads Dismissal.
"""

import glob
import os
import unittest
from unittest.mock import MagicMock, patch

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

    def test_ensure_entry_from_ads_tries_esc_first(self):
        """If ads banner present, tries ESC first per banner policy."""
        states = [
            EntryState.UNKNOWN,          # initial check
            EntryState.WORLD_MAP_READY,  # after ESC dismisses banner
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(side_effect=[(352, 112), None, None, None])

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, allow_esc=False)

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(len(self.adapter.keyevents), 1)  # 1 ESC sent first
        self.assertEqual(self.adapter.keyevents[0], 4)
        self.assertEqual(len(self.adapter.clicks), 0)

    def test_ensure_entry_from_ads_fallback_to_close_x_if_persists(self):
        """If ads banner persists after ESC, falls back to clicking Close X."""
        states = [
            EntryState.UNKNOWN,          # initial check
            EntryState.UNKNOWN,          # after ESC, banner still persists
            EntryState.WORLD_MAP_READY,  # after Close X clicked
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(side_effect=[(352, 112), (352, 112), None, None])

        success, final_state = self.recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, allow_esc=False)

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.WORLD_MAP_READY)
        self.assertEqual(self.adapter.keyevents, [4])
        self.assertIn((352, 112), self.adapter.clicks)  # clicked Close X fallback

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

    def test_dismiss_all_popups_via_close_x_tries_esc_first(self):
        """If Close X detected on ads popup, tries ESC first and stops once clean."""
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
        self.assertEqual(self.adapter.keyevents, [4])
        self.assertEqual(len(self.adapter.clicks), 0)

    def test_dismiss_all_popups_fallback_to_close_x_if_persists(self):
        """If Close X detected on ads popup persists after ESC, falls back to Close X click."""
        states = [
            EntryState.UNKNOWN,
            EntryState.UNKNOWN,
            EntryState.MAIN_CITY,
        ]
        self.recovery.detect_state = MagicMock(side_effect=[(st, 0.01) for st in states])
        self.recovery.capture_screenshot = MagicMock(return_value=np.zeros((652, 400, 3)))
        self.recovery.find_close_x_button = MagicMock(side_effect=[(352, 112), (352, 112), None, None])

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=3)
        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.MAIN_CITY)
        self.assertEqual(self.adapter.keyevents, [4])
        self.assertEqual(self.adapter.clicks, [(352, 112)])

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
        """Verify dismiss_all_popups tries ESC first on actual ads banner images."""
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
            self.assertEqual(len(mock_adapter.keyevents), 1, f"Expected 1 ESC on {ads_path}")
            self.assertEqual(mock_adapter.keyevents[0], 4)
            self.assertEqual(len(mock_adapter.clicks), 0)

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
    """L2 regression: top_left_back_arrow is permanently removed; sub-page uses 1 bounded ESC."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,
        )
        # Textured non-entry sub-page screenshot (e.g. Mail/Thu screen with edge_mean >= 65)
        rng = np.random.default_rng(42)
        self.subpage_screenshot = rng.integers(90, 220, size=(844, 400, 3), dtype=np.uint8)
        self.recovery.find_close_x_button = MagicMock(return_value=None)
        self.recovery.find_contextual_close_x = MagicMock(return_value=None)

    def test_top_left_back_arrow_is_never_loaded_or_clicked(self):
        """top_left_back_arrow.png must never be loaded into reward_patterns or clicked."""
        self.assertNotIn("top_left_back_arrow.png", self.recovery.reward_patterns)
        handled = self.recovery.handle_login_reward_or_modal(self.subpage_screenshot, allow_esc=True)
        self.assertFalse(handled)
        self.assertEqual(self.adapter.clicks, [])
        self.assertEqual(self.adapter.keyevents, [])

    def test_subpage_recovery_sends_single_bounded_esc_to_main_city(self):
        """Stuck non-entry sub-page sends exactly 1 bounded ESC to recover to MAIN_CITY."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.subpage_screenshot)
        self.recovery.detect_state = MagicMock(
            side_effect=[
                (EntryState.UNKNOWN, 1.0),
                (EntryState.UNKNOWN, 1.0),
                (EntryState.MAIN_CITY, 0.01),
            ]
        )

        success, final_state = self.recovery.ensure_entry_state(
            EntryState.MAIN_CITY, max_attempts=6, allow_esc=False
        )

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.MAIN_CITY)
        self.assertEqual(self.adapter.keyevents, [4])
        self.assertEqual(self.adapter.clicks, [])

    def test_subpage_recovery_never_loops_blind_esc(self):
        """Even if screen stays UNKNOWN for max_attempts=6, at most 1 ESC is sent."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.subpage_screenshot)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        success, final_state = self.recovery.ensure_entry_state(
            EntryState.MAIN_CITY, max_attempts=6, allow_esc=False
        )

        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(self.adapter.keyevents, [4])
        self.assertEqual(self.adapter.clicks, [])

    def test_subpage_recovery_suppressed_when_drawer_open(self):
        """Drawer Retraction Rule: never press ESC if Quick Menu drawer is open."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.subpage_screenshot)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery._is_quick_menu_drawer_open = MagicMock(return_value=True)

        success, final_state = self.recovery.ensure_entry_state(
            EntryState.MAIN_CITY, max_attempts=4, allow_esc=False
        )

        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(self.adapter.keyevents, [])

    def test_dismiss_all_popups_never_clicks_back_arrow_or_sends_esc_on_subpage(self):
        """dismiss_all_popups passes allow_esc=False and never clicks removed back arrow."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.subpage_screenshot)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        success, final_state = self.recovery.dismiss_all_popups(max_attempts=2)

        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(self.adapter.keyevents, [])
        self.assertEqual(self.adapter.clicks, [])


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


class TestPostLoginEntryRecoveryGates(unittest.TestCase):
    """Targeted regression tests for Post-Login EntryRecovery gates (Patches A, B, C, D & Exit Modal)."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,
        )

    def test_patch_a_switch_account_verify_passes_allow_esc_false(self):
        """PATCH A: SwitchAccountTask._verify_logged_in_state() passes allow_esc=False to ensure_entry_state."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        mock_adapter = MagicMock()
        mock_adapter.capture_game_area.return_value = np.full((652, 400, 3), 120, dtype=np.uint8)
        
        task = SwitchAccountTask(adapter=mock_adapter, config=SwitchAccountConfig())
        mock_rec = MagicMock()
        mock_rec.detect_state.return_value = (EntryState.UNKNOWN, 1.0)
        mock_rec.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        task.entry_recovery = mock_rec
        task.btn_login = MagicMock()
        task.btn_login.match.return_value = (False, None, 1.0)

        verified = task._verify_logged_in_state(timeout_s=5.0)
        self.assertTrue(verified)
        mock_rec.ensure_entry_state.assert_called_once_with(
            target_state=EntryState.MAIN_CITY,
            max_attempts=2,
            allow_esc=False,
        )

    def test_patch_b_main_city_behind_modal_or_dim_backdrop_rejected(self):
        """PATCH B: detect_state() rejects MAIN_CITY when a dim backdrop is present."""
        mock_wm = MagicMock()
        mock_wm.detect.return_value = (False, 1.0)
        self.recovery.frames["world_map_ready"] = mock_wm
        self.recovery.frames["world_map_castle"] = mock_wm

        mock_island = MagicMock()
        mock_island.detect.return_value = (True, 0.04)
        self.recovery.frames["main_city_island"] = mock_island

        # Screenshot with dim margins (edge_mean = 30 < 50)
        dim_sc = np.full((652, 400, 3), 100, dtype=np.uint8)
        dim_sc[:, :20] = 30
        dim_sc[:, -20:] = 30

        st, sc = self.recovery.detect_state(dim_sc)
        self.assertEqual(st, EntryState.UNKNOWN, "MAIN_CITY must be rejected when DIM_BACKDROP is present!")

    def test_patch_b_main_city_accepted_when_clean(self):
        """PATCH B: detect_state() accepts MAIN_CITY when no blocking modal is present."""
        mock_wm = MagicMock()
        mock_wm.detect.return_value = (False, 1.0)
        self.recovery.frames["world_map_ready"] = mock_wm
        self.recovery.frames["world_map_castle"] = mock_wm

        mock_island = MagicMock()
        mock_island.detect.return_value = (True, 0.04)
        self.recovery.frames["main_city_island"] = mock_island

        # Clean screenshot (bright margins, edge_mean = 90 >= 50)
        clean_sc = np.full((652, 400, 3), 90, dtype=np.uint8)

        st, sc = self.recovery.detect_state(clean_sc)
        self.assertEqual(st, EntryState.MAIN_CITY)
        self.assertAlmostEqual(sc, 0.04)

    def test_patch_c_unknown_polling_not_early_breaking(self):
        """PATCH C: ensure_entry_state(allow_esc=False) does not break at attempt 0; polls until target reached."""
        # Simulate loading: attempt 0 UNKNOWN, attempt 1 UNKNOWN, attempt 2 MAIN_CITY
        clean_sc = np.full((652, 400, 3), 90, dtype=np.uint8)
        self.recovery.capture_screenshot = MagicMock(return_value=clean_sc)
        self.recovery.detect_state = MagicMock(side_effect=[
            (EntryState.UNKNOWN, 1.0),
            (EntryState.UNKNOWN, 1.0),
            (EntryState.MAIN_CITY, 0.03),
        ])

        ok, final_st = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=6,
            allow_esc=False,
        )
        self.assertTrue(ok)
        self.assertEqual(final_st, EntryState.MAIN_CITY)
        self.assertEqual(self.recovery.detect_state.call_count, 3)
        self.assertEqual(len(self.adapter.keyevents), 0, "No ESC should ever be sent when allow_esc=False")

    def test_patch_d_find_close_x_suppressed_without_modal_context(self):
        """PATCH D: find_close_x_button returns None on clean screen without modal context."""
        clean_sc = np.full((652, 400, 3), 90, dtype=np.uint8)
        pos = self.recovery.find_close_x_button(clean_sc)
        self.assertIsNone(pos, "Close-X must be suppressed without modal context")

    def test_exit_modal_safe_recovery_clicks_khong(self):
        """RECOVERY SAFETY: Exit Game modal detects 'Không' and safely clicks it, never 'Có'."""
        final_p = r"C:\Users\chitu\.gemini\antigravity\brain\7fe6da5d-a69e-4267-9f2d-9a1b98826cb9\scratch\final_screen.png"
        if not os.path.exists(final_p) or os.path.getsize(final_p) == 0:
            self.skipTest("final_screen.png not available in diagnostic scratch")

        img = cv2.imread(final_p)
        if img is None:
            self.skipTest("final_screen.png cannot be decoded")
        is_exit, click_pos = self.recovery.is_exit_game_modal_present(img)
        self.assertTrue(is_exit, "Exit Game modal must be detected on final_screen.png")
        self.assertIsNotNone(click_pos)

        # 'Không' button center is around x in [250, 290], y in [340, 360]
        # 'Có' button is on the left around x in [110, 140]
        cx, cy = click_pos
        self.assertTrue(240 <= cx <= 300, f"Click position {cx} must be on 'Không' button, not 'Có'!")
        self.assertTrue(335 <= cy <= 365, f"Click y {cy} out of expected dialog button row")

        # Test recovery execution
        handled = self.recovery.handle_exit_game_modal(img)
        self.assertTrue(handled)
        self.assertEqual(len(self.adapter.clicks), 1)
        self.assertEqual(self.adapter.clicks[0], (cx, cy))
        self.assertEqual(len(self.adapter.keyevents), 0)

    def test_exit_modal_blocks_main_city_state(self):
        """RECOVERY SAFETY: detect_state returns UNKNOWN when Exit Game modal is present on screen."""
        final_p = r"C:\Users\chitu\.gemini\antigravity\brain\7fe6da5d-a69e-4267-9f2d-9a1b98826cb9\scratch\final_screen.png"
        if not os.path.exists(final_p):
            self.skipTest("final_screen.png not available in diagnostic scratch")

        img = cv2.imread(final_p)
        st, sc = self.recovery.detect_state(img)
        self.assertEqual(st, EntryState.UNKNOWN, "detect_state must return UNKNOWN when Exit Game modal is open")

    def test_event_takeover_banner_detected_and_handled_via_esc(self):
        """EVENT TAKEOVER: is_event_takeover_banner_present returns True and handle_event_takeover_banner sends 1 ESC."""
        diag_p = r"scratch\diag_capture_2.png"
        if not os.path.exists(diag_p):
            self.skipTest("diag_capture_2.png not available")

        img = cv2.imread(diag_p)
        self.assertTrue(self.recovery.is_event_takeover_banner_present(img), "Takeover banner must be detected")
        
        # Test clean main city is NOT detected as takeover banner
        clean_city_p = r"screenshots\Main city.png"
        if os.path.exists(clean_city_p):
            clean_img = cv2.imread(clean_city_p)
            self.assertFalse(self.recovery.is_event_takeover_banner_present(clean_img), "Clean city must not match takeover banner")

        # Test dismissal via single ESC
        sleep_called = []
        self.recovery.sleep_fn = lambda s: sleep_called.append(s)
        handled = self.recovery.handle_event_takeover_banner(img)
        self.assertTrue(handled)
        self.assertEqual(len(self.adapter.keyevents), 1)
        self.assertEqual(self.adapter.keyevents[0], 4)  # Android ESC keycode
        self.assertTrue(any(s >= 2.0 for s in sleep_called), "Must wait >= 2.0s for banner dismiss animation")

    def test_event_takeover_banner_blocks_main_city_state(self):
        """EVENT TAKEOVER: detect_state returns UNKNOWN when event takeover banner is open."""
        diag_p = r"scratch\diag_capture_2.png"
        if not os.path.exists(diag_p):
            self.skipTest("diag_capture_2.png not available")

        img = cv2.imread(diag_p)
        st, _ = self.recovery.detect_state(img)
        self.assertEqual(st, EntryState.UNKNOWN, "detect_state must return UNKNOWN when takeover banner is open")


class TestAccountRegistrationModal(unittest.TestCase):
    """Targeted regression tests for Account Registration modal ('Đăng ký tài khoản' / 'Bỏ qua')."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,
        )

    def test_registration_modal_detected_with_context(self):
        """REGISTRATION MODAL: is_account_registration_modal_present returns True and click center."""
        reg_p = r"scratch\diag_p2_step_plus_2s.png"
        if not os.path.exists(reg_p):
            self.skipTest("diag_p2_step_plus_2s.png not available")

        img = cv2.imread(reg_p)
        is_pres, pos = self.recovery.is_account_registration_modal_present(img)
        self.assertTrue(is_pres, "Registration modal must be detected with context")
        self.assertIsNotNone(pos)
        cx, cy = pos
        # 'Bỏ qua' button is at x around 298, y around 154
        self.assertTrue(280 <= cx <= 320, f"Button center cx={cx} out of expected range")
        self.assertTrue(140 <= cy <= 170, f"Button center cy={cy} out of expected range")

    def test_registration_modal_context_guard_enforced(self):
        """CONTEXT GUARD: Button 'Bỏ qua' MUST NOT be matched if modal context is missing."""
        # Create image with ONLY the button on a white background (no title, no modal container)
        t_btn = self.recovery.registration_modal_patterns.get("btn_skip_account_registration.png")
        if t_btn is None:
            self.skipTest("btn_skip_account_registration.png not loaded")

        mock_sc = np.full((652, 400, 3), 255, dtype=np.uint8)  # pure bright white, no backdrop
        bh, bw = t_btn.shape[:2]
        mock_sc[150:150+bh, 300:300+bw] = t_btn

        is_pres, pos = self.recovery.is_account_registration_modal_present(mock_sc)
        self.assertFalse(is_pres, "Must reject isolated 'Bỏ qua' button when modal context is missing")
        self.assertIsNone(pos)

    def test_registration_modal_suppressed_on_clean_city_and_world_map(self):
        """SUPPRESSION: Must return False on clean game screens."""
        for path in [r"screenshots\Main city.png", r"screenshots\World map.png"]:
            if os.path.exists(path):
                img = cv2.imread(path)
                is_pres, pos = self.recovery.is_account_registration_modal_present(img)
                self.assertFalse(is_pres, f"Expected False on {path}")
                self.assertIsNone(pos)

    def test_handle_account_registration_modal_clicks_bo_qua(self):
        """ACTION DISPATCH: handle_account_registration_modal clicks 'Bỏ qua' exactly once and waits."""
        reg_p = r"scratch\diag_p2_step_plus_2s.png"
        if not os.path.exists(reg_p):
            self.skipTest("diag_p2_step_plus_2s.png not available")

        img = cv2.imread(reg_p)
        sleep_log = []
        self.recovery.sleep_fn = lambda s: sleep_log.append(s)

        handled = self.recovery.handle_account_registration_modal(img)
        self.assertTrue(handled)
        self.assertEqual(len(self.adapter.clicks), 1, "Must issue exactly 1 click")
        cx, cy = self.adapter.clicks[0]
        self.assertTrue(280 <= cx <= 320)
        self.assertTrue(140 <= cy <= 170)
        self.assertEqual(len(self.adapter.keyevents), 0, "MUST NEVER send ESC for registration modal!")
        self.assertTrue(any(s >= 1.5 for s in sleep_log), "Must wait >= 1.5s for dismiss animation")

    def test_registration_modal_rejected_when_backdrop_dim_but_no_title(self):
        """STRICT CONTEXT: Reject 'Bỏ qua' even if screen is dark/dim backdrop when title is absent."""
        # Create dark dim image with ONLY the button
        t_btn = self.recovery.registration_modal_patterns.get("btn_skip_account_registration.png")
        if t_btn is None:
            self.skipTest("btn_skip_account_registration.png not loaded")

        mock_dim = np.full((652, 400, 3), 30, dtype=np.uint8)  # very dark edge mean < 50
        bh, bw = t_btn.shape[:2]
        mock_dim[150:150+bh, 280:280+bw] = t_btn

        is_pres, pos = self.recovery.is_account_registration_modal_present(mock_dim)
        self.assertFalse(is_pres, "Must reject registration modal when title is absent despite dim backdrop")
        self.assertIsNone(pos)

    def test_registration_modal_rejected_when_button_outside_roi(self):
        """ROI BOUNDS: Reject button when placed far outside registration modal top-right ROI."""
        t_title = self.recovery.registration_modal_patterns.get("title_dang_ky_tai_khoan.png")
        t_btn = self.recovery.registration_modal_patterns.get("btn_skip_account_registration.png")
        if t_title is None or t_btn is None:
            self.skipTest("patterns not loaded")

        mock_sc = np.full((652, 400, 3), 100, dtype=np.uint8)
        th, tw = t_title.shape[:2]
        bh, bw = t_btn.shape[:2]

        # Place title correctly
        mock_sc[116:116+th, 135:135+tw] = t_title
        # Place button in bottom-left outside ROI (e.g. y=500, x=50)
        mock_sc[500:500+bh, 50:50+bw] = t_btn

        is_pres, pos = self.recovery.is_account_registration_modal_present(mock_sc)
        self.assertFalse(is_pres, "Must reject button when located outside header ROI")
        self.assertIsNone(pos)

    def test_registration_modal_suppressed_on_event_takeover_banners(self):
        """SUPPRESSION ON BANNERS: Never detect registration modal on event banners."""
        diag_p = r"scratch\diag_capture_2.png"
        if not os.path.exists(diag_p):
            self.skipTest("diag_capture_2.png not available")

        img = cv2.imread(diag_p)
        is_pres, pos = self.recovery.is_account_registration_modal_present(img)
        self.assertFalse(is_pres, "Must NOT detect registration modal on event banner screenshot")
        self.assertIsNone(pos)

    def test_verify_logged_in_state_bounded_recovery_slice(self):
        """PATCH B: _verify_logged_in_state invokes ensure_entry_state with max_attempts <= 3 and respects budget."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery

        # Mock capture screen to return dummy non-none image
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        task.btn_login = MagicMock()
        task.btn_login.match.return_value = (False, 1.0, None)
        task.btn_open_player_info = MagicMock()
        task.btn_open_player_info.match.return_value = (False, 1.0, None)

        attempts_called = []
        def mock_ensure(target_state, max_attempts=6, allow_esc=False):
            attempts_called.append(max_attempts)
            return False, EntryState.UNKNOWN

        self.recovery.ensure_entry_state = mock_ensure
        task._sleep = MagicMock()

        # Run with short timeout 1.0s to verify bounded slice called and exits cleanly
        res = task._verify_logged_in_state(timeout_s=1.0)
        self.assertFalse(res)
        self.assertTrue(len(attempts_called) >= 1)
        for att in attempts_called:
            self.assertLessEqual(att, 3, "Bounded slice max_attempts must be <= 3, not 6!")

    def test_a_default_post_login_verify_timeout_is_120s(self):
        """TEST A: Default post-login verify timeout is exactly 120.0s."""
        from switch_account_task import DEFAULT_POST_LOGIN_VERIFY_TIMEOUT_S, SwitchAccountConfig, SwitchAccountTask
        self.assertEqual(DEFAULT_POST_LOGIN_VERIFY_TIMEOUT_S, 120.0)
        cfg = SwitchAccountConfig()
        self.assertEqual(cfg.login_timeout_s, 120.0)
        import inspect
        task = SwitchAccountTask(adapter=self.adapter, config=cfg)
        sig = inspect.signature(task._verify_logged_in_state)
        self.assertEqual(sig.parameters["timeout_s"].default, 120.0)

    def test_b_explicit_timeout_override_respected(self):
        """TEST B: Explicit timeout override is respected in _verify_logged_in_state."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        task.btn_login = MagicMock()
        task.btn_login.match.return_value = (False, 1.0, None)
        task.btn_open_player_info = MagicMock()
        task.btn_open_player_info.match.return_value = (False, 1.0, None)

        # Mock time.time to simulate timeout progression
        cur_time = [1000.0]
        def fake_time():
            cur_time[0] += 15.0
            return cur_time[0]

        task._sleep = MagicMock()
        self.recovery.ensure_entry_state = MagicMock(return_value=(False, EntryState.UNKNOWN))

        with patch("time.time", side_effect=fake_time):
            # With timeout 30.0s and increment 15.0s, loop runs exactly 2-3 iterations
            res = task._verify_logged_in_state(timeout_s=30.0)
            self.assertFalse(res)

    def test_c_early_exit_on_main_city_before_timeout(self):
        """TEST C: Detect MAIN_CITY early and return True immediately without waiting 120s."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        self.recovery.detect_state = MagicMock(return_value=(EntryState.MAIN_CITY, 0.02))

        sleep_calls = []
        task._sleep = lambda s: sleep_calls.append(s)

        res = task._verify_logged_in_state(timeout_s=120.0)
        self.assertTrue(res, "Must return True immediately on MAIN_CITY")
        self.assertEqual(len(sleep_calls), 0, "Must not sleep after detecting MAIN_CITY")

    def test_d_early_exit_on_world_map_ready_before_timeout(self):
        """TEST D: Detect WORLD_MAP_READY early and return True immediately without waiting 120s."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        self.recovery.detect_state = MagicMock(return_value=(EntryState.WORLD_MAP_READY, 0.02))

        sleep_calls = []
        task._sleep = lambda s: sleep_calls.append(s)

        res = task._verify_logged_in_state(timeout_s=120.0)
        self.assertTrue(res, "Must return True immediately on WORLD_MAP_READY")
        self.assertEqual(len(sleep_calls), 0, "Must not sleep after detecting WORLD_MAP_READY")

    def test_e_unknown_state_continues_bounded_polling(self):
        """TEST E: UNKNOWN state continues polling through slices until state resolves."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        task.btn_login = MagicMock()
        task.btn_login.match.return_value = (False, 1.0, None)
        task.btn_open_player_info = MagicMock()
        task.btn_open_player_info.match.return_value = (False, 1.0, None)

        states = [EntryState.UNKNOWN, EntryState.UNKNOWN, EntryState.MAIN_CITY]
        state_idx = [0]
        def fake_detect(sc):
            st = states[min(state_idx[0], len(states) - 1)]
            state_idx[0] += 1
            return st, 0.05

        self.recovery.detect_state = fake_detect
        self.recovery.ensure_entry_state = MagicMock(return_value=(False, EntryState.UNKNOWN))
        task._sleep = MagicMock()

        res = task._verify_logged_in_state(timeout_s=120.0)
        self.assertTrue(res)
        self.assertGreaterEqual(state_idx[0], 2, "Must poll at least 2 times before resolving")

    def test_f_inner_recovery_slice_bounded_and_preserves_budget(self):
        """TEST F: ensure_entry_state max_attempts is <= 3 and respects remaining time budget."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        task.btn_login = MagicMock()
        task.btn_login.match.return_value = (False, 1.0, None)
        task.btn_open_player_info = MagicMock()
        task.btn_open_player_info.match.return_value = (False, 1.0, None)

        calls = []
        def mock_ensure(target_state, max_attempts=6, allow_esc=False):
            calls.append((target_state, max_attempts, allow_esc))
            return False, EntryState.UNKNOWN

        self.recovery.ensure_entry_state = mock_ensure
        task._sleep = MagicMock()

        task._verify_logged_in_state(timeout_s=1.0)
        self.assertTrue(len(calls) >= 1)
        for tgt, attempts, esc in calls:
            self.assertEqual(tgt, EntryState.MAIN_CITY)
            self.assertLessEqual(attempts, 3)
            self.assertFalse(esc)

    def test_g_unresolved_after_timeout_returns_false_failsafe(self):
        """TEST G: Returns False if state remains UNKNOWN past timeout deadline."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        task.entry_recovery = self.recovery
        task._capture_screen = MagicMock(return_value=np.zeros((652, 400, 3), dtype=np.uint8))
        task.btn_login = MagicMock()
        task.btn_login.match.return_value = (False, 1.0, None)
        task.btn_open_player_info = MagicMock()
        task.btn_open_player_info.match.return_value = (False, 1.0, None)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.ensure_entry_state = MagicMock(return_value=(False, EntryState.UNKNOWN))
        task._sleep = MagicMock()

        # Mock time progression
        t = [0.0]
        def fake_time():
            t[0] += 50.0
            return t[0]

        with patch("time.time", side_effect=fake_time):
            res = task._verify_logged_in_state(timeout_s=120.0)
            self.assertFalse(res, "Must return False when deadline expires")


class TestSafeTaskLevelEscFallback(unittest.TestCase):
    """
    Authoritative test suite for Safe Task-Level ESC Fallback semantics (Tests A -> K).
    Verifies that task-level recovery can safely dismiss blocking post-switch overlays
    while strictly protecting login verification and game exit safety.
    """

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,
        )
        # Standard dim image with dark borders and non-zero center
        self.dim_img = np.full((652, 400, 3), 100, dtype=np.uint8)
        self.dim_img[:, :25] = 20
        self.dim_img[:, -25:] = 20
        # By default, mock Close-X to None so tests specifically evaluate task ESC fallback
        self.recovery.find_close_x_button = MagicMock(return_value=None)

    def test_a_post_login_verify_suppresses_esc_fallback(self):
        """Test A: is_post_login_verify=True strictly suppresses task-level ESC fallback."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
            is_post_login_verify=True,
        )
        self.assertFalse(success)
        self.assertEqual(state, EntryState.UNKNOWN)
        self.assertEqual(len(self.adapter.keyevents), 0, "No ESC must be sent when is_post_login_verify=True")

    def test_b_two_consecutive_unknown_polls_trigger_single_esc(self):
        """Test B: 2 consecutive UNKNOWN polls with dim overlay trigger exactly 1 fallback ESC."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        # Run 2 attempts
        self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=2,
            allow_esc=False,
        )
        self.assertEqual(len(self.adapter.keyevents), 1, "Exactly 1 ESC should be triggered on attempt 2")
        self.assertEqual(self.adapter.keyevents[0], 4)

    def test_c_fallback_esc_is_strictly_one_shot(self):
        """Test C: Safe fallback is one-shot only across multiple attempts."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=6,
            allow_esc=False,
        )
        self.assertEqual(len(self.adapter.keyevents), 1, "Must never send a second fallback ESC")

    def test_d_transition_to_target_state_after_esc_resolves_success(self):
        """Test D: Transition to MAIN_CITY after fallback ESC resolves with success."""
        # Poll 1: dim UNKNOWN, Poll 2: dim UNKNOWN (ESC fired), Poll 3: MAIN_CITY clean
        clean_city_img = np.full((652, 400, 3), 150, dtype=np.uint8)

        images = [self.dim_img, self.dim_img, clean_city_img]
        call_idx = [0]
        def mock_capture():
            img = images[min(call_idx[0], len(images) - 1)]
            call_idx[0] += 1
            return img

        def mock_detect(sc):
            if np.array_equal(sc, clean_city_img):
                return EntryState.MAIN_CITY, 0.05
            return EntryState.UNKNOWN, 1.0

        self.recovery.capture_screenshot = mock_capture
        self.recovery.detect_state = mock_detect

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
        )
        self.assertTrue(success)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(len(self.adapter.keyevents), 1)

    def test_e_exit_modal_post_esc_handled_safely_click_khong(self):
        """Test E: If Exit Game modal appears after fallback ESC, 'Không' is clicked."""
        exit_modal_img = np.full((652, 400, 3), 80, dtype=np.uint8)
        exit_modal_img[:, :25] = 20
        exit_modal_img[:, -25:] = 20

        clean_city_img = np.full((652, 400, 3), 150, dtype=np.uint8)

        # Poll 1: dim UNKNOWN
        # Poll 2: dim UNKNOWN (ESC fired)
        # Poll 3: exit modal appears -> handle_exit_game_modal intercepts
        # Poll 4: MAIN_CITY
        images = [self.dim_img, self.dim_img, exit_modal_img, clean_city_img]
        call_idx = [0]
        def mock_capture():
            img = images[min(call_idx[0], len(images) - 1)]
            call_idx[0] += 1
            return img

        def mock_detect(sc):
            if np.array_equal(sc, clean_city_img):
                return EntryState.MAIN_CITY, 0.05
            return EntryState.UNKNOWN, 1.0

        def mock_is_exit(sc):
            if np.array_equal(sc, exit_modal_img):
                return True, (170, 370)
            return False, None

        self.recovery.capture_screenshot = mock_capture
        self.recovery.detect_state = mock_detect
        self.recovery.is_exit_game_modal_present = mock_is_exit

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=5,
            allow_esc=False,
        )
        self.assertTrue(success)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertIn((170, 370), self.adapter.clicks, "Must click 'Không' at (170, 370)")

    def test_f_stack_inspection_detects_verify_logged_in_state(self):
        """Test F: Call stack inspection automatically suppresses ESC when called from _verify_logged_in_state."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        def _verify_logged_in_state():
            return self.recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY,
                max_attempts=4,
                allow_esc=False,
            )

        success, state = _verify_logged_in_state()
        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0, "Stack inspection must prevent ESC fallback")

    def test_g_allow_task_esc_fallback_false_suppresses_esc(self):
        """Test G: allow_task_esc_fallback=False completely suppresses fallback ESC."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
            allow_task_esc_fallback=False,
        )
        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0)

    def test_h_foreground_package_guard_blocks_esc_when_not_aoz(self):
        """Test H: Foreground check blocks ESC if AOZ is not foreground."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.adapter.get_current_package = MagicMock(return_value="com.android.launcher3")

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
        )
        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0, "No ESC when foreground is not AOZ")

    def test_i_black_loading_screen_does_not_trigger_esc(self):
        """Test I: Black loading screen (mean < 5.0) does not trigger fallback ESC."""
        black_img = np.zeros((652, 400, 3), dtype=np.uint8)
        self.recovery.capture_screenshot = MagicMock(return_value=black_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
        )
        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0, "Black screen must not trigger ESC")

    def test_j_close_x_present_preempts_task_esc_fallback(self):
        """Test J: Close-X present is handled via banner policy rather than task ESC fallback."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))

        self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=2,
            allow_esc=False,
        )
        # Attempt 1: banner policy sends ESC for banner (tried_esc_for_banner)
        # Attempt 2: banner policy clicks Close X (350, 120)
        self.assertIn((350, 120), self.adapter.clicks)

    def test_k_reciprocal_state_toggles_without_fallback_esc(self):
        """Test K: Reciprocal state (MAIN_CITY <-> WORLD_MAP_READY) toggles cleanly without ESC."""
        self.recovery.capture_screenshot = MagicMock(return_value=self.dim_img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.WORLD_MAP_READY, 0.05))
        self.recovery.toggle_entry_state = MagicMock(return_value=True)

        success, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
        )
        self.assertTrue(success)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(len(self.adapter.keyevents), 0)


    def test_dismiss_all_popups_optional_unknown_esc_is_once_and_exit_safe(self):
        img = np.full((652, 400, 3), 80, dtype=np.uint8)
        self.recovery.capture_screenshot = MagicMock(return_value=img)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.handle_exit_game_modal = MagicMock(side_effect=[False, True])
        self.recovery.find_close_x_button = MagicMock(return_value=None)
        self.recovery.press_esc = MagicMock()

        self.recovery.dismiss_all_popups(max_attempts=1, try_esc_on_unknown=True)
        self.recovery.press_esc.assert_called_once()
        self.recovery.handle_exit_game_modal.assert_called_with(img)

        self.recovery.press_esc.reset_mock()
        self.recovery.handle_exit_game_modal.side_effect = lambda _: False
        self.recovery.dismiss_all_popups(max_attempts=1)
        self.recovery.press_esc.assert_not_called()

    def test_safe_return_to_target_dismisses_exit_game_modal_via_khong(self):
        img_exit = np.full((652, 400, 3), 120, dtype=np.uint8)
        img_city = np.full((652, 400, 3), 120, dtype=np.uint8)
        self.recovery.capture_screenshot = MagicMock(side_effect=[img_exit, img_city])
        self.recovery.detect_state = MagicMock(
            side_effect=[(EntryState.UNKNOWN, 1.0), (EntryState.MAIN_CITY, 0.02)]
        )
        self.recovery._is_protected_state = MagicMock(return_value=(True, "EXIT_GAME_MODAL"))
        self.recovery.handle_exit_game_modal = MagicMock(side_effect=[True, False])
        self.recovery.is_modal_container_confirmed = MagicMock(return_value=(False, "NO_MODAL_DETECTED"))

        ok, state, reason = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            max_steps=3,
        )
        self.assertTrue(ok)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        self.recovery.handle_exit_game_modal.assert_any_call(img_exit)

    def test_safe_return_to_target_dismisses_modal_overlay_on_main_city(self):
        img_modal = np.full((652, 400, 3), 120, dtype=np.uint8)
        img_clean = np.full((652, 400, 3), 120, dtype=np.uint8)
        self.recovery.capture_screenshot = MagicMock(side_effect=[img_modal, img_clean])
        self.recovery.detect_state = MagicMock(
            side_effect=[(EntryState.MAIN_CITY, 0.02), (EntryState.MAIN_CITY, 0.02)]
        )
        self.recovery.handle_exit_game_modal = MagicMock(return_value=False)
        self.recovery.handle_event_takeover_banner = MagicMock(return_value=False)
        self.recovery.handle_account_registration_modal = MagicMock(return_value=False)
        self.recovery.handle_login_reward_or_modal = MagicMock(side_effect=[True, False])
        self.recovery.is_modal_container_confirmed = MagicMock(return_value=(False, "NO_MODAL_DETECTED"))

        ok, state, reason = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            max_steps=3,
        )
        self.assertTrue(ok)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        self.recovery.handle_login_reward_or_modal.assert_any_call(img_modal, allow_esc=True)

    def test_protected_patterns_excludes_formation_confirm_overwrite_and_rejects_fuzzy_match(self):
        """frame_formation_confirm_overwrite.png is excluded and ~0.10 fuzzy matches do not trigger."""
        self.assertNotIn("frame_formation_confirm_overwrite.png", self.recovery.protected_patterns)

        # Build a non-trivial synthetic pattern and embed a ~0.10 SQDIFF_NORMED noisy copy
        pat = np.zeros((40, 80, 3), dtype=np.uint8)
        pat[:, :40] = (40, 180, 40)
        pat[:, 40:] = (200, 220, 200)
        pat[10:30, 20:60] = (20, 90, 240)
        self.recovery.protected_patterns = {"btn_confirm_overwrite.png": pat}

        sc = np.full((652, 400, 3), 120, dtype=np.uint8)
        noisy = pat.astype(np.int16)
        noisy[::2, ::2] += 80
        noisy[1::2, 1::2] -= 60
        sc[300:340, 160:240] = np.clip(noisy, 0, 255).astype(np.uint8)

        score = float(cv2.matchTemplate(sc, pat, cv2.TM_SQDIFF_NORMED).min())
        self.assertGreater(score, 0.05)
        self.assertLessEqual(score, 0.15)
        self.assertFalse(self.recovery.is_purchase_or_resource_confirm(sc))

    def test_purchase_or_resource_confirm_exact_match_and_safe_close_x_dismissal(self):
        """Exact protected pattern triggers PURCHASE_OR_RESOURCE_CONFIRM and Close-X dismisses safely."""
        pat = self.recovery.protected_patterns.get("btn_confirm_overwrite.png")
        if pat is None:
            pat = self.recovery.protected_patterns.get("frame_resource_popup_confirm.png")
        if pat is None:
            pat = np.zeros((40, 80, 3), dtype=np.uint8)
            pat[:, :40] = (40, 180, 40)
            pat[:, 40:] = (200, 220, 200)
            self.recovery.protected_patterns["btn_confirm_overwrite.png"] = pat

        ph, pw = pat.shape[:2]
        sc_confirm = np.full((652, 400, 3), 100, dtype=np.uint8)
        sc_confirm[300:300 + ph, 160:160 + pw] = pat
        sc_city = np.full((652, 400, 3), 150, dtype=np.uint8)

        self.assertTrue(self.recovery.is_purchase_or_resource_confirm(sc_confirm))

        # 1) safe_return_to_target with Close-X present -> popup policy: ESC first,
        #    the dialog persists, so Close-X is clicked as fallback; reaches target
        self.adapter.clicks.clear()
        self.adapter.keyevents.clear()
        self.recovery.capture_screenshot = MagicMock(side_effect=[sc_confirm, sc_confirm, sc_city])
        self.recovery.detect_state = MagicMock(
            side_effect=[(EntryState.UNKNOWN, 1.0), (EntryState.MAIN_CITY, 0.02)]
        )
        self.recovery.handle_exit_game_modal = MagicMock(return_value=False)
        self.recovery.handle_event_takeover_banner = MagicMock(return_value=False)
        self.recovery.handle_account_registration_modal = MagicMock(return_value=False)
        self.recovery.handle_login_reward_or_modal = MagicMock(return_value=False)
        self.recovery.is_modal_container_confirmed = MagicMock(return_value=(False, "NO_MODAL_DETECTED"))
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))

        ok, state, reason = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            max_steps=3,
        )
        self.assertTrue(ok)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        self.assertEqual(self.adapter.clicks, [(350, 120)])
        self.assertEqual(len(self.adapter.keyevents), 1)

        # 2) ensure_entry_state with Close-X present -> ESC first, Close-X fallback, reaches target
        self.adapter.clicks.clear()
        self.adapter.keyevents.clear()
        self.recovery.capture_screenshot = MagicMock(side_effect=[sc_confirm, sc_confirm, sc_city])
        self.recovery.detect_state = MagicMock(
            side_effect=[(EntryState.UNKNOWN, 1.0), (EntryState.MAIN_CITY, 0.02)]
        )
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))

        ok, state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=3,
            allow_esc=True,
        )
        self.assertTrue(ok)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(self.adapter.clicks, [(350, 120)])
        self.assertEqual(len(self.adapter.keyevents), 1)

        # 3) safe_return_to_target without Close-X -> suppresses ESC and fails closed
        self.adapter.clicks.clear()
        self.adapter.keyevents.clear()
        self.recovery.capture_screenshot = MagicMock(return_value=sc_confirm)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.find_close_x_button = MagicMock(return_value=None)

        ok, state, reason = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            max_steps=2,
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "PROTECTED_STATE: PURCHASE_OR_RESOURCE_CONFIRM")
        self.assertEqual(self.adapter.clicks, [])
        self.assertEqual(self.adapter.keyevents, [])

    def test_safe_return_to_target_recovers_fullscreen_subscreen_without_overlay_evidence(self):
        """Fullscreen subscreen (UNKNOWN, not protected, has_overlay_evidence=False) uses bounded ESC."""
        sc_subscreen = np.full((652, 400, 3), 110, dtype=np.uint8)
        sc_city = np.full((652, 400, 3), 150, dtype=np.uint8)

        self.adapter.clicks.clear()
        self.adapter.keyevents.clear()
        self.recovery.capture_screenshot = MagicMock(side_effect=[sc_subscreen, sc_city])
        self.recovery.detect_state = MagicMock(
            side_effect=[(EntryState.UNKNOWN, 1.0), (EntryState.MAIN_CITY, 0.02)]
        )
        self.recovery._is_protected_state = MagicMock(return_value=(False, "NO_PROTECTED_STATE"))
        self.recovery.handle_exit_game_modal = MagicMock(return_value=False)
        self.recovery.handle_event_takeover_banner = MagicMock(return_value=False)
        self.recovery.handle_account_registration_modal = MagicMock(return_value=False)
        self.recovery.handle_login_reward_or_modal = MagicMock(return_value=False)
        self.recovery.is_modal_container_confirmed = MagicMock(return_value=(False, "NO_MODAL_DETECTED"))
        self.recovery.has_overlay_evidence = MagicMock(return_value=False)

        ok, state, reason = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            max_steps=3,
        )
        self.assertTrue(ok)
        self.assertEqual(state, EntryState.MAIN_CITY)
        self.assertEqual(reason, "REACHED_TARGET")
        self.assertEqual(self.adapter.keyevents, [4])

        # Explicit allow_esc=False in navigation_context still suppresses ESC
        self.adapter.keyevents.clear()
        self.recovery.capture_screenshot = MagicMock(return_value=sc_subscreen)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        ok2, state2, reason2 = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            navigation_context={"allow_esc": False},
            max_steps=2,
        )
        self.assertFalse(ok2)
        self.assertEqual(state2, EntryState.UNKNOWN)
        self.assertEqual(reason2, "MAX_STEPS_EXCEEDED")
        self.assertEqual(self.adapter.keyevents, [])


if __name__ == "__main__":
    unittest.main()



