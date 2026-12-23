"""
2026-12-23: Farm_Phone_05 and 03 ended BLOCKED because the game's guide hand
ignores every other button, and Farm_Phone_04 because the reveal screen of a
new officer hid the recruitment result.
"""

from __future__ import annotations

import os

import cv2
import numpy as np

import officer_recruit_task
from entry_recovery import EntryRecovery, EntryState
from officer_recruit_task import OfficerRecruitTask
from recruit_screens import find_recruit_result_confirm

_HERE = os.path.dirname(__file__)
_PATTERNS = os.path.abspath(os.path.join(_HERE, "..", "..", "patterns"))


def _screen(name=None, x=0, y=0):
    screen = np.full((822, 400, 3), 60, dtype=np.uint8)
    if name:
        crop = cv2.imread(os.path.join(_HERE, "fixtures", name))
        screen[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return screen


class _Game:
    """Shows ``screens[0]``; every tap moves on to the next one."""
    device_type = "PHONE"

    def __init__(self, *screens):
        self.screens = list(screens)
        self.taps = []

    def click(self, x, y):
        self.taps.append((x, y))
        if len(self.screens) > 1:
            self.screens.pop(0)


CITY_LOCKED = _screen("guide_hand_city.png", 120, 350)
OFFICER = _screen("new_officer_bottom.png", 60, 715)
PLAIN = _screen()


def _recovery(monkeypatch, game, states):
    rec = EntryRecovery(adapter=game, pattern_dir=_PATTERNS, sleep_fn=lambda _: None)
    monkeypatch.setattr(rec, "capture_screenshot", lambda: game.screens[0])
    monkeypatch.setattr(rec, "click", game.click)
    monkeypatch.setattr(rec, "detect_state", lambda sc: (states(sc), 0.0))
    return rec


def test_guide_hand_is_located():
    rec = EntryRecovery(adapter=_Game(PLAIN), pattern_dir=_PATTERNS)
    x, y = rec.find_guide_hand(CITY_LOCKED)
    assert abs(x - 187) <= 4 and abs(y - 411) <= 4
    assert rec.find_guide_hand(PLAIN) is None
    assert rec.find_guide_hand(None) is None


def test_toggle_follows_the_hand_when_the_city_ignores_taps(monkeypatch):
    game = _Game(CITY_LOCKED, CITY_LOCKED, PLAIN)
    rec = _recovery(monkeypatch, game, lambda sc: EntryState.MAIN_CITY if sc is CITY_LOCKED else EntryState.UNKNOWN)
    assert not rec.toggle_entry_state(EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY, timeout=1.0)
    assert len(game.taps) == 2 and abs(game.taps[1][0] - 187) <= 4 and abs(game.taps[1][1] - 411) <= 4


DIALOG = cv2.imread(os.path.join(_HERE, "fixtures", "city_expansion", "dialog.jpg"))


def test_dialog_skip_button_is_located():
    rec = EntryRecovery(adapter=_Game(PLAIN), pattern_dir=_PATTERNS)
    x, y = rec.find_dialog_skip(DIALOG)
    assert abs(x - 357) <= 4 and abs(y - 75) <= 4
    assert rec.find_dialog_skip(PLAIN) is None
    assert rec.find_dialog_skip(CITY_LOCKED) is None


def test_locked_city_reaches_the_world_map(monkeypatch):
    """Hand -> dialog 'Bo qua' -> event page, ESC -> city -> world map (as seen on the farm)."""
    page, city, world = _screen(), _screen(), _screen()
    game = _Game(CITY_LOCKED, CITY_LOCKED, DIALOG, page, city, world)
    state = {id(CITY_LOCKED): EntryState.MAIN_CITY, id(city): EntryState.MAIN_CITY, id(world): EntryState.WORLD_MAP_READY}
    rec = _recovery(monkeypatch, game, lambda sc: state.get(id(sc), EntryState.UNKNOWN))
    escapes = []

    def esc():
        escapes.append(game.screens[0] is page)
        game.screens.pop(0)

    monkeypatch.setattr(rec, "press_esc", esc)
    ok, final, _ = rec.safe_return_to_target(EntryState.WORLD_MAP_READY)
    assert ok and final == EntryState.WORLD_MAP_READY
    assert escapes == [True]
    assert abs(game.taps[2][0] - 357) <= 4 and abs(game.taps[2][1] - 75) <= 4


def test_hand_is_not_tapped_when_the_toggle_works(monkeypatch):
    game = _Game(CITY_LOCKED, PLAIN)
    rec = _recovery(monkeypatch, game, lambda sc: EntryState.MAIN_CITY if sc is CITY_LOCKED else EntryState.WORLD_MAP_READY)
    assert rec.toggle_entry_state(EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY, timeout=1.0)
    assert len(game.taps) == 1


def _officer_task(monkeypatch, game, header_on):
    task = OfficerRecruitTask(adapter=game)
    monkeypatch.setattr(officer_recruit_task.time, "sleep", lambda s: None)
    monkeypatch.setattr(task, "_capture", lambda: game.screens[0])
    monkeypatch.setattr(task, "_skip_animation", lambda ss: True)
    monkeypatch.setattr(task, "_detect_frame", lambda name, ss, threshold=None: (
        name == "header_officer_recruit" and ss is header_on, 0.0))
    return task


def test_every_new_officer_is_confirmed(monkeypatch):
    game = _Game(OFFICER, OFFICER, PLAIN)
    task = _officer_task(monkeypatch, game, header_on=PLAIN)
    assert task._confirm_congrats_popup()
    assert len(game.taps) == 2
    assert all(abs(x - 200) <= 4 and abs(y - 771) <= 4 for x, y in game.taps)


def test_without_an_officer_screen_nothing_is_tapped(monkeypatch):
    game = _Game(PLAIN)
    task = _officer_task(monkeypatch, game, header_on=None)
    assert not task._confirm_congrats_popup()
    assert game.taps == []


def test_stuck_officer_screen_is_bounded(monkeypatch):
    game = _Game(OFFICER)
    task = _officer_task(monkeypatch, game, header_on=None)
    monkeypatch.setattr(OfficerRecruitTask, "MAX_NEW_OFFICER_SCREENS", 3)
    assert not task._confirm_congrats_popup()
    assert len(game.taps) <= 3 * 5


# --- "Chuc mung Ngai" result list -------------------------------------------
def _result_screen():
    screen = np.full((844, 400, 3), 25, dtype=np.uint8)
    screen[640:740] = cv2.imread(os.path.join(_HERE, "fixtures", "recruit_result_bottom.png"))
    return screen


RESULT = _result_screen()


def test_result_list_returns_only_the_green_button():
    x, y = find_recruit_result_confirm(RESULT)
    assert abs(x - 296) <= 5 and abs(y - 700) <= 5
    assert find_recruit_result_confirm(OFFICER) is None
    assert find_recruit_result_confirm(PLAIN) is None
    no_green = RESULT.copy()
    no_green[640:740, 200:] = 25
    assert find_recruit_result_confirm(no_green) is None


def test_slow_result_after_new_officers_is_still_confirmed(monkeypatch):
    """Miss Susan: animation, reveal, animation again, then the x10 result list."""
    game = _Game(OFFICER, RESULT, PLAIN)
    task = _officer_task(monkeypatch, game, header_on=None)
    reads = []

    def capture():
        reads.append(1)
        return PLAIN if len(reads) <= 9 or 11 <= len(reads) <= 18 else game.screens[0]

    monkeypatch.setattr(task, "_capture", capture)
    monkeypatch.setattr(task, "_skip_animation", lambda ss: True)
    assert task._confirm_congrats_popup()
    assert [abs(x - 296) <= 5 for x, _ in game.taps] == [False, True]


def test_recovery_closes_a_leftover_result_without_esc(monkeypatch):
    city = _screen()
    game = _Game(RESULT, city)
    rec = _recovery(monkeypatch, game, lambda sc: EntryState.MAIN_CITY if sc is city else EntryState.UNKNOWN)
    monkeypatch.setattr(rec, "press_esc", lambda: (_ for _ in ()).throw(AssertionError("ESC must not be used")))
    ok, final, _ = rec.safe_return_to_target(EntryState.MAIN_CITY)
    assert ok and final == EntryState.MAIN_CITY and len(game.taps) == 1
