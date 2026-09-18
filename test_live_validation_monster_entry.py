"""
Offline Unit Tests for MonsterTask Live Entry Validation Utility

Verifies:
- Safety auditor bounds (clicks, swipes, keys)
- Fail-closed behavior on invalid entry state
- Correct handling of Branch A (generic search) and Branch B (remembered tab)
"""

import unittest
from unittest.mock import MagicMock, patch
import numpy as np

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from live_validation_monster_entry import (
    SafetyAuditedMonsterAdapter,
    MonsterEntrySafetyViolation,
    MonsterEntryReport,
    run_controlled_monster_entry
)
from monster_task import MonsterGameState


class MockBaseAdapter:
    def __init__(self):
        self._hwnd = 12345
        self.clicks = []
        self.swipes = []
        self.keys = []
        self.game_area_shape = (652, 400, 3)

    def capture_game_area(self):
        return np.zeros(self.game_area_shape, dtype=np.uint8)

    def game_to_screen(self, gx, gy):
        return (gx + 100, gy + 100)

    def click(self, x, y):
        self.clicks.append((x, y))

    def swipe(self, x1, y1, x2, y2):
        self.swipes.append((x1, y1, x2, y2))

    def send_key(self, key):
        self.keys.append(key)


class TestSafetyAuditedMonsterAdapter(unittest.TestCase):

    def setUp(self):
        self.base = MockBaseAdapter()
        self.adapter = SafetyAuditedMonsterAdapter(self.base)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    @patch("ctypes.windll.user32.SetCursorPos")
    @patch("ctypes.windll.user32.mouse_event")
    @patch("time.sleep")
    def test_clicks_within_budget(self, mock_sleep, mock_me, mock_scp, mock_sfw):
        self.adapter.click(10, 20)
        self.adapter.click(30, 40)
        self.adapter.click(50, 60)
        self.assertEqual(len(self.adapter.clicks), 3)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    @patch("ctypes.windll.user32.SetCursorPos")
    @patch("ctypes.windll.user32.mouse_event")
    @patch("time.sleep")
    def test_clicks_exceeding_budget_raises(self, mock_sleep, mock_me, mock_scp, mock_sfw):
        self.adapter.click(10, 20)
        self.adapter.click(30, 40)
        self.adapter.click(50, 60)
        with self.assertRaises(MonsterEntrySafetyViolation):
            self.adapter.click(70, 80)

    def test_swipes_within_budget(self):
        self.adapter.swipe(300, 500, 100, 500)
        self.adapter.swipe(300, 500, 100, 500)
        self.assertEqual(len(self.adapter.swipes), 2)

    def test_swipes_exceeding_budget_raises(self):
        self.adapter.swipe(300, 500, 100, 500)
        self.adapter.swipe(300, 500, 100, 500)
        with self.assertRaises(MonsterEntrySafetyViolation):
            self.adapter.swipe(300, 500, 100, 500)

    def test_esc_within_budget(self):
        self.adapter.send_key("{ESC}")
        self.adapter.send_key("{ESC}")
        self.assertEqual(len(self.adapter.keys), 2)

    def test_esc_exceeding_budget_raises(self):
        self.adapter.send_key("{ESC}")
        self.adapter.send_key("{ESC}")
        with self.assertRaises(MonsterEntrySafetyViolation):
            self.adapter.send_key("{ESC}")

    def test_non_esc_key_raises(self):
        with self.assertRaises(MonsterEntrySafetyViolation):
            self.adapter.send_key("{ENTER}")


class TestControlledMonsterEntryFlow(unittest.TestCase):

    def setUp(self):
        self.base = MockBaseAdapter()

    @patch("monster_task.MonsterTask._detect_state")
    @patch("cv2.imwrite")
    def test_invalid_entry_state_fails_closed(self, mock_imwrite, mock_detect):
        mock_detect.return_value = (MonsterGameState.MAIN_CITY, 0.0)
        code = run_controlled_monster_entry(self.base)
        self.assertEqual(code, 1)

    @patch("monster_task.MonsterTask._detect_state")
    @patch("monster_task.MonsterTask._open_resource_search")
    @patch("monster_task.MonsterTask._verify_monster_search_base")
    @patch("cv2.imwrite")
    @patch("time.sleep")
    def test_branch_b_remembered_tab_success(
        self, mock_sleep, mock_imwrite, mock_verify_msb, mock_open_rs, mock_detect
    ):
        mock_detect.side_effect = [
            (MonsterGameState.WORLD_MAP_READY, 0.0),  # Step 1 entry
            (MonsterGameState.WORLD_MAP_READY, 0.0),  # Step 5 post recovery
        ]
        mock_open_rs.return_value = (True, MonsterGameState.MONSTER_SEARCH_BASE)
        mock_verify_msb.return_value = (True, 0.05)

        code = run_controlled_monster_entry(self.base)
        self.assertEqual(code, 0)
        # Verify 1 ESC was sent for clean recovery
        self.assertEqual(len(self.base.keys), 1)
        self.assertEqual(self.base.keys[0], "{ESC}")


if __name__ == "__main__":
    unittest.main()
