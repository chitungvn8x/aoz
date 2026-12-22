"""
A prerequisite building can stand on a plaza that is still held by zombies.
Tapping it opens 'Giai phong quang truong', whose only button starts a battle.
The task must leave with ESC, never tap there, and not be retried.
"""

from __future__ import annotations

import os

import cv2
import numpy as np
import pytest

from building_upgrade_task import (
    SAFE_STOP_RESULTS,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeTask,
    get_error_code_for_result,
)

_TITLE = os.path.join(os.path.dirname(__file__), "..", "..", "patterns", "Shared", "title_plaza_liberation.png")


class _Adapter:
    target_width = 400
    norm_height = 822
    device_type = "PHONE"

    def __init__(self):
        self.keys = []

    def press_key(self, key):
        self.keys.append(key)


def _plaza_screen(height=822, top=7):
    title = cv2.imread(_TITLE)
    screen = np.full((height, 400, 3), 40, dtype=np.uint8)
    screen[top:top + title.shape[0], 122:122 + title.shape[1]] = title
    return screen


def _task():
    adapter = _Adapter()
    task = BuildingUpgradeTask(adapter=adapter, config=BuildingUpgradeConfig(), sleep_fn=lambda _: None)
    return task, adapter


@pytest.mark.parametrize("height,top", [(822, 7), (844, 46)])
def test_plaza_screen_is_recognised(height, top):
    task, _ = _task()
    assert task._is_plaza_liberation_screen(_plaza_screen(height, top))


def test_other_screens_are_not_plaza():
    task, _ = _task()
    assert not task._is_plaza_liberation_screen(None)
    assert not task._is_plaza_liberation_screen(np.full((822, 400, 3), 40, dtype=np.uint8))
    assert not task._is_plaza_liberation_screen(_plaza_screen(top=400))


def test_dependency_on_plaza_leaves_with_esc_and_taps_only_the_building(monkeypatch):
    task, adapter = _task()
    city = np.full((822, 400, 3), 90, dtype=np.uint8)
    clicks = []
    task._dependency_navigation = {}
    monkeypatch.setattr(task, "_wait_dependency_camera", lambda token=None: city)
    monkeypatch.setattr(task, "_identify_dependency_target", lambda frame: ((0.5, 0.4, "CYAN_RING"), "building_depot"))
    monkeypatch.setattr(task, "_dependency_click_point", lambda *a: (0.5, 0.4, "CYAN_RING"))
    monkeypatch.setattr(task, "_click_norm", lambda x, y: clicks.append((x, y)) or True)
    monkeypatch.setattr(task, "_capture_screen", _plaza_screen)

    assert task._open_forward_dependency_panel() is BuildingUpgradeResult.PLAZA_NOT_LIBERATED
    assert clicks == [(0.5, 0.4)]
    assert adapter.keys == ["escape"]
    assert task._last_dependency_key.startswith("dep_hop_")


def test_result_is_a_safe_stop_with_its_own_code():
    assert BuildingUpgradeResult.PLAZA_NOT_LIBERATED in SAFE_STOP_RESULTS
    assert get_error_code_for_result(BuildingUpgradeResult.PLAZA_NOT_LIBERATED) == "ERR_PLAZA_NOT_LIBERATED"
