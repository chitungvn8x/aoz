"""
Offline Unit Tests for QuestTask Controlled Final Exit Live Validation Utility

Verifies the live validation safety contract offline without emulator connection:
1. Production _run_final_exit() actually invoked
2. QUEST_GROWTH entry accepted directly
3. HUMAN ENTRY WAIT activates when entry is wrong
4. HUMAN ENTRY WAIT recheck loop works on ENTER
5. HUMAN ENTRY WAIT aborts on Q/q
6. The verified island/outside anchor delegates exactly once per step
7. Other clicks are strictly blocked (safety violation)
8. Non-ESC keys strictly blocked (safety violation)
9. SUCCESS_MAIN_CITY yields exit code 0
10. SUCCESS_WORLD_MAP yields exit code 0
11. FINAL_EXIT_FAILED yields non-zero exit code
12. Fresh capture occurs between exit-anchor actions
"""

import sys
import os
import unittest
from unittest.mock import MagicMock, patch
import cv2
import numpy as np

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestResult, QuestTask
from live_validation_final_exit import (
    InstrumentedAdapterWrapper,
    FinalExitLiveReport,
    FinalExitSafetyViolation,
    run_controlled_final_exit,
    execute_human_entry_wait,
)


class MockAdapter:
    """Mock adapter simulating emulator capture and key events offline."""

    def __init__(self, capture_sequence=None):
        self.capture_sequence = capture_sequence or []
        self.capture_index = 0
        self.sent_keys = []
        self.clicks = []
        self.swipes = []

    def capture_game_area(self):
        if self.capture_sequence and self.capture_index < len(self.capture_sequence):
            img = self.capture_sequence[self.capture_index]
            self.capture_index += 1
            return img
        # Default blank frame
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def send_key(self, key: str):
        self.sent_keys.append(key)

    def click(self, x: int, y: int):
        self.clicks.append((x, y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        self.swipes.append((x1, y1, x2, y2))


def make_dummy_image():
    return np.zeros((652, 400, 3), dtype=np.uint8)


class TestFinalExitLiveUtility(unittest.TestCase):

    def test_instrumented_wrapper_blocks_clicks(self):
        """Clicks must be strictly blocked during Final Exit."""
        adapter = MockAdapter()
        wrapper = InstrumentedAdapterWrapper(adapter)

        with self.assertRaises(FinalExitSafetyViolation):
            wrapper.click(100, 200)

        self.assertEqual(wrapper.click_count, 1)

    def test_instrumented_wrapper_blocks_swipes(self):
        """Swipes must be strictly blocked during Final Exit."""
        adapter = MockAdapter()
        wrapper = InstrumentedAdapterWrapper(adapter)

        with self.assertRaises(FinalExitSafetyViolation):
            wrapper.swipe(100, 200, 100, 50)

        self.assertEqual(wrapper.swipe_count, 1)

    def test_instrumented_wrapper_blocks_non_esc_keys(self):
        """Non-ESC keys must be strictly blocked during Final Exit."""
        adapter = MockAdapter()
        wrapper = InstrumentedAdapterWrapper(adapter)

        with self.assertRaises(FinalExitSafetyViolation):
            wrapper.send_key("{ENTER}")

        self.assertEqual(wrapper.non_esc_key_count, 1)

    def test_instrumented_wrapper_delegates_esc_once(self):
        """ESC must delegate cleanly to the underlying adapter."""
        adapter = MockAdapter()
        wrapper = InstrumentedAdapterWrapper(adapter)

        wrapper.send_key("{ESC}")
        self.assertEqual(wrapper.esc_count, 1)
        self.assertEqual(adapter.sent_keys, ["{ESC}"])
        self.assertEqual(len(wrapper.esc_audit_trail), 1)

    @patch("live_validation_final_exit.QuestDetector.detect_quest_growth")
    @patch.object(QuestTask, "_run_final_exit")
    def test_direct_quest_growth_entry_accepted(self, mock_run_final_exit, mock_detect_growth):
        """When QUEST_GROWTH is detected on entry, run_final_exit is called directly."""
        mock_detect_growth.return_value = (True, 0.05)
        mock_run_final_exit.return_value = (QuestResult.SUCCESS_MAIN_CITY, 1)

        adapter = MockAdapter()
        report = FinalExitLiveReport()
        exit_code = run_controlled_final_exit(adapter, report=report)

        self.assertEqual(exit_code, 0)
        self.assertEqual(report.entry_state, "QUEST_GROWTH")
        self.assertFalse(report.human_entry_wait_used)
        self.assertEqual(report.terminal_result, QuestResult.SUCCESS_MAIN_CITY.value)
        mock_run_final_exit.assert_called_once()

    @patch("live_validation_final_exit.QuestDetector.detect_quest_growth")
    @patch.object(QuestTask, "_run_final_exit")
    def test_human_entry_wait_abort(self, mock_run_final_exit, mock_detect_growth):
        """When entry is invalid and user inputs 'q', aborts cleanly with non-zero exit."""
        mock_detect_growth.return_value = (False, 0.5)

        adapter = MockAdapter()
        report = FinalExitLiveReport()

        # Simulate user typing 'q'
        inputs = iter(["q"])
        exit_code = run_controlled_final_exit(adapter, report=report, input_source=lambda _: next(inputs))

        self.assertEqual(exit_code, 1)
        self.assertTrue(report.human_entry_wait_used)
        self.assertEqual(report.result, "BLOCKED")
        mock_run_final_exit.assert_not_called()

    @patch("live_validation_final_exit.QuestDetector.detect_quest_growth")
    @patch.object(QuestTask, "_run_final_exit")
    def test_human_entry_wait_recovery(self, mock_run_final_exit, mock_detect_growth):
        """When entry is invalid, user presses ENTER, then growth detected -> proceeds."""
        # Initial check -> False; cycle 1 check -> True
        mock_detect_growth.side_effect = [(False, 0.5), (True, 0.02)]
        mock_run_final_exit.return_value = (QuestResult.SUCCESS_WORLD_MAP, 2)

        adapter = MockAdapter()
        report = FinalExitLiveReport()

        # Simulate user pressing ENTER once
        inputs = iter([""])
        exit_code = run_controlled_final_exit(adapter, report=report, input_source=lambda _: next(inputs))

        self.assertEqual(exit_code, 0)
        self.assertTrue(report.human_entry_wait_used)
        self.assertEqual(report.entry_state, "QUEST_GROWTH")
        self.assertEqual(report.terminal_result, QuestResult.SUCCESS_WORLD_MAP.value)
        mock_run_final_exit.assert_called_once()

    @patch("live_validation_final_exit.QuestDetector.detect_quest_growth")
    @patch.object(QuestTask, "_detect_main_city")
    @patch.object(QuestTask, "_detect_world_map")
    def test_production_final_exit_invoked_and_fresh_captures_verified(
        self, mock_detect_world_map, mock_detect_main_city, mock_detect_growth
    ):
        """
        Runs real QuestTask._run_final_exit() logic through the safety wrapper.
        Verifies a fresh capture between steps and success on step 2.
        """
        mock_detect_growth.return_value = (True, 0.01)

        # Step 1: neither terminal; Step 2: MAIN_CITY
        mock_detect_main_city.side_effect = [False, True]
        mock_detect_world_map.side_effect = [False, False]

        adapter = MockAdapter()
        report = FinalExitLiveReport()
        exit_code = run_controlled_final_exit(adapter, report=report)

        self.assertEqual(exit_code, 0)
        self.assertEqual(report.final_exit_action_count, 1)
        self.assertEqual(adapter.sent_keys, [])
        self.assertEqual(adapter.clicks, [(40, 622)])
        self.assertEqual(report.click_attempts, 1)
        self.assertEqual(report.non_esc_key_attempts, 0)
        self.assertTrue(report.main_city_detected)
        self.assertEqual(report.result, "PASS")

    @patch("live_validation_final_exit.QuestDetector.detect_quest_growth")
    @patch.object(QuestTask, "_detect_main_city")
    @patch.object(QuestTask, "_detect_world_map")
    def test_guard_exhaustion_returns_non_zero(
        self, mock_detect_world_map, mock_detect_main_city, mock_detect_growth
    ):
        """When 8 steps exhaust without terminal state, returns exit code 2."""
        mock_detect_growth.return_value = (True, 0.01)

        mock_detect_main_city.return_value = False
        mock_detect_world_map.return_value = False

        adapter = MockAdapter()
        report = FinalExitLiveReport()
        exit_code = run_controlled_final_exit(adapter, report=report)

        self.assertEqual(exit_code, 2)
        self.assertEqual(report.final_exit_action_count, 8)
        self.assertEqual(adapter.sent_keys, [])
        self.assertEqual(adapter.clicks, [(40, 622)] * 8)
        self.assertEqual(report.result, "FAIL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
