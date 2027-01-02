"""Faults of the farm run of 2027-01-01 02:00-07:43 (the guide after joining an alliance: test_alliance_guide.py)."""
import os
from itertools import repeat
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

import black_market as bm
import city_expansion_task as ce
import daily_job
import monster_task as mt
import ruins_exploration as re_
import tech_research as tr
import troop_check as tc
from aoz_desktop.runtime import engine as engine_module
from daily_job import CardOutcome, DailyJob
from screen_text import read_text
from tests.desktop.test_black_market import FakeGame as Market, ledger as market_ledger, no_bar, frame as market_frame, play as visit
from tests.desktop.test_city_expansion_task import SPEEDUP_STATES, play as expand
from tests.desktop.test_monster_fleet_gate import _run, _task
from tests.desktop.test_ruins_exploration import FakeGame as Ruins, play as explore
from tests.desktop.test_tech_research import Game as Lab, play as research  # noqa: F401

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "farm_0101")
R = mt.MonsterResult


def shot(name):
    return cv2.imread(os.path.join(FIX, f"{name}.png"))


# -- 1: the whole monster step is not repeated after its fights ---------------------------------------
@pytest.mark.parametrize("dispatched,runs", [(6, 1), (0, 2)])
def test_timeout_after_fights_is_not_a_reason_to_start_over(dispatched, runs, tmp_path):
    source = open(engine_module.__file__, encoding="utf-8").read()
    start = source.index("            terminal_non_retryable = {")
    block = source[start:source.index("            safety_codes =", start)]
    import textwrap
    scope = {"task_key": "monster_task",
             "res": SimpleNamespace(result_type="TIMEOUT", telemetry={"dispatched_fleets": dispatched})}
    exec(textwrap.dedent(block), scope)
    assert ("TIMEOUT" in scope["terminal_non_retryable"]) is (runs == 1)


# -- 3: the hall asks for a plot of land --------------------------------------------------------------
def plot_states(result, end):
    return {
        **SPEEDUP_STATES,
        "idle": ("city", [(30, 179, 12, "team_idle")], None),
        "team_idle": ("team_idle", [], "plan"),
        "plan": ("city", [(30, 505, 14, "rescue")], None),
        "rescue": ("rescue", [(203, 647, 30, "locked")], None),
        "locked": ("plot_locked", [(183, 447, 25, "hall")], None),
        "hall": ("city", [(199, 405, 25, "hall_menu")], None),
        "hall_menu": ("menu", [(199, 497, 15, "panel")], None),
        "panel": ("up_forward", [(350, 541, 20, "plot")], None),
        "plot": ("city", [(199, 404, 25, "clear")], None),
        "clear": ("dev_clear_panel", [(200, 800, 20, "stronger")], "plot"),
        "stronger": ("dev_clear_confirm", [(274, 463, 20, "battle"), (126, 463, 20, "clear")], None),
        "battle": ("dev_battle", [(374, 256, 10, "skip")], None),
        "skip": ("dev_skip_confirm", [(272, 460, 20, "result")], None),
        "result": (result, [(197, 584, 30, end), (200, 510, 25, end)], None),
    }


def test_expansion_takes_the_plot_the_hall_asks_for():
    game, task, _ = expand(plot_states("dev_clear_won", "busy_city"), "idle")
    assert "clear>stronger" in game.log and "stronger>battle" in game.log and "battle>skip" in game.log, game.log
    assert "clear>ESC>plot" not in game.log
    assert task.last_result().result_type == "OUT_OF_SPEEDUPS", (task.last_result(), game.log)


def test_lost_plot_ends_the_run_with_the_reason():
    states = plot_states("dev_clear_lost", "busy_city")
    game, task, result = expand(states, "idle")
    assert result == ce.CityExpansionResult.INSUFFICIENT_RESOURCES and "cần thêm lính" or "can them linh" in \
        task.last_result().summary, (task.last_result(), game.log)
    assert game.log.count("clear>stronger") == 1
    assert task.last_result().payload["needs_troops"] is True


def test_soldiers_are_recruited_after_a_lost_plot():
    """Longan, 2027-01-02: the hall waited for a plot, the army task for the hall."""
    from aoz_desktop.runtime.run_flow import RunFlow
    flow = RunFlow.__new__(RunFlow)
    flow._filler_now = None
    flow.profile_service = SimpleNamespace(storage=None)
    for needs_troops in (False, True):
        flow._note_task_run("a", "city_expansion_task", SimpleNamespace(
            result_type="INSUFFICIENT_RESOURCES", success=True, telemetry={"needs_troops": needs_troops}))
        assert flow._main_short["a"] is not needs_troops


def test_plot_opened_by_mistake_is_left_alone():
    """No building asked for it: the development task decides about plots."""
    states = {"clear": ("dev_clear_panel", [(200, 800, 20, "fight")], "busy_city"), **SPEEDUP_STATES}
    game, _, _ = expand(states, "clear")
    assert game.log[0] == "clear>ESC>busy_city"


def test_tech_workshop_is_not_attacked_even_when_asked_for():
    task = ce.CityExpansionTask(None, sleep_fn=lambda s: None)
    task._expect, task._hop = "MENU", ("hall", "")
    done = []
    task._tap, task._esc = (lambda *a: done.append("tap")), (lambda *a: done.append("esc"))
    img = cv2.imread(os.path.join(os.path.dirname(FIX), "city_expansion", "dev_workshop_clear.png"))
    task._on_clear_panel(img, read_text(img))
    assert done == ["esc"]


# -- 4, 5: ruins --------------------------------------------------------------------------------------
class Warned(Ruins):
    """The game warns that the enemy is stronger; only "Kiên quyết xuất phát" sends the army."""
    warnings = 0

    def picture(self):
        return shot("strength_warning") if self.page == "warning" else super().picture()

    def click(self, x, y):
        if self.page == "warning":
            assert abs(x - 200) < 60 and abs(y - 593) < 14, f"wrong tap {x},{y} on the warning"
            self.warnings += 1
            self.page = "map"
            self.send()
            return
        super().click(x, y)


def test_stronger_enemy_within_the_ratio_is_fought_anyway():
    game = Warned()
    game.after_send = "warning"
    result, _ = explore(game)
    assert result.done and game.warnings == len(game.sent) == result.marches > 0


def test_warning_button_only_on_the_warning():
    assert re_.find_go_anyway(read_text(shot("strength_warning"))) is not None
    for name in ("ruins_ring_lit", "card_done_market", "garage_a"):
        assert re_.find_go_anyway(read_text(shot(name))) is None


def test_ring_with_the_glowing_button_is_read():
    phone = SimpleNamespace(capture_game_area=lambda: shot("ruins_ring_lit"))
    job = re_.RuinsExploration(phone, sleep_fn=lambda s: None)
    img, text = job._look()
    assert job._page(img, text) == re_.Page.RING
    x, y = re_.find_ring(text)
    assert abs(x - 200) < 15 and abs(y + re_.LABEL_TO_EXPLORE - 255) < 15


# -- 5: cards that are done, garage of a small city ---------------------------------------------------
def test_finished_cards_are_recognised():
    assert daily_job.card_finished(shot("card_done_market")) and daily_job.card_finished(shot("card_done_research"))
    assert not daily_job.card_finished(market_frame("quest_card"))


def test_open_card_notes_that_today_is_done(tmp_path):
    phone = SimpleNamespace(capture_game_area=lambda: shot("card_done_market"))
    job = DailyJob(phone, sleep_fn=lambda s: None, screenshot_dir=str(tmp_path))
    assert job.open_card(bm.CARD_TITLE) == CardOutcome.NO_BUTTON and job.card_done
    assert not list(tmp_path.iterdir())


def test_market_done_today_without_a_port_is_no_failure(tmp_path, monkeypatch):
    book, game = market_ledger(), Market(card_button=False)
    look = game._screen
    game._screen = lambda: no_bar(market_frame("city_s10_zone04")) if game.page == "city" else look()
    monkeypatch.setattr(daily_job, "card_finished", lambda img: True)
    result = visit(game, book, tmp_path)
    assert result.done and "đã giao dịch" in result.summary
    assert not book.first_today() and not book.is_due()


def test_research_done_today_without_the_centre_is_no_failure(research, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tr.TechResearch, "card_done", True)
    monkeypatch.setattr(tr.TechResearch, "_enter", lambda self: False)
    game = Lab()
    assert research(game, card=CardOutcome.NO_BUTTON).status == "NONE"
    assert not game.ledger.is_due() and not game.ledger._load().get("fails")


@pytest.mark.parametrize("name,spot", [("garage_a", (208, 609)), ("garage_b", (188, 612)), ("garage_c", (227, 598))])
def test_garage_of_a_small_city(name, spot):
    found = tc.find_garage(shot(name))
    assert found and abs(found[0] - spot[0]) < 12 and abs(found[1] - spot[1]) < 12


def test_no_garage_in_view():
    assert tc.find_garage(shot("no_garage")) is None


# -- 6: level that is not open yet --------------------------------------------------------------------
def _locked_level(cap, answers):
    task = _task(fleet_count=1, max_dispatches=1)
    task.config.configured_level = 13
    tracker = MagicMock()
    tracker.count_active_fleets.return_value = 0
    task.fleet_tracker, task._level_cap = tracker, cap
    task._read_level_limit = lambda: cap
    levels = []
    answers = iter(answers)
    task.run_dispatch = lambda: (levels.append(task._level_to_attack()), next(answers))[1]
    return _run(task), levels


def test_no_monster_of_the_highest_open_level_means_one_level_lower():
    result, levels = _locked_level(10, [R.MONSTER_NOT_FOUND, R.MONSTER_NOT_FOUND, R.SUCCESS])
    assert levels == [10, 9, 8] and result.total_dispatches == 1


def test_lower_levels_are_bounded():
    result, levels = _locked_level(10, repeat(R.MONSTER_NOT_FOUND))
    assert levels == [10, 9, 8, 7] and result.terminal_reason == R.MONSTER_NOT_FOUND


def test_an_open_level_stays_the_level_the_user_chose():
    result, levels = _locked_level(None, repeat(R.MONSTER_NOT_FOUND))
    assert levels == [13] and result.terminal_reason == R.MONSTER_NOT_FOUND


def test_lock_line_that_only_reads_at_a_small_scale():
    """Guava, 2027-01-02: no way on was found although "Cap chu thanh dat Lv.13" stood on the plot."""
    img = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "city_expansion", "lock_label_s10.png"))
    x, y = ce.find_lock_label(img)
    assert 240 <= x <= 300 and 355 <= y <= 380


@pytest.mark.parametrize("cut_off, shots", [(1, 2), (2, 2)])
def test_a_picture_that_arrives_cut_off_is_taken_once_more(cut_off, shots):
    from phone_farm_adapter import PhoneFarmAdapter
    good = cv2.imencode(".png", np.full((40, 20, 3), 90, np.uint8))[1].tobytes()
    asked = []
    phone = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
    phone.serial = "test"
    phone._pick_capture_method = lambda: "png"
    phone._record_capture_cost = lambda *a: None
    phone._run_adb_cmd = lambda cmd, timeout: asked.append(cmd) or SimpleNamespace(
        returncode=0, stderr=b"", stdout=b"no picture" if len(asked) <= cut_off else good)
    if cut_off == 1:
        assert phone.capture_raw().shape == (40, 20, 3)
    else:
        with pytest.raises(RuntimeError):
            phone.capture_raw()
    assert len(asked) == shots
