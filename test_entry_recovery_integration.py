"""
test_entry_recovery_integration.py - Integration test suite verifying EntryRecovery
behavior when embedded inside MonsterTask and GatherTask.
"""

import unittest
from unittest.mock import MagicMock, patch
import numpy as np

from entry_recovery import EntryRecovery, EntryState
from monster_task import MonsterTask, MonsterConfig, MonsterGameState, MonsterResult
from gather_task import GatherTask, GatherConfig, GameState, GatherResult


class MockEmulatorAdapter:
    """Mock adapter for emulator action logging."""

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

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def screencap(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)


class TestEntryRecoveryIntegration(unittest.TestCase):
    """Verify EntryRecovery integration inside MonsterTask and GatherTask."""

    def setUp(self):
        self.adapter = MockEmulatorAdapter()

    def test_monster_task_ensure_world_map_from_main_city(self):
        """MonsterTask._ensure_world_map transitions from MAIN_CITY to WORLD_MAP_READY."""
        config = MonsterConfig(configured_level=8)
        task = MonsterTask(self.adapter, config=config)
        # Mock _detect_state sequence: MAIN_CITY first, then WORLD_MAP_READY after click
        task._detect_state = MagicMock(side_effect=[
            (MonsterGameState.MAIN_CITY, 0.05),
            (MonsterGameState.WORLD_MAP_READY, 0.02),
        ])
        task._wait_for_state = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))

        success, state = task._ensure_world_map()

        self.assertTrue(success)
        self.assertEqual(state, MonsterGameState.WORLD_MAP_READY)
        self.assertTrue(any(x in [20, 45, 50] and 618 <= y <= 625 for x, y in self.adapter.clicks))

    def test_monster_task_ensure_world_map_from_unknown_modal(self):
        """MonsterTask._ensure_world_map handles modal/ads popup recovery."""
        config = MonsterConfig(configured_level=8)
        task = MonsterTask(self.adapter, config=config)
        # Sequence: UNKNOWN (modal) -> WORLD_MAP_READY after ESC
        task._detect_state = MagicMock(side_effect=[
            (MonsterGameState.UNKNOWN, 1.0),
            (MonsterGameState.WORLD_MAP_READY, 0.02),
        ])

        with patch.object(EntryRecovery, "ensure_entry_state", return_value=(True, EntryState.WORLD_MAP_READY)):
            success, state = task._ensure_world_map()

        self.assertTrue(success)
        self.assertEqual(state, MonsterGameState.WORLD_MAP_READY)

    def test_gather_task_ensure_world_map_from_main_city(self):
        """GatherTask._ensure_world_map transitions from MAIN_CITY to WORLD_MAP_READY."""
        config = GatherConfig(resource_type="farmstead")
        task = GatherTask(self.adapter, config=config)
        task._detect_state = MagicMock(side_effect=[
            GameState.MAIN_CITY,
            GameState.WORLD_MAP_READY,
        ])
        task._wait_for_state = MagicMock(return_value=(True, GameState.WORLD_MAP_READY))

        success, state = task._ensure_world_map()

        self.assertTrue(success)
        self.assertEqual(state, GameState.WORLD_MAP_READY)
        self.assertTrue(any(x in [45, 50] and 618 <= y <= 625 for x, y in self.adapter.clicks))

    def test_gather_task_ensure_world_map_from_unknown_modal(self):
        """GatherTask._ensure_world_map handles modal/ads popup recovery via EntryRecovery."""
        config = GatherConfig(resource_type="oil_field")
        task = GatherTask(self.adapter, config=config)
        task._detect_state = MagicMock(side_effect=[
            GameState.UNKNOWN,
            GameState.WORLD_MAP_READY,
        ])

        with patch.object(EntryRecovery, "ensure_entry_state", return_value=(True, EntryState.WORLD_MAP_READY)):
            success, state = task._ensure_world_map()

        self.assertTrue(success)
        self.assertEqual(state, GameState.WORLD_MAP_READY)


if __name__ == "__main__":
    unittest.main()
