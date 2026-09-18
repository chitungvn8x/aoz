"""
Tests for MonsterTask Controlled Live Search & Found Validation Utility (Slice 2)

Covers:
    1. SafetyAuditedMonsterSearchAdapter constraints (clicks, swipes, ESCs, android inputs)
    2. Non-ESC keys rejected
    3. Dry-run mode verification
    4. Controlled search flow from MONSTER_SEARCH_BASE to MONSTER_SEARCH_FOUND
    5. Controlled search flow from WORLD_MAP_READY through entry to MONSTER_SEARCH_FOUND
    6. Invalid entry state fail-closed (BLOCKED)
"""

import unittest
from unittest.mock import MagicMock, patch
import numpy as np
import cv2

from monster_task import MonsterGameState, MonsterResult
from live_validation_monster_search import (
    SafetyAuditedMonsterSearchAdapter,
    MonsterSearchSafetyViolation,
    MonsterSearchReport,
    run_controlled_monster_search,
)


class MockBaseAdapter:
    """Mock base adapter simulating LDPlayerAdapter."""

    def __init__(self, hwnd=12345):
        self._hwnd = hwnd
        self.clicks = []
        self.swipes = []
        self.keys = []
        self.android_long_presses = []
        self.android_texts = []
        self.android_keyevents = []

    def capture_game_area(self):
        # 400x652 blank frame
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def game_to_screen(self, gx, gy):
        return gx, gy

    def click(self, x, y):
        self.clicks.append((x, y))

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        self.swipes.append((x1, y1, x2, y2))

    def send_key(self, key):
        self.keys.append(key)

    def android_long_press(self, x, y, duration_ms=1500):
        self.android_long_presses.append((x, y, duration_ms))
        return True

    def android_input_text(self, text):
        self.android_texts.append(text)
        return True

    def android_keyevent(self, keycode):
        self.android_keyevents.append(keycode)
        return True


class TestMonsterSearchSafetyAdapter(unittest.TestCase):
    """Test safety constraints on SafetyAuditedMonsterSearchAdapter."""

    def setUp(self):
        self.mock_base = MockBaseAdapter()
        self.adapter = SafetyAuditedMonsterSearchAdapter(self.mock_base)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    @patch("ctypes.windll.user32.SetCursorPos")
    @patch("ctypes.windll.user32.mouse_event")
    def test_click_ceiling(self, mock_mouse, mock_pos, mock_fg):
        # Max clicks = 4
        for i in range(4):
            self.adapter.click(10, 20)
        self.assertEqual(len(self.adapter.clicks), 4)

        with self.assertRaises(MonsterSearchSafetyViolation):
            self.adapter.click(10, 20)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    def test_swipe_ceiling(self, mock_fg):
        # Max swipes = 2
        for i in range(2):
            self.adapter.swipe(300, 500, 100, 500)
        self.assertEqual(len(self.adapter.swipes), 2)

        with self.assertRaises(MonsterSearchSafetyViolation):
            self.adapter.swipe(300, 500, 100, 500)

    def test_esc_ceiling(self):
        # Max ESCs = 2
        for i in range(2):
            self.adapter.send_key("{ESC}")
        self.assertEqual(len(self.adapter.keys), 2)

        with self.assertRaises(MonsterSearchSafetyViolation):
            self.adapter.send_key("{ESC}")

    def test_forbidden_key_rejected(self):
        with self.assertRaises(MonsterSearchSafetyViolation):
            self.adapter.send_key("{ENTER}")

        with self.assertRaises(MonsterSearchSafetyViolation):
            self.adapter.send_key("A")

    def test_android_input_ceiling(self):
        self.adapter.android_input_text("8")
        self.assertEqual(len(self.adapter.android_inputs), 1)

        with self.assertRaises(MonsterSearchSafetyViolation):
            self.adapter.android_input_text("9")


class TestRunControlledMonsterSearch(unittest.TestCase):
    """Test controlled execution logic and transitions."""

    @patch("ctypes.windll.user32.SetForegroundWindow")
    @patch("ctypes.windll.user32.SetCursorPos")
    @patch("ctypes.windll.user32.mouse_event")
    @patch("live_validation_monster_search.MonsterTask._detect_state")
    @patch("live_validation_monster_search.MonsterTask._set_level")
    @patch("live_validation_monster_search.MonsterTask._scan_level")
    def test_successful_search_from_base(self, mock_scan, mock_set_level, mock_detect, mock_mouse, mock_pos, mock_fg):
        mock_base = MockBaseAdapter()
        # Step 1: MONSTER_SEARCH_BASE, Step 5 recovery: WORLD_MAP_READY
        mock_detect.side_effect = [
            (MonsterGameState.MONSTER_SEARCH_BASE, 0.05),
            (MonsterGameState.WORLD_MAP_READY, 0.05),
        ]
        mock_set_level.return_value = True
        mock_scan.return_value = (MonsterGameState.MONSTER_SEARCH_FOUND, 0.03)

        exit_code = run_controlled_monster_search(mock_base, target_level=8, dry_run=False)
        self.assertEqual(exit_code, 0)
        mock_set_level.assert_called_once_with(8)
        mock_scan.assert_called_once()
        self.assertIn("{ESC}", mock_base.keys)

    @patch("live_validation_monster_search.MonsterTask._detect_state")
    def test_invalid_entry_state_blocked(self, mock_detect):
        mock_base = MockBaseAdapter()
        mock_detect.return_value = (MonsterGameState.UNKNOWN, 1.0)

        exit_code = run_controlled_monster_search(mock_base, target_level=8, dry_run=False)
        self.assertEqual(exit_code, 4)

    @patch("live_validation_monster_search.MonsterTask._detect_state")
    def test_dry_run_from_base(self, mock_detect):
        mock_base = MockBaseAdapter()
        mock_detect.return_value = (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)

        exit_code = run_controlled_monster_search(mock_base, target_level=8, dry_run=True)
        self.assertEqual(exit_code, 0)
        self.assertEqual(len(mock_base.clicks), 0)


if __name__ == "__main__":
    unittest.main()
