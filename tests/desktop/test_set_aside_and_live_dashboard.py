"""Phone 2, 2026-12-30: 'Longan' stood in the unfinished opening and blocked the whole phone; the dashboard showed
the wrong account and a clock at 00:00:00 while the bot logged in or played an opening."""
import os
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import account_creation_task as ac  # noqa: E402
import city_expansion_task as ce  # noqa: E402
import switch_account_task  # noqa: E402
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data  # noqa: E402
from aoz_desktop.runtime.engine import ProfileRunner  # noqa: E402
from aoz_desktop.runtime.scheduler import PriorityScheduler  # noqa: E402
from tests.desktop.test_game_closed_and_switch_retry import farm, orchestration_environment  # noqa: E402,F401
from tests.desktop.test_unplayed_account import frame, opening, ran_before  # noqa: E402,F401
from tests.desktop.test_wall_ui import run_js  # noqa: E402


# -- 1. the unfinished city of the opening ------------------------------------------------------
@pytest.mark.parametrize("name", [
    "account_creation/tutorial_city_note10.png", "account_creation/titan_locked.png", "account_creation/titan_plot2.png",
    "account_creation/titan_plan.png", "account_creation/titan_done.png", "city_expansion/beacon_faint.png"])
def test_a_city_without_the_bottom_menu_is_still_the_opening(name):
    assert ac.is_opening(frame(name))


@pytest.mark.parametrize("name", [
    "city_expansion/rescue.jpg", "city_expansion/covered_plan.jpg", "city_expansion/covered_menu.jpg",
    "city_expansion/covered_plot.jpg", "dependency_ring/ring_gone.png", "dependency_ring/ring_on_gate.jpg",
    "officers/city_note10.jpg", "seven_day/city.jpg", "troop_check/city_s10.png"])
def test_a_played_city_is_not(name):
    assert not ac.is_opening(frame(name))


# -- 2. never play the opening of another character ----------------------------------------------
def played(farm, account, value=True):  # noqa: F811
    storage = farm.runner.profile_service.storage
    saved = storage.get_account(account.id)
    saved.resource_snapshot = {"food": 1} if value else None
    storage.save_account(saved)


def test_opening_is_not_played_when_the_login_was_never_sent(farm, opening):  # noqa: F811
    ran_before(farm, False)
    real, first = farm.runner._switch_to_account_if_needed, [True]

    def switch(profile, account_id):
        ok = real(profile, account_id)
        farm.runner._login_not_sent = not ok and first.pop(0)
        return ok

    farm.runner._switch_to_account_if_needed = switch
    farm.runner._screen_owner = farm.two.id
    farm.answers[:] = [False, True]
    opening.shown[:] = [True, True]
    assert farm.run() is True
    assert opening.played == [] and farm.logins == [farm.one.id] * 2
    assert farm.runner._startup_orchestrator.restart_game.call_count == 1


def test_opening_on_screen_belongs_to_the_account_logged_in_last(farm, opening):  # noqa: F811
    ran_before(farm, False)
    farm.runner._screen_owner = farm.two.id
    opening.shown[:] = [True]
    assert farm.run() is True
    assert opening.played == [] and farm.logins == [farm.one.id]


def test_after_an_app_start_the_owner_must_be_the_only_unplayed_account(farm):  # noqa: F811
    ran_before(farm, False)
    played(farm, farm.two, False)
    assert not farm.runner._opening_is_of(farm.one.id)
    played(farm, farm.two)
    assert farm.runner._opening_is_of(farm.one.id)


def test_a_paused_opening_goes_on_only_in_its_own_character(farm, monkeypatch):  # noqa: F811
    runner, made = farm.runner, []
    farm.one.creation_state = "OPENING"
    runner.profile_service.storage.save_account(farm.one)
    monkeypatch.setattr(ac, "opening_on_screen", lambda *a, **k: True)
    runner._create_account = lambda *a, **k: made.append(1) or True
    runner._screen_owner = farm.two.id
    assert runner._run_account_creation_if_needed(farm.profile, farm.one.id, farm.script.id, 0) is True
    assert runner._startup_orchestrator.restart_game.call_count == 1
    runner._screen_owner = farm.one.id
    runner._run_account_creation_if_needed(farm.profile, farm.one.id, farm.script.id, 0)
    assert runner._startup_orchestrator.restart_game.call_count == 1 and made == [1, 1]


def test_login_step_reports_that_it_landed_in_the_opening(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(switch_account_task.time, "time", lambda: clock[0])
    monkeypatch.setattr(ac, "opening_on_screen", lambda *a, **k: True)
    task = switch_account_task.SwitchAccountTask.__new__(switch_account_task.SwitchAccountTask)
    task.adapter, task.entry_recovery, task.config = MagicMock(), None, MagicMock(poll_interval_s=1.0)
    task._cancel_requested = task._stop_requested = False
    task._sleep = lambda s=0: clock.__setitem__(0, clock[0] + max(s, 1))
    task._capture_screen = lambda *a, **k: None
    assert task.landed_in_opening is False
    task._verify_logged_in_state(timeout_s=120)
    assert task.landed_in_opening is True


# -- 3. the panel after "Miễn phí" -----------------------------------------------------------------
@pytest.fixture
def panel(monkeypatch):
    """panel(views): what the upgrade panel shows at each look."""
    def make(*views):
        left = [ce.UpgradeView(None, *v) for v in views]
        task = ce.CityExpansionTask(MagicMock())
        task._reset_flow()
        monkeypatch.setattr(ce, "read_upgrade", lambda _img: left.pop(0))
        for name in ("_wait", "_esc", "_tap", "_note_need", "_hall_left_team"):
            monkeypatch.setattr(task, name, MagicMock())
        monkeypatch.setattr(task, "_check_opened", lambda _img: True)
        text = SimpleNamespace(find=lambda *a, **k: None)
        return task, lambda: task._on_upgrade(None, text)
    return make


FREE, LOCKED = ((109, 832), None), (None, None)


def test_a_closing_panel_after_the_free_button_is_not_a_missing_resource(panel):
    task, look = panel(FREE, LOCKED, LOCKED)
    look(), look(), look()
    assert task._finish is None and not task._esc.called and task._tap.call_count == 1


def test_a_panel_that_stays_locked_after_the_free_button_ends_as_before(panel):
    task, look = panel(FREE, *[LOCKED] * 5)
    for _ in range(6):
        look()
    assert task._finish.result == ce.CityExpansionResult.INSUFFICIENT_RESOURCES


def test_a_locked_panel_without_the_free_button_ends_at_once(panel):
    task, look = panel(LOCKED)
    look()
    assert task._finish.result == ce.CityExpansionResult.INSUFFICIENT_RESOURCES


# -- 4. one bad account does not stop the phone ------------------------------------------------------
def fail_rounds(farm, account, rounds=3):  # noqa: F811
    for _ in range(rounds):
        farm.run(account=account)
        if account.id in farm.runner._switch_retry and account.id not in farm.runner._set_aside:
            farm.runner._switch_retry[account.id]["at"] = 0


@pytest.fixture
def pair(farm, monkeypatch):  # noqa: F811
    """Both accounts are in the queue; told: what the user was told."""
    farm.told = []
    monkeypatch.setattr(farm.runner, "_tell_user", lambda title, text: farm.told.append((title, text)))
    farm.env["scheduler"].schedule_script(farm.profile.id, farm.two.id, farm.script.id, 0, time.time() + 600)
    return farm


def test_a_bad_account_is_left_out_and_the_others_go_on(pair):
    pair.answers[:] = [False] * 4
    before = time.time()
    fail_rounds(pair, pair.one)
    assert pair.status() != "BLOCKED" and len(pair.logins) == 4
    assert len(pair.told) == 1 and pair.one.account_name in pair.told[0][0]
    assert 3 * 3600 - 5 < pair.due()[(pair.one.id, pair.script.id)] - before < 3 * 3600 + 60
    assert pair.run(account=pair.two) is True


def test_the_next_try_is_one_login_and_does_not_alert_again(pair):
    pair.answers[:] = [False] * 5
    fail_rounds(pair, pair.one)
    assert pair.run(account=pair.two) is not None
    pair.runner._switch_retry[pair.one.id]["at"] = 0
    pair.logins.clear()
    pair.answers[:] = [False]
    pair.env["scheduler"].schedule_script(pair.profile.id, pair.two.id, pair.script.id, 0, time.time() + 600)
    pair.run()
    assert pair.logins == [pair.one.id] and len(pair.told) == 1 and pair.status() != "BLOCKED"


def test_a_good_login_ends_the_pause(pair):
    pair.answers[:] = [False] * 4
    fail_rounds(pair, pair.one)
    pair.runner._switch_retry[pair.one.id]["at"] = 0
    pair.answers.clear()
    assert pair.run() is True
    assert pair.runner._set_aside == {} and pair.runner._failed_in_row == set()


def test_when_no_account_can_be_used_the_phone_is_blocked(pair):
    pair.answers[:] = [False] * 9
    fail_rounds(pair, pair.one)
    fail_rounds(pair, pair.two)
    assert pair.status() == "BLOCKED"


def test_a_problem_of_the_phone_itself_still_blocks(pair):
    pair.runner._game_problem = "Game không mở được."
    assert pair.runner._put_aside(pair.profile, pair.one.id, pair.script.id, 0, "x") is False


# -- 5. what the dashboard says -------------------------------------------------------------------------
def row(farm):  # noqa: F811
    engine = SimpleNamespace(scheduler=farm.env["scheduler"], _runners={farm.profile.id: farm.runner},
                             _stopping_profiles=set(), is_armed=lambda _p: True)
    data = build_dashboard_data(farm.runner.profile_service, farm.runner.script_service, engine)
    return next(r for r in data["rows"] if r["id"] == farm.profile.id)


def test_logging_in_counts_as_running_that_account(farm):  # noqa: F811
    scheduler, now = farm.env["scheduler"], time.time()
    farm.runner._current_account_id = farm.one.id          # the last account; the next one is overdue
    farm.runner._task_status, farm.runner._current_task_name = "FAILED", "Cũ"
    scheduler.schedule_script(farm.profile.id, farm.one.id, farm.script.id, 0, now - 900)
    farm.runner._begin_run(farm.two.id, farm.script.id)
    shown = row(farm)
    assert (shown["bot_status"], shown["running_account_id"]) == ("RUNNING", farm.two.id)
    assert shown["next_account_id"] == farm.one.id
    assert abs(shown["start"] / 1000 - now) < 5
    assert shown["current_script_name"] == farm.script.name and shown["current_task_name"] == "Đang vào tài khoản"
    farm.runner._end_run()
    assert row(farm)["bot_status"] != "RUNNING"


def test_the_runner_reports_the_whole_turn(farm):  # noqa: F811
    seen, runner = [], farm.runner
    runner._emit = lambda name, *args: seen.append((name, runner._run_account_id))
    runner._begin_run(farm.one.id, farm.script.id)
    runner._end_run()
    assert seen == [("activity_changed", farm.one.id), ("activity_changed", None)]


def test_run_order_is_the_order_the_scheduler_uses():
    scheduler, now = PriorityScheduler(), time.time()
    for account, script, priority, due in (("a", "s2", 1, now - 50), ("a", "s1", 0, now - 10), ("b", "s1", 0, now - 90),
                                           ("c", "s1", 0, now + 60), ("d", "s1", 0, now + 30), ("e", "s1", -1, now - 1)):
        scheduler.schedule_script("p", account, script, priority, due, "MANUAL" if priority < 0 else "USER")
    scheduler._active_accounts["p"] = "a"
    wanted = [(i.account_id, i.script_id) for i in scheduler.run_order(scheduler.queued_items("p"), now)]
    got = []
    while (item := scheduler.pop_due_script("p", now)):
        got.append((item.account_id, item.script_id))
        if item.account_id == "e":
            scheduler._active_accounts["p"] = "a"
    assert wanted == got + [("d", "s1"), ("c", "s1")]


ACCOUNTS = ("accounts:[{id:'1',name:'Lime',turn:null},{id:'2',name:'Pear',next_run_at:1,turn:1},"
            "{id:'3',name:'Plum',next_run_at:1,turn:2},{id:'4',name:'Fig',aside:{at:Date.now()/1000+3600}}]")


def test_cards_name_the_running_and_the_next_account():
    notes, cards, clock, other = run_js(f"""
      const p={{...rows[0],state:'running',start:Date.now()-65000,running_account_id:'1',next_account_id:'2',next:1000,
        last_known_account_id:'4',{ACCOUNTS}}};
      app.runStartTimestamps={{a:Date.now()-9e6}};
      say([p.accounts.map(a=>app.accountNote(p,a)),[app.laneHtml(p),app.getCompactCardHtml(p)],app.clockOf(p),
        (app.viewedAccounts.a={{id:'3',key:app._viewKey(p)}},[app.laneHtml(p),app.getCompactCardHtml(p)])])""")
    assert notes[:3] == ["Đang chạy", "Tiếp theo", "Chờ lượt thứ 2"] and notes[3].startswith("Đang lỗi")
    assert all("Tiếp theo: <b>Pear</b> ngay sau lượt này" in c for c in cards)
    assert not any("Đang chạy: <b>" in c for c in cards)
    assert all("Đang chạy: <b>Lime</b>" in c for c in other)          # the user looks at another account
    assert clock[1][:2] == ["00", "01"]                  # not the old click


def test_an_overdue_turn_has_no_clock_at_zero():
    clock, pill = run_js(f"""
      const p={{...rows[0],next:1000,next_account_id:'2',{ACCOUNTS}}};
      say([app.clockOf(p),app.statusClock(p)])""")
    assert clock[1] is None and clock[2] == "Pear đang đến lượt" and pill == "đang đến lượt"
