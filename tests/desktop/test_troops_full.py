"""Army stops recruiting while the gather fleets leave full; the troops are read on the Gather formation screen only."""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

import army_task as at
import gather_task as gt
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
    assert gt.read_fleet_fill(img) == want


def test_a_covered_digit_gives_no_number():
    img = FULL.copy()
    img[39 + 45:39 + 60, 80:84] = 160
    assert gt.read_fleet_fill(img) is None


@pytest.mark.parametrize("fill, percent, left, away, want", [
    ((100, 100), 33, 3, False, True), ((111196, 111197), 25, 4, False, True), ((110000, 111197), 100, 1, False, False),
    ((90, 100), 33, 3, False, False), ((90, 100), 100, 1, False, False),
    ((90, 100), 25, 2, False, None),         # got less than its even share: says nothing
    ((90, 100), None, 2, False, None),       # old preset: share not known
    ((90, 100), 100, 1, True, None),         # monster fleets hold troops
    ((100, 100), None, 2, True, True), (None, 100, 1, False, None)])
def test_judging_one_fleet(fill, percent, left, away, want):
    assert gt.judge_fleet_fill(fill, percent, left, away) is want


class Phone:
    TARGET_SIZE = (400, 844)

    def __init__(self, shots):
        self.shots = shots

    def click(self, *a):
        return True

    def capture_game_area(self):
        return self.shots.pop(0) if len(self.shots) > 1 else self.shots[0]


def gather(shots, **cfg):
    t = gt.GatherTask(Phone(shots), gt.GatherConfig(resource_type="oil_field", **cfg))
    t.set_out_button_vn = None
    t.frames["gather_formation"] = SimpleNamespace(boxes={"set_out": 1}, click_box=lambda *a: True)
    t.no_troops_frame = None
    t._wait_for_state = lambda *a, **k: (True, gt.GameState.WORLD_MAP_READY)
    t.heard = []
    t.on_fleet_fill = t.heard.append
    return t


@pytest.fixture(autouse=True)
def quick():
    with patch.object(gt.time, "sleep"), patch.object(gt, "apply_formation_ratio", return_value=True), \
            patch.object(gt, "save_formation_preset", return_value=True), \
            patch.object(gt, "select_formation_preset", return_value=True), \
            patch.object(gt.gather_scheduler, "read_formation_travel_time", return_value=60), \
            patch.object(gt.gather_scheduler, "prewarm_easyocr_reader"):
        yield


def test_each_sent_fleet_is_reported():
    t = gather([FULL], fleet_count=2)
    assert t._handle_formation()[0]
    t.adapter.shots = [PART]
    assert t._handle_formation()[0]
    assert t.heard == [True, False]
    assert [f["fill"] for f in t.dispatched_fleets] == [(111197, 111197), (17640, 111197)]


def test_two_pictures_must_agree_and_a_failed_dispatch_does_not_count():
    t = gather([FULL, FULL, PART], fleet_count=1)
    assert t._handle_formation()[0] and t.heard == [] and t.dispatched_fleets[0]["full"] is None
    t = gather([FULL], fleet_count=1)
    t._wait_for_state = lambda *a, **k: (False, None)
    t._detect_state = lambda sc: gt.GameState.UNKNOWN
    assert not t._handle_formation()[0] and t.heard == []


def test_old_preset_and_older_marches_do_not_say_not_full():
    t = gather([PART], fleet_count=3, override_preset=False)
    assert t._handle_formation()[0] and t.heard == []
    t = gather([PART], fleet_count=4)        # 2 out already: 25% typed although only 2 fleets share the home troops
    t.active_fleets_at_start = 2
    assert t._handle_formation()[0] and t.heard == []


def test_an_error_in_the_reading_never_stops_the_dispatch():
    t = gather([FULL], fleet_count=1)
    with patch.object(gt, "read_fleet_fill", side_effect=RuntimeError("x")):
        assert t._handle_formation()[0]
    t.on_fleet_fill = MagicMock(side_effect=RuntimeError("disk"))
    assert t._handle_formation()[0] and t.on_fleet_fill.called


@pytest.mark.parametrize("pending, want", [(1, []), (0, [False])])
def test_split_while_monster_fleets_are_out(pending, want):
    from gather_share import GatherSharePlan
    heard = []

    class Fake(gt.GatherTask):
        _detect_state = lambda self, sc: gt.GameState.WORLD_MAP_READY

        def run(self):
            self.set_out_button_vn = self.no_troops_frame = None
            self.frames["gather_formation"] = SimpleNamespace(boxes={"set_out": 1}, click_box=lambda *a: True)
            self._wait_for_state = lambda *a, **k: (True, gt.GameState.WORLD_MAP_READY)
            assert self._handle_formation()[0]
            return gt.GatherResult.QUEUE_FULL

    task = UnifiedTaskAdapter("gather_task", Phone([PART]))
    task._start_time = 0
    task._gather_return_plan = lambda *a, **k: {"next_wake_at": None, "fleets_out": 1, "refill_retry": False, "fleets": []}
    task._plan_gather_shares = lambda *a: GatherSharePlan(3, pending, 3, 3)
    with patch.object(gt, "GatherTask", Fake), patch("formation_ratio.apply_formation_ratio", return_value=True), \
            patch("fleet_tracker.count_when_visible", lambda t, c, first=None, **k: (0, first)):
        assert task._run_gather_task({"fleet_count": 3, "_on_fleet_fill": heard.append}).success
    assert heard == want


# --- stored per account ---

@pytest.fixture
def service(tmp_path):
    svc = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    svc.acc = svc.add_farm_account(svc.create_profile("P", "PHONE", "serial").id, "A", "a", "x").id
    svc.send = lambda *fleets, n=3, now=100.0: [svc.record_fleet_fill(svc.acc, f, n, now=now) for f in fleets][-1]
    return svc


def test_unknown_until_as_many_full_fleets_as_the_account_sends(service):
    assert not service.troops_are_full(service.acc)
    assert service.send(True, True) is None and service.send(True) is True
    assert service.troops_are_full(service.acc, now=200.0)


def test_last_fleet_not_full_decides(service):
    assert service.send(True, True, False) is False
    assert service.send(True, True) is False and service.send(True) is True      # also over several runs of one fleet
    assert service.send(False) is False and not service.troops_are_full(service.acc, now=100.0)


def test_kept_on_disk_forgotten_with_another_login_and_after_three_days(service, tmp_path):
    service.send(True, True, True)
    again = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    assert again.troops_are_full(service.acc, now=101.0) and not again.troops_are_full(service.acc, now=100.0 + 4 * 86400)
    service.update_farm_account(service.acc, account_name="B", username="a")
    assert service.troops_are_full(service.acc, now=101.0)
    service.update_farm_account(service.acc, username="b")
    acc = service.storage.get_account(service.acc)
    assert (acc.troops_full, acc.troops_full_at, acc.full_fleets) == (None, 0.0, 0)


def test_old_accounts_load():
    old = FarmAccount.from_dict({"profile_id": "p", "account_name": "a", "username": "u", "encrypted_password": "e"})
    assert old.troops_full is None and old.full_fleets == 0


# --- engine ---

def run_task(env, key, during=None, config=None):  # noqa: F811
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
        return TaskExecutionResult(key, True, "COMPLETED", "COMPLETED", "x")

    with patch("entry_recovery.EntryRecovery") as recovery, \
            patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter", side_effect=lambda **_: MagicMock(execute=execute)):
        rec = recovery.return_value
        rec.detect_state.return_value = (EntryState.WORLD_MAP_READY if key == "gather_task" else EntryState.MAIN_CITY, 0.01)
        rec.is_modal_container_confirmed.return_value = (False, "")
        rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "OK")
        assert runner._execute_single_task_with_recovery(profile, account.id, script.id, 0, key)
    return seen


def test_engine_carries_the_result_from_gather_to_army(env):  # noqa: F811
    profiles, account = env[1], env[4]
    assert run_task(env, "army_task")["troops_full"] is False

    def two_full(runner, cfg):
        cfg["_on_fleet_fill"](True)                              # name on screen not confirmed: not stored
        assert profiles.storage.get_account(account.id).full_fleets == 0
        runner._current_account_id = runner._verified_account_id = runner._name_read = account.id
        for _ in range(cfg["fleet_count"]):
            cfg["_on_fleet_fill"](True)

    run_task(env, "gather_task", two_full)
    assert run_task(env, "army_task")["troops_full"] is True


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


def test_checkbox_and_adapter():
    box = get_task_ui_schema("army_task")["stop_when_full"]
    assert box["title"] == "Dừng tuyển khi đủ quân cho các xe" and box["default"] is True
    assert get_default_config("army_task")["stop_when_full"] is True and "troops_full" not in get_task_ui_schema("army_task")
    with patch.object(at.ArmyTask, "run", lambda self: setattr(self, "_last_result", self._build_result(
            True, f"{self.config.troops_full}/{self.config.stop_when_full}"))):
        res = UnifiedTaskAdapter("army_task", MagicMock()).execute({"troops_full": True})
    assert res.result_type == "True/True"
