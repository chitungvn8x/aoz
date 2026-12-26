"""city_expansion_task: nhan dien tren anh that va choi thu tren game gia lap bang anh that."""
import os
import sys

import cv2
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import city_expansion_task as ce  # noqa: E402
from screen_text import parse_duration, read_text  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "city_expansion")
S, R = ce.Screen, ce.CityExpansionResult


def frame(name):
    path = os.path.join(FIX, name)
    img = cv2.imread(path + (".jpg" if os.path.exists(path + ".jpg") else ".png"))
    assert img is not None, name
    return img


@pytest.mark.parametrize("name,screen", [
    ("offer", S.OFFER), ("conquer_need", S.CONQUER), ("plot_centered", S.CITY), ("city", S.CITY), ("plot_locked", S.CITY), ("plot_open", S.CITY), ("menu", S.CITY), ("rescue", S.RESCUE_PLAN),
    ("speed_3h34", S.SPEEDUP), ("speed_34m", S.SPEEDUP), ("speed_24m", S.SPEEDUP), ("speed_9m", S.SPEEDUP),
    ("speed_free", S.SPEEDUP), ("waste", S.WASTE_CONFIRM), ("team_busy", S.BUILD_TEAM), ("team_idle", S.BUILD_TEAM),
    ("up_forward", S.UPGRADE), ("up_free", S.UPGRADE), ("up_paid", S.UPGRADE), ("up_science", S.UPGRADE), ("up_ring", S.UPGRADE), ("feature", S.FEATURE), ("formation", S.FORMATION),
    ("lost_retry", S.BATTLE_LOST), ("lost_skip", S.BATTLE_LOST), ("reward", S.REWARD), ("dialog", S.DIALOG),
    ("privacy", S.PRIVACY),
])
def test_classify(name, screen):
    assert ce.recognise(frame(name))[1] == screen


@pytest.mark.parametrize("name,remaining,choice", [
    ("speed_3h34", 3 * 3600 + 34 * 60 + 1, (3600, True)),
    ("speed_5h44", 5 * 3600 + 44 * 60 + 13, (3600, True)),   # OCR thuong bo sot dong ho nay
    ("speed_5h37", 5 * 3600 + 37 * 60 + 43, (3600, True)),
    ("speed_5m_glow", 4 * 3600 + 44 * 60 + 18, (300, False)),   # nhan "5 min" tung bi doc thanh 6
    ("speed_34m", 34 * 60, (300, False)),      # 1 gio se phi 26 phut -> dung 5 phut chung
    ("speed_24m", 23 * 60 + 49, None),         # chi con loai 1 gio -> de danh
    ("speed_selected", 9 * 60 + 54, (300, True)),   # the xay dung 5 phut dang duoc chon (vien vang)
    ("speed_9m", 9 * 60 + 45, (300, True)),    # xay dung truoc, chung sau
])
def test_speedup_choice_matches_the_player(name, remaining, choice):
    img = frame(name)
    view = ce.read_speedup(img, read_text(img))
    assert abs(view.remaining_s - remaining) <= 2
    tile = ce.choose_speedup(view)
    assert (tile.key if tile else None) == choice


@pytest.mark.parametrize("name,seconds", [
    ("speed_5h44", 20653), ("speed_5h37", 20263), ("speed_3h34", 12841),
    ("speed_24m", None), ("speed_9m", None)])       # MM:SS khong duoc doc nham thanh gio
def test_long_clock_is_read_in_halves(name, seconds):
    img = frame(name)
    use = read_text(img).find("su dung", (.3, .55, .7, .80))
    assert ce._read_clock(img, use.center[1] / img.shape[0]) == seconds


def test_gold_price_is_never_a_free_button():
    for name in ("speed_3h34", "speed_34m", "speed_24m", "speed_9m"):
        img = frame(name)
        assert ce.read_speedup(img, read_text(img)).free is None, name
    assert ce.read_upgrade(frame("up_paid")).free is None
    assert ce.read_upgrade(frame("up_free")).free is not None


@pytest.mark.parametrize("text,seconds", [
    ("03:28:01", 12481), ("33•.59", 2039), ("2 7:57", 1677), ("1d 02:00:00", 93600), ("abc", None), ("12:75", None)])
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


class FakeGame:
    """Moi trang thai: anh + cac vung bam {ten: (x, y, ban kinh, trang thai moi)} + ESC."""

    def __init__(self, states, start):
        self.states, self.now, self.log = states, start, []

    def capture(self):
        return frame(self.states[self.now][0])

    def click(self, x, y):
        for tx, ty, radius, target in self.states[self.now][1]:
            if abs(x - tx) <= radius and abs(y - ty) <= radius:
                self.log.append(f"{self.now}>{target}")
                self.now = target
                return
        self.log.append(f"{self.now}:miss({x},{y})")

    def android_keyevent(self, code):
        assert code == 4
        target = self.states[self.now][2]
        assert target, f"ESC khong mong doi o {self.now}"
        self.log.append(f"{self.now}>ESC>{target}")
        self.now = target


SPEEDUP_STATES = {
    "busy_city": ("city", [(30, 179, 12, "team")], None),
    "team": ("team_busy", [(317, 360, 20, "s1")], "busy_city"),
    "s1": ("speed_3h34", [(124, 452, 18, "s1"), (209, 588, 20, "s2")], "team"),
    "s2": ("speed_34m", [(198, 452, 18, "s2b")], "team"),
    "s2b": ("speed_34m", [(209, 588, 20, "s3"), (198, 452, 18, "s2b")], "team"),
    "s3": ("speed_24m", [], "team"),
}


def play(states, start, **cfg):
    game = FakeGame(states, start)
    task = ce.CityExpansionTask(game, ce.CityExpansionConfig(**cfg), sleep_fn=lambda s: None)
    return game, task, task.run()


def test_uses_speedups_like_the_player_then_stops_and_keeps_the_rest():
    game, task, result = play(SPEEDUP_STATES, "busy_city")
    assert result == R.OUT_OF_SPEEDUPS, game.log
    assert task.last_result().success and task.stats["speedups_used"] == 2
    assert not [e for e in game.log if "miss" in e], game.log
    assert game.now == "busy_city"


def test_full_cycle_battle_dependency_and_upgrade():
    states = dict(SPEEDUP_STATES)
    states.update({
        "idle": ("city", [(30, 179, 12, "team_idle")], None),
        "team_idle": ("team_idle", [], "idle_plan"),
        "idle_plan": ("city", [(30, 505, 14, "rescue")], None),
        "rescue": ("rescue", [(203, 647, 30, "plot")], None),
        "plot": ("plot_open", [(192, 443, 25, "dialog")], None),
        "dialog": ("dialog", [(352, 74, 15, "formation")], None),
        "formation": ("formation", [(202, 810, 20, "lost1")], None),
        "lost1": ("lost_retry", [(277, 742, 25, "lost2")], None),
        "lost2": ("lost_skip", [(114, 748, 25, "reward")], None),
        "reward": ("reward", [], "idle2"),
        "idle2": ("city", [(30, 179, 12, "team_idle2")], None),
        "team_idle2": ("team_idle", [], "idle2_plan"),
        "idle2_plan": ("city", [(30, 505, 14, "rescue2")], None),
        "rescue2": ("rescue", [(203, 647, 30, "locked")], None),
        "locked": ("plot_locked", [(183, 447, 25, "hall")], None),
        "hall": ("city", [(199, 405, 25, "hall_menu")], None),
        "hall_menu": ("menu", [(199, 497, 15, "panel")], None),
        "panel": ("up_forward", [(350, 541, 20, "wall")], None),
        "wall": ("city", [(199, 404, 25, "wall_menu")], None),
        "wall_menu": ("menu", [(199, 497, 15, "wall_free")], None),
        "wall_free": ("up_free", [(109, 813, 25, "wall_paid")], None),
        "wall_paid": ("up_paid", [(301, 807, 25, "busy_city")], None),
    })
    game, task, result = play(states, "idle")
    assert result == R.OUT_OF_SPEEDUPS, (task.last_result(), game.log)
    assert task.stats["battles_skipped"] == 1 and task.stats["upgrades"] == 2
    assert not [e for e in game.log if "miss" in e], game.log


def test_free_finish_returns_to_team_panel():
    states = {
        "c": ("city", [(30, 179, 12, "t")], None), "t": ("team_busy", [(317, 360, 20, "f")], "c"),
        "f": ("speed_free", [(326, 377, 15, "ti")], None), "ti": ("team_idle", [], "c2"),
        "c2": ("city", [(30, 505, 14, "end")], None), "end": ("up_forward", [], None),
    }
    game = FakeGame(states, "c")
    task = ce.CityExpansionTask(game, ce.CityExpansionConfig(max_same_screen=1), sleep_fn=lambda s: None)
    assert task.run() == R.STUCK      # man hinh cuoi khong phan hoi -> dung, khong bam mai
    assert game.log[:5] == ["c>t", "t>f", "f>ti", "ti>ESC>c2", "c2>end"]
    assert task.stats["free_finishes"] == 1


def test_waste_prompt_is_refused_and_item_not_tried_again():
    states = dict(SPEEDUP_STATES)
    states["s1"] = ("speed_3h34", [(124, 452, 18, "s1"), (198, 452, 18, "s1_small"), (209, 588, 20, "w")], "team")
    states["w"] = ("waste", [], "s1")
    states["s1_small"] = ("speed_3h34", [(198, 452, 18, "s1_small"), (209, 588, 20, "s3")], "team")
    game, task, result = play(states, "busy_city")
    assert result == R.OUT_OF_SPEEDUPS, game.log
    assert game.log.count("s1>w") == 1 and "s1>s1_small" in game.log
    assert task.stats["speedups_used"] == 1


def test_team_counter_reads_idle_only_for_zero():
    for name, idle in (("plot_open", True), ("menu", True), ("beacon_only", True),
                       ("city", False), ("plot_locked", False), ("dev_clear", False)):
        img = frame(name)
        assert ce.build_team_is_idle(img, ce.find_build_team_icon(img, .66)) is idle, name
    img = frame("plot_open")                       # so bi che: khong doan, coi nhu chua ranh
    x, y = ce.find_build_team_icon(img, .66)
    img[y + 14:y + 32, x - 14:x + 14] = 60
    assert not ce.build_team_is_idle(img, (x, y))
    assert not ce.build_team_is_idle(img, None)


def test_idle_team_goes_straight_to_the_plan_but_is_checked_after_an_upgrade():
    states = {**SPEEDUP_STATES, **covered_states("panel"),
              "panel": ("up_paid", [(301, 807, 25, "stale")], None),
              "stale": ("covered_plot", [(30, 179, 12, "team")], None)}     # vua nang cap, so van hien 0/1
    game, task, result = play(states, "c")
    assert result == R.OUT_OF_SPEEDUPS, (task.last_result(), game.log)
    assert game.log[0] == "c>plan" and "stale>team" in game.log


def test_losing_protection_needs_the_users_permission():
    assert ce.recognise(frame("protection_warning"))[1] == S.PROTECTION
    states = {**SPEEDUP_STATES, **covered_states("panel"),
              "panel": ("up_paid", [(301, 807, 25, "warn")], "c"),
              "warn": ("protection_warning", [(200, 463, 30, "busy_city")], "panel")}
    game, task, result = play(states, "c", accept_protection_loss=False)
    assert result == R.PROTECTION_LIMIT and task.last_result().success, (task.last_result(), game.log)
    assert game.log[-2:] == ["warn>ESC>panel", "panel>ESC>c"] and game.log.count("panel>warn") == 1
    game, task, result = play(states, "c")
    assert "warn>busy_city" in game.log and result == R.OUT_OF_SPEEDUPS, game.log


def test_result_tells_whether_the_main_hall_was_upgraded():
    game, task, result = play({**SPEEDUP_STATES}, "busy_city")         # bang doi xay ghi "Chu thanh Lv. 5"
    assert task.last_result().payload["hall_building"] and not task.last_result().payload["hall_upgraded"]
    states = {**SPEEDUP_STATES, "team": ("team_busy", [(317, 360, 20, "free")], "busy_city"),
              "free": ("speed_free", [(326, 377, 15, "team_idle")], None), "team_idle": ("team_idle", [], "end"),
              "end": ("city", [], None)}
    game, task, result = play(states, "busy_city")
    assert task.last_result().payload["hall_upgraded"] == 1 and not task.last_result().payload["hall_building"]


def covered_states(target):
    """Nut Nang cap nam duoi bang Ke hoach giai cuu: bam trung bang (y > 480) se mo lai ke hoach."""
    return {
        "c": ("covered_plot", [(30, 179, 12, "BAD"), (30, 503, 14, "plan")], None), "plan": ("covered_plan", [(200, 646, 30, "plot")], None),
        "plot": ("covered_plot", [(188, 447, 20, "menu"), (30, 179, 12, "t"), (30, 503, 14, "plan")], None),
        "menu": ("covered_menu", [(132, 466, 14, target)], None),
    }


def test_upgrade_button_under_the_rescue_banner():
    states = {**SPEEDUP_STATES, **covered_states("panel"), "panel": ("up_paid", [(301, 807, 25, "busy_city")], None)}
    game, task, result = play(states, "c")
    assert result == R.OUT_OF_SPEEDUPS, (task.last_result(), game.log)
    assert "menu>panel" in game.log


def test_reopening_the_plan_without_progress_stops():
    game, task, result = play(covered_states("plan"), "c")
    assert result == R.STUCK and len(game.log) < 40, game.log


def test_cancel_stops_without_tapping():
    game = FakeGame(SPEEDUP_STATES, "busy_city")
    task = ce.CityExpansionTask(game, sleep_fn=lambda s: task.cancel())
    assert task.run() == R.CANCELLED and not task.last_result().success


def test_runs_through_the_app_adapter():
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    from aoz_desktop.core.task_registry import get_available_tasks
    assert any(t.key == "city_expansion_task" for t in get_available_tasks())
    adapter = UnifiedTaskAdapter("city_expansion_task", FakeGame(SPEEDUP_STATES, "busy_city"))
    res = adapter.execute({"settle_s": 0.0, "poll_s": 0.0})
    assert res.success and res.result_type == "OUT_OF_SPEEDUPS"


def test_paid_offer_is_closed_by_its_x_only():
    x, y = ce.find_offer_close(frame("offer"))
    assert abs(x - 361) <= 4 and abs(y - 191) <= 4
    assert ce.find_offer_close(frame("city")) is None


def test_faint_beam_of_a_new_chapter_is_found():
    x, y = ce.find_beacon(frame("beacon_faint"))
    assert abs(x - 110) <= 6 and abs(y - 470) <= 12
    for name in ("city", "dev_fog", "dev_plots", "dev_repair"):
        assert ce.find_beacon(frame(name)) is None, name


def test_missed_target_is_retried_elsewhere_and_its_condition_is_followed():
    task = ce.CityExpansionTask(None, sleep_fn=lambda s: None)
    taps = []
    task._tap = lambda p, why: taps.append((round(p[0]), round(p[1])))
    task._upgrade_menu = lambda img: None
    img = frame("plot_centered")
    task._expect = "PLOT"
    for _ in range(3):
        task._on_city(img, read_text(img))
    assert len(set(taps)) == 3 and any(abs(x - 200) <= 14 and abs(y - 401) <= 14 for x, y in taps)
    img = frame("conquer_need")
    task._on_conquer(img, read_text(img))
    assert abs(taps[-1][0] - 349) <= 12 and abs(taps[-1][1] - 499) <= 12 and task._expect == "TARGET"


def test_forced_guide_is_followed_when_nothing_else_reacts():
    assert ce.find_guide_hand(frame("city")) is None
    x, y = ce.find_guide_hand(frame("guide_hand"))
    assert abs(x - 131) <= 6 and abs(y - 451) <= 6
    x, y = ce.find_guide_hand(frame("guide_hand_edge"))      # icon 7 ngay sat mep phai
    assert abs(x - 374) <= 6 and abs(y - 275) <= 6
    assert ce.find_guide_hand(frame("plot_open")) is None
    game, task, result = play({**SPEEDUP_STATES, "locked": ("guide_hand", [(131, 451, 20, "busy_city")], None)}, "locked")
    assert "locked>busy_city" in game.log and result == R.OUT_OF_SPEEDUPS, game.log


def test_after_the_plan_the_main_hall_is_upgraded_for_the_next_plot():
    """Resume khi camera o xa: ra ban do the gioi, vao lai, bam o dat bi khoa roi nang Chu thanh."""
    toggle = (30, 799, 12)
    states = dict(SPEEDUP_STATES)
    states.update({
        "away": ("after_away", [(*toggle, "world")], None),
        "world": ("after_world", [(*toggle, "base")], None),
        "base": ("after_base", [(209, 406, 25, "hall")], None),
        "hall": ("after_away", [(200, 405, 25, "hall_menu")], None),
        "hall_menu": ("menu", [(199, 497, 15, "panel")], None),
        "panel": ("up_paid", [(301, 807, 25, "busy_city")], None),
    })
    game, task, result = play(states, "away")
    assert result == R.OUT_OF_SPEEDUPS, (task.last_result(), game.log)
    assert game.log[:6] == ["away>world", "world>base", "base>hall", "hall>hall_menu", "hall_menu>panel",
                            "panel>busy_city"]


def test_without_plan_or_locked_plot_it_stops_after_two_camera_resets():
    toggle = (30, 799, 12)
    game, task, result = play({"away": ("after_away", [(*toggle, "world")], None),
                               "world": ("after_world", [(*toggle, "away")], None)}, "away")
    assert result == R.NO_RESCUE_PLAN and task.last_result().success
    assert game.log == ["away>world", "world>away"] * 2


def test_locked_plot_that_never_opens_the_hall_is_reported_as_stuck():
    toggle = (30, 799, 12)
    game, task, result = play({"base": ("after_base", [(209, 406, 40, "base"), (*toggle, "world")], None),
                               "world": ("after_world", [(*toggle, "base")], None)}, "base")
    assert result == R.STUCK, game.log


DEPENDENCY = {
    "rescue": ("rescue", [(203, 647, 30, "locked")], None),
    "locked": ("plot_locked", [(183, 447, 25, "hall")], None),
    "hall": ("city", [(199, 405, 25, "hall_menu")], None),
    "hall_menu": ("menu", [(199, 497, 15, "panel")], None),
    "panel": ("up_needs_training", [(358, 580, 20, "plot")], None),
    "plot": ("city", [(200, 405, 25, "build")], None),
    "built": ("city", [(30, 505, 14, "BAD"), (30, 179, 12, "BAD")], None),
}


def test_missing_dependency_is_built_for_free():
    """Papaya 24/12: Chu thanh doi Bai tap luyen, Chuyen tiep dan toi o dat trong."""
    game = FakeGame({**DEPENDENCY, "build": ("build_training", [(89, 812, 60, "built")], None)}, "rescue")
    task = ce.CityExpansionTask(game, sleep_fn=lambda s: task.cancel() if game.now == "built" else None)
    task.run()
    assert "build>built" in game.log and task.stats["built"] == 1, game.log
    assert not [e for e in game.log if "miss" in e or "BAD" in e], game.log


def test_another_building_type_is_not_built():
    game, task, result = play({**DEPENDENCY, "build": ("dev_build", [(89, 812, 60, "BAD"), (315, 812, 60, "BAD")],
                                                       "plot")}, "rescue")
    assert result == R.STUCK and "Can xay" in task.last_result().summary, (task.last_result(), game.log)
    assert task.stats["built"] == 0 and not [e for e in game.log if "BAD" in e]


def test_dependency_name_and_title_are_compared_loosely():
    img = frame("up_needs_training")
    names = ce.read_dependency_names(img, ce.read_upgrade(img).forward)
    assert any(ce.same_building(ce.read_panel_title(frame("build_training")), n) for n in names), names
    assert not any(ce.same_building(ce.read_panel_title(frame("dev_build")), n) for n in names), names


def test_short_beacon_of_the_next_plot_is_seen():
    """Camera vua ve o ke tiep: cot sang chi ~22 px (farm 26/12: 48 luot khai pha bo qua o dat nay)."""
    x, y = ce.find_beacon(frame("beacon_short"))
    assert abs(x - 197) <= 4 and abs(y - 491) <= 6
    for name in ("city", "menu", "after_away", "after_base", "busy_fire", "island"):
        if os.path.exists(os.path.join(FIX, name + ".png")) or os.path.exists(os.path.join(FIX, name + ".jpg")):
            assert ce._short_beacon(frame(name)) is None, name


def test_next_plot_is_attacked_when_the_plan_icon_is_gone():
    toggle = (30, 799, 12)
    states = dict(SPEEDUP_STATES)
    states.update({
        "away": ("after_away", [(*toggle, "world")], None),
        "world": ("after_world", [(*toggle, "plot")], None),
        "plot": ("beacon_short", [(197, 491, 12, "formation")], None),
        "formation": ("formation", [(202, 810, 20, "lost1")], None),
        "lost1": ("lost_retry", [(277, 742, 25, "lost2")], None),
        "lost2": ("lost_skip", [(114, 748, 25, "reward")], None),
        "reward": ("reward", [], "busy_city"),
    })
    game, task, result = play(states, "away")
    assert result == R.OUT_OF_SPEEDUPS, (task.last_result(), game.log)
    assert game.log[:6] == ["away>world", "world>plot", "plot>formation", "formation>lost1", "lost1>lost2",
                            "lost2>reward"]
    assert task.stats["battles_skipped"] == 1


def test_next_plot_that_does_not_react_ends_the_run():
    toggle = (30, 799, 12)
    game, task, result = play({"plot": ("beacon_short", [(*toggle, "world")], None),
                               "world": ("after_world", [(*toggle, "plot")], None)}, "plot")
    assert result in (R.NO_RESCUE_PLAN, R.STUCK)
    assert len(game.log) < 40, game.log


def test_island_guide_is_followed_back_to_the_city():
    """Farm 26/12 phone 04: 18 lan ESC khong thoat duoc 'Hai dao cua toi'."""
    assert ce.recognise(frame("island"))[1] == S.ISLAND
    states = dict(SPEEDUP_STATES)
    states["island"] = ("island", [(376, 832, 15, "island2")], None)
    states["island2"] = ("island", [(30, 57, 12, "busy_city")], None)
    game, task, result = play(states, "island")
    assert result == R.OUT_OF_SPEEDUPS and "island>island2" in game.log and "island2>busy_city" in game.log, game.log


def test_island_that_never_lets_go_is_reported():
    game, task, result = play({"island": ("island", [], None)}, "island")
    assert result == R.STUCK and len(game.log) <= 10, game.log
