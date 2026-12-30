"""An error in a slot must not end the app; the load report adds up."""
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SLOT = """
import sys, logging
sys.path.insert(0, {root!r})
logging.basicConfig(stream=sys.stdout)
from PyQt6.QtCore import QCoreApplication, QTimer
from aoz_desktop.core import crash_guard
if {guard}:
    crash_guard.install({folder!r}); crash_guard.log_qt_messages()
app = QCoreApplication([])
def bad(): raise ValueError("slot broke")
QTimer.singleShot(0, bad)
QTimer.singleShot(50, lambda: (print("still here"), app.quit()))
app.exec()
"""


@pytest.mark.parametrize("guard", [False, True])
def test_error_in_a_slot(guard, tmp_path):
    code = SLOT.format(root=str(ROOT), guard=guard, folder=str(tmp_path))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert ("still here" in out.stdout) is guard         # without the guard PyQt ends the app
    if guard:
        assert out.returncode == 0 and "ValueError: slot broke" in out.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="Windows thread times")
def test_probe_finds_the_busy_thread():
    from aoz_desktop.core import load_probe
    stop = threading.Event()

    def busy_bot_work():
        while not stop.is_set():
            sum(range(2000))
    thread = threading.Thread(target=busy_bot_work, daemon=True)
    thread.start()
    try:
        got = load_probe.measure(1.5)
    finally:
        stop.set()
        thread.join()
    assert got["kinds"][load_probe.REST] > .5
    assert "busy_bot_work" in next(iter(got["places"]))


def test_report_adds_up_and_works_without_the_app():
    import do_may
    base = {"cpu": "X", "cores": 4, "logical": 4, "ram": 8e6, "free": 1e6, "vt": 13e6, "vf": 5e6}
    row = {"n": "python.exe", "m": 1, "v": 500 * 2**20, "g": 0, "a": 1}
    first = {**base, "at": 0, "p": [{**row, "i": 7, "t": 0}]}
    last = {**base, "at": 10, "p": [{**row, "i": 7, "t": 20e7}, {**row, "i": 8, "n": "QtWebEngineProcess.exe", "t": 0, "g": 1, "a": 0}]}
    text = do_may.report(first, last, None)
    assert "50% cả máy" in text and "200%" in text and "AOZ (app và bot)" in text
    assert "CPU (card không được dùng)" in text and "App không trả lời" in text
    assert "80.0%" in do_may.report(first, last, {"kinds": {"a": 8, "b": 2}, "places": {}, "threads": 3})
