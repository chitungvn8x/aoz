"""Offline resource scanning, ownership, deadlines, and non-preemption gates."""
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import cv2
import numpy as np
import pytest

from resource_scanner import RESOURCE_NAMES, parse_resource_value, read_resource_bar, scan_resources
from entry_recovery import EntryState
from aoz_desktop.core.models import FarmAccount, Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.bridge.aoz_bridge import extract_account_resources, refresh_account_resources

FIXTURES = Path(__file__).parent / "fixtures" / "resources"
LOCKED, UNREAD = "NOT_UNLOCKED", "UNKNOWN"


@pytest.mark.parametrize("text,expected", [
    ("558.0K", 558000), ("3.0M", 3000000), ("11.4M", 11400000), ("999.9K", 999900), ("1.1K", 1100),
    ("3943", 3943), ("666", 666), ("0", 0),
    # A K/M number without its decimal is cut or misread. It is never repaired.
    ("12M", None), ("107M", None), ("5M", None), ("4783K", None), ("558,0K", None),
    ("12.345", None), ("12,345", None), ("01.2M", None), ("007", None), ("4159.65K", None),
    ("", None), (None, None), ("garbage", None), ("-4", None), ("1.2.3K", None), ("1.0B", None),
])
def test_numeric_parser(text, expected):
    assert parse_resource_value(text) == expected


def hud_frame(fixture):
    """Full frame with one real resource bar, cut out from x=105 and 28 px above the icons."""
    crop = cv2.imread(str(FIXTURES / f"{fixture}.png"))
    height = int(fixture[:3])
    y = {822: 33, 844: 73, 805: 34, 736: 60}[height] - 28
    frame = np.zeros((height, 400, 3), dtype=np.uint8)
    frame[y:y + crop.shape[0], 105:400] = crop
    return frame


# Expected values were read by eye from enlarged pictures. The comment shows what the OCR scanner reported.
BARS = [
    ("822_gain_over_steel", 3959, 6500000, 3100000, UNREAD, LOCKED),              # steel 54,080 (phone 5, "+54000")
    ("822_uranium_in_mineral_slot", 3644, 7400000, 5300000, 636000, LOCKED),      # mineral 88
    ("822_food_8m", 3675, 4800000, 1800000, 1600000, LOCKED),                     # food 8M, mineral 88
    ("822_steel_1M", 3312, 8500000, 5700000, 1100000, LOCKED),                    # steel 1M
    ("822_steel_7749", 4906, 10700000, 4100000, 749400, LOCKED),                  # food 1M, steel 7.7M
    ("822_steel_48m", 2369, 4100000, 1100000, 1300000, LOCKED),                   # steel 4.8M
    ("822_food_834M", 480, 834, 606, LOCKED, LOCKED),                             # food 83.4M
    ("822_oil_1150", 100, 168300, 150600, LOCKED, LOCKED),                        # oil 1,150.6K
    ("822_number_shifting", 3195, 6600000, UNREAD, 264100, LOCKED),               # mineral 88
    ("844_oil_4159", 210, 160200, 159600, LOCKED, LOCKED),                        # oil 4,159.6K
    ("844_food_439", 100, 139200, 122600, LOCKED, LOCKED),                        # food 439.2K
    ("844_steel_10861", 283, 1700000, 1200000, 10800000, 9800000),                # steel 10,861
    ("844_s10_native", 1733, 4800000, 1200000, 11400000, 10000000),
    ("844_dimmed", 100, 139200, 122600, LOCKED, LOCKED),
    ("844_steel_partly_covered", 1369, 1900000, 2500000, UNREAD, 187800),
    ("844_steel_icon_covered", 1369, 1900000, UNREAD, UNREAD, 187800),
    ("844_ring_over_empty_slot", UNREAD, 139200, 89900, UNREAD, UNREAD),
    ("805_all_five", 854, 296400, 648700, 8900000, 9700000),
    ("736_steel_invented", UNREAD, 15800, 24000, LOCKED, LOCKED),                 # steel 110
]


@pytest.mark.parametrize("fixture,gold,food,oil,steel,mineral", BARS, ids=[b[0] for b in BARS])
def test_real_bars(fixture, gold, food, oil, steel, mineral):
    fields = read_resource_bar(hud_frame(fixture))
    expected = dict(gold=gold, food=food, oil=oil, steel=steel, mineral=mineral)
    assert {name: value if status == "VALID" else status for name, (value, status, _) in fields.items()} == expected
    assert all(value is None for value, status, _ in fields.values() if status != "VALID")


def test_bar_is_found_at_any_inset_and_width():
    frame = hud_frame("805_all_five")
    expected = {name: field[:2] for name, field in read_resource_bar(frame).items()}
    for inset in (0, 20, 55):
        moved = np.vstack([np.zeros((inset, 400, 3), np.uint8), frame])
        assert {name: field[:2] for name, field in read_resource_bar(moved).items()} == expected
    wide = cv2.resize(frame, (1080, round(805 * 2.7)), interpolation=cv2.INTER_CUBIC)
    assert {name: field[:2] for name, field in read_resource_bar(wide).items()} == expected


def test_uranium_right_after_oil_is_not_steel():
    frame = hud_frame("822_uranium_in_mineral_slot")
    frame[30:50, 225:282] = frame[30:50, 282:339].copy()          # steel locked: uranium moves into its slot
    frame[30:50, 282:339] = frame[30:50, 341:398].copy()
    fields = read_resource_bar(frame)
    assert fields["steel"][:2] == fields["mineral"][:2] == (None, LOCKED)
    assert fields["oil"][0] == 5300000


def test_a_covered_digit_is_never_read_as_another_digit():
    """Slide a narrow patch over the steel number: it may cost the reading, never change it.

    (A flat patch hiding exactly ".0K" and nothing else leaves a perfect "636"; one picture cannot tell.)
    """
    clean, seen = hud_frame("822_uranium_in_mineral_slot"), set()
    for colour in ((25, 25, 25), (235, 235, 235), (0, 220, 220), (30, 30, 220)):
        for width in (2, 4, 7):
            for x in range(238, 272, 2):
                frame = clean.copy()
                frame[34:47, x:x + width] = colour
                value, status, _ = read_resource_bar(frame)["steel"]
                assert value == 636000 or (value is None and status == UNREAD), (colour, width, x, value)
                seen.add(value)
    assert seen == {636000, None}


def test_no_bar_no_values():
    assert read_resource_bar(np.zeros((822, 400, 3), np.uint8)) is None
    noise = np.random.default_rng(0).integers(0, 255, (822, 400, 3), dtype=np.uint8)
    assert read_resource_bar(noise) is None


def scan(state=EntryState.MAIN_CITY, fixture="805_all_five", **kwargs):
    recovery = MagicMock()
    recovery.detect_state.return_value = (state, .1)
    return scan_resources(hud_frame(fixture), account_id="a", profile_id="p", recovery=recovery, **kwargs)


@pytest.mark.parametrize("state", [EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY])
def test_entry_allowed(state):
    result = scan(state)
    assert result["city_resources"] == dict(gold=854, food=296400, oil=648700, steel=8900000, mineral=9700000)
    assert result["metadata"]["status"] == "FRESH"
    assert result["metadata"]["entry_state"] in ("MAIN_CITY", "WORLD_MAP")


def test_unknown_entry_is_not_read():
    assert scan(EntryState.UNKNOWN) is None


def test_locked_resources_do_not_make_the_scan_partial():
    result = scan(fixture="822_uranium_in_mineral_slot")
    assert result["field_status"]["mineral"] == LOCKED
    assert result["city_resources"]["mineral"] is None
    assert result["metadata"]["status"] == "FRESH"


def test_unread_field_is_partial_and_logged(caplog):
    caplog.set_level("INFO")
    result = scan(fixture="822_gain_over_steel")
    assert result["city_resources"]["steel"] is None
    assert result["field_status"]["steel"] == UNREAD
    assert result["metadata"]["status"] == "PARTIAL"
    assert "RESOURCE_FIELDS_UNREAD" in caplog.text and "steel" in caplog.text


def test_bar_not_found_leaves_everything_unread():
    recovery = MagicMock()
    recovery.detect_state.return_value = (EntryState.MAIN_CITY, .1)
    result = scan_resources(np.zeros((822, 400, 3), np.uint8), account_id="a", profile_id="p", recovery=recovery)
    assert result["city_resources"] == dict.fromkeys(RESOURCE_NAMES)
    assert result["metadata"]["status"] == "PARTIAL"


def test_state_check_uses_caller_viewport_insets():
    import roi_adapter
    roi_adapter.set_viewport_insets(844, 40, 0)
    seen = []
    recovery = MagicMock()
    recovery.detect_state.side_effect = lambda _: (seen.append(roi_adapter.get_viewport_insets(844)), (EntryState.MAIN_CITY, .1))[1]
    try:
        assert scan_resources(hud_frame("844_dimmed"), account_id="a", profile_id="p", recovery=recovery)
        assert seen == [(40, 0)]
    finally:
        roi_adapter.clear_viewport_insets()


def test_phones_scanning_together_wait_instead_of_skipping():
    results = {}
    def one(name):
        recovery = MagicMock()
        recovery.detect_state.side_effect = lambda _: (time.sleep(.1), (EntryState.MAIN_CITY, .1))[1]
        results[name] = scan_resources(hud_frame("805_all_five"), account_id=name, profile_id="p", recovery=recovery)
    threads = [threading.Thread(target=one, args=(str(n),)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert {name: r["metadata"]["account_id"] for name, r in results.items()} == {str(n): str(n) for n in range(4)}


def test_deadline_and_no_late_work(caplog):
    release, entered = threading.Event(), threading.Event()
    def capture():
        entered.set()
        release.wait(1)
        return np.zeros((822, 400, 3), dtype=np.uint8)
    recovery = MagicMock()
    started = time.monotonic()
    try:
        assert scan_resources(account_id="a", profile_id="p", capture_fn=capture,
                              recovery=recovery, timeout_s=.05) is None
        assert entered.is_set()
        assert time.monotonic() - started < .5
        assert "RESOURCE_SCAN_TIMEOUT" in caplog.text
    finally:
        release.set()
        import resource_scanner
        with resource_scanner._worker_lock:
            pass
    recovery.detect_state.assert_not_called()


@pytest.fixture
def storage(tmp_path):
    store = EncryptedLocalStorage(tmp_path / "isolated.enc", machine_id="test", auto_save=False)
    store.save_profile(Profile(id="p", name="phone", device_type="PHONE", device_id="same-phone", resolution="400x822", dpi=120))
    for name in ("Aphrodite", "Hermes", "new"):
        store.save_account(FarmAccount(id=name, profile_id="p", account_name=name, username=name, encrypted_password="test"))
    return store


def snapshot(account, value=3943, status="VALID"):
    return {"city_resources": {"gold": value}, "field_status": {"gold": status},
            "metadata": {"account_id": account, "profile_id": "p", "status": "PARTIAL" if status == "UNKNOWN" else "FRESH", "scanned_at": "new"}}


def test_partial_merge_and_account_isolation(storage):
    for name in ("Aphrodite", "Hermes", "new"):
        storage.update_account_resources(name, snapshot(name))
    for _ in range(2):
        storage.update_account_resources("Aphrodite", snapshot("Aphrodite", None, "UNKNOWN"))
        saved = storage.get_account_resources("Aphrodite")
        assert saved["city_resources"]["gold"] == 3943
        assert saved["field_status"]["gold"] == "UNKNOWN"
        assert saved["metadata"]["scanned_at"] == "new"
    assert storage.update_account_resources("Aphrodite", snapshot("new", 1)) is None
    foreign = snapshot("Hermes", 1)
    foreign["metadata"]["profile_id"] = "another-profile"
    assert storage.update_account_resources("Hermes", foreign) is None
    storage.update_account_resources("new", snapshot("new", 20))
    assert storage.get_account_resources("Hermes")["city_resources"]["gold"] == 3943
    storage.update_account_resources("new", snapshot("new", 0, "NOT_UNLOCKED"))
    assert storage.get_account_resources("new")["city_resources"]["gold"] is None


@pytest.fixture
def runner(storage):
    service = SimpleNamespace(storage=storage, get_profile=storage.get_profile)
    obj = ProfileRunner("p", service, MagicMock(), MagicMock(), startup_orchestrator=MagicMock())
    obj._current_account_id = obj._verified_account_id = obj._name_read = "Aphrodite"
    obj._device_adapter = MagicMock()
    obj.isRunning = lambda: True
    return obj


@pytest.mark.parametrize("field,value", [("_verified_account_id", None), ("_name_read", None), ("_name_read", "Hermes")])
def test_numbers_are_not_saved_until_the_city_name_was_read(runner, storage, monkeypatch, field, value):
    scanner = MagicMock(return_value=snapshot("Aphrodite"))
    monkeypatch.setattr("aoz_desktop.core.resource_scanner.scan_resources", scanner)
    setattr(runner, field, value)
    assert runner._scan_resources_safe("Aphrodite", force=True) is None
    assert runner.request_resource_refresh("Aphrodite")["status"] == "QUEUED"
    runner._resource_safe_point("Aphrodite")
    scanner.assert_not_called()
    assert storage.get_account_resources("Aphrodite") is None

    setattr(runner, field, "Aphrodite")                  # name read at last: the queued refresh runs
    runner._resource_safe_point("Aphrodite")
    assert storage.get_account_resources("Aphrodite")["city_resources"]["gold"] == 3943


def test_idle_refresh_executes_immediately(runner):
    runner._scan_resources_safe = MagicMock(return_value=snapshot("Aphrodite"))
    assert runner.request_resource_refresh("Aphrodite")["status"] == "FRESH"
    runner._scan_resources_safe.assert_called_once_with("Aphrodite", force=True)


@pytest.mark.parametrize("busy_attr,busy_value", [("_current_task_key", "gather"), ("_current_task_key", ""), ("_is_starting_up", True), ("_is_executing_script", True)])
def test_busy_refresh_queues_and_drains_at_safe_point(runner, busy_attr, busy_value):
    setattr(runner, busy_attr, busy_value)
    runner._scan_resources_safe = MagicMock()
    assert runner.request_resource_refresh("Aphrodite")["status"] == "QUEUED"
    runner._scan_resources_safe.assert_not_called()
    setattr(runner, busy_attr, None if busy_attr == "_current_task_key" else False)
    runner._resource_safe_point("Aphrodite", automatic=True)
    runner._scan_resources_safe.assert_called_once_with("Aphrodite", force=True)
    assert not runner._resource_refresh_pending


def test_refresh_cannot_enter_while_runner_owns_controls(runner):
    entered, release = threading.Event(), threading.Event()
    def hold_controls():
        with runner._resource_control_lock:
            entered.set()
            release.wait(2)
    thread = threading.Thread(target=hold_controls)
    thread.start()
    try:
        assert entered.wait(1)
        runner._scan_resources_safe = MagicMock()
        assert runner.request_resource_refresh("Aphrodite")["status"] == "QUEUED"
        runner._scan_resources_safe.assert_not_called()
    finally:
        release.set()
        thread.join(1)


def test_successful_startup_scans_before_scheduler(runner):
    service = runner.profile_service
    service.list_accounts_for_profile = lambda _: [service.storage.get_account("Aphrodite")]
    service.update_profile = MagicMock()
    runner._resolve_first_scheduled_account_id = lambda _: "Aphrodite"
    runner._resolve_first_scheduled_task_key = lambda _: None
    runner._startup_orchestrator.orchestrate_startup.return_value = SimpleNamespace(
        success=True, account_id="Aphrodite", adapter=runner._device_adapter)
    runner._scan_resources_safe = MagicMock()
    runner.scheduler.peek_next_script.return_value = None
    def stop_at_scheduler(_):
        runner._scan_resources_safe.assert_called_once_with("Aphrodite", force=False)
        runner._stop_event.set()
        return None
    runner.scheduler.pop_due_script.side_effect = stop_at_scheduler
    runner._wait_for_work = MagicMock()
    runner._run_loop()


def test_runner_offline_capture_retains_snapshot(runner, storage, monkeypatch):
    storage.update_account_resources("Aphrodite", snapshot("Aphrodite"))
    before = storage.get_account_resources("Aphrodite")
    runner._device_adapter.capture_screenshot.return_value = None
    scanner = MagicMock()
    monkeypatch.setattr("aoz_desktop.core.resource_scanner.scan_resources", scanner)
    assert runner.request_resource_refresh("Aphrodite")["status"] == "OFFLINE"
    scanner.assert_not_called()
    assert storage.get_account_resources("Aphrodite") == before


def test_busy_bridge_preserves_offline_response(storage, runner):
    runner._current_task_key = "busy"
    runner._device_adapter = None
    assert refresh_account_resources("p", "Aphrodite", engine=SimpleNamespace(_runners={"p": runner}), storage=storage)["status"] == "OFFLINE"
    assert not runner._resource_refresh_pending


def test_runner_signal_reaches_engine_and_dashboard(storage, monkeypatch):
    from aoz_desktop.core.models import SavedScript, ScriptTaskItem
    from aoz_desktop.services.profile_service import ProfileService
    from aoz_desktop.services.script_service import ScriptService
    from aoz_desktop.runtime.engine import ExecutionEngine
    from aoz_desktop.bridge.aoz_bridge import DashboardBridge
    service = ProfileService(storage)
    scripts = ScriptService(storage)
    engine = ExecutionEngine(service, scripts)
    bridge = DashboardBridge(service, scripts, engine=engine)
    updated, dashboard = MagicMock(), MagicMock()
    engine.resources_updated.connect(updated)
    bridge.dashboardUpdated.connect(dashboard)
    monkeypatch.setattr(ProfileRunner, "start", lambda self: None)
    s = SavedScript(id="s_scan", name="Scan Script", tasks=[ScriptTaskItem(task_key="gather_task", enabled=True)])
    storage.save_script(s)
    service.set_profile_script_toggle("p", "s_scan", enabled=True)
    assert engine.start_profile("p")
    engine._runners["p"].resources_updated.emit("p", "Aphrodite")
    updated.assert_called_once_with("p", "Aphrodite")
    dashboard.assert_called_once_with()


def test_successful_task_scans_at_post_task_boundary(runner, monkeypatch):
    wrapper = MagicMock()
    wrapper.execute.return_value = SimpleNamespace(success=True, result_type="SUCCESS", next_wake_at=None)
    monkeypatch.setattr("aoz_desktop.runtime.engine.UnifiedTaskAdapter", MagicMock(return_value=wrapper))
    detector = MagicMock()
    detector.detect_state.return_value = (EntryState.WORLD_MAP_READY, .1)
    detector.is_modal_container_confirmed.return_value = (False, "")
    monkeypatch.setattr("entry_recovery.EntryRecovery", MagicMock(return_value=detector))
    monkeypatch.setattr(runner, "_reopen_game_if_closed", MagicMock())
    runner._scan_resources_safe = MagicMock()
    assert runner._execute_single_task_with_recovery(runner.profile_service.get_profile("p"), "Aphrodite", "s", 0, "gather_task")
    runner._scan_resources_safe.assert_called_once_with("Aphrodite", force=False)


@pytest.mark.parametrize("name_read,scans", [("IDENTITY_MATCH", 1), ("IDENTITY_UNAVAILABLE", 0)])
def test_switch_scans_only_when_the_new_name_was_read(runner, monkeypatch, name_read, scans):
    from aoz_desktop.runtime import engine as eng
    runner.profile_service.storage.get_account_password = lambda _: "test"
    runner.profile_service.update_profile = MagicMock()
    switch = MagicMock()
    switch.run.return_value = SimpleNamespace(success=True)
    monkeypatch.setattr("switch_account_task.SwitchAccountTask", MagicMock(return_value=switch))
    runner._verify_in_game_account_identity = MagicMock(
        side_effect=[eng.IDENTITY_MISMATCH, *[getattr(eng, name_read)] * 20])
    runner._scan_resources_safe = MagicMock()
    runner.NAME_RETRY_S = 0
    ok = runner._switch_to_account_if_needed(runner.profile_service.get_profile("p"), "Hermes")
    assert ok is bool(scans)                     # an unread name is a failed login (user decision 2026-12-28)
    assert (runner._current_account_id == "Hermes") is ok
    assert runner._scan_resources_safe.call_args_list == [call("Hermes", force=False)] * scans


def test_runner_scanner_cooldown_identity_and_zero_controls(runner, monkeypatch):
    scanner = MagicMock(return_value=snapshot("Aphrodite"))
    monkeypatch.setattr("aoz_desktop.core.resource_scanner.scan_resources", scanner)
    assert runner._scan_resources_safe("Aphrodite")
    assert runner._scan_resources_safe("Aphrodite") is None
    assert runner._scan_resources_safe("Hermes", force=True) is None
    assert scanner.call_count == 1
    assert runner._scan_resources_safe("Aphrodite", force=True)
    assert [call[0] for call in runner._device_adapter.mock_calls] == ["capture_screenshot", "capture_screenshot"]
    assert scanner.call_args.kwargs["timeout_s"] == 6.0
    assert scanner.call_args.kwargs["recovery"] is runner._startup_orchestrator._recovery


def test_readonly_capture_only():
    adapter, detector = MagicMock(), MagicMock()
    adapter.capture.return_value = hud_frame("805_all_five")
    detector.detect_state.return_value = (EntryState.MAIN_CITY, .1)
    assert scan_resources(account_id="a", profile_id="p", capture_fn=adapter.capture,
                          recovery=detector)
    assert [call[0] for call in adapter.mock_calls] == ["capture"]


def test_bridge_metadata_and_offline_ownership(storage, runner):
    data = snapshot("Aphrodite")
    normalized = extract_account_resources(data)
    assert normalized["metadata"]["scanned_at"] == "new"
    assert normalized["field_status"]["gold"] == "VALID"
    engine = SimpleNamespace(_runners={"p": runner})
    runner._current_task_key = "busy"
    assert refresh_account_resources("p", "Aphrodite", engine=engine, storage=storage)["status"] == "QUEUED"
    assert refresh_account_resources("foreign", "Aphrodite", engine=engine, storage=storage)["status"] == "ERROR"
    assert refresh_account_resources("p", "missing", engine=engine, storage=storage)["status"] == "ERROR"


def test_bridge_active_idle_runner_forces_refresh(storage, runner):
    runner.request_resource_refresh = MagicMock(return_value={"status": "FRESH"})
    assert refresh_account_resources("p", "Aphrodite", engine=SimpleNamespace(_runners={"p": runner}), storage=storage)["status"] == "FRESH"
    runner.request_resource_refresh.assert_called_once_with("Aphrodite", force=True)


def test_bridge_direct_scan_refuses_when_several_accounts_share_the_phone(storage, monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr("aoz_desktop.bridge.aoz_bridge.DeviceAdapterFactory.create_for_profile", factory)
    assert refresh_account_resources("p", "Aphrodite", engine=None, storage=storage)["status"] == "NOT_READY"
    factory.assert_not_called()


@pytest.fixture
def direct_scan(monkeypatch, storage):
    for name in ("Hermes", "new"):                       # one account on the phone: no doubt whose numbers these are
        account = storage.get_account(name)
        account.profile_id = "other-phone"
        storage.save_account(account)
    adapter = MagicMock()
    frame = np.zeros((822, 400, 3), dtype=np.uint8)
    adapter.capture_screenshot.return_value = frame
    factory = MagicMock(return_value=adapter)
    detector = MagicMock()
    detector.detect_state.return_value = (EntryState.MAIN_CITY, .1)
    scanner = MagicMock(return_value=snapshot("Aphrodite"))
    monkeypatch.setattr("aoz_desktop.bridge.aoz_bridge.DeviceAdapterFactory.create_for_profile", factory)
    monkeypatch.setattr("entry_recovery.EntryRecovery", MagicMock(return_value=detector))
    monkeypatch.setattr("aoz_desktop.core.resource_scanner.scan_resources", scanner)
    return SimpleNamespace(adapter=adapter, frame=frame, factory=factory, detector=detector, scanner=scanner)


@pytest.mark.parametrize("stopped_runner", [False, True])
@pytest.mark.parametrize("state", [EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY])
def test_bridge_direct_scan_persists_real_account(storage, direct_scan, stopped_runner, state):
    direct_scan.detector.detect_state.return_value = (state, .1)
    runner = SimpleNamespace(isRunning=lambda: False)
    engine = SimpleNamespace(_runners={"p": runner}) if stopped_runner else None
    result = refresh_account_resources("p", "Aphrodite", engine=engine, storage=storage)
    assert result["status"] == "SUCCESS"
    assert storage.get_account_resources("Aphrodite")["city_resources"]["gold"] == 3943
    assert storage.get_account_resources("Hermes") is None
    assert [call[0] for call in direct_scan.adapter.mock_calls] == ["connect", "capture_screenshot"]
    assert direct_scan.scanner.call_args.kwargs["screenshot"] is direct_scan.frame
    assert direct_scan.scanner.call_args.kwargs["account_id"] == "Aphrodite"
    assert direct_scan.scanner.call_args.kwargs["timeout_s"] == 6.0


def test_bridge_direct_scan_uses_bound_device(storage, direct_scan):
    from aoz_desktop.core.models import Device
    storage.save_device(Device(device_id="inventory", serial="actual-serial", device_type="PHONE", display_name="phone", profile_id="p"))
    assert refresh_account_resources("p", "Aphrodite", engine=None, storage=storage)["status"] == "SUCCESS"
    assert direct_scan.factory.call_args.args[0].device_id == "actual-serial"
    assert storage.get_profile("p").device_id == "same-phone"


def test_bridge_direct_scan_unknown_entry_does_not_ocr_or_save(storage, direct_scan):
    direct_scan.detector.detect_state.return_value = (EntryState.UNKNOWN, 0)
    result = refresh_account_resources("p", "Aphrodite", engine=None, storage=storage)
    assert result["status"] == "NOT_READY"
    assert "UNKNOWN" in result["message"]
    direct_scan.scanner.assert_not_called()
    assert storage.get_account_resources("Aphrodite") is None


def test_bridge_direct_scan_timeout_retains_snapshot(storage, direct_scan):
    storage.update_account_resources("Aphrodite", snapshot("Aphrodite", 123))
    direct_scan.scanner.return_value = None
    result = refresh_account_resources("p", "Aphrodite", engine=None, storage=storage)
    assert result["status"] == "TIMEOUT"
    assert result["message"] == "Quá thời gian quét tài nguyên (6.0s)"
    assert storage.get_account_resources("Aphrodite")["city_resources"]["gold"] == 123


def test_bridge_direct_scan_connection_error(storage, direct_scan):
    direct_scan.adapter.connect.side_effect = RuntimeError("disconnected")
    assert refresh_account_resources("p", "Aphrodite", engine=None, storage=storage)["status"] == "OFFLINE"
    direct_scan.scanner.assert_not_called()


def test_bridge_failed_connection_retains_snapshot_without_capture(storage, direct_scan):
    storage.update_account_resources("Aphrodite", snapshot("Aphrodite", 123))
    before = storage.get_account_resources("Aphrodite")
    direct_scan.adapter.connect.return_value = False
    assert refresh_account_resources("p", "Aphrodite", engine=None, storage=storage)["status"] == "OFFLINE"
    direct_scan.adapter.capture_screenshot.assert_not_called()
    direct_scan.scanner.assert_not_called()
    assert storage.get_account_resources("Aphrodite") == before


def test_dashboard_bridge_emits_after_direct_scan(storage, direct_scan):
    import json
    from aoz_desktop.bridge.aoz_bridge import DashboardBridge
    from aoz_desktop.services.profile_service import ProfileService
    bridge = DashboardBridge(ProfileService(storage))
    notified = []
    bridge.dashboardUpdated.connect(lambda: notified.append(True))
    assert json.loads(bridge.refresh_account_resources("p", "Aphrodite"))["status"] == "SUCCESS"
    assert notified == [True]


def test_dashboard_totals_count_each_resource_independently(storage):
    from aoz_desktop.bridge.aoz_bridge import build_dashboard_data
    from aoz_desktop.services.profile_service import ProfileService
    service = ProfileService(storage)
    def totals():
        return build_dashboard_data(service)["total_resources"]
    assert totals() == dict(has_data=False, food=None, oil=None, steel=None, mineral=None, gold=None)
    storage.update_account_resources("Aphrodite", snapshot("Aphrodite", 0))
    assert totals() == dict(has_data=True, food=None, oil=None, steel=None, mineral=None, gold=0)
    data = snapshot("Hermes", 10)
    data["city_resources"].update(food=200, oil=0)
    storage.update_account_resources("Hermes", data)
    data = snapshot("new", 5)
    data["city_resources"].update(food=300, steel=40)
    storage.update_account_resources("new", data)
    assert totals() == dict(has_data=True, food=500, oil=0, steel=40, mineral=None, gold=15)
