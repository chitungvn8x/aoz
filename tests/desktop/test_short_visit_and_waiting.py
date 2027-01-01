"""2027-01-01: the gold button of the panel is not a gold prompt, a busy build team is no failure, short visits only build."""
import os
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from aoz_desktop.core import debug_frames
from aoz_desktop.runtime.run_conditions import RunLedger
from aoz_desktop.runtime.run_flow import RunFlow, waiting_note
from aoz_desktop.services.journal_text import SKIP
from tests.desktop import test_side_upgrade as side
from tests.desktop import test_tech_research as lab
from tests.desktop.test_building_level_limits import make
from tests.desktop.test_tech_research import play  # noqa: F401 - fixture
from tests.desktop.test_two_templates import EARLY, EXPAND, NEW_ACCOUNT_SCRIPT_ID, farm, wakes_at  # noqa: F401

B = side.B
UPGRADE = "building_upgrade_task"


# -- the gold button ------------------------------------------------------------------------------------------------
def dialog(middle, bottom="gold"):
    """An upgrade panel with its own gold button at the bottom and a dialog with the button *middle* over it."""
    img = np.full((822, 400, 3), 40, np.uint8)
    img[::3, ::3] = 55
    for name, x, y in ((bottom, 32, 775), (middle, 141, 584)):
        if name:
            button = cv2.imread(os.path.join(side.ROOT, "screenshots", "building_upgrade", f"building_resource_{name}.png"))
            img[y:y + button.shape[0], x:x + button.shape[1]] = button
    return img


def guard(monkeypatch, shown):
    task = make("building_main_hall", side.picture("side_upgrade/hall_short_oil.png"), use_resources=True)
    clicks, kept = [], []

    def click(x, y):
        clicks.append((round(x, 2), round(y, 2)))
        task.screen = shown if len(clicks) == 1 else side.picture("city_expansion/city.jpg")
    task._click_norm = click
    monkeypatch.setattr(debug_frames, "save_debug_frame", lambda img, profile, key, tag: kept.append((img is shown, tag)))
    return task, clicks, kept


def test_the_panels_own_gold_button_does_not_stop_the_chests(monkeypatch):
    task, clicks, kept = guard(monkeypatch, dialog("confirm"))
    assert task._match_landmark(dialog("confirm"), "building_resource_gold") is not None        # what fooled it
    assert task._handle_resource_guard() == B.SUCCESS
    assert len(clicks) == 2 and abs(clicks[1][0] - .5) < .03 and abs(clicks[1][1] - .73) < .03 and kept == []


def test_the_gold_button_of_the_dialog_is_refused_and_kept_as_a_picture(monkeypatch):
    task, clicks, kept = guard(monkeypatch, dialog("gold"))
    assert task._handle_resource_guard() == B.GOLD_CONFIRMATION_BLOCKED
    assert len(clicks) == 1 and kept == [(True, "refused_gold")]


def test_without_a_dialog_nothing_more_is_pressed(monkeypatch):
    task, clicks, kept = guard(monkeypatch, dialog(None))
    assert task._handle_resource_guard() == B.INSUFFICIENT_RESOURCES
    assert len(clicks) == 1 and kept == [(True, "dialog_not_known")]


# -- nothing can be built now: not a failure ----------------------------------------------------------------------------
def result(kind, success=False, summary="", wake=None):
    return SimpleNamespace(result_type=kind, success=success, summary=summary, next_wake_at=wake)


def test_which_results_only_wait():
    assert waiting_note(UPGRADE, result("QUEUE_BUSY", wake=time.time() + 3630)) == "Đội xây đang bận, còn khoảng 60 phút"
    for kind in ("QUEUE_BUSY", "INSUFFICIENT_RESOURCES", "GOLD_CONFIRMATION_BLOCKED"):
        assert waiting_note(UPGRADE, result(kind)) == SKIP[kind]
        assert not waiting_note("army_task", result(kind)) and not waiting_note(UPGRADE, result(kind, success=True))
    assert not waiting_note(UPGRADE, result("QUEUE_BUSY", summary="Construction queue state is ambiguous"))
    assert not waiting_note(UPGRADE, result("NOT_FOUND"))


@pytest.mark.parametrize("kind,status,errors", [("QUEUE_BUSY", "WAITING", 0), ("NOT_FOUND", "FAILED", 1)])
def test_a_busy_team_does_not_spoil_the_script(farm, kind, status, errors):  # noqa: F811
    from aoz_desktop.services.default_scripts import STEADY_SCRIPT_ID
    from aoz_desktop.bridge.aoz_bridge import skipped_steps
    farm.assign(STEADY_SCRIPT_ID)
    farm.level(16)
    farm.results[UPGRADE] = {"success": False, "status": "FAILED", "result_type": kind, "summary": f"BuildingUpgrade result={kind}"}
    farm.run(STEADY_SCRIPT_ID)
    item = next(t for t in farm.runner.task_history if t["task_key"] == UPGRADE)
    assert item["status"] == status and len(farm.runner._script_errors) == errors
    assert farm.ran[-1] == "gather_task"
    assert int(RunLedger(farm.storage, farm.a.id).record(UPGRADE).get("fails") or 0) == errors
    shown = [s["reason"] for s in skipped_steps(farm.runner).get(farm.a.id, []) if s["task_key"] == UPGRADE]
    assert shown == ([] if errors else [SKIP["QUEUE_BUSY"]])


# -- short visits ---------------------------------------------------------------------------------------------------------
def test_between_two_full_visits_only_building_and_gathering(farm):  # noqa: F811
    farm.assign(EARLY)
    farm.level(9)
    farm.runner.FULL_VISIT_S = RunFlow.FULL_VISIT_S
    farm.results[EXPAND] = wakes_at(40, result_type="OUT_OF_SPEEDUPS")
    farm.run(EARLY)
    assert "monster_task" in farm.ran and farm.configs[EXPAND]["side_quick"] is False
    farm.wake(EARLY, building=-1)
    assert farm.run(EARLY) is True and farm.ran == [EXPAND, "gather_task"]
    assert farm.configs[EXPAND]["side_quick"] is True and farm.why["quest_task"].startswith("Lượt ghé ngắn")
    assert farm.due(EARLY) == 40

    farm.run(EARLY, priority=-1)                                    # "run now" is always the whole script
    assert "quest_task" in farm.ran
    ledger = RunLedger(farm.storage, farm.a.id)
    ledger._save(f"full_visit:{EARLY}", {"last_ok": time.time() - 4 * 3600 - 5})
    farm.run(EARLY)
    assert "quest_task" in farm.ran and farm.configs[EXPAND]["side_quick"] is False


def test_other_scripts_have_no_short_visits(farm):  # noqa: F811
    farm.assign(NEW_ACCOUNT_SCRIPT_ID)
    farm.level(9)
    farm.runner.FULL_VISIT_S = RunFlow.FULL_VISIT_S
    for _ in range(2):
        farm.run(NEW_ACCOUNT_SCRIPT_ID)
        assert "quest_task" in farm.ran


def test_a_visit_that_was_stopped_does_not_count_as_full(farm):  # noqa: F811
    farm.assign(EARLY)
    farm.level(9)

    def stop():
        farm.runner._stop_event.set()
        return {}
    farm.results["read_email_task"] = stop
    farm.run(EARLY)
    assert farm.runner._full_visit_at(farm.a.id, EARLY) == 0


def test_quick_filler_takes_the_first_building_that_fits(monkeypatch):
    copies, memory = {"building_farm": [8, 6, 7]}, {}
    game = side.Fake(monkeypatch, copies)
    got = game.go(quick=True, memory=memory)
    assert game.pressed == [("building_farm", 8)] and len(game.runs) == 1 and got.level == 8 and not memory["floors"]
    dear = side.Fake(monkeypatch, copies, costs={("building_farm", 8): side.rows(oil=(192170, 150000))})
    dear.go(quick=True)
    assert dear.pressed == [("building_farm", 6)]                  # the rules themselves stay


# -- research and pictures ---------------------------------------------------------------------------------------------------
def test_research_without_a_speedup_button_is_left_after_a_few_looks(play):  # noqa: F811
    img = lab.note10("busy")
    img[455:495, 225:375] = 45                                     # the blue button is not there

    class Game(lab.Game):
        looks = 0

        def capture_game_area(self):
            if self.page != "busy":
                return super().capture_game_area()
            self.looks += 1
            return img.copy()
    game = Game(running=True, helped=True)
    res = play(game, {"research_use_speedups": True})
    assert res.status == "BUSY" and game.page == "city" and 0 < game.looks <= 10      # it was 60


def test_old_job_pictures_are_deleted_and_nothing_else(tmp_path):
    old, now = time.time() - 8 * 86400, time.time()
    names = {"20261220_101010_no_building.png": old, "dependency_hop2_1798569694454.png": old, "20270101_101010_x.png": now,
             "aoz_debug.log": old, "mine.png": old}
    for name, at in names.items():
        (tmp_path / name).write_bytes(b"x")
        os.utime(tmp_path / name, (at, at))
    (tmp_path / "20261220_101010_folder.png").mkdir()
    assert debug_frames.prune_job_pictures(str(tmp_path)) == 2
    assert {p.name for p in tmp_path.iterdir()} == {"20270101_101010_x.png", "aoz_debug.log", "mine.png", "20261220_101010_folder.png"}
    assert debug_frames.prune_job_pictures(str(tmp_path)) == 0      # not again for six hours


# -- alliance gifts wait for the expansion ---------------------------------------------------------------------------------
@pytest.mark.parametrize("script_id,progress,runs", [
    (EARLY, {}, False), (EARLY, {"expansion_done": True}, False), (EARLY, {"expansion_done": True, "last_plot": True}, True),
    ("default_steady", {}, True)])
def test_alliance_gifts_wait_until_the_city_is_expanded(farm, script_id, progress, runs):  # noqa: F811
    farm.assign(script_id)
    farm.level(9 if script_id == EARLY else 16)
    account = farm.storage.get_account(farm.a.id)
    account.city_progress = progress
    farm.storage.save_account(account)
    farm.scripts.set_account_task_override(farm.a.id, script_id, "quest_task", config_override={"enable_alliance_gifts": True})
    farm.run(script_id)
    config = farm.configs["quest_task"]
    assert bool(config["enable_alliance_gifts"]) is runs and ("_alliance_ledger" in config) is runs
