"""Bang Doi ngu xay dung co nut xanh "Mien phi": phai bam no, khong ESC roi bam Nang cap mai (farm 28/12: 55 phut, 726 lan)."""
import os
import sys
import time

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_city_expansion_task import LAST_PLOT, SPEEDUP_STATES, FakeGame, R, S, ce, covered_states, frame, play, press_target  # noqa: E402
from screen_text import read_text  # noqa: E402

FREE = ("team_free", "team_free_hall")


def note10(img):
    """Khung Note10+ (861 = vien 39 + 822): bang o giua man hinh thap hon 8 px."""
    game = cv2.copyMakeBorder(img[39:], 8, 9, 0, 0, cv2.BORDER_REPLICATE)
    return np.vstack([np.zeros((39, 400, 3), np.uint8), game])


@pytest.mark.parametrize("phone", [lambda i: i, note10], ids=["s10", "note10"])
def test_free_button_is_found_on_real_frames_only(phone):
    for name in FREE:
        img = phone(frame(name))
        text, screen = ce.recognise(img)
        x, y = ce.find_team_free(img, text)
        assert screen == S.BUILD_TEAM and abs(x - 327) < 8 and abs(y - (366 if img.shape[0] == 844 else 374)) < 6, name
    for name in ("team_busy", "team_idle"):
        img = phone(frame(name))
        assert ce.find_team_free(img, read_text(img)) is None, name


def test_a_button_of_another_colour_or_with_a_price_is_never_free():
    img = frame("team_free")
    gold = img.copy()
    gold[350:382, 288:366] = frame("team_free")[350:382, 288:366][..., ::-1]             # xanh duong -> cam
    assert ce.find_team_free(gold, read_text(img)) is None
    priced = img.copy()
    cv2.putText(priced, "15", (291, 372), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 1, cv2.LINE_AA)
    assert ce.find_team_free(priced, read_text(img)) is None


def test_free_button_met_at_the_start_finishes_the_building():
    game, task, result = play({
        "c": ("city", [(30, 179, 12, "t")], None), "t": ("team_free", [(327, 366, 15, "ti")], "BAD"),
        "ti": ("team_idle", [], "c2"), "c2": ("city", [], None)}, "c")
    assert game.log[:3] == ["c>t", "t>ti", "ti>ESC>c2"] and task.stats["free_finishes"] == 1, game.log


def test_free_button_that_only_opens_the_speedup_panel_counts_once():
    game, task, result = play({
        "c": ("city", [(30, 179, 12, "t")], None), "t": ("team_free", [(327, 366, 15, "f")], "BAD"),
        "f": ("speed_free", [(326, 377, 15, "ti")], None), "ti": ("team_idle", [], "c2"), "c2": ("city", [], None)}, "c")
    assert game.log[:4] == ["c>t", "t>f", "f>ti", "ti>ESC>c2"] and task.stats["free_finishes"] == 1, game.log


def test_upgrade_refused_by_a_busy_team_frees_the_team_then_upgrades():
    states = {**SPEEDUP_STATES, **covered_states("panel"),
              "panel": ("up_paid", [(301, 807, 25, "popup")], None), "popup": ("team_free", [(327, 366, 15, "popup2")], "panel"),
              "popup2": ("team_idle", [], "panel2"), "panel2": ("up_paid", [(301, 807, 25, "busy_city")], None)}
    game, task, result = play(states, "c")
    assert result == R.OUT_OF_SPEEDUPS and game.log.count("panel>popup") == 1, game.log
    assert "popup>popup2" in game.log and "panel2>busy_city" in game.log
    assert task.stats["upgrades"] == 1 and task.stats["free_finishes"] == 1


def test_refused_upgrade_without_a_readable_button_does_not_go_on_for_an_hour():
    states = {**covered_states("panel"), "panel": ("up_paid", [(301, 807, 25, "popup")], "end"),
              "popup": ("team_idle", [], "panel"), "end": ("city", [], None)}
    game, task, result = play(states, "c")
    assert result == R.OUT_OF_SPEEDUPS and game.log.count("panel>popup") == 3, game.log
    done = task.last_result()
    assert task.stats["upgrades"] == 0 and done.success and done.next_wake_at > time.time() + 500


def test_free_button_that_never_reacts_is_reported():
    states = {"c": ("city", [(30, 179, 12, "t")], None), "t": ("team_free", [(327, 366, 15, "t")], "c")}
    game, task, result = play(states, "c")
    assert result == R.STUCK and game.log.count("t>t") == 4 and task.stats["free_finishes"] == 0, game.log


def test_hall_finished_from_the_team_panel_counts_for_the_target(monkeypatch):
    monkeypatch.setattr(ce.CityExpansionTask, "_peek_hall_level", lambda self: 13)
    game, task, result = press_target(
        monkeypatch, team=("team_free_hall", [(327, 366, 15, "team_idle")], "BAD"),
        team_idle=("team_idle", [], "end"), **LAST_PLOT)
    assert task.stats["battles_skipped"] == 1, "the plot that this level opens is taken in the same run"
    assert result == R.TARGET_LEVEL_REACHED and task.last_result().payload["hall_upgraded"] == 1, game.log


def test_filler_job_is_freed_near_its_end_but_never_sped_up():
    for left, seen in ((1200, False), (200, True)):
        task = ce.CityExpansionTask(FakeGame({"c": ("city", [(30, 179, 12, "t")], None), "t": ("team_busy", [], "c")}, "c"),
                                    ce.CityExpansionConfig(side_job_until=time.time() + left), sleep_fn=lambda s: None)
        img = frame("city")
        task._on_city(img, ce.recognise(img)[0])
        assert (task._expect == "TEAM") is seen
        if seen:
            img = frame("team_busy")
            task._on_team(img, ce.recognise(img)[0])
            assert task._raw_adapter.log == ["c>t", "t>ESC>c"] and task._side_busy
