"""Joining an alliance asked for on the dashboard: recorded pages, the saved wish and the button."""
import json
import os
from types import SimpleNamespace

import cv2
import pytest

import alliance_join as aj
from tests.desktop.test_wall_ui import run_js

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def shot(name, folder="alliance_join"):
    return cv2.imread(os.path.join(FIX, folder, f"{name}.png"))


class Phone:
    """The recorded pages, joined the way the game joins them."""

    def __init__(self, after_search=("found_apply",), after_button="requested"):
        self.pages = {n: shot(n) for n in ("list", "found_join", "found_apply", "requested")}
        self.pages["intro"] = shot("no_alliance_intro", "alliance_guide")
        self.pages["city"] = shot("map", "elite_monster")
        self.pages["member"] = shot("alliance", "elite_monster")
        self.pages["typing"] = shot("typing")
        self.page, self.typed, self.log = "city", "", []
        self.results, self.after_button = list(after_search), after_button

    def capture_game_area(self):
        return self.pages[self.page]

    def click(self, x, y):
        self.log.append((self.page, x, y))
        if self.page == "city":
            self.page = "intro"
        elif self.page == "intro":
            self.page = "list"
        elif self.page == "list" and y < 120 and not self.typed:
            self.page = "typing"
        elif self.page == "typing":
            assert x > 340 and 420 < y < 460                    # OK of the input strip; Enter only starts a new line
            self.page = self.results.pop(0)
        elif self.page == "list" and x > 250 and y > 780:
            self.page = self.after_button
        elif self.page.startswith("found") and x > 300 and 150 < y < 200:
            self.page = self.after_button

    def clear_field(self):
        self.typed = ""

    def android_input_text(self, text):
        self.typed += text

    def confirm_ime(self):
        raise AssertionError("the keyboard was there")

    def send_key(self, key):
        assert key == "{ESC}" and self.page != "city"
        self.page = "city"


def join(phone, tag="", finished=None):
    return aj.AllianceJoin(phone, tag, finish=lambda: (finished if finished is not None else []).append(1) or True,
                           sleep_fn=lambda _s: None, screenshot_dir=os.devnull + "_none").run()


@pytest.fixture(autouse=True)
def no_pictures(monkeypatch):
    monkeypatch.setattr(aj.AllianceJoin, "_save", lambda self, img, name: None)


def test_apply_then_back_to_the_city():
    phone = Phone()
    result = join(phone, "WF3")
    assert (result.state, phone.typed, phone.page) == (aj.REQUESTED, "WF3", "city")


def test_open_alliance_is_joined_and_the_guide_gets_its_turn():
    phone, finished = Phone(["found_join"], "member"), []
    assert join(phone, "VIN", finished).state == aj.JOINED
    assert len(finished) == 2


def test_quick_join_types_nothing():
    phone = Phone(after_button="member")
    assert join(phone).state == aj.JOINED
    assert phone.typed == "" and phone.log[-1][0] == "list"


def test_unknown_alliance_is_reported_and_nothing_is_joined():
    phone = Phone(["list"])                             # the game keeps the old list when nothing was found
    assert join(phone, "XYZ").state == aj.NOT_FOUND
    assert phone.page == "city"
    assert all(y < 120 for page, x, y in phone.log if page == "list")      # only the search was pressed


def test_another_alliance_is_never_taken():
    phone = Phone(["found_join"], "member")
    assert join(phone, "VIP").state == aj.NOT_FOUND
    assert not [1 for page, x, y in phone.log if page == "found_join" and 150 < y < 200]


def test_button_that_does_nothing_is_pressed_twice_only():
    phone = Phone(["found_join"], "found_join")
    assert join(phone, "VIN").state == aj.FAILED
    assert len([1 for page, x, y in phone.log if page == "found_join"]) == 2


def test_row_that_moves_is_not_pressed_at_its_old_place():
    phone = Phone(["list"], "member")
    looks = []
    real = phone.capture_game_area

    def look():
        if phone.page == "list" and phone.typed:
            looks.append(1)
            if len(looks) > 1:
                phone.page = "found_join"                   # the search answers only now: VIN moves up... or stays
        return real()
    phone.capture_game_area = look
    phone.pages["list"] = phone.pages["list"].copy()
    phone.pages["list"][163:251], phone.pages["list"][251:339] = (phone.pages["list"][251:339].copy(),
                                                                  phone.pages["list"][163:251].copy())
    assert join(phone, "VIN").state == aj.JOINED
    assert not [1 for page, x, y in phone.log if page == "list" and y > 120]


def test_ok_of_the_input_strip():
    assert aj.find_input_ok(shot("typing")[39:]) == pytest.approx((363, 401), abs=3)
    for name in ("list", "found_join", "requested"):
        assert aj.find_input_ok(shot(name)[39:]) is None


def test_member_already():
    phone = Phone()
    phone.page = "member"
    assert join(phone, "VIN").state == aj.MEMBER


def test_rows_of_the_list():
    img = shot("list")[39:]
    rows = aj.find_rows(img)
    assert [r.button for r in rows] == [aj.JOIN] * 3 + [aj.APPLY] * 4
    for index, tag in enumerate(["VIN", "Stm", "RAS", "NS2", "WF6", "NC5", "AMI"]):
        assert aj.match_row(img, rows, tag)[0] is rows[index]
    assert aj.match_row(img, rows, "stm")[0] is rows[1]         # typed in small letters, only one such alliance
    assert aj.find_rows(shot("requested")[39:])[0].button == aj.WAITING


# ------------------------------------------------------------------ the saved wish

@pytest.fixture
def service(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.profile_service import ProfileService
    made = ProfileService(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc")))
    profile = made.create_profile("Farm_Phone_01", "PHONE", "abc123")
    made.acc = made.add_farm_account(profile.id, "Lime", "lime", "x").id
    made.record_city_place(made.acc, alliance="")
    return made


def level(service, number):
    acc = service.storage.get_account(service.acc)
    acc.city_level = number
    service.storage.save_account(acc)


def test_wish_waits_for_level_8(service):
    assert service.request_alliance_join(service.acc, "WF3") == ""
    assert service.alliance_join_due(service.acc) is None       # level not read yet
    level(service, 7)
    assert service.alliance_join_due(service.acc) is None
    level(service, 8)
    assert service.alliance_join_due(service.acc)["tag"] == "WF3"


@pytest.mark.parametrize("tag", ["WF", "WF33", "W 3", "Wđ3", "a;b"])
def test_only_three_plain_characters(service, tag):
    assert service.request_alliance_join(service.acc, tag)
    assert service.storage.get_account(service.acc).alliance_join is None


def test_approval_is_seen_at_the_first_reading(service):
    level(service, 9)
    service.request_alliance_join(service.acc, "WF3")
    wish = service.alliance_join_due(service.acc)
    assert service.note_alliance_join(service.acc, wish, "REQUESTED", "x") == "REQUESTED"
    assert service.alliance_join_due(service.acc) is None       # not asked for twice
    service.record_city_place(service.acc, alliance="")
    assert service.storage.get_account(service.acc).alliance_join["state"] == "REQUESTED"
    service.record_city_place(service.acc, alliance="WF3")
    acc = service.storage.get_account(service.acc)
    assert (acc.alliance, acc.alliance_join) == ("WF3", None)


def test_failures_are_tried_three_times_and_not_found_once(service):
    level(service, 9)
    for state, saved in (("FAILED", ["PENDING", "PENDING", "FAILED"]), ("NOT_FOUND", ["NOT_FOUND"])):
        service.request_alliance_join(service.acc, "WF3")
        for expected in saved:
            wish = service.alliance_join_due(service.acc)
            assert service.note_alliance_join(service.acc, wish, state, "x") == expected
        assert service.alliance_join_due(service.acc) is None


def test_a_wish_changed_meanwhile_is_kept(service):
    level(service, 9)
    service.request_alliance_join(service.acc, "WF3", now=1)
    wish = service.alliance_join_due(service.acc)
    service.request_alliance_join(service.acc, "VIN", now=2)
    service.note_alliance_join(service.acc, wish, "NOT_FOUND", "x")
    assert service.alliance_join_due(service.acc)["tag"] == "VIN"


def test_name_after_joining(service):
    level(service, 9)
    service.request_alliance_join(service.acc, "WF3")
    service.note_alliance_join(service.acc, service.alliance_join_due(service.acc), "JOINED", "x")
    assert service.storage.get_account(service.acc).alliance == "WF3"
    assert service.request_alliance_join(service.acc, "VIN")     # refused: already in one
    for state in ("JOINED", "MEMBER"):
        acc = service.storage.get_account(service.acc)
        acc.alliance = ""
        service.storage.save_account(acc)
        service.request_alliance_join(service.acc, "VIN" if state == "MEMBER" else "")
        service.note_alliance_join(service.acc, service.alliance_join_due(service.acc), state, "x")
        acc = service.storage.get_account(service.acc)
        assert acc.alliance is None and acc.alliance_join["state"] == "JOINED"
        service.record_city_place(service.acc, alliance="AZc")
        acc = service.storage.get_account(service.acc)
        assert (acc.alliance, acc.alliance_join) == ("AZc", None)


# ------------------------------------------------------------------ the run

def runner(service, monkeypatch, result):
    import threading
    import entry_recovery
    from aoz_desktop.runtime.engine import ProfileRunner
    calls, emitted = [], []
    monkeypatch.setattr(entry_recovery, "EntryRecovery", lambda *a, **k: SimpleNamespace(
        safe_return_to_target=lambda **kw: (True, None, "")))

    class Fake:
        def __init__(self, adapter, tag, **kw):
            calls.append(tag)

        def run(self):
            if isinstance(result, Exception):
                raise result
            return result
    monkeypatch.setattr(aj, "AllianceJoin", Fake)
    run = ProfileRunner.__new__(ProfileRunner)
    run.__dict__.update(profile_service=service, _stop_event=threading.Event(), _device_adapter=object(), profile_id="p")
    run._emit = lambda *a: emitted.append(a)
    return run, calls, emitted


def test_engine_joins_once_and_saves_the_answer(service, monkeypatch):
    level(service, 9)
    service.request_alliance_join(service.acc, "WF3")
    run, calls, emitted = runner(service, monkeypatch, aj.JoinResult(aj.NOT_FOUND, "Không tìm thấy liên minh WF3"))
    for _ in range(2):
        run._run_alliance_join(SimpleNamespace(status="RUNNING"), service.acc)
    assert calls == ["WF3"]
    assert service.storage.get_account(service.acc).alliance_join["state"] == "NOT_FOUND"
    assert ("resources_updated", "p", service.acc) in emitted


def test_engine_survives_an_error_and_keeps_the_wish_on_stop(service, monkeypatch):
    level(service, 9)
    service.request_alliance_join(service.acc, "WF3")
    run, _, _ = runner(service, monkeypatch, RuntimeError("adb"))
    run._run_alliance_join(SimpleNamespace(status="RUNNING"), service.acc)
    assert service.storage.get_account(service.acc).alliance_join["tries"] == 1
    run, _, _ = runner(service, monkeypatch, InterruptedError())
    run._run_alliance_join(SimpleNamespace(status="RUNNING"), service.acc)
    assert service.storage.get_account(service.acc).alliance_join["tries"] == 1


# ------------------------------------------------------------------ the dashboard

def test_bridge(service):
    from aoz_desktop.bridge.aoz_bridge import DashboardBridge
    bridge = DashboardBridge(service)
    assert json.loads(bridge.joinAlliance(service.acc, "WF3"))["success"]
    assert "3 ký tự" in json.loads(bridge.joinAlliance(service.acc, "WF"))["error"]
    account = json.loads(bridge.getDashboardData())["rows"][0]["accounts"][0]
    assert account["alliance_join"]["tag"] == "WF3"
    assert json.loads(bridge.cancelJoinAlliance(service.acc))["success"]
    assert service.storage.get_account(service.acc).alliance_join is None


def test_button_of_each_state():
    got = run_js("""
      const p={id:'p'}, a=(x)=>({id:'1',name:'Lime',alliance:'',city_level:9,...x});
      const html=(x)=>app.allianceHtml(a(x),'-',p), j=(state,tag='WF3')=>({alliance_join:{state,tag,tries:3,message:'m<'}});
      say([html({}),html(j('PENDING')),html(j('PENDING','')),html({...j('PENDING'),city_level:5}),html(j('REQUESTED')),
           html(j('NOT_FOUND')),html(j('FAILED')),html({...j('JOINED',''),alliance:null}),html({alliance:'WF3'}),html({alliance:null})])""")
    texts = [h.split(">")[1].split("<")[0] if ">" in h else h for h in got]
    assert texts == ["Gia nhập", "Sẽ vào WF3", "Sẽ vào nhanh", "Chờ cấp 8: WF3", "Chờ duyệt WF3", "Không có WF3", "Chưa vào được",
                     "Đã vào", "WF3", "-"]
    assert all('data-act="join"' in h for h in got[:7]) and not any("data-act" in h for h in got[7:])
    assert "m<" not in got[6]


def test_level_is_the_same_on_both_sides():
    from aoz_desktop.services.profile_service import ProfileService
    assert run_js("say(app.JOIN_LEVEL)") == ProfileService.ALLIANCE_JOIN_LEVEL
