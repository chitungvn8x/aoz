"""Regression tests for Monster search-panel state priority."""

from unittest.mock import patch

import numpy as np
import cv2
import pytest

from entry_recovery import EntryState
from monster_task import MonsterGameState, MonsterTask


def test_arrow_detector_rejects_low_brightness_yellow_terrain(monkeypatch):
    """Beige terrain may template-match the arrow but is not bright yellow."""
    task = object.__new__(MonsterTask)
    task.arrow_templates = [np.zeros((22, 18, 3), dtype=np.uint8)]
    terrain_bgr = cv2.cvtColor(
        np.uint8([[[15, 70, 176]]]), cv2.COLOR_HSV2BGR
    )[0, 0]
    screenshot = np.full((822, 400, 3), terrain_bgr, dtype=np.uint8)
    response = np.ones((801, 383), dtype=np.float32)
    response[240, 175] = 0.089
    monkeypatch.setattr("monster_task.cv2.matchTemplate", lambda *_args, **_kwargs: response)

    found, score, *_ = task._detect_cyan_arrow_location(screenshot)

    assert found is False
    assert score == 1.0


class _Adapter:
    pass


class _Frame:
    def __init__(self, detected, score=0.05):
        self.detected = detected
        self.score = score
        self.adapters = []
        self.clicks = 0

    def detect(self, screenshot, threshold=0.15, adapter=None):
        self.adapters.append(adapter)
        return self.detected, self.score

    def click_box(self, name, adapter, screenshot):
        assert name == "click"
        self.clicks += 1


def _state_task(*, panel_open, monster_tab):
    task = object.__new__(MonsterTask)
    task.adapter = _Adapter()
    task.frames = {
        "monster_search_base": _Frame(panel_open, 0.03),
        "resource_search": _Frame(False),
        "world_map_ready": _Frame(True, 0.04),
        "main_city_map_menu": _Frame(False),
    }
    task.castle_frame = _Frame(True, 0.06)
    task.resource_search_vn = None
    task._in_search = False
    task._detect_formation_screen = lambda screenshot: (False, 1.0, None)
    task._detect_monster_attack_button = lambda screenshot: (False, 1.0, None)
    task._is_monster_tab_active = lambda screenshot: monster_tab
    return task


@pytest.mark.parametrize("width,height", [(400, 652), (540, 1110)])
def test_clean_world_map_with_radar_and_castle_is_world_map_ready(width, height):
    task = _state_task(panel_open=False, monster_tab=False)
    screenshot = np.zeros((height, width, 3), dtype=np.uint8)

    with patch(
        "entry_recovery.EntryRecovery.detect_state",
        return_value=(EntryState.UNKNOWN, 1.0),
    ):
        state, score = task._detect_state(screenshot)

    assert state is MonsterGameState.WORLD_MAP_READY
    assert score == pytest.approx(0.04)
    assert task.frames["world_map_ready"].adapters == [task.adapter]
    assert task.castle_frame.adapters == [task.adapter]


@pytest.mark.parametrize(
    "monster_tab,expected",
    [
        (True, MonsterGameState.MONSTER_SEARCH_BASE),
        (False, MonsterGameState.RESOURCE_SEARCH_BASE),
    ],
)
def test_open_search_panel_preempts_world_map_background(monster_tab, expected):
    task = _state_task(panel_open=True, monster_tab=monster_tab)
    screenshot = np.zeros((1110, 540, 3), dtype=np.uint8)

    with patch(
        "entry_recovery.EntryRecovery.detect_state",
        return_value=(EntryState.WORLD_MAP_READY, 0.01),
    ):
        state, _ = task._detect_state(screenshot)

    assert state is expected
    assert state is not MonsterGameState.WORLD_MAP_READY
    assert task.frames["monster_search_base"].adapters == [task.adapter]


def test_open_resource_search_accepts_already_open_panel():
    task = object.__new__(MonsterTask)
    task.adapter = _Adapter()
    radar = _Frame(True)
    task.frames = {"world_map_ready": radar}
    task._capture_screenshot = lambda: np.zeros((652, 400, 3), dtype=np.uint8)
    task._detect_state = lambda screenshot: (MonsterGameState.MONSTER_SEARCH_BASE, 0.03)

    found, state = task._open_resource_search()

    assert found is True
    assert state is MonsterGameState.MONSTER_SEARCH_BASE
    assert radar.clicks == 0


def test_open_resource_search_transitions_from_world_map():
    task = object.__new__(MonsterTask)
    task.adapter = _Adapter()
    radar = _Frame(True)
    task.frames = {"world_map_ready": radar}
    task._capture_screenshot = lambda: np.zeros((1110, 540, 3), dtype=np.uint8)
    states = iter(
        [
            (MonsterGameState.WORLD_MAP_READY, 0.04),
            (MonsterGameState.RESOURCE_SEARCH_BASE, 0.03),
        ]
    )
    task._detect_state = lambda screenshot: next(states)

    with patch("monster_task.time.sleep"):
        found, state = task._open_resource_search()

    assert found is True
    assert state is MonsterGameState.RESOURCE_SEARCH_BASE
    assert radar.clicks == 1


@pytest.mark.parametrize("width,height", [(400, 652), (540, 1110)])
def test_state_priority_is_identical_for_ldplayer_and_phone_geometry(width, height):
    task = _state_task(panel_open=True, monster_tab=True)
    screenshot = np.zeros((height, width, 3), dtype=np.uint8)

    state, _ = task._detect_state(screenshot)

    assert state is MonsterGameState.MONSTER_SEARCH_BASE

