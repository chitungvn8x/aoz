#!/usr/bin/env python3
"""
Unit tests for MonsterTask Slice 5 End-to-End Live Validation & Safety Bounds.
"""

import os
import pytest
import numpy as np
from unittest.mock import MagicMock, patch

from live_validation_monster_e2e import (
    SafetyAuditedMonsterE2EAdapter,
    MonsterE2ESafetyViolation,
    MonsterE2EReport,
    run_e2e_live_validation,
)
from monster_task import MonsterGameState, MonsterResult, MonsterConfig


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


class TestMonsterE2ESafetyAdapter:
    """Test safety enforcement on clicks, swipes, and key events."""

    def test_click_ceiling(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterE2EAdapter(mock_base)
        for i in range(SafetyAuditedMonsterE2EAdapter.MAX_CLICKS):
            adapter.click(100 + i, 200 + i)
        assert len(adapter.clicks) == SafetyAuditedMonsterE2EAdapter.MAX_CLICKS

        with pytest.raises(MonsterE2ESafetyViolation):
            adapter.click(50, 50)

    def test_swipe_ceiling(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterE2EAdapter(mock_base)
        for i in range(SafetyAuditedMonsterE2EAdapter.MAX_SWIPES):
            adapter.swipe(350, 500, 150, 500)
        assert len(adapter.swipes) == SafetyAuditedMonsterE2EAdapter.MAX_SWIPES

        with pytest.raises(MonsterE2ESafetyViolation):
            adapter.swipe(350, 500, 150, 500)

    def test_esc_ceiling(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterE2EAdapter(mock_base)
        for i in range(SafetyAuditedMonsterE2EAdapter.MAX_ESCS):
            adapter.send_key("{ESC}")
        assert len(adapter.keys) == SafetyAuditedMonsterE2EAdapter.MAX_ESCS

        with pytest.raises(MonsterE2ESafetyViolation):
            adapter.send_key("{ESC}")

    def test_non_esc_forbidden(self):
        mock_base = MockBaseAdapter()
        adapter = SafetyAuditedMonsterE2EAdapter(mock_base)
        with pytest.raises(MonsterE2ESafetyViolation):
            adapter.send_key("{ENTER}")


class TestMonsterE2EReport:
    """Test reporting data structures."""

    def test_report_initialization(self):
        report = MonsterE2EReport()
        assert report.status == "PENDING"
        assert report.configured_level == 8
        assert report.final_result is None

    def test_report_print(self, capsys):
        report = MonsterE2EReport()
        report.final_result = MonsterResult.SUCCESS
        report.final_state = MonsterGameState.WORLD_MAP_READY
        report.status = "PASS"
        report.print_report()
        captured = capsys.readouterr()
        assert "MONSTER TASK END-TO-END HAPPY PATH LIVE VALIDATION REPORT" in captured.out
        assert "OVERALL STATUS:         PASS" in captured.out


class TestRunE2ELiveValidation:
    """Test run_e2e_live_validation wrapper."""

    @patch("live_validation_monster_e2e.LDPlayerAdapter")
    @patch("live_validation_monster_e2e.MonsterTask")
    def test_e2e_success_flow(self, mock_monster_task_cls, mock_ldplayer_cls):
        mock_adapter = MockBaseAdapter()
        mock_ldplayer_cls.return_value = mock_adapter

        mock_task = MagicMock()
        mock_task.run.return_value = MonsterResult.SUCCESS
        mock_task.last_world_state = MonsterGameState.WORLD_MAP_READY
        mock_monster_task_cls.return_value = mock_task

        report, audited = run_e2e_live_validation(hwnd=12345, level=8, dry_run=False)

        assert report.status == "PASS"
        assert report.final_result == MonsterResult.SUCCESS
        assert report.final_state == MonsterGameState.WORLD_MAP_READY
        mock_task.run.assert_called_once()

    @patch("live_validation_monster_e2e.LDPlayerAdapter")
    @patch("live_validation_monster_e2e.MonsterTask")
    def test_e2e_dry_run_flow(self, mock_monster_task_cls, mock_ldplayer_cls):
        mock_adapter = MockBaseAdapter()
        mock_ldplayer_cls.return_value = mock_adapter

        mock_task = MagicMock()
        mock_task.run.return_value = MonsterResult.FOUND
        mock_task.last_world_state = MonsterGameState.MONSTER_SEARCH_FOUND
        mock_monster_task_cls.return_value = mock_task

        report, audited = run_e2e_live_validation(hwnd=12345, level=8, dry_run=True)

        assert report.status == "PASS"
        assert report.final_result == MonsterResult.FOUND
        assert report.final_state == MonsterGameState.MONSTER_SEARCH_FOUND
