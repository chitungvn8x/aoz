"""tools/action_recorder: chon may va che do chi ghi click chuot (Note10+)."""
import subprocess
import sys
import types

import pytest

from tools import action_recorder as ar

S10 = "add device 1: /dev/input/event7\n  ABS (0003): ABS_MT_POSITION_X : value 0, min 0, max 4095, fuzz 0\n" \
      "    ABS_MT_POSITION_Y : value 0, min 0, max 4095, fuzz 0\n"


def test_touch_device_is_optional():
    phone = lambda text: types.SimpleNamespace(shell_text=lambda cmd: text)
    assert ar.find_touch_device(phone(S10)) == ("/dev/input/event7", 4095, 4095)
    assert ar.find_touch_device(phone('add device 1: /dev/input/event2\n  name: "wake_gesture"\n')) is None


def test_phone_choice():
    a, b = (5038, "USB1", "S10"), (5037, "10.0.0.2:5555", "Note")
    assert ar.choose_phone([a]) == (5038, "USB1")
    answers = iter(["", "9", "x", "2"])
    assert ar.choose_phone([a, b], ask=lambda _: next(answers)) == (5037, "10.0.0.2:5555")
    with pytest.raises(SystemExit):
        ar.choose_phone([])


def test_slow_wifi_does_not_stop_the_recorder(monkeypatch):
    assert ar.parse_wm_size("Physical size: 1440x3040\nOverride size: 1080x2220") == (1080, 2220)
    assert ar.parse_wm_size("Physical size: 1080x2220") == (1080, 2220)
    assert ar.parse_wm_size("") is None
    rates = [ar.stream_bit_rate(bps, wifi) for bps, wifi in ((20e6, True), (1e6, True), (0, True), (10e6, False), (200e6, False), (0, False))]
    assert rates == [1500000, 600000, 300000, 6000000, 16000000, 2000000]

    def fake(code):
        adb = ar.Adb("adb", 5037, "x")
        adb.popen = lambda *a: subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, bufsize=0)
        return adb
    png, _ = fake("import sys; sys.stdout.buffer.write(b'a' * 200000)").screencap(20)
    assert png == b"a" * 200000
    png, rate = fake("import sys, time; sys.stdout.buffer.write(b'a' * 10000); sys.stdout.flush(); time.sleep(30)").screencap(3)
    assert png is None and 0 < rate < 1e6


def test_clicks_of_the_same_phone_are_kept_whatever_the_link():
    got = []
    reader = ar.AtsLogReader("x", {"10.0.0.2:5555", "HW2"}, 540, 1110, lambda kind, pts, *_: got.append((kind, pts)))
    for serial in ("10.0.0.2:5555", "HW2", "OTHER"):
        reader.handle({"t": 1, "serial": serial, "cmd": "input tap 44 24", "w": 540, "h": 1110})
    assert got == [("tap", [(44, 24)])] * 2
