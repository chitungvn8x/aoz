"""Soldier promotion at the troop gate: replayed on real frames of phones 4, 5 and the S10+ (2026-12-26)."""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import soldier_promotion as sp
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from soldier_promotion import Page
from tests.desktop.test_daily_jobs import BOTH, Jobs, cycle, farm  # noqa: F401

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "promotion")


@pytest.fixture(autouse=True)
def screenshots_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("elite_monster._HERE", str(tmp_path))


def frame(name):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    assert img is not None, name
    return img


def look(name):
    img = frame(name)
    job = sp.SoldierPromotion(SimpleNamespace(capture_game_area=lambda: img))
    return sp.classify(*job._look())


@pytest.mark.parametrize("name,page", [
    ("city_p4", Page.HOME), ("idle_p4", Page.HOME), ("ready_p4", Page.HOME), ("bubble_p4", Page.HOME),
    ("busy_p4", Page.HOME), ("way2_s10", Page.HOME), ("ring_p4", Page.RING), ("ring_p5", Page.RING),
    ("busy_ring_p4", Page.RING), ("page_gun_p4", Page.PROMOTE), ("none_p5", Page.PROMOTE)])
def test_pages(name, page):
    assert look(name) == page


@pytest.mark.parametrize("name,gate,bubble,ring,busy", [
    ("idle_p4", 1, 0, 0, 0), ("ready_p4", 1, 0, 0, 0), ("bubble_p4", 1, 1, 0, 0), ("busy_p4", 1, 0, 0, 1),
    ("ring_p4", 1, 0, 1, 0), ("ring_p5", 1, 0, 1, 0), ("busy_ring_p4", 1, 0, 0, 1), ("city_p4", 0, 0, 0, 0),
    ("busy1_live", 1, 0, 0, 1), ("busy2_live", 1, 0, 0, 1), ("busy3_live", 1, 0, 0, 1), ("busy_ring_live", 1, 0, 0, 1),
    ("start_live", 1, 0, 0, 1),
    ("main_s10", 0, 0, 0, 0), ("wall_s10", 0, 0, 0, 0), ("way1_s10", 1, 1, 1, 0), ("way2_s10", 1, 1, 1, 0)])
def test_what_is_at_the_gate(name, gate, bubble, ring, busy):
    img = frame(name)
    spot = sp.find_gate(img)
    assert (bool(spot), bool(sp.find_bubble(img)), bool(sp.find_ring_button(img))) == (bool(gate), bool(bubble), bool(ring))
    if spot:
        assert sp.is_running(img, spot) == bool(busy)


def test_troops():
    troops = sp.read_troops(frame("page_sniper_p4"))
    assert [(t.level, t.count) for t in troops] == [(2, 1530), (2, 720), (1, 1230), (1, 1224)]
    assert sp.chosen_level(frame("page_sniper_p4")) == 2 and sp.chosen_level(frame("page_hero_p4")) == 1
    assert sp.read_troops(frame("none_p5")) == []


def test_troops_of_a_bigger_account():
    troops = sp.read_troops(frame("page_six_live"))
    assert [(t.level, t.count) for t in troops] == [(2, 4491), (2, 1720), (1, 447), (1, 453), (1, 608), (1, 745)]


def test_level_three_and_four_are_never_one_or_two():
    assert sp.read_level(frame("page_gun_p4"), (303, 537)) == 3
    assert sp.read_level(frame("page_sniper_p4"), (303, 537)) is None        # IV


def set_level(img, row, col, name, src):
    """Another level badge in one cell of the list."""
    x, y = (73, 268)[col], (98, 173)[row]
    sx, sy = src
    img[y - 6:y + 7, x - 10:x + 4] = frame(name)[sy - 6:sy + 7, sx - 10:sx + 4]


THREE, FOUR = ("page_gun_p4", (303, 537)), ("page_sniper_p4", (303, 537))


class Game:
    """The gate and the promotion page. Fails on any tap that is not an expected button."""

    PAGES = {(0, 0): "page_sniper_p4", (1, 0): "page_gun_p4", (1, 1): "page_hero_p4"}

    def __init__(self, gate="idle", levels=None, troops=True, gray=(), popup=(), eats=0):
        self.gate, self.levels, self.troops, self.gray, self.popup = gate, levels or {}, troops, set(gray), set(popup)
        self.page, self.cell, self.sent, self.exit_dialog, self.eats, self.taps = "city", (0, 0), [], False, eats, 0

    def capture_game_area(self):
        if self.page == "city":
            return frame({"idle": "idle_p4", "ready": "ready_p4", "bubble": "bubble_p4", "busy": "busy_p4"}[self.gate])
        if self.page == "ring":
            return frame("busy_ring_p4" if self.gate == "busy" else "ring_p4")
        if self.page == "weird":
            return np.full((822, 400, 3), 40, np.uint8)
        if not self.troops:
            return frame("none_p5")
        img = frame(self.PAGES.get(self.cell, "page_sniper_p4"))
        if self.cell in self.gray:
            img[770:810] = frame("page_zero_p4")[770:810]
        for (row, col), src in self.levels.items():
            set_level(img, row, col, *src)
        return img

    def click(self, x, y):
        self.taps += 1
        near = lambda px, py, dx=25, dy=20: abs(x - px) <= dx and abs(y - py) <= dy
        if self.eats:
            self.eats -= 1
            return
        if self.page == "city" and self.gate == "bubble" and near(201, 310, 15, 15):
            self.page = "promote"
        elif self.page == "city" and near(200, 365):
            if self.gate == "ready":
                self.gate = "bubble"
            else:
                self.page = "ring"
        elif self.page == "ring" and self.gate != "busy" and near(242, 431, 15, 15):
            self.page = "promote"
        elif self.page == "ring" and near(200, 365):
            self.page = "city"
        elif self.page == "promote" and 45 < y < 200:
            self.cell = (int(y > 115), int(x > 200))
        elif self.page == "promote" and near(311, 790, 60, 14):
            assert self.cell not in self.gray
            if self.cell in self.popup:
                self.page = "weird"
            else:
                self.sent.append(self.cell)
                self.page, self.gate = "city", "busy"
        else:
            raise AssertionError(f"wrong tap {x},{y} on {self.page}")

    def swipe(self, *_):
        raise AssertionError("short list: nothing to scroll")

    def send_key(self, key):
        self.exit_dialog |= self.page == "city"
        self.page = {"weird": "promote", "promote": "city"}.get(self.page, self.page)


class Store(dict):
    def load_raw_setting(self, key, default=None):
        return self.get(key, default)

    def save_raw_setting(self, key, value):
        self[key] = value


def play(game, ledger=None, **kw):
    now = [0.0]

    def sleep(s):
        now[0] += s
    result = sp.SoldierPromotion(game, ledger, go_to_gate=lambda: True, sleep_fn=sleep, clock=lambda: now[0], **kw).run()
    assert not game.exit_dialog and game.page == "city"
    return result


@pytest.mark.parametrize("gate,collected", [("idle", False), ("bubble", False), ("ready", True)])
def test_level_one_largest_group_is_sent(gate, collected):
    game = Game(gate)
    result = play(game)
    assert (result.status, result.collected, game.sent) == ("SENT", collected, [(1, 0)])


def test_running_batch_is_left_alone():
    game, ledger = Game("busy"), sp.PromotionLedger(Store(), "a", clock=lambda: 1000.0)
    assert play(game, ledger).status == "BUSY" and game.taps == 0


def test_end_time_of_the_batch_is_remembered():
    now = [1000.0]
    ledger = sp.PromotionLedger(Store(), "a", clock=lambda: now[0])
    result = play(Game(), ledger)
    assert "7 giờ 10 phút" in result.summary and not ledger.is_due()      # the page of the gun soldiers says 07:10:01
    now[0] += 7 * 3600 + 601
    assert ledger.is_due()


@pytest.mark.parametrize("name,seconds", [("page_sniper_p4", 51000), ("page_hero_p4", 30600), ("page_gun_p4", 25800),
                                          ("page_zero_p4", None), ("none_p5", None)])
def test_time_on_the_page(name, seconds):
    assert sp.read_page_time(frame(name)) == seconds


def test_level_two_when_there_is_no_level_one():
    game = Game(levels={(1, 0): THREE, (1, 1): FOUR})
    assert play(game).status == "SENT" and game.sent == [(0, 0)]


def test_nothing_to_promote_is_a_safe_exit():
    assert play(Game(troops=False)).status == "NONE"
    game = Game(levels={(0, 0): FOUR, (0, 1): THREE, (1, 0): THREE, (1, 1): FOUR})
    assert play(game).status == "NONE" and game.sent == []


@pytest.mark.parametrize("kw", [{"gray": [(1, 0)]}, {"popup": [(1, 0)]}])
def test_type_that_cannot_be_sent_is_skipped(kw):
    game = Game(**kw)
    assert play(game).status == "SENT" and game.sent == [(1, 1)]


@pytest.mark.parametrize("levels,want,end", [
    ([4, 4, 3, 3, 2, 2, 1, 1], 1, 1), ([2, 2, 3, 3, 3, 3, 3, 3], 2, 0), ([3] * 8, None, 0)])
def test_long_list_is_scrolled_down_then_searched_upwards(levels, want, end):
    """Two views of six rows; the second starts two rows lower."""
    job, view = sp.SoldierPromotion(None), [0]
    job._stable_troops = lambda: [sp.Troop(level, 100 + i, (132, 95 + 75 * (i - 2 * view[0])))
                                  for i, level in enumerate(levels) if 0 <= i - 2 * view[0] < 6]
    job._swipe = lambda a, b, why: view.__setitem__(0, min(1, view[0] + 1) if b[1] < a[1] else max(0, view[0] - 1))
    troop = job._pick(set())
    assert (troop and troop.level, view[0]) == (want, end)


def test_swallowed_tap_is_repeated():
    game = Game(eats=1)
    assert play(game).status == "SENT"


def test_user_stop():
    game = Game()
    assert play(game, should_stop=lambda: True).status == "STOPPED" and game.taps == 0


def test_quest_card_is_only_the_second_way():
    game, asked = Game(), []
    job = sp.SoldierPromotion(game, go_to_gate=lambda: True, sleep_fn=lambda s: None)
    job.open_card = lambda title: asked.append(title)
    with patch.object(sp, "find_gate", return_value=None):
        assert job.run().status == "FAILED"
    assert asked == [sp.CARD]


def test_two_failures_rest_until_the_next_game_day():
    now = [1000.0]
    ledger = sp.PromotionLedger(Store(), "a", clock=lambda: now[0])
    for due in (True, False):
        job = sp.SoldierPromotion(Game(), ledger, go_to_gate=lambda: True, sleep_fn=lambda s: None)
        job.open_card = lambda title: None
        with patch.object(sp, "find_gate", return_value=None):
            assert job.run().status == "FAILED" and ledger.is_due() is due
    now[0] += 24 * 3600
    assert ledger.is_due()


def test_unknown_end_time_looks_again():
    ledger = sp.PromotionLedger(Store(), "a")
    ledger.mark_busy(None)
    assert ledger.is_due()


# -- wiring ----------------------------------------------------------------
def test_runs_after_ruins_and_market_every_cycle(farm):  # noqa: F811
    farm.script.tasks[1].config = {**BOTH, "enable_soldier_promotion": True}
    farm.storage.save_script(farm.script)
    jobs = Jobs()
    fake = lambda *_a, **_k: SimpleNamespace(run=lambda: (jobs.ran.append("promote"),
                                                          sp.PromotionResult("NONE", False, "không có lính"))[1])
    with patch("soldier_promotion.SoldierPromotion", fake):
        cycle(farm, jobs)
        cycle(farm, jobs)
    assert jobs.ran == ["ruins", "market", "promote", "monster", "claim", "promote", "monster", "claim"]


@pytest.mark.parametrize("ready", [True, False])
def test_camera_goes_from_the_start_position_to_the_gate(ready):
    task = MagicMock()
    task.reset_to_main_zone.return_value = ready
    adapter = UnifiedTaskAdapter("quest_task", SimpleNamespace(check_cancelled=lambda: None))
    with patch("building_upgrade_task.BuildingUpgradeTask", return_value=task):
        assert adapter._go_to_gate() is ready
    steps = [(c.args[0].direction, c.args[0].distance) for c in task.navigator.execute_swipe_step.call_args_list]
    assert steps == ([("UP", 250), ("RIGHT", 80)] if ready else [])


def test_a_city_that_is_too_low_ends_after_one_tap(monkeypatch):
    """Phone 4, 27/12: "Duoc mo khi thanh pho dat cap Lv.x" was not read and the button was tapped five times."""
    low = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "promotion", "city_too_low.jpg"))
    assert sp.needs_higher_city(low) and not any(sp.needs_higher_city(frame(n)) for n in ("ring_p4", "idle_p4", "page_gun_p4"))
    game = Game()
    real_click, real_look, shown = game.click, game.capture_game_area, []

    def click(x, y):
        real_click(x, y)
        if game.page == "promote":
            game.page = "city"
            shown.append(1)

    game.click = click
    game.capture_game_area = lambda: low if shown else real_look()
    result = play(game)
    assert result.status == "NONE" and len(shown) == 1 and game.sent == []
