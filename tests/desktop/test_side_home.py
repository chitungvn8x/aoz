"""Filler jobs on the farm, 2026-12-28: 16 tries, not one building tapped. Pictures of real phones, HUD masked."""
import os

import cv2
import numpy as np
import pytest

from building_upgrade_task import (BuildingUpgradeConfig, BuildingUpgradeResult, BuildingUpgradeTask, CityScanner,
                                   LandmarkStore, ZoneNavigator)
from entry_recovery import EntryRecovery

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SHOTS = os.path.join(ROOT, "screenshots", "building_upgrade")


def picture(name):
    img = cv2.imread(os.path.join(HERE, "fixtures", *name.split("/")))
    assert img is not None, name
    return img


class Phone:
    device_type = "PHONE"
    target_width, norm_height = 400, 844

    def click(self, *a):
        raise AssertionError("no blind tap")

    press_esc = swipe = click


def make_task():
    config = BuildingUpgradeConfig(landmark_dir=SHOTS, zones_config_path=os.path.join(ROOT, "config", "building_zones.json"))
    return BuildingUpgradeTask(Phone(), config, entry_recovery=EntryRecovery(Phone()), sleep_fn=lambda s: None)


# -- 1. the loading picture is not a popup ---------------------------------------------------------------------------

def test_loading_picture_is_waited_for_not_closed():
    task, loading = make_task(), picture("side_home/loading.png")
    recovery = task.entry_recovery
    assert recovery.is_modal_container_confirmed(loading) == (False, "BLACK_LOADING_SCREEN")
    assert recovery.is_dim_or_modal_present(loading) == (False, "BLACK_LOADING_SCREEN")
    assert task._is_modal_active(loading)[0] is False
    assert task._dismiss_active_popup(loading) == (False, None)
    city = picture("farm_1228/city_glitter.png")
    shots = iter([loading, loading, loading, city])
    task._capture_screen = lambda *a, **k: next(shots)
    assert task._verify_screen_with_popup_handling(lambda img: img is city, "City") == (True, None)


def test_a_real_dark_dialog_is_still_a_popup():
    img = picture("farm_1228/fleets_out.png")
    recovery = make_task().entry_recovery
    assert not recovery.is_loading_screen(img)
    assert recovery.is_modal_container_confirmed(img)[0]


# -- 2. where the Main Hall is ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, home", [
    ("farm_1228/city_glitter.png", True), ("ruins/city_p3.jpg", True), ("side_home/home_s10.png", True),
    ("side_home/fog.png", False),                      # scored .45 and passed for the Main Hall
    ("city_expansion/after_base.jpg", False),          # the locked plot a young city opens on
    ("side_home/hall_after_label.png", False), ("side_home/hall_low_left.png", False)])
def test_main_zone_needs_the_real_hall(name, home):
    assert make_task()._is_main_zone_confirmed(picture(name)) is home


@pytest.mark.parametrize("name, spot", [
    ("farm_1228/city_glitter.png", (167, 300)), ("side_home/home_s10.png", (167, 333)),
    ("side_home/hall_after_label.png", (196, 372)), ("side_home/hall_low_left.png", (46, 565))])
def test_hall_is_found_from_its_neighbourhood(name, spot):
    found = make_task()._hall_spot(picture(name))
    assert found is not None and np.hypot(found[0] - spot[0], found[1] - spot[1]) < 15


def test_no_hall_is_invented():
    task = make_task()
    assert task._hall_spot(picture("side_home/fog.png")) is None
    assert task._hall_spot(picture("city_expansion/after_base.jpg")) is None


class Game:
    """World map -> loading -> the locked plot -> (tap on its line) the hall, too close -> (drag) MAIN_ZONE."""

    def __init__(self, task, label_works=True):
        self.task, self.label_works, self.now, self.did = task, label_works, "city", []
        self.pictures = {"city": picture("city_expansion/after_base.jpg"), "world": picture("city_expansion/after_world.jpg"),
                         "loading": picture("side_home/loading.png"), "plot": picture("city_expansion/after_base.jpg"),
                         "hall": picture("side_home/hall_after_label.png"), "home": picture("side_home/home_s10.png")}
        self.loading = 0
        self.left = np.zeros(2)
        task._capture_screen = self.capture
        task._click_norm = self.click
        task.navigator._swipe_with_icon_dodge = self.drag
        task._press_esc = lambda *a: pytest.fail("nothing to close")
        task._is_main_city_screen = lambda img: any(img is self.pictures[k] for k in ("city", "plot", "hall", "home"))
        task._is_world_map_screen = lambda img: img is self.pictures["world"]
        task._is_modal_active = lambda img: (False, "")

    def capture(self, *a, **k):
        if self.loading:
            self.loading -= 1
            return self.pictures["loading"]
        return self.pictures[self.now]

    def click(self, x, y):
        x, y = x * 400, y * 844
        if y > 780 and x < 80:
            self.did.append("toggle")
            self.now, self.loading = ("world", 3) if self.now == "city" else ("plot", 2)
        else:
            assert self.now == "plot" and abs(x - 229) < 60 and abs(y - 404) < 15, (self.now, x, y)
            self.did.append("label")
            if self.label_works:
                self.now, self.left = "hall", np.array([167 - 196, 333 - 372], float)

    def drag(self, direction, start, end, w, h):
        assert self.now == "hall"
        assert np.abs(np.subtract(end, start)).max() >= 100, "the game takes a short drag for a tap"
        self.did.append(direction)
        self.left -= np.subtract(end, start)
        if np.abs(self.left).max() < 20:
            self.now = "home"
        return True


def test_young_city_is_brought_back_to_the_main_hall():
    task = make_task()
    game = Game(task)
    assert task.reset_to_main_zone() is True
    assert game.did == ["toggle", "toggle", "label", "LEFT", "RIGHT", "UP", "DOWN"] and game.now == "home"
    assert task._last_screen is game.pictures["home"]


def test_a_lost_tap_on_the_world_map_is_repeated(monkeypatch):
    """Kiwano and Cantaloupe, 2027-01-02: the phone stood on the World Map for a minute, the recruiting run failed."""
    import building_upgrade_task as module
    clock = [0.0]
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    task = make_task()
    task.sleep_fn = lambda s: clock.__setitem__(0, clock[0] + s)
    game = Game(task)
    tap, lost = task._click_norm, []

    def click(x, y):
        if game.now == "world" and not lost:
            lost.append(1)
        else:
            tap(x, y)
    task._click_norm = click
    assert task.reset_to_main_zone() is True
    assert lost and game.did[:3] == ["toggle", "toggle", "label"] and clock[0] < 60


def test_reset_gives_up_when_the_hall_cannot_be_reached(monkeypatch):
    import building_upgrade_task as module
    clock = [0.0]
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    task = make_task()
    task.sleep_fn = lambda s: clock.__setitem__(0, clock[0] + s)
    game = Game(task, label_works=False)
    assert task.reset_to_main_zone() is False
    assert task._result == BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED and game.did.count("label") <= 6


@pytest.mark.parametrize("dx, dy", [(-22, -37), (22, 37), (-22, -8), (-150, 60), (5, 240)])
def test_hall_is_moved_exactly_and_never_with_a_short_drag(monkeypatch, dx, dy):
    """Farm 2027-01-01: 22 px drags on the hall were taps; they opened "Thong tin thanh pho" 217 times."""
    task, screen = make_task(), np.zeros((822, 400, 3), np.uint8)
    home = task._home_spot(screen)
    monkeypatch.setattr(task, "_hall_spot", lambda img: (home[0] - dx, home[1] - dy))
    moved = np.zeros(2, int)

    def drag(direction, start, end, w, h):
        d = np.subtract(end, start)
        assert np.abs(d).max() >= 100 and min(start + end) > 40 and max(start[0], end[0]) < 360
        assert direction == (("RIGHT" if d[0] > 0 else "LEFT") if d[0] else ("DOWN" if d[1] > 0 else "UP"))
        moved[:] += d
        return True

    monkeypatch.setattr(task.navigator, "_swipe_with_icon_dodge", drag)
    assert task._bring_hall_home(screen)
    assert tuple(moved) == tuple(d if abs(d) >= 15 else 0 for d in (dx, dy))


# -- 3. mines near the bottom of the screen --------------------------------------------------------------------------

def test_level_5_refineries_near_the_plot_are_recognised():
    scanner = CityScanner(None, LandmarkStore(SHOTS), "building_oil_refinery")
    found = sorted((c.screen_x, c.screen_y) for c in scanner.scan_current_view(picture("city_expansion/after_base.jpg")))
    assert len(found) == 3
    for (x, y), (ex, ey) in zip(found, ((84, 489), (137, 527), (191, 567))):
        assert abs(x - ex) < 12 and abs(y - ey) < 12


@pytest.mark.parametrize("kind", ["farm", "oil_refinery", "steel_mill", "mineral_mine"])
@pytest.mark.parametrize("name", ["farm_1228/city_glitter.png", "side_home/fog.png", "side_home/hall_after_label.png"])
def test_no_mine_is_invented(name, kind):
    assert CityScanner(None, LandmarkStore(SHOTS), "building_" + kind).scan_current_view(picture(name)) == []


# -- 4. the edge of the city -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("moves_on, drags, ok", [(1, 1, True), (2, 2, True), (99, 2, False)])
def test_a_drag_at_the_edge_is_retried_once(moves_on, drags, ok):
    done = []

    class Edge:
        def swipe(self, *a, **k):
            done.append(a)

        def capture_game_area(self):
            return np.full((822, 400, 3), 200 if len(done) >= moves_on else 50, np.uint8)

    navigator = ZoneNavigator(Edge(), LandmarkStore(SHOTS), os.path.join(ROOT, "config", "building_zones.json"),
                              sleep_fn=lambda s: None, verify_swipes=True)
    assert navigator._swipe_with_icon_dodge("LEFT", (245, 401), (155, 401), 400, 822) is ok
    assert len(done) == drags and len({a[1] for a in done}) == drags
