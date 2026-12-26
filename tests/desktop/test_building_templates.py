"""Anh mau cong trinh tren anh that cua S10+ (khao sat 26/12/2026, ten that doc tu bang nang cap)."""
import os
import sys

import cv2
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from building_upgrade_task import BUILDING_NAMES_VI, CityScanner, LandmarkStore  # noqa: E402

STORE = LandmarkStore(os.path.join(ROOT, "screenshots", "building_upgrade"))


def hits(zone, building):
    img = cv2.imread(os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones", zone + ".jpg"))
    assert img is not None
    return [(c.screen_x, c.screen_y) for c in CityScanner(None, STORE, building).scan_current_view(img)]


@pytest.mark.parametrize("zone,building,spot", [
    ("zone01", "building_garage", (260, 575)),
    ("zone05", "building_training_grounds", (150, 540)),
    ("zone05", "building_medic_station", (116, 570)),
    ("zone06", "building_farm", (205, 580)),
    ("zone06", "building_oil_refinery", (301, 488)),
    ("zone06", "building_workshop", (52, 440)),        # Xuong co gioi: truoc day bi trao voi Xuong cong nghe
    ("zone07", "building_workshop", (110, 512)),
    ("zone07", "building_camp", (112, 390)),
    ("zone06", "building_dispatch_center", (184, 335)),    # toa toi mau co chao xoay, ben phai Xuong cong nghe
    ("zone09", "building_mineral_mine", (217, 449)),
    ("zone09", "building_mineral_mine", (323, 413)),
])
def test_building_is_found_where_it_stands(zone, building, spot):
    found = hits(zone, building)
    assert any(abs(x - spot[0]) <= 14 and abs(y - spot[1]) <= 14 for x, y in found), found


@pytest.mark.parametrize("zone,building", [
    ("zone01", "building_camp"), ("zone01", "building_medic_station"), ("zone01", "building_workshop"),
    ("zone05", "building_garage"), ("zone05", "building_mineral_mine"), ("zone07", "building_mineral_mine"),
    ("zone01", "building_dispatch_center"), ("zone05", "building_dispatch_center"),
    ("zone07", "building_garage"), ("zone06", "building_recon_center"),
])
def test_building_is_not_seen_where_there_is_none(zone, building):
    assert hits(zone, building) == []


def test_workshop_and_technology_workshop_are_not_swapped():
    assert BUILDING_NAMES_VI["building_workshop"].startswith("Xưởng cơ giới")
    assert BUILDING_NAMES_VI["building_factory"].startswith("Xưởng công nghệ")
    orange = STORE.get_template("building_workshop").mean(axis=(0, 1))
    tower = STORE.get_template("building_factory").mean(axis=(0, 1))
    assert orange[2] - orange[0] > 20 > tower[2] - tower[0]


def test_second_tap_only_for_a_mine_with_a_full_bubble():
    from building_upgrade_task import BuildingUpgradeTask
    img = cv2.imread(os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones", "zone06.jpg"))
    task = BuildingUpgradeTask.__new__(BuildingUpgradeTask)
    task.store = STORE
    farm = next(c for c in CityScanner(None, STORE, "building_farm").scan_current_view(img)
                if abs(c.screen_x - 205) < 14 and abs(c.screen_y - 580) < 14)
    assert task._has_bubble(img, farm)
    workshop = CityScanner(None, STORE, "building_workshop").scan_current_view(img)[0]
    assert not task._has_bubble(img, workshop)
    clean = img.copy()
    clean[farm.screen_y - 90:farm.screen_y - 15, farm.screen_x - 40:farm.screen_x + 40] = 60
    assert not task._has_bubble(clean, farm)


def test_mineral_bubble_is_recognised():
    from building_upgrade_task import BuildingUpgradeTask
    img = cv2.imread(os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones", "zone09.jpg"))
    task = BuildingUpgradeTask.__new__(BuildingUpgradeTask)
    task.store = STORE
    mines = CityScanner(None, STORE, "building_mineral_mine").scan_current_view(img)
    assert len(mines) >= 3 and any(task._has_bubble(img, m) for m in mines)


def test_dispatch_center_and_mineral_mines_have_a_zone_that_shows_them():
    from building_upgrade_task import ZoneNavigator
    zones = ZoneNavigator(None, STORE, os.path.join(ROOT, "config", "building_zones.json"))
    assert zones.get_zones_for_building("building_mineral_mine") == ["ZONE_09_MINERAL"]
    assert zones.get_zones_for_building("building_dispatch_center") == ["ZONE_06_RESOURCE_B", "ZONE_07_MILITARY"]
