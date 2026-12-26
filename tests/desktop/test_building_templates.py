"""Anh mau cong trinh tren anh that cua S10+ (khao sat 26/12/2026, ten that doc tu bang nang cap)."""
import os
import sys

import cv2
import numpy as np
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
    ("zone02", "building_embassy", (289, 582)),          # the alliance gift floats above it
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
    ("zone01", "building_embassy"), ("zone05", "building_embassy"), ("zone09", "building_embassy"),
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


def _spots(zone, building):
    img = cv2.imread(os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones", zone))
    return [(c.screen_x, c.screen_y) for c in CityScanner(None, STORE, building).scan_current_view(img)]


@pytest.mark.parametrize("zone, building, places", [
    ("zone05.jpg", "building_medic_station", [(48, 330), (85, 354), (249, 419), (292, 446), (113, 578), (158, 617)]),
    ("zone05.jpg", "building_training_grounds", [(122, 378), (161, 404), (209, 448), (253, 477), (151, 539), (198, 571)]),
    ("zone05.jpg", "building_farm", [(54, 466), (95, 496)]),
    ("zone06.jpg", "building_farm", [(109, 506), (156, 540), (205, 574), (255, 610)]),
    ("zone09.jpg", "building_mineral_mine", [(220, 450), (253, 422), (288, 390), (326, 414)]),
    ("zone06.jpg", "building_house", [(195, 243), (244, 272), (297, 300), (353, 330)]),
])
def test_every_copy_is_found_and_nothing_else(zone, building, places):
    found = _spots(zone, building)
    for x, y in places:
        assert any(abs(x - a) < 20 and abs(y - b) < 20 for a, b in found), (x, y, found)
    # Oil wells / farms of the next row may show at the edge; nothing may stand between known places.
    assert len(found) <= len(places) + (2 if building == "building_farm" else 0), found


def test_the_pier_by_the_garage_is_no_medic_station():
    assert _spots("zone01.jpg", "building_medic_station") == []


class _City:
    """Every capture is a new picture; the menu shows once `menu_after` taps were made."""

    target_width, norm_height = 400, 844

    def __init__(self, menu_after):
        self.taps, self.menu_after = 0, menu_after


def _tap_candidate(building, menu_after):
    from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask, CandidateBuilding
    city = _City(menu_after)
    task = BuildingUpgradeTask(city, BuildingUpgradeConfig(), sleep_fn=lambda s: None)
    task._capture_screen = lambda: np.full((844, 400, 3), 60 + city.taps * 40, np.uint8)
    task._click_norm = lambda x, y: setattr(city, "taps", city.taps + 1) or True
    task._press_esc = lambda **kw: True
    task._match_up_menu = lambda screen, cand=None: (.5, .5, .9, "TEST") if city.taps >= menu_after else None
    task._match_landmark = lambda *a, **kw: None                    # stop at "panel did not open"
    cand = CandidateBuilding(building, .3, .5, 120, 422, .9, 0)
    task._last_screen = None
    task._evaluate_candidate(cand)
    return cand


def test_mine_is_tapped_again_when_the_first_tap_only_collected():
    cand = _tap_candidate("building_farm", menu_after=2)
    assert cand.click_attempts == 2 and cand.up_confirmed


def test_embassy_is_tapped_again_when_the_first_tap_only_helped_the_alliance():
    cand = _tap_candidate("building_embassy", menu_after=2)     # live: "Da tro giup tat ca minh huu", no menu
    assert cand.click_attempts == 2 and cand.up_confirmed


def test_no_second_tap_when_the_menu_opened_or_it_is_no_mine():
    assert _tap_candidate("building_farm", menu_after=1).click_attempts == 1
    camp = _tap_candidate("building_camp", menu_after=2)
    assert camp.click_attempts == 1 and not camp.up_confirmed


def test_dispatch_center_and_mineral_mines_have_a_zone_that_shows_them():
    from building_upgrade_task import ZoneNavigator
    zones = ZoneNavigator(None, STORE, os.path.join(ROOT, "config", "building_zones.json"))
    assert zones.get_zones_for_building("building_mineral_mine") == ["ZONE_09_MINERAL"]
    assert zones.get_zones_for_building("building_dispatch_center") == ["ZONE_06_RESOURCE_B", "ZONE_07_MILITARY"]


def _open_beside_neighbour(monkeypatch, menu_of, building="building_training_grounds"):
    """Tap the ground at (155, 438); ``menu_of(tap)`` says where the building stands whose menu then shows."""
    import building_upgrade_task as but
    monkeypatch.setattr(but, "camera_map", lambda a, b, moved=False: lambda x, y: (x, y))
    taps = []
    task = but.BuildingUpgradeTask(_City(0), but.BuildingUpgradeConfig(), sleep_fn=lambda s: None)
    task._phone_checks = True
    task._capture_screen = lambda: np.full((844, 400, 3), 60 + min(len(taps), 4) * 40, np.uint8)
    task._click_norm = lambda x, y: taps.append((round(x * 400), round(y * 844))) or True
    task._press_esc = lambda **kw: True

    def up(screen, cand=None):
        if not taps:
            return None
        at = menu_of(taps[-1])
        if at is None:
            return None
        x, y = at
        return ((x + 33) / 400, (y + 54) / 844, .9, "TEST")

    task._match_up_menu = up
    task._match_landmark = lambda *a, **kw: None                    # stop at "panel did not open"
    cand = but.CandidateBuilding(building, .3875, .519, 155, 438, .9, 0)
    task._last_screen = None
    task._evaluate_candidate(cand)
    return taps


def test_menu_of_a_neighbour_is_noticed_and_the_building_tapped_beside_its_middle(monkeypatch):
    # Live on the S10+: the middle of the Lv.12 ground belongs to the tap area of the Lv.17 one at (197, 465).
    taps = _open_beside_neighbour(monkeypatch, lambda t: (197, 465) if t[0] > 150 else (155, 438))
    assert taps[0] == (155, 438)
    assert 140 <= taps[1][0] <= 150 and 428 <= taps[1][1] <= 436    # away from the neighbour
    assert abs(taps[2][0] - 188) < 3 and abs(taps[2][1] - 492) < 3  # UP of the right building


def test_second_tap_that_got_lost_is_repeated(monkeypatch):
    seen = []

    def menu(tap):
        seen.append(tap) if tap != (seen or [None])[-1] else None
        return (197, 465) if len(seen) == 1 else None if len(seen) == 2 else (155, 438)

    taps = _open_beside_neighbour(monkeypatch, menu)
    assert taps[2] == (155, 438) and len(taps) == 4                 # neighbour, lost, own menu, UP


def test_menu_with_more_buttons_is_not_judged_by_the_place_of_up(monkeypatch):
    # The camp's menu fans out: UP stood at (-76, +96) from it on the S10+.
    assert len(_open_beside_neighbour(monkeypatch, lambda t: (46, 480), "building_camp")) == 2


def test_building_under_the_queue_drawer_handle_is_dragged_clear_first():
    # Live: a steel mill at (40, 361) opened the queue drawer, and the repeated taps landed in its speed-up window.
    import building_upgrade_task as but
    task = but.BuildingUpgradeTask(_City(0), but.BuildingUpgradeConfig(), sleep_fn=lambda s: None)
    drags, frame = [], np.zeros((844, 400, 3), np.uint8)
    task.navigator._swipe_with_icon_dodge = lambda *a: drags.append(a) or True

    def cand(x, y):
        return but.CandidateBuilding("building_steel_mill", x / 400, y / 844, x, y, .9, 0)

    def follow(c, *a, to=(148, 361)):
        c.screen_x, c.screen_y = to
        return True

    task._follow_camera = follow
    mill = cand(40, 361)
    assert task._clear_of_side_icons(mill, frame, "Z") and len(drags) == 1 and mill.screen_x == 148
    assert task._clear_of_side_icons(cand(120, 361), frame, "Z") and len(drags) == 1
    task._follow_camera = lambda c, *a: follow(c, to=(41, 361))         # the drag did not move the city
    assert not task._clear_of_side_icons(cand(40, 361), frame, "Z")


def test_own_menu_needs_no_second_tap(monkeypatch):
    assert len(_open_beside_neighbour(monkeypatch, lambda t: (155, 438))) == 2      # the building, then UP


def test_upgrade_panel_is_never_taken_for_the_exit_dialog():
    from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask
    taps = []
    phone = type("Phone", (), {"click": lambda self, x, y: taps.append((x, y))})()
    task = BuildingUpgradeTask(phone, BuildingUpgradeConfig(), sleep_fn=lambda s: None)
    panel = cv2.imread(os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones", "panel.jpg"))
    assert not task._handle_exit_game_modal(panel) and taps == []


def test_the_name_on_the_panel_is_read():
    from building_upgrade_task import read_panel_building
    panel = cv2.imread(os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones", "panel.jpg"))
    key, score, _ = read_panel_building(panel)
    assert key == "building_training_grounds" and score > .75


def test_buildings_are_followed_when_the_camera_pans():
    """The city is drawn in perspective: a copy far away and one close by move by different amounts."""
    from building_upgrade_task import camera_map
    folder = os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones")
    before, after = (cv2.imread(os.path.join(folder, f)) for f in ("pan_before.jpg", "pan_after.jpg"))
    move = camera_map(before, after)
    for spot, want in (((141, 615), (183, 570)), ((323, 476), (357, 432))):
        assert np.hypot(*np.subtract(move(*spot), want)) < 14
    x, y = camera_map(before, before)(200, 420)
    assert abs(x - 200) < 1 and abs(y - 420) < 1
    assert camera_map(before, np.zeros_like(before)) is None


def test_a_mine_at_work_is_not_tapped_again():
    """Its menu has no UP but "speed up with gold", right below the building."""
    from building_upgrade_task import BuildingUpgradeTask
    before = BuildingUpgradeTask._menu_open
    BuildingUpgradeTask._menu_open = lambda self, screen: True
    try:
        assert _tap_candidate("building_farm", menu_after=9).click_attempts == 1
    finally:
        BuildingUpgradeTask._menu_open = before


def test_menu_of_a_building_is_recognised():
    from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask
    task = BuildingUpgradeTask(None, BuildingUpgradeConfig(), sleep_fn=lambda s: None)
    folder = os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones")
    assert task._menu_open(cv2.imread(os.path.join(folder, "pan_after.jpg")))
    for name in ("pan_before.jpg", "zone01.jpg", "zone05.jpg", "zone06.jpg", "zone07.jpg", "zone09.jpg"):
        assert not task._menu_open(cv2.imread(os.path.join(folder, name))), name


def test_up_button_is_seen_while_the_menu_is_still_opening():
    from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask
    task = BuildingUpgradeTask(None, BuildingUpgradeConfig(), sleep_fn=lambda s: None)
    folder = os.path.join(ROOT, "tests", "desktop", "fixtures", "building_zones")
    x, y, *_ = task._match_up_menu(cv2.imread(os.path.join(folder, "menu_opening.jpg")))
    assert abs(x * 400 - 147) < 8 and abs(y * 844 - 336) < 8
    for name in ("pan_before.jpg", "zone01.jpg", "zone05.jpg", "zone06.jpg", "zone07.jpg", "zone09.jpg"):
        assert task._match_up_menu(cv2.imread(os.path.join(folder, name))) is None, name
