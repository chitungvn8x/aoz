"""Farm_Phone_05, 2027-01-01: the guide after joining an alliance, and waiting for a fleet behind a window."""
import glob
import os

import cv2
import numpy as np
import pytest

import alliance_guide as guide
import elite_monster
from entry_recovery import EntryRecovery, EntryState
from fleet_tracker import FleetTracker
from monster_task import MonsterConfig, MonsterTask

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIX = os.path.join(ROOT, "tests", "desktop", "fixtures")


def shot(name):
    return cv2.imread(os.path.join(FIX, "alliance_guide", f"{name}.png"))


class Phone:
    """Walks through the recorded pages; any tap beside the hand is ignored, like in the game."""
    NEXT = {"dialog_faded": ("bag_city", (357, 36)), "bag_map": ("tab", (179, 801)), "bag_city": ("tab", (179, 801)),
            "tab": ("use", (121, 125)), "use": ("confirm", (136, 216)), "confirm": ("move", (192, 430))}

    def __init__(self, page, esc_works=True):
        self.page, self.taps, self.esc, self.esc_works = page, [], 0, esc_works

    def capture_game_area(self):
        return shot(self.page)

    def click(self, x, y):
        self.taps.append((self.page, x, y))
        if self.page == "move":
            if abs(x - 283) < 15 and abs(y - 343) < 20:
                self.page = "after"
            return
        target = self.NEXT.get(self.page)
        if target and abs(x - target[1][0]) < 25 and abs(y - target[1][1]) < 14:
            self.page = target[0]

    def android_keyevent(self, _code):
        self.esc += 1
        if self.page == "move" and self.esc_works:
            self.page = "after"

    def send_key(self, _key):
        self.android_keyevent(4)


def recovery(phone):
    return EntryRecovery(adapter=phone, pattern_dir=os.path.join(ROOT, "patterns"),
                         capture_fn=phone.capture_game_area, sleep_fn=lambda _s: None)


@pytest.mark.parametrize("page,step", [("bag_map", "bag"), ("bag_city", "bag"), ("tab", "tab"), ("use", "use"),
                                       ("confirm", "confirm")])
def test_every_hand_of_the_guide_is_found(page, step):
    assert guide.find_step(shot(page))[0] == step
    assert guide.find_move_cancel(shot(page)) is None


def test_move_mode_is_found_and_the_normal_city_is_not_the_guide():
    assert guide.find_move_cancel(shot("move")) is not None
    for page in ("after", "dialog_faded", "no_alliance", "grass_map", "first_kill"):
        assert not guide.is_shown(shot(page))


@pytest.mark.parametrize("start", ["dialog_faded", "bag_map", "tab"])
def test_the_guide_is_played_to_its_end_without_moving_the_city(start):
    phone = Phone(start)
    shown = shot(start)
    rec = recovery(phone)
    assert rec.handle_character_dialog(shown) if start == "dialog_faded" else rec.handle_alliance_guide(shown)
    assert phone.page == "after" and phone.esc == 1
    assert not [t for t in phone.taps if t[0] == "move"]


def test_cancel_button_when_esc_does_not_leave_the_move():
    phone = Phone("move", esc_works=False)
    assert recovery(phone).handle_alliance_guide(shot("move"))
    assert phone.page == "after"


def test_use_is_only_tapped_on_the_move_item_and_confirm_only_after_it():
    other = shot("use")
    other[155:215, 90:215] = 30                                  # another item stands there
    phone = Phone("use")
    phone.capture_game_area = lambda: other
    assert not recovery(phone).handle_alliance_guide(other)
    assert not recovery(Phone("confirm")).handle_alliance_guide(shot("confirm"))
    assert phone.taps == []


def test_city_under_the_guide_is_not_a_clean_city():
    rec = recovery(Phone("bag_city"))
    assert rec.is_modal_container_confirmed(shot("bag_city")) == (True, "ALLIANCE_GUIDE")
    assert rec.detect_state(shot("after"))[0] == EntryState.MAIN_CITY


def test_map_task_plays_the_guide_first():
    phone = Phone("bag_map")
    ok, state, _ = recovery(phone).safe_return_to_target(EntryState.MAIN_CITY, max_steps=4)
    assert ok and state == EntryState.MAIN_CITY and phone.page == "after"


def test_faded_skip_is_not_seen_elsewhere():
    assert guide.find_faded_skip(shot("dialog_faded")) is not None
    for page in ("bag_map", "tab", "use", "confirm", "move", "after", "no_alliance", "first_kill", "grass_map"):
        assert guide.find_faded_skip(shot(page)) is None


@pytest.mark.parametrize("page", ["no_alliance", "no_alliance_intro"])
def test_account_without_alliance_ends_the_super_monster_at_once(page):
    phone = Phone(page)
    result = elite_monster.EliteMonster(phone, sleep_fn=lambda _s: None)._play()
    assert result == (False, elite_monster.NO_ALLIANCE)
    assert phone.taps == []


def test_pages_of_an_account_without_alliance_are_closed_down_to_the_map():
    """Left open, they kept the vehicles of the city from being counted (farm, 2027-01-02)."""
    pages = [shot("no_alliance_intro"), shot("no_alliance"),
             cv2.imread(os.path.join(FIX, "elite_monster", "map.png"))]
    keys = []

    class Layers:
        def capture_game_area(self):
            return pages[len(keys)]

        def send_key(self, key):
            keys.append(key)

        def click(self, *_a):
            raise AssertionError("nothing may be tapped here")

    elite_monster.EliteMonster(Layers(), sleep_fn=lambda _s: None).leave()
    assert keys == ["{ESC}"] * 2


# ------------------------------------------------------------------ waiting for a fleet

def test_green_grass_is_not_a_march():
    assert FleetTracker().count_active_fleets(shot("grass_map")) == 0


def test_real_march_rows_still_count():
    assert FleetTracker().detect_visible_bars(cv2.imread(os.path.join(FIX, "elite_monster", "map.png"))) == 2


def _monster(phone, monkeypatch):
    task = MonsterTask(phone, MonsterConfig())
    monkeypatch.setattr("monster_task.time.sleep", lambda _s: None)
    return task


def test_first_kill_window_is_closed_while_waiting(monkeypatch):
    phone = Phone("first_kill")
    task = _monster(phone, monkeypatch)
    calls = []
    monkeypatch.setattr(task, "_ensure_world_map", lambda: calls.append(1) or (True, None))
    task._uncover_map(shot("first_kill"), 0.0)
    assert calls == [1]
    monkeypatch.undo()
    assert recovery(phone).handle_rating_popup(shot("first_kill"))
    assert abs(phone.taps[0][1] - 120) < 40 and abs(phone.taps[0][2] - 567) < 12


def test_unknown_window_gets_ten_seconds_then_esc(monkeypatch, tmp_path):
    from aoz_desktop.core import debug_frames
    monkeypatch.setattr(debug_frames, "_BASE_DIR", str(tmp_path))
    phone = Phone("use")
    task = _monster(phone, monkeypatch)
    calls = []
    monkeypatch.setattr(task, "_ensure_world_map", lambda: calls.append(1) or (False, None))
    task._uncover_map(shot("use"), 5.0)
    assert calls == [] and phone.esc == 0
    task._uncover_map(shot("use"), 11.0)
    assert calls == [1] and phone.esc == 1
    assert glob.glob(str(tmp_path / "**" / "*map_covered*"), recursive=True)


def test_wait_reports_how_long_the_map_is_covered(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("fleet_tracker.time.time", lambda: now[0])
    seen = []
    tracker = FleetTracker()
    monkeypatch.setattr(tracker, "count_active_fleets", lambda _sc: 0)
    phone = Phone("first_kill")
    ok, count = tracker.wait_for_fleet_return(
        phone, 1, timeout=100, sleep_fn=lambda s: now.__setitem__(0, now[0] + s),
        world_map_check=lambda _sc: len(seen) >= 3, on_covered=lambda _sc, s: seen.append(s))
    assert ok and count == 0 and seen == [0.0, 5.0, 10.0]


def test_skip_button_with_a_bright_map_behind_it():
    """Jackfruit, 2027-01-02: the glass button over the sand of the World Map was not found, the game was restarted."""
    page = shot("dialog_map")
    assert guide.find_faded_skip(page) == (358, 36)
    for other in ("bag_map", "bag_city", "tab", "after", "no_alliance", "grass_map", "first_kill"):
        assert guide.find_skip_letters(shot(other)) is None
