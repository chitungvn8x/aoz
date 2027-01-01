"""Gather with "Ngẫu nhiên" ticked: every march draws its own resource type."""
import random
from unittest.mock import patch

import numpy as np
import pytest

import gather_task as gt
from aoz_desktop.core.task_registry import get_default_config, get_task_ui_schema
from aoz_desktop.core.task_ui_schema_adapter import TaskUiSchemaAdapter

G, S = gt.GatherResult, gt.GameState


class Rig:
    """The real run() and scan pass; mines exist only for ``found`` types."""

    def __init__(self, found, marches=3, seed=1, **cfg):
        config = gt.GatherConfig(resource_type="oil_field", max_dispatches=marches, max_level=3, min_level=2, **cfg)
        self.task = t = gt.GatherTask(type("A", (), {"click": lambda *a: None})(), config)
        t.rng = random.Random(seed)
        self.searched, self.sent = [], []
        t._capture_screenshot = lambda: np.zeros((844, 400, 3), np.uint8)
        t._ensure_world_map = lambda: (True, S.WORLD_MAP_READY)
        t._open_resource_search = lambda: (True, S.RESOURCE_SEARCH_BASE)
        t._set_search_level = lambda level: True
        t._wait_for_state = lambda *a, **k: (True, S.WORLD_MAP_READY)
        t._press_esc = lambda: None
        t._handle_search_failed = lambda sc: True
        self.tab = None
        t.frames["resource_search"].click_box = self.click_box
        t._scan_level = lambda: self.scan(found)
        t._gather_unclaimed = self.gather

    def click_box(self, name, adapter, screenshot):
        self.tab = name
        return True

    def scan(self, found):
        assert self.tab == self.task.config.resource_type
        self.searched.append((self.tab, self.task.current_level))
        return (S.RESOURCE_ACTION_MENU if self.tab in found else S.RESOURCE_SEARCH_FAILED), None

    def gather(self):
        self.sent.append(self.tab)
        self.task.successful_dispatches += 1
        return True, None


@pytest.fixture(autouse=True)
def quick():
    with patch.object(gt.time, "sleep"), patch.object(gt.gather_scheduler, "prewarm_easyocr_reader"):
        yield


def test_every_march_draws_again():
    rig = Rig(gt.RESOURCE_NAMES_VI, marches=30, random_resource=True)
    assert rig.task.run() is G.TEST_LIMIT_REACHED
    assert set(rig.sent) == set(gt.RESOURCE_NAMES_VI) and len(rig.sent) == 30
    assert "gold_mine" not in rig.sent


def test_missing_type_goes_through_all_levels_before_another_is_drawn(capsys):
    rig = Rig({"steel_mill"}, marches=1, random_resource=True, max_scan_passes=2, seed=3)
    assert rig.task.run() is G.TEST_LIMIT_REACHED
    assert rig.sent == ["steel_mill"]
    order = list(dict.fromkeys(t for t, _ in rig.searched))
    assert len(order) > 1, "pick a seed whose first draw is not steel_mill"
    for kind in order[:-1]:
        assert [level for t, level in rig.searched if t == kind] == [3, 2, 3, 2]
    out = capsys.readouterr().out
    assert "đổi sang Quặng sắt" in out and gt.RESOURCE_NAMES_VI[order[0]] in out


def test_nothing_anywhere_ends_after_every_type_once():
    rig = Rig(set(), marches=1, random_resource=True, max_scan_passes=1)
    assert rig.task.run() is G.RESOURCE_NOT_FOUND
    assert sorted(t for t, level in rig.searched if level == 3) == sorted(gt.RESOURCE_NAMES_VI)


def test_type_without_a_tab_is_not_drawn():
    rig = Rig(gt.RESOURCE_NAMES_VI, marches=20, random_resource=True)
    rig.task.frames["resource_search"].boxes = {"farmstead": 1, "oil_field": 1, "go": 1}
    rig.task.run()
    assert set(rig.sent) == {"farmstead", "oil_field"}


def test_old_scripts_behave_as_before():
    rig = Rig({"steel_mill"}, marches=1, max_scan_passes=2)
    assert rig.task.run() is G.RESOURCE_NOT_FOUND
    assert {t for t, _ in rig.searched} == {"oil_field"} and len(rig.searched) == 4
    assert gt.GatherConfig(resource_type="oil_field").random_resource is False
    assert get_default_config("gather_task")["random_resource"] is False


def test_the_checkbox_locks_the_dropdown_in_the_schema():
    schema = get_task_ui_schema("gather_task")
    assert list(schema)[:2] == ["resource_type", "random_resource"]
    assert schema["random_resource"]["type"] == "boolean" and schema["random_resource"]["title"] == "Ngẫu nhiên"
    fields = {d.key: d for d in TaskUiSchemaAdapter.adapt_schema("gather_task", schema)}
    assert fields["resource_type"].disabled_by == "random_resource" and fields["max_level"].disabled_by is None


@pytest.mark.parametrize("value, expected", [(None, False), (False, False), ("false", False), (True, True), ("true", True)])
def test_adapter_passes_the_choice_and_reports_what_was_sent(value, expected):
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    seen = {}

    class Fake(gt.GatherTask):
        def __init__(self, adapter, config):
            seen["config"] = config
            super().__init__(adapter, config)

        _detect_state = lambda self, sc: S.WORLD_MAP_READY

        def run(self):
            self.dispatched_fleets = [{"travel_time": 5, "resource_type": "steel_mill"}, {"travel_time": 5, "resource_type": "farmstead"}]
            return G.QUEUE_FULL

    device = type("A", (), {"capture_game_area": lambda self: np.zeros((844, 400, 3), np.uint8)})()
    task = UnifiedTaskAdapter("gather_task", device)
    task._start_time = 0
    task._gather_return_plan = lambda *a, **k: {"next_wake_at": None, "fleets_out": 2, "refill_retry": False, "fleets": []}
    cfg = {"resource_type": "oil", "fleet_count": 2}
    if value is not None:
        cfg["random_resource"] = value
    with patch.object(gt, "GatherTask", Fake), patch("fleet_tracker.count_when_visible", lambda t, c, first=None, **k: (0, first)):
        result = task._run_gather_task(cfg)
    assert seen["config"].random_resource is expected
    if expected:
        assert result.telemetry["resource_type"] == "farmstead" and "Quặng sắt, Lương thực" in result.summary
    else:
        assert result.telemetry["resource_type"] == "oil_field" and "ngẫu nhiên" not in result.summary


# --- locked tab: the yellow frame shows which tab is open ---

def panel(tab):
    import os
    import cv2
    low = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "gather_fill", f"tab_{tab}.png"))
    img = np.zeros((822 if tab == "oil_field" else 844, 400, 3), np.uint8)
    img[-low.shape[0]:] = low
    return img


@pytest.mark.parametrize("tab", ["farmstead", "oil_field", "other"])
def test_open_tab_on_real_panels(tab):
    assert gt.selected_search_tab(panel(tab), gt.GatherFrame("resource_search").boxes) == tab


def test_no_frame_seen_is_unknown():
    assert gt.selected_search_tab(np.zeros((844, 400, 3), np.uint8), gt.GatherFrame("resource_search").boxes) is None


def test_a_tab_that_does_not_open_is_replaced_and_the_next_type_gets_all_passes(capsys):
    rig = Rig({"farmstead"}, marches=1, random_resource=True, max_scan_passes=2, seed=3)
    rig.task._capture_screenshot = lambda: panel("farmstead")     # every other type stays locked
    rig.task._scan_level = lambda: (rig.searched.append(rig.task.config.resource_type)
                                    or (S.RESOURCE_ACTION_MENU if len(rig.searched) == 3 else S.RESOURCE_SEARCH_FAILED, None))
    assert rig.task.run() is G.TEST_LIMIT_REACHED                 # found in the second pass
    assert rig.searched == ["farmstead"] * 3 and len(rig.task._tried_resources) > 1 and "chưa mở khóa" in capsys.readouterr().out


def test_a_fixed_type_is_not_checked():
    rig = Rig({"oil_field"}, marches=1)
    rig.task._capture_screenshot = lambda: panel("farmstead")
    assert rig.task.run() is G.TEST_LIMIT_REACHED and rig.sent == ["oil_field"]


# --- a type the city level still locks: the tab opens and a mine is found, but the game refuses the fleet ---

def test_types_above_a_known_city_level_are_never_drawn():
    rig = Rig(gt.RESOURCE_NAMES_VI, marches=30, random_resource=True, city_level=14)
    assert rig.task.run() is G.TEST_LIMIT_REACHED and set(rig.sent) == {"farmstead", "oil_field"}
    rig = Rig(gt.RESOURCE_NAMES_VI, marches=30, random_resource=True, city_level=19)
    rig.task.run()
    assert set(rig.sent) == {"farmstead", "oil_field", "steel_mill"}


def refusing_rig(locked, **cfg):
    """The real _gather_found_mine; the game shows its banner for the ``locked`` types."""
    rig = Rig(gt.RESOURCE_NAMES_VI, **cfg)
    t, rig.escapes = rig.task, 0

    def handle():
        if t.config.resource_type in locked:
            t._locked_resources.add(t.config.resource_type)
            return False, S.WORLD_MAP_READY
        return True, S.GATHER_FORMATION

    def formation():
        rig.gather()
        return True, S.WORLD_MAP_READY

    def esc():
        rig.escapes += 1

    t._handle_resource_found, t._handle_formation, t._press_esc = handle, formation, esc
    t._gather_unclaimed = t._gather_found_mine
    return rig


def test_a_refused_type_is_replaced_for_the_same_march_and_never_drawn_again(capsys):
    rig = refusing_rig({"steel_mill", "mineral_mine"}, marches=20, random_resource=True)
    assert rig.task.run() is G.TEST_LIMIT_REACHED
    assert len(rig.sent) == 20 and set(rig.sent) == {"farmstead", "oil_field"}
    tabs = [tab for tab, _ in rig.searched]
    assert tabs.count("steel_mill") <= 1 and tabs.count("mineral_mine") <= 1
    assert "chưa mở khóa ở cấp thành phố này; đổi sang" in capsys.readouterr().out


def test_everything_refused_ends_on_the_map_without_an_extra_esc():
    rig = refusing_rig(set(gt.RESOURCE_NAMES_VI), random_resource=True)
    assert rig.task.run() is G.RESOURCE_NOT_FOUND and rig.escapes == 0


def test_a_fixed_locked_type_gives_way_to_the_open_ones():
    """Farm_Phone_04 2027-01-01: iron ore needs Lv.15, the Lv.13 city sent no fleet at all."""
    rig = refusing_rig({"oil_field", "mineral_mine"}, marches=3)
    assert rig.task.run() is G.TEST_LIMIT_REACHED
    assert len(rig.sent) == 3 and set(rig.sent) <= {"farmstead", "steel_mill"}
    assert rig.task.locked_choice == "oil_field"


def test_a_fixed_type_above_the_known_city_level_is_not_even_tried():
    rig = Rig(gt.RESOURCE_NAMES_VI, marches=2, city_level=13)
    rig.task.config.resource_type = "steel_mill"
    assert rig.task.run() is G.TEST_LIMIT_REACHED
    assert len(rig.sent) == 2 and set(rig.sent) <= {"farmstead", "oil_field"}


@pytest.mark.parametrize("name, locked", [("mineral_20", True), ("steel_15", True), ("no_banner", False)])
def test_the_banner_is_read_on_real_frames(name, locked):
    import cv2
    from pathlib import Path
    shot = cv2.imread(str(Path(__file__).parent / "fixtures" / "gather_locked" / f"{name}.png"))
    assert gt.says_locked(shot) is locked


def test_the_fleet_limit_with_two_buttons_is_a_full_queue():
    import cv2
    from pathlib import Path
    folder = Path(__file__).parent / "fixtures"
    task = Rig(gt.RESOURCE_NAMES_VI).task
    assert task._detect_state(cv2.imread(str(folder / "gather_locked" / "fleet_limit_two_buttons.png"))) is S.QUEUE_FULL
    assert task._detect_state(np.zeros((822, 400, 3), np.uint8)) is S.UNKNOWN
