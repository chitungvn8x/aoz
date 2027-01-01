"""Two pictures of the farm, 2027-01-01: the recruit drawer left open, and the alliance building in a zoomed-in city."""
import os
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

import alliance_gifts as ag
import city_expansion_task as ce
from army_task import ArmyTask
from city_development_task import CityDevelopmentTask
from entry_recovery import EntryState

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
DRAWER = cv2.imread(os.path.join(FIX, "farm_0101", "drawer_open.jpg"))
CITY = np.zeros_like(DRAWER)


def city(name):
    return cv2.imread(os.path.join(FIX, "alliance_gifts", name + ".jpg"))


def test_the_building_is_found_in_a_zoomed_city():
    spot, zoom = ag.locate_building(city("city_zoomed"))
    assert spot and abs(spot[0] - 263) <= 4 and abs(spot[1] - 540) <= 4 and zoom > 1.1
    assert ag.find_bubble(city("city_zoomed"), spot, zoom) == (None, None)


@pytest.mark.parametrize("name,part", [("city_tasks_note10", ag.TASKS), ("city_gifts_note10", ag.GIFTS)])
@pytest.mark.parametrize("zoom", [1.1, 1.25])
def test_the_bubble_is_found_at_any_zoom(name, part, zoom):
    img = city(name)
    (x, y), _ = ag.locate_building(img)
    move = np.float32([[zoom, 0, x - zoom * x], [0, zoom, y - zoom * y]])           # the building stays where it is
    spot, seen = ag.locate_building(cv2.warpAffine(img, move, (img.shape[1], img.shape[0])))
    assert spot and abs(spot[0] - x) <= 4 and abs(spot[1] - y) <= 4
    assert ag.find_bubble(cv2.warpAffine(img, move, (img.shape[1], img.shape[0])), spot, seen)[0] == part


def test_the_gift_box_of_the_neighbour_does_not_count():
    img = cv2.imread(os.path.join(FIX, "city_expansion", "pan_up_a.jpg"))
    spot, zoom = ag.locate_building(img)
    assert spot and zoom > 1.1 and ag.find_bubble(img, spot, zoom) == (None, None)


@pytest.mark.parametrize("name", ["gifts_empty", "quick", "reward", "tasks_done"])
def test_other_pages_have_no_building(name):
    assert ag.locate_building(city(name))[0] is None


def test_the_open_drawer_is_a_screen_of_its_own():
    pytest.importorskip("winrt.windows.media.ocr")
    assert ce.recognise(DRAWER)[1] == ce.Screen.DRAWER
    assert ce.recognise(city("city_none_note10"))[1] != ce.Screen.DRAWER


@pytest.mark.parametrize("second,taps", [(ce.Screen.DRAWER, 1), (ce.Screen.CITY, 0)])
def test_the_drawer_is_closed_with_the_island_only_when_it_is_really_open(second, taps):
    """With the drawer closed the same tap leaves for the world map."""
    done = []
    task = MagicMock(_next_frame=lambda: DRAWER, _recognise=lambda img: (None, second), _tap=lambda at, why: done.append(at))
    ce.CityExpansionTask._on_drawer(task, DRAWER, MagicMock(width=400, height=822))
    assert done == [(40, 785.01)][:taps]


def test_expansion_and_development_know_the_drawer():
    for cls in (ce.CityExpansionTask, CityDevelopmentTask):
        assert ce.Screen.DRAWER in cls._handlers(cls.__new__(cls))


def army(states, ensure=(True, EntryState.MAIN_CITY)):
    """Every picture of the phone shows the drawer as the list says: True = open."""
    task = ArmyTask(adapter=MagicMock())
    shots = iter(states)
    task._capture = lambda: np.full((822, 400, 3), 255 * next(shots), np.uint8)
    task._drawer_open = lambda img: bool(img[0, 0, 0])
    task._get_entry_recovery = lambda: recovery
    recovery = MagicMock()
    recovery.detect_state.return_value = (EntryState.MAIN_CITY, 1.0)          # it cannot tell the two apart
    recovery.ensure_entry_state.return_value = ensure
    with patch("time.sleep"):
        return task._close_army_menu(), task.adapter.click.call_count


def test_recruiting_leaves_no_drawer_behind():
    assert army([True, False]) == (True, 1)
    assert army([True, True, False]) == (True, 2)                             # the first tap was swallowed
    assert army([True, True, True, True]) == (True, 3)                        # still open after the recovery
    assert army([True, True, True], (False, EntryState.UNKNOWN)) == (False, 2)


def test_the_open_drawer_is_seen_on_the_real_picture():
    pytest.importorskip("winrt.windows.media.ocr")
    task = ArmyTask(adapter=MagicMock())
    assert task._drawer_open(DRAWER) and not task._drawer_open(city("city_none_note10")) and not task._drawer_open(CITY)
