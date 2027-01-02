"""Monster fleets never exceed the vehicles of the city, read in the quick menu (Mulberry 2027-01-01: 2 set, 1 there)."""
import os
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import entry_recovery
import monster_task as mt
import vehicle_count as vc
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def screen(path, top, height):
    """The saved menu on a screen of the real size."""
    part = cv2.imread(os.path.join(FIX, path))
    img = np.full((height, 400, 3), 60, np.uint8)
    part = part[:height - top]
    img[top:top + part.shape[0], :part.shape[1]] = part
    return img


ONE = cv2.imread(os.path.join(FIX, "farm_0101", "drawer_open.jpg"))          # Blackberry: "Xưởng xe", "VIP7" locked
THREE = screen("troop_check/menu_3_note10.jpg", 140, 822)
FOUR = screen("troop_check/menu_4_s10.png", 170, 844)


def paint(img, card, source):
    """Card ``card`` of ``img`` replaced by card ``source`` of ONE."""
    out, y = img.copy(), 549
    xs = vc._CARDS_X
    out[y + 30:y + 112, xs[card] - 40:xs[card] + 40] = ONE[y + 30:y + 112, xs[source] - 40:xs[source] + 40]
    return out


@pytest.mark.parametrize("img, want", [
    (ONE, 1), (THREE, 3), (FOUR, 3), (paint(ONE, 1, 0), 2), (paint(ONE, 2, 0), 2),
    (cv2.imread(os.path.join(FIX, "alliance_gifts", "quick.jpg")), None), (cv2.imread(os.path.join(FIX, "city_expansion", "pan_up_a.jpg")), None),
    (np.zeros((822, 400, 3), np.uint8), None), (None, None)])
def test_counts_the_open_cards(img, want):
    got = vc.read_vehicles(img)
    assert got == want and type(got) is type(want), "a plain int: the journal saves it as JSON"



def test_a_covered_or_half_grey_card_gives_no_number():
    dark = ONE.copy()
    dark[580:660, 100:180] //= 3
    half = ONE.copy()
    half[580:660, 100:138] = ONE[580:660, 15:53]
    assert vc.read_vehicles(dark) is None and vc.read_vehicles(half) is None


class Army:
    def __init__(self, *frames, opens=True, entry=True):
        self.frames, self.opens, self.entry, self.closed = list(frames), opens, entry, 0

    def _ensure_army_entry(self):
        return self.entry

    def _open_army_menu(self):
        return self.opens

    def _capture(self):
        frame = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
        if isinstance(frame, Exception):
            raise frame
        return frame

    def _close_army_menu(self):
        self.closed += 1


BLANK = np.zeros((822, 400, 3), np.uint8)


@pytest.mark.parametrize("army, want, closed", [
    (Army(ONE), 1, 1), (Army(THREE, ONE), 1, 1), (Army(BLANK, ONE), 1, 1), (Army(BLANK), None, 1),
    (Army(ONE, opens=False), None, 0), (Army(ONE, entry=False), None, 0)])
def test_two_equal_pictures_and_the_menu_closed(army, want, closed):
    assert vc.count_vehicles(army, sleep=lambda s: None) == want and army.closed == closed


def test_menu_closed_also_when_stopped():
    army = Army(InterruptedError())
    with pytest.raises(InterruptedError):
        vc.count_vehicles(army, sleep=lambda s: None)
    assert army.closed == 1


def fight(monkeypatch, real, wanted, auto=True, in_city=True, **more):
    seen = {"looks": 0}

    def to_city(self, target, **kw):
        assert target == entry_recovery.EntryState.MAIN_CITY
        return in_city, target

    monkeypatch.setattr(entry_recovery.EntryRecovery, "ensure_entry_state", to_city)

    def count(army):
        seen["looks"] += 1
        if isinstance(real, Exception):
            raise real
        return real

    def run_loop(task, max_dispatches=None):
        seen["fleets"] = task.config.fleet_count
        return mt.MonsterLoopResult(0, mt.MonsterResult.OUT_OF_MOBILITY)

    monkeypatch.setattr(vc, "count_vehicles", count)
    monkeypatch.setattr(mt.MonsterTask, "run_loop", run_loop)
    adapter = UnifiedTaskAdapter("monster_task", SimpleNamespace(serial="x"))
    more.get("prepare", lambda a: None)(adapter)
    res = adapter._run_monster_task({"auto_level": auto, "fleet_count": wanted, "max_dispatches": 0, "_max_dispatches_explicit": True})
    assert res.telemetry.get("vehicles") == (real if seen["looks"] and isinstance(real, int) else None)   # for the gather run
    return seen


@pytest.mark.parametrize("auto", [True, False])
@pytest.mark.parametrize("wanted, real, used", [
    (2, 1, 1), (2, 2, 2), (2, 3, 2), (3, 2, 2), (3, 3, 3), (5, 3, 5), (2, None, 2), (2, RuntimeError("x"), 2)])
def test_the_smaller_number_counts(monkeypatch, wanted, real, used, auto):
    assert fight(monkeypatch, real, wanted, auto) == {"looks": 1, "fleets": used}


def test_city_not_reached_keeps_the_setting(monkeypatch):
    """S10+, 2027-01-01: the task starts on the World Map; the menu is only opened in the city."""
    assert fight(monkeypatch, 1, 2, in_city=False) == {"looks": 0, "fleets": 2}


def test_no_look_for_one_configured_vehicle(monkeypatch):
    assert fight(monkeypatch, 1, 1) == {"looks": 0, "fleets": 1}


def test_stop_while_looking_ends_the_task(monkeypatch):
    with pytest.raises(InterruptedError):
        fight(monkeypatch, InterruptedError(), 2, prepare=lambda a: a._stop_event.set())
