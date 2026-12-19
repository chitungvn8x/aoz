"""Offline resource scanning, ownership, deadlines, and non-preemption gates."""
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from resource_scanner import RESOURCE_ROIS, parse_resource_value, resource_roi, scan_resources
from entry_recovery import EntryState
from aoz_desktop.core.models import FarmAccount, Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.bridge.aoz_bridge import extract_account_resources, refresh_account_resources


@pytest.mark.parametrize("text,expected", [
    ("558,0K", 558000), ("3.0M", 3000000), ("1570.7k", 1570700),
    ("3943", 3943), ("666", 666), ("429.1K", 429100), ("1,0m", 1000000),
    ("59.2k", 59200), ("12,345", 12345), ("12.345", 12345), ("0", 0),
    (" 3.0 M ", 3000000), ("", None), ("garbage", None), ("-4", None),
    ("1.2.3k", None), ("1B", None), ("3.5Tr", None), ("12foo34", None),
    # OCR dropped the HUD decimal point: K/M values always carry one decimal.
    ("12M", 1200000), ("114M", 11400000), ("4783K", 478300), ("5M", 5000000),
])
def test_numeric_parser(text, expected):
    assert parse_resource_value(text) == expected


@pytest.mark.parametrize("height", [652, 822])
def test_top_anchor_and_uranium_exclusion(height):
    assert set(RESOURCE_ROIS) == {"gold", "food", "oil", "steel", "mineral"}
    for name, (x1, y1, x2, y2) in RESOURCE_ROIS.items():
        assert resource_roi(name, 400, height) == ((x1, y1), (x2, y2))
        assert x2 <= 340  # uranium text starts at ~353


def scan(state=EntryState.MAIN_CITY, texts=None, **kwargs):
    reader = MagicMock()
    reader.readtext.side_effect = texts or [["3943"], ["558,0K"], ["3.0M"], ["1570.7k"], ["429.1K"]]
    recovery = MagicMock()
    recovery.detect_state.return_value = (state, .1)
    result = scan_resources(np.zeros((822, 400, 3), dtype=np.uint8), account_id="a", profile_id="p",
                            reader=reader, recovery=recovery, **({"city_level": 20} | kwargs))
    return result, reader


@pytest.mark.parametrize("state", [EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY])
def test_entry_allowed(state):
    result, reader = scan(state)
    assert result["city_resources"] == dict(gold=3943, food=558000, oil=3000000, steel=1570700, mineral=429100)
    assert result["metadata"]["entry_state"] in ("MAIN_CITY", "WORLD_MAP")
    assert reader.readtext.call_count == 5


def test_unknown_entry_blocks_ocr():
    result, reader = scan(EntryState.UNKNOWN)
    assert result is None
    reader.readtext.assert_not_called()


def test_not_unlocked_is_none_and_does_not_ocr_background():
    result, reader = scan(city_level=2)
    assert result["city_resources"]["steel"] is None
    assert result["city_resources"]["mineral"] is None
    assert result["field_status"]["steel"] == "NOT_UNLOCKED"
    assert result["metadata"]["status"] == "FRESH"
    assert reader.readtext.call_count == 3


def test_hud_badge_level_never_marks_fields_locked():
    # The HUD "Lv.0" badge label is not the city level; steel/mineral are still read.
    result, reader = scan(city_level=None)
    assert reader.readtext.call_count == 5
    assert result["field_status"]["steel"] == "VALID"
    assert result["field_status"]["mineral"] == "VALID"


def test_worker_uses_caller_viewport_insets():
    import roi_adapter
    roi_adapter.set_viewport_insets(844, 40, 0)
    try:
        reader = MagicMock()
        reader.readtext.return_value = ["1"]
        recovery = MagicMock()
        recovery.detect_state.return_value = (EntryState.MAIN_CITY, .1)
        frame = np.zeros((844, 400, 3), dtype=np.uint8)
        assert scan_resources(frame, account_id="a", profile_id="p", reader=reader, recovery=recovery, city_level=20)
        heights = {call.args[0].shape[0] for call in reader.readtext.call_args_list}
        assert heights == {18 * 3}
        # boxes were shifted by the caller's 40px inset, not the legacy 39
        assert resource_roi("food", 400, 844) == ((125, 72), (168, 90))
    finally:
        roi_adapter.clear_viewport_insets()


def test_unknown_is_none_without_proof_of_lock():
    result, _ = scan(texts=[["3943"], ["?"], ["3.0M"], [], []])
    assert result["city_resources"]["food"] is None
    assert result["field_status"]["steel"] == "UNKNOWN"
    assert result["metadata"]["status"] == "PARTIAL"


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


def test_default_deadline_allows_ocr_beyond_three_seconds():
    reader = MagicMock()
    first_read = True

    def readtext(*args, **kwargs):
        nonlocal first_read
        if first_read:
            first_read = False
            time.sleep(3.1)
        return ["123"]

    reader.readtext.side_effect = readtext
    recovery = MagicMock()
    recovery.detect_state.return_value = (EntryState.MAIN_CITY, .1)
    result = scan_resources(np.zeros((822, 400, 3), dtype=np.uint8),
                            account_id="a", profile_id="p", reader=reader,
                            recovery=recovery, city_level=20)
    assert result is not None
    assert result["city_resources"] == dict.fromkeys(RESOURCE_ROIS, 123)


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
    obj._current_account_id = "Aphrodite"
    obj._device_adapter = MagicMock()
    obj.isRunning = lambda: True
    return obj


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
    runner._scan_resources_safe = MagicMock()
    assert runner._execute_single_task_with_recovery(runner.profile_service.get_profile("p"), "Aphrodite", "s", 0, "gather_task")
    runner._scan_resources_safe.assert_called_once_with("Aphrodite", force=False)


def test_successful_switch_scans_target_account(runner, monkeypatch):
    runner.profile_service.storage.get_account_password = lambda _: "test"
    runner.profile_service.update_profile = MagicMock()
    switch = MagicMock()
    switch.run.return_value = SimpleNamespace(success=True)
    monkeypatch.setattr("switch_account_task.SwitchAccountTask", MagicMock(return_value=switch))
    runner._scan_resources_safe = MagicMock()
    assert runner._switch_to_account_if_needed(runner.profile_service.get_profile("p"), "Hermes")
    assert runner._current_account_id == "Hermes"
    runner._scan_resources_safe.assert_called_once_with("Hermes", force=False)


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
    adapter, detector, reader = MagicMock(), MagicMock(), MagicMock()
    adapter.capture.return_value = np.zeros((822, 400, 3), dtype=np.uint8)
    detector.detect_state.return_value = (EntryState.MAIN_CITY, .1)
    reader.readtext.return_value = ["666"]
    assert scan_resources(account_id="a", profile_id="p", capture_fn=adapter.capture,
                          recovery=detector, reader=reader, city_level=20)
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


@pytest.fixture
def direct_scan(monkeypatch):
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
