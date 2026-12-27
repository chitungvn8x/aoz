"""Ke hoach phuc hung tan the va Ke hoach 7 ngay: phat lai ban ghi cua nguoi choi, moi man hinh phai ra dung thao tac do."""
import os
import sys

import cv2
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import revival_plan_task as rp  # noqa: E402
import seven_day_plan_task as sd  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "revival_plan")
ESC = "esc"


def frame(name):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    assert img is not None, name
    return img


class Replay:
    """Tung buoc: (anh, thao tac dung). Sai thao tac thi dung ngay."""

    def __init__(self, steps):
        self.steps, self.i, self.swipes = steps, 0, 0

    def capture(self):
        return frame(self.steps[min(self.i, len(self.steps) - 1)][0])

    def _do(self, action):
        assert self.i < len(self.steps), f"thua thao tac {action}"
        name, want = self.steps[self.i]
        if want == ESC or action == ESC:
            assert want == action, f"{name}: can {want}, da lam {action}"
        else:
            assert abs(want[0] - action[0]) <= 26 and abs(want[1] - action[1]) <= 22, f"{name}: can {want}, da bam {action}"
        self.i += 1

    def click(self, x, y):
        self._do((x, y))

    def press_esc(self):
        self._do(ESC)

    def swipe(self, *a, **k):
        self.swipes += 1


def play(cls, steps, **state):
    game = Replay(steps)
    task = cls(game, entry_recovery=game, sleep_fn=lambda s: None)
    reset = task._reset_flow

    def with_state():
        reset()
        for key, value in state.items():
            setattr(task, key, value)
    task._reset_flow = with_state
    task.run()
    res = task.last_result()
    return game, task, res


TABLET, CLAIM, OUTSIDE = (30, 690), (200, 648), (250, 122)     # ESC khong dong duoc bang nhiem vu
OPEN = ("city_tablet", TABLET)
GO = [("ring_building", (200, 397))]
END = ("city_seven", None)                    # Su kien Hot khong co huy hieu


def finished(steps, cls=rp.RevivalPlanTask, **state):
    game, task, res = play(cls, steps + [END], **state)
    assert res.success and game.i == len(steps), (game.i, steps[min(game.i, len(steps) - 1)], res.summary)
    return task, res


CLOSE = [("plan_ready", CLAIM), ("quest_reward", ESC), ("chapter_done", CLAIM)]


@pytest.mark.parametrize("steps,stat", [
    # chieu mo cao cap, roi nang cap si quan
    ([("plan_recruit", (342, 468)), ("dialog", (356, 74)), *GO, ("ring_menu", (296, 432)), ("recruit", (276, 734)),
      ("recruited", (295, 699)), ("recruit_empty", ESC)], {"recruits": 1}),
    ([("plan_officer", (342, 511)), *GO, ("ring_menu_officer", (160, 474)), ("officer", (360, 733)),
      ("officer_up", (311, 517)), ("officer_ready", (346, 467)), ("officer_done", ESC), ("officer", ESC)],
     {"officer_levels": 1}),
    ([("plan_train", (342, 516)), *GO, ("ring_menu_train", (285, 440)), ("train", (300, 817)), ("chest", (199, 613)),
      ("training", (280, 811)), ("train_speed", (200, 588)), ("train_waste", (200, 465)), ("train", ESC)],
     {"trainings": 1, "speedups_used": 1}),
    ([("plan_appoint", (342, 516)), *GO, ("ring_menu", (241, 470)), ("appoint", (76, 779)), ("appoint_pick", (200, 680)),
      ("appoint_full", ESC)], {"appointed": 1}),
    ([("plan_research", (342, 516)), *GO, ("ring_menu", (296, 432)), ("science", (292, 262)), ("science_tree", (200, 203)),
      ("science_start", (285, 632)), ("science_running", (354, 796)), ("science_busy", (300, 490)),
      ("science_speed", (200, 588)), ("train_waste", (200, 465)), ("science_finished", ESC)],
     {"researches": 1, "speedups_used": 1}),
    ([("plan_upgrade", (342, 513)), *GO, ("ring_menu", (296, 432)), ("upgrade_free", (100, 815)), ("upgrade_paid", ESC)],
     {"free_upgrades": 1}),
])
def test_each_quest_is_done_like_the_player_then_the_chapter_is_claimed(steps, stat):
    before_exit = [("plan_upgrade2", (342, 512)), *GO, ("ring_menu", (296, 432)), ("upgrade_paid", (300, 815)),
                   ("team_locked", ESC), ("upgrade_paid", ESC), OPEN, ("plan_upgrade2", OUTSIDE)]
    task, res = finished([OPEN, *steps, OPEN, *CLOSE, *before_exit])
    assert {k: task.stats[k] for k in stat} == stat and task.stats["chapters"] == 1
    assert "doi xay dung dang ban" in res.summary and task.stats["upgrades"] == 0


def test_recruiting_never_continues_without_a_ticket():
    task, res = finished([OPEN, ("plan_recruit", (342, 468)), *GO, ("ring_menu", (296, 432)), ("recruit_empty", ESC),
                          OPEN, ("plan_recruit", (342, 511)), *GO,
                          ("ring_menu_officer", (160, 474)), ("officer_done", (311, 517)), ("officer_done", (311, 590)),
                          ("officer_done", (311, 661)), ("officer_done", ESC),
                          ("officer", ESC), OPEN, ("plan_recruit", OUTSIDE)])
    assert "het ve chieu mo si quan" in res.summary and task.stats["recruits"] == 0


def test_single_recruit_result_is_confirmed():
    game, _, _ = play(rp.RevivalPlanTask, [("recruited_one", (200, 793)), ("recruit_empty", ESC), ("city_seven", None)],
                      _plan_done=True, _acted=True)
    assert game.i == 2


def test_free_ordinary_recruit_uses_the_left_button():
    img = frame("recruit_free")
    assert rp.red_pixels(img, 8, 717, 192, 743, 170, 170) < 8
    assert rp.red_pixels(frame("recruit_empty"), 208, 717, 392, 743, 170, 170) >= 8


def test_hall_rewards_only_when_the_badge_is_red():
    steps = [("city_hot", (376, 165)), ("road_ready", (94, 63)), ("road_ready2", (126, 441)), ("quest_reward", ESC),
             ("road_done", ESC)]
    task, _ = finished(steps, _plan_done=True)
    assert task.stats["level_rewards"] == 1
    task, _ = finished([], _plan_done=True)
    assert task.stats["level_rewards"] == 0


def test_guide_ring_is_not_seen_where_there_is_none():
    for name in ("city_tablet", "plan_ready", "recruit_empty", "seven", "city_seven", "train", "appoint_full"):
        assert rp.find_ring(frame(name)) is None, name


def test_seven_day_plan_claims_then_leaves():
    steps = [("city_seven", (372, 275)), ("seven", (354, 595)), ("quest_reward", ESC), ("seven2", (354, 702)),
             ("quest_reward", ESC), ("seven_jumped", (354, 676)), ("quest_reward", ESC), ("seven_done", (27, 57))]
    game, task, res = play(sd.SevenDayPlanTask, steps + [("city_seven_empty", None)])
    assert res.success and game.i == len(steps), (game.i, res.summary)
    assert task.stats["claims"] == 3 and game.swipes == 1


def test_seven_day_plan_waits_for_a_page_that_opens_slowly():
    """Farm 27/12 phone 5: bam bieu tuong xong van con thay thanh pho 2 giay, task bao xong roi bang moi hien len."""
    steps = [("city_seven", (372, 275)), ("city_seven", None), ("seven_done", (27, 57))]
    game = Replay(steps + [("city_seven_empty", None)])
    shots = {"n": 0}

    def capture():
        shots["n"] += game.i == 1
        if game.i == 1 and shots["n"] == 4:           # ba anh van la thanh pho, anh thu tu bang moi mo
            game.i = 2
        return frame(game.steps[min(game.i, len(game.steps) - 1)][0])
    game.capture = capture
    task = sd.SevenDayPlanTask(game, entry_recovery=game, sleep_fn=lambda s: None)
    task.run()
    assert task.last_result().success and game.i == 3 and shots["n"] == 4


def test_seven_day_plan_page_that_never_opens_ends_the_task():
    game, task, res = play(sd.SevenDayPlanTask, [("city_seven", (372, 275)), ("city_seven", None)])
    assert res.success and game.i == 1 and task._open_waits == 8


def test_seven_day_plan_does_nothing_without_a_gift_or_after_the_event():
    assert "chua co qua" in play(sd.SevenDayPlanTask, [("city_seven_empty", None)])[2].summary
    img = frame("city_seven")
    img[:, 340:] = 0
    game = Replay([("city_seven", None)])
    game.capture = lambda: img
    task = sd.SevenDayPlanTask(game, entry_recovery=game, sleep_fn=lambda s: None)
    task.run()
    assert "da het 7 ngay" in task.last_result().summary and task.last_result().success


def test_no_speedup_left_never_taps_near_the_gold_button():
    """Het tang toc nghien cuu: chi con nut 12 vang o giua. Phai roi di, khong bam gi trong bang."""
    task, res = finished([OPEN, ("plan_research", (342, 516)), *GO, ("ring_menu", (296, 432)), ("science", (292, 262)),
                          ("science_tree", (200, 203)), ("science_start", (285, 632)), ("science_running", (354, 796)),
                          ("science_busy_gold", ESC), ("science_running", ESC), OPEN, ("plan_research", OUTSIDE)])
    assert "khong con tang toc rieng" in res.summary and task.stats["speedups_used"] == 0


def test_speedup_button_is_told_apart_from_the_gold_button():
    assert rp.is_blue_button(frame("science_busy"), (300, 498)) and rp.is_blue_button(frame("training"), (280, 811))
    assert not rp.is_blue_button(frame("science_busy_gold"), (300, 498))
    for name, gold in (("science_busy", (120, 505)), ("science_busy_gold", (200, 505)), ("training", (122, 811))):
        assert not rp.is_blue_button(frame(name), gold), name


def test_commander_skill_uses_one_point_only():
    quest = {"_quest": rp.QuestRow(513, False, "diemsang1congnghechihuybatk", "0/1")}
    steps = [("city_seven", (369, 798)), ("profile", (328, 353)), ("commander", (200, 233)),
             ("commander_skill", (277, 535)), ("commander_skill", ESC), ("commander_no_ring", ESC), ("profile", ESC)]
    game, task, res = play(rp.RevivalPlanTask, steps + [END], _plan_done=True, **quest)
    assert res.success and game.i == len(steps) and not task._blocked, (game.i, res.summary)


@pytest.mark.parametrize("label,spot", [
    ("diemsang1congnghechihuybatk", None),
    ("bdnhiem2siquantrongtrungtamchihuy", (241, 470)), ("tienhanhchieumesiquanthudng1lan", (295, 425)),
    ("tienhanh1lanthangsaosiquan", (157, 470)), ("capciasiquanbatkdatlv3", (157, 470)),
    ("tichluychieume10donvibinhsitoidoanhtroidungsi", None)])
def test_command_centre_menu_without_a_guide_ring(label, spot):
    name = rp.menu_for(label)
    found = rp.find_menu_icon(frame("menu_officer_no_ring"), name) if name else None
    assert found == spot or (abs(found[0] - spot[0]) <= 4 and abs(found[1] - spot[1]) <= 4)


def test_research_without_a_guide_ring():
    icon = rp.find_menu_icon(frame("menu_no_ring"), "menu_research")
    assert icon is not None
    techs = rp.find_open_techs(frame("tech_choice"))
    assert any(fresh for _, fresh in techs)


def test_second_convoy_is_opened_with_ordinary_resources():
    task, res = finished([OPEN, ("plan_research", (342, 516)), *GO, ("convoy", (125, 164)), ("convoy_open", (200, 623)),
                          ("convoy_after", ESC), OPEN, ("plan_ready", CLAIM), ("quest_reward", ESC),
                          ("chapter_done", CLAIM), OPEN, ("plan_upgrade2", (342, 512)), *GO,
                          ("ring_menu", (296, 432)), ("upgrade_paid", (300, 815)), ("team_locked", ESC),
                          ("upgrade_paid", ESC), OPEN, ("plan_upgrade2", OUTSIDE)])
    assert task.stats["chapters"] == 1


STAR = {"_quest": rp.QuestRow(490, False, "tienhanh1lanthangsaosiquan", "0/1")}


def test_star_up_picks_the_officer_with_enough_own_pieces():
    task, _ = finished([*GO, ("menu_officer_no_ring", (157, 470)), ("star_other", (130, 798)), ("star_pick", (368, 690)), ("star_ready", (200, 704)), ("star_done", (200, 580)),
                        ("star_other", ESC)], _plan_done=True, **STAR)
    assert task.stats["officer_stars"] == 1 and task.stats["officer_levels"] == 0


def test_forced_relocation_guide_is_left_to_the_player():
    """Vao lien minh lan dau, game bat dung "Di doi lanh tho": dung lai, khong bam vao Tui do."""
    game, _, res = play(rp.RevivalPlanTask, [("city_forced_bag", TABLET)] * 2 + [("city_forced_bag", None)])
    assert not res.success and game.i == 2 and "Di doi lanh tho" in res.summary


HELP = {"_quest": rp.QuestRow(513, False, "tienhanhtrogiuplienminh2lan", "0/2")}


def test_alliance_help_taps_the_badge_then_checks_the_plan():
    game, task, res = play(rp.RevivalPlanTask, [("city_help_badge", (306, 754)), ("city_tablet", TABLET),
                                                ("plan_upgrade2", (342, 512)), ("ring_building", None)], **HELP)
    assert game.i == 3 and not task._blocked


def test_alliance_help_waits_when_nobody_needs_it():
    task, res = finished([("city_seven", None)][:0], _plan_done=True, **HELP)
    assert "chua ai trong lien minh can tro giup" in res.summary


def test_upgrade_button_is_tapped_below_a_raised_rescue_banner():
    game = Replay([("menu_upgrade_banner_high", None)])
    x, y = rp.RevivalPlanTask(game, entry_recovery=game)._upgrade_menu(frame("menu_upgrade_banner_high"))
    assert abs(x - 132) <= 12 and 470 <= y <= 492


def test_star_up_never_uses_shared_pieces():
    task, res = finished([*GO, ("star_none", ESC), ("star_other", ESC)], _plan_done=True, **STAR)
    assert task.stats["officer_stars"] == 0 and "chua du manh rieng" in res.summary


def test_zombie_quest_is_left_out_because_it_needs_the_world_map(monkeypatch):
    """Phone 4, 2026-12-26: "Tiep tuc" dua ra ban do the gioi, task dung cho toi khi bao loi."""
    real = rp.read_row
    seen = []

    def read(img, y, done):
        row = real(img, y, done)
        seen.append(row.label)
        return type(row)(**{**row.__dict__, "label": "tleudietzombielv11lin"})
    monkeypatch.setattr(rp, "read_row", read)
    task = rp.RevivalPlanTask(None, sleep_fn=lambda s: None, config=rp.RevivalPlanConfig(dry_run=True))
    taps = []
    task._tap = lambda point, why: taps.append(why)
    img = frame("plan_train")
    task._on_plan(img, rp.read_text(img))
    assert seen and not any(t.startswith("Tiep tuc") for t in taps) and task._blocked
