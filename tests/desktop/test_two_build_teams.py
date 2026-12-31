"""Hammer counter with one or two construction teams, and the survey that finds the lowest copy of a building."""
import os
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import building_upgrade_task as bu
import city_expansion_task as ce
from tests.desktop.test_building_level_limits import CAMP, FARM, HALL, SHOP, make, picture

HERE = os.path.dirname(os.path.abspath(__file__))
R = bu.BuildingUpgradeResult
# file -> counter shown on it, read by eye from enlarged crops
COUNTS = {
    "alliance_gifts/city_gifts.jpg": "1/2",
    "alliance_gifts/city_gifts_note10.jpg": "0/1",
    "alliance_gifts/city_none.jpg": "1/2",
    "alliance_gifts/city_none_note10.jpg": "1/1",
    "alliance_gifts/city_station.jpg": "1/2",
    "alliance_gifts/city_tasks.jpg": "1/2",
    "alliance_gifts/city_tasks_note10.jpg": "1/1",
    "black_market/city_s10_core.jpg": "2/2",
    "black_market/city_s10_main.jpg": "2/2",
    "black_market/city_s10_zone03.jpg": "2/2",
    "black_market/city_s10_zone04.jpg": "2/2",
    "black_market/port_menu_no_label.jpg": "1/1",
    "building_zones/menu_opening.jpg": "1/2",
    "building_zones/pan_after.jpg": "1/2",
    "building_zones/pan_before.jpg": "1/2",
    "building_zones/zone01.jpg": "2/2",
    "building_zones/zone02.jpg": "0/2",
    "building_zones/zone05.jpg": "2/2",
    "building_zones/zone06.jpg": "2/2",
    "building_zones/zone07.jpg": "2/2",
    "building_zones/zone09.jpg": "2/2",
    "city_expansion/after_away.jpg": "0/1",
    "city_expansion/after_base.jpg": "0/1",
    "city_expansion/beacon_only.jpg": "0/1",
    "city_expansion/city.jpg": "1/1",
    "city_expansion/covered_menu.jpg": "0/1",
    "city_expansion/covered_plot.jpg": "0/1",
    "city_expansion/dev_clear.jpg": "1/1",
    "city_expansion/dev_edge_icon.jpg": "1/1",
    "city_expansion/dev_fog.jpg": "1/1",
    "city_expansion/dev_menu.jpg": "1/1",
    "city_expansion/dev_menu_no_upgrade.jpg": "1/1",
    "city_expansion/dev_plots.jpg": "1/1",
    "city_expansion/dev_plots_sand.jpg": "1/1",
    "city_expansion/dev_plot_menu.jpg": "1/1",
    "city_expansion/dev_repair.jpg": "1/1",
    "city_expansion/dev_repaired.jpg": "1/1",
    "city_expansion/dev_shift_a.jpg": "1/1",
    "city_expansion/dev_shift_b.jpg": "1/1",
    "city_expansion/menu.jpg": "0/1",
    "city_expansion/plot_locked.jpg": "1/1",
    "city_expansion/plot_open.jpg": "0/1",
    "dependency_ring/ring_on_gate.jpg": "0/1",
    "event_boss/map_city.jpg": "0/2",
    "officers/city_note10.jpg": "0/1",
    "officers/city_s10.jpg": "1/1",
    "officers/ring_note10.jpg": "0/1",
    "officers/ring_s10.jpg": "1/1",
    "officers/zone0_s10.jpg": "2/2",
    "officers/zone1_s10.jpg": "2/2",
    "promotion/bubble_p4.jpg": "0/1",
    "promotion/busy1_live.jpg": "1/1",
    "promotion/busy2_live.jpg": "1/1",
    "promotion/busy3_live.jpg": "1/1",
    "promotion/busy_p4.jpg": "0/1",
    "promotion/busy_ring_live.jpg": "1/1",
    "promotion/busy_ring_p4.jpg": "0/1",
    "promotion/city_p4.jpg": "0/1",
    "promotion/city_too_low.jpg": "0/1",
    "promotion/idle_p4.jpg": "0/1",
    "promotion/main_s10.jpg": "0/2",
    "promotion/ready_p4.jpg": "0/1",
    "promotion/ring_p4.jpg": "0/1",
    "promotion/ring_p5.jpg": "1/1",
    "promotion/sent_p4.jpg": "0/1",
    "promotion/start_live.jpg": "1/1",
    "promotion/wall_s10.jpg": "0/2",
    "promotion/way1_s10.jpg": "0/2",
    "promotion/way2_s10.jpg": "0/2",
    "revival_plan/city_forced_bag.jpg": "1/1",
    "revival_plan/city_help_badge.jpg": "1/1",
    "revival_plan/city_hot.jpg": "1/1",
    "revival_plan/city_seven.jpg": "1/1",
    "revival_plan/city_seven_empty.jpg": "1/1",
    "revival_plan/city_tablet.jpg": "1/1",
    "revival_plan/menu_no_ring.jpg": "1/1",
    "revival_plan/menu_officer_no_ring.jpg": "1/1",
    "revival_plan/menu_upgrade_banner_high.jpg": "1/1",
    "revival_plan/ring_building.jpg": "1/1",
    "revival_plan/ring_menu.jpg": "1/1",
    "revival_plan/ring_menu_officer.jpg": "1/1",
    "revival_plan/ring_menu_train.jpg": "1/1",
    "ruins/city_p3.jpg": "0/1",
    "seven_day/city.jpg": "0/1",
    "tech_research/city.jpg": "0/1",
    "tech_research/city_running.jpg": "0/1",
    "tech_research/ring.jpg": "0/1",
    "city_fog_edge.png": "1/1",
    "account_creation/city.png": "2/2",
    "account_creation/fortress.png": "0/1",
    "account_creation/titan_locked.png": "0/1",
    "account_creation/titan_plot2.png": "0/1",
    "black_market/city.png": "2/2",
    "black_market/port_menu.png": "2/2",
    "city_expansion/beacon_faint.png": "0/1",
    "city_expansion/beacon_short.png": "0/1",
    "city_expansion/dev_menu_under_banner.png": "0/1",
    "city_expansion/guide_hand.png": "0/1",
    "city_expansion/guide_hand_edge.png": "0/1",
    "city_expansion/plot_centered.png": "0/1",
    "city_harvest/mineral_ready.png": "2/2",
    "city_harvest/mineral_taken.png": "2/2",
    "dependency_ring/ring_gone.png": "0/1",
    "farm_1228/city_glitter.png": "0/1",
    "layout/note10_city.png": "1/1",
    "layout/s10_city.png": "0/1",
    "revival_research/menu_research_portrait.png": "1/1",
    "z_coin_shop/city.png": "0/1",
    "z_coin_shop/city_chest.png": "0/1",
    "z_coin_shop/city_coin.png": "0/1",
    "z_coin_shop/city_far.png": "1/2",
    "z_coin_shop/city_s10.png": "1/2",
    "z_coin_shop/ring.png": "0/1",
    "z_coin_shop/ring_s10.png": "2/2"
}


def shot(name):
    img = cv2.imread(os.path.join(HERE, "fixtures", name))
    if img is None:
        pytest.skip(f"{name} is not in this copy")
    h, w = img.shape[:2]
    return img if w == 400 else cv2.resize(img, (400, int(h * 400 / w)), interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("name", sorted(COUNTS))
def test_counter_is_read_right_or_not_at_all(name):
    img = shot(name)
    icon = ce.find_build_team_icon(img, .66)
    busy, total = map(int, COUNTS[name].split("/"))
    assert ce.read_team_count(img, icon) in ((busy, total), None)
    assert ce.build_team_is_free(img, icon) is (busy < total)
    assert ce.build_team_is_idle(img, icon) is (busy == 0)            # expansion still speeds up its own building at 1/2


def test_few_counters_stay_unread():
    unread = [n for n in COUNTS if os.path.exists(os.path.join(HERE, "fixtures", n))
              and ce.read_team_count(shot(n), ce.find_build_team_icon(shot(n), .66)) is None]
    assert len(unread) <= 2, unread


@pytest.mark.parametrize("name, state", [("alliance_gifts/city_none.jpg", "IDLE"), ("building_zones/zone02.jpg", "IDLE"),
                                         ("building_zones/zone01.jpg", "BUSY"), ("alliance_gifts/city_none_note10.jpg", "BUSY")])
def test_building_task_uses_the_second_team(name, state):
    status, place, info = make(FARM)._detect_queue_status(shot(name))
    assert status == state and place[0] < .15 and info["reason"].startswith("COUNT_")


# -- lowest copy -----------------------------------------------------------------------------------------------------

def city(monkeypatch, target, levels, blocked=(), **cfg):
    """run() over copies with these levels; only the panels are simulated. Returns (task, result, taps per walk, upgraded)."""
    taps, upgraded, shown = [], [], {}
    copies = [(.2 + .15 * i, .5) for i in range(len(levels))]

    def dress(task):
        monkeypatch.setattr(task, "_normalize_entry_state", lambda: (True, None, task.screen))
        monkeypatch.setattr(task, "_detect_queue_status", lambda *a, **k: ("IDLE", None, {}))
        monkeypatch.setattr(task, "_is_main_city_screen", lambda *a: True)
        monkeypatch.setattr(task, "reset_to_main_zone", lambda *a, **k: True)
        monkeypatch.setattr(task.navigator, "navigate_to_zone", lambda *a, **k: True)
        monkeypatch.setattr(task.navigator, "get_other_zones", lambda key: [])
        monkeypatch.setattr(task.navigator, "get_zones_for_building", lambda key: ["ZONE_00_MAIN"])
        monkeypatch.setattr(task, "_follow_camera", lambda *a: True)
        monkeypatch.setattr(task, "_clear_of_side_icons", lambda *a: True)
        monkeypatch.setattr(task.scanner, "scan_current_view", lambda *a, **k: [
            bu.CandidateBuilding(target, x, y, 0, 0, .9, "ZONE_00_MAIN", 0) for x, y in copies])

        def evaluate(cand, zone_id=None, cancel_token=None):
            if task._check_cancellation(cancel_token):
                return False, R.CANCELLED
            i = min(range(len(copies)), key=lambda i: abs(copies[i][0] - cand.norm_x))
            taps.append((type(task).__name__, i))
            shown["i"] = i
            task._here = (zone_id, cand.norm_x, cand.norm_y)
            res = task._resolve_dependencies(cancel_token)
            return res is R.SUCCESS, res
        monkeypatch.setattr(task, "_evaluate_candidate", evaluate)

    def resolve(self, cancel_token=None, target_key=None):
        if shown["i"] in blocked:
            return R.BLOCKED_BY_CITY_HALL
        return self._level_hold(self.screen if hasattr(self, "screen") else None, target) or R.SUCCESS

    monkeypatch.setattr(bu.BuildingUpgradeTask, "_resolve_dependencies", resolve)
    monkeypatch.setattr(bu, "read_panel_level", lambda img: levels[shown["i"]])
    monkeypatch.setattr(bu.BuildingUpgradeTask, "_panel_kind", lambda self, screen: target)
    real = bu.CopySurvey

    def survey(*a, **k):
        s = real(*a, **k)
        s.screen = np.zeros((844, 400, 3), np.uint8)
        dress(s)
        return s
    monkeypatch.setattr(bu, "CopySurvey", survey)
    task = make(target, np.zeros((844, 400, 3), np.uint8), **cfg)
    dress(task)

    def press():
        upgraded.append(shown["i"])
        return R.INSUFFICIENT_RESOURCES
    monkeypatch.setattr(task, "_handle_resource_guard", press)
    result = task.run()
    return result, [i for who, i in taps if who == "CopySurvey"], [i for who, i in taps if who != "CopySurvey"], upgraded


def test_lowest_copy_is_upgraded(monkeypatch):
    assert city(monkeypatch, FARM, [12, 9, 11]) == (R.INSUFFICIENT_RESOURCES, [0, 1, 2], [1], [1])


def test_a_mine_at_the_free_level_ends_the_search(monkeypatch):
    result, seen, tapped, upgraded = city(monkeypatch, FARM, [12, 5, 11])
    assert (seen, tapped, upgraded) == ([0, 1], [1], [1])


def test_the_lowest_level_of_last_time_ends_the_search(monkeypatch):
    seen = {}
    real = bu.BuildingUpgradeTask._finalize_run
    monkeypatch.setattr(bu.BuildingUpgradeTask, "_finalize_run",
                        lambda self: (seen.update({type(self).__name__: dict(self._copy_floors)}), real(self))[1])
    assert city(monkeypatch, FARM, [12, 9, 11, 9])[1] == [0, 1, 2, 3] and seen["BuildingUpgradeTask"] == {FARM: 9}
    assert city(monkeypatch, FARM, [12, 9, 11, 9], copy_floors={FARM: 9}) == (R.INSUFFICIENT_RESOURCES, [0, 1], [1], [1])
    # every copy went up since: all are opened once more and the new lowest level is remembered
    assert city(monkeypatch, FARM, [12, 10, 11], copy_floors={FARM: 9})[1:] == ([0, 1, 2], [1], [1])
    assert seen["BuildingUpgradeTask"] == {FARM: 10}


def test_blocked_and_capped_copies_are_passed_over(monkeypatch):
    assert city(monkeypatch, SHOP, [7, 8, 10], blocked=(0,))[1:] == ([0, 1, 2], [1], [1])


def test_nothing_to_upgrade_opens_every_panel_only_once(monkeypatch):
    assert city(monkeypatch, SHOP, [10, 10]) == (R.LEVEL_LIMIT_REACHED, [0, 1], [], [])
    assert city(monkeypatch, FARM, [8, 9], blocked=(0, 1)) == (R.BLOCKED_BY_CITY_HALL, [0, 1], [], [])


def test_an_unread_level_comes_last(monkeypatch):
    assert city(monkeypatch, FARM, [None, 9])[3] == [1]


def test_unique_buildings_need_no_survey(monkeypatch):
    assert city(monkeypatch, HALL, [7])[1:] == ([], [0], [0])


def test_survey_never_follows_a_prerequisite():
    task = make(HALL, picture("up_needs_training.png"))
    task.LOOK_ONLY = True
    assert task._resolve_dependencies() is R.SUCCESS and task.adapter.taps == []


def test_filler_jobs_do_not_survey_twice():
    import inspect
    import side_upgrade
    assert "config.lowest_first = False" in inspect.getsource(side_upgrade.run_side_job)
