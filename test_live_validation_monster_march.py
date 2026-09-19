#!/usr/bin/env python3
"""
Unit tests for MonsterTask Slice 4: Controlled March Live Validation & Safety Bounds.
"""

import os
import pytest
import numpy as np
from unittest.mock import MagicMock, patch

from live_validation_monster_march import (
    SafetyAuditedMonsterMarchAdapter,
    MonsterMarchSafetyViolation,
    MonsterMarchReport,
    calculate_monster_entity_point,
    detect_cyan_arrow_location,
    detect_monster_attack_button,
    detect_formation_screen,
    run_controlled_monster_march,
)
from monster_task import MonsterGameState


class MockBaseAdapter:
    """Mock base adapter simulating LDPlayerAdapter."""

    def __init__(self, hwnd=0):
        self._hwnd = hwnd
        self.clicks = []
        self.swipes = []
        self.keys = []
        self.is_mock = True

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((x, y))

    def swipe(self, x1, y1, x2, y2):
        self.swipes.append((x1, y1, x2, y2))

    def send_key(self, key):
        self.keys.append(key)


class TestMonsterMarchSafetyAdapter:
    """Test safety enforcement on clicks, swipes, and key events."""

    def test_click_ceiling(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterMarchAdapter(mock_base)
        for i in range(SafetyAuditedMonsterMarchAdapter.MAX_CLICKS):
            adapter.click(100 + i, 200 + i)
        assert len(adapter.clicks) == SafetyAuditedMonsterMarchAdapter.MAX_CLICKS

        with pytest.raises(MonsterMarchSafetyViolation):
            adapter.click(50, 50)

    def test_swipe_ceiling(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterMarchAdapter(mock_base)
        for i in range(SafetyAuditedMonsterMarchAdapter.MAX_SWIPES):
            adapter.swipe(50, 100, 200, 100)
        assert len(adapter.swipes) == SafetyAuditedMonsterMarchAdapter.MAX_SWIPES

        with pytest.raises(MonsterMarchSafetyViolation):
            adapter.swipe(50, 100, 200, 100)

    def test_esc_ceiling(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterMarchAdapter(mock_base)
        for _ in range(SafetyAuditedMonsterMarchAdapter.MAX_ESCS):
            adapter.send_key("{ESC}")
        assert len(adapter.keys) == SafetyAuditedMonsterMarchAdapter.MAX_ESCS

        with pytest.raises(MonsterMarchSafetyViolation):
            adapter.send_key("{ESC}")

    def test_non_esc_rejected(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterMarchAdapter(mock_base)
        with pytest.raises(MonsterMarchSafetyViolation):
            adapter.send_key("{ENTER}")


class TestMonsterMarchCalculations:
    """Test entity point calculations."""

    def test_calculate_monster_entity_point(self):
        cx, cy = calculate_monster_entity_point(200, 230, offset_y=55)
        assert cx == 200
        assert cy == 285

    def test_bounds_clamping(self):
        cx, cy = calculate_monster_entity_point(500, 700, offset_y=50, max_w=400, max_h=652)
        assert cx == 390
        assert cy == 642


class TestMonsterMarchFlowOffline:
    """Test offline flow simulation with mocked adapters."""

    def test_dry_run_mode(self):
        mock_adapter = MagicMock()
        mock_adapter.is_mock = True
        mock_adapter.capture_game_area.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        with patch("live_validation_monster_march.MonsterTask._detect_state", return_value=(MonsterGameState.WORLD_MAP_READY, 0.05)), \
             patch("live_validation_monster_march.detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
             patch("live_validation_monster_march.detect_monster_attack_button", return_value=(True, 0.01, (200, 438))):

            exit_code = run_controlled_monster_march(
                mock_adapter,
                target_level=8,
                dry_run=True,
                march=False,
            )
            assert exit_code == 0

    def test_march_mode_executes_set_out(self):
        mock_adapter = MagicMock()
        mock_adapter.is_mock = True
        mock_adapter.capture_game_area.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        with patch("live_validation_monster_march.MonsterTask._detect_state", return_value=(MonsterGameState.WORLD_MAP_READY, 0.05)), \
             patch("live_validation_monster_march.detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
             patch("live_validation_monster_march.detect_monster_attack_button", return_value=(True, 0.01, (200, 438))):

            exit_code = run_controlled_monster_march(
                mock_adapter,
                target_level=8,
                dry_run=False,
                march=True,
                march_timeout=1.0,
            )
            assert exit_code == 0

    def test_invalid_entry_fail_closed(self):
        mock_adapter = MagicMock()
        mock_adapter.is_mock = False
        mock_adapter.capture_game_area.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        with patch("live_validation_monster_march.MonsterTask._detect_state", return_value=(MonsterGameState.UNKNOWN, 0.99)), \
             patch("live_validation_monster_march.MonsterTask._ensure_world_map", return_value=(False, MonsterGameState.UNKNOWN)):

            exit_code = run_controlled_monster_march(
                mock_adapter,
                target_level=8,
                dry_run=False,
                march=False,
            )
            assert exit_code == 1
