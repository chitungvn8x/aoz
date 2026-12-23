import json
import os
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import action_recorder as ar  # noqa: E402


def _reader(got, w=1080, h=2280, path="unused"):
    return ar.AtsLogReader(path, "S10", w, h, lambda *a: got.append(a))


def test_ats_tap_swipe_longpress_key():
    got = []
    r = _reader(got)
    r.handle({"t": 10.0, "serial": "S10", "cmd": "input tap 540 1000", "w": 1080, "h": 2280})
    r.handle({"t": 11.0, "serial": "OTHER", "cmd": "input tap 1 1", "w": 1080, "h": 2280})
    r.handle({"t": 12.0, "serial": "S10", "cmd": "input swipe 100 200 600 900 400", "w": 1080, "h": 2280})
    r.handle({"t": 13.0, "serial": "S10", "cmd": "input swipe 50 60 50 60 1200", "w": 1080, "h": 2280})
    r.handle({"t": 14.0, "serial": "S10", "cmd": "input keyevent 4", "w": 1080, "h": 2280})
    kinds = [g[0] for g in got]
    assert kinds == ["tap", "swipe", "long_press", "key"]
    assert got[0][1] == [(540, 1000)]
    assert got[1][2:4] == (12.0, 12.4)
    assert got[3][4]["key"] == "BACK"
    assert r.lines_seen == 4


def test_ats_scales_when_log_size_differs():
    got = []
    r = _reader(got)
    r.handle({"t": 1.0, "serial": "S10", "cmd": "input tap 720 1520", "w": 1440, "h": 3040})
    assert got[0][1] == [(540, 1140)]


def test_ats_motionevent_gesture():
    got = []
    r = _reader(got)
    for t, cmd in [(1.0, "DOWN 100 100"), (1.1, "MOVE 300 100"), (1.3, "UP 500 100")]:
        r.handle({"t": t, "serial": "S10", "cmd": f"input motionevent {cmd}", "w": 1080, "h": 2280})
    assert got[0][0] == "swipe" and got[0][1][0] == (100, 100) and got[0][1][-1] == (500, 100)


def test_ats_tails_only_new_lines(tmp_path):
    log = tmp_path / "ev.jsonl"
    log.write_text(json.dumps({"t": 1, "serial": "S10", "cmd": "input tap 1 1"}) + "\n", encoding="utf-8")
    got = []
    r = _reader(got, path=str(log))
    r.start()
    time.sleep(0.3)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": 2, "serial": "S10", "cmd": "input tap 5 6", "w": 1080, "h": 2280}) + "\n")
    deadline = time.time() + 3
    while not got and time.time() < deadline:
        time.sleep(0.05)
    r.stop_evt.set()
    assert [g[1] for g in got] == [[(5, 6)]]


class _FakeGrabber:
    def __init__(self):
        self.cond = threading.Condition()
        self.buf = []


def test_keyframes_saved_on_stable_change(tmp_path):
    g = _FakeGrabber()
    ks = ar.KeyframeSaver(g, str(tmp_path / "kf"), t0=0.0, interval=0.02)
    black = np.zeros((228, 108, 3), np.uint8)
    white = np.full((228, 108, 3), 255, np.uint8)
    g.buf.append(ar.Frame(1.0, black))
    ks.start()
    time.sleep(0.15)
    g.buf.append(ar.Frame(2.0, white))
    time.sleep(0.2)
    ks.stop_evt.set()
    ks.join(1)
    assert len(ks.items) == 2
    assert os.path.exists(tmp_path / "kf" / "K0002.png")


def test_stream_restarts_when_it_stalls(monkeypatch):
    """Luong treo (khong gui gi, khong dong pipe) phai bi giet va mo lai."""
    real_popen = ar.subprocess.Popen
    started = []

    def fake_popen(cmd, **kw):
        started.append(cmd)
        return real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kw)

    monkeypatch.setattr(ar.subprocess, "Popen", fake_popen)

    class _Adb:
        base = ["adb"]

    g = ar.StreamGrabber(_Adb(), "ffmpeg", 1080, 2280, 540)
    g.stall_s = 0.5
    g.start()
    deadline = time.time() + 10
    while g.restarts < 2 and time.time() < deadline:
        time.sleep(0.05)
    g.stop()
    g.join(5)
    assert g.restarts >= 2 and len(g.stalls) >= 2
    assert not g.is_alive()
