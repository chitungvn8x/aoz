"""Dien thoai noi qua wifi van la may cu: nhan theo so may that, khong theo IP (IP co the doi chu)."""
import json
import os
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import phone_farm_adapter as pfa  # noqa: E402
import wifi_devices as wd  # noqa: E402
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService  # noqa: E402

PHONE, OTHER, ADDR = "24aaaa000001", "24bbbb000002", "192.168.1.50:5555"


class Adb:
    """adb gia: may nao dang o dia chi nao, may nao cam cap."""

    def __init__(self):
        self.at = {ADDR: PHONE}
        self.usb = {5037: [], 5038: []}
        self.linked = {5037: [], 5038: []}
        self.authorized, self.calls = True, []

    def run(self, cmd, **kw):
        port, args = int(cmd[2]), cmd[3:]
        self.calls.append(args)
        out, code = self.answer(port, args)
        text = kw.get("text")
        out, err = (out, "") if code == 0 else ("", out)
        return SimpleNamespace(returncode=code, stdout=out if text else out.encode(), stderr=err if text else err.encode())

    def answer(self, port, args):
        if args[0] == "devices":
            return "List of devices attached\n" + "".join(
                f"{s}\tdevice\n" for s in self.usb[port] + self.linked[port]), 0
        if args[0] == "connect":
            if args[1] not in self.at:
                return "cannot connect", 0
            if args[1] not in self.linked[port]:
                self.linked[port].append(args[1])
            return f"connected to {args[1]}", 0
        if args[0] == "disconnect":
            self.linked[port] = [a for a in self.linked[port] if a != args[1]]
            return "disconnected", 0
        if args[0] == "pair":
            return ("Successfully paired" if args[2] == "123456" else "Failed: wrong code"), 0
        if args[0] == "-s":
            name, rest = args[1], args[2:]
            if name not in self.usb[port] + self.linked[port]:
                return f"error: device '{name}' not found", 1
            if rest[:1] == ["tcpip"]:
                return "restarting in TCP mode port: 5555", 0
            if "ro.serialno" in rest:
                return (self.at.get(name, name) if self.authorized else "error: device unauthorized."), 0
            if "ro.product.model" in rest:
                return "SM-N975F", 0
            if "wlan0" in rest:
                return "    inet 192.168.1.50/24 brd 192.168.1.255 scope global wlan0", 0
            return "SM-N975F\nPhysical size: 1440x3040\nOverride size: 540x1110\nOverride density: 160", 0
        return "", 0


@pytest.fixture
def adb(monkeypatch, tmp_path):
    fake = Adb()
    monkeypatch.setattr(wd, "STORE", str(tmp_path / "wifi.json"))
    monkeypatch.setattr(wd, "_LAST_TRY", {})
    monkeypatch.setattr(wd.time, "sleep", lambda s: None)
    monkeypatch.setattr(wd, "_is_open", lambda host, port=5555, timeout=0: f"{host}:{port}" in fake.at)
    monkeypatch.setattr(subprocess, "run", fake.run)
    monkeypatch.setattr(pfa.PhoneFarmAdapter, "_PORT_CACHE", {})
    monkeypatch.setattr(pfa.PhoneFarmAdapter, "_TRANSPORT_CACHE", {})
    monkeypatch.setattr(pfa.os.path, "exists", lambda p: True)
    return fake


def service():
    s = DeviceDiscoveryService()
    s._adb_path = "adb"
    return s


def test_cable_then_wifi_keeps_the_same_phone(adb):
    adb.usb[5038] = [PHONE]
    assert wd.enable_from_usb("adb", PHONE)["address"] == ADDR
    assert service()._check_adb_state(PHONE) == "device"
    phone = pfa.PhoneFarmAdapter(PHONE, adb_path="adb")
    phone.discover_port()
    assert phone.transport == PHONE                          # con cap thi dung cap
    adb.usb[5038] = []                                       # rut cap giua chung: lenh ke tiep tu sang wifi
    assert phone._run_adb_cmd(["shell", "x"]).returncode == 0 and phone.transport == ADDR
    found = service().discover_phone_devices()
    assert [(d.serial, d.resolution, d.metadata["wifi"]) for d in found] == [(PHONE, "540x1110", True)]


def test_address_given_to_another_phone_is_never_used(adb):
    wd.remember(PHONE, ADDR)
    adb.at[ADDR] = OTHER
    with pytest.raises(wd.WifiError, match="máy khác"):
        wd.connect("adb", ADDR, expect=PHONE)
    adb.linked[5037] = [ADDR]                                # adb tu noi lai vao dung IP cu nhung la may khac
    phone = pfa.PhoneFarmAdapter(PHONE, adb_path="adb")
    with pytest.raises(ConnectionError):
        phone.discover_port()
    assert not [c for c in adb.calls if c[0] == "-s" and "ro.serialno" not in c]


def test_saved_phone_is_reconnected_when_needed(adb):
    wd.remember(PHONE, ADDR)
    assert service()._check_adb_state(PHONE) == "device"
    adb.linked[5037], adb.at = [], {}
    wd._LAST_TRY.clear()
    assert service()._check_adb_state(PHONE) is None and wd.reconnect_missing("adb") == []


def test_scan_brings_back_a_phone_another_program_dropped(adb):
    wd.remember(PHONE, ADDR)
    refused, answer = [1], adb.answer
    adb.answer = lambda port, args: (("failed to connect to " + ADDR, 0) if args[0] == "connect" and refused and refused.pop()
                                     else answer(port, args))
    s = service()
    assert [(d.serial, d.adb_state) for d in s.discover_phone_devices()] == [(PHONE, "device")]
    adb.linked[5037], adb.at = [], {}                        # may tat: khong hien, va khong thu lien tuc
    wd._LAST_TRY.clear()
    assert s.discover_phone_devices() == [] and s.discover_phone_devices() == []


def test_phone_connected_by_hand_is_recognised(adb):
    adb.linked[5037] = [ADDR]
    assert [d.serial for d in service().discover_phone_devices()] == [PHONE]
    assert wd.saved()[PHONE]["address"] == ADDR


def test_unauthorized_phone_is_not_saved(adb):
    adb.authorized = False
    with pytest.raises(wd.WifiError, match="Cho phép"):
        wd.connect("adb", ADDR)
    assert wd.saved() == {} and adb.linked[5037] == []


def test_mdns_name_and_usb_priority():
    name = f"adb-{PHONE}-a1B2c3._adb-tls-connect._tcp"
    assert wd.canonical({name: "device"}) == ({PHONE: "device"}, {PHONE: name})
    assert wd.canonical({name: "device", PHONE: "device"})[1] == {PHONE: PHONE}
    assert wd.canonical({name: "device", PHONE: "unauthorized"})[1] == {PHONE: name}


@pytest.mark.parametrize("bad", ["", "abc", "8.8.8.8:5555", "127.0.0.1:5555", "192.168.1.5:99999", "-s x", "192.168.1.5;rm"])
def test_only_local_addresses(bad):
    with pytest.raises(ValueError):
        wd.parse_address(bad)


def test_pairing_and_search(adb, monkeypatch):
    wd.pair("adb", "192.168.1.50:41234", "123456")
    for code in ("12", "654321"):
        with pytest.raises(wd.WifiError):
            wd.pair("adb", "192.168.1.50:41234", code)
    monkeypatch.setattr(wd, "_local_ips", lambda: ["192.168.1.200"])
    rows = wd.find_in_network("adb", is_open=lambda h: h == "192.168.1.50")
    assert rows == [{"address": ADDR, "serial": ""}] and not adb.linked[5037]


def test_bridge_answers_in_the_background_and_protects_a_running_phone(adb):
    pytest.importorskip("PyQt6")
    from aoz_desktop.bridge.aoz_bridge import ProfileBridge
    done, answers = threading.Event(), []
    running = []
    me = SimpleNamespace(
        discovery_service=service(), engine=SimpleNamespace(is_profile_running=lambda pid: pid in running),
        profile_service=SimpleNamespace(list_profiles=lambda: [SimpleNamespace(id="p3", device_id=PHONE)]),
        wifiFinished=SimpleNamespace(emit=lambda j: (answers.append(json.loads(j)), done.set())))
    me._phone_is_running = lambda s: ProfileBridge._phone_is_running(me, s)
    me._run_wifi_action = lambda *a: ProfileBridge._run_wifi_action(me, *a)
    ask = lambda **r: json.loads(ProfileBridge.wifiAction(me, json.dumps(r)))
    running.append("p3")
    assert not ask(action="usb", serial=PHONE)["started"] and not ask(action="rm")["started"]
    running.clear()
    assert ask(action="connect", address=ADDR)["started"] and done.wait(5)
    assert answers[0]["success"] and answers[0]["wifi"][0]["online"] and answers[0]["wifi"][0]["serial"] == PHONE
