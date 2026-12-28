"""Nghien cuu cong nghe: mot "game" gia dung anh that, tra loi dung nhu game that o moi cu cham."""
import os
import sys

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import tech_research as tr  # noqa: E402
from daily_job import CardOutcome  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def note10(name):
    img = cv2.imread(os.path.join(FIX, "tech_research", name + ".jpg"))
    assert img is not None, name
    return img


def s10(name):
    img = cv2.imread(os.path.join(FIX, "revival_plan", name + ".jpg"))
    assert img is not None, name
    return img


class Storage(dict):
    def load_raw_setting(self, key):
        return self.get(key)

    def save_raw_setting(self, key, value):
        self[key] = value


def near(p, q, dx=30, dy=22):
    return abs(p[0] - q[0]) <= dx and abs(p[1] - q[1]) <= dy


class Game:
    """Note10+ (822 cao, khong vien den). `open_in`: nhanh con cong nghe lam duoc; `locked`: nut Nghien cuu mo."""

    def __init__(self, open_in=("development",), running=False, helped=False, locked=False, speedup=None, after=None,
                 ring="ring", home=True):
        self.page = "city" if home else "ring"
        self.open_in, self.running, self.helped, self.locked = set(open_in), running, helped, locked
        self.speedup, self.after, self.ring = speedup, after, ring
        self.branch, self.log, self.swipes, self.starts, self.used = None, [], 0, 0, 0
        self.scrolled = False

    # anh --------------------------------------------------------------
    def capture_game_area(self):
        if self.page == "tree":
            if self.running:
                return note10("running" if self.helped else "help")
            return note10("development") if self.branch in self.open_in else self.dull()
        if self.page == "start" and self.locked:
            img = note10("start")
            part = img[582:620, 218:360]
            part[:] = cv2.cvtColor(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
            return img
        if self.page == "speedup":
            return self.speedup
        return note10(self.ring if self.page == "ring" else self.page)

    @staticmethod
    def dull():
        """Cay khong co cong nghe nao du dieu kien: xoa chu so mau xanh la."""
        img = note10("development")
        img[205:232, 155:190] = 20
        return img

    # thao tac -----------------------------------------------------------
    def click(self, x, y):
        p = (x, y)
        self.log.append((self.page, p))
        if self.page == "city":
            assert near(p, (207, 372)), p
            self.page = "ring"
        elif self.page == "ring":
            assert near(p, (281, 390)), p
            self.page = "science"
        elif self.page == "science":
            self.branch = next(b for b, (_, _, (fx, fy)) in tr.BRANCHES.items() if near(p, (fx * 400, fy * 822)))
            self.page = "tree"
        elif self.page == "tree":
            if near(p, (27, 17), 15, 12):
                self.page = "science"
            elif self.running and near(p, (354, 770)):
                if self.helped:
                    self.page = "busy"
                else:
                    self.helped = True
            else:
                assert near(p, (198, 169)), p
                self.page = "start"
        elif self.page == "start":
            assert near(p, (289, 600), 60, 15), f"bam nut vang {p}"
            self.page, self.running, self.helped = "tree", True, False
            self.starts += 1
        elif self.page == "busy":
            assert near(p, (300, 474), 60, 15), f"bam nut vang {p}"
            self.page = "speedup"
        elif self.page == "speedup":
            self.used += 1
            self.running, self.page = False, "tree"
            if self.after:
                self.after(self)
        else:
            raise AssertionError((self.page, p))

    def send_key(self, key):
        assert key == "{ESC}"
        self.log.append((self.page, "esc"))
        self.page = {"tree": "city", "science": "city", "start": "tree", "busy": "tree", "speedup": "busy",
                     "ring": "city"}.get(self.page, self.page)

    def swipe(self, *a, **k):
        self.swipes += 1


class Clock:
    now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def play(monkeypatch, tmp_path):
    clock = Clock()

    def run(game, config=None, card=CardOutcome.OPENED, storage=None):
        monkeypatch.setattr(tr.TechResearch, "_title_is", lambda self, img, branch: game.branch == branch)
        cards = []

        def open_card(self, title):
            cards.append(title)
            return card
        monkeypatch.setattr(tr.TechResearch, "open_card", open_card)
        ledger = tr.ResearchLedger(storage if storage is not None else Storage(), "acc", clock)
        moves = []
        job = tr.TechResearch(game, config or {}, ledger, go_to_start=lambda: moves.append(1),
                              sleep_fn=lambda s: None, screenshot_dir=str(tmp_path))
        result = job.run()
        game.cards, game.moves, game.ledger, game.clock = cards, moves, ledger, clock
        return result
    return run


@pytest.mark.parametrize("name, seconds", [("help", 174), ("running", 173)])
def test_reads_the_running_bar(name, seconds):
    img = note10(name)
    assert tr.running_button(img) and tr.read_time_left(img) == seconds
    assert tr.is_help_button(img, tr.running_button(img)) == (name == "help")


def test_no_running_bar_when_the_lab_is_free():
    assert tr.running_button(note10("development")) is None and tr.running_button(note10("resources")) is None
    assert tr.running_button(s10("science_tree")[39:]) is None


def test_s10_running_bar_time():
    assert tr.read_time_left(s10("science_running")[39:]) == 176


def test_left_to_right_then_down():
    assert [p[0] < 200 for p in tr.next_techs(note10("resources"))] == [True, False]
    finished = tr.next_techs(s10("science_finished")[39:])
    assert finished[0][1] < finished[1][1]


def test_building_only_in_frames_that_show_it():
    assert near(tr.find_centre(note10("city")), (207, 372), 8, 8)
    for name in ("science", "development", "start", "busy", "general_speedup"):
        assert tr.find_centre(note10(name)) is None


@pytest.mark.parametrize("branch, name", [("development", "development"), ("resources", "resources")])
def test_titles(branch, name):
    img = note10(name)
    assert [b for b in tr.BRANCHES if tr.TechResearch._title_is(None, img, b)] == [branch]


def test_only_research_speedups_count():
    for img, wanted in ((note10("general_speedup"), False), (s10("science_speed")[39:], True)):
        text, _ = tr.ce.recognise(tr.pad(img))
        assert tr.is_research_speedup(img, tr.ce.read_speedup(tr.pad(img), text)) is wanted


def test_starts_first_tech_asks_help_and_remembers_the_time(play):
    game = Game()
    res = play(game, {"research_branch": "development"})
    assert (res.status, res.started, game.starts, game.helped) == ("SENT", 1, 1, True)
    assert game.page == "city" and len(game.cards) == 1 and not game.moves
    assert "2 phút" in res.summary
    assert not game.ledger.is_due()
    game.clock.now += 180
    assert game.ledger.is_due() and not game.ledger.card_open()


def test_goes_on_to_the_next_branches(play):
    game = Game(open_in=("military",))
    res = play(game, {"research_branch": "development"})
    assert res.status == "SENT" and "Quân sự" in res.summary and game.branch == "military"


def test_nothing_anywhere_is_a_normal_result(play):
    game = Game(open_in=())
    res = play(game)
    assert (res.status, res.started) == ("NONE", 0) and game.page == "city"
    assert not game.ledger.is_due()
    game.clock.now += tr.NOTHING_AGAIN_S + 1
    assert game.ledger.is_due()


def test_grey_button_is_not_pressed(play):
    game = Game(open_in=tuple(tr.BRANCHES), locked=True)
    assert play(game).status == "NONE" and game.starts == 0


def test_busy_lab_leaves_quickly(play):
    game = Game(running=True, helped=True)
    res = play(game)
    assert res.status == "BUSY" and game.page == "city" and game.starts == 0
    assert len(game.log) <= 6 and not game.ledger.is_due()


def test_second_run_of_the_day_uses_the_map(play):
    storage = Storage()
    play(Game(), storage=storage)
    game = Game()
    game_result = play(game, storage=storage)
    assert game_result.status == "SENT" and not game.cards and len(game.moves) == 1


def test_missing_card_falls_back_to_the_map(play):
    game = Game()
    assert play(game, card=CardOutcome.NOT_FOUND).status == "SENT" and len(game.moves) == 1


def test_finished_card_left_open_is_closed_first(play):
    class Quest(Game):
        def capture_game_area(self):
            return note10("science") if self.page == "quest" else super().capture_game_area()       # khong phai thanh pho
    game = Quest()
    game.page = "quest"
    game.press = game.send_key

    def send_key(key):
        if game.page == "quest":
            game.log.append(("quest", "esc"))
            game.page = "city"
        else:
            game.press(key)
    game.send_key = send_key
    assert play(game, card=CardOutcome.NO_BUTTON).status == "SENT"
    assert game.log[0] == ("quest", "esc") and len(game.moves) == 1 and not game.ledger.card_open()


def test_general_speedup_is_never_used(play):
    game = Game(speedup=note10("general_speedup"))
    res = play(game, {"research_use_speedups": True})
    assert res.status == "SENT" and game.used == 0 and ("busy", "esc") in game.log


def test_research_speedup_finishes_it_and_goes_on(play):
    def nothing_left(game):
        game.open_in = set()
    img = np.vstack([s10("science_speed")[39:], np.zeros((17, 400, 3), np.uint8)])
    game = Game(speedup=img, after=nothing_left)
    res = play(game, {"research_use_speedups": True, "research_branch": "development"})
    assert (res.status, res.started, game.used) == ("NONE", 1, 1) and "tăng tốc" in res.summary


def test_a_selected_speedup_cut_off_by_the_edge_is_dragged_into_view(play):
    """28/12 live: 206 research speed-ups, the game had scrolled the strip and the chosen tile was 40 px wide."""
    cut = note10("speedup_cut_left")
    full = np.vstack([s10("science_speed")[39:], np.zeros((17, 400, 3), np.uint8)])
    game = Game(speedup=cut, after=lambda g: setattr(g, "open_in", set()))
    drags = []

    def swipe(x0, y0, x1, y1, *a, **k):
        if game.page == "speedup":
            drags.append((x0, y0, x1, y1))
            game.speedup = full
    game.swipe = swipe
    res = play(game, {"research_use_speedups": True, "research_branch": "development"})
    assert game.used == 1 and "tăng tốc" in res.summary
    (x0, y0, x1, y1), = drags
    assert x1 - x0 > 60 and y0 == y1 and 370 < y0 < 450          # to the right, along the strip


def test_speedup_off_never_opens_the_panel(play):
    game = Game(speedup=note10("general_speedup"))
    play(game)
    assert not any(page in ("busy", "speedup") for page, _ in game.log)


def test_two_failures_wait_for_the_next_day(play):
    storage = Storage()
    ledger = tr.ResearchLedger(storage, "a", Clock())
    ledger.note_failure()
    assert ledger.is_due()
    ledger.note_failure()
    assert not ledger.is_due()
