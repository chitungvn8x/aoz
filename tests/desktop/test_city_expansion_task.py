"""city_expansion_task: nhan dien tren anh that va choi thu tren game gia lap bang anh that."""
import os
import sys

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import city_expansion_task as ce  # noqa: E402
from screen_text import parse_duration, read_text  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "city_expansion")
S, R = ce.Screen, ce.CityExpansionResult


@pytest.fixture(autouse=True)
def no_hall_peek(monkeypatch):
    """Di tim Chu thanh can ca ban do that; cac thanh pho gia lap o day chi co vai anh."""
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: None)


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

    def swipe(self, x1, y1, x2, y2, *_):
        row = self.states[self.now]
        target = row[3] if len(row) > 3 and x1 - x2 > 100 else self.now      # muc thu tu: man hinh sau khi luot trai
        self.log.append(f"{self.now}>SWIPE>{target}")
        self.now = target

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


CLOCKS = {"speed_24m": 1429, "speed_34m": 2039, "speed_3h34": 12841, "speed_5h37": 20263,
          "speed_5h44": 20653, "speed_5m_glow": 17058, "speed_9m": 585, "speed_free": 269}


@pytest.mark.parametrize("name", sorted(CLOCKS))
def test_clock_is_read_on_the_farm_phones_too(name):
    """May farm cho anh 400x822: bang tang toc nam cao hon 31 diem anh, khoang cach ben trong giu nguyen."""
    s10 = frame(name)
    farm = cv2.copyMakeBorder(s10[31:], 0, 9, 0, 0, cv2.BORDER_REPLICATE)
    assert farm.shape[0] == 822
    for img in (s10, farm):
        view = ce.read_speedup(img, read_text(img))
        assert view.remaining_s == CLOCKS[name]
        assert ce._match_clock(ce._clock_strip(img, view.use[1] / img.shape[0])) == CLOCKS[name]


def test_long_clock_never_loses_its_hours(monkeypatch):
    """OCR tung doc 08:05:48 thanh 05:48: dong ho dai hon mot gio thi khong nhan so duoi mot gio."""
    img = frame("speed_5h44")
    text = read_text(img)
    monkeypatch.setattr(ce, "_match_clock", lambda strip: None)
    monkeypatch.setattr(ce, "parse_duration", lambda t: 44 * 60 + 13)
    assert ce.read_speedup(img, text).remaining_s in (None, 20653)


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


@pytest.mark.parametrize("level,expected", [(23, R.TARGET_LEVEL_REACHED), (13, R.TARGET_LEVEL_REACHED), (12, R.NO_RESCUE_PLAN)])
def test_fully_opened_city_is_judged_by_its_hall_level(monkeypatch, level, expected):
    """Thu that S10+ 2026-12-26: Chu thanh Lv.23, khong con o dat khoa nao dan toi bang Chu thanh."""
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: level)
    toggle = (30, 799, 12)
    game, task, result = play({"away": ("after_away", [(*toggle, "world")], None),
                               "world": ("after_world", [(*toggle, "away")], None)}, "away")
    done = task.last_result()
    assert result == expected and done.payload["target_reached"] == (level >= 13) and f"Lv.{level}" in done.summary
    assert done.payload["hall_level"] == level
    # Below the goal there must be a locked plot: look once more, then come back soon, the build team is idle.
    assert len(game.log) == (4 if level >= 13 else 8)
    assert (done.next_wake_at is None) == (level >= 13)


def test_a_path_found_on_the_second_look_is_followed(monkeypatch):
    """Farm 2027-01-01 (Kumquat): the locked-plot line was hidden once, the next visit found it hours later."""
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: 11)
    toggle = (30, 799, 12)
    states = dict(SPEEDUP_STATES)
    for n in (1, 2, 3):
        states[f"away{n}"] = ("after_away", [(*toggle, f"world{n}")], None)
        states[f"world{n}"] = ("after_world", [(*toggle, f"away{n + 1}" if n < 3 else "base")], None)
    states.update({
        "base": ("after_base", [(209, 406, 25, "hall")], None),
        "hall": ("after_away", [(200, 405, 25, "hall_menu")], None),
        "hall_menu": ("menu", [(199, 497, 15, "panel")], None),
        "panel": ("up_paid", [(301, 807, 25, "busy_city")], None),
    })
    game, task, result = play(states, "away1")
    assert result == R.OUT_OF_SPEEDUPS, (task.last_result(), game.log)
    assert "base>hall" in game.log and "panel>busy_city" in game.log


def test_peeking_at_the_hall_reads_the_level_and_never_upgrades(monkeypatch):
    import building_upgrade_task as bu
    monkeypatch.undo()
    monkeypatch.setattr(bu.BuildingUpgradeTask, "_capture_screen", lambda self: frame("up_needs_training"))
    seen = {}

    def run(self, cancel_token=None):
        seen.update(target=self.config.target_building, result=self._resolve_dependencies(), stopped=self._cancelled)
    monkeypatch.setattr(bu.BuildingUpgradeTask, "run", run)
    task = ce.CityExpansionTask(FakeGame({}, ""), sleep_fn=lambda s: None)
    assert task._peek_hall_level() == 8
    assert seen == {"target": "building_main_hall", "result": bu.BuildingUpgradeResult.BLOCKED_BY_CITY_HALL, "stopped": True}


def test_event_advert_that_ignores_esc_is_closed_by_its_x():
    game, task, result = play({"ad": ("event_match", [(345, 152, 10, "busy_city")], None), **SPEEDUP_STATES}, "ad")
    assert game.log[0] == "ad>busy_city", game.log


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


@pytest.mark.parametrize("swipe_works", [True, False])
def test_the_build_list_is_turned_to_the_needed_type(swipe_works):
    """Farm 27/12 phone 1 va 4: can Bai tap luyen, bang xay moi mo ra o Nong truong (loai dau tien trong dai chon)."""
    farm = ("dev_build", [(89, 812, 60, "BAD"), (315, 812, 60, "BAD"), (344, 253, 25, "train")], "plot",
            "train" if swipe_works else "build")
    game = FakeGame({**DEPENDENCY, "build": farm, "train": ("build_training", [(89, 812, 60, "built")], None)}, "rescue")
    task = ce.CityExpansionTask(game, sleep_fn=lambda s: task.cancel() if game.now == "built" else None)
    task.run()
    way = ["build>SWIPE>train"] if swipe_works else ["build>SWIPE>build", "build>train"]
    assert game.log[game.log.index("plot>build") + 1:] == way + ["train>built"], game.log
    assert task.stats["built"] == 1


def test_a_build_list_that_goes_round_is_left(monkeypatch):
    names = iter(["nong truong", "xuong luyen dau", "tram y te", "nong truong"])
    monkeypatch.setattr(ce, "read_panel_title", lambda img: next(names))
    task = ce.CityExpansionTask(FakeGame({"build": ("dev_build", [], "city", "build"), "city": ("city", [], None)}, "build"),
                                sleep_fn=lambda s: None)
    task._needed = ["bai tap luyen"]
    for _ in range(4):
        task._on_build_new(frame("dev_build"), None)
    assert task._raw_adapter.log == ["build>SWIPE>build"] * 3 + ["build>ESC>city"] and task._wrong_builds == 1


@pytest.mark.parametrize("behind,taps", [("city", 2), ("world", 3)])
def test_the_city_button_is_not_tapped_again_behind_a_closed_advert(monkeypatch, behind, taps):
    """Farm 27/12 phone 2 va 4: quang cao che thanh pho da vao; bam nua la ra ban do the gioi va dung cho 4 phut."""
    state = {"now": "city", "taps": 0}

    def tap(self, point, why):
        state["taps"] += 1
        state["now"] = {1: "world", 2: "advert"}.get(state["taps"], "world" if state["now"] == "city" else "city")

    monkeypatch.setattr(ce, "find_build_team_icon", lambda img, _: (30, 140) if state["now"] == "city" else None)
    monkeypatch.setattr(ce, "find_banner_button", lambda img: state["now"] == "advert")
    monkeypatch.setattr(ce.CityExpansionTask, "_tap", tap)
    monkeypatch.setattr(ce.CityExpansionTask, "_close_banner", lambda self, img: state.update(now=behind))
    task = ce.CityExpansionTask(FakeGame({"x": ("city", [], None)}, "x"), sleep_fn=lambda s: None)
    task._reset_view(frame("city"))
    assert state == {"now": "city", "taps": taps}


def test_every_task_built_on_expansion_can_count_a_won_battle():
    """Farm 27/12 02:37: KeyError 'battles_won' lam hong ca tac vu Xay dung."""
    import city_development_task as cd
    import revival_plan_task as rp
    import seven_day_plan_task as sd
    img = frame("reward")
    for cls in (ce.CityExpansionTask, cd.CityDevelopmentTask, rp.RevivalPlanTask, sd.SevenDayPlanTask):
        task = cls(FakeGame({"won": ("city", [], None)}, "won"), sleep_fn=lambda s: None)
        before = tuple(task.stats)
        ce.CityExpansionTask._on_won(task, img, read_text(img))
        assert task.stats["battles_won"] == 1 and tuple(task.stats)[:len(before)] == before, cls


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


def test_beacon_is_tried_again_after_progress():
    """Longan 02/01/2027: 3 lan thu het o cot sang cu, Chu thanh len cap mo o moi ma bot khong nhin nua."""
    game, task, _ = play({"busy_city": SPEEDUP_STATES["busy_city"]}, "busy_city")
    img = frame("beacon_short")
    task._wait = lambda s: None
    task._reset_view = lambda i: None
    task._after_progress, task._beacon_tries = (), 3
    task._continue_after_plan(img)
    assert task._beacon_tries == 3                     # chua co gi moi: khong thu lai cot sang cu
    task.stats["battles_started"] += 1
    task._continue_after_plan(img)
    assert task._beacon_tries == 0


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


# -- khai pha ket thuc khi Chu thanh len cap dich ------------------------------
@pytest.mark.parametrize("name,level", [
    ("up_days_note10", 17), ("up_forward", 6), ("up_free", 1), ("up_needs_training", 8), ("up_paid", 4),
    ("up_science", 5), ("dev_up_gold", 4),
    ("panel_camp_7", 7), ("panel_workshop_4", 4)])
def test_level_on_the_upgrade_panel(name, level):
    assert ce.read_upgrade_level(frame(name)) == level


def test_level_needs_both_numbers():
    img = frame("up_paid")
    img[:, int(.5 * img.shape[1]):] = 0                     # chi con so ben trai
    assert ce.read_upgrade_level(img) is None
    assert ce.read_team_hall_level(frame("team_busy")) == 5
    assert ce.read_team_hall_level(frame("team_idle")) is None


HALL_PANEL = {**covered_states("panel"), "panel": ("up_needs_training", [(358, 580, 20, "BAD")], "c")}      # Lv.8 > Lv.9


def test_hall_already_at_the_target_ends_without_pressing():
    for goal in (8, 5):
        game, task, result = play(HALL_PANEL, "c", target_hall_level=goal)
        assert result == R.TARGET_LEVEL_REACHED and game.log[-1] == "panel>ESC>c", (task.last_result(), game.log)
        assert task.last_result().success and task.last_result().payload["target_reached"]


def press_target(monkeypatch, level=12, **states):
    """Chu thanh Lv.12 > Lv.13 bam duoc nut Nang cap; chi so cap la gia, con lai la anh that."""
    monkeypatch.setattr(ce, "read_upgrade_level", lambda img: level)
    monkeypatch.setattr(ce, "read_panel_title", lambda img: "chu thanh")
    real, title = ce.ScreenText.find, (.3, 0, .7, .12)
    monkeypatch.setattr(ce.ScreenText, "find", lambda self, phrase, region=None, threshold=.76:
                        ce.Hit(1.0, (0, 0, 1, 1)) if (phrase, region) == ("chu thanh", title)
                        else real(self, phrase, region, threshold))
    return play({**SPEEDUP_STATES, **covered_states("panel"),
                 "panel": ("up_paid", [(301, 807, 25, "busy_city")], "c"), **states}, "c")


def test_target_still_being_built_is_not_finished(monkeypatch):
    """Chu thanh len Lv.13 la de mo khu dat cuoi: con phai quay lai chiem no."""
    game, task, result = press_target(monkeypatch)
    done = task.last_result()
    assert "khu dat cuoi" in done.summary and not done.payload["target_reached"] and done.payload["target_pressed"]
    assert result == R.OUT_OF_SPEEDUPS and "panel>busy_city" in game.log, (done, game.log)
    assert task.stats["speedups_used"] == 2 and done.payload["hall_building"] and done.next_wake_at


def test_a_lower_level_is_not_the_target(monkeypatch):
    for level in (11, None):
        game, task, result = press_target(monkeypatch, level)
        assert result == R.OUT_OF_SPEEDUPS and not task.last_result().payload["target_pressed"], (level, game.log)


# Sau khi Chu thanh len Lv.13: di chiem khu dat cuoi, roi khong con o nao nua.
LAST_PLOT = {
    "end": ("covered_plot", [(30, 179, 12, "BAD"), (30, 503, 14, "last_plan")], None),
    "last_plan": ("covered_plan", [(200, 646, 30, "last_plot")], None),
    "last_plot": ("plot_open", [(188, 447, 60, "last_fight")], None),
    "last_fight": ("formation", [(202, 810, 20, "last_lost")], None),
    "last_lost": ("lost_skip", [(114, 748, 25, "away")], None),
    "away": ("after_away", [(30, 799, 12, "world")], None),
    "world": ("after_world", [(30, 799, 12, "away")], None),
}


def test_the_last_plot_is_taken_right_after_the_hall_is_finished(monkeypatch):
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: 13)
    game, task, result = press_target(
        monkeypatch, team=("team_busy", [(317, 360, 20, "free")], "busy_city"),
        free=("speed_free", [(326, 377, 15, "team_idle")], None), team_idle=("team_idle", [], "end"), **LAST_PLOT)
    done = task.last_result()
    assert result == R.TARGET_LEVEL_REACHED and done.payload["hall_upgraded"] == 1, (done, game.log)
    assert done.payload["battles_skipped"] == 1 and done.payload["hall_level"] == 13
    assert game.log.index("last_fight>last_lost") > game.log.index("free>team_idle")
    assert done.payload["target_reached"] and not done.payload["hall_building"]


def test_a_run_after_the_long_build_takes_the_last_plot(monkeypatch):
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: 13)
    monkeypatch.setattr(ce, "build_team_is_idle", lambda img, icon: True)
    game, task, result = play(LAST_PLOT, "end", target_pressed=True)
    assert result == R.TARGET_LEVEL_REACHED and task.stats["battles_skipped"] == 1, game.log


def test_missed_tap_on_upgrade_is_not_a_finish(monkeypatch):
    """Doi xay 0/1 ma khong co bang chung nao: chua phai la xong."""
    monkeypatch.setattr(ce, "build_team_is_idle", lambda img, icon: True)
    game, task, result = press_target(
        monkeypatch, panel=("up_paid", [(301, 807, 25, "idle")], "c"),
        idle=("after_away", [(30, 179, 12, "team_idle"), (30, 799, 12, "world")], None),
        team_idle=("team_idle", [], "idle"), world=("after_world", [(30, 799, 12, "idle")], None))
    assert result == R.NO_RESCUE_PLAN and task.last_result().payload["target_pressed"], game.log


def test_press_is_remembered_by_the_next_run():
    game, task, result = play(SPEEDUP_STATES, "busy_city", target_pressed=True)      # app tat giua chung
    assert result == R.OUT_OF_SPEEDUPS and "khu dat cuoi" in task.last_result().summary, game.log
    game, task, result = play(SPEEDUP_STATES, "busy_city", target_hall_level=5)      # bang doi xay ghi Lv. 5
    assert result == R.OUT_OF_SPEEDUPS and "khu dat cuoi" in task.last_result().summary, game.log


HALL, RECON, OIL, DEPOT = "building_main_hall", "building_recon_center", "building_oil_refinery", "building_depot"


class DependencyCity:
    """Phone 4, 2026-12-26: Chu thanh can Trung tam tinh bao, no can Xuong luyen dau, nhung bam giua man hinh lai
    trung nha ben canh; nha do doi Chu thanh. Chi ten bang va dong dieu kien la gia lap, thao tac la cua task that."""
    NEXT = {HALL: RECON, RECON: OIL, DEPOT: HALL}

    def __init__(self, monkeypatch, oil_spot, readable, wrong_can_upgrade=False):
        import building_upgrade_task as bu
        self.oil_spot, self.at, self.panel, self.log = oil_spot, HALL, None, []
        self.wrong_can_upgrade, self.upgraded = wrong_can_upgrade, []
        city, up = frame("plot_centered"), frame("up_forward")
        text = read_text(city)
        task = self.task = ce.CityExpansionTask(None, sleep_fn=lambda s: None)
        task._next_frame = lambda: up if self.panel else city
        task._recognise = lambda img: (text, S.UPGRADE if self.panel else S.CITY)
        task._upgrade_menu = lambda img: (1, 1) if self.menu else None
        task._tap, task._esc = self.tap, self.esc
        task._continue_after_plan = lambda img: self.restart()
        self.menu = None
        monkeypatch.setattr(ce, "find_rescue_icon", lambda img: None)
        monkeypatch.setattr(ce, "find_titan_icon", lambda img: None)
        monkeypatch.setattr(ce, "find_beacon", lambda img: None)
        monkeypatch.setattr(ce, "find_guide_hand", lambda img: None)
        monkeypatch.setattr(ce, "build_team_is_idle", lambda img, icon: True)
        monkeypatch.setattr(ce, "read_upgrade_level", lambda img: 9)
        monkeypatch.setattr(ce, "read_dependency_names",
                            lambda img, f: [bu.PANEL_TITLES[self.NEXT[self.panel]].replace(" ", "")] if readable else ["cicht"])
        monkeypatch.setattr(bu, "read_panel_building", lambda img: (self.panel, 1.0, bu.PANEL_TITLES[self.panel]))
        monkeypatch.setattr(ce, "read_upgrade", lambda img: ce.UpgradeView(
            forward=None if self.can_upgrade() else (358, 554), upgrade=(301, 824) if self.can_upgrade() else None, free=None))

    def can_upgrade(self):
        return self.panel == OIL or (self.panel == DEPOT and self.wrong_can_upgrade)

    def restart(self):
        self.at, self.menu, self.task._hop = HALL, None, None
        self.task._expect, self.task._target_try = "TARGET", 0

    def tap(self, point, why):
        if point == (1, 1):
            self.panel, self.menu = self.menu, None
        elif why.startswith("Chuyen tiep"):
            self.at, self.panel = self.NEXT[self.panel], None
        elif why == "Nang cap":
            self.upgraded.append(self.panel)
            raise ce._Stop(R.COMPLETED, "xong")
        else:
            self.log.append((round(point[0]), round(point[1])))
            self.menu = self.at if self.at != OIL else (OIL if self.oil_spot and abs(point[0] - self.oil_spot[0]) < 12
                                                        and abs(point[1] - self.oil_spot[1]) < 12 else DEPOT)

    def esc(self, why):
        self.panel = self.menu = None


@pytest.mark.parametrize("readable", [True, False])
def test_neighbour_opened_instead_of_the_needed_building_is_left(monkeypatch, readable):
    game = DependencyCity(monkeypatch, (164, 405), readable)
    result = game.task.run()
    assert result == R.COMPLETED and game.upgraded == [OIL], (game.task.last_result(), game.log)
    assert len(game.log) < 25, game.log


def test_a_readable_wrong_panel_is_never_upgraded(monkeypatch):
    game = DependencyCity(monkeypatch, (164, 405), True, wrong_can_upgrade=True)
    assert game.task.run() == R.COMPLETED and game.upgraded == [OIL], game.log


@pytest.mark.parametrize("readable", [True, False])
def test_dependency_that_cannot_be_opened_stops_instead_of_circling(monkeypatch, readable):
    game = DependencyCity(monkeypatch, None, readable)
    assert game.task.run() == R.STUCK and not game.upgraded and len(game.log) < 60, (game.task.last_result(), len(game.log))


def test_next_run_starts_with_the_tap_that_opened_the_right_building(monkeypatch):
    """Phone 4: moi lan chay deu mo nham Can cu phuc hoi 2 lan roi moi trung Xuong luyen dau."""
    first = DependencyCity(monkeypatch, (214, 396), True)
    assert first.task.run() == R.COMPLETED
    points = first.task.last_result().payload["tap_points"]
    assert points == {f"{RECON}>{OIL}": 2}
    second = DependencyCity(monkeypatch, (214, 396), True)
    second.task.config.tap_points = points
    assert second.task.run() == R.COMPLETED and second.upgraded == [OIL]
    assert len(second.log) < len(first.log) and second.log[-1] == first.log[-1], second.log
    assert second.task.last_result().payload["tap_points"] == points


def test_remembered_tap_that_no_longer_fits_is_forgotten(monkeypatch):
    game = DependencyCity(monkeypatch, (200, 413), True)
    game.task.config.tap_points = {f"{RECON}>{OIL}": 9}
    assert game.task.run() == R.COMPLETED and game.upgraded == [OIL], game.log
    assert game.task.last_result().payload["tap_points"] == {}


def test_wrong_building_leaves_two_pictures(monkeypatch):
    import aoz_desktop.core.debug_frames as df
    saved = []
    monkeypatch.setattr(df, "save_debug_frame", lambda img, p, task, tag: saved.append(tag))
    game = DependencyCity(monkeypatch, (200, 443), True)
    game.task.config.save_frames = True
    assert game.task.run() == R.COMPLETED
    assert saved == [f"before_{OIL}", f"wrong_for_{OIL}"]


def test_needed_building_is_named_only_when_the_text_is_clear():
    assert ce.needed_building(["xuongluyendaulv9", "xubngluyendau"]) == OIL
    assert ce.needed_building(["baitopluyen", "baltapluyen"]) == "building_training_grounds"
    assert ce.needed_building(["cicht", "citht", "tuogcich"]) == "building_city_wall"
    assert ce.needed_building(["cicht", "citht"]) is None and ce.needed_building([]) is None


# -- nho lien minh giup truoc khi tang toc ------------------------------------
def with_hand(name, *spots):
    """Dan ban tay that (cat tu anh farm city_glitter) len anh thanh pho."""
    farm = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "farm_1228", "city_glitter.png"))
    hand, img = farm[434:470, 322:358], frame(name).copy()
    for x, y in spots:
        img[y - 18:y + 18, x - 18:x + 18] = hand
    return img


def test_help_hand_is_found_only_when_it_is_there():
    farm = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "farm_1228", "city_glitter.png"))
    (x, y), = ce.find_help_hands(farm)
    assert abs(x - 340) <= 3 and abs(y - 452) <= 3
    for name in ("city", "menu", "plot_open", "plot_locked", "team_busy", "dev_plots", "beacon_only", "after_base"):
        assert ce.find_help_hands(frame(name)) == [], name
    near, far = ce.find_help_hands(with_hand("city", (120, 250), (200, 330)))
    assert abs(near[0] - 200) <= 3 and abs(far[0] - 120) <= 3


class HandGame(FakeGame):
    def capture(self):
        name = self.states[self.now][0]
        return name if isinstance(name, np.ndarray) else super().capture()


@pytest.mark.parametrize("late", [0, 1, 2])
def test_asks_the_alliance_before_any_speedup(late):
    """Vua bam Nang cap: bam ban tay (hien ra cham vai giay cung cho), xong moi mo bang doi xay de tang toc."""
    states = dict(SPEEDUP_STATES, paid=("up_paid", [(301, 807, 25, "wait")], None),
                  wait=("city", [], None),
                  hand=(with_hand("city", (200, 330)), [(200, 330, 15, "busy_city")], None))
    game = HandGame(states, "paid")
    seen = []

    def capture():
        if game.now == "wait":
            seen.append(1)
            if len(seen) > late:
                game.now = "hand"
        return HandGame.capture(game)
    game.capture = capture
    task = ce.CityExpansionTask(game, ce.CityExpansionConfig(), sleep_fn=lambda s: None)
    assert task.run() == R.OUT_OF_SPEEDUPS, game.log
    assert game.log[:4] == ["paid>wait", "hand>busy_city", "busy_city>team", "team>s1"]
    assert task.stats["upgrades"] == 1


def test_no_alliance_no_hand_goes_on_to_the_speedups():
    states = dict(SPEEDUP_STATES, paid=("up_paid", [(301, 807, 25, "busy_city")], None))
    game, task, result = play(states, "paid")
    assert result == R.OUT_OF_SPEEDUPS and game.log[:3] == ["paid>busy_city", "busy_city>team", "team>s1"], game.log


def test_a_hand_that_stays_is_tapped_once():
    img = with_hand("city", (200, 330))
    states = dict(SPEEDUP_STATES, paid=("up_paid", [(301, 807, 25, "hand")], None),
                  hand=(img, [(200, 330, 15, "hand"), (30, 179, 12, "team")], None))
    states["team"] = ("team_busy", [(317, 360, 20, "s1")], "busy_city")
    game = HandGame(states, "paid")
    task = ce.CityExpansionTask(game, ce.CityExpansionConfig(), sleep_fn=lambda s: None)
    assert task.run() == R.OUT_OF_SPEEDUPS, game.log
    assert game.log[:4] == ["paid>hand", "hand>hand", "hand>team", "team>s1"]
