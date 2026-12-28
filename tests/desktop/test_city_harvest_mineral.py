"""Khoang san: mo o phia dong zone B, mo khi Chu thanh Lv.20. Anh that S10+ 26/12/2026: 4 bong bong, bam mot cai la het."""
import os
import sys

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import test_city_harvest_bubbles as sim  # noqa: E402
from city_harvest_bubbles import REGION_ROUTES, BubbleDetector  # noqa: E402
from city_harvest_task import CityHarvestConfig, CityHarvestResult, CityHarvestTask  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "city_harvest")


def shot(name):
    return cv2.imread(os.path.join(FIX, name))


def run(bubbles, level, hud=None, **city_kw):
    case = sim.TestCityHarvestBubbles()
    case.setUp()
    case.config = CityHarvestConfig(max_stabilize_attempts=3, timeout_s=5.0, post_tap_delay_s=0.0, city_level=level)
    city = sim.SimulatedCity(bubbles, **city_kw)
    if hud is not None:
        plain = city.capture_game_area

        def capture():
            img = plain()
            img[:95] = hud[:95]
            return img
        city.capture_game_area = capture
    task = case.make_task(city)
    result = task.run()
    return result, task.status()["harvest_report"], city, case.resets


FULL = [("food", *sim.at_region("RESOURCE_A", 200, 500)), ("oil", *sim.at_region("RESOURCE_A", 150, 400)),
        ("steel", *sim.at_region("RESOURCE_A", 250, 600))]
MINERAL = ("mineral", *sim.at_region("RESOURCE_MINERAL", 180, 400))


def test_real_bubbles_are_seen_and_gone_after_one_tap():
    detector = BubbleDetector(template_dir=os.path.join(ROOT, "patterns", "CityHarvest"))
    before, after = detector.detect(shot("mineral_ready.png")), detector.detect(shot("mineral_taken.png"))
    assert len(before["mineral"]) == 4 and not after["mineral"]
    assert not before["food"] and not before["oil"] and not before["steel"]


def test_route_is_the_calibrated_one():
    import json
    zones = json.load(open(os.path.join(ROOT, "config", "building_zones.json"), encoding="utf-8"))["zones"]
    zones = zones.values() if isinstance(zones, dict) else zones
    route = next(z["swipe_sequence"] for z in zones if z["zone_id"] == "ZONE_09_MINERAL")
    assert REGION_ROUTES["RESOURCE_MINERAL"] == tuple((s["direction"], s["distance"]) for s in route)


@pytest.mark.parametrize("level", [20, 23, None])
def test_only_mineral_left_goes_straight_to_the_mines(level):
    result, report, city, resets = run(FULL + [MINERAL], level)
    assert result == CityHarvestResult.SUCCESS and report["harvested_types"] == ["food", "mineral", "oil", "steel"]
    assert report["regions_visited"] == ["RESOURCE_A", "RESOURCE_MINERAL"] and len(city.clicks) == 4 and resets == 2


def test_from_region_b_the_mines_need_no_reset():
    result, report, city, resets = run([FULL[0], MINERAL], 21)
    assert report["regions_visited"] == ["RESOURCE_A", "RESOURCE_B", "RESOURCE_MINERAL"] and resets == 2
    assert report["harvested_types"] == ["food", "mineral"]
    assert len(city.swipes) == len(REGION_ROUTES["RESOURCE_A"]) + len(REGION_ROUTES["RESOURCE_MINERAL"])


def test_low_hall_or_a_bar_without_mineral_does_not_go_there():
    result, report, *_ = run(FULL + [MINERAL], 19)
    assert result == CityHarvestResult.SUCCESS and report["regions_visited"] == ["RESOURCE_A"]
    assert report["locked_types"] == ["mineral"]
    young = cv2.imread(os.path.join(os.path.dirname(FIX), "city_expansion", "after_base.jpg"))
    assert run(FULL + [MINERAL], None, young)[1]["regions_visited"] == ["RESOURCE_A"]
    old = shot("mineral_ready.png")
    assert "RESOURCE_MINERAL" in run(FULL + [MINERAL], None, old)[1]["regions_visited"]


def test_map_edge_before_the_mines_is_not_a_failure():
    case = sim.TestCityHarvestBubbles()
    case.setUp()
    case.config.city_level = 22
    city = sim.SimulatedCity(FULL)
    swipe, reset = city.swipe, city.reset_camera
    state = {"resets": 0, "left": 99}

    def counted_reset():
        state["resets"] += 1
        state["left"] = 99 if state["resets"] == 1 else 3          # chi 3 lan keo dau an, sau do cham mep ban do
        return reset()

    def limited(*args, **kwargs):
        if state["left"] > 0:
            state["left"] -= 1
            swipe(*args, **kwargs)
    city.reset_camera, city.swipe = counted_reset, limited
    task = case.make_task(city)
    assert task.run() == CityHarvestResult.SUCCESS, task.status()["error"]
    assert task.status()["harvest_report"]["not_found_types"] == ["mineral"]
