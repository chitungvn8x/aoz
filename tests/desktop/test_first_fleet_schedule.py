"""Auto schedule: wake for the first fleet that is home or the finished construction (user request 2026-12-24)."""
import os
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import build_clock  # noqa: E402
import building_upgrade_task as bu  # noqa: E402
import gather_wake as gw  # noqa: E402
from aoz_desktop.core import task_adapter as ta  # noqa: E402
from fleet_tracker import _is_gathering_status, _parse_bar_timer  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "city_expansion")
H = 3600


def row(text):
    return {"text": text, "seconds": _parse_bar_timer(text), "gathering": _is_gathering_status(text)}


# -- march list ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,kind", [            # all read by OCR on the farm, 2026-12-24
    ("Thu thap (ien hanh) | 09.17.12", gw.GATHERING), ("IThu thap (ien hanh) | 08.54*41", gw.GATHERING),
    ("Tutiap (ien hanh) | 04.13.02", gw.GATHERING), ("Thuutap @ien hanh) | 04.37.56", gw.GATHERING),
    ("Tiu thiap ((Uren duong | 01.16", gw.TRAVELLING), ("Tu | (en dton | 00.17 | tap", gw.TRAVELLING),
    ("Thuthap (enatong | 00*412", gw.TRAVELLING), ("Uhu | (Quay ve) | 14.21 | Miap", gw.RETURNING),
    ("Cong (Quay ve) | 01,04", gw.OTHER), ("(Quay ve) | 01.59 | Cong", gw.OTHER),
    ("(Tien duona | 01.58 | Cone", gw.OTHER), ("Cong (lienducng | 00.43", gw.OTHER),
])
def test_march_kind(text, kind):
    assert gw.march_kind(row(text)) == kind


def test_a_misread_countdown_is_dropped():
    first = [row("Thu thap (Tien hanh) | 03.32.17"), row("Thu thap (Tien hanh) | 09.38")]
    second = [row("Thu thap (Tien hanh) | 03.32.11"), row("Thu thap (Tien hanh) | 09.47.24")]
    assert [r["seconds"] for r in gw.confirm_rows(first, second, 6.0)] == [12731, None]


def test_each_fleet_has_its_own_time():
    rows = [row("Thu thap (Tien hanh) | 03.00.00"), row("Tu thap (Tren duong | 05.00"),
            row("Thu thap (Quay ve) | 02.00"), row("Cong (Quay ve) | 01.00")]
    assert gw.return_times(rows, 0, None, [300] * 4) == [240, 3 * H + 420, 300 + 4 * H + 300 + 120]
    # typed gather time: the travelling fleet is calculated, the one at the mine keeps its real countdown
    assert gw.return_times(rows, 0, 8 * H, [300] * 4) == [240, 3 * H + 420, 300 + 8 * H + 300 + 120]


def test_merge_is_limited_to_ten_minutes_after_the_first():
    assert gw.merge_wakes([]) is None
    assert gw.merge_wakes([1000, 1500, 1590, 2000]) == 1590


def test_waiting_for_arrivals():
    near, far = row("Tu thap (Tren duong | 01.00"), row("Tu thap (Tren duong | 08.00")
    assert gw.arrival_pause([near, far], 180) == 63
    assert gw.arrival_pause([far], 180) is None             # cannot make it within 3 minutes: do not wait
    assert gw.arrival_pause([near], 0) is None
    assert gw.arrival_pause([row("Tu thap (Tren duong")], 180) == 15


# -- adapter: simulated phone ----------------------------------------------------------------------------------

class World:
    """Clock plus fleets: (arrives at the mine, gather seconds, one-way travel)."""

    def __init__(self, monkeypatch, fleets):
        self.now, self.fleets = 1_000_000.0, fleets
        clock = SimpleNamespace(time=lambda: self.now, monotonic=lambda: self.now, perf_counter=lambda: self.now,
                                sleep=lambda s: setattr(self, "now", self.now + s))
        monkeypatch.setattr(ta, "time", clock)
        self.adapter = ta.UnifiedTaskAdapter.__new__(ta.UnifiedTaskAdapter)
        self.adapter._stop_event = self.adapter._cancel_event = SimpleNamespace(is_set=lambda: False)
        self.adapter.device_adapter = SimpleNamespace(capture_game_area=lambda: np.ones((4, 4, 3), np.uint8))
        self.adapter._read_all_march_rows = lambda _img, keep_open=False: self.rows()

    def rows(self):
        self.now += 2                                        # OCR takes a moment
        out = []
        for arrive, gather in self.fleets:
            left = arrive - (self.now - 1_000_000)
            state, left = ("Tren duong", left) if left > 0 else ("Tien hanh", left + gather)
            s = int(left)
            out.append(row(f"Thu thap ({state}) | {s // 3600:02d}.{s % 3600 // 60:02d}.{s % 60:02d}"))
        return out

    def plan(self, sent=0, estimated=None, retries=0, fleet_count=3, existing=None, travel=None, known=None):
        """travel: march times read on the formation screen of the fleets just sent."""
        sent = [{"dispatch_timestamp": self.now, "travel_time": 60} for _ in range(sent)]
        sent += [{"dispatch_timestamp": self.now, "travel_time": t, "travel_read": True} for t in travel or ()]
        got = self.adapter._gather_return_plan(sent, fleet_count, len(self.fleets), estimated, existing, known, retries)
        got["in_s"] = got["next_wake_at"] - 1_000_000 if got["next_wake_at"] else None
        return got


def test_wakes_for_the_first_fleet_not_the_last(monkeypatch):
    # Farm_Phone_04, 10:44: 3h32, 9h38 and 9h47 left; the old schedule woke after 9h47.
    got = World(monkeypatch, [(-1, 12738), (-1, 34709), (-1, 35251)]).plan()
    assert got["in_s"] == pytest.approx(12737 + 60 + 120, abs=5)
    assert got["refill_retry"] is False


def test_fresh_countdowns_replace_the_old_wake(monkeypatch):
    world = World(monkeypatch, [(-1, 9000)] * 3)
    assert world.plan(existing=world.now + 100)["in_s"] == pytest.approx(9180, abs=5)


def test_waits_for_arrival_and_reads_the_real_time(monkeypatch):
    world = World(monkeypatch, [(40, 9 * H), (90, 8 * H), (150, 9 * H)])
    got = world.plan(sent=3)
    assert 150 < world.now - 1_000_000 < 200
    assert got["in_s"] == pytest.approx(90 + 8 * H + 150 + 120, abs=10)


def test_fleet_still_on_the_road_counts_four_hours(monkeypatch):
    world = World(monkeypatch, [(40, 9 * H), (400, 8 * H), (60, 9 * H)])
    got = world.plan(sent=3)
    assert world.now - 1_000_000 < 100                       # no use waiting for the 400s one
    assert got["in_s"] == pytest.approx(400 + 4 * H + 400 + 120, abs=10)


def test_far_mines_are_not_waited_for(monkeypatch):
    # Farm_Phone_03, 2026-12-25: 31:46, 1:07:56 and 1:00:16 to the mines.
    world = World(monkeypatch, [(1906, 9 * H), (4076, 9 * H), (3616, 9 * H)])
    got = world.plan(travel=[1906, 4076, 3616])
    assert world.now - 1_000_000 < 15
    assert got["in_s"] == pytest.approx(2 * 1906 + 4 * H + 120, abs=10)
    assert [f["travel"] for f in got["fleets"]] == [1906, 4076, 3616]


def test_only_the_near_fleets_are_waited_for(monkeypatch):
    world = World(monkeypatch, [(100, 3 * H), (200, 9 * H)])
    got = world.plan(travel=[100, 200], fleet_count=2)
    assert 105 <= world.now - 1_000_000 < 125
    assert got["in_s"] == pytest.approx(100 + 3 * H + 100 + 120, abs=10)       # its own way home, not the longer one


def test_one_far_mine_does_not_delay_later_cycles(monkeypatch):
    """The longest trip ever seen used to be added to every later wake until the app was restarted."""
    world = World(monkeypatch, [(-1, 2 * H), (-1, 5 * H)])
    known = [{"travel": 120, "arrive_at": None, "ends_at": world.now + 2 * H},
             {"travel": 4000, "arrive_at": None, "ends_at": world.now + 5 * H},
             {"travel": 3900, "arrive_at": None, "ends_at": world.now - 4000}]                  # home long ago
    got = world.plan(known=known, fleet_count=2)
    assert got["in_s"] == pytest.approx(2 * H + 120 + 120, abs=10)
    assert [f["travel"] for f in got["fleets"]] == [120, 4000]


def test_fleet_that_arrived_between_two_cycles_keeps_its_trip():
    known = [{"travel": 120, "arrive_at": None, "ends_at": 9000}, {"travel": 1906, "arrive_at": 1500, "ends_at": None}]
    rows = [row("Thu thap (Tien hanh) | 03.00.00"), row("Thu thap (Tien hanh) | 01.56.40")]
    assert gw.trips_of(rows, 2000, known) == [1906, 120]


def test_typed_time_needs_no_waiting(monkeypatch):
    world = World(monkeypatch, [(300, 0), (200, 0), (-1, 7 * H)])
    got = world.plan(sent=2, estimated=8 * H)
    assert world.now - 1_000_000 < 20
    # The older fleet, already at the mine, is home first: the old formula only knew the new ones.
    assert got["in_s"] == pytest.approx(7 * H + 60 + 120, abs=15)


def test_missing_fleets_are_tried_again_twice(monkeypatch):
    world = World(monkeypatch, [(-1, 9 * H), (-1, 9 * H)])
    first = world.plan(retries=0)
    assert first["refill_retry"] and first["in_s"] == pytest.approx(1800, abs=20)
    third = World(monkeypatch, [(-1, 9 * H), (-1, 9 * H)]).plan(retries=2)
    assert not third["refill_retry"] and third["in_s"] == pytest.approx(9 * H + 180, abs=5)


def test_a_list_that_stayed_folded_loses_no_fleet():
    long = [row("Thu thap (Tren duong | 28.49"), row("Thu thap (Tren duong | 59.54"), row("Thu thap (Tren duong | 01.06.35")]
    got = gw.confirm_rows(long, [row("Thu thap (Tren duong | 28.44"), row("Thu thap (Tren duong | 59.49")], 5.0)
    assert [r["seconds"] for r in got] == [1724, 3589, None]
    assert len(gw.return_times(got, 0, None, [None] * 3)) == 3


def test_more_label_is_found_after_folding_again():
    """Live 2026-12-25: the game leaves "1 Nhiều hơn" one row lower after the list was folded."""
    pytest.importorskip("easyocr")
    from fleet_tracker import FleetTracker, read_march_rows
    folded, opened = (cv2.imread(os.path.join(FIX, "..", f"march_list_{n}_note10.png")) for n in ("folded_again", "three"))
    tracker = FleetTracker()
    x, y = tracker.find_list_toggle(folded)
    assert abs(x - 64) <= 4 and abs(y - 247) <= 5
    assert tracker.count_active_fleets(folded) == 3
    assert tracker.find_list_toggle(opened) is None and tracker.detect_more_fleets(opened) == 0
    assert [r["seconds"] for r in read_march_rows(opened)] == [1741, 3606, 3995]


def test_faded_third_row_is_read():
    """Live 2026-12-25: unfolding the list again shows the 3rd fleet half transparent."""
    pytest.importorskip("easyocr")
    from fleet_tracker import FleetTracker, read_march_rows
    img = cv2.imread(os.path.join(FIX, "..", "march_list_faded_row_note10.png"))
    assert [r["seconds"] for r in read_march_rows(img)] == [1485, 3350, 3738]
    x, y = FleetTracker().find_list_toggle(img, expanded=True)
    assert abs(x - 64) <= 4 and abs(y - 247) <= 5
    assert FleetTracker().count_active_fleets(img) == 3


def test_broadcast_over_the_list_is_closed_before_reading(monkeypatch):
    covered = np.zeros((822, 400, 3), np.uint8)
    covered[100:172] = cv2.imread(os.path.join(FIX, "..", "broadcast_note10.png"))
    world = World(monkeypatch, [(-1, 3 * H)])
    phone = SimpleNamespace(frame=covered, taps=[])
    phone.capture_game_area = lambda: phone.frame
    phone.click = lambda x, y: (phone.taps.append((x, y)), setattr(phone, "frame", np.zeros_like(covered)))
    world.adapter.device_adapter = phone
    rows, _ = world.adapter._read_march_rows_now()
    assert len(phone.taps) == 1 and len(rows) == 1


@pytest.mark.parametrize("name,seconds", [("far", 4076), ("near", 44), ("last", 108)])
def test_march_time_on_the_formation_screen(name, seconds):
    pytest.importorskip("easyocr")
    from gather_scheduler import read_formation_travel_time
    img = cv2.imread(os.path.join(FIX, "..", f"formation_{name}_note10.png"))          # the bottom 100 px
    assert read_formation_travel_time(img, default_fallback_seconds=None) == seconds
    assert read_formation_travel_time(img, (333, 71)) == seconds
    assert read_formation_travel_time(np.zeros_like(img)) == 60


@pytest.mark.parametrize("name,seconds,read", [("far", 4076, True), ("near", 44, True), (None, 60, False)])
def test_set_out_keeps_the_march_time_of_a_new_picture(name, seconds, read):
    """The picture handed in is older than the ratio steps, so the clock is read from a new one."""
    pytest.importorskip("easyocr")
    import gather_task
    old, new = np.zeros((822, 400, 3), np.uint8), np.zeros((822, 400, 3), np.uint8)
    if name:
        new[-100:] = cv2.imread(os.path.join(FIX, "..", f"formation_{name}_note10.png"))
    task = gather_task.GatherTask.__new__(gather_task.GatherTask)
    task.frames = {"gather_formation": SimpleNamespace(boxes={"set_out": 1}, click_box=lambda *a, **k: True)}
    task.config, task.adapter, task.successful_dispatches = SimpleNamespace(fleet_count=None), None, 0
    task._capture_screenshot = lambda: new
    assert task._click_set_out(old) is True
    assert (task.last_travel_time_seconds, task._travel_time_read) == (seconds, read)


# -- construction time -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,seconds", [
    ("12.00", 720), ("00:00", 0), ("04 02:50", 14570), ("1d 20.14.24", 159264), ("ld 20:14:24", 159264),
    ("Id 20 14 24", 159264), ("2d15:24:10", 228250), ("107.52.23", None), ("25:00:00", None), ("12", None), ("", None),
])
def test_parse_clock(text, seconds):
    assert build_clock.parse_clock(text) == seconds


class Texts:
    def __init__(self, *texts):
        self.texts = list(texts)

    def readtext(self, _img, detail=0):
        return [self.texts.pop(0)]


def test_two_readings_must_agree():
    img = np.zeros((844, 400, 3), np.uint8)
    assert build_clock.read_upgrade_clock(img, 302, 816, Texts("04.02.50", "02.50", "04 02 50")) == 14570
    assert build_clock.read_upgrade_clock(img, 302, 816, Texts("04.02.50", "02.50", "")) is None
    line = "Chu thanh Lv. 5 dang duoc thang cap Thoi gian con Iai: 01.34.36"
    assert build_clock.read_team_clock(img, Texts(line, line, "x")) == 5676
    assert build_clock.read_team_clock(img, Texts("01.34.36", "01.34.36", "01.34.36")) is None   # another panel


@pytest.mark.parametrize("name,seconds", [
    ("up_days_note10.jpg", 4 * 86400 + 13 * H + 13 * 60 + 45),
    ("up_paid.jpg", 720), ("up_free.jpg", 0), ("up_ring.jpg", 463), ("up_forward.jpg", 14570),
    ("up_needs_training.png", 28343), ("team_busy.jpg", 5676), ("team_idle.jpg", None)])
def test_real_screens(name, seconds):
    pytest.importorskip("easyocr")
    img = cv2.imread(os.path.join(FIX, name))
    got = build_clock.read_team_clock(img) if name.startswith("team") else build_clock.read_upgrade_clock(
        img, 302, 794 if "note10" in name else 816)
    assert got == seconds


class Phone:
    """City; a tap on the hammer opens the construction team panel, ESC closes it."""

    def __init__(self, opens=True):
        self.city = cv2.imread(os.path.join(FIX, "city.jpg"))
        self.panel = cv2.imread(os.path.join(FIX, "team_busy.jpg"))
        self.open, self.opens, self.taps, self.escs = False, opens, [], 0

    def capture_game_area(self):
        return (self.panel if self.open else self.city).copy()

    def click(self, x, y):
        self.taps.append((x, y))
        self.open = self.opens

    def press_key(self, _key):
        self.escs += 1
        self.open = False


def building_task(phone):
    return bu.BuildingUpgradeTask(phone, bu.BuildingUpgradeConfig(
        landmark_dir=os.path.join(ROOT, "screenshots", "building_upgrade"),
        zones_config_path=os.path.join(ROOT, "config", "building_zones.json")), sleep_fn=lambda _s: None)


def test_team_panel_is_opened_read_and_closed(monkeypatch):
    from city_expansion_task import find_build_team_icon
    monkeypatch.setattr(build_clock, "read_team_clock", lambda _img: 5676)
    phone = Phone()
    task = building_task(phone)
    task._read_team_panel_time()
    icon = find_build_team_icon(phone.city, .66)
    assert len(phone.taps) == 1 and max(abs(a - b) for a, b in zip(phone.taps[0], icon)) <= 1
    assert phone.escs == 1 and not phone.open
    task._result = bu.BuildingUpgradeResult.QUEUE_BUSY
    task._start_time = bu.time.time()
    task._finalize_run()
    assert task._last_result.next_wake_at == pytest.approx(bu.time.time() + 5676 + 60, abs=5)


def test_no_esc_when_the_panel_did_not_open(monkeypatch):
    """ESC on the open city asks to leave the game."""
    phone = Phone(opens=False)
    task = building_task(phone)
    task._read_team_panel_time()
    assert phone.escs == 0 and task._build_done_at is None


def test_unreadable_panel_is_still_closed(monkeypatch):
    monkeypatch.setattr(build_clock, "read_team_clock", lambda _img: None)
    phone = Phone()
    task = building_task(phone)
    task._read_team_panel_time()
    assert phone.escs == 1 and not phone.open and task._build_done_at is None
