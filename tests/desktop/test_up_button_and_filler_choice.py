"""Farm 2027-01-01: the tap on UP opened "Thong tin thanh pho"; the user chooses what the idle build team upgrades."""
import time

import cv2
import numpy as np
import pytest

import building_upgrade_task as bu
import city_expansion_task as ce
import side_upgrade as su
from aoz_desktop.core.task_registry import get_default_config, get_task_ui_schema
from tests.desktop.test_building_level_limits import make
from tests.desktop.test_city_expansion_task import SPEEDUP_STATES, FakeGame, frame, no_hall_peek  # noqa: F401
from tests.desktop.test_gold_popups_and_idle_team import *  # noqa: F401,F403 - fixtures env, clock
from tests.desktop.test_gold_popups_and_idle_team import BUILD, reason
from tests.desktop.test_side_upgrade import Fake, expansion, short_run

for _name in [n for n in globals() if n.startswith("test_")]:       # only the fixtures are wanted from there
    del globals()[_name]


def info_page():
    img = np.full((844, 400, 3), 25, np.uint8)
    cv2.putText(img, "Thong tin thanh pho", (105, 28), cv2.FONT_HERSHEY_SIMPLEX, .6, (235, 235, 235), 1, cv2.LINE_AA)
    return img


class Ring(FakeGame):
    """The ring of the Main Hall: UP is at the bottom while it opens and at the lower left once it is open."""

    def __init__(self, states, start, opening=0):
        super().__init__(states, start)
        self.opening, self.clicks = opening, []

    def capture(self):
        name = self.states[self.now][0]
        if name == "info":
            return info_page()
        if name == "ring":
            self.opening -= 1
            return frame("menu" if self.opening >= 0 else "covered_menu")
        return frame(name)

    def click(self, x, y):
        self.clicks.append((self.now, x, y))
        super().click(x, y)


def states(**more):
    return {**SPEEDUP_STATES,
            "hall": ("city", [(200, 405, 25, "ring")], None),
            "ring": ("ring", [(131, 484, 22, "panel"), (199, 500, 24, "info")], None),
            "info": ("info", [], "hall"),
            "panel": ("up_forward", [], "busy_city"), **more}


def run_menu(game):
    task = ce.CityExpansionTask(game, ce.CityExpansionConfig(), sleep_fn=lambda s: None)
    task._expect = "TARGET"
    task._on_upgrade = lambda img, text: (_ for _ in ()).throw(ce._Stop(ce.CityExpansionResult.COMPLETED, "panel"))
    task._started = time.time()
    with pytest.raises(ce._Stop) as stop:
        task._loop()
    return task, stop.value


@pytest.mark.parametrize("opening", [0, 1])
def test_up_is_tapped_where_it_stands_when_the_ring_is_open(opening):
    game = Ring(states(), "hall", opening)
    _, stop = run_menu(game)
    assert stop.summary == "panel" and game.log == ["hall>ring", "ring>panel"], game.log


def test_an_information_page_is_closed_and_the_menu_opened_again():
    game = Ring(states(), "hall")
    first = game.click

    def slip(x, y):                                  # the first tap on UP lands on the neighbour
        if game.now == "ring" and "ring>info" not in game.log:
            x, y = 199, 500
        first(x, y)
    game.click = slip
    _, stop = run_menu(game)
    assert stop.summary == "panel"
    assert game.log == ["hall>ring", "ring>info", "info>ESC>hall", "hall>ring", "ring>panel"], game.log


def test_an_open_ring_without_up_is_not_tapped_again():
    """The second tap on the building would hit whatever button of the ring lies there."""
    game = Ring(states(ring=("dev_menu_no_upgrade", [], None), rescue=("rescue", [], None)), "hall")
    task = ce.CityExpansionTask(game, ce.CityExpansionConfig(), sleep_fn=lambda s: None)
    task._expect, task._started = "TARGET", 0
    for _ in range(4):
        task._on_city(game.capture(), None)
    assert [c[0] for c in game.clicks] == ["hall"] and task._expect is None


def test_building_task_waits_for_the_ring_too():
    task = make()
    spots = iter([(.40, .58, .9, "UP_SIGN"), (.33, .57, .9, "UP_SIGN"), (.33, .57, .9, "UP_SIGN")])
    task._capture_screen = lambda *a, **k: np.zeros((844, 400, 3), np.uint8)
    task._match_up_menu = lambda screen, cand=None: next(spots)
    assert task._settled_up((.5, .6), (.45, .59, .9, "UP_SIGN")) == (.33, .57)
    assert task._settled_up((.33, .57), (.33, .57, .9, "UP_SIGN")) == (.33, .57)


def test_information_page_is_recognised_by_its_title():
    assert bu.BuildingUpgradeTask._is_info_page(info_page())
    for name in ("up_forward", "menu", "up_free", "city"):
        assert not bu.BuildingUpgradeTask._is_info_page(frame(name)), name


# -- the four boxes -----------------------------------------------------------------------------------
@pytest.mark.parametrize("task_key", ["city_expansion_task", "building_upgrade_task"])
def test_both_tasks_offer_four_boxes(task_key):
    field = get_task_ui_schema(task_key)["filler_buildings"]
    assert field["widget"] == "checklist" and field["enum"] == list(su.GROUPS)
    assert set(field["enum_titles"]) == set(su.GROUPS)
    assert tuple(get_default_config(task_key)["filler_buildings"]) == su.DEFAULT_GROUPS


def test_order_and_defaults():
    assert su.wanted_groups(None) == ("mines", "troops") and su.wanted_groups([]) == ()
    assert su.wanted_groups(["houses", "mines", "x"]) == ("mines", "houses")
    assert su.kinds_for(["iron"], su.GROUPS) == ["building_steel_mill", "building_farm", "building_oil_refinery",
                                                 "building_mineral_mine", "building_camp", "building_workshop",
                                                 "building_garage", "building_house"]
    assert su.kinds_for(["oil"], ("houses",)) == ["building_house"]


@pytest.mark.parametrize("title,kind", [("Xtrdng xe", "building_garage"), ("Khu dån ctr", "building_house")])
def test_new_kinds_are_told_apart_by_their_title(title, kind):
    assert [k for k in bu.PANEL_TITLES if su.title_is(title, k)] == [kind]


def test_only_ticked_buildings_are_opened(monkeypatch):
    game = Fake(monkeypatch, {"building_farm": [5], "building_camp": [5], "building_garage": [7], "building_house": [4, 2, 3]})
    assert game.go(groups=("garage",)).building == "building_garage"
    game.runs, game.pressed = [], []
    assert game.go(groups=("houses",)).level == 2                     # the lowest one, also below level 5
    assert {kind for kind, _ in game.runs} == {"building_house"}


@pytest.mark.parametrize("picked,calls", [(None, 1), (["houses"], 1), ([], 0)])
def test_expansion_hands_the_choice_on(monkeypatch, picked, calls):
    seen = []
    game, task, _ = expansion(monkeypatch, filler_buildings=picked)
    monkeypatch.setattr(su, "run_side_job", lambda *a, **k: seen.append(k["groups"]) or su.SideResult("building_garage", 7, 9e9))
    short_run(task, game)
    assert seen == [su.wanted_groups(picked)] * calls
    assert task.last_result().payload["garage_upgraded"] is bool(calls)


def lacking():
    return [{"task_key": BUILD, "result_type": "INSUFFICIENT_RESOURCES",
             "telemetry": {"main_need": {"oil": 500}, "main_short": ["oil"]}}]


@pytest.mark.parametrize("picked,expected", [(["garage"], ["garage"]), ([], None)])
def test_filler_after_the_building_task_follows_that_tasks_boxes(env, monkeypatch, picked, expected):  # noqa: F811
    asked = []
    monkeypatch.setattr(env[2], "get_effective_task_config",
                        lambda **k: asked.append(k["task_key"]) or {"filler_buildings": picked})
    got = reason(env, lacking())
    assert asked == [BUILD] and (got["filler_buildings"] if got else None) == expected
