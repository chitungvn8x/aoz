"""Phone alerts (ntfy): settings, which events reach the phone, retries, bridge wiring."""
import json
import threading
from types import SimpleNamespace

import cv2
import numpy as np
import base64
import pytest

from aoz_desktop.bridge.aoz_bridge import AlertBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services import phone_alert_service as pas
from aoz_desktop.services.phone_alert_service import PhoneAlertService


class Outbox:
    def __init__(self, failures=0):
        self.sent, self.calls, self.failures = [], 0, failures

    def __call__(self, payload):
        self.calls += 1
        if self.calls <= self.failures:
            return False, "offline"
        self.sent.append(payload)
        return True, ""


def make(enabled=True, on_cycle=False, storage=None, failures=0, delays=(0, 0)):
    box = Outbox(failures)
    svc = PhoneAlertService(storage, publish=box, retry_delays=delays)
    if enabled:
        svc.update(True, on_cycle)
    return svc, box


def test_off_by_default_and_sends_nothing():
    svc, box = make(enabled=False)
    assert not svc.profile_blocked("p", "Máy 1", "x")
    assert not svc.send_test()[0]
    assert box.calls == 0 and svc.topic == "" and svc.qr_data_uri() == ""


def test_settings_survive_restart_and_channel_is_kept(tmp_path):
    path = tmp_path / "s.enc"
    svc, _ = make(on_cycle=True, storage=EncryptedLocalStorage(path))
    svc.update(False, True)
    again = PhoneAlertService(EncryptedLocalStorage(path))
    assert (again.enabled, again.on_cycle, again.topic) == (False, True, svc.topic)
    again.update(True, True)
    assert again.topic == svc.topic
    assert svc.topic.encode() not in path.read_bytes()


def test_qr_code_reads_back_as_the_subscribe_link():
    svc, _ = make()
    raw = base64.b64decode(svc.qr_data_uri().split(",", 1)[1])
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    assert cv2.QRCodeDetector().detectAndDecode(img)[0] == svc.subscribe_link()


def test_blocked_phone_is_urgent_with_readable_text():
    svc, box = make()
    assert svc.profile_blocked("p", "Máy 1", "[ERR_DEVICE_CONNECT_RETRY_EXHAUSTED] retry exhausted")
    svc._queue.join()
    msg = box.sent[0]
    assert msg["priority"] == 5 and "Máy 1" in msg["title"]
    assert "Mất kết nối" in msg["message"] and "ERR_" not in msg["message"]


@pytest.mark.parametrize("code", ["MANUAL_LOCK", "ERR_CANCELLED"])
def test_what_the_user_did_is_not_reported(code):
    svc, box = make()
    assert not svc.profile_blocked("p", "Máy 1", f"[{code}] x")
    assert box.calls == 0


def test_same_problem_is_reported_once_per_window(monkeypatch):
    svc, box = make()
    now = [1000.0]
    monkeypatch.setattr(pas.time, "monotonic", lambda: now[0])
    assert svc.profile_blocked("p", "Máy 1", "x")
    assert not svc.profile_blocked("p", "Máy 1", "x")
    assert svc.profile_blocked("q", "Máy 2", "x")
    now[0] += pas.REPEAT_WINDOW_S + 1
    assert svc.profile_blocked("p", "Máy 1", "x")
    svc._queue.join()
    assert len(box.sent) == 3


def test_cycle_message_only_when_asked_and_fatal_is_not_doubled():
    svc, box = make()
    assert not svc.send_alert("CYCLE_COMPLETE", "t", "m")
    svc.update(True, True)
    assert svc.send_alert("CYCLE_COMPLETE", "t", "m")
    assert not svc.send_alert("FATAL", "t", "m")
    svc._queue.join()
    assert len(box.sent) == 1


def test_retries_then_gives_up_and_keeps_working():
    svc, box = make(failures=2)
    svc.profile_blocked("p", "Máy 1", "x")
    svc._queue.join()
    assert box.calls == 3 and len(box.sent) == 1
    svc, box = make(failures=3)
    svc.profile_blocked("p", "Máy 1", "x")
    svc.profile_blocked("p", "Máy 1", "y")
    svc._queue.join()
    assert len(box.sent) == 1 and "y" in box.sent[0]["message"]


class FakeSignal:
    def connect(self, fn):
        self.emit = fn


def bridge_for(svc):
    engine = SimpleNamespace(profile_blocked_alert=FakeSignal())
    profiles = SimpleNamespace(get_profile=lambda pid: SimpleNamespace(name="Máy 1"))
    return AlertBridge(svc, profiles, engine=engine), engine


def test_bridge_forwards_blocked_profiles_and_returns_state():
    svc, box = make(enabled=False)
    bridge, engine = bridge_for(svc)
    assert json.loads(bridge.getAlertSettings())["enabled"] is False
    state = json.loads(bridge.saveAlertSettings(True, False))
    assert state["enabled"] and state["topic"] and state["qr"].startswith("data:image/png")
    engine.profile_blocked_alert.emit("p", "[ERR_GAME_LAUNCH_FAILED] x")
    svc._queue.join()
    assert box.sent[0]["title"].startswith("Máy 1")


def test_bridge_test_button_reports_the_real_failure():
    from PyQt6.QtCore import Qt
    svc, _ = make(failures=99)
    bridge, _ = bridge_for(svc)
    got, done = [], threading.Event()
    bridge.testFinished.connect(lambda s: (got.append(json.loads(s)), done.set()), Qt.ConnectionType.DirectConnection)
    bridge.sendTestAlert()
    assert done.wait(5)
    assert got == [{"success": False, "error": "offline"}]


def test_real_engine_block_reaches_the_phone_and_manual_lock_does_not(tmp_path):
    """Goes through ExecutionEngine's own signal and blocking code."""
    from aoz_desktop.runtime.engine import ExecutionEngine
    from aoz_desktop.services.profile_service import ProfileService
    from aoz_desktop.services.script_service import ScriptService

    storage = EncryptedLocalStorage(tmp_path / "s.enc")
    profiles = ProfileService(storage)
    svc, box = make(storage=storage)
    engine = ExecutionEngine(profile_service=profiles, script_service=ScriptService(storage), telegram_service=svc)
    bridge = AlertBridge(svc, profiles, engine=engine)
    p = profiles.create_profile(name="Máy 1", device_type="PHONE", device_id="serial-1", resolution="1080x2280", dpi=420)
    engine._mark_profile_blocked(p, "tắt tay", error_code="MANUAL_LOCK")
    engine._mark_profile_blocked(p, "hỏng", error_code="ERR_GAME_LAUNCH_FAILED")
    svc._queue.join()
    assert [m["title"] for m in box.sent] == ["Máy 1 đã dừng, cần xử lý"]
    assert bridge is not None
