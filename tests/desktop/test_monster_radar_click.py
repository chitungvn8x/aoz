"""Offline regression tests for adapter-aware Monster radar clicking."""

from pathlib import Path
from unittest.mock import patch

import cv2

from device_adapter import DeviceAdapter
from gather_task import GatherFrame
from monster_task import MonsterGameState, MonsterTask
from phone_farm_adapter import PhoneFarmAdapter


ROOT = Path(__file__).resolve().parents[2]
PHONE_WORLD_MAP = ROOT / "scratch" / "phone02_live_fail3_norm.png"
LDPLAYER_WORLD_MAP = ROOT / "new_parterns" / "screen_world_map_ready_01.png"


class _OfflineAdapter:
    def __init__(self, profile):
        self.profile = profile
        self.clicks = []

    def ui_box(self, name, ref_box, screen_size, **kwargs):
        return self.profile.ui_box(name, ref_box, screen_size, **kwargs)

    def click(self, x, y):
        self.clicks.append((x, y))


def _read(path):
    image = cv2.imread(str(path))
    assert image is not None, f"Missing regression fixture: {path}"
    return image


def _task_for(image, profile, states):
    task = object.__new__(MonsterTask)
    task.adapter = _OfflineAdapter(profile)
    task.frames = {"world_map_ready": GatherFrame("world_map_ready")}
    task.screenshot_dir = None
    task._capture_screenshot = lambda: image.copy()
    state_iter = iter(states)
    task._detect_state = lambda screenshot: next(state_iter)
    return task


def test_dynamic_radar_detection_phone02_center_and_score():
    image = _read(PHONE_WORLD_MAP)
    task = _task_for(
        image,
        PhoneFarmAdapter,
        [
            (MonsterGameState.WORLD_MAP_READY, 0.04),
            (MonsterGameState.RESOURCE_SEARCH_BASE, 0.03),
        ],
    )

    with patch("monster_task.time.sleep"):
        opened, state = task._open_resource_search()

    diagnostic = task._last_radar_click_diagnostic
    assert opened is True
    assert state is MonsterGameState.RESOURCE_SEARCH_BASE
    assert diagnostic["center"] == (369, 674)
    assert diagnostic["score"] <= 0.35
    assert task.adapter.clicks == [(369, 674)]


def test_dynamic_radar_detection_ldplayer_center_and_score():
    image = _read(LDPLAYER_WORLD_MAP)
    task = _task_for(
        image,
        DeviceAdapter,
        [
            (MonsterGameState.WORLD_MAP_READY, 0.04),
            (MonsterGameState.MONSTER_SEARCH_BASE, 0.03),
        ],
    )

    with patch("monster_task.time.sleep"):
        opened, state = task._open_resource_search()

    diagnostic = task._last_radar_click_diagnostic
    assert opened is True
    assert state is MonsterGameState.MONSTER_SEARCH_BASE
    assert diagnostic["center"] == (371, 518)
    assert diagnostic["score"] <= 0.15
    assert task.adapter.clicks == [(371, 518)]


def test_post_click_verification_returns_true_when_panel_detected():
    image = _read(PHONE_WORLD_MAP)
    task = _task_for(
        image,
        PhoneFarmAdapter,
        [
            (MonsterGameState.WORLD_MAP_READY, 0.04),
            (MonsterGameState.RESOURCE_SEARCH_BASE, 0.03),
        ],
    )

    with patch("monster_task.time.sleep"):
        assert task._open_resource_search() == (
            True,
            MonsterGameState.RESOURCE_SEARCH_BASE,
        )


def test_post_click_verification_retries_once_then_fails_closed():
    image = _read(PHONE_WORLD_MAP)
    task = object.__new__(MonsterTask)
    task.adapter = _OfflineAdapter(PhoneFarmAdapter)
    task.frames = {"world_map_ready": GatherFrame("world_map_ready")}
    task.screenshot_dir = None
    task._capture_screenshot = lambda: image.copy()
    task._detect_state = lambda screenshot: (MonsterGameState.WORLD_MAP_READY, 0.04)
    clock = iter(range(1, 50))

    with patch("monster_task.time.sleep"), patch(
        "monster_task.time.monotonic", side_effect=lambda: next(clock)
    ):
        opened, state = task._open_resource_search()

    assert opened is False
    assert state is MonsterGameState.WORLD_MAP_READY
    assert task.adapter.clicks == [(369, 674), (369, 674)]


def test_missing_radar_frame_fails_closed_without_crashing():
    image = _read(PHONE_WORLD_MAP)
    task = object.__new__(MonsterTask)
    task.adapter = _OfflineAdapter(PhoneFarmAdapter)
    task.frames = {}
    task.screenshot_dir = None
    task._capture_screenshot = lambda: image.copy()
    task._detect_state = lambda screenshot: (MonsterGameState.WORLD_MAP_READY, 0.04)
    clock = iter(range(1, 30))

    with patch("monster_task.time.sleep"), patch(
        "monster_task.time.monotonic", side_effect=lambda: next(clock)
    ):
        opened, state = task._open_resource_search()

    assert opened is False
    assert state is MonsterGameState.WORLD_MAP_READY
    assert task.adapter.clicks == []
    assert task._last_radar_click_diagnostic["error"] == (
        "world_map_ready frame is missing"
    )
