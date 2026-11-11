"""
Offline validation for GatherTask Radar Remembered Tab fix.

Test Cases:
1. Radar already on Resource tab -> continues existing flow without extra clicks.
2. Radar on Monster tab -> detects Monster tab, switches to configured Resource tab,
   and verifies RESOURCE_SEARCH_BASE.
3. Radar tab switch fails -> safely aborts with FAIL-CLOSED (GameState.UNKNOWN),
   no blind clicking.
"""

import os
import cv2
import pytest
from unittest.mock import MagicMock
from gather_task import GatherTask, GatherConfig, GameState


class MockDeviceAdapter:
    """Mock device adapter serving predefined offline screenshots."""

    def __init__(self, initial_screens=None):
        self.screens = list(initial_screens or [])
        self.current_screen = None
        self.clicks = []
        self.sent_keys = []
        if self.screens:
            self.current_screen = self.screens.pop(0)

    def capture_game_area(self):
        if self.screens:
            self.current_screen = self.screens.pop(0)
        return self.current_screen

    def click(self, x, y):
        self.clicks.append((x, y))

    def send_key(self, key):
        self.sent_keys.append(key)


@pytest.fixture
def test_images():
    img_world = cv2.imread("new_parterns/screen_world_map_ready_01.png")
    if img_world is None:
        # Fallback to debug screenshot
        img_world = cv2.imread("debug/gather/screenshot_0001.png")
    img_resource = cv2.imread("new_parterns/screen_resource_search_01.png")
    img_monster = cv2.imread("new_parterns/screen_monster_search_base_01.png")

    assert img_resource is not None, "new_parterns/screen_resource_search_01.png must exist"
    assert img_monster is not None, "new_parterns/screen_monster_search_base_01.png must exist"

    return {
        "world": img_world,
        "resource": img_resource,
        "monster": img_monster,
    }


def test_radar_already_on_resource_tab(test_images):
    """Case 1: Radar already on Resource tab -> continues without tab switch clicks."""
    # Screen sequence:
    # 1. World map ready (initial check)
    # 2. World map ready (before radar click)
    # 3. Resource Search Base appears after radar click
    screens = [
        test_images["world"],
        test_images["world"],
        test_images["resource"],
        test_images["resource"],
    ]
    adapter = MockDeviceAdapter(screens)
    config = GatherConfig(resource_type="farmstead")
    task = GatherTask(adapter, config)

    success, state = task._open_resource_search()

    assert success is True
    assert state == GameState.RESOURCE_SEARCH_BASE
    # Only the green radar click should have been performed; no tab switch click
    assert len(adapter.clicks) == 1


def test_radar_on_monster_tab_switches_successfully(test_images):
    """Case 2: Radar on Monster tab -> detects Monster tab and switches to Resource tab."""
    # Screen sequence:
    # 1. World map ready
    # 2. World map ready
    # 3. Radar opens on Monster Search Base
    # 4. After clicking farmstead box, screen transitions to Resource Search Base
    # 5. Verification screenshot confirms Resource Search Base
    screens = [
        test_images["world"],
        test_images["world"],
        test_images["monster"],
        test_images["resource"],
        test_images["resource"],
    ]
    adapter = MockDeviceAdapter(screens)
    config = GatherConfig(resource_type="farmstead")
    task = GatherTask(adapter, config)

    # Verify Monster tab landmark detector works directly
    assert task._is_monster_tab_active(test_images["monster"]) is True
    assert task._is_monster_tab_active(test_images["resource"]) is False

    success, state = task._open_resource_search()

    assert success is True
    assert state == GameState.RESOURCE_SEARCH_BASE
    # Clicks performed:
    # Click 1: Green radar
    # Click 2: Farmstead resource box to switch tab
    assert len(adapter.clicks) == 2


def test_radar_tab_switch_fails_fail_closed(test_images):
    """Case 3: Tab switch fails -> safe abort with FAIL-CLOSED (GameState.UNKNOWN)."""
    # Screen sequence:
    # 1. World map ready
    # 2. World map ready
    # 3. Radar opens on Monster Search Base
    # 4. After clicking farmstead box, screen STUBBORNLY remains on Monster Search Base
    screens = [
        test_images["world"],
        test_images["world"],
        test_images["monster"],
        test_images["monster"],
        test_images["monster"],
        test_images["monster"],
    ]
    adapter = MockDeviceAdapter(screens)
    config = GatherConfig(resource_type="farmstead")
    task = GatherTask(adapter, config)

    success, state = task._open_resource_search()

    # Must FAIL-CLOSED: cannot verify Resource Search Base
    assert success is False
    assert state == GameState.UNKNOWN
