"""Nang mot mach cong trinh phu (nguoi dung 2027-01-02): moi cap xong khong di lai tu Chu thanh nua.

Luat cua game: cong trinh phu khong vuot cap Chu thanh; toi muc do thi Chuyen tiep dan ve Chu thanh."""
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import building_upgrade_task as bu  # noqa: E402
import city_expansion_task as ce  # noqa: E402
from tests.desktop.test_city_expansion_task import S, R, frame, read_text  # noqa: E402

HALL, HOSPITAL, FARM = "building_main_hall", "building_hospital", "building_farm"
TEAM, UP, FORWARD, PRESS = (30, 178), (1, 1), (358, 554), (301, 824)


class City:
    def __init__(self, monkeypatch, levels, short=(), after_upgrade=None, readable=True):
        self.levels, self.short, self.after_upgrade, self.readable = dict(levels), set(short), after_upgrade, readable
        self.start, self.rounds, self.upgrades, self.misses = self.levels[HALL], 0, [], 0
        self.at, self.menu, self.panel, self.chest = HALL, None, None, False
        city, up = frame("plot_centered"), frame("up_forward")
        text = read_text(city)
        task = self.task = ce.CityExpansionTask(None, sleep_fn=lambda s: None)
        task._next_frame = lambda: up if self.panel else city
        task._recognise = lambda img: (text, S.CHEST if self.chest else S.UPGRADE if self.panel else S.CITY)
        task._upgrade_menu = lambda img: UP if self.menu else None
        task._tap, task._esc = self.tap, self.esc
        task._continue_after_plan = lambda img: self.restart()
        for name in ("find_rescue_icon", "find_titan_icon", "find_beacon", "find_guide_hand"):
            monkeypatch.setattr(ce, name, lambda img: None)
        monkeypatch.setattr(ce, "find_help_hands", lambda img: [])
        monkeypatch.setattr(ce, "find_build_team_icon", lambda img, t=.8: TEAM)
        monkeypatch.setattr(ce, "build_team_is_idle", lambda img, icon: True)
        monkeypatch.setattr(ce, "read_upgrade_level", lambda img: self.level() if self.readable or self.panel == HALL else None)
        monkeypatch.setattr(ce, "read_dependency_names", lambda img, f: [bu.PANEL_TITLES[self.need()].replace(" ", "")])
        monkeypatch.setattr(bu, "read_panel_building", lambda img: (self.kind(), 1.0, bu.PANEL_TITLES[self.kind()]))
        monkeypatch.setattr(ce, "read_upgrade", lambda img: ce.UpgradeView(
            forward=FORWARD if self.need() else None, upgrade=None if self.need() else PRESS, free=None))

    def kind(self):
        return self.panel.split("#")[0]           # "building_farm#2" la nong trai ben canh

    def level(self):
        return self.levels[self.panel]

    def need(self):
        level, hall = self.level(), self.levels[HALL]
        if self.panel == HALL:
            return next((b for b in (HOSPITAL, FARM) if self.levels[b] < hall), None)
        if level >= hall:
            return HALL
        return FARM if self.panel == HOSPITAL and self.levels[FARM] < level else None

    def restart(self):
        self.rounds += 1
        self.at, self.menu = HALL, None
        self.task._expect, self.task._target_try, self.task._hop = "TARGET", 0, None

    def tap(self, point, why):
        if point == UP:
            self.panel, self.menu = self.menu, None
        elif why.startswith("Chuyen tiep"):
            self.at, self.panel = self.need(), None
        elif why == "Nang cap":
            if self.panel in self.short:
                self.chest = True
                return
            self.upgrades.append(self.panel)
            self.levels[self.panel] += 1
            if self.panel == HALL:
                raise ce._Stop(R.COMPLETED, "xong")
            self.at, self.panel = self.after_upgrade or self.at, None
        elif why.startswith("Cong trinh"):
            self.menu = self.at if self.at != "nothing" else None

    def esc(self, why):
        if self.chest:
            self.chest = False
        else:
            self.panel = None


def test_a_dependency_goes_up_to_the_level_of_the_hall_in_one_go(monkeypatch):
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 5, FARM: 8})
    assert game.task.run() == R.COMPLETED, game.task.last_result()
    assert game.upgrades == [HOSPITAL] * 3 + [HALL] and game.rounds == 1


def test_without_it_every_level_starts_again_at_the_hall(monkeypatch):
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 5, FARM: 8})
    game.task.KEEP_UPGRADING = False
    assert game.task.run() == R.COMPLETED and game.rounds == 4


def test_hospital_and_farm_no_longer_take_turns(monkeypatch):
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 5, FARM: 4})
    assert game.task.run() == R.COMPLETED, game.task.last_result()
    assert game.upgrades == [FARM] * 4 + [HOSPITAL] * 3 + [HALL] and game.rounds == 1


@pytest.mark.parametrize("after", ["nothing", FARM, HOSPITAL + "#2"])
def test_another_building_or_nothing_under_the_tap_takes_the_old_way(monkeypatch, after):
    """Camera da di cho khac: khong nang nha khac, ke ca nha cung loai nhung khac cap."""
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 5, FARM: 7, HOSPITAL + "#2": 3}, after_upgrade=after)
    monkeypatch.setattr(game, "need", lambda g=game: HALL if g.panel == FARM else City.need(g))
    game.levels[FARM] = 8
    assert game.task.run() == R.COMPLETED, game.task.last_result()
    assert game.upgrades == [HOSPITAL] * 3 + [HALL] and game.rounds == 4
    assert game.task.last_result().payload["tap_points"] == {}


def test_unreadable_level_takes_the_old_way(monkeypatch):
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 5, FARM: 8}, readable=False)
    assert game.task.run() == R.COMPLETED and game.rounds == 4


def test_shortage_on_the_spot_first_looks_at_what_the_hall_needs(monkeypatch):
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 5, FARM: 8})
    game.task.config.side_jobs = False
    tap = game.tap

    def once(point, why):
        tap(point, why)
        if game.upgrades:
            game.short = {HOSPITAL}
    game.task._tap = once
    assert game.task.run() == R.INSUFFICIENT_RESOURCES, game.task.last_result()
    assert game.upgrades == [HOSPITAL] and game.rounds == 2


def test_new_account_tutorial_keeps_its_own_order():
    from account_creation_task import AccountCreationTask
    assert AccountCreationTask.KEEP_UPGRADING is False and ce.CityExpansionTask.KEEP_UPGRADING is True


def test_free_upgrades_on_a_panel_that_stays_open(monkeypatch):
    """Cap thap nang ngay mien phi: bang khong dong, nut tat trong giay lat roi sang cap ke tiep."""
    game = City(monkeypatch, {HALL: 8, HOSPITAL: 4, FARM: 8})
    dark, free, tap = [0], (120, 824), game.tap

    def view(img):
        if game.need() or game.panel == HALL:
            return ce.UpgradeView(forward=FORWARD if game.need() else None, upgrade=None if game.need() else PRESS, free=None)
        dark[0] -= 1
        return ce.UpgradeView(forward=None, upgrade=None, free=None if dark[0] >= 0 else free)

    def press(point, why):
        if why.startswith("Mien phi"):
            game.upgrades.append(game.panel)
            game.levels[game.panel] += 1
            dark[0] = 2
            if len(game.upgrades) == 1:
                game.panel = None                # lan dau bang dong: bam lai cong trinh do
        else:
            tap(point, why)
    monkeypatch.setattr(ce, "read_upgrade", view)
    game.task._tap = press
    assert game.task.run() == R.COMPLETED, game.task.last_result()
    assert game.upgrades == [HOSPITAL] * 4 + [HALL] and game.rounds == 1
