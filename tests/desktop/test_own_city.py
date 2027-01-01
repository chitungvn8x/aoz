"""Coordinates and alliance of the own city, read in game without a tap, and where the dashboard shows them."""
import os

import cv2
import numpy as np
import pytest

import own_city
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from tests.desktop.test_city_level import runner, world_map  # noqa: F401
from tests.desktop.test_scheduler_e2e_mock import orchestration_environment  # noqa: F401
from tests.desktop.test_wall_ui import run_js

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "own_city")


class Reader:
    """Stands in for EasyOCR: says the given texts one after the other."""

    def __init__(self, *texts):
        self.texts = list(texts)

    def readtext(self, img, allowlist=None, detail=1):
        text = self.texts.pop(0)
        return [text] if detail == 0 else [([(0, 0), (9, 0), (9, 9), (0, 9)], text, .9)]


@pytest.fixture
def bar(monkeypatch):
    monkeypatch.setattr("roi_adapter.detect_viewport_insets", lambda img: (0, 0))

    def make(name):
        img = np.zeros((1110, 540, 3), np.uint8)
        y = round(1110 - .2917 * 540 - 20)
        img[y:y + 40] = cv2.imread(os.path.join(FIX, f"bar_{name}.png"))
        return img
    return make


def test_coordinates_need_two_equal_readings(bar):
    assert own_city.read_coords(bar("540_496"), Reader("540", "496")) == (540, 496)
    assert own_city.read_coords(bar("540_496"), Reader("40", "496")) is None
    assert own_city.read_coords(bar("506_589"), Reader("5061", "589")) is None        # seen in a real recording
    assert own_city.read_coords(bar("654_606"), Reader("654", "606")) is None         # the shapes say 651 here
    assert own_city.read_coords(np.zeros((1110, 540, 3), np.uint8), Reader()) is None
    assert own_city.read_coords(None) is None


def test_coordinates_with_the_real_reader(bar):
    pytest.importorskip("easyocr")
    assert own_city.read_coords(bar("540_496")) == (540, 496)


@pytest.mark.parametrize("name,height", [("note_10", 822), ("note_12", 822), ("note_15", 822), ("note_16", 822),
                                         ("note_17", 822), ("s10_10", 844)])
def test_the_own_city_must_stand_in_the_middle(name, height):
    pytest.importorskip("winrt.windows.media.ocr")
    img = world_map(name, height)
    assert own_city.over_own_city(img)
    assert not own_city.over_own_city(np.roll(img, 47, axis=1))         # one tile to the side
    assert not own_city.over_own_city(np.roll(img, 33, axis=0))         # one tile further down
    assert not own_city.over_own_city(np.zeros_like(img))


@pytest.mark.parametrize("text,tag", [("(WAR) Peach", "WAR"), ("[WF0] peach", "WF0"), ("Peach", ""), ("(WARJ Peach", None),
                                      ("WAR) Peach", None), ("(WAR) Pear", None), ("Kiwi", None), ("", None)])
def test_alliance_in_front_of_the_name(text, tag):
    assert own_city.alliance_in(text, "Peach") == tag


def test_alliance_needs_two_equal_readings():
    page = np.zeros((1110, 540, 3), np.uint8)
    box = [(128, 70), (190, 70), (190, 84), (128, 84)]
    read = lambda rows, *texts: own_city.read_alliance(page, rows, "Peach", Reader(*texts))
    assert read([(box, "(WAR) Peach", .4)], "(WAR) Peach", "(WAR) Peach") == "WAR"
    assert read([(box, "(WAR) Peach", .4)], "(WAR) Peach", "(VAR) Peach") is None
    assert read([(box, "Peach", .4)], "Peach", "Peach") == ""
    below = [(x, y + 20) for x, y in box]
    assert read([(below, "ID người sử dụng: 1", .4)], "(WAR) Peach", "(WAR) Peach") == "WAR"    # name line misread
    assert read([(box, "something", .9)]) is None


@pytest.fixture
def service(tmp_path):
    svc = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    svc.pid = svc.create_profile("P", "PHONE", "serial").id
    svc.acc = svc.add_farm_account(svc.pid, "A", "a", "x").id
    svc.get = lambda: svc.storage.get_account(svc.acc)
    return svc


def test_first_reading_counts_and_a_change_must_be_seen_twice(service):
    place = lambda **kw: service.record_city_place(service.acc, now=5.0, **kw)
    assert place(coords=(512, 748)) and (service.get().coord_x, service.get().coord_y, service.get().coords_at) == ("512", "748", 5.0)
    assert not place(coords=(12, 748)) and place(coords=(512, 748))
    assert not place(coords=(12, 748)) and service.get().coord_x == "512"      # the odd one does not add up over time
    assert not place(coords=(600, 700)) and place(coords=(600, 700)) and service.get().coord_x == "600"
    assert place(alliance="WF0") and place(alliance="WFO") and service.get().alliance == "WF0"
    assert not place(alliance="") and place(alliance="") and service.get().alliance == ""
    assert not service.record_city_place("nobody", coords=(1, 2))


def test_typed_coordinates_are_marked_as_typed_and_another_login_forgets_all(service):
    service.record_city_place(service.acc, coords=(512, 748), alliance="WAR", now=5.0)
    service.update_farm_account(service.acc, account_name="B", coord_x="512", coord_y="748")
    assert service.get().coords_at == 5.0                                       # the form sends the old values back
    service.update_farm_account(service.acc, coord_x="1", coord_y="2")
    assert service.get().coords_at == 0.0
    service.update_farm_account(service.acc, username="other", coord_x="1", coord_y="2")
    got = service.get()
    assert (got.coord_x, got.coord_y, got.alliance) == ("", "", None)


def test_dashboard_data_has_the_place(service):
    service.record_city_place(service.acc, coords=(512, 748), alliance="WAR", now=5.0)
    row = build_dashboard_data(service, None, None)["rows"][0]
    for account in (row["accounts"][0], row["account"]):
        assert (account["coord_x"], account["coords_at"], account["alliance"], account["alliance_at"]) == ("512", 5.0, "WAR", 5.0)


def test_position_is_read_once_when_the_map_opens(runner, monkeypatch):  # noqa: F811
    got = []
    runner.profile_service.record_city_place = lambda acc, **kw: got.append((acc, kw)) or True
    monkeypatch.setattr(own_city, "over_own_city", lambda img: img == "home")
    monkeypatch.setattr(own_city, "read_coords", lambda img: (512, 748))
    runner._read_city_position_on_map(runner.account, lambda: "elsewhere")
    assert got == []
    runner._read_city_position_on_map(runner.account, lambda: "home")
    assert got == [(runner.account, {"coords": (512, 748)})] and "resources_updated" in runner.told
    runner._read_city_position_on_map(runner.account, lambda: pytest.fail("read again too soon"))
    runner._place_seen_at, runner._name_read = None, None
    runner._read_city_position_on_map(runner.account, lambda: pytest.fail("name not confirmed"))


def test_a_failed_alliance_reading_changes_nothing(runner, monkeypatch):  # noqa: F811
    got = []
    runner.profile_service.record_city_place = lambda acc, **kw: got.append(kw) or True
    monkeypatch.setattr(own_city, "read_alliance", lambda *a: None)
    runner._note_alliance(runner.account, "img", [], "A")
    monkeypatch.setattr(own_city, "read_alliance", lambda *a: 1 / 0)
    runner._note_alliance(runner.account, "img", [], "A")
    assert got == []
    monkeypatch.setattr(own_city, "read_alliance", lambda *a: "")
    runner._note_alliance(runner.account, "img", [], "A")
    assert got == [{"alliance": ""}]


def test_small_cards_name_the_running_task_not_the_step():
    cards, wait, clock = run_js("""
      const p={...rows[0],state:'running',step:'Bước 2/13',current_script_name:'Mẫu sau',current_task_name:'Đánh quái <b>'};
      say([[app.getCompactCardHtml(p),app.lineHtml(p)],app.shortJob({...rows[0],next_script_name:'Mẫu sau',next_task_name:'Gather'}),app.statusClock(p)])""")
    assert all("<b>Đánh quái &lt;b&gt;</b> · Mẫu sau" in c and "2/13" not in c for c in cards)
    assert wait == "Mẫu sau" and clock == ""


def test_cards_show_alliance_and_coordinates():
    card, lane, none, unread, farm = run_js("""
      const a={id:'1',name:'Lime',coord_x:'512',coord_y:'748',coords_at:1798529102,alliance:'W<R',alliance_at:1798529102};
      const p={...rows[0],accounts:[a]};
      say([app.getCompactCardHtml(p),app.laneHtml(p),app.allianceHtml({alliance:''}),app.allianceHtml({alliance:null}),app.farmRowHtml(p,{...a,alliance:null})])""")
    assert all("W&lt;R" in c and "512 : 748" in c and "Bot đọc trong game" in c for c in (card, lane))
    assert "Không liên minh" in none and unread == "" and "—" in farm
