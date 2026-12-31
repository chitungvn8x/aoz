"""Viec phu cho doi xay (side_upgrade): doc bang nang cap that, luat chon cong trinh, va noi vao task Khai pha."""
import os
import sys
import time

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import building_upgrade_task as bu  # noqa: E402
import city_expansion_task as ce  # noqa: E402
import side_upgrade as su  # noqa: E402
from side_upgrade import Row  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
R, B = ce.CityExpansionResult, bu.BuildingUpgradeResult
NEED = {"food": 72930, "oil": 72930}


def picture(name):
    img = cv2.imread(os.path.join(FIX, *name.split("/")))
    assert img is not None, name
    return img


# -- doc bang -----------------------------------------------------------------
def test_main_hall_short_of_oil_is_read_from_the_panel():
    rows = su.read_rows(picture("side_upgrade/hall_short_oil.png"))
    assert rows == [Row("other", True), Row("other", True), Row("food", True, 193256, 155910), Row("oil", False, 155538, 155910)]
    assert su.main_need(picture("side_upgrade/hall_short_oil.png")) == ({"food": 155910, "oil": 155910}, ["oil"])


def test_big_numbers_and_all_resources():
    need, short = su.main_need(picture("side_upgrade/embassy_short_oil.png"))
    assert need == {"oil": 1490350, "iron": 298070, "rare": 127740} and short == ["oil"]


def test_busy_team_shows_as_an_unmet_condition():
    rows = su.read_rows(picture("side_upgrade/team_busy_row.png"))
    assert rows == [Row("other", False), Row("hall", True), Row("food", True, 51110, 330), Row("oil", False, 180, 770)]


def test_nothing_short_needs_no_reading():
    assert su.main_need(picture("city_expansion/up_paid.jpg")) == ({}, [])


def test_missing_marker_makes_the_row_unclear():
    img = picture("side_upgrade/hall_short_oil.png")
    img[640:670, 320:396] = 30                      # mat nut Nhieu hon cua dong dau
    assert su.read_rows(img)[-1].kind == "?" and su.main_need(img) is None


@pytest.mark.parametrize("name,seconds", [
    ("side_upgrade/hall_short_oil.png", 28343), ("side_upgrade/embassy_short_oil.png", 119608),
    ("side_upgrade/team_busy_row.png", 0), ("city_expansion/up_paid.jpg", 720), ("city_expansion/up_forward.jpg", 14570),
])
def test_build_time_is_read_with_its_leading_part(name, seconds):
    assert su.read_clock(picture(name)) == seconds


# -- luat chon ------------------------------------------------------------------
def rows(food=(40000, 0), oil=(192170, 10010), hall=True, **extra):
    out = [Row("hall", hall)]
    for kind, (have, need) in {"food": food, "oil": oil, **extra}.items():
        if need:
            out.append(Row(kind, have is None or have >= need, have, need))
    return out


def test_the_approved_example():
    """Chu thanh can 72.930 luong thuc va dau; co 40.000 / 192.170. Tuong ton 10.010 dau: duoc."""
    assert su.reject_reason("building_farm", 5, rows(), 1800, NEED) is None


@pytest.mark.parametrize("change,word", [
    ({"oil": (82939, 10010)}, "khong con du"),               # 72.929 con lai, thieu 1
    ({"food": (40000, 7294)}, "10%"),
    ({"hall": False}, "Chu thanh"),
    ({"oil": (9000, 10010)}, "thieu"),
    ({"oil": (None, 10010)}, "khong doc ro"),
])
def test_what_would_hurt_the_main_job_is_refused(change, word):
    assert word in su.reject_reason("building_farm", 5, rows(**change), 1800, NEED)


def test_limits_are_inclusive_and_unneeded_resources_are_free():
    assert su.reject_reason("building_farm", 5, rows(oil=(82940, 10010), food=(40000, 7290)), 7200, NEED) is None
    assert su.reject_reason("building_farm", 5, rows(iron=(500, 400)), 7200, NEED) is None
    assert "2 gio" in su.reject_reason("building_farm", 5, rows(), 7201, NEED)


def test_unclear_panels_are_refused():
    assert su.reject_reason("building_farm", None, rows(), 60, NEED)
    assert su.reject_reason("building_farm", 5, rows(), None, NEED)
    assert su.reject_reason("building_farm", 5, rows() + [Row("?", True)], 60, NEED)
    assert su.reject_reason("building_farm", 5, [], 60, NEED)


def test_barracks_stop_at_level_ten_and_mines_do_not():
    assert "Lv.10" in su.reject_reason("building_camp", 10, rows(), 60, NEED)
    assert su.reject_reason("building_camp", 9, rows(), 60, NEED) is None
    assert su.reject_reason("building_farm", 12, rows(), 60, NEED) is None


@pytest.mark.parametrize("title,kind", [("Xtrdng co gidi", "building_workshop"), ("Mö dät hiém", "building_mineral_mine"),
                                        ("Doanh trai düngsi", "building_camp")])
def test_badly_read_titles_name_one_building_only(title, kind):
    """Doc that tren S10+ 2026-12-26."""
    assert [k for k in bu.PANEL_TITLES if su.title_is(title, k)] == [kind]


def test_the_mine_of_the_missing_resource_comes_first():
    kinds = su.kinds_for(["oil"])
    assert kinds[0] == "building_oil_refinery" and kinds[-2:] == ["building_camp", "building_workshop"]


# -- di tim ------------------------------------------------------------------------
class Fake:
    """Thay task.run: dua tung bang qua dung _resolve_dependencies that, nhu khi di het cac ban trong thanh pho."""

    def __init__(self, monkeypatch, city, costs=None, final=B.SUCCESS):
        self.city, self.runs, self.pressed, fake = city, [], [], self
        self.costs = costs or {}

        def run(task, cancel_token=None):
            kind, task._start_time = task.config.target_building, time.time()
            fake.runs.append((kind, task.pick and task.pick.level))
            assert not task.config.use_resources and not task.config.search_other_zones
            copies = fake.city.get(kind, [])
            for n, level in enumerate(copies):
                fake.now = kind, level
                task.here = (f"Z{n}", .5, .5)
                if task._resolve_dependencies() == B.SUCCESS:
                    fake.pressed.append((kind, level))
                    task._build_done_at = 5000.0
                    task._result = final
                    return task._finalize_run()
            task._result = B.BLOCKED_BY_CITY_HALL if copies else B.NOT_FOUND
            return task._finalize_run()

        monkeypatch.setattr(bu.BuildingUpgradeTask, "run", run)
        monkeypatch.setattr(bu.BuildingUpgradeTask, "_capture_screen", lambda s: np.zeros((844, 400, 3), np.uint8))
        monkeypatch.setattr(bu, "read_panel_building", lambda img: (fake.now[0], 1.0, bu.PANEL_TITLES[fake.now[0]]))
        monkeypatch.setattr(ce, "read_upgrade_level", lambda img: fake.now[1])
        monkeypatch.setattr(ce, "read_upgrade", lambda img: ce.UpgradeView(None, None, (301, 807)))
        monkeypatch.setattr(su, "read_rows", lambda img: fake.costs.get(fake.now, rows()))
        monkeypatch.setattr(su, "read_clock", lambda img: 1200)

    def go(self, short=("food",), **kw):
        self.notes = []
        return su.run_side_job(ce.CityExpansionTask._building_config, type("Phone", (), {})(), type("Recovery", (), {})(), lambda s: None, NEED, list(short),
                               self.notes.append, **kw)


def test_lowest_copy_is_upgraded_and_only_one(monkeypatch):
    game = Fake(monkeypatch, {"building_farm": [8, 6, 7], "building_oil_refinery": [6]})
    got = game.go()
    assert game.pressed == [("building_farm", 6)] and (got.building, got.level) == ("building_farm", 6)
    assert game.runs == [("building_farm", None), ("building_farm", 6)] and got.done_at > 5000


def test_a_level_five_mine_is_taken_at_once(monkeypatch):
    game = Fake(monkeypatch, {"building_farm": [7, 5, 6]})
    game.go()
    assert game.pressed == [("building_farm", 5)] and len(game.runs) == 1


def test_too_dear_copy_falls_back_to_the_next_then_the_next_kind(monkeypatch):
    dear = rows(food=(40000, 9000))
    game = Fake(monkeypatch, {"building_farm": [6, 7], "building_oil_refinery": [9]}, {("building_farm", 6): dear, ("building_farm", 7): dear})
    game.go()
    assert game.pressed == [("building_oil_refinery", 9)]


def test_barracks_follow_when_every_mine_waits_for_the_main_hall(monkeypatch):
    blocked = {("building_farm", 8): rows(hall=False), ("building_oil_refinery", 8): rows(hall=False)}
    game = Fake(monkeypatch, {"building_farm": [8], "building_oil_refinery": [8], "building_camp": [10], "building_workshop": [4]}, blocked)
    assert game.go().building == "building_workshop"


def test_nothing_suitable_is_remembered_but_an_interrupted_search_is_not(monkeypatch):
    game = Fake(monkeypatch, {"building_camp": [10]})
    got = game.go()
    assert got.building is None and got.searched and game.pressed == []
    assert not game.go(budget_s=-1).searched


def test_unconfirmed_press_is_never_followed_by_a_second_one(monkeypatch):
    game = Fake(monkeypatch, {"building_farm": [5], "building_oil_refinery": [5]}, final=B.UPGRADE_NOT_CONFIRMED)
    got = game.go()
    assert game.pressed == [("building_farm", 5)] and got.building == "building_farm" and got.done_at


def test_known_lowest_level_saves_opening_every_copy(monkeypatch):
    game, memory = Fake(monkeypatch, {"building_farm": [8, 6, 7, 6]}), {}
    game.go(memory=memory)
    assert memory["floors"] == {"building_farm": 6}
    game.city["building_farm"], game.runs = [8, 7, 7, 6], []
    game.go(memory=memory)
    assert game.pressed[-1] == ("building_farm", 6) and len(game.runs) == 1          # nang ngay, khong di vong hai
    game.city["building_farm"], game.runs = [8, 7, 7, 7], []
    game.go(memory=memory)
    assert game.pressed[-1] == ("building_farm", 7) and memory["floors"] == {"building_farm": 7}


def test_a_lowest_copy_that_is_not_found_again_does_not_waste_the_others(monkeypatch):
    """Farm 29/12: ban Lv.8 khong tim lai duoc, Lv.9 va Lv.10 bi bo, doi xay nghi 40 phut."""
    game = Fake(monkeypatch, {"building_farm": [10, 8, 9]})
    walk = bu.BuildingUpgradeTask.run

    def run(task, cancel_token=None):
        if task.pick is not None:
            game.city["building_farm"] = [10, 9]
        return walk(task, cancel_token)
    monkeypatch.setattr(bu.BuildingUpgradeTask, "run", run)
    assert game.go().level == 9 and game.pressed == [("building_farm", 9)]
    assert any("khong tim lai duoc ban Lv.8" in n for n in game.notes)


def test_a_kind_that_waits_for_the_main_hall_is_not_opened_again_for_hours(monkeypatch):
    game, memory = Fake(monkeypatch, {"building_farm": [8], "building_camp": [10]}, {("building_farm", 8): rows(hall=False)}), {}
    game.go(memory=memory)
    assert set(memory["skip"]) == {"building_farm", "building_camp"}
    game.runs = []
    game.go(memory=memory)
    assert not {"building_farm", "building_camp"} & {k for k, _ in game.runs}
    memory["skip"] = dict.fromkeys(memory["skip"], time.time() - 1)
    game.runs = []
    game.go(memory=memory)
    assert {"building_farm", "building_camp"} <= {k for k, _ in game.runs}


def test_lack_of_resources_is_looked_at_again_next_time(monkeypatch):
    game, memory = Fake(monkeypatch, {"building_farm": [6]}, {("building_farm", 6): rows(oil=(9000, 10010))}), {}
    game.go(memory=memory)
    assert "building_farm" not in memory["skip"]


def test_stop_button_ends_the_search(monkeypatch):
    game = Fake(monkeypatch, {"building_farm": [6]})

    def stop():
        raise ce._Stop(R.CANCELLED, "dung")
    with pytest.raises(ce._Stop):
        game.go(stopped=stop)
    assert game.pressed == []


# -- trong task Khai pha ---------------------------------------------------------------
class City:
    """Bang Chu thanh thieu dau -> bam Nang cap -> bang ruong khong du -> ESC ve thanh pho."""

    def __init__(self, city="city_expansion/city.jpg"):
        self.city, self.now, self.taps = city, "panel", []

    def capture(self):
        return picture({"panel": "side_upgrade/hall_short_oil.png", "city": self.city}[self.now])

    def click(self, x, y):
        self.taps.append((self.now, x, y))

    def android_keyevent(self, code):
        self.now = "city"


def expansion(monkeypatch, found=None, idle=True, **cfg):
    asked = []
    for name in ("build_team_is_idle", "build_team_is_free"):
        monkeypatch.setattr(ce, name, lambda img, icon: idle)
    monkeypatch.setattr(su, "run_side_job", lambda *a, **k: asked.append((a[4], a[5])) or found or su.SideResult())
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: None)
    game = City()
    return game, ce.CityExpansionTask(game, ce.CityExpansionConfig(**cfg), sleep_fn=lambda s: None), asked


def short_run(task, game):
    """Bam Nang cap khi thieu dau thi game mo bang ruong; ruong khong du."""
    def loop():
        task._on_upgrade(game.capture(), ce.recognise(game.capture())[0])
        monkey_chest(task)
        game.now = "city"
        task._on_city(game.capture(), ce.recognise(game.capture())[0])
    task._loop = loop
    return task.run()


def monkey_chest(task):
    from screen_text import ScreenText
    task._on_chest(np.zeros((844, 400, 3), np.uint8), ScreenText([], 400, 844))


def test_shortage_starts_one_side_job_and_wakes_when_it_is_done(monkeypatch):
    until = time.time() + 3000
    game, task, asked = expansion(monkeypatch, su.SideResult("building_farm", 6, until))
    assert short_run(task, game) == R.INSUFFICIENT_RESOURCES
    done = task.last_result()
    assert asked == [({"food": 155910, "oil": 155910}, ["oil"])]
    assert done.next_wake_at == until and done.payload["side_job_until"] == until and "farm" in done.summary
    assert not done.payload["hall_building"] and not done.payload["target_pressed"]


@pytest.mark.parametrize("cfg,idle", [({"side_jobs": False}, True), ({}, False), ({"side_wait_until": 9e9 * 2}, True)])
def test_no_side_job_when_switched_off_busy_or_searched_lately(monkeypatch, cfg, idle):
    game, task, asked = expansion(monkeypatch, idle=idle, **cfg)
    assert short_run(task, game) == R.INSUFFICIENT_RESOURCES and asked == []


def test_a_fruitless_search_is_not_repeated_for_two_hours(monkeypatch):
    game, task, asked = expansion(monkeypatch, su.SideResult(searched=True))
    short_run(task, game)
    assert 7000 < task.last_result().payload["side_wait_until"] - time.time() <= 7200


def test_side_job_of_the_last_run_gets_no_speedups_and_blocks_the_next_upgrade(monkeypatch):
    until = time.time() + 3000
    game, task, asked = expansion(monkeypatch, idle=False, side_job_until=until)
    game.now = "city"
    task._started = time.time()
    task._on_city(game.capture(), ce.recognise(game.capture())[0])
    assert task._side_busy and task._expect != "TEAM"          # khong mo Doi ngu xay dung
    game.now = "panel"
    before = len(game.taps)
    task._on_upgrade(game.capture(), ce.recognise(game.capture())[0])
    assert len(game.taps) == before and task._finish.result == R.INSUFFICIENT_RESOURCES and task._wake_at == until


def test_a_team_at_work_on_something_else_is_still_sped_up(monkeypatch):
    game, task, _ = expansion(monkeypatch, idle=False, side_job_until=time.time() - 1)
    game.now = "city"
    task._on_city(game.capture(), ce.recognise(game.capture())[0])
    assert task._expect == "TEAM"
