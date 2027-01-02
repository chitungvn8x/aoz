"""Army stops recruiting once total troops >= fleets x capacity, read in the garage (user recording 2026-12-28)."""
import os
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

import army_task as at
import troop_check as tc
from screen_text import read_text
from aoz_desktop.core.models import FarmAccount
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import TaskExecutionResult, UnifiedTaskAdapter
from aoz_desktop.core.task_registry import get_default_config, get_task_ui_schema
from aoz_desktop.services.profile_service import ProfileService
from tests.desktop.test_city_development_skip import env  # noqa: F401

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def header(name):
    """A dark formation screen with the real header; S10+ frames have a black band of 39 px on top."""
    strip = cv2.imread(os.path.join(FIX, "gather_fill", name + ".png"))
    top, height = (39, 844) if name.startswith("s10") else (0, 822)
    img = np.zeros((height, 400, 3), np.uint8)
    img[top:top + strip.shape[0]] = strip
    return img


FULL, PART = header("s10_111197_111197"), header("s10_17640_111197")


@pytest.mark.parametrize("img, want", [
    (FULL, (111197, 111197)), (PART, (17640, 111197)),
    (header("note_28194_50000"), (28194, 50000)), (header("note_6803_50000"), (6803, 50000)),
    (cv2.imread(os.path.join(FIX, "ruins", "formation_p2.png")), (14425, 21126)),
    (cv2.imread(os.path.join(FIX, "ruins", "formation_10_p3.png")), (50000, 50000)),
    (cv2.imread(os.path.join(FIX, "ruins", "formation_empty_p3.png")), None),
    (np.zeros((822, 400, 3), np.uint8), None), (np.zeros((10, 20, 3), np.uint8), None), (None, None)])
def test_reading_real_headers(img, want):
    assert tc.read_fleet_fill(img) == want


def test_a_covered_digit_gives_no_number():
    for x in range(66, 146, 6):
        img = FULL.copy()
        img[39 + 45:39 + 60, x:x + 6] = 160
        assert tc.read_fleet_fill(img) in (None, (111197, 111197))


# --- the garage ---

def shot(name):
    img = cv2.imread(os.path.join(FIX, "troop_check", name + ".png"))
    return img


class Garage:
    """The city of the recording: garage -> ring -> troops -> formation, back by ESC."""

    def __init__(self, page="city", stuck=()):
        self.page, self.stuck, self.taps, self.keys = page, stuck, [], 0

    def capture_game_area(self):
        return shot(self.page + "_s10")

    def click(self, x, y):
        self.taps.append((self.page, x, y))
        if self.page in self.stuck:
            return
        spots = {"city": ("ring", 171, 409), "ring": ("troops", 210, 492), "troops": ("formation", 39, 670)}
        after, sx, sy = spots.get(self.page, ("lost", -99, -99))
        assert abs(x - sx) < 22 and abs(y - sy) < 22, f"tap beside the button: {self.taps[-1]}"
        self.page = after if not (self.page == "ring" and (x, y) == (171, 409)) else "city"

    def send_key(self, key):
        assert self.page in ("troops", "formation"), "ESC in the city opens the exit window"
        self.keys, self.page = self.keys + 1, {"formation": "troops", "troops": "city"}[self.page]


class Notes:
    def __init__(self):
        self.saved, self.failed = [], 0

    def save(self, *numbers):
        self.saved.append(numbers)

    def note_failure(self):
        self.failed += 1


def check(phone, tmp_path, **kw):
    notes = Notes()
    job = tc.TroopCheck(phone, notes, go_to_garage=lambda: None, sleep_fn=lambda s: None, screenshot_dir=str(tmp_path), **kw)
    return job.run(), notes


def test_reads_the_three_numbers_and_goes_back_to_the_city(tmp_path):
    phone = Garage()
    ok, notes = check(phone, tmp_path)
    assert ok and notes.saved == [(511388, 4, 113697)] and not notes.failed
    assert [p for p, *_ in phone.taps] == ["city", "ring", "troops"] and phone.keys == 2 and phone.page == "city"


@pytest.mark.parametrize("stuck", ["city", "ring", "troops"])
def test_a_page_that_does_not_open_is_a_failure_without_numbers(tmp_path, stuck):
    phone = Garage(stuck=(stuck,))
    ok, notes = check(phone, tmp_path)
    assert not ok and notes.saved == [] and notes.failed == 1


def test_numbers_must_be_seen_twice(tmp_path):
    values = iter([(113697, 113697), None, (113697, 113697), None, None, None, None, None, None])
    with patch.object(tc, "read_fleet_fill", lambda img: next(values)):
        ok, notes = check(Garage(), tmp_path)
    assert not ok and notes.saved == []


def test_stop_ends_at_once(tmp_path):
    phone = Garage()
    ok, notes = check(phone, tmp_path, should_stop=lambda: True)
    assert not ok and not phone.taps and not notes.failed


def test_garage_is_found_on_the_small_phone_too_and_by_the_gate():
    img = shot("gate_note")
    x, y = tc.find_garage(img)
    assert abs(x - 50) < 8 and abs(y - 218) < 8
    with patch.object(tc.cv2, "minMaxLoc", return_value=(0, .1, (0, 0), (0, 0))), patch.object(tc, "find_gate", lambda i: (205, 362)):
        assert tc.find_garage(img) == (50, 218)
    assert tc.find_garage(shot("troops_s10")) is None


# --- stored per account ---

DAY = 86400.0


@pytest.fixture
def service(tmp_path):
    svc = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    svc.acc = svc.add_farm_account(svc.create_profile("P", "PHONE", "serial").id, "A", "a", "x").id
    svc.now, svc.sure = 1.8e9, True
    svc.ledger = tc.TroopLedger(svc.storage, svc.acc, lambda: svc.sure, clock=lambda: svc.now)
    return svc


def test_enough_is_total_against_all_fleets(service):
    for total, want in ((511388, True), (454788, True), (454787, False)):
        service.ledger.save(total, 4, 113697)
        assert service.ledger.enough() is want


def test_when_to_look_again(service):
    ledger = service.ledger
    assert ledger.is_due() and not ledger.enough()                       # never read
    ledger.save(100, 2, 100)
    assert not ledger.is_due(0) and ledger.is_due(1)                     # short: after collecting soldiers
    ledger.save(200, 2, 100)
    assert not ledger.is_due(3)                                          # enough: after a week
    service.now += 7 * DAY
    assert ledger.is_due(0) and ledger.enough()


def test_after_a_garage_upgrade(service):
    ledger = service.ledger
    ledger.save(200, 2, 100)
    ledger.garage_upgraded(service.now + 3600)
    assert not ledger.is_due(1)
    ledger.save(200, 2, 100)                                             # read while it is still being built
    service.now += 3601
    assert ledger.is_due()
    ledger.save(200, 2, 120)
    assert not ledger.is_due() and not ledger.enough()


def test_failures_keep_the_answer_and_rest_until_the_next_day(service):
    ledger = service.ledger
    ledger.save(200, 2, 100)
    service.now += 8 * DAY
    ledger.note_failure()
    assert ledger.is_due() and ledger.enough()
    ledger.note_failure()
    assert not ledger.is_due() and ledger.enough()
    service.now += DAY
    assert ledger.is_due()


def test_other_city_on_screen_is_never_read_or_stored(service):
    service.sure = False
    assert not service.ledger.is_due(1)
    service.ledger.save(200, 2, 100)
    assert service.ledger.data() == {}


def test_kept_on_disk_and_forgotten_with_another_login(service, tmp_path):
    service.ledger.save(200, 2, 100)
    again = EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test")
    assert tc.TroopLedger(again, service.acc, clock=lambda: service.now).enough()
    service.update_farm_account(service.acc, account_name="B", username="a")
    assert service.ledger.enough()
    service.update_farm_account(service.acc, username="b")
    assert service.ledger.data() == {}


def test_old_accounts_load():
    old = FarmAccount.from_dict({"profile_id": "p", "account_name": "a", "username": "u", "encrypted_password": "e",
                                 "troops_full": True, "troops_full_at": 5.0, "full_fleets": 3})
    assert old.troop_check is None                # the old answer from the gather screen no longer counts


# --- engine ---

def run_task(env, key, during=None, result=None):  # noqa: F811
    """Run one task through the real engine; returns the settings the task got."""
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.runtime.scheduler import PriorityScheduler
    from entry_recovery import EntryState
    _, profiles, scripts, profile, account = env
    script = scripts.create_script("S")
    scripts.append_task_to_script(script.id, key)
    runner = ProfileRunner(profile_id=profile.id, profile_service=profiles, script_service=scripts,
                           scheduler=PriorityScheduler(), device_adapter_factory=lambda _: MagicMock())
    runner._device_adapter = MagicMock()
    seen = {}

    def execute(*args, **kwargs):
        seen.update(next(a for a in [*args, *kwargs.values()] if isinstance(a, dict)))
        if during:
            during(runner, seen)
        return TaskExecutionResult(key, True, "COMPLETED", "COMPLETED", "x", **(result or {}))

    with patch("entry_recovery.EntryRecovery") as recovery, \
            patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter", side_effect=lambda **_: MagicMock(execute=execute)):
        rec = recovery.return_value
        rec.detect_state.return_value = (EntryState.WORLD_MAP_READY if key == "gather_task" else EntryState.MAIN_CITY, 0.01)
        rec.is_modal_container_confirmed.return_value = (False, "")
        rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "OK")
        assert runner._execute_single_task_with_recovery(profile, account.id, script.id, 0, key)
    return seen


def test_engine_gives_the_army_its_ledger(env):  # noqa: F811
    profiles, account = env[1], env[4]
    assert "_on_fleet_fill" not in run_task(env, "gather_task")

    def count(runner, cfg):
        assert cfg["troops_full"] is False and not cfg["_troop_ledger"].is_due(1)      # name not confirmed yet
        runner._current_account_id = runner._verified_account_id = runner._name_read = account.id
        assert cfg["_troop_ledger"].is_due()
        cfg["_troop_ledger"].save(511388, 4, 113697)

    run_task(env, "army_task", count)
    assert profiles.storage.get_account(account.id).troop_check["total"] == 511388
    assert run_task(env, "army_task")["troops_full"] is True


@pytest.mark.parametrize("key, telemetry, want", [
    ("building_upgrade_task", {"upgraded_building": "building_garage", "dependency_chain": []}, True),
    ("building_upgrade_task", {"upgraded_building": "building_main_hall", "dependency_chain": ["building_garage"]}, True),
    ("building_upgrade_task", {"upgraded_building": "building_farm", "dependency_chain": []}, False),
    ("city_expansion_task", {"garage_upgraded": True}, True), ("city_expansion_task", {"garage_upgraded": False}, False)])
def test_engine_notes_a_garage_upgrade(env, key, telemetry, want):  # noqa: F811
    run_task(env, key, result={"telemetry": telemetry})
    assert bool((env[1].storage.get_account(env[4].id).troop_check or {}).get("recheck_at")) is want


def test_harvest_gets_the_city_level_and_the_form_does_not_show_it(env):  # noqa: F811
    from city_harvest_task import CityHarvestTask
    assert run_task(env, "city_harvest_task")["city_level"] is None
    assert env[1].record_city_level(env[4].id, 20)
    cfg = run_task(env, "city_harvest_task")
    assert cfg["city_level"] == 20
    got = {}

    def stop(self):
        got["level"] = self.config.city_level

    with patch.object(CityHarvestTask, "run", stop):
        UnifiedTaskAdapter("city_harvest_task", MagicMock()).execute(cfg)
    assert got["level"] == 20
    assert "city_level" not in get_task_ui_schema("city_harvest_task")


# --- army task ---

def army(**cfg):
    t = at.ArmyTask(MagicMock(), at.ArmyConfig(**cfg))
    t._ensure_army_entry = lambda: True
    t._close_army_menu = MagicMock()

    def collect(close_menu_on_exit=True):
        t.collected_count = 2
        return t._build_result(True, "SUCCESS")

    t.run_collection = collect
    t.run_recruitment = MagicMock(side_effect=lambda **k: t._build_result(True, "SUCCESS"))
    return t


def test_full_collects_only():
    t = army(troops_full=True, use_resources=True)
    res = t.run()
    assert res.success and res.collected_count == 2 and not t.run_recruitment.called and t._close_army_menu.called
    assert "Đã đủ quân" in res.summary and t.last_result() is res and t.lifecycle_state == "COMPLETED"


@pytest.mark.parametrize("cfg", [{}, {"troops_full": True, "stop_when_full": False}, {"troops_full": True, "stop_when_full": "false"}])
def test_otherwise_recruits_as_before(cfg):
    t = army(**cfg)
    assert t.run().success and t.run_recruitment.called


class Ledger:
    def __init__(self, due, enough):
        self.due, self.answer, self.asked = due, enough, []

    def is_due(self, collected):
        self.asked.append(collected)
        return self.due

    def enough(self):
        return self.answer


@pytest.mark.parametrize("due, before, after, recruits", [
    (True, False, True, False), (True, True, False, True), (True, False, False, True), (False, True, None, False)])
def test_counts_after_collecting_and_then_decides(due, before, after, recruits):
    t = army(troops_full=before)
    t.troop_ledger, t.check_troops = Ledger(due, after), MagicMock()
    assert t.run().success
    assert t.troop_ledger.asked == [2] and t.check_troops.called is due
    assert t.run_recruitment.called is recruits and t._close_army_menu.call_count == int(due or not recruits)


@pytest.mark.parametrize("enough", [True, False])
@pytest.mark.parametrize("second_ok", [True, False])
def test_slots_covered_before_the_garage_are_collected_after_it(enough, second_ok):
    t = army()
    t.troop_ledger, t.check_troops = Ledger(True, enough), MagicMock()
    passes = []

    def collect(close_menu_on_exit=True, again=False):
        passes.append((close_menu_on_exit, again))
        t.collected_count = 3 if again else 1
        t._skipped_slots = [] if again else ["r1c1", "r1c2", "r1c3"]
        return t._build_result(second_ok or not again, "SUCCESS")

    t.run_collection = collect
    res = t.run()
    assert passes == [(False, False), (enough, True)]       # the menu stays open for the recruitment
    assert res.success is second_ok and res.collected_count == 3 and "bỏ qua" not in (res.summary or "")
    assert t.run_recruitment.called is (second_ok and not enough)


def test_switched_off_never_goes_to_the_garage():
    t = army(stop_when_full=False)
    t.troop_ledger, t.check_troops = Ledger(True, True), MagicMock()
    assert t.run().success and not t.check_troops.called and t.run_recruitment.called


def test_adapter_connects_the_check():
    ledger, seen = MagicMock(), {}

    def run(self):
        seen["ledger"], seen["ok"] = self.troop_ledger, self.check_troops()
        self._last_result = self._build_result(True, "SUCCESS")

    with patch.object(at.ArmyTask, "run", run), patch.object(tc.TroopCheck, "run", lambda self: True):
        assert UnifiedTaskAdapter("army_task", MagicMock()).execute({"_troop_ledger": ledger}).success
    assert seen == {"ledger": ledger, "ok": True}
    with patch.object(at.ArmyTask, "run", run), patch.object(tc.TroopCheck, "run", side_effect=RuntimeError("x")):
        assert UnifiedTaskAdapter("army_task", MagicMock()).execute({"_troop_ledger": ledger}).success
    assert seen["ok"] is False and ledger.note_failure.called


def test_checkbox_and_adapter():
    box = get_task_ui_schema("army_task")["stop_when_full"]
    assert box["title"] == "Dừng tuyển khi đủ quân cho các xe" and box["default"] is True
    assert get_default_config("army_task")["stop_when_full"] is True and "troops_full" not in get_task_ui_schema("army_task")
    with patch.object(at.ArmyTask, "run", lambda self: setattr(self, "_last_result", self._build_result(
            True, f"{self.config.troops_full}/{self.config.stop_when_full}"))):
        res = UnifiedTaskAdapter("army_task", MagicMock()).execute({"troops_full": True})
    assert res.result_type == "True/True"


def test_a_screen_after_the_check_is_not_taken_for_the_open_menu():
    """S10+ 2026-12-29: with the garage in view the small label pictures matched the city ground."""
    t = at.ArmyTask(MagicMock(), at.ArmyConfig())
    with patch.object(t, "detect_idle_slot_hits", return_value=[]), patch.object(t, "detect_collect_targets", return_value=[]), \
            patch.object(t, "_is_present", return_value=True):
        assert t._panel_content_present(shot("city_s10")) is False
        assert t._panel_content_present(shot("menu_s10")) is True


def test_numbers_of_the_live_run():
    img = shot("troops_live_s10")[39:]
    assert tc.read_troops(img, read_text(img)) == (515221, 4)      # 510,041 at home + 5,180 gathering


def test_a_clock_with_touching_digits_is_a_training_building():
    """S10+ 2026-12-29: 15:12:41 in the second barracks was UNKNOWN, which ended the whole army task."""
    t, img = at.ArmyTask(MagicMock(), at.ArmyConfig()), shot("menu_1512_s10")
    assert set(t.detect_collection_slot_states(img).values()) == {at.ArmySlotState.NOT_READY}
    assert [s for s in at.COLLECT_SLOT_IDS if t._reads_countdown(img, s)] == ["r1c2", "r2c1"]       # not "Đang nhàn rỗi"
