"""Hai popup hoi vang (farm 2026-12-29) va viec xay cho doi xay dang ranh o cuoi kich ban."""
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import building_upgrade_task as bu  # noqa: E402
import city_development_task as cd  # noqa: E402
import city_expansion_task as ce  # noqa: E402
import side_upgrade as su  # noqa: E402
from screen_text import asks_for_gold, read_text  # noqa: E402
from tests.desktop.test_building_level_limits import make  # noqa: E402
from tests.desktop.test_city_task_lifecycle import (  # noqa: E402,F401
    DEVELOP, EXPAND, HOUR, clock, cycle, env, expanded, record, runner_for)

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
R, B, S = ce.CityExpansionResult, bu.BuildingUpgradeResult, ce.Screen
FREE, BUY = ("instant_free_1", "instant_free_2"), ("buy_with_gold_1", "buy_with_gold_2")
BUILD, STARTER = "building_upgrade_task", "seven_day_plan_task"


def picture(name):
    img = cv2.imread(os.path.join(FIX, *name.split("/")))
    assert img is not None, name
    return img


def popup(name):
    return picture(f"gold_popup/{name}.png")


def priced():
    """Cung popup do nhung nut ghi gia: thay chu Mien phi bang so 6 cua popup mua."""
    img = popup("instant_free_1").copy()
    img[508:536, 190:262] = img[512, 262]
    cv2.putText(img, "6", (205, 530), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 2)
    return img


# -- nhan ra -----------------------------------------------------------------
@pytest.mark.parametrize("name,screen", [(n, S.INSTANT) for n in FREE] + [(n, S.GOLD_BUY) for n in BUY])
def test_popups_are_recognised(name, screen):
    img = popup(name)
    assert ce.recognise(img)[1] == screen and asks_for_gold(read_text(img))
    taller = cv2.copyMakeBorder(img, 11, 11, 0, 0, cv2.BORDER_CONSTANT)            # man 844
    assert ce.recognise(taller)[1] == screen


def test_no_other_known_screen_is_taken_for_a_gold_popup():
    folder = os.path.join(FIX, "city_expansion")
    for name in sorted(os.listdir(folder)):
        if name.endswith((".png", ".jpg")):
            text = read_text(picture(f"city_expansion/{name}"))
            assert not asks_for_gold(text), name


# -- Khai pha / Xay dung khu moi -----------------------------------------------------
class Phone:
    def __init__(self, img):
        self.img, self.taps, self.escs = img, [], 0

    def capture(self):
        return self.img

    def click(self, x, y):
        self.taps.append((x, y))

    def android_keyevent(self, code):
        self.escs += 1


def on(img, cls=ce.CityExpansionTask):
    phone = Phone(img)
    config = ce.CityExpansionConfig() if cls is ce.CityExpansionTask else cd.CityDevelopmentConfig()
    task = cls(phone, config, sleep_fn=lambda s: None)
    task._reset_flow()
    task._started = time.time()
    text, screen = ce.recognise(img)
    return phone, task, lambda: task._handlers()[screen](img, text)


@pytest.mark.parametrize("name", FREE)
def test_free_button_is_pressed_but_not_for_ever(name):
    phone, task, handle = on(popup(name))
    task._before_free, task.stats["free_finishes"] = (0, 0, True, False), 1
    for _ in range(3):
        handle()
    assert len(phone.taps) == 3 and phone.escs == 0 and all(130 < x < 270 and 505 < y < 540 for x, y in phone.taps)
    handle()
    assert len(phone.taps) == 3 and phone.escs == 1
    assert task._finish.result == R.OUT_OF_SPEEDUPS and 300 < task._wake_at - time.time() < 400
    assert task.stats["free_finishes"] == 0 and task._hall_building          # chua xong: khong duoc tinh la da xong


def test_a_price_is_never_pressed():
    phone, task, handle = on(priced())
    handle()
    assert phone.taps == [] and phone.escs == 1 and task._finish.result == R.OUT_OF_SPEEDUPS


@pytest.mark.parametrize("cls", [ce.CityExpansionTask, cd.CityDevelopmentTask])
@pytest.mark.parametrize("name", BUY)
def test_buying_with_gold_is_refused_and_counts_as_a_shortage(name, cls):
    phone, task, handle = on(popup(name), cls)
    task._just_built = task._hall_building = task._goal_pressed = True
    handle()
    assert phone.taps == [] and phone.escs == 1 and task._finish.result == R.INSUFFICIENT_RESOURCES
    assert not (task._just_built or task._hall_building or task._goal_pressed)


# -- task Xay dung ------------------------------------------------------------------
@pytest.mark.parametrize("first,name", [(1, "buy_with_gold_1"), (2, "buy_with_gold_2"), (1, "instant_free_1")])
def test_building_task_never_touches_the_gold_button(monkeypatch, first, name):
    """first: popup hien ngay sau nut Nang cap (1) hoac sau khi da dung ruong (2)."""
    task = make("building_main_hall", picture("side_upgrade/hall_short_oil.png"), use_resources=True)
    popups, clicks = popup(name), []
    monkeypatch.setattr(task, "_match_landmark", lambda screen, key, **k: (.5, .72) if key in (
        "building_resource_more" if screen is not popups and len(clicks) == 0 else "",
        "building_upgrade_confirm", "building_resource_confirm") else None)

    def click(x, y):
        clicks.append((x, y))
        if len(clicks) == first:
            task.screen = popups
    task._click_norm = click
    assert task._handle_resource_guard() == B.INSUFFICIENT_RESOURCES
    assert len(clicks) == first and "vàng" in task._error
    task._result = B.INSUFFICIENT_RESOURCES
    task._start_time = time.time()
    task._finalize_run()
    seen = task.last_result().payload
    assert seen["main_need"] == {"food": 155910, "oil": 155910} and seen["main_short"] == ["oil"]


# -- viec cho doi xay dang ranh --------------------------------------------------------
def reason(env, history=(), script_id=None):
    runner, account = runner_for(env), env[4][0]
    script = env[2].get_script(script_id or cycle.__defaults__[1])
    return runner._filler_reason(env[3], account.id, script.id, script.tasks, list(history))


def lacking(result="INSUFFICIENT_RESOURCES", need={"oil": 1460}, short=("oil",)):
    return {"task_key": BUILD, "result_type": result, "telemetry": {"main_need": need, "main_short": list(short)}}


def test_shortage_of_the_scripts_own_upgrade_allows_filler_work(env):
    assert reason(env, [lacking()]) == {"need": {"oil": 1460}, "short": ["oil"], "filler_buildings": ["mines", "troops"]}
    both = reason(env, [lacking(), lacking("GOLD_CONFIRMATION_BLOCKED", {"oil": 900, "food": 5}, ("food",))])
    assert both == {"need": {"oil": 1460, "food": 5}, "short": ["oil", "food"], "filler_buildings": ["mines", "troops"]}
    assert reason(env, [lacking("QUEUE_BUSY")]) is None and reason(env) is None
    assert reason(env, [lacking(), lacking(need={}, short=())]) is None           # bang khong doc ro: khong duoc tieu gi


def test_finished_expansion_keeps_building_only_without_another_building_script(env, clock, monkeypatch):
    import aoz_desktop.runtime.engine as engine
    monkeypatch.setattr(engine, "time", clock)
    expanded(env, wake=clock.now + HOUR)
    assert reason(env) is None                                       # Chu thanh Lv.13 con dang xay
    clock.now += 2 * HOUR
    assert reason(env) == {"need": {}, "short": [], "filler_buildings": ["mines", "troops"]}
    other = env[2].create_script("Farm hang ngay")
    env[2].append_task_to_script(other.id, BUILD)
    assert reason(env) == {"need": {}, "short": [], "filler_buildings": ["mines", "troops"]}     # chua gan cho tai khoan nay
    env[1].set_profile_script_toggle(env[3].id, other.id, True, 1)
    assert reason(env) is None


def test_fruitless_search_is_not_repeated_until_its_time(env, clock, monkeypatch):
    import aoz_desktop.runtime.engine as engine
    monkeypatch.setattr(engine, "time", clock)
    expanded(env)
    memory = {"floors": {"building_farm": 8}, "skip": {"building_camp": clock.now + HOUR}}
    before = env[1].city_progress(env[4][0].id)
    assert record(env, EXPAND, side_only=True, side_wait_until=clock.now + HOUR, side_memory=memory, upgrades=0) == []
    now = env[1].city_progress(env[4][0].id)
    assert now == {**before, "side_wait_until": clock.now + HOUR, "side_memory": memory}
    assert reason(env) is None
    clock.now += 2 * HOUR
    assert reason(env)


def test_main_hall_upgrade_opens_the_waiting_kinds_again(env, clock):
    memory = {"floors": {"building_farm": 8}, "skip": {"building_farm": clock.now + HOUR}}
    record(env, EXPAND, "INSUFFICIENT_RESOURCES", side_memory=memory)
    assert env[1].city_progress(env[4][0].id)["side_memory"] == memory
    record(env, EXPAND, "OUT_OF_SPEEDUPS", side_memory=memory, hall_upgraded=1)
    assert env[1].city_progress(env[4][0].id)["side_memory"] == {"floors": {"building_farm": 8}, "skip": {}}


def test_filler_is_the_last_step_of_the_script(env, clock, monkeypatch):
    import aoz_desktop.runtime.engine as engine
    monkeypatch.setattr(engine, "time", clock)
    runner = runner_for(env)
    assert cycle(env, runner).count(EXPAND) == 1
    expanded(env)
    ran = cycle(env, runner)
    assert ran[-1] == EXPAND and ran.count(EXPAND) == 2 and runner._filler_now is None


@pytest.mark.parametrize("script", ["starter", "standing"])
def test_filler_runs_through_the_real_engine_although_the_expansion_is_over(env, monkeypatch, script):
    """Chay that qua engine + task_adapter + task Khai pha; chi buoc tim nha la gia."""
    from entry_recovery import EntryState
    account, asked, until = env[4][0], [], time.time() + 3000
    expanded(env)
    sid = cycle.__defaults__[1]
    if script == "standing":                 # kich ban khong co task Khai pha
        sid = env[2].create_script("Farm").id
        env[2].append_task_to_script(sid, BUILD)
    runner = runner_for(env)
    runner._device_adapter = Phone(picture("city_expansion/city.jpg"))
    runner._filler_now = {"need": {"oil": 9}, "short": ["oil"], "filler_buildings": ["mines", "troops"]}

    def job(*a, memory=None, **k):
        asked.append((a[4], a[5]))
        memory["floors"] = {"building_farm": 6}
        return su.SideResult("building_farm", 6, until)
    monkeypatch.setattr(su, "run_side_job", job)
    for name in ("build_team_is_idle", "build_team_is_free"):
        monkeypatch.setattr(ce, name, lambda img, icon: True)
    monkeypatch.setattr(ce.CityExpansionConfig, "settle_s", 0.0)
    with patch("entry_recovery.EntryRecovery") as recovery:
        rec = recovery.return_value
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.01)
        rec.is_modal_container_confirmed.return_value = (False, "")
        rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "OK")
        assert runner._execute_single_task_with_recovery(env[3], account.id, sid, 0, EXPAND)
    last, state = runner.task_history[-1], env[1].city_progress(account.id)
    assert asked == [({"oil": 9}, ["oil"])] and last["status"] == "SUCCESS" and last["task_name"] == "Việc xây thay thế"
    assert state["side_job_until"] == until and state["side_memory"]["floors"] == {"building_farm": 6}
    assert state["expansion_done"] and last["next_wake_at"] == until
    assert runner._device_adapter.taps == []


def test_lowest_levels_reach_the_next_building_run(env):
    env[1].note_copy_floors(env[4][0].id, {"building_farm": 9})
    env[1].note_copy_floors(env[4][0].id, {})
    assert env[1].city_progress(env[4][0].id)["copy_floors"] == {"building_farm": 9}
