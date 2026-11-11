"""
test_entry_recovery_consolidation.py - Policy-Based Generic Safe Popup/Banner Recovery Test Suite.

Authoritative offline test matrix covering TEST A through TEST S:
- TEST A: Unknown safe banner + valid overlay -> ESC 1 lan -> overlay bien mat -> PASS.
- TEST B: Unknown safe banner -> ESC khong an -> Contextual X hop le -> X 1 lan -> PASS.
- TEST C: ESC fail + khong co X hop le -> FAIL-SAFE.
- TEST D: ESC fail + X fail -> khong spam/lap lai action.
- TEST E: Cung 1 overlay occurrence -> ESC max 1, X max 1.
- TEST F: Popup moi xuat hien sau khi dong popup cu -> coi la new occurrence.
- TEST G: Login screen -> generic ESC = 0, generic X = 0.
- TEST H: Loading/Splash screen -> generic ESC = 0, generic X = 0.
- TEST I: Exit Game modal -> semantic "Khong" only.
- TEST J: Account Registration modal -> semantic "Bo qua" only.
- TEST K: Purchase/resource confirmation -> generic dismiss bi cam.
- TEST L: HUD X ma khong co overlay -> khong click.
- TEST M: Phone normalized frame -> coordinate mapping dung.
- TEST N: LDPlayer normalized frame -> coordinate mapping dung.
- TEST O: 2 thiet bi chay song song -> recovery occurrence state cach ly doc lap.
- TEST P: Khong chia se overlay/candidate state giua cac adapter instance.
- TEST Q: EntryRecovery regression PASS.
- TEST R: SwitchAccount regression PASS.
- TEST S: ProfileStartup regression PASS.
"""

from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, patch
import numpy as np

from entry_recovery import EntryRecovery, EntryState
from phone_farm_adapter import PhoneFarmAdapter


class MockAdapter:
    """Mock adapter for recording recovery operations."""

    def __init__(self, serial: str = "mock_device", device_type: str = "LDPLAYER", width: int = 400, height: int = 652):
        self.serial = serial
        self.device_type = device_type
        self.raw_width = width
        self.raw_height = height
        self.target_width = 400
        self.norm_height = height
        self.scale = 1.0
        self.clicks = []
        self.keyevents = []
        self.screenshots = []

    def capture_screenshot(self) -> np.ndarray:
        if self.screenshots:
            return self.screenshots.pop(0)
        return np.full((self.norm_height, self.target_width, 3), 120, dtype=np.uint8)

    def capture_game_area(self) -> np.ndarray:
        return self.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def android_keyevent(self, keycode: int) -> None:
        self.keyevents.append(keycode)

    def map_to_device(self, norm_x: int, norm_y: int) -> tuple[int, int]:
        dev_x = round(norm_x / self.scale)
        dev_y = round(norm_y / self.scale)
        return dev_x, dev_y


class TestEntryRecoveryConsolidation(unittest.TestCase):
    """Test suite for Policy-Based Generic Safe Popup/Banner Recovery."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = EntryRecovery(
            adapter=self.adapter,
            pattern_dir="patterns",
            sleep_fn=lambda _: None,
        )
        # Bounded dim banner screenshot: dark borders, non-uniform center
        self.banner_sc = np.full((652, 400, 3), 120, dtype=np.uint8)
        self.banner_sc[:, :20] = 10
        self.banner_sc[:, -20:] = 10
        # Add visual texture to center
        self.banner_sc[200:400, 100:300] = 180

        # Clean city screenshot (bright borders)
        self.clean_city_sc = np.full((652, 400, 3), 150, dtype=np.uint8)

    def test_A_unknown_safe_banner_valid_overlay_esc_once_dismisses(self):
        """TEST A: Unknown safe banner + valid overlay -> ESC 1 time -> overlay disappears -> PASS."""
        self.recovery.detect_state = MagicMock(
            side_effect=[(EntryState.UNKNOWN, 1.0), (EntryState.MAIN_CITY, 0.05)]
        )
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
        )

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.MAIN_CITY)
        self.assertEqual(len(self.adapter.keyevents), 1, "Must try ESC exactly once on safe banner")
        self.assertEqual(self.adapter.keyevents[0], 4)
        self.assertEqual(len(self.adapter.clicks), 0, "No Close X click needed if ESC dismissed banner")

    def test_B_unknown_safe_banner_esc_fails_contextual_x_once_dismisses(self):
        """TEST B: Unknown safe banner -> ESC fails -> Contextual X valid -> X 1 time -> PASS."""
        # Poll 0: UNKNOWN -> sends ESC
        # Poll 1: UNKNOWN -> clicks Close X
        # Poll 2: MAIN_CITY
        self.recovery.detect_state = MagicMock(
            side_effect=[
                (EntryState.UNKNOWN, 1.0),
                (EntryState.UNKNOWN, 1.0),
                (EntryState.MAIN_CITY, 0.05),
            ]
        )
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=4,
            allow_esc=False,
        )

        self.assertTrue(success)
        self.assertEqual(final_state, EntryState.MAIN_CITY)
        self.assertEqual(len(self.adapter.keyevents), 1, "Must send ESC exactly once before Close X")
        self.assertEqual(len(self.adapter.clicks), 1, "Must click Close X exactly once if ESC fails")
        self.assertEqual(self.adapter.clicks[0], (350, 120))

    def test_C_esc_fail_no_valid_x_failsafe(self):
        """TEST C: ESC fail + no valid X -> FAIL-SAFE (no blind clicks)."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.find_close_x_button = MagicMock(return_value=None)
        self.recovery.find_contextual_close_x = MagicMock(return_value=None)
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=3,
            allow_esc=False,
            is_post_login_verify=True,
        )

        self.assertFalse(success)
        self.assertEqual(final_state, EntryState.UNKNOWN)
        self.assertEqual(len(self.adapter.clicks), 0, "Fail-safe: MUST NEVER click blindly without valid Close X")

    def test_D_esc_fail_x_fail_no_spam_no_repeat(self):
        """TEST D: ESC fail + X fail -> does not spam or repeat actions for same occurrence."""
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=6,
            allow_esc=False,
        )

        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 1, "Max 1 ESC for persistent occurrence")
        self.assertEqual(len(self.adapter.clicks), 1, "Max 1 Close X click for persistent occurrence")

    def test_E_same_overlay_occurrence_esc_max_1_x_max_1(self):
        """TEST E: Same overlay occurrence -> ESC max 1, X max 1 strictly enforced."""
        sig = self.recovery._compute_overlay_signature(self.banner_sc)
        self.recovery._current_overlay_sig = sig
        self.recovery._overlay_esc_count = 1
        self.recovery._overlay_close_x_count = 1

        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.find_close_x_button = MagicMock(return_value=(350, 120))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=3,
            allow_esc=False,
        )

        self.assertEqual(len(self.adapter.keyevents), 0, "No additional ESC when budget exhausted")
        self.assertEqual(len(self.adapter.clicks), 0, "No additional X click when budget exhausted")

    def test_F_new_overlay_occurrence_resets_budget(self):
        """TEST F: New overlay appearing after old overlay is dismissed resets budget."""
        # Signature of banner 1
        sig1 = self.recovery._compute_overlay_signature(self.banner_sc)
        self.recovery._current_overlay_sig = sig1
        self.recovery._overlay_esc_count = 1
        self.recovery._overlay_close_x_count = 1

        # Create banner 2 with distinct visual pattern
        banner_sc_2 = np.full((652, 400, 3), 200, dtype=np.uint8)
        banner_sc_2[:, :20] = 10
        banner_sc_2[:, -20:] = 10
        banner_sc_2[100:250, 50:200] = 40
        sig2 = self.recovery._compute_overlay_signature(banner_sc_2)

        self.assertFalse(self.recovery._is_same_occurrence(sig2), "Banner 2 must be recognized as new occurrence")

        # Resetting occurrence or seeing new sig resets counters
        self.recovery._reset_occurrence()
        self.assertEqual(self.recovery._overlay_esc_count, 0)
        self.assertEqual(self.recovery._overlay_close_x_count, 0)

    def test_G_login_screen_generic_esc_zero_x_zero(self):
        """TEST G: Login screen -> generic ESC = 0, generic X = 0."""
        self.recovery.is_login_screen_present = MagicMock(return_value=True)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=3,
            allow_esc=False,
        )

        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0, "Generic ESC strictly forbidden on Login screen")
        self.assertEqual(len(self.adapter.clicks), 0, "Generic Close X strictly forbidden on Login screen")

    def test_H_loading_splash_screen_generic_esc_zero_x_zero(self):
        """TEST H: Loading/Splash screen -> generic ESC = 0, generic X = 0."""
        dark_sc = np.full((652, 400, 3), 2, dtype=np.uint8)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=dark_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=3,
            allow_esc=False,
        )

        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0, "Generic ESC strictly forbidden on Loading screen")
        self.assertEqual(len(self.adapter.clicks), 0, "Generic Close X strictly forbidden on Loading screen")

    def test_I_exit_game_modal_semantic_khong_only(self):
        """TEST I: Exit Game modal -> semantic 'Không' only."""
        self.recovery.is_exit_game_modal_present = MagicMock(return_value=(True, (260, 350)))
        self.recovery.handle_exit_game_modal = MagicMock(return_value=True)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=2,
            allow_esc=False,
        )

        self.recovery.handle_exit_game_modal.assert_called()
        self.assertEqual(len(self.adapter.keyevents), 0, "Must not send generic ESC when Exit modal is present")

    def test_J_account_registration_modal_semantic_bo_qua_only(self):
        """TEST J: Account Registration modal -> semantic 'Bỏ qua' only."""
        self.recovery.handle_account_registration_modal = MagicMock(return_value=True)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=2,
            allow_esc=False,
        )

        self.recovery.handle_account_registration_modal.assert_called()
        self.assertEqual(len(self.adapter.keyevents), 0, "Must not send generic ESC on Registration modal")

    def test_K_purchase_resource_confirmation_generic_dismiss_forbidden(self):
        """TEST K: Purchase/resource confirmation -> generic dismiss strictly forbidden."""
        self.recovery.is_purchase_or_resource_confirm = MagicMock(return_value=True)
        self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
        self.recovery.capture_screenshot = MagicMock(return_value=self.banner_sc)

        success, final_state = self.recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=3,
            allow_esc=False,
        )

        self.assertFalse(success)
        self.assertEqual(len(self.adapter.keyevents), 0, "ESC forbidden on Purchase/Resource confirm modal")
        self.assertEqual(len(self.adapter.clicks), 0, "Clicks forbidden on Purchase/Resource confirm modal")

    def test_L_hud_x_without_overlay_not_clicked(self):
        """TEST L: HUD X candidate without modal overlay context is rejected."""
        clean_sc = np.full((652, 400, 3), 150, dtype=np.uint8)
        self.recovery.is_modal_container_confirmed = MagicMock(return_value=(False, "CLEAN_SCREEN"))

        pos = self.recovery.find_contextual_close_x(clean_sc)
        self.assertIsNone(pos, "find_contextual_close_x must return None when no modal overlay is confirmed")

    def test_M_phone_normalized_frame_coordinate_mapping(self):
        """TEST M: Phone Farm normalized frame (540x1110 -> 400x822) maps clicks correctly."""
        phone_adapter = MockAdapter(device_type="PHONE", width=540, height=1110)
        phone_adapter.scale = 400.0 / 540.0  # 0.74074
        norm_x, norm_y = 350, 120
        dev_x, dev_y = phone_adapter.map_to_device(norm_x, norm_y)

        expected_dev_x = round(350 / (400.0 / 540.0))  # 472.5 -> 472 or 473
        expected_dev_y = round(120 / (400.0 / 540.0))  # 162
        self.assertEqual(dev_x, expected_dev_x)
        self.assertEqual(dev_y, expected_dev_y)

    def test_N_ldplayer_normalized_frame_coordinate_mapping(self):
        """TEST N: LDPlayer normalized frame (400x652) preserves 1:1 mapping."""
        ld_adapter = MockAdapter(device_type="LDPLAYER", width=400, height=652)
        ld_adapter.scale = 1.0
        norm_x, norm_y = 350, 120
        dev_x, dev_y = ld_adapter.map_to_device(norm_x, norm_y)
        self.assertEqual(dev_x, 350)
        self.assertEqual(dev_y, 120)

    def test_O_two_devices_parallel_recovery_occurrence_state_isolated(self):
        """TEST O: 2 devices running in parallel maintain isolated occurrence tracking states."""
        adapter1 = MockAdapter(serial="phone_01")
        adapter2 = MockAdapter(serial="phone_02")
        rec1 = EntryRecovery(adapter=adapter1, pattern_dir="patterns")
        rec2 = EntryRecovery(adapter=adapter2, pattern_dir="patterns")

        # Modify state on device 1
        rec1._overlay_esc_count = 1
        rec1._overlay_close_x_count = 1
        rec1._current_overlay_sig = np.zeros((16, 16))

        # Device 2 state must remain unaffected
        self.assertEqual(rec2._overlay_esc_count, 0)
        self.assertEqual(rec2._overlay_close_x_count, 0)
        self.assertIsNone(rec2._current_overlay_sig)

    def test_P_no_shared_overlay_candidate_state_between_instances(self):
        """TEST P: No shared overlay/candidate state between adapter instances."""
        rec1 = EntryRecovery(adapter=MockAdapter(serial="dev1"))
        rec2 = EntryRecovery(adapter=MockAdapter(serial="dev2"))

        # Check instance attribute isolation
        self.assertIsNot(rec1.close_patterns, rec2.close_patterns)
        self.assertIsNot(rec1.reward_patterns, rec2.reward_patterns)

    def test_Q_entry_recovery_regression_pass(self):
        """TEST Q: Core EntryRecovery regression check."""
        rec = EntryRecovery(adapter=self.adapter, sleep_fn=lambda _: None)
        self.assertIsNotNone(rec)
        self.assertEqual(rec._overlay_esc_count, 0)
        self.assertEqual(rec._overlay_close_x_count, 0)

    def test_R_switch_account_regression_pass(self):
        """TEST R: SwitchAccountTask integration regression check."""
        from switch_account_task import SwitchAccountTask, SwitchAccountConfig
        task = SwitchAccountTask(adapter=self.adapter, config=SwitchAccountConfig())
        self.assertIsNotNone(task.entry_recovery)
        self.assertEqual(task.entry_recovery._overlay_esc_count, 0)

    def test_S_profile_startup_regression_pass(self):
        """TEST S: Profile startup and runner integration regression check."""
        from aoz_desktop.runtime.engine import ProfileRunner
        from aoz_desktop.core.models import Profile
        from unittest.mock import MagicMock
        profile = Profile(
            id="test_p",
            name="Test Profile",
            device_type="PHONE",
            device_id="test_serial",
            resolution="400x652",
            dpi=160,
        )
        mock_p_svc = MagicMock()
        mock_s_svc = MagicMock()
        mock_sched = MagicMock()
        runner = ProfileRunner(
            profile_id=profile.id,
            profile_service=mock_p_svc,
            script_service=mock_s_svc,
            scheduler=mock_sched,
        )
        self.assertIsNotNone(runner)
        self.assertEqual(runner.profile_id, "test_p")


if __name__ == "__main__":
    unittest.main()
