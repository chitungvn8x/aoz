"""Super monster fights: replayed on real frames recorded on a Note10+ (2026-12-24)."""
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import elite_monster as em
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import get_task_ui_schema
from monster_task import MonsterLoopResult, MonsterResult

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "elite_monster")


def frame(name):
    img = cv2.imread(os.path.join(FIX, name + ".png"))
    assert img is not None, name
    return img


class FakeGame:
    """Moves on only when the right button is tapped."""

    def __init__(self, left=2, page="map", stuck=None):
        self.left, self.page, self.stuck, self.clicks, self.exit_dialog = left, page, stuck, [], False
        self.sent = 0

    def capture_game_area(self):
        name = {"challenge": f"challenge_{self.left}", "reward": f"reward_{2 - self.left}"}.get(self.page, self.page)
        if name == "blank":
            return frame("map") * 0
        return frame(name)

    def click(self, x, y):
        self.clicks.append((self.page, x, y))
        near = lambda px, py: abs(x - px) < 30 and abs(y - py) < 14
        if self.page == self.stuck:
            return
        if self.page == "map" and near(305, 811):
            self.page = "alliance"
        elif self.page == "alliance" and 90 < x < 300 and abs(y - 435) < 14:
            self.page = "challenge"
        elif self.page == "challenge" and near(200, 288):
            assert self.left > 0, "tapped fight without attempts"
            self.page = "formation"
        elif self.page == "formation" and near(328, 792):
            self.page, self.left, self.sent = "battle", self.left - 1, self.sent + 1
        elif self.page == "battle" and near(374, 152):
            self.page = "skip_confirm"
        elif self.page == "skip_confirm" and near(126, 431):
            self.page = "reward"
        elif self.page == "reward" and near(200, 598):
            self.page = "challenge"
        else:
            raise AssertionError(f"wrong tap {x},{y} on {self.page}")

    def send_key(self, key):
        assert key == "{ESC}"
        if self.page == "map":
            self.exit_dialog = True
        self.page = {"challenge": "alliance", "alliance": "map", "formation": "challenge"}.get(self.page, self.page)


def play(game, **kw):
    return em.EliteMonster(game, sleep_fn=lambda s: None, **kw).run()


@pytest.mark.parametrize("name,page", [
    ("map", "MAP"), ("alliance", "ALLIANCE"), ("challenge_2", "CHALLENGE"), ("challenge_0", "CHALLENGE"),
    ("formation", "FORMATION"), ("formation_bear", "FORMATION"), ("battle", "BATTLE"), ("skip_confirm", "SKIP_CONFIRM"),
    ("reward_1", "REWARD"), ("reward_2", "REWARD")])
def test_pages(name, page):
    assert em.classify(em.read_text(frame(name))).value == page


@pytest.mark.parametrize("left", [0, 1, 2])
def test_attempts(left):
    img = frame(f"challenge_{left}")
    assert em.read_attempts(img, em.read_text(img))[0] == left


def test_counter_and_button_colour_must_agree():
    img = frame("challenge_2")
    text = em.read_text(img)
    grey = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    assert em.read_attempts(grey, text) == (None, None)


@pytest.mark.parametrize("left", [2, 1, 0])
def test_full_run(left):
    game = FakeGame(left)
    result = play(game)
    assert (result.done, result.fights, game.sent) == (True, left, left)
    assert game.page == "map" and not game.exit_dialog


class S10Plus(FakeGame):
    """39 px black bar on top, like the camera cutout of the S10+."""

    def capture_game_area(self):
        img = super().capture_game_area()
        return cv2.copyMakeBorder(img, 39, 0, 0, 0, cv2.BORDER_CONSTANT)

    def click(self, x, y):
        super().click(x, y - 39)


def test_set_out_button_for_another_monster():
    x, y = em.find_set_out(frame("formation_bear"))
    assert abs(x - 328) < 20 and abs(y - 773) < 12


@pytest.mark.parametrize("name,y", [("reward_1", 598), ("reward_2", 598), ("reward_bear", 549)])
def test_reward_ok_button(name, y):
    spot = em.find_ok(frame(name))
    assert spot and abs(spot[0] - 200) < 12 and abs(spot[1] - y) < 12


def test_full_run_with_black_bar():
    import roi_adapter
    roi_adapter.set_viewport_insets(822 + 39, 39)
    try:
        game = S10Plus(2)
        assert play(game).done and game.sent == 2 and game.page == "map"
    finally:
        roi_adapter.clear_viewport_insets()


def test_stuck_formation_is_not_done(tmp_path):
    game = FakeGame(2, stuck="formation")
    result = play(game, screenshot_dir=str(tmp_path))
    assert not result.done and game.sent == 0 and game.page == "map"
    assert list(tmp_path.glob("*stuck_FORMATION.png"))


def test_unknown_screen_taps_nothing(tmp_path):
    game = FakeGame(page="blank")
    result = play(game, screenshot_dir=str(tmp_path))
    assert not result.done and game.clicks == []


def ts(*a):
    return datetime(*a, tzinfo=timezone.utc).timestamp()


def test_day_changes_at_7_vietnam():
    assert em.game_day(ts(2026, 12, 24, 23, 59)) == "2026-12-24"      # 06:59 on the 25th in Vietnam
    assert em.game_day(ts(2026, 12, 25, 0, 0)) == "2026-12-25"        # 07:00


def test_ledger_is_per_account_and_survives_restart(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    path = str(tmp_path / "s.enc")
    now = [ts(2026, 12, 24, 13)]
    clock = lambda: now[0]
    em.EliteLedger(EncryptedLocalStorage(path), "a", clock).mark_done()
    again = EncryptedLocalStorage(path)
    assert em.EliteLedger(again, "a", clock).is_done()
    assert not em.EliteLedger(again, "b", clock).is_done()
    now[0] = ts(2026, 12, 25, 0, 1)
    assert not em.EliteLedger(again, "a", clock).is_done()


# -- wiring -------------------------------------------------------------
def run_adapter(cfg, elite, check_cancelled=lambda: None):
    task = MagicMock()
    task._ensure_world_map.return_value = (True, None)
    task.run_loop.return_value = MonsterLoopResult(total_dispatches=1, terminal_reason=MonsterResult.SUCCESS)
    task.run.return_value = MonsterResult.SUCCESS
    device = SimpleNamespace(check_cancelled=check_cancelled)
    with patch("monster_task.MonsterTask", return_value=task), patch("elite_monster.EliteMonster", elite):
        res = UnifiedTaskAdapter("monster_task", device).execute({"max_dispatches": 0, "fleet_count": 2, **cfg})
    return res, task


def elite_returning(done=True, fights=2):
    cls = MagicMock()
    cls.return_value.run.return_value = em.EliteResult(done, fights, "x")
    return cls


def test_on_by_default_and_off_when_unticked():
    for cfg, runs in (({}, True), ({"enable_elite_monster": False}, False)):
        elite = elite_returning()
        with patch("event_boss.EventBoss", MagicMock()):
            res, task = run_adapter(cfg, elite)
        assert res.success and elite.called is runs and task.run_loop.called


def test_runs_once_then_only_normal_monsters():
    done = []
    ledger = SimpleNamespace(is_done=lambda: bool(done), mark_done=lambda: done.append(1))
    elite = elite_returning()
    for _ in range(2):
        res, task = run_adapter({"enable_elite_monster": True, "_elite_ledger": ledger}, elite)
        assert res.success and task.run_loop.called
    assert elite.call_count == 1 and done == [1]


def test_unfinished_is_not_recorded():
    ledger = MagicMock()
    ledger.is_done.return_value = False
    run_adapter({"enable_elite_monster": True, "_elite_ledger": ledger}, elite_returning(done=False))
    ledger.mark_done.assert_not_called()


def test_error_does_not_stop_normal_monsters():
    elite = MagicMock(side_effect=RuntimeError("boom"))
    res, task = run_adapter({"enable_elite_monster": True}, elite)
    assert res.success and task.run_loop.called


def test_user_stop_is_not_swallowed():
    def cancelled():
        raise InterruptedError("stop")
    elite = MagicMock(side_effect=InterruptedError("stop"))
    res, task = run_adapter({"enable_elite_monster": True}, elite, cancelled)
    assert not res.success and not task.run_loop.called


def test_checkbox_is_shown():
    field = get_task_ui_schema("monster_task")["enable_elite_monster"]
    assert field["type"] == "boolean" and field["default"] is True and field["title"] == "Đánh quái siêu cấp"


def test_scheduled_runs_share_one_daily_attempt(tmp_path):
    """Checkbox saved in a script -> engine -> adapter: the second run of the day skips the super monster."""
    from aoz_desktop.core.models import ScriptTaskItem
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.runtime.scheduler import PriorityScheduler
    from aoz_desktop.services.profile_service import ProfileService
    from aoz_desktop.services.script_service import ScriptService
    from entry_recovery import EntryState

    storage = EncryptedLocalStorage(str(tmp_path / "s.enc"))
    profiles, scripts = ProfileService(storage), ScriptService(storage)
    script = scripts.create_script("Quai")
    scripts.append_task_to_script(script.id, "monster_task")
    script = scripts.get_script(script.id)
    script.tasks[0].config = {"max_dispatches": 0, "fleet_count": 2, "enable_elite_monster": True}
    storage.save_script(script)
    assert isinstance(script.tasks[0], ScriptTaskItem)

    device = MagicMock()
    device.check_cancelled.return_value = None
    runner = ProfileRunner(profile_id="p1", profile_service=profiles, script_service=scripts,
                           scheduler=PriorityScheduler(), device_adapter_factory=lambda _: device)
    runner._device_adapter = device
    runner._resource_safe_point = lambda *a, **k: None
    profile = SimpleNamespace(id="p1", name="P1", status="READY")
    task = MagicMock()
    task._ensure_world_map.return_value = (True, None)
    task.run_loop.side_effect = lambda **k: MonsterLoopResult(total_dispatches=1, terminal_reason=MonsterResult.SUCCESS)
    elite = elite_returning()
    with patch("entry_recovery.EntryRecovery") as recovery, patch("monster_task.MonsterTask", return_value=task), \
            patch("elite_monster.EliteMonster", elite):
        recovery.return_value.detect_state.return_value = (EntryState.WORLD_MAP_READY, .99)
        recovery.return_value.is_modal_container_confirmed.return_value = (False, "")
        recovery.return_value.safe_return_to_target.return_value = (True, EntryState.WORLD_MAP_READY, "ok")
        for account in ("acc1", "acc1", "acc2"):
            assert runner._execute_single_task_with_recovery(profile, account, script.id, 0, "monster_task")
    assert elite.call_count == 2          # once for each account
    assert task.run_loop.call_count == 3


@pytest.mark.parametrize("adverts,done", [(1, True), (99, False)])
def test_advert_over_the_city_is_closed(adverts, done):
    """Real advert of 2026-12-25: closing it uncovers the city, so the way back to the map is needed."""
    game, left = FakeGame(), [adverts]
    look = game.capture_game_area
    advert = cv2.imread(os.path.join(os.path.dirname(FIX), "event_boss", "advert_over_city.jpg"))
    game.capture_game_area = lambda: advert if left[0] else look()
    cleared = []

    def to_map():
        cleared.append(1)
        left[0] -= 1

    result = play(game, to_map=to_map)
    assert result.done is done and len(cleared) == min(adverts, 2)


@pytest.mark.parametrize("name", sorted(f[:-4] for f in os.listdir(FIX) if f.endswith(".png")))
def test_member_pages_are_not_taken_for_an_account_without_alliance(name):
    assert not em.without_alliance(em.read_text(frame(name)))
