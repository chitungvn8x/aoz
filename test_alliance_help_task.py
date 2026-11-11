"""
test_alliance_help_task.py - Unit test suite for AllianceHelpTask.

Tests offline functionality, ADR-0005 contract compliance, safety rules,
and fail-closed behavior using mock adapters and mock entry recovery:
  1. Happy path: badge present -> click -> badge disappears -> SUCCESS (ALL_HELPED)
  2. No badge path: badge absent -> finishes immediately -> SUCCESS (NO_HELP_NEEDED)
  3. Badge persistent path: badge does not disappear -> retry -> fail-closed (CLICK_FAILED)
  4. SR-AH-003 fallback path: badge persists but fail_closed_on_unresponsive=False -> HELP_SENT
  5. Recovery from WORLD_MAP_READY to MAIN_CITY
  6. Popup dismissal during screen stabilization
  7. ADR-0005 contract facets (config_schema, lifecycle, events, error taxonomy)
  8. Cancellation handling
"""

import threading
import time
import unittest
import re
from unittest.mock import MagicMock, call
import numpy as np

from alliance_help_task import (
    AllianceHelpConfig,
    AllianceHelpErrorCode,
    AllianceHelpEventType,
    AllianceHelpResult,
    AllianceHelpState,
    AllianceHelpTask,
    AllianceHelpTaskResult,
)
from entry_recovery import EntryState


class MockAdapter:
    """Mock LDPlayer adapter simulating clicks and touch events."""

    def __init__(self, raise_on_click: bool = False):
        self.clicks = []
        self.raise_on_click = raise_on_click

    def click(self, x: int, y: int) -> None:
        if self.raise_on_click:
            raise RuntimeError("LDPlayer adb touch dispatch failed")
        self.clicks.append((x, y))


class TestAllianceHelpTask(unittest.TestCase):
    """Comprehensive offline unit test suite for AllianceHelpTask."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.mock_recovery = MagicMock()

        # Resolution 400x652 (standard LDPlayer resolution in tests)
        self.screen_height = 652
        self.screen_width = 400
        self.clean_screen = np.zeros((self.screen_height, self.screen_width, 3), dtype=np.uint8)

        # Synthetic pattern representing badge_alliance_help (28x31 BGR)
        self.badge_pattern = np.full((31, 28, 3), 180, dtype=np.uint8)
        self.badge_pattern[5:25, 5:23] = [0, 200, 255]  # Distinctive golden/handshake color

        # Screen with badge placed at ref_box ((0.73, 0.8497), (0.8, 0.8972))
        self.screen_with_badge = np.zeros((self.screen_height, self.screen_width, 3), dtype=np.uint8)
        x1 = int(0.73 * self.screen_width)
        y1 = int(0.8497 * self.screen_height)
        self.screen_with_badge[y1 : y1 + 31, x1 : x1 + 28] = self.badge_pattern

        # Default recovery behavior: already at clean MAIN_CITY
        self.mock_recovery.capture_screenshot.return_value = self.clean_screen
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        self.mock_recovery.find_close_x_button.return_value = None
        self.mock_recovery.handle_login_reward_or_modal.return_value = False

        self.config = AllianceHelpConfig(
            max_stabilize_attempts=3,
            post_click_delay_s=0.01,
            max_verify_attempts=2,
            verify_poll_interval_s=0.01,
            max_click_retries=2,
            fail_closed_on_unresponsive=True,
            timeout_s=5.0,
            custom_badge_pattern=self.badge_pattern,
            custom_ref_box=((0.73, 0.8497), (0.8, 0.8972)),
        )

    def test_help_needed_happy_path(self):
        """Scenario 1: Badge present -> click -> badge disappears -> ALL_HELPED (SUCCESS)."""
        # Step 1-3: screen has badge; Step 5 (verification): badge dismissed (clean screen)
        self.mock_recovery.capture_screenshot.side_effect = [
            self.clean_screen,        # stabilization check
            self.screen_with_badge,   # scanning badge -> detected!
            self.clean_screen,        # verification -> badge gone!
        ]

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.ALL_HELPED)
        self.assertEqual(len(self.adapter.clicks), 1)
        # Expected click coordinate at center of ref_box
        click_x, click_y = self.adapter.clicks[0]
        self.assertTrue(290 <= click_x <= 322)
        self.assertTrue(550 <= click_y <= 590)

        # ADR-0005 contract assertions
        status = task.status()
        self.assertEqual(status["state"], AllianceHelpState.COMPLETE.value)
        self.assertEqual(status["result"], AllianceHelpResult.ALL_HELPED.value)
        self.assertEqual(status["lifecycle"], "COMPLETED")
        self.assertFalse(task.is_running())
        self.assertTrue(task.last_result().success)

    def test_no_help_needed_fast_exit(self):
        """Scenario 2: No badge present -> immediate clean exit with NO_HELP_NEEDED (SUCCESS)."""
        # Screen is always clean, no badge present
        self.mock_recovery.capture_screenshot.return_value = self.clean_screen

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.NO_HELP_NEEDED)
        self.assertEqual(len(self.adapter.clicks), 0)  # Zero clicks dispatched
        self.assertEqual(task.status()["state"], AllianceHelpState.COMPLETE.value)
        self.assertEqual(task.status()["lifecycle"], "COMPLETED")
        self.assertTrue(task.last_result().success)

    def test_persistent_badge_fail_closed(self):
        """Scenario 3: Badge present -> clicked -> badge persists -> retried -> fail-closed (CLICK_FAILED)."""
        # Screen always has badge (simulating unresponsive click or network stall)
        self.mock_recovery.capture_screenshot.return_value = self.screen_with_badge

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.CLICK_FAILED)
        # Max retries was 2, so exactly 2 clicks dispatched before fail-closed
        self.assertEqual(len(self.adapter.clicks), 2)

        status = task.status()
        self.assertEqual(status["state"], AllianceHelpState.FAILED.value)
        self.assertEqual(status["result"], AllianceHelpResult.CLICK_FAILED.value)
        self.assertEqual(status["lifecycle"], "FAILED")
        self.assertEqual(status["error_code"], AllianceHelpErrorCode.ERR_AH_CLICK_FAILED.value)
        self.assertFalse(task.last_result().success)

    def test_persistent_badge_warn_per_sr_ah_003(self):
        """Scenario 4: When fail_closed_on_unresponsive=False, terminate cleanly with HELP_SENT per SR-AH-003."""
        self.config.fail_closed_on_unresponsive = False
        self.mock_recovery.capture_screenshot.return_value = self.screen_with_badge

        events = []
        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=events.append,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.HELP_SENT)
        self.assertEqual(task.status()["lifecycle"], "COMPLETED")
        self.assertTrue(task.last_result().success)
        # Verify WARNING event was emitted per SR-AH-003
        warning_events = [e for e in events if e.get("event_type") == AllianceHelpEventType.WARNING.value]
        self.assertTrue(len(warning_events) > 0)

    def test_recovery_from_world_map_to_main_city(self):
        """Scenario 5: Starting at WORLD_MAP_READY, recovers to MAIN_CITY then scans badge."""
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.capture_screenshot.return_value = self.clean_screen

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.NO_HELP_NEEDED)
        self.mock_recovery.ensure_entry_state.assert_called_with(target_state=EntryState.MAIN_CITY)

    def test_entry_state_invalid_fail_closed(self):
        """Scenario 6: Unable to reach MAIN_CITY -> fail-closed with ERR-AH-ENTRY_STATE_INVALID."""
        self.mock_recovery.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.ENTRY_STATE_INVALID)
        self.assertEqual(task.status()["lifecycle"], "FAILED")
        self.assertEqual(task.status()["error_code"], AllianceHelpErrorCode.ERR_AH_ENTRY_STATE_INVALID.value)

    def test_screen_stabilization_dismiss_modal_and_close_x(self):
        """Scenario 7: Closes promotional popups and modal banners before scanning badge."""
        self.mock_recovery.handle_login_reward_or_modal.side_effect = [True, False, False, False]
        self.mock_recovery.find_close_x_button.side_effect = [(360, 120), None, None, None]
        self.mock_recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.04)
        self.mock_recovery.capture_screenshot.return_value = self.clean_screen

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.NO_HELP_NEEDED)
        self.mock_recovery.click.assert_called_with(360, 120)

    def test_adr0005_contract_and_events(self):
        """Scenario 8: Full validation of ADR-0005 programmatic integration facets."""
        # 1. Config schema facet
        schema = AllianceHelpTask.config_schema()
        self.assertIn("max_stabilize_attempts", schema)
        self.assertIn("post_click_delay_s", schema)
        self.assertIn("max_verify_attempts", schema)

        # 2. Lifecycle transitions & event dispatch
        events_received = []
        progress_calls = []
        state_changes = []

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=events_received.append,
            on_progress=lambda s, m: progress_calls.append((s, m)),
            on_state_change=lambda f, t: state_changes.append((f, t)),
        )

        self.assertEqual(task.lifecycle_state, "CREATED")
        result = task.run()

        self.assertEqual(result, AllianceHelpResult.NO_HELP_NEEDED)
        self.assertEqual(task.lifecycle_state, "COMPLETED")
        self.assertGreater(len(events_received), 0)
        self.assertGreater(len(progress_calls), 0)
        self.assertGreater(len(state_changes), 0)

        # Verify completed event structure
        completed_events = [e for e in events_received if e.get("event_type") == AllianceHelpEventType.COMPLETED.value]
        self.assertEqual(len(completed_events), 1)
        self.assertTrue(completed_events[0]["success"])

    def test_cancellation_during_run(self):
        """Scenario 9: Cancellation requested -> halts gracefully with CANCELLED."""
        cancel_token = threading.Event()
        cancel_token.set()  # Already cancelled

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run(cancel_token=cancel_token)

        self.assertEqual(result, AllianceHelpResult.CANCELLED)
        self.assertEqual(task.status()["lifecycle"], "CANCELLED")
        self.assertEqual(task.status()["error_code"], AllianceHelpErrorCode.ERR_AH_CANCELLED.value)

    def test_stabilization_uses_bounded_recovery_without_blind_click_or_esc(self):
        """Unknown stabilization state uses one bounded recovery attempt only."""
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 1.0)
        self.mock_recovery.capture_screenshot.return_value = self.clean_screen

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.NO_HELP_NEEDED)
        self.mock_recovery.ensure_entry_state.assert_any_call(
            EntryState.MAIN_CITY, max_attempts=1
        )
        self.mock_recovery.click.assert_not_called()
        self.mock_recovery.press_esc.assert_not_called()
        self.assertNotIn((350, 400), self.adapter.clicks)

    def test_note10_badge_roi_is_bottom_anchored(self):
        """A 400x822 phone searches the bottom-HUD badge at its shifted Y position."""
        phone_height = 822
        phone_clean = np.zeros((phone_height, self.screen_width, 3), dtype=np.uint8)
        phone_with_badge = phone_clean.copy()
        x1 = int(0.73 * self.screen_width)
        baseline_y1 = int(0.8497 * 652)
        y1 = phone_height - (652 - baseline_y1)
        phone_with_badge[y1 : y1 + 31, x1 : x1 + 28] = self.badge_pattern
        self.mock_recovery.capture_screenshot.side_effect = [
            phone_clean,
            phone_with_badge,
            phone_clean,
        ]

        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceHelpResult.ALL_HELPED)
        self.assertEqual(len(self.adapter.clicks), 1)
        click_x, click_y = self.adapter.clicks[0]
        self.assertTrue(290 <= click_x <= 322)
        self.assertTrue(724 <= click_y <= 754)

    def test_zero_spending_and_adr0005_result_taxonomy(self):
        """Only the detected free Help badge is clicked; telemetry uses ERR-AH-* codes."""
        self.mock_recovery.capture_screenshot.side_effect = [
            self.clean_screen,
            self.screen_with_badge,
            self.clean_screen,
        ]
        task = AllianceHelpTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()
        structured = task.last_result()
        status = task.status()

        self.assertEqual(result, AllianceHelpResult.ALL_HELPED)
        self.assertEqual(len(self.adapter.clicks), 1)
        self.assertEqual(status["last_result"], structured.as_dict())
        self.assertIsNone(status["error_code"])
        for error_code in AllianceHelpErrorCode:
            self.assertRegex(error_code.value, re.compile(r"^ERR-AH-[A-Z0-9_-]+$"))


if __name__ == "__main__":
    unittest.main()
