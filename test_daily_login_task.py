"""
test_daily_login_task.py - Comprehensive Unit Test Suite for DailyLoginTask.

Tests offline functionality, ADR-0005 contract compliance, safety invariants,
and error handling using mock adapters and mock entry recovery:
  1. Modal detected -> claim button clicked -> congrats dismissed -> recovered to MAIN_CITY.
  2. Modal absent -> timeout reached -> inferred already claimed -> SKIPPED (ALREADY_CLAIMED).
  3. Cancellation token handling (pre-flight and during run).
  4. Timeout handling and error code taxonomy (ERR-DL-*).
  5. Claim click failure when button missing from modal.
  6. Recovery failure when screen fails to return to MAIN_CITY.
  7. ADR-0005 contract compliance (lifecycle states, event emission, config schema, status dict).
"""

import os
import sys
import time
import unittest
from unittest.mock import MagicMock, call

import numpy as np

# Ensure import works from both worktree and artifact path
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, "D:/Automation AI Tool/AOZ_DAILY_LOGIN")

from daily_login_task import (
    DailyLoginConfig,
    DailyLoginErrorCode,
    DailyLoginEventType,
    DailyLoginResult,
    DailyLoginState,
    DailyLoginTask,
    DailyLoginTaskResult,
    LandmarkPattern,
)
from entry_recovery import EntryState


class MockAdapter:
    """Mock LDPlayer adapter recording clicks, keys, and commands."""

    def __init__(self):
        self.clicks = []
        self.keys = []
        self.keyevents = []

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def android_keyevent(self, keycode: int) -> None:
        self.keyevents.append(keycode)

    def send_key(self, key: str) -> None:
        self.keys.append(key)


class TestDailyLoginTask(unittest.TestCase):
    """Test suite covering all functional scenarios and application contract facets."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.mock_recovery = MagicMock()
        self.dummy_screen = np.zeros((652, 400, 3), dtype=np.uint8)

        # Default recovery behavior: at MAIN_CITY
        self.mock_recovery.capture_screenshot.return_value = self.dummy_screen
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        self.mock_recovery.find_close_x_button.return_value = None

        self.config = DailyLoginConfig(
            timeout_s=5.0,
            modal_timeout_s=0.5,
            poll_interval_s=0.01,
            max_dismiss_attempts=3,
            max_recovery_attempts=3,
        )

    def _setup_mock_landmarks(self, task: DailyLoginTask, modal_found: bool = True):
        """Mock landmark match methods for deterministic unit testing."""
        if modal_found:
            # header matches, claim button matches at (200, 520), congrats matches at (200, 180)
            task.header_daily_login.match = MagicMock(return_value=(True, 0.04, (200, 240)))
            task.btn_daily_claim.match = MagicMock(return_value=(True, 0.03, (200, 520)))
            task.header_congrats.match = MagicMock(return_value=(True, 0.05, (200, 180)))
        else:
            task.header_daily_login.match = MagicMock(return_value=(False, 0.8, None))
            task.btn_daily_claim.match = MagicMock(return_value=(False, 0.8, None))
            task.header_congrats.match = MagicMock(return_value=(False, 0.8, None))

    def test_happy_path_claim_reward_success(self):
        """Scenario 1: Modal appears -> claim button clicked -> ESC congrats -> recovered to MAIN_CITY."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task, modal_found=True)

        result = task.run()

        self.assertEqual(result, DailyLoginResult.SUCCESS)
        self.assertEqual(task.status()["state"], DailyLoginState.COMPLETE.value)
        self.assertEqual(task.status()["result"], DailyLoginResult.SUCCESS.value)
        self.assertEqual(task.status()["lifecycle"], "COMPLETED")
        self.assertFalse(task.is_running())

        # Verify claim button was clicked at (200, 520)
        self.mock_recovery.click.assert_any_call(200, 520)

        # Verify neutral tap was executed to dismiss congratulations (zero blind ESC)
        self.mock_recovery.click.assert_any_call(200, 500)

        # Verify last_result
        last_res = task.last_result()
        self.assertIsNotNone(last_res)
        self.assertTrue(last_res.success)
        self.assertEqual(last_res.result_type, DailyLoginResult.SUCCESS.value)
        self.assertIsNone(last_res.error_code)

    def test_modal_not_found_skipped_already_claimed(self):
        """Scenario 2: Modal not found after timeout -> inferred as ALREADY_CLAIMED (SKIPPED)."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task, modal_found=False)

        result = task.run()

        self.assertEqual(result, DailyLoginResult.ALREADY_CLAIMED)
        self.assertEqual(task.status()["state"], DailyLoginState.COMPLETE.value)
        self.assertEqual(task.status()["result"], DailyLoginResult.ALREADY_CLAIMED.value)
        self.assertEqual(task.status()["lifecycle"], "COMPLETED")

        # Zero claim clicks performed
        self.mock_recovery.click.assert_not_called()

        # Verified return to MAIN_CITY
        self.mock_recovery.ensure_entry_state.assert_called_once_with(
            target_state=EntryState.MAIN_CITY,
            max_attempts=self.config.max_recovery_attempts,
            allow_esc=False,
        )

        # Structured result marked success=True (as skip is a valid terminal outcome)
        last_res = task.last_result()
        self.assertIsNotNone(last_res)
        self.assertTrue(last_res.success)
        self.assertEqual(last_res.result_type, DailyLoginResult.ALREADY_CLAIMED.value)
        self.assertIsNone(last_res.error_code)

    def test_modal_not_found_clears_popup_if_present(self):
        """Scenario 2b: Modal absent but promotional popup present -> Close X clicked."""
        self.mock_recovery.find_close_x_button.return_value = (350, 110)

        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task, modal_found=False)

        result = task.run()

        self.assertEqual(result, DailyLoginResult.ALREADY_CLAIMED)
        self.mock_recovery.click.assert_called_once_with(350, 110)

    def test_preflight_cancellation_token(self):
        """Scenario 3a: Pre-flight cancellation token terminates with CANCELLED."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run(cancel_token=lambda: True)

        self.assertEqual(result, DailyLoginResult.CANCELLED)
        self.assertEqual(task.status()["lifecycle"], "CANCELLED")
        self.assertEqual(
            task.status()["error_code"], DailyLoginErrorCode.ERR_DL_CANCELLED.value
        )
        last_res = task.last_result()
        self.assertFalse(last_res.success)
        self.assertEqual(last_res.error_code, DailyLoginErrorCode.ERR_DL_CANCELLED.value)

    def test_explicit_cancel_call(self):
        """Scenario 3b: cancel() method call signals cancellation."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        task.cancel()

        result = task.run()
        self.assertEqual(result, DailyLoginResult.CANCELLED)
        self.assertEqual(task.status()["lifecycle"], "CANCELLED")

    def test_claim_button_missing_fails_closed(self):
        """Scenario 4: Modal header detected but claim button missing -> CLAIM_CLICK_FAILED."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        # Header is detected, but claim button is NOT detected
        task.header_daily_login.match = MagicMock(return_value=(True, 0.05, (200, 240)))
        task.btn_daily_claim.match = MagicMock(return_value=(False, 0.8, None))

        result = task.run()

        self.assertEqual(result, DailyLoginResult.CLAIM_CLICK_FAILED)
        self.assertEqual(task.status()["lifecycle"], "FAILED")
        self.assertEqual(
            task.status()["error_code"], DailyLoginErrorCode.ERR_DL_CLAIM_CLICK_FAILED.value
        )
        self.assertRegex(task.status()["error_code"], r"^ERR-DL-[A-Z0-9_-]+$")

    def test_recovery_to_main_city_failed(self):
        """Scenario 5: Post-claim recovery fails to restore MAIN_CITY -> ENTRY_RECOVERY_FAILED."""
        # Detect state returns UNKNOWN even after recovery attempts
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 0.9)
        self.mock_recovery.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)

        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task, modal_found=True)

        result = task.run()

        self.assertEqual(result, DailyLoginResult.ENTRY_RECOVERY_FAILED)
        self.assertEqual(task.status()["lifecycle"], "FAILED")
        self.assertEqual(
            task.status()["error_code"],
            DailyLoginErrorCode.ERR_DL_ENTRY_RECOVERY_FAILED.value,
        )
        self.assertTrue(task.status()["recoverable"])

    def test_overall_timeout_handling(self):
        """Scenario 6: Overall execution exceeds timeout_s -> TIMEOUT."""
        # Tiny timeout
        timeout_config = DailyLoginConfig(
            timeout_s=0.001,
            modal_timeout_s=10.0,
            poll_interval_s=0.01,
        )
        task = DailyLoginTask(
            adapter=self.adapter,
            config=timeout_config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: time.sleep(0.005),
        )
        task.header_daily_login.match = MagicMock(return_value=(False, 0.8, None))
        task.btn_daily_claim.match = MagicMock(return_value=(False, 0.8, None))

        result = task.run()

        self.assertEqual(result, DailyLoginResult.TIMEOUT)
        self.assertEqual(task.status()["lifecycle"], "FAILED")
        self.assertEqual(
            task.status()["error_code"], DailyLoginErrorCode.ERR_DL_TIMEOUT.value
        )

    def test_technical_exception_handling(self):
        """Scenario 7: Unexpected exception caught and wrapped as TECHNICAL_FAILURE."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        task.header_daily_login.match = MagicMock(side_effect=RuntimeError("Simulated CV crash"))

        result = task.run()

        self.assertEqual(result, DailyLoginResult.TECHNICAL_FAILURE)
        self.assertEqual(task.status()["lifecycle"], "FAILED")
        self.assertEqual(
            task.status()["error_code"], DailyLoginErrorCode.ERR_DL_TECHNICAL_FAILURE.value
        )
        self.assertFalse(task.status()["recoverable"])

    def test_lifecycle_10_states_transitions_audit(self):
        """Scenario 8: ADR-0005 10 standard lifecycle states and transitions recorded in history."""
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task, modal_found=True)

        self.assertEqual(task.lifecycle_state, "CREATED")
        result = task.run()
        self.assertEqual(result, DailyLoginResult.SUCCESS)
        self.assertEqual(task.lifecycle_state, "COMPLETED")

        history = task.status()["lifecycle_history"]
        traversed = [h["to_state"] for h in history]
        self.assertIn("RUNNING", traversed)
        self.assertEqual(traversed[-1], "COMPLETED")

        for entry in history:
            self.assertIn(entry["to_state"], DailyLoginTask._LIFECYCLE)
            self.assertIn(
                entry["to_state"],
                DailyLoginTask._ALLOWED_TRANSITIONS[entry["from_state"]],
            )
            self.assertIn("timestamp", entry)
            self.assertIn("trigger", entry)

    def test_events_emitted_during_execution(self):
        """Scenario 9: Typed application events emitted (STATE_CHANGED, PROGRESS_UPDATED, COMPLETED)."""
        emitted_events = []
        task = DailyLoginTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=lambda e: emitted_events.append(e),
        )
        self._setup_mock_landmarks(task, modal_found=True)

        task.run()

        event_types = [e["event_type"] for e in emitted_events]
        self.assertIn(DailyLoginEventType.STATE_CHANGED.value, event_types)
        self.assertIn(DailyLoginEventType.PROGRESS_UPDATED.value, event_types)
        self.assertIn(DailyLoginEventType.COMPLETED.value, event_types)

    def test_config_schema(self):
        """Scenario 10: config_schema staticmethod exposes required properties."""
        schema = DailyLoginTask.config_schema()
        self.assertIsInstance(schema, dict)
        self.assertIn("timeout_s", schema)
        self.assertIn("modal_timeout_s", schema)
        self.assertIn("poll_interval_s", schema)
        self.assertIn("max_dismiss_attempts", schema)
        self.assertIn("max_recovery_attempts", schema)
        self.assertIn("header_threshold", schema)
        self.assertIn("claim_threshold", schema)
        self.assertIn("congrats_threshold", schema)
        self.assertIn("close_x_threshold", schema)

    def test_true_color_bgr_preservation(self):
        """Scenario 11: SR-DL-001 True-color BGR preservation (native 3-channel BGR matching)."""
        # Create a synthetic 3-channel BGR image
        synthetic_bgr = np.zeros((652, 400, 3), dtype=np.uint8)
        synthetic_bgr[:, :, 0] = 120  # Blue
        synthetic_bgr[:, :, 1] = 60   # Green
        synthetic_bgr[:, :, 2] = 200  # Red

        pattern = LandmarkPattern("header_daily_login_vi", self.config.pattern_dir)
        # Verify match function does not alter image channels or raise
        det, score, _ = pattern.match(synthetic_bgr)
        self.assertIsInstance(det, bool)
        self.assertIsInstance(score, float)
        self.assertEqual(synthetic_bgr.shape[2], 3)


if __name__ == "__main__":
    unittest.main()
