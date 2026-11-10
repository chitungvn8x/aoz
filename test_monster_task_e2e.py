#!/usr/bin/env python3
"""
Unit tests for MonsterTask Slice 5: End-to-End Consolidation.
"""

import os
import time
import pytest
import numpy as np
from unittest.mock import MagicMock, patch

from monster_task import MonsterTask, MonsterConfig, MonsterGameState, MonsterResult
from gather_task import GatherFrame


class MockAdapter:
    """Mock adapter simulating LDPlayerAdapter."""

    def __init__(self):
        self.clicks = []
        self.swipes = []
        self.keys = []
        self.is_mock = True

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((int(x), int(y)))

    def swipe(self, x1, y1, x2, y2):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2)))

    def send_key(self, key):
        self.keys.append(str(key))

    def android_long_press(self, x, y, duration=1800):
        pass

    def android_input_text(self, text):
        pass

    def android_keyevent(self, keycode):
        pass


class TestMonsterTaskE2E:
    """Tests for MonsterTask full consolidation."""

    def test_monster_config_defaults(self):
        cfg = MonsterConfig(configured_level=8)
        assert cfg.configured_level == 8
        assert cfg.search_only is False
        assert cfg.march_timeout == 120.0
        assert cfg.poll_interval == 5.0
        assert cfg.max_dispatches == 0

    def test_calculate_monster_entity_point(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8)
        task = MonsterTask(adapter, cfg)

        x, y = task._calculate_monster_entity_point(200, 240, offset_y=45)
        assert x == 200
        assert y == 285

        # Test boundary clamping
        x_clamped, y_clamped = task._calculate_monster_entity_point(-50, 700, offset_y=50)
        assert x_clamped == 10
        assert y_clamped == 642

    def test_detect_cyan_arrow_fallback(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8)
        task = MonsterTask(adapter, cfg)

        black_img = np.zeros((652, 400, 3), dtype=np.uint8)
        found, score, cx, cy, arrow_len = task._detect_cyan_arrow_location(black_img)
        assert found is False
        assert score == 1.0
        assert cx == 200
        assert cy == 265
        assert arrow_len == 24

    def test_detect_monster_attack_button_missing_template(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8)
        task = MonsterTask(adapter, cfg)
        task.attack_button_path = "non_existent_file.png"

        img = np.zeros((652, 400, 3), dtype=np.uint8)
        matched, score, (cx, cy) = task._detect_monster_attack_button(img)
        assert matched is False
        assert (cx, cy) == (200, 438)

    def test_detect_formation_screen_defaults(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8)
        task = MonsterTask(adapter, cfg)

        img = np.zeros((652, 400, 3), dtype=np.uint8)
        detected, score, set_out_center = task._detect_formation_screen(img)
        assert detected is False
        assert set_out_center == (333, 623)

    def test_search_only_returns_found(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8, search_only=True)
        task = MonsterTask(adapter, cfg)

        with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
             patch.object(task, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
             patch.object(task, "_verify_monster_search_base", return_value=(True, 0.05)), \
             patch.object(task, "_set_level", return_value=True), \
             patch.object(task, "_verify_exact_search_level", return_value=True), \
             patch.object(task, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.02)):
            res = task.run()
            assert res == MonsterResult.FOUND

    def test_full_happy_path_success(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8, search_only=False, max_dispatches=1)
        task = MonsterTask(adapter, cfg)

        with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
             patch.object(task, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
             patch.object(task, "_verify_monster_search_base", return_value=(True, 0.05)), \
             patch.object(task, "_set_level", return_value=True), \
             patch.object(task, "_verify_exact_search_level", return_value=True), \
             patch.object(task, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.02)), \
             patch.object(task, "_detect_cyan_arrow_location", return_value=(True, 0.01, 203, 250, 24)), \
             patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
             patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
             patch.object(task, "_wait_for_march_completion", return_value=True), \
             patch.object(task, "_detect_state", return_value=(MonsterGameState.WORLD_MAP_READY, 0.05)), \
             patch("time.sleep"):
            res = task.run()
            assert res == MonsterResult.SUCCESS
            # Verify clicks: monster entity (203, 298), attack (200, 438), set out (333, 623)
            assert (203, 298) in adapter.clicks
            assert (200, 438) in adapter.clicks
            assert (333, 623) in adapter.clicks

    def test_no_troops_guard(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8, search_only=False)
        task = MonsterTask(adapter, cfg)

        mock_no_troops = MagicMock()
        mock_no_troops.detect.return_value = (True, 0.02)
        task.no_troops_frame = mock_no_troops

        with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
             patch.object(task, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
             patch.object(task, "_verify_monster_search_base", return_value=(True, 0.05)), \
             patch.object(task, "_set_level", return_value=True), \
             patch.object(task, "_verify_exact_search_level", return_value=True), \
             patch.object(task, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.02)), \
             patch.object(task, "_detect_cyan_arrow_location", return_value=(True, 0.01, 203, 250, 24)), \
             patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
             patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (333, 623))), \
             patch("time.sleep"):
            res = task.run()
            assert res == MonsterResult.NO_TROOPS
            # Set Out should NOT be clicked
            assert (333, 623) not in adapter.clicks

    def test_formation_not_reached_fails_closed(self):
        adapter = MockAdapter()
        cfg = MonsterConfig(configured_level=8, search_only=False)
        task = MonsterTask(adapter, cfg)

        with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
             patch.object(task, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
             patch.object(task, "_verify_monster_search_base", return_value=(True, 0.05)), \
             patch.object(task, "_set_level", return_value=True), \
             patch.object(task, "_verify_exact_search_level", return_value=True), \
             patch.object(task, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.02)), \
             patch.object(task, "_detect_cyan_arrow_location", return_value=(True, 0.01, 203, 250, 24)), \
             patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
             patch.object(task, "_detect_formation_screen", return_value=(False, 1.0, None)), \
             patch("time.sleep"):
            res = task.run()
            assert res == MonsterResult.TRANSITION_FAILED
            assert (333, 623) not in adapter.clicks
