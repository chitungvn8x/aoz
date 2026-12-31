"""Starter scripts: added once, valid, and never run until assigned."""
import json

import pytest

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import GAMEPLAY_TASK_KEYS
from aoz_desktop.runtime.engine import ExecutionEngine
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.default_scripts import (
    CONTINUOUS_SCRIPT_ID, DAILY_LIMITED_SCRIPT_ID, DEFAULT_SCRIPT_IDS, EARLY_SCRIPT_ID, NEW_ACCOUNT_SCRIPT_ID,
    SEEDED_SETTING_KEY, STEADY_SCRIPT_ID,
    seed_default_scripts,
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def path(tmp_path):
    return tmp_path / "storage.enc"


def open_services(path):
    storage = EncryptedLocalStorage(storage_path=path, machine_id="test")
    return ProfileService(storage), ScriptService(storage)


@pytest.fixture
def account_env(path):
    profiles, scripts = open_services(path)
    seed_default_scripts(scripts)
    p = profiles.create_profile(name="P", device_type="LDPLAYER", device_id="emulator-5554")
    a = profiles.add_farm_account(
        profile_id=p.id, account_name="A", username="a@test.local", password_plain="x")
    return profiles, scripts, p, a


def test_seeded_scripts_survive_restart_with_expected_content(path):
    _, scripts = open_services(path)
    assert seed_default_scripts(scripts) is True
    _, scripts = open_services(path)
    daily = scripts.get_script(DAILY_LIMITED_SCRIPT_ID)
    cont = scripts.get_script(CONTINUOUS_SCRIPT_ID)
    assert [t.task_key for t in daily.tasks] == [
        "commander_skill_task", "officer_recruit_task", "bio_exploration_task"]
    assert cont.schedule_mode == "GATHER"
    assert cont.tasks[0].task_key == "monster_task"
    assert cont.tasks[-1].task_key == "gather_task"
    keys = [t.task_key for t in daily.tasks + cont.tasks]
    assert len(keys) == len(set(keys))
    assert set(GAMEPLAY_TASK_KEYS) - set(keys) == {
        "building_upgrade_task", "city_expansion_task", "city_development_task", "revival_plan_task", "seven_day_plan_task"}
    # Two cycles outlast the 8h commander skill cooldown.
    assert 2 * daily.schedule_config["interval"] > 8 * 60
    assert daily.schedule_config["jitter"] == 0
    # Keys Script Studio reads; without them it shows (and saves) another schedule.
    assert daily.schedule_config["mode"] == "INTERVAL"
    assert daily.schedule_config["interval_minutes"] == daily.schedule_config["interval"]
    assert daily.schedule_config["jitter_minutes"] == 0
    assert cont.schedule_config["mode"] == "GATHER"


def test_edited_or_deleted_scripts_are_not_restored(path):
    _, scripts = open_services(path)
    seed_default_scripts(scripts)
    s = scripts.get_script(DAILY_LIMITED_SCRIPT_ID)
    s.name = "Renamed"
    scripts.update_script(s)
    scripts.delete_script(CONTINUOUS_SCRIPT_ID)
    _, scripts = open_services(path)
    assert seed_default_scripts(scripts) is False
    assert {x.id: x.name for x in scripts.list_scripts()} == {
        DAILY_LIMITED_SCRIPT_ID: "Renamed", NEW_ACCOUNT_SCRIPT_ID: "Mẫu 3 - Tài khoản mới",
        EARLY_SCRIPT_ID: "Mẫu đầu - Cấp 1 đến 12", STEADY_SCRIPT_ID: "Mẫu sau - Từ cấp 13"}


def test_storage_seeded_before_the_new_account_script_only_gets_the_newer_ones(path):
    _, scripts = open_services(path)
    seed_default_scripts(scripts)
    for sid in (CONTINUOUS_SCRIPT_ID, NEW_ACCOUNT_SCRIPT_ID, EARLY_SCRIPT_ID, STEADY_SCRIPT_ID):
        scripts.delete_script(sid)
    scripts.storage.save_raw_setting(SEEDED_SETTING_KEY, True)
    _, scripts = open_services(path)
    assert seed_default_scripts(scripts) is True and seed_default_scripts(scripts) is False
    assert {s.id for s in scripts.list_scripts()} == {
        DAILY_LIMITED_SCRIPT_ID, NEW_ACCOUNT_SCRIPT_ID, EARLY_SCRIPT_ID, STEADY_SCRIPT_ID}
    new = scripts.get_script(NEW_ACCOUNT_SCRIPT_ID)
    assert [t.task_key for t in new.tasks] == [
        "city_expansion_task", "seven_day_plan_task", "read_email_task", "quest_task",
        "city_development_task"]
    assert scripts.has_auto_schedule_task(new.tasks)


def test_existing_scripts_are_kept(path):
    _, scripts = open_services(path)
    mine = scripts.create_script(name="Mine")
    seed_default_scripts(scripts)
    assert {s.id for s in scripts.list_scripts()} == {mine.id} | DEFAULT_SCRIPT_IDS


def test_unassigned_starter_scripts_never_run_but_legacy_scripts_do(account_env):
    _, scripts, p, a = account_env
    mine = scripts.create_script(name="Mine")
    scripts.append_task_to_script(mine.id, "read_email_task")
    assert scripts.is_script_assigned_enabled(p.id, a.id, mine.id)
    for sid in DEFAULT_SCRIPT_IDS:
        assert not scripts.is_script_assigned_enabled(p.id, a.id, sid)


def test_start_profile_queues_nothing_from_unassigned_starters(account_env, monkeypatch):
    from aoz_desktop.runtime import engine as engine_module
    profiles, scripts, p, a = account_env
    monkeypatch.setattr(engine_module.ProfileRunner, "start", lambda self: None)
    scheduler = PriorityScheduler()
    engine = ExecutionEngine(profile_service=profiles, script_service=scripts, scheduler=scheduler)
    engine.start_profile(p.id, force_run=True)
    assert not any(scheduler.has_queued_item(p.id, a.id, sid) for sid in DEFAULT_SCRIPT_IDS)


def test_assignment_enables_a_starter_script(account_env):
    _, scripts, p, a = account_env
    scripts.set_account_script_toggle(a.id, DAILY_LIMITED_SCRIPT_ID, True)
    assert scripts.is_script_assigned_enabled(p.id, a.id, DAILY_LIMITED_SCRIPT_ID)
    scripts.set_profile_script_toggle(p.id, CONTINUOUS_SCRIPT_ID, True)
    assert scripts.is_script_assigned_enabled(p.id, a.id, CONTINUOUS_SCRIPT_ID)


def test_bridge_lists_starter_scripts(account_env):
    from aoz_desktop.bridge.aoz_bridge import ScriptBridge
    _, scripts, _, _ = account_env
    listed = {s["id"]: s for s in json.loads(ScriptBridge(scripts).getScripts())}
    assert listed[DAILY_LIMITED_SCRIPT_ID]["task_count"] == 3
    assert listed[CONTINUOUS_SCRIPT_ID]["task_count"] == 9
