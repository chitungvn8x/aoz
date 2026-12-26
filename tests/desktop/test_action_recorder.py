"""tools/action_recorder: chon may va che do chi ghi click chuot (Note10+)."""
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


def test_clicks_of_the_same_phone_are_kept_whatever_the_link():
    got = []
    reader = ar.AtsLogReader("x", {"10.0.0.2:5555", "HW2"}, 540, 1110, lambda kind, pts, *_: got.append((kind, pts)))
    for serial in ("10.0.0.2:5555", "HW2", "OTHER"):
        reader.handle({"t": 1, "serial": serial, "cmd": "input tap 44 24", "w": 540, "h": 1110})
    assert got == [("tap", [(44, 24)])] * 2
