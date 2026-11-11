"""P0 regressions for Phone 06 Auto Schedule precedence and building ETA."""

from pathlib import Path
from unittest.mock import patch

import pytest

from aoz_desktop.core.models import (
    FarmAccount,
    Profile,
    ProfileScriptOverride,
    SavedScript,
    ScriptTaskItem,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.script_service import ScriptService, normalize_schedule


NOW = 1_800_000_000.0
PHONE06 = "R58M3717TZZ"
PROFILE06 = "profile_farm_phone_06"
ACCOUNT06 = "8ae29c8a-0ae4-429e-b2a2-3a50f9f4ba8a"
SCRIPT = "script_test_script"
KEY = (PROFILE06, ACCOUNT06, SCRIPT)


@pytest.fixture()
def phone06(tmp_path):
    path = tmp_path / "phone06_schedule.enc"
    storage = EncryptedLocalStorage(str(path), machine_id="phone06-p0-regression")
    storage.save_profile(Profile(
        id=PROFILE06,
        name="Farm_Phone_06",
        device_type="PHONE",
        device_id=PHONE06,
        resolution="1080x2400",
        dpi=420,
    ))
    storage.save_account(FarmAccount(
        id=ACCOUNT06,
        profile_id=PROFILE06,
        account_name="Aphrodite",
        username="phone06",
        encrypted_password="test-only",
    ))
    storage.save_script(SavedScript(
        id=SCRIPT,
        name="Phone 06 Building",
        schedule_mode="USER",
        schedule_config={"interval": 30, "jitter": 5, "ui_mode": "INTERVAL"},
        tasks=[ScriptTaskItem(task_key="building_upgrade_task", enabled=True)],
    ))
    storage.save_profile_override(ProfileScriptOverride(
        profile_id=PROFILE06,
        script_id=SCRIPT,
        schedule_mode="GATHER",
        schedule_config={"ui_mode": "GATHER", "fallback_wait": 60},
    ))
    return storage, ScriptService(storage), path


def test_case_a_exact_phone06_building_eta_wins_over_30_minutes(phone06):
    _, service, _ = phone06
    effective = service.resolve_effective_schedule(*KEY)
    assert effective["schedule_mode"] == "GATHER"
    assert effective["source"] == "PROFILE"

    due = NOW + 19_800
    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        scheduler.record_building_wake(*KEY, 0, due)
        decision = scheduler.requeue_after_completion(
            *KEY,
            schedule_mode=effective["schedule_mode"],
            schedule_config=effective["schedule_config"],
        )

    assert decision["selected_trigger_source"] == "BUILDING_UPGRADE"
    assert decision["next_run_at"] == due
    assert decision["remaining_seconds"] == pytest.approx(19_800)
    assert decision["next_run_at"] != NOW + 1_800


def test_case_b_account_without_override_inherits_profile_auto(phone06):
    storage, service, _ = phone06
    assert storage.get_override(ACCOUNT06, SCRIPT) is None
    result = service.resolve_effective_schedule(*KEY)
    assert result["schedule_mode"] == "GATHER"
    assert result["effective_mode_source"] == "PROFILE"
    assert result["account_mode"] is None


def test_case_c_building_script_allows_and_persists_account_auto(phone06):
    storage, service, _ = phone06
    script = storage.get_script(SCRIPT)
    assert service.has_auto_schedule_task(script.tasks)
    service.set_account_schedule_override(ACCOUNT06, SCRIPT, "AUTO", {"fallback_wait": 75})
    persisted = storage.get_override(ACCOUNT06, SCRIPT)
    result = service.resolve_effective_schedule(*KEY)
    assert persisted.schedule_mode == "GATHER"
    assert result["schedule_mode"] == "GATHER"
    assert result["source"] == "ACCOUNT"

    root = Path(__file__).resolve().parents[2]
    assert "building_upgrade_task" in (root / "aoz_desktop/web/scripts/schedule_editor.js").read_text(encoding="utf-8")
    assert "building_upgrade_task" in (root / "aoz_desktop/ui/dialogs/account_override_dialog.py").read_text(encoding="utf-8")


def test_case_d_periodic_mode_preserves_30_minute_schedule():
    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        decision = scheduler.requeue_after_completion(
            *KEY, schedule_mode="USER", schedule_config={"interval": 30, "jitter": 0}
        )
    assert decision["selected_trigger_source"] == "PERIODIC"
    assert decision["periodic_due_at"] == NOW + 1_800
    assert decision["next_run_at"] == NOW + 1_800


def test_case_e_earliest_dynamic_eta_is_selected_and_other_preserved():
    scheduler = PriorityScheduler()
    gather_due, building_due = NOW + 3_600, NOW + 1_800
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        scheduler.record_gather_wake(*KEY, 0, gather_due)
        scheduler.record_building_wake(*KEY, 0, building_due)
        decision = scheduler.requeue_after_completion(*KEY, schedule_mode="AUTO")
    assert decision["next_run_at"] == building_due
    assert decision["selected_trigger_source"] == "BUILDING_UPGRADE"
    assert scheduler._gather_wakes[KEY] == gather_due
    assert scheduler._building_wakes[KEY] == building_due


def test_case_f_queue_busy_creates_no_fake_building_deadline():
    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        decision = scheduler.requeue_after_completion(
            *KEY, schedule_mode="GATHER", schedule_config={"fallback_wait": 60}
        )
    assert KEY not in scheduler._building_wakes
    assert decision["building_due_at"] is None


def test_case_g_no_auto_deadline_is_truthful_fallback_not_building_eta():
    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        decision = scheduler.requeue_after_completion(
            *KEY, schedule_mode="AUTO_SCHEDULE", schedule_config={"fallback_wait": 30}
        )
    assert decision["selected_trigger_source"] == "AUTO_FALLBACK"
    assert decision["building_due_at"] is None
    assert decision["periodic_due_at"] == decision["next_run_at"]
    assert scheduler.peek_next_script(PROFILE06).source == "GATHER_FALLBACK"


def test_case_h_storage_reload_and_scheduler_restore_preserve_mode_and_deadline(phone06):
    _, _, path = phone06
    reloaded = EncryptedLocalStorage(str(path), machine_id="phone06-p0-regression")
    effective = ScriptService(reloaded).resolve_effective_schedule(*KEY)
    assert effective["schedule_mode"] == "GATHER"

    due = NOW + 19_800
    restored = PriorityScheduler()
    restored._building_wakes[KEY] = due
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        decision = restored.requeue_after_completion(*KEY, schedule_mode=effective["schedule_mode"])
    assert decision["next_run_at"] == due


def test_case_i_cross_account_building_deadlines_are_isolated():
    scheduler = PriorityScheduler()
    phone01_key = ("profile_farm_phone_01", "phone01-account", SCRIPT)
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        scheduler.record_building_wake(*phone01_key, 0, NOW + 100)
        scheduler.record_building_wake(*KEY, 0, NOW + 19_800)
        decision = scheduler.requeue_after_completion(*KEY, schedule_mode="GATHER")
    assert decision["next_run_at"] == NOW + 19_800
    assert scheduler._building_wakes[phone01_key] == NOW + 100


def test_case_j_resolution_and_requeue_telemetry_fields_are_present(phone06):
    _, service, _ = phone06
    resolution = service.resolve_effective_schedule(*KEY)
    assert {
        "global_mode", "profile_mode", "account_mode", "effective_mode",
        "effective_mode_source", "reason",
    } <= resolution.keys()

    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        scheduler.record_building_wake(*KEY, 0, NOW + 500)
        decision = scheduler.requeue_after_completion(*KEY, schedule_mode="GATHER")
    assert {
        "building_due_at", "gather_due_at", "periodic_due_at",
        "selected_trigger_source", "next_run_at", "remaining_seconds", "reason",
    } == decision.keys()
    assert scheduler.get_last_requeue_telemetry(*KEY) == decision


def test_case_k_virtual_clock_triggers_at_building_due_at():
    scheduler = PriorityScheduler()
    due = NOW + 19_800
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        scheduler.record_building_wake(*KEY, 0, due)
    assert scheduler.pop_due_script(PROFILE06, current_time=due - 0.001) is None
    item = scheduler.pop_due_script(PROFILE06, current_time=due)
    assert item is not None
    assert item.due_timestamp == due
    assert item.source == "BUILDING_UPGRADE"


@pytest.mark.parametrize("alias", ["GATHER", "AUTO", "AUTO_SCHEDULE"])
def test_auto_schedule_aliases_normalize_to_gather(alias):
    mode, config = normalize_schedule(alias, {})
    assert mode == "GATHER"
    assert config["ui_mode"] == "GATHER"
