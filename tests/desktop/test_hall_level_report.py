"""payload["hall_level"]: cap HIEN TAI cua Chu thanh cho dashboard, None khi khong doc chac."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_city_expansion_task import FakeGame, R, ce, play, press_target  # noqa: E402


def level_of(task):
    return task.last_result().payload["hall_level"]


def test_current_level_is_reported_while_the_next_one_is_being_built(monkeypatch):
    game, task, result = press_target(monkeypatch, 11)
    assert result == R.OUT_OF_SPEEDUPS and "panel>busy_city" in game.log and level_of(task) == 11
    game, task, result = press_target(monkeypatch)                       # 12 > 13 dang xay: van la 12
    assert result == R.TARGET_LEVEL_REACHED and level_of(task) == 12


def test_nothing_is_reported_when_the_level_was_not_read(monkeypatch):
    assert level_of(press_target(monkeypatch, None)[1]) is None
    assert level_of(play({"c": ("city", [], None)}, "c")[1]) is None


def test_a_level_from_before_the_hall_was_finished_is_not_reported(monkeypatch):
    game, task, result = press_target(
        monkeypatch, team=("team_free_hall", [(327, 366, 15, "team_idle")], "BAD"),
        team_idle=("team_idle", [], "end"), end=("city", [], None))
    assert task.last_result().payload["hall_upgraded"] == 1 and level_of(task) is None, game.log


def test_level_at_the_target_is_reported(monkeypatch):
    game, task, result = press_target(monkeypatch, 13)
    assert result == R.TARGET_LEVEL_REACHED and level_of(task) == 13


def test_unnoticed_end_of_the_hall_makes_the_level_unknown():
    task = ce.CityExpansionTask(FakeGame({"c": ("city", [], None)}, "c"), ce.CityExpansionConfig(), sleep_fn=lambda s: None)
    task._reset_flow()
    task._see_hall_level(9)
    assert task._known_hall_level(R.STUCK) == 9
    task._hall_building = True                                           # da bam nang, khong ro da xong chua
    assert task._known_hall_level(R.OUT_OF_SPEEDUPS) == 9 and task._known_hall_level(R.STUCK) is None
    task._hall_left_team()                                               # bam xay cong trinh khac: Chu thanh da xong
    task._hall_building = False
    assert task._known_hall_level(R.STUCK) is None
    task._see_hall_level(10)
    assert task._known_hall_level(R.STUCK) == 10
