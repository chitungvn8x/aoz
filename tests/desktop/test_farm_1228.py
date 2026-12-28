"""Four screens from the farm on 2026-12-28 that the bot read wrongly."""
import os
import sys

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import black_market as bm
import daily_job
import elite_monster as em
import ruins_exploration as ruins
import test_black_market as market_game
import test_elite_monster as elite_game
import test_ruins_exploration as ruins_game
from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask
from screen_text import ScreenText


def frame(name):
    img = cv2.imread(os.path.join(HERE, "fixtures", "farm_1228", name + ".png"))
    assert img is not None, name
    return img


# -- the "exit game" button was seen on other dialogs ---------------------------
def building_task():
    taps = []
    phone = type("Phone", (), {"click": lambda self, x, y: taps.append((x, y))})()
    return BuildingUpgradeTask(phone, BuildingUpgradeConfig(), sleep_fn=lambda s: None), taps


@pytest.mark.parametrize("name", ["alliance_war", "fleets_out", "city_glitter"])
def test_other_blue_buttons_are_not_the_exit_dialog(name):
    task, taps = building_task()
    assert not task._handle_exit_game_modal(frame(name)) and taps == []
    assert not task._is_exit_modal_present(frame(name))


@pytest.mark.parametrize("swapped", [False, True])
def test_real_exit_dialog_is_still_cancelled(swapped):
    shared = os.path.join(ROOT, "patterns", "Shared")
    title, button = (cv2.imread(os.path.join(shared, n)) for n in ("exit_game_dialog_title.png", "btn_exit_cancel_khong.png"))
    img = np.full((822, 400, 3), 25, np.uint8)
    img[350:350 + title.shape[0], 120:120 + title.shape[1]] = title
    img[415:415 + button.shape[0], 205:205 + button.shape[1]] = button
    if swapped:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    task, taps = building_task()
    task.entry_recovery = None                       # this file's own check, not the shared one
    assert task._handle_exit_game_modal(img) and task._is_exit_modal_present(img)
    assert taps == [(205 + button.shape[1] // 2, 415 + button.shape[0] // 2)]


# -- alliance war popup over the port -------------------------------------------
def test_alliance_war_popup_is_recognised():
    assert daily_job.is_alliance_war(frame("alliance_war"))
    assert not any(daily_job.is_alliance_war(frame(n)) for n in ("fleets_out", "city_glitter", "map_menu"))


class WarGame(market_game.FakeGame):
    """The popup comes up when the quest card jumps to the city."""

    def __init__(self, esc_works=True, **kw):
        super().__init__(**kw)
        self.esc_works, self.war, self.closed = esc_works, False, 0

    def _screen(self):
        return frame("alliance_war") if self.war else super()._screen()

    def _click(self, x, y):
        if self.war:
            assert y > 680, f"tapped the popup at {x},{y}"
            self.war, self.closed = False, self.closed + 1
            return
        before = self.page
        super()._click(x, y)
        if before == "quest_card" and self.page == "city" and not self.closed:
            self.war = True

    def send_key(self, key):
        if not self.war:
            return super().send_key(key)
        if self.esc_works:
            self.war, self.closed = False, self.closed + 1


@pytest.mark.parametrize("esc_works", [True, False])
def test_market_opens_after_the_popup_is_closed(tmp_path, esc_works):
    game = WarGame(esc_works)
    result = market_game.play(game, market_game.ledger(), tmp_path)
    assert game.closed == 1 and result.done and result.sold == 2, result.summary


# -- ruins while every fleet is gathering ----------------------------------------
class FullGame(ruins_game.FakeGame):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.after_send = "weird"

    def picture(self):
        return frame("fleets_out") if self.page == "weird" else super().picture()


def test_fleets_out_is_recognised():
    assert ruins.fleets_out(frame("fleets_out"))
    assert not any(ruins.fleets_out(frame(n)) for n in ("alliance_war", "city_glitter", "map_menu"))


def test_no_free_fleet_leaves_the_ruins_for_a_later_turn():
    game, ledger = FullGame(), ruins.RuinsLedger(ruins_game.Store(), "a")
    for _ in range(ruins.MAX_ATTEMPTS + 1):          # used to give up for the day after two of these
        result, _ = ruins_game.play(game, ledger)
        assert not result.done and result.marches == 0 and "đội xe" in result.summary and game.page == "map"
        assert not ledger.is_done()
    game.after_send = "map"
    result, _ = ruins_game.play(game, ledger)
    assert result.done and ledger.is_done()


# -- super monster: "Lien minh" was not read on the farm --------------------------
def blind(monkeypatch, strip_readable):
    real = em.read_text

    def read(img, crop=None, scale=2.5):
        text = real(img, crop, scale)
        if crop is None or (crop == (0, .95, 1, 1) and not strip_readable):
            text = ScreenText([l for l in text.lines if min(w.box[1] for w in l) < .95 * img.shape[0]],
                              text.width, text.height)
        return text
    monkeypatch.setattr(em, "read_text", read)


def test_menu_bar_is_read_again(monkeypatch):
    blind(monkeypatch, True)
    game = elite_game.FakeGame()
    result = elite_game.play(game)
    assert result.done and result.fights == 2 and not game.exit_dialog


def test_alliance_is_opened_by_position_when_the_bar_stays_unreadable(monkeypatch):
    blind(monkeypatch, False)
    game = elite_game.FakeGame()
    calls = []
    job = em.EliteMonster(game, sleep_fn=lambda s: None, to_map=lambda: calls.append(1) or (True, None))
    done, _ = job._play()
    assert done and job.fights == 2 and calls == [1] and not game.exit_dialog


def test_no_blind_tap_without_the_map(monkeypatch, tmp_path):
    blind(monkeypatch, False)
    game = elite_game.FakeGame()
    job = em.EliteMonster(game, sleep_fn=lambda s: None, to_map=lambda: (False, None), screenshot_dir=str(tmp_path))
    done, _ = job._play()
    assert not done and game.clicks == []


# -- quest: glittering water passed for the Growth tab ----------------------------
def test_city_is_never_the_growth_tab(monkeypatch):
    from quest_task import QuestConfig, QuestTask
    img = frame("city_glitter")
    img[45:75, 205:345] = np.clip(img[45:75, 205:345].astype(int) + 6, 0, 255).astype(np.uint8)
    taps = []
    phone = type("Phone", (), {"capture_game_area": lambda self: img.copy(),
                               "click": lambda self, x, y: taps.append((x, y)), "send_key": lambda self, k: None})()
    task = QuestTask(phone, QuestConfig())
    assert task.detector.detect_quest_growth(img)[0]             # the brightness check alone is still fooled
    monkeypatch.setattr("quest_task.time.sleep", lambda s: None)
    monkeypatch.setattr(task.detector, "detect_mc_quest_reward", lambda s: (True, 116.0))
    monkeypatch.setattr(task.detector, "detect_quest_button", lambda s: (True, .1, (90, 749, 140, 819)))
    clock = iter(range(0, 1000, 3))
    monkeypatch.setattr("quest_task.time.time", lambda: next(clock))
    task._open_quest()
    assert taps and taps[0] == (115, 784) and (125, 60) not in taps[:1]
