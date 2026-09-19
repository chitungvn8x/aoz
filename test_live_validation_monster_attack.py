"""
Tests for MonsterTask Controlled Live Attack & Formation Validation Utility (Slice 3)

Covers:
    1. SafetyAuditedMonsterAttackAdapter constraints (clicks, swipes, ESCs)
    2. Non-ESC keys rejected
    3. Dry-run mode verification
    4. Controlled attack flow from MONSTER_SEARCH_FOUND to FORMATION screen
    5. Formation screen detection and Set Out button coordinate derivation
    6. Recovery to WORLD_MAP_READY via ESC
    7. Invalid entry state fail-closed (BLOCKED)
    8. Dynamic monster entity coordinate calculation from cyan arrow location
"""

import unittest
from unittest.mock import MagicMock, patch
import numpy as np
import cv2

from monster_task import MonsterGameState, MonsterResult
from live_validation_monster_attack import (
    SafetyAuditedMonsterAttackAdapter,
    MonsterAttackSafetyViolation,
    MonsterAttackReport,
    run_controlled_monster_attack,
    calculate_monster_entity_point,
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


class TestMonsterAttackSafetyAdapter(unittest.TestCase):
    """Test safety constraints on SafetyAuditedMonsterAttackAdapter."""

    def setUp(self):
        self.mock_base = MockBaseAdapter()
        self.adapter = SafetyAuditedMonsterAttackAdapter(self.mock_base)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    @patch("ctypes.windll.user32.SetCursorPos")
    @patch("ctypes.windll.user32.mouse_event")
    def test_click_ceiling(self, mock_mouse, mock_pos, mock_fg):
        # Max clicks = 7
        for i in range(7):
            self.adapter.click(10, 20)
        self.assertEqual(len(self.adapter.clicks), 7)

        with self.assertRaises(MonsterAttackSafetyViolation):
            self.adapter.click(10, 20)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    def test_swipe_ceiling(self, mock_fg):
        # Max swipes = 1
        self.adapter.swipe(300, 500, 100, 500)
        self.assertEqual(len(self.adapter.swipes), 1)

        with self.assertRaises(MonsterAttackSafetyViolation):
            self.adapter.swipe(300, 500, 100, 500)

    def test_esc_ceiling(self):
        # Max ESCs = 4
        for i in range(4):
            self.adapter.send_key("{ESC}")
        self.assertEqual(len(self.adapter.keys), 4)

        with self.assertRaises(MonsterAttackSafetyViolation):
            self.adapter.send_key("{ESC}")

    def test_non_esc_rejected(self):
        with self.assertRaises(MonsterAttackSafetyViolation):
            self.adapter.send_key("ENTER")

        with self.assertRaises(MonsterAttackSafetyViolation):
            self.adapter.send_key("{ENTER}")

        with self.assertRaises(MonsterAttackSafetyViolation):
            self.adapter.send_key(" ")


class TestMonsterAttackCalculations(unittest.TestCase):
    """Test geometric calculations for monster entity click."""

    def test_calculate_monster_entity_point(self):
        # Cyan arrow centered at (195, 265)
        arrow_cx, arrow_cy = 195, 265
        mx, my = calculate_monster_entity_point(arrow_cx, arrow_cy, offset_y=45)
        self.assertEqual(mx, 195)
        self.assertEqual(my, 310)

        # Bounds checking on 400x652 screen
        mx_clamped, my_clamped = calculate_monster_entity_point(395, 640, offset_y=50)
        self.assertLess(mx_clamped, 400)
        self.assertLess(my_clamped, 652)


class TestMonsterAttackFlowOffline(unittest.TestCase):
    """Offline verification of controlled Monster Attack & Formation flow."""

    def setUp(self):
        self.mock_base = MockBaseAdapter()

    def test_dry_run_mode(self):
        adapter = SafetyAuditedMonsterAttackAdapter(self.mock_base)

        with patch("live_validation_monster_attack.MonsterTask") as MockTask:
            mock_task_instance = MockTask.return_value
            mock_task_instance._detect_state.return_value = (MonsterGameState.MONSTER_SEARCH_FOUND, 0.01)
            mock_task_instance.frames = {"world_map_ready": MagicMock()}
            mock_task_instance.castle_frame = MagicMock()

            report = MonsterAttackReport()
            exit_code = run_controlled_monster_attack(
                self.mock_base,
                target_level=8,
                dry_run=True,
                march=False,
                report=report,
            )

            self.assertEqual(exit_code, 0)
            self.assertEqual(report.status, "PASS")
            self.assertEqual(len(report.clicks_used), 0)

    def test_invalid_entry_fail_closed(self):
        report = MonsterAttackReport()

        with patch("live_validation_monster_attack.MonsterTask") as MockTask:
            mock_task_instance = MockTask.return_value
            mock_task_instance._detect_state.return_value = (MonsterGameState.UNKNOWN, 1.0)
            mock_task_instance._ensure_world_map.return_value = (False, MonsterGameState.UNKNOWN)

            exit_code = run_controlled_monster_attack(
                self.mock_base,
                target_level=8,
                dry_run=False,
                march=False,
                report=report,
            )

            self.assertEqual(exit_code, 1)
            self.assertEqual(report.status, "BLOCKED")
            self.assertEqual(len(report.clicks_used), 0)

    @patch("ctypes.windll.user32.SetForegroundWindow")
    @patch("ctypes.windll.user32.SetCursorPos")
    @patch("ctypes.windll.user32.mouse_event")
    def test_controlled_flow_stops_at_formation(self, mock_mouse, mock_pos, mock_fg):
        report = MonsterAttackReport()

        with patch("live_validation_monster_attack.MonsterTask") as MockTask:
            mock_task_instance = MockTask.return_value
            mock_task_instance._detect_state.side_effect = [
                (MonsterGameState.MONSTER_SEARCH_FOUND, 0.008),  # Entry
                (MonsterGameState.WORLD_MAP_READY, 0.05),        # Recovery post-ESC 1
                (MonsterGameState.WORLD_MAP_READY, 0.05),        # Recovery post-ESC 2
                (MonsterGameState.WORLD_MAP_READY, 0.05),        # Final verification
            ]
            mock_task_instance._detect_msf_multimatch.return_value = (True, 0.008)
            mock_task_instance.frames = {
                "world_map_ready": MagicMock(),
                "gather_formation": MagicMock(),
            }
            mock_task_instance.castle_frame = MagicMock()
            mock_task_instance.frames["world_map_ready"].detect.return_value = (True, 0.05)
            mock_task_instance.castle_frame.detect.return_value = (True, 0.08)

            exit_code = run_controlled_monster_attack(
                self.mock_base,
                target_level=8,
                dry_run=False,
                march=False,
                mock_simulation=True,
                report=report,
            )

            self.assertEqual(exit_code, 0)
            self.assertEqual(report.status, "PASS")
            self.assertTrue(report.monster_entity_clicked)
            self.assertTrue(report.attack_button_clicked)
            self.assertTrue(report.formation_verified)
            self.assertFalse(report.set_out_clicked)  # march was False
            self.assertTrue(report.recovery_verified)


if __name__ == "__main__":
    unittest.main()
