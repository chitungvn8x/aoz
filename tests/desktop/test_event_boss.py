"""Event boss "Mat the chu mau": replayed on real frames recorded on the S10+ (2026-12-25)."""
import os
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import event_boss as eb
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import get_task_ui_schema
from aoz_desktop.runtime.scheduler import PriorityScheduler
from monster_task import MonsterLoopResult, MonsterResult

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "event_boss")
_CACHE = {}


def frame(name):
    if name not in _CACHE:
        _CACHE[name] = cv2.imread(os.path.join(FIX, name + ".jpg"))
        assert _CACHE[name] is not None, name
    return _CACHE[name].copy()


def paint_count(img, n):
    """Other counters than the recorded ones."""
    img[758:784, 280:356] = (28, 110, 80)
    cv2.putText(img, f"Cong ({n}/10)", (282, 776), cv2.FONT_HERSHEY_SIMPLEX, .42, (255, 255, 255), 1, cv2.LINE_AA)
    return img


def skills(state):
    img = frame("skills")
    if state == "cooling":
        return frame("skills_cooling")
    if state == "none":
        patch_ = cv2.cvtColor(img[530:602, 214:286], cv2.COLOR_BGR2GRAY)
        img[530:602, 214:286] = cv2.cvtColor(patch_, cv2.COLOR_GRAY2BGR)
    return img


class Game:
    """Moves on only when the right button is tapped."""

    def __init__(self, left=3, way="calendar", event=True, outside=False, rally=False, skill="ready", tab_eats=0,
                 set_out_counts=True, level_up_at=None):
        self.level_up_at = level_up_at
        self.left, self.way, self.event, self.outside, self.rally = left, way, event, outside or rally, rally
        self.skill, self.tab_eats, self.set_out_counts = skill, tab_eats, set_out_counts
        self.page, self.tab, self.sent, self.recalls, self.muted, self.ticked = "map", False, 0, 0, False, False
        self.exit_dialog, self.scrolled, self.taps = False, 0, []

    def capture_game_area(self):
        if self.page == "map":
            return frame("map" if self.way == "calendar" else "map_gold")
        if self.page == "events":
            return frame("events_scrolled" if self.scrolled and self.event else "events")
        if self.page == "boss":
            if self.way == "gold":
                img = frame("boss_gold_10")
            else:
                img = frame("boss_10")
                if not self.event:
                    img[0:56, 55:132] = (60, 45, 35)
                elif not self.tab:               # another event is open: our tab is dark, the next one lit
                    img[0:56, 55:132] = np.clip(img[0:56, 55:132].astype(int)[..., ::-1] * [1, .8, .5], 0, 255)
            if self.left == 0 and self.way == "calendar" and self.tab:
                return frame("boss_0")
            return img if self.left == 10 else paint_count(img, self.left)
        if self.page == "skills":
            return skills(self.skill)
        if self.page == "warning" and self.ticked:
            img = frame("warning")
            cv2.putText(img, "V", (145, 418), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 0), 3)
            return img
        if self.page == "attack" and self.left == 1:
            return frame("attack_last")          # one button, in the middle
        return frame(self.page)

    def click(self, x, y):
        self.taps.append((self.page, x, y))
        near = lambda px, py: abs(x - px) < 30 and abs(y - py) < 14
        page = self.page
        if page == "map" and self.way == "calendar" and near(378, 125):
            self.page, self.tab = "boss", False
        elif page == "map" and self.way == "gold" and near(30, 537):
            self.page, self.scrolled = "events", 0
        elif page == "map" and near(370, 605):
            self.page = "skills"
        elif page == "events" and self.scrolled and self.event and near(244, 621):
            self.page, self.tab = "boss", True
        elif page == "boss" and self.way == "calendar" and self.event and near(94, 40):
            if self.tab_eats:
                self.tab_eats -= 1
            else:
                self.tab = True
        elif page == "boss" and near(317, 771):
            assert self.tab and self.event, "attacked another event"
            assert self.left > 0, "tapped attack without attempts"
            self.page = "attack"
        elif page == "attack" and near(200 if self.left == 1 else 130, 524):
            self.page = "warning" if self.outside and not self.muted else "formation"
        elif page == "warning" and near(151, 411):
            self.ticked = not self.ticked
        elif page == "warning" and near(200, 444):
            self.muted, self.page = self.ticked, "formation"
        elif page == "formation" and near(327, 774):
            self.page, self.sent = "map", self.sent + 1
            self.left -= 1 if self.set_out_counts else 0
            if self.left == self.level_up_at:
                self.page = "level_up"
        elif page == "skills" and near(250, 566) and self.skill == "ready":
            self.page = "skill_use"
        elif page == "skill_use" and near(350, 443):
            self.page, self.recalls, self.outside = "map", self.recalls + 1, self.rally
        else:
            raise AssertionError(f"wrong tap {x},{y} on {page}")

    def swipe(self, x1, y1, x2, y2, ms):
        assert self.page == "events" and y2 < y1
        self.scrolled += 1

    def send_key(self, key):
        assert key == "{ESC}"
        if self.page == "map":
            self.exit_dialog = True
        self.page = {"warning": "attack", "attack": "boss", "guide": "boss", "formation": "attack",
                     "skill_use": "skills"}.get(self.page, "map")


def day(*a):
    return datetime(*a, tzinfo=timezone.utc).timestamp()


def play(game, clock=lambda: day(2026, 12, 25, 2), **kw):
    slept = []
    kw.setdefault("on_recall", lambda: None)
    result = eb.EventBoss(game, sleep_fn=slept.append, clock=clock, **kw).run()
    assert game.page == "map" and not game.exit_dialog
    return result, sum(slept)


@pytest.mark.parametrize("name,page", [
    ("map", "MAP"), ("map_city", "MAP"), ("map_gold", "MAP"), ("events", "EVENTS"), ("events_scrolled", "EVENTS"),
    ("boss_10", "BOSS"), ("boss_gold_9", "BOSS"), ("guide", "GUIDE"), ("attack", "ATTACK"), ("attack_last", "ATTACK"), ("formation", "FORMATION"),
    ("warning", "WARNING"), ("skills", "SKILLS"), ("skills_low", "SKILLS"), ("level_up", "LEVEL_UP"), ("skill_use", "SKILL_USE")])
def test_pages(name, page):
    img = frame(name)
    assert eb.classify(img, eb.read_text(img)).value == page


@pytest.mark.parametrize("name,left", [("boss_10", 10), ("boss_9", 9), ("boss_8", 8), ("boss_7", 7), ("boss_0", 0),
                                       ("boss_gold_10", 10), ("boss_gold_9", 9)])
def test_counter(name, left):
    got, (x, y) = eb.read_count(frame(name))
    assert got == left and abs(x - 317) < 25 and abs(y - 771) < 8


def test_event_that_has_not_begun_is_no_failure(tmp_path):
    """Phone 4, 2026-12-27: the page opens days ahead with '4d 21:51:37 se bat dau' and without the attack button."""
    img = frame("boss_not_started")
    assert eb.classify(img, eb.read_text(img)) == eb.Page.BOSS and eb.read_count(img) == (None, None)
    assert eb.not_started(img)
    assert not any(eb.not_started(frame(n)) for n in ("boss_10", "boss_0", "boss_gold_9"))
    game = Game(way="gold")
    real = game.capture_game_area
    game.capture_game_area = lambda: img.copy() if game.page == "boss" else real()
    result, _ = play(game)
    assert result.status == "NO_EVENT" and game.sent == 0


def test_entrance_icons():
    assert eb.find_calendar(frame("map")) and eb.find_calendar(frame("map_city"))
    assert eb.find_calendar(frame("map_gold")) is None and eb.find_gold(frame("map_gold"))
    for name in ("boss_10", "events", "attack", "skills"):
        assert eb.find_gold(frame(name)) is None


@pytest.mark.parametrize("state,expect", [("ready", (True, None)), ("cooling", (True, 7 * 3600 + 40 * 60 + 19)),
                                          ("none", (False, None))])
def test_recall_skill_state(state, expect):
    img = skills(state)
    icon, learned = eb.find_recall_icon(img, eb.read_text(img))
    assert abs(icon[0] - 250) < 6 and abs(icon[1] - 566) < 6
    assert (learned, eb.read_cooldown(img, icon)[0]) == expect


@pytest.mark.parametrize("above", [0, 17])
def test_low_level_account_has_the_skill_panel_lower(above):
    img = cv2.copyMakeBorder(frame("skills_low"), above, 0, 0, 0, cv2.BORDER_REPLICATE)
    text = eb.read_text(img)
    assert eb.classify(img, text).value == "SKILLS"
    icon, learned = eb.find_recall_icon(img, text)
    assert learned and abs(icon[0] - 250) < 6 and abs(icon[1] - 653 - above) < 6
    assert eb.read_cooldown(img, icon) == (None, False)


@pytest.mark.parametrize("way", ["calendar", "gold"])
def test_fights_until_nothing_is_left(way):
    game = Game(3, way)
    result, slept = play(game)
    assert (result.status, result.attacks, game.sent, game.recalls) == ("DONE", 3, 3, 0)
    assert slept >= 3 * 30


@pytest.mark.parametrize("at", [1, 0])
def test_commander_level_up_popup_is_closed(at):
    game = Game(2, "gold", level_up_at=at)
    result, _ = play(game)
    assert (result.status, result.attacks) == ("DONE", 2)


def test_other_event_is_never_attacked_when_the_tab_tap_is_lost():
    game = Game(1, tab_eats=2)
    assert play(game)[0].status == "DONE" and game.sent == 1


@pytest.mark.parametrize("way", ["calendar", "gold"])
def test_no_event_today(way):
    result, _ = play(Game(event=False, way=way))
    assert (result.status, result.attacks) == ("NO_EVENT", 0)


def test_recall_brings_everybody_home_first():
    called = []
    game = Game(2, outside=True)
    result, _ = play(game, on_recall=lambda: called.append(1))
    assert (result.status, game.sent, game.recalls, game.muted, called) == ("DONE", 2, 1, False, [1])


@pytest.mark.parametrize("kw,recalls", [({"outside": True, "skill": "none"}, 0), ({"rally": True}, 1)])
def test_fights_with_the_troops_at_home_when_recall_does_not_help(kw, recalls):
    game = Game(2, **kw)
    result, _ = play(game)
    assert (result.status, game.sent, game.recalls, game.muted) == ("DONE", 2, recalls, True)


def test_waits_for_the_skill_when_ready_before_reset():
    now = day(2026, 12, 25, 2)
    game = Game(2, outside=True, skill="cooling")
    result, _ = play(game, clock=lambda: now)
    assert (result.status, game.sent) == ("WAIT_RECALL", 0)
    assert 7 * 3600 + 40 * 60 < result.retry_at - now < 7 * 3600 + 42 * 60


def test_does_not_wait_past_the_reset():
    game = Game(2, outside=True, skill="cooling")
    result, _ = play(game, clock=lambda: day(2026, 12, 25, 17))
    assert (result.status, game.sent, game.muted) == ("DONE", 2, True)


def test_stops_when_attempts_do_not_go_down(tmp_path):
    game = Game(3, set_out_counts=False)
    result, _ = play(game, screenshot_dir=str(tmp_path))
    assert result.status == "FAILED" and game.sent == 2 and list(tmp_path.glob("*no_progress.png"))


def test_user_stop():
    game = Game(3)
    result = eb.EventBoss(game, sleep_fn=lambda s: None, should_stop=lambda: game.sent == 1).run()
    assert result.status == "STOPPED" and game.sent == 1


# -- which days -----------------------------------------------------------
def ledger_at(tmp_path, now, account="a"):
    return eb.EventBossLedger(EncryptedLocalStorage(str(tmp_path / "s.enc")), account, lambda: now)


def test_ledger_days(tmp_path):
    ledger_at(tmp_path, day(2026, 12, 25, 2)).mark_done()
    assert ledger_at(tmp_path, day(2026, 12, 25, 23, 59)).skip_reason()
    for d, skipped in ((26, True), (30, True), (31, False)):
        assert bool(ledger_at(tmp_path, day(2026, 12, d, 1)).skip_reason()) is skipped, d
    assert ledger_at(tmp_path, day(2026, 12, 26, 1), "b").skip_reason() is None
    ledger_at(tmp_path, day(2026, 12, 31, 1)).mark_none()
    assert ledger_at(tmp_path, day(2026, 12, 31, 5)).skip_reason()
    expected = ledger_at(tmp_path, day(2027, 1, 1, 1))
    assert expected.skip_reason() is None
    expected.mark_none()                         # the expected day is looked at again
    assert expected.skip_reason() is None


def test_unfinished_event_goes_on_and_retry_time_is_kept(tmp_path):
    ledger = ledger_at(tmp_path, day(2026, 12, 25, 2))
    ledger.mark_seen()
    assert ledger.skip_reason() is None
    ledger.mark_retry(day(2026, 12, 25, 9))
    assert ledger.skip_reason()
    assert ledger_at(tmp_path, day(2026, 12, 25, 9, 1)).skip_reason() is None


# -- schedule -------------------------------------------------------------
KEY = ("p", "a", "s")


def test_event_wake_comes_before_a_later_fixed_schedule_and_survives_restart():
    sch, now = PriorityScheduler(), time.time()
    sch.schedule_script(*KEY, 0, now - 1)
    sch.pop_due_script("p")
    sch.record_event_wake(*KEY, 0, now + 3600)
    sch.requeue_after_completion(*KEY, 0, "USER", schedule_config={"interval_minutes": 600})
    sch.finish("p")
    assert sch.get_effective_next_wake("p") == pytest.approx(now + 3600)
    other = PriorityScheduler()
    other.restore(sch.snapshot())
    item = other.pop_due_script("p", now + 3601)
    assert item is not None
    other.requeue_after_completion(*KEY, 0, "USER", schedule_config={"interval_minutes": 600})
    assert other.get_effective_next_wake("p") > now + 30000       # used once


def test_event_wake_never_delays_an_earlier_run_and_is_not_lost():
    sch, now = PriorityScheduler(), time.time()
    sch.record_gather_wake(*KEY, 0, now + 600)
    sch.record_event_wake(*KEY, 0, now + 3600)
    assert sch.get_effective_next_wake("p") == pytest.approx(now + 600)
    sch.pop_due_script("p", now + 601)
    sch.record_gather_wake(*KEY, 0, now + 9000)
    assert sch.get_effective_next_wake("p") == pytest.approx(now + 3600)


def test_saved_schedule_file_keeps_the_event_wake(tmp_path):
    from aoz_desktop.runtime.schedule_store import ScheduleStore
    sch, now = PriorityScheduler(), time.time()
    sch.attach_store(ScheduleStore(tmp_path / "q.json"))
    sch.record_event_wake(*KEY, 0, now + 3600)
    assert ScheduleStore(tmp_path / "q.json").previous[0]["event"] == pytest.approx(now + 3600)


# -- wiring ---------------------------------------------------------------
def run_adapter(cfg, boss, elite=None, check_cancelled=lambda: None):
    task = MagicMock()
    task._ensure_world_map.return_value = (True, None)
    task.run_loop.return_value = MonsterLoopResult(total_dispatches=1, terminal_reason=MonsterResult.SUCCESS)
    device = SimpleNamespace(check_cancelled=check_cancelled)
    with patch("monster_task.MonsterTask", return_value=task), patch("event_boss.EventBoss", boss), \
            patch("elite_monster.EliteMonster", elite or MagicMock()):
        return UnifiedTaskAdapter("monster_task", device).execute({"max_dispatches": 0, "fleet_count": 2, **cfg}), task


def boss_returning(status="DONE", retry_at=None):
    cls = MagicMock()
    cls.return_value.run.return_value = eb.EventBossResult(status, 2, "x", retry_at)
    return cls


def test_checkbox_on_by_default_and_off_when_unticked():
    field = get_task_ui_schema("monster_task")["enable_event_boss"]
    assert field["type"] == "boolean" and field["default"] is True and field["title"] == "Đánh Mạt thế chủ mẫu"
    for cfg, runs in (({}, True), ({"enable_event_boss": False}, False)):
        boss = boss_returning()
        res, task = run_adapter(cfg, boss)
        assert res.success and boss.called is runs and task.run_loop.called


def test_event_then_super_monster_then_normal():
    order, boss, elite = [], boss_returning(), MagicMock()
    boss.return_value.run.side_effect = lambda: order.append("event") or eb.EventBossResult("DONE", 1, "x")
    elite.return_value.run.side_effect = lambda: order.append("elite") or SimpleNamespace(done=True, fights=2, summary="")
    res, task = run_adapter({"enable_event_boss": True, "enable_elite_monster": True}, boss, elite)
    assert res.success and order == ["event", "elite"] and task.run_loop.called


def test_wait_is_passed_on_and_errors_do_not_stop_normal_monsters():
    waits = []
    res, task = run_adapter({"enable_event_boss": True, "_event_boss": {"on_wait": waits.append}},
                            boss_returning("WAIT_RECALL", 123.0))
    assert res.success and waits == [123.0] and task.run_loop.called
    res, task = run_adapter({"enable_event_boss": True}, MagicMock(side_effect=RuntimeError("boom")))
    assert res.success and task.run_loop.called


def test_user_stop_is_not_swallowed():
    def cancelled():
        raise InterruptedError("stop")
    res, task = run_adapter({"enable_event_boss": True}, MagicMock(side_effect=InterruptedError("stop")), None, cancelled)
    assert not res.success and not task.run_loop.called


@pytest.mark.parametrize("gather_follows", [True, False])
def test_recall_voids_old_gather_times(tmp_path, gather_follows):
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.services.profile_service import ProfileService
    from aoz_desktop.services.script_service import ScriptService
    storage, sch, now = EncryptedLocalStorage(str(tmp_path / "s.enc")), PriorityScheduler(), time.time()
    runner = ProfileRunner(profile_id="p", profile_service=ProfileService(storage),
                           script_service=ScriptService(storage), scheduler=sch, device_adapter_factory=lambda _: None)
    runner._gather_follows = gather_follows
    runner._follows_dynamic_schedule = lambda account, script: True
    runner._gather_memory = {("a", "s"): {"fleets": [1]}, ("b", "s"): {"fleets": [2]}}
    for account, script in (("a", "s"), ("a", "farm"), ("b", "s")):
        sch.record_gather_wake("p", account, script, 0, now + 9000)
    runner._event_boss_hooks("a", "s", 0)["on_recall"]()
    due = {(q.account_id, q.script_id): q.due_timestamp for q in sch._queue}
    assert due[("a", "farm")] <= time.time()                 # its fleets are home: send them out again
    assert (due[("a", "s")] <= time.time()) is (not gather_follows)
    assert due[("b", "s")] == pytest.approx(now + 9000)
    assert list(runner._gather_memory) == [("b", "s")]
    assert sch.get_gather_wake("p", "a", "s") is None


# -- Note10+ (400x822 instead of 400x805) ---------------------------------
def taller(img, above):
    """The game keeps blocks at the top, in the middle or at the bottom: a block moves down by 0 to 17 px."""
    return cv2.copyMakeBorder(img, above, 17 - above, 0, 0, cv2.BORDER_REPLICATE)


@pytest.mark.parametrize("above", [0, 8, 17])
def test_every_button_is_found_on_note10(above):
    def look(name):
        img = taller(frame(name), above)
        return img, eb.read_text(img)

    def at(spot, x, y):
        assert spot and abs(spot[0] - x) < 25 and abs(spot[1] - y - above) < 10, (spot, x, y, above)

    for name, page in (("events_scrolled", "EVENTS"), ("boss_10", "BOSS"), ("boss_gold_9", "BOSS"), ("guide", "GUIDE"), ("level_up", "LEVEL_UP"),
                       ("attack", "ATTACK"), ("attack_last", "ATTACK"), ("warning", "WARNING"),
                       ("formation", "FORMATION"), ("skills_cooling", "SKILLS"), ("skill_use", "SKILL_USE"),
                       ("map", "MAP"), ("map_gold", "MAP")):
        img, text = look(name)
        assert eb.classify(img, text).value == page, name
    at(eb.find_calendar(look("map")[0]), 378, 125)
    at(eb.find_gold(look("map_gold")[0]), 30, 537)
    at(eb.find_skills_button(look("map")[0]), 370, 605)
    for name, n in (("boss_10", 10), ("boss_0", 0)):
        left, spot = eb.read_count(look(name)[0])
        assert left == n
        at(spot, 317, 771)
    img, text = look("skills_cooling")
    icon, learned = eb.find_recall_icon(img, text)
    at(icon, 250, 566)
    assert learned and eb.read_cooldown(img, icon)[0] == 7 * 3600 + 40 * 60 + 19
    at(eb.find_set_out(look("formation")[0]), 327, 774)


@pytest.mark.parametrize("way,above", [("calendar", 8), ("gold", 17)])
def test_full_run_on_note10(way, above):
    class Note10(Game):
        """Popups in the middle, everything else at the bottom of the longer screen."""
        def shift(self):
            return above if self.page in ("warning", "attack", "skill_use") else 0 if self.page == "events" else 17

        def capture_game_area(self):
            img = super().capture_game_area()
            if self.page in ("boss", "map"):         # top part stays, bottom part goes down
                return np.vstack([img[:300], np.repeat(img[300:301], 17, 0), img[300:]])
            return taller(img, self.shift())

        def click(self, x, y):
            super().click(x, y - (self.shift() if y > 300 else 0))

    game = Note10(2, way, outside=True)
    result, _ = play(game)
    assert (result.status, game.sent, game.recalls) == ("DONE", 2, 1)


class AdvertGame(Game):
    """Farm phone 01, 2026-12-25 12:16: an advert over the city, just before the event boss started."""

    def __init__(self, adverts=1, **kw):
        super().__init__(**kw)
        self.adverts, self.cleared = adverts, 0

    def capture_game_area(self):
        return frame("advert_over_city") if self.adverts else super().capture_game_area()

    def to_map(self):
        self.adverts -= 1
        self.cleared += 1


def test_advert_is_closed_and_the_fights_go_on():
    game = AdvertGame(left=2)
    result, _ = play(game, to_map=game.to_map)
    assert result.status == "DONE" and game.cleared == 1 and game.sent == 2


def test_advert_that_never_goes_away_still_gives_up():
    game = AdvertGame(adverts=99)
    result = eb.EventBoss(game, sleep_fn=lambda s: None, to_map=game.to_map).run()
    assert result.status == "FAILED" and game.cleared == 2 and game.sent == 0


def test_new_officer_row_is_not_the_skill_panel():
    """"Le bao tan chi huy" in the event list read like "Ky nang chi huy": the list was closed five times (phone 4)."""
    img = frame("events_new_officer")
    assert eb.classify(img, eb.read_text(img)) == eb.Page.EVENTS


def test_city_below_level_9_is_told_at_once():
    """Longan (Lv.8), 2027-01-02: "Tan cong 1 lan" was pressed eight times before giving up."""
    class LowCity(Game):
        pressed = 0

        def capture_game_area(self):
            return frame("attack_low_level") if self.page == "attack" and self.pressed else super().capture_game_area()

        def click(self, x, y):
            if self.page == "attack":
                self.pressed += 1
            else:
                super().click(x, y)

    game = LowCity(left=10)
    result, _ = play(game)
    assert (result.status, result.attacks, game.pressed) == ("FAILED", 0, 1) and "Lv.9" in result.summary
