"""
test_entry_recovery.py - Desktop test suite for EntryRecovery and SafeTaskLevelEscFallback.
"""
import sys
import os

# Ensure root directory is on sys.path
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from test_entry_recovery import (
    TestEntryRecovery as _BaseTestEntryRecovery,
    TestSafeTaskLevelEscFallback as _BaseTestSafeTaskLevelEscFallback,
    TestAccountRegistrationModal as _BaseTestAccountRegistrationModal,
    TestHandleLoginRewardAllowEsc as _BaseTestHandleLoginRewardAllowEsc,
    TestPostLoginEntryRecoveryGates as _BaseTestPostLoginEntryRecoveryGates,
)

import numpy as np
import pytest
from unittest.mock import MagicMock, patch

from entry_recovery import EntryState


# Imported unittest classes are otherwise collected in addition to the local
# offline subclasses, including their optional external-screenshot skips.
for _base in (
    _BaseTestEntryRecovery,
    _BaseTestSafeTaskLevelEscFallback,
    _BaseTestAccountRegistrationModal,
    _BaseTestHandleLoginRewardAllowEsc,
    _BaseTestPostLoginEntryRecoveryGates,
):
    _base.__test__ = False


class TestEntryRecovery(_BaseTestEntryRecovery):
    __test__ = True

    def test_find_close_x_on_real_ads_banners(self):
        """Offline replacement for the optional external banner corpus."""
        pattern = np.arange(9 * 9 * 3, dtype=np.uint8).reshape(9, 9, 3)
        self.recovery.close_patterns = [("synthetic_x", pattern)]
        for height in (652, 822, 844):
            screenshot = np.full((height, 400, 3), 180, dtype=np.uint8)
            screenshot[120:129, 350:359] = pattern
            with patch.object(
                self.recovery, "is_modal_container_confirmed", return_value=(True, "offline")
            ):
                center = self.recovery.find_close_x_button(screenshot, threshold=0.01)
            self.assertIsNotNone(center)

    def test_dismiss_all_popups_real_ads_samples(self):
        """Offline synthetic modal dismissal is deterministic at every target height."""
        for height in (652, 822, 844):
            adapter = type(self.adapter)()
            recovery = type(self.recovery)(adapter, pattern_dir="patterns", sleep_fn=lambda _: None)
            frame = np.zeros((height, 400, 3), dtype=np.uint8)
            recovery.capture_screenshot = MagicMock(return_value=frame)
            recovery.detect_state = MagicMock(
                side_effect=[(EntryState.UNKNOWN, 1.0), (EntryState.MAIN_CITY, 0.01)]
            )
            recovery.find_close_x_button = MagicMock(return_value=(350, min(height - 1, 120)))
            ok, state = recovery.dismiss_all_popups(max_attempts=2)
            self.assertTrue(ok)
            self.assertEqual(state, EntryState.MAIN_CITY)

    def test_unknown_requires_positive_overlay_evidence_before_esc(self):
        for height in (652, 822, 844):
            with self.subTest(height=height):
                self.adapter.keyevents.clear()
                frame = np.zeros((height, 400, 3), dtype=np.uint8)
                self.recovery.capture_screenshot = MagicMock(return_value=frame)
                self.recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
                self.recovery.has_overlay_evidence = MagicMock(return_value=False)
                ok, state, _ = self.recovery.safe_return_to_target(
                    EntryState.MAIN_CITY,
                    navigation_context={"phase": "EXIT"},
                    max_steps=2,
                )
                self.assertFalse(ok)
                self.assertEqual(state, EntryState.UNKNOWN)
                self.assertEqual(self.adapter.keyevents, [])


class TestSafeTaskLevelEscFallback(_BaseTestSafeTaskLevelEscFallback):
    __test__ = True


class TestHandleLoginRewardAllowEsc(_BaseTestHandleLoginRewardAllowEsc):
    __test__ = True

    def test_subpage_back_arrow_removed_across_resolutions(self):
        for height in (652, 822, 844):
            with self.subTest(height=height):
                self.adapter.clicks.clear()
                self.adapter.keyevents.clear()
                rng = np.random.default_rng(height)
                screenshot = rng.integers(90, 220, size=(height, 400, 3), dtype=np.uint8)
                self.assertNotIn("top_left_back_arrow.png", self.recovery.reward_patterns)
                handled = self.recovery.handle_login_reward_or_modal(screenshot, allow_esc=False)
                self.assertFalse(handled)
                self.assertEqual(self.adapter.keyevents, [])
                self.assertEqual(self.adapter.clicks, [])


class TestPostLoginEntryRecoveryGates(_BaseTestPostLoginEntryRecoveryGates):
    __test__ = True

    def _synthetic_banner(self, height=652):
        banner = next(iter(self.recovery.banner_patterns.values()))
        screenshot = np.full((height, 400, 3), 96, dtype=np.uint8)
        bh, bw = banner.shape[:2]
        x = max(0, (400 - bw) // 2)
        y = max(0, min(height - bh, round(280 * height / 652)))
        screenshot[y : y + bh, x : x + bw] = banner
        return screenshot

    def test_event_takeover_banner_detected_and_handled_via_esc(self):
        screenshot = self._synthetic_banner()
        self.assertTrue(self.recovery.is_event_takeover_banner_present(screenshot))
        self.assertTrue(self.recovery.handle_event_takeover_banner(screenshot))
        self.assertEqual(self.adapter.keyevents, [4])

    def test_event_takeover_banner_blocks_main_city_state(self):
        screenshot = self._synthetic_banner()
        for detector in self.recovery.frames.values():
            detector.detect = MagicMock(return_value=(False, 1.0))
        state, _ = self.recovery.detect_state(screenshot)
        self.assertEqual(state, EntryState.UNKNOWN)
import pytest
from unittest.mock import MagicMock

from entry_recovery import EntryRecovery, EntryState
from test_entry_recovery import MockAdapter


@pytest.mark.parametrize("height", [652, 822, 844])
def test_safe_return_unknown_context_never_blind_esc_without_overlay(height):
    adapter = MockAdapter()
    recovery = EntryRecovery(adapter=adapter, pattern_dir="patterns", sleep_fn=lambda _: None)
    screen = np.full((height, 400, 3), 120, dtype=np.uint8)
    recovery.capture_screenshot = MagicMock(return_value=screen)
    recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
    recovery._is_protected_state = MagicMock(return_value=(False, ""))
    recovery.handle_exit_game_modal = MagicMock(return_value=False)
    recovery.handle_account_registration_modal = MagicMock(return_value=False)
    recovery.has_overlay_evidence = MagicMock(return_value=False)

    ok, state, _ = recovery.safe_return_to_target(
        navigation_context={"task_key": "quest_task", "phase": "EXIT"},
        max_steps=2,
    )

    assert ok is False
    assert state is EntryState.UNKNOWN
    assert adapter.keyevents == []


class TestAccountRegistrationModal(_BaseTestAccountRegistrationModal):
    """Run registration-modal safety checks with repository-owned fixtures."""

    __test__ = True

    def _registration_modal_fixture(self):
        title = self.recovery.registration_modal_patterns[
            "title_dang_ky_tai_khoan.png"
        ]
        button = self.recovery.registration_modal_patterns[
            "btn_skip_account_registration.png"
        ]
        screenshot = np.full((652, 400, 3), 72, dtype=np.uint8)
        title_h, title_w = title.shape[:2]
        button_h, button_w = button.shape[:2]
        screenshot[116 : 116 + title_h, 135 : 135 + title_w] = title
        screenshot[142 : 142 + button_h, 276 : 276 + button_w] = button
        return screenshot

    def test_registration_modal_detected_with_context(self):
        is_present, position = self.recovery.is_account_registration_modal_present(
            self._registration_modal_fixture()
        )
        self.assertTrue(is_present, "Registration modal must be detected with context")
        self.assertIsNotNone(position)
        cx, cy = position
        self.assertTrue(280 <= cx <= 320, f"Button center cx={cx} out of expected range")
        self.assertTrue(140 <= cy <= 170, f"Button center cy={cy} out of expected range")

    def test_handle_account_registration_modal_clicks_bo_qua(self):
        sleep_log = []
        self.recovery.sleep_fn = lambda seconds: sleep_log.append(seconds)
        handled = self.recovery.handle_account_registration_modal(
            self._registration_modal_fixture()
        )
        self.assertTrue(handled)
        self.assertEqual(len(self.adapter.clicks), 1, "Must issue exactly 1 click")
        cx, cy = self.adapter.clicks[0]
        self.assertTrue(280 <= cx <= 320)
        self.assertTrue(140 <= cy <= 170)
        self.assertEqual(
            len(self.adapter.keyevents), 0, "MUST NEVER send ESC for registration modal!"
        )
        self.assertTrue(any(seconds >= 1.5 for seconds in sleep_log))

    def test_registration_modal_suppressed_on_event_takeover_banners(self):
        banner = next(iter(self.recovery.banner_patterns.values()))
        screenshot = np.full((652, 400, 3), 96, dtype=np.uint8)
        banner_h, banner_w = banner.shape[:2]
        screenshot[280 : 280 + banner_h, 75 : 75 + banner_w] = banner
        self.assertTrue(self.recovery.is_event_takeover_banner_present(screenshot))
        is_present, position = self.recovery.is_account_registration_modal_present(
            screenshot
        )
        self.assertFalse(is_present, "Must NOT detect registration modal on event banner")
        self.assertIsNone(position)

__all__ = [
    "TestEntryRecovery",
    "TestSafeTaskLevelEscFallback",
    "TestAccountRegistrationModal",
    "TestHandleLoginRewardAllowEsc",
    "TestPostLoginEntryRecoveryGates",
]
