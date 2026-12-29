"""Event "Thiet quyen tan the": replayed on the frames the user recorded on the S10+ (2026-12-29)."""
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import event_boss as eb
import iron_fist as fist
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import TASK_AUTHORITATIVE_DEFAULTS, get_task_ui_schema
from monster_task import MonsterLoopResult, MonsterResult

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
_CACHE = {}


def frame(name, folder="iron_fist"):
    if (folder, name) not in _CACHE:
        img = cv2.imread(os.path.join(FIXTURES, folder, name + ".jpg"))
        assert img is not None, name
        _CACHE[folder, name] = img
    return _CACHE[folder, name].copy()


def paint_count(img, n):
    img[758:784, 280:356] = (28, 110, 80)
    cv2.putText(img, f"Cong ({n}/10)", (282, 776), cv2.FONT_HERSHEY_SIMPLEX, .42, (255, 255, 255), 1, cv2.LINE_AA)
    return img


def countdown():
    """The strip "4d 21:51:37 se bat dau" of the sister event, 400x822 frame."""
    return frame("boss_not_started", "event_boss")[43:63, 130:290]


def not_begun(img, y):
    """No attack button and a countdown to the beginning."""
    img[y:y + 20, 130:290] = countdown()
    img[745:795, 210:380] = (25, 25, 25)
    return img


class Game:
    """The recorded screens; moves on only when the right button is tapped."""

    def __init__(self, left=5, way="gold", listed=True, begun=True, outside=False, skill="ready", counts=True,
                 wrong_page=False, stretch=False, stuck=None):
        self.left, self.way, self.listed, self.begun, self.outside = left, way, listed, begun, outside
        self.skill, self.counts, self.wrong_page, self.stretch, self.stuck = skill, counts, wrong_page, stretch, stuck
        self.page, self.tab, self.scrolled = "map", False, 0
        self.sent = self.recalls = 0
        self.ticked = self.muted = self.exit_dialog = False
        self.path = []

    def screen(self):
        if self.page == self.stuck:
            return np.full((805, 400, 3), 40, np.uint8)
        if self.page == "map":
            return frame("map", "event_boss") if self.way == "calendar" else frame("map_marching" if self.sent else "map")
        if self.page == "events":
            return frame("events_scrolled" if self.scrolled and self.listed else "events")
        if self.page == "boss" and self.way == "calendar":
            img = frame("boss_10", "event_boss")
            if self.tab:                                    # the lit tab is the second one now
                for x0, x1 in ((55, 132), (132, 209)):
                    img[0:56, x0:x1] = img[0:56, x0:x1][..., ::-1]
                img[0:56, 132:209, 2] = np.maximum(img[0:56, 132:209, 2], 150)
            return paint_count(img, self.left) if self.begun else not_begun(img, 82)
        if self.page == "boss":
            if self.wrong_page:
                return frame("boss_gold_10", "event_boss")
            if not self.begun:
                return not_begun(frame("boss_5"), 43)
            return frame(f"boss_{self.left}") if self.left in (4, 5) else paint_count(frame("boss_5"), self.left)
        if self.page == "attack":
            return frame("attack_last", "event_boss") if self.left == 1 else frame("attack_4" if self.left == 4 else "attack_5")
        if self.page == "warning":
            return frame("warning_ticked" if self.ticked else "warning")
        if self.page == "skills":
            return frame("skills_cooling" if self.skill == "cooling" else "skills", "event_boss")
        if self.page == "skill_use":
            return frame("skill_use", "event_boss")
        return frame(self.page)

    def capture_game_area(self):
        img = self.screen()
        return cv2.resize(img, (400, 822)) if self.stretch else img

    def click(self, x, y):
        y = y * 805 / 822 if self.stretch else y
        near = lambda px, py: abs(x - px) < 40 and abs(y - py) < 16
        page = self.page
        self.path.append(page)
        if page == "map" and self.way == "calendar" and near(378, 125):
            self.page, self.tab = "boss", False
        elif page == "map" and self.way == "gold" and near(30, 537):
            self.page, self.scrolled = "events", 0
        elif page == "map" and near(370, 605):
            self.page = "skills"
        elif page == "events" and self.scrolled and self.listed and near(244, 420):
            self.page = "boss"
        elif page == "boss" and self.way == "calendar" and near(165, 42):
            self.tab = True
        elif page == "boss" and near(317, 771):
            assert self.begun and not self.wrong_page and self.left > 0 and (self.tab or self.way == "gold")
            self.page = "attack"
        elif page == "attack" and near(200 if self.left == 1 else 130, 524):
            self.page = "warning" if self.outside and not self.muted else "formation"
        elif page == "warning" and near(151, 411):
            self.ticked = not self.ticked
        elif page == "warning" and near(200, 444):
            self.muted, self.page = self.ticked, "formation"
        elif page == "formation" and near(327, 774):
            self.page, self.sent = "map", self.sent + 1
            self.left -= self.counts
        elif page == "skills" and near(250, 566) and self.skill == "ready":
            self.page = "skill_use"
        elif page == "skill_use" and near(350, 443):
            self.page, self.recalls, self.outside = "map", self.recalls + 1, False
        else:
            raise AssertionError(f"wrong tap {x},{y} on {page}")

    def swipe(self, x1, y1, x2, y2, ms):
        assert self.page == "events" and y2 < y1
        self.scrolled += 1

    def send_key(self, key):
        assert key == "{ESC}"
        self.exit_dialog |= self.page == "map"
        self.page = {"warning": "attack", "attack": "boss", "formation": "attack",
                     "skill_use": "skills"}.get(self.page, "map")


def day(*a):
    return datetime(*a, tzinfo=timezone.utc).timestamp()


def ledger_at(tmp_path, now, cls=fist.IronFistLedger):
    return cls(EncryptedLocalStorage(str(tmp_path / "s.enc")), "a", lambda: now)


def play(game, home=True, **kw):
    slept = []
    result = fist.IronFist(game, sleep_fn=slept.append, clock=lambda: day(2026, 12, 29, 2), **kw).run()
    if home:
        assert game.page == "map"
    assert not game.exit_dialog
    return result, sum(slept)


@pytest.mark.parametrize("height", [805, 822])
@pytest.mark.parametrize("name,page", [
    ("map", "MAP"), ("map_marching", "MAP"), ("events", "EVENTS"), ("events_scrolled", "EVENTS"), ("boss_5", "BOSS"),
    ("boss_4", "BOSS"), ("attack_5", "ATTACK"), ("attack_4", "ATTACK"), ("warning", "WARNING"),
    ("warning_ticked", "WARNING"), ("formation", "FORMATION")])
def test_recorded_pages(name, page, height):
    img = cv2.resize(frame(name), (400, height))
    assert eb.classify(img, eb.read_text(img)).value == page


def test_recorded_counters():
    assert [eb.read_count(frame(n))[0] for n in ("boss_5", "boss_4")] == [5, 4]


def test_recorded_flow_five_attempts_left_one_fleet_gathering():
    """The user's way when the recall skill cannot help: tick "do not remind", confirm, set out."""
    game = Game(5, outside=True, skill="cooling")
    result, slept = play(game)
    assert (result.status, result.attacks, game.sent, game.recalls, game.muted) == ("DONE", 5, 5, 0, True)
    assert slept >= 5 * 30                          # every fleet is home again before the next one leaves
    fights = [p for p in game.path if p != "skills"]
    assert fights[-7:] == ["map", "events", "boss", "attack", "formation", "map", "events"]
    assert fights.count("warning") == 2             # box and button, only once


def test_recall_first_when_the_skill_is_ready():
    called = []
    game = Game(2, outside=True)
    result, _ = play(game, on_recall=lambda: called.append(1))
    assert (result.status, game.sent, game.recalls, game.muted, called) == ("DONE", 2, 1, False, [1])


@pytest.mark.parametrize("way", ["gold", "calendar"])
@pytest.mark.parametrize("stretch", [False, True])
def test_both_entrances_and_both_screen_heights(way, stretch):
    game = Game(2, way, stretch=stretch)
    assert play(game)[0].status == "DONE" and game.sent == 2


def test_no_attempts_left_is_done_without_a_fight(tmp_path):
    ledger, game = ledger_at(tmp_path, day(2026, 12, 29, 2)), Game(0)
    result, _ = play(game, ledger=ledger)
    assert (result.status, game.sent) == ("DONE", 0) and ledger.skip_reason()


@pytest.mark.parametrize("way", ["gold", "calendar"])
def test_event_that_has_not_begun(way, tmp_path):
    ledger, game = ledger_at(tmp_path, day(2026, 12, 27, 2)), Game(10, way, begun=False)
    result, _ = play(game, ledger=ledger)
    assert (result.status, game.sent) == ("NO_EVENT", 0)
    assert ledger.skip_reason() and ledger_at(tmp_path, day(2026, 12, 28, 2)).skip_reason() is None


def test_event_not_in_the_list():
    assert play(Game(listed=False))[0].status == "NO_EVENT"


def test_another_event_is_never_attacked(tmp_path):
    result, _ = play(Game(wrong_page=True), screenshot_dir=str(tmp_path))
    assert result.status == "FAILED" and list(tmp_path.glob("*wrong_event.png"))


def test_unknown_page_gives_up_without_tapping(tmp_path):
    game = Game(stuck="attack")
    result, _ = play(game, home=False, screenshot_dir=str(tmp_path))
    assert result.status == "FAILED" and "attack" not in game.path and game.sent == 0


def test_attempts_that_do_not_go_down(tmp_path):
    game = Game(5, counts=False)
    assert play(game, screenshot_dir=str(tmp_path))[0].status == "FAILED" and game.sent == 2


def test_user_stop(tmp_path):
    ledger, game = ledger_at(tmp_path, day(2026, 12, 29, 2)), Game(5)
    result = fist.IronFist(game, ledger=ledger, sleep_fn=lambda s: None, should_stop=lambda: game.sent == 1).run()
    assert result.status == "STOPPED" and game.sent == 1 and ledger.skip_reason() is None


@pytest.mark.parametrize("today, other, name", [
    (fist.IronFistLedger, eb.EventBossLedger, "Thiết quyền"), (eb.EventBossLedger, fist.IronFistLedger, "Mạt thế chủ mẫu")])
def test_the_two_events_never_share_a_day(tmp_path, today, other, name):
    now = day(2026, 12, 29, 2)
    ledger_at(tmp_path, now, today).mark_seen()                  # seen is enough, the fights may still be open
    assert name in ledger_at(tmp_path, now, other).skip_reason()
    assert ledger_at(tmp_path, now, today).skip_reason() is None
    assert ledger_at(tmp_path, now + 86400, other).skip_reason() is None


def test_ledger_is_its_own_and_follows_the_seven_days(tmp_path):
    ledger_at(tmp_path, day(2026, 12, 29, 2)).mark_done()
    assert ledger_at(tmp_path, day(2026, 12, 30, 2), eb.EventBossLedger).skip_reason() is None
    assert ledger_at(tmp_path, day(2026, 12, 29, 23, 59)).skip_reason()          # 06:59 VN the next morning
    assert ledger_at(tmp_path, day(2027, 1, 3, 1)).skip_reason()
    assert ledger_at(tmp_path, day(2027, 1, 5, 1)).skip_reason() is None


# -- wiring ---------------------------------------------------------------
def run_adapter(cfg, boss, on_event=lambda: None, on_elite=lambda: None):
    task = MagicMock()
    task._ensure_world_map.return_value = (True, None)
    task.run_loop.return_value = MonsterLoopResult(total_dispatches=1, terminal_reason=MonsterResult.SUCCESS)
    event, elite = MagicMock(), MagicMock()
    event.return_value.run.side_effect = lambda: on_event() or eb.EventBossResult("DONE", 1, "x")
    elite.return_value.run.side_effect = lambda: on_elite() or SimpleNamespace(done=True, fights=2, summary="")
    with patch("monster_task.MonsterTask", return_value=task), patch("iron_fist.IronFist", boss), \
            patch("event_boss.EventBoss", event), patch("elite_monster.EliteMonster", elite):
        device = SimpleNamespace(check_cancelled=lambda: None)
        return UnifiedTaskAdapter("monster_task", device).execute({"max_dispatches": 0, "fleet_count": 2, **cfg}), task


def test_checkbox():
    field = get_task_ui_schema("monster_task")["enable_iron_fist"]
    assert field["type"] == "boolean" and field["default"] is True and field["title"] == "Thiết quyền tận thế"
    assert TASK_AUTHORITATIVE_DEFAULTS["monster_task"]["enable_iron_fist"] is True
    for cfg, runs in (({}, True), ({"enable_iron_fist": False}, False)):
        boss = MagicMock()
        boss.return_value.run.return_value = eb.EventBossResult("DONE", 2, "x")
        res, task = run_adapter(cfg, boss)
        assert res.success and boss.called is runs and task.run_loop.called
        assert ("Thiết quyền tận thế: đánh 2 lượt" in res.summary) is runs


def test_runs_after_the_other_event_and_before_super_monster():
    order, boss = [], MagicMock()
    boss.return_value.run.side_effect = lambda: order.append("fist") or eb.EventBossResult("DONE", 1, "x")
    res, _ = run_adapter({}, boss, lambda: order.append("event"), lambda: order.append("elite"))
    assert res.success and order == ["event", "fist", "elite"]


def test_done_day_is_skipped_and_an_error_does_not_stop_monsters(tmp_path):
    ledger = ledger_at(tmp_path, day(2026, 12, 29, 2))
    ledger.mark_done()
    boss = MagicMock()
    res, task = run_adapter({"_iron_fist": {"ledger": ledger}}, boss)
    assert res.success and not boss.called and task.run_loop.called
    res, task = run_adapter({}, MagicMock(side_effect=RuntimeError("boom")))
    assert res.success and task.run_loop.called


def test_engine_gives_this_event_its_own_ledger(tmp_path):
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.runtime.scheduler import PriorityScheduler
    from aoz_desktop.services.profile_service import ProfileService
    from aoz_desktop.services.script_service import ScriptService
    storage = EncryptedLocalStorage(str(tmp_path / "s.enc"))
    runner = ProfileRunner(profile_id="p", profile_service=ProfileService(storage), script_service=ScriptService(storage),
                           scheduler=PriorityScheduler(), device_adapter_factory=lambda _: None)
    hooks = runner._event_boss_hooks("a", "s", 0, fist.IronFistLedger)
    assert type(hooks["ledger"]) is fist.IronFistLedger and callable(hooks["on_recall"])
    assert type(runner._event_boss_hooks("a", "s", 0)["ledger"]) is eb.EventBossLedger
