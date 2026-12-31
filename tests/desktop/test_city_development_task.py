"""city_development_task: choi thu tren game gia lap dung bang anh that cua nguoi dung."""
import os
import time
import types

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import city_development_task as cd  # noqa: E402
import city_expansion_task as ce  # noqa: E402
from screen_text import ScreenText, Word  # noqa: E402
from tests.desktop.test_city_expansion_task import FakeGame, frame  # noqa: E402

S, K = ce.Screen, cd.TargetKind


class FakeCity(FakeGame):
    """Keo ban do khong lam gi (thanh pho gia chi co mot khung nhin)."""

    def swipe(self, *args):
        self.log.append("swipe")


def play(states, start):
    game = FakeCity(states, start)
    task = cd.CityDevelopmentTask(game, sleep_fn=lambda s: None)
    return game, task, task.run()


def moves(game):
    return [e for e in game.log if e != "swipe"]


REPAIR = {
    "ruin": ("dev_repair", [(238, 302, 12, "fixed")], None),
    "fixed": ("dev_repaired", [(231, 352, 14, "menu"), (30, 179, 12, "team")], None),
    "menu": ("dev_menu", [(235, 427, 12, "up")], None),
    "up": ("dev_up_free", [(109, 815, 20, "gold")], None),
    "gold": ("dev_up_gold", [], "clean"),
    "clean": ("dev_repaired", [(30, 179, 12, "team")], None),
    "team": ("team_busy", [], "clean"),
}


@pytest.mark.parametrize("name,screen", [
    ("dev_clear", S.CITY), ("dev_plots", S.CITY), ("dev_plot_menu", S.CITY), ("dev_clear_panel", S.CLEAR_PANEL),
    ("dev_clear_confirm", S.CLEAR_CONFIRM), ("dev_battle", S.UNKNOWN), ("dev_skip_confirm", S.SKIP_CONFIRM),
    ("dev_level_up", S.LEVEL_UP), ("dev_clear_won", S.CLEAR_WON), ("dev_clear_lost", S.CLEAR_LOST), ("dev_build", S.BUILD_NEW),
    ("dev_up_free", S.UPGRADE), ("dev_up_gold", S.UPGRADE), ("dev_event", S.EVENT),
    ("level_up_dialog", S.DIALOG)])
def test_classify_new_screens(name, screen):
    assert ce.recognise(frame(name))[1] == screen


def test_targets_and_shift():
    assert [t.kind for t in cd.find_targets(frame("dev_clear"))] == [K.CLEAR]
    assert [t.kind for t in cd.find_targets(frame("dev_repair"))] == [K.REPAIR]
    plots = cd.find_targets(frame("dev_plots"))
    assert len(plots) >= 6 and {t.kind for t in plots} == {K.PLOT}
    dx, dy = cd.measure_shift(frame("dev_shift_a"), frame("dev_shift_b"))
    assert abs(dx + 69) <= 6 and abs(dy - 18) <= 6


def test_repair_then_free_upgrades_then_schedules_return():
    game, task, result = play(REPAIR, "ruin")
    assert result == ce.CityExpansionResult.COMPLETED, (task.last_result(), game.log)
    assert moves(game) == ["ruin>fixed", "fixed>menu", "menu>up", "up>gold", "gold>ESC>clean", "clean>team",
                           "team>ESC>clean"]
    assert task.stats["repaired"] == 1 and task.stats["free_upgrades"] == 1
    remaining = cd.read_team_remaining(frame("team_busy"))
    assert remaining and abs(task.last_result().next_wake_at - time.time() - max(60, remaining - 300)) < 60


def test_clear_plot_battle_then_repair():
    states = dict(REPAIR)
    states.update({
        "enemy": ("dev_clear", [(206, 309, 12, "panel")], None),
        "panel": ("dev_clear_panel", [(200, 800, 20, "battle")], None),
        "battle": ("dev_battle", [(374, 256, 10, "skip")], None),
        "skip": ("dev_skip_confirm", [(272, 460, 20, "level")], None),
        "level": ("dev_level_up", [], "won"),
        "won": ("dev_clear_won", [(199, 586, 25, "ruin")], None),
    })
    game, task, result = play(states, "enemy")
    assert result == ce.CityExpansionResult.COMPLETED, (task.last_result(), game.log)
    assert not [e for e in game.log if "miss" in e], game.log
    assert task.stats["cleared"] == 1 and task.stats["repaired"] == 1


def test_lost_plot_battle_is_reported_and_not_repeated():
    states = {
        "enemy": ("dev_clear", [(206, 309, 12, "panel")], None),
        "panel": ("dev_clear_panel", [(200, 800, 20, "lost")], None),
        "lost": ("dev_clear_lost", [(200, 510, 25, "enemy")], None),      # bieu tuong chiem dat van con do
        "team": ("team_busy", [], "enemy"),
    }
    game, task, result = play(states, "enemy")
    assert task.stats["clear_lost"] == 1 and task.stats["cleared"] == 0, game.log
    assert moves(game).count("enemy>panel") == 1, game.log


@pytest.mark.parametrize("won", [True, False])
def test_plot_with_stronger_enemy_is_attacked_anyway(won):
    """User's rule of 2026-12-29: tap "Cong" on the warning too, even if the battle may be lost."""
    states = {
        "enemy": ("dev_clear", [(206, 309, 12, "panel")], None),
        "panel": ("dev_clear_panel", [(200, 800, 20, "confirm")], "enemy"),
        "confirm": ("dev_clear_confirm", [(274, 463, 20, "result"), (126, 463, 20, "panel")], None),
        "result": ("dev_clear_won", [(194, 582, 25, "enemy")], None) if won else
                  ("dev_clear_lost", [(200, 510, 25, "enemy")], None),
        "team": ("team_busy", [], "enemy"),
    }
    game, task, result = play(states, "enemy")
    assert moves(game)[:4] == ["enemy>panel", "panel>confirm", "confirm>result", "result>enemy"], game.log
    assert moves(game).count("enemy>panel") == 1 and "confirm>panel" not in moves(game), game.log
    assert (task.stats["clear_forced"], task.stats["cleared"], task.stats["clear_lost"]) == (1, int(won), int(not won))


def test_a_lost_plot_does_not_stop_the_other_plots():
    task = cd.CityDevelopmentTask(FakeCity({}, None), sleep_fn=lambda s: None)
    task._reset_flow()
    lost, other = cd.Target(K.CLEAR, 100, 300, .9), cd.Target(K.CLEAR, 250, 450, .9)
    task._target = lost
    task._clear_lost = True
    task._finish_target("danh khong thang")
    assert not task._wanted(lost) and task._wanted(other)


def test_forced_event_then_build_and_never_pays_gold():
    states = {
        "blocked": ("dev_plots", [(372, 275, 14, "event")], None),
        "event": ("dev_event", [(27, 52, 9, "plots")], None),
        "plots": ("dev_plots", [(236, 388, 12, "build")], None),
        "build": ("dev_build", [(102, 813, 20, "farm")], None),
        "farm": ("dev_plots", [(236, 388, 14, "farm_menu")], None),
        "farm_menu": ("dev_plot_menu", [(187, 380, 12, "farm_up")], None),
        "farm_up": ("dev_farm_free", [(109, 815, 20, "farm_gold")], None),
        "farm_gold": ("dev_farm_gold", [], "clean"),
        "clean": REPAIR["clean"], "team": REPAIR["team"],
    }
    game, task, result = play(states, "blocked")
    assert result == ce.CityExpansionResult.COMPLETED, (task.last_result(), game.log)
    assert task.stats["built"] == 1 and task.stats["free_upgrades"] == 1
    assert moves(game)[-8:] == ["plots>build", "build>farm", "farm>farm_menu", "farm_menu>farm_up",
                                "farm_up>farm_gold", "farm_gold>ESC>clean", "clean>team", "team>ESC>clean"]


def test_menu_without_upgrade_button_is_recognised():
    assert cd.building_menu_open(frame("dev_menu_no_upgrade"))
    assert not cd.building_menu_open(frame("dev_clear"))
    assert not cd.building_menu_open(frame("dev_plots"))


def test_icon_at_the_edge_becomes_a_hint():
    img = frame("dev_edge_icon")
    edge = cd.find_targets(img, reachable=False)
    assert [t.kind for t in edge] == [K.REPAIR] and edge[0].x > 340


def test_plots_on_sand_are_found_and_fog_is_not_a_plot():
    plots = cd.find_targets(frame("dev_plots_sand"))
    assert len(plots) >= 8 and {t.kind for t in plots} == {K.PLOT}
    assert cd.find_targets(frame("dev_fog")) == []
    assert cd.land_ratio(frame("dev_fog")) < .3 < .45 < cd.land_ratio(frame("dev_plots_sand"))


def test_starting_in_the_fog_returns_to_the_rescue_plot_first():
    states = {**REPAIR, "fog": ("dev_fog", [(30, 503, 14, "plan")], None),
              "plan": ("covered_plan", [(200, 646, 30, "clean")], None)}
    game, task, result = play(states, "fog")
    assert result == ce.CityExpansionResult.COMPLETED, (task.last_result(), game.log)
    assert moves(game)[:2] == ["fog>plan", "plan>clean"]


def test_grey_button_is_not_tapped_and_other_plots_are_left_alone():
    states = {"plots": ("dev_plots", [(236, 388, 12, "full"), (136, 411, 12, "full"), (30, 179, 12, "team")], None),
              "full": ("dev_build_full", [], "plots"), "team": ("team_busy", [], "plots")}
    game, task, result = play(states, "plots")
    assert result == ce.CityExpansionResult.COMPLETED, (task.last_result(), game.log)
    assert task.stats["built"] == 0 and game.log.count("plots>full") == 2
    assert not [e for e in game.log if "miss" in e], game.log


def test_beacon_leads_to_next_plot_when_the_banner_is_gone():
    x, y = ce.find_beacon(frame("beacon_only"))
    assert abs(x - 197) < 8 and abs(y - 488) < 14
    assert ce.find_beacon(frame("dev_plots")) is None


def test_timer_is_read_from_the_speedup_panel_without_using_items(monkeypatch):
    monkeypatch.setattr(cd, "read_team_remaining", lambda img, text=None: None)
    states = dict(REPAIR)
    states["team"] = ("team_busy", [(317, 360, 20, "speed")], "clean")
    states["speed"] = ("speed_3h34", [], "team")
    game, task, result = play(states, "clean")
    assert result == ce.CityExpansionResult.COMPLETED, game.log
    assert "speed>ESC>team" in game.log and not [e for e in game.log if "miss" in e]
    assert abs(task.last_result().next_wake_at - time.time() - (12841 - 300)) < 60


def test_adapter_passes_wake_time():
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    res = UnifiedTaskAdapter("city_development_task", FakeCity(REPAIR, "clean")).execute({"settle_s": 0.0, "poll_s": 0.0})
    assert res.success and res.next_wake_at > time.time()


@pytest.mark.parametrize("map_moves", [True, False])
def test_upgrade_button_under_the_rescue_banner_does_not_loop(monkeypatch, map_moves):
    """Papaya 24/12: nut Nang cap nam duoi bang Ke hoach giai cuu nen bam 20 phut chi mo bang do."""
    game = FakeCity({"menu": ("dev_menu_under_banner", [(132, 515, 45, "plan"), (30, 179, 14, "team")], None),
                     "plan": ("rescue", [], "menu"), "team": ("team_busy", [], "menu")}, "menu")
    task = cd.CityDevelopmentTask(game, sleep_fn=lambda s: None)
    pans, reset = [], cd.CityDevelopmentTask._reset_flow

    def on_blocked_building(self):
        reset(self)
        self._target = cd.Target(cd.TargetKind.REPAIR, 128, 367, .9)
        self._phase, self._event_visited = "MENU", True

    def pan(self, dx, dy, attempt):
        pans.append((dx, dy))
        if not map_moves or len(pans) > 1:
            return None
        self._pos = (self._pos[0] + dx, self._pos[1] + dy)
        return -dx, -dy

    monkeypatch.setattr(cd.CityDevelopmentTask, "_reset_flow", on_blocked_building)
    monkeypatch.setattr(cd.CityDevelopmentTask, "_pan", pan)
    monkeypatch.setattr(cd, "find_targets", lambda *a, **k: [])
    task.run()
    assert pans[0] == (-130, 0) and game.log.count("menu>plan") <= 3, game.log
    assert any(k == cd.TargetKind.REPAIR for k, *_ in task._done)


# -- keo ban do (anh that tu S10+ 2026-12-24, da che giao dien) ---------------
def pair(name):
    return frame(name + "_a"), frame(name + "_b")


@pytest.mark.parametrize("name,dx,dy", [("pan_down", 1, -330), ("pan_up", -7, 220), ("pan_side", -217, 0)])
def test_long_drags_are_measured(name, dx, dy):
    shift = cd.measure_shift(*pair(name))
    assert shift and abs(shift[0] - dx) <= 12 and abs(shift[1] - dy) <= 45


def test_little_overlap_needs_the_expected_move():
    a, b = pair("pan_sea")
    assert cd.measure_shift(a, b, (-210, 0)) is None           # khong nhan bua khi nguoc huong
    near = cd.measure_shift(a, b, (210, 0))
    assert near and abs(near[0] - 213) <= 12
    assert cd.measure_shift(pair("pan_side")[0], pair("pan_up")[1]) is None
    assert cd.measure_shift(a, np.zeros_like(a), (210, 0)) is None


def test_map_coordinates_survive_a_drag():
    t = cd.Target(K.PLOT, 150, 250, .9)
    task = cd.CityDevelopmentTask(None)
    before = task._world(t.x, t.y)
    moved = cd.moved_target(t, 0, 260, 844, 400)
    task._pos = (0.0, -260.0)
    after = task._world(moved.x, moved.y)
    assert moved.y - t.y > 200 and abs(before[0] - after[0]) < 2 and abs(before[1] - after[1]) < 2
    task._done.append((t.kind, *before))
    assert task._is_done(moved)


def test_drag_follows_the_ground_and_stays_on_screen():
    for dx, dy, start in ((200, 0, (332, 397)), (-200, 0, (112, 397)), (0, 300, (220, 625)), (0, -300, (220, 338))):
        x, y = cd.drag_end(start, dx, dy, 844, 400)
        assert 0 < x < 400 and 120 < y < 690
        assert (start[0] - x) * dx + (start[1] - y) * dy > 0
        finger = cd.to_map([start], 844, 400)[0] - cd.to_map([(x, y)], 844, 400)[0]
        assert abs(1.8 * abs(finger).max() - 66 - max(abs(dx), abs(dy))) < 6


def test_picture_taken_after_a_drag_is_used_once(monkeypatch):
    a, b = pair("pan_side")
    shots, drags = [b, a], []
    phone = types.SimpleNamespace(capture=lambda: shots.pop(0), swipe=lambda *args: drags.append(args))
    task = cd.CityDevelopmentTask(phone, sleep_fn=lambda s: None)
    task._track(a)
    assert task._pan(200, 0, 0) is not None and len(drags) == 1 and abs(task._pos[0] - 217) <= 12
    assert task._next_frame() is b and task._next_frame() is a and not shots


def test_city_without_icons_reports_none():
    game, task, result = play({"clean": ("dev_repaired", [(30, 179, 12, "team")], None), "team": ("team_busy", [], "clean")}, "clean")
    assert result == ce.CityExpansionResult.COMPLETED and task.last_result().payload["icons"] == 0, game.log
    assert task.last_result().payload["views"] >= 1


# -- Xuong cong nghe: farm khong can (nguoi dung chon 2027-01-01) ----------------
def only_plot(picture, tap, panel):
    """Mot bieu tuong con mai tren ban do; bam vao thi hien bang, chi ESC moi thoat duoc."""
    return play({"plot": (picture, [(*tap, 12, "panel"), (30, 179, 12, "team")], None),
                 "panel": (panel, [], "plot"), "team": ("team_busy", [], "plot")}, "plot")


@pytest.mark.parametrize("picture,tap,panel", [
    ("dev_repair", (238, 302), "dev_workshop_repair"), ("dev_clear", (206, 309), "dev_workshop_clear")])
def test_tech_workshop_is_neither_attacked_nor_repaired(picture, tap, panel):
    game, task, result = only_plot(picture, tap, panel)
    assert result == ce.CityExpansionResult.COMPLETED, (task.last_result(), game.log)
    assert moves(game) == ["plot>panel", "panel>ESC>plot", "plot>team", "team>ESC>plot"]
    payload = task.last_result().payload
    assert payload["icons"] == 0 and not payload["cleared"] and not payload["repaired"]      # tac vu van xong duoc


def test_other_building_that_cannot_be_repaired_yet_is_left_at_once(monkeypatch):
    monkeypatch.setattr(cd, "is_skipped_building", lambda *_: False)
    game, task, result = only_plot("dev_repair", (238, 302), "dev_workshop_repair")
    assert moves(game) == ["plot>panel", "panel>ESC>plot", "plot>team", "team>ESC>plot"], game.log
    assert task.last_result().payload["icons"] == 1                                          # van con viec


def test_only_the_tech_workshop_is_skipped():
    def skipped(name, region):
        return cd.is_skipped_building(frame(name), ce.recognise(frame(name))[0], region)

    assert skipped("dev_workshop_repair", cd._REPAIR_TITLE) and skipped("dev_workshop_clear", cd._CLEAR_NAME)
    assert not skipped("dev_square_clear", cd._CLEAR_NAME) and not skipped("dev_clear_panel", cd._CLEAR_NAME)


@pytest.mark.parametrize("name,skipped", [
    ("Xtrdng cong nghe", True), ("Xuong cong nghe", True), ("Xtrdng co gioi", False), ("Xuong co gioi", False),
    ("Xtrdng luyen dau", False), ("Xuong luyen thep", False), ("Trung tam khoa hoc", False)])
def test_lookalike_names(name, skipped):
    words = [Word(w, (150 + 30 * i, 45, 175 + 30 * i, 60)) for i, w in enumerate(name.split())]
    assert cd._names_skipped(ScreenText([words], 400, 861), cd._REPAIR_TITLE) is skipped


# -- cham bong bong tai nguyen trong luc keo ban do ---------------------------
ZONE = "building_zones/zone05.jpg"                   # bong bong luong thuc va dau


def bubble_picture(path):
    return cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", *path.split("/")))


class Harvest:
    """Thanh pho that co bong bong; ``after``: anh sau khi cham mot bong bong."""

    def __init__(self, before, after=None):
        self.before = self.city = bubble_picture(before)
        self.after = self.before if after is None else bubble_picture(after)
        self.team, self.taps, self.swipes = False, [], 0

    def capture(self):
        return frame("team_busy") if self.team else self.city

    def click(self, x, y):
        if x < 50:
            self.team = True
        else:
            self.taps.append((x, y))
            self.city = self.after

    def swipe(self, *args):
        self.swipes += 1

    def android_keyevent(self, code):
        self.team = False


def harvest(game, **cfg):
    task = cd.CityDevelopmentTask(game, cd.CityDevelopmentConfig(**cfg), sleep_fn=lambda s: None)
    task._targets = lambda img, reachable=True: []
    result = task.run()
    assert result == ce.CityExpansionResult.COMPLETED and game.swipes, task.last_result()      # van quet tiep nhu cu
    return task.last_result().payload.get("harvested")


def test_one_bubble_collects_its_type():
    game = Harvest("city_harvest/mineral_ready.png", "city_harvest/mineral_taken.png")
    assert harvest(game) is True
    assert len(game.taps) == 1 and any(np.hypot(game.taps[0][0] - x, game.taps[0][1] - y) < 5 for x, y in ((289, 349), (253, 379)))


def test_every_type_is_tapped_once_even_when_the_bubbles_stay():
    game = Harvest(ZONE)
    assert not harvest(game)                                             # khong bien mat: khong tinh la da thu
    assert len(game.taps) == 2 and len(set(game.taps)) == 2


def test_harvest_can_be_switched_off():
    game = Harvest(ZONE)
    assert not harvest(game, harvest_bubbles=False) and game.taps == []


def test_a_broken_detector_does_not_stop_the_building(monkeypatch):
    def broken(*args):
        raise RuntimeError("hong")
    monkeypatch.setattr(cd.BubbleDetector, "detect", broken)
    game = Harvest(ZONE)
    assert not harvest(game) and game.taps == []


@pytest.mark.parametrize("path", ["gold_popup/buy_with_gold_1.png", "revival_plan/plan_recruit.jpg"])
def test_resource_icons_of_panels_are_no_bubbles(path):
    task = cd.CityDevelopmentTask(FakeCity({}, ""), sleep_fn=lambda s: None)
    task._reset_flow()
    assert not task._harvest(bubble_picture(path))


def test_a_target_goes_before_the_bubbles():
    task = cd.CityDevelopmentTask(FakeCity({}, ""), sleep_fn=lambda s: None)
    task._reset_flow()
    done = []
    task._targets = lambda img, reachable=True: [cd.Target(K.REPAIR, 200, 400, .9)] if reachable else []
    task._harvest = lambda img: done.append("harvest")
    task._work_on_target = lambda img: done.append("work") or True
    task._on_city(bubble_picture(ZONE), None)
    assert done == ["work"]
