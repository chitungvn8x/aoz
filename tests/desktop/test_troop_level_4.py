"""Lv.4 troops per building: the padlocks on the level tabs tell which building has them open."""
import os

import cv2
import numpy as np
import pytest

import army_task as at
from aoz_desktop.core.task_registry import get_default_config, get_task_ui_schema

TABS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "troop_tabs")


def frame(name, height=822, shift=0):
    tabs = cv2.imread(os.path.join(TABS, name + ".png"))
    img = np.zeros((height, 400, 3), np.uint8)
    img[shift:shift + len(tabs)] = tabs
    return img


@pytest.mark.parametrize("name, level", [
    ("camp_4_locked", 3), ("camp_4_locked_training", 3), ("camp_3_locked", 2), ("workshop_3_locked", 2),
    ("workshop_all_open", 4), ("workshop_all_open_lime", 4)])
def test_real_tabs(name, level):
    assert at.open_troop_level(frame(name)) == level
    assert at.open_troop_level(frame(name, 844, 22)) == level            # S10+: the strip sits below the camera hole


def test_other_frame_sizes_are_not_guessed():
    assert at.open_troop_level(None) is None
    assert at.open_troop_level(np.zeros((960, 540, 3), np.uint8)) is None


class Run(at.ArmyTask):
    """run_recruitment() over buildings given as tab pictures; ``poor``: levels that open the resource popup."""

    def __init__(self, buildings, poor=(), **cfg):
        super().__init__(object(), at.ArmyConfig(**cfg))
        self.left, self.poor, self.pressed, self.tab, self.popup = list(buildings), poor, [], None, False

    def _open_army_menu(self): return True
    def _close_army_menu(self): return True
    def _recover_to_main_city_best_effort(self): return True
    def _capture(self): return frame(self.left[0]) if self.left else frame("camp_4_locked")
    def _detect_state(self, ss): return at.ArmyState.ARMY_MENU_OPEN
    def detect_idle_slots(self, ss): return ["barracks"] if self.left else []
    def detect_idle_slot_hits(self, ss): return []
    def detect_collect_targets(self, ss): return []
    def _click_slot_idle(self, facility): return True
    def _is_present(self, name, ss): return self.popup if name == "frame_resource_popup" else name == "frame_level_tab_strip"

    def _click_strip_offset(self, name, offset, ss):
        self.tab = {v: k for k, v in at.LEVEL_STRIP_OFFSETS.items()}[offset]
        return True

    def _select_troop_type(self, level, slot, screenshot=None):
        assert level == self.tab
        return True, None

    def _click_recruit(self):
        self.pressed.append(self.tab)
        self.popup = self.tab in self.poor
        return True

    def _press_esc(self):
        if self.popup:
            self.popup = False
        elif self.left:
            self.left.pop(0)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(at.time, "sleep", lambda s: None)


CITY = ["camp_4_locked", "workshop_all_open", "camp_3_locked"]


@pytest.mark.parametrize("cfg, pressed", [
    ({"target_level": 1}, [1, 1, 1]),
    ({"target_level": 1, "auto_level_4": True}, [1, 4, 1]),
    ({"target_level": 3, "auto_level_4": True}, [3, 4, 2]),
    ({"target_level": 4}, [3, 4, 2])])                                   # a locked level is never pressed
def test_level_per_building(cfg, pressed):
    task = Run(CITY, **cfg)
    assert task.run_recruitment().success
    assert task.pressed == pressed == [s["level"] for s in task.training_slots]


def test_too_dear_level_4_falls_back_to_the_chosen_level():
    task = Run(["workshop_all_open", "workshop_all_open"], poor=(4,), target_level=2, auto_level_4=True)
    result = task.run_recruitment()
    assert result.success and not result.resource_terminated and task.pressed == [4, 2, 4, 2]


def test_nothing_affordable_still_ends_as_before():
    task = Run(["workshop_all_open"], poor=(4, 2), target_level=2, auto_level_4=True)
    assert task.run_recruitment().result_type == at.ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value
    assert task.pressed == [4, 2]


def test_box_is_off_unless_ticked():
    assert get_task_ui_schema("army_task")["auto_level_4"]["default"] is False
    assert get_default_config("army_task")["auto_level_4"] is False
    assert at.ArmyConfig.from_dict({"auto_level_4": "false"}).auto_level_4 is False


def test_level_0_is_the_highest_open_level():
    task = Run(CITY, target_level=0)
    assert task.run_recruitment().success and task.pressed == [3, 4, 2]


def test_level_0_goes_down_while_the_level_is_too_dear():
    task = Run(["workshop_all_open", "camp_4_locked"], poor=(4, 3), target_level=0, auto_level_4=True)
    result = task.run_recruitment()
    assert result.success and not result.resource_terminated and task.pressed == [4, 3, 2, 3, 2]


def test_level_0_without_resources_ends_as_before():
    task = Run(["workshop_all_open"], poor=(4, 3, 2, 1), target_level=0)
    assert task.run_recruitment().result_type == at.ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value
    assert task.pressed == [4, 3, 2, 1]


def test_level_0_with_unreadable_padlocks_tries_downwards(monkeypatch):
    monkeypatch.setattr(at, "open_troop_level", lambda img: None)
    task = Run(["camp_3_locked"], target_level=0)
    press = task._click_recruit
    task._click_recruit = lambda: task.tab <= 2 and press()          # a locked level has no recruit button
    assert task.run_recruitment().success and task.pressed == [2]


def test_a_slot_that_stays_idle_does_not_loop():
    task = Run(["camp_4_locked"] * 50, target_level=1)
    assert task.run_recruitment().success and len(task.pressed) == 8


def test_level_4_without_a_recruit_button_falls_back_to_the_chosen_level():
    """Apricot, 2027-01-02: the tab was open, the button was not found, and nothing was recruited at all."""
    task = Run(["workshop_all_open", "camp_4_locked"], target_level=2, auto_level_4=True)
    press = task._click_recruit
    task._click_recruit = lambda: task.tab != 4 and press()
    assert task.run_recruitment().success and task.pressed == [2, 2]


@pytest.mark.parametrize("unread, opened", [(0, True), (2, True), (9, False)])
def test_the_drawer_is_looked_for_again_while_the_screen_changes(unread, opened):
    class Opening(at.ArmyTask):
        looks, tapped = 0, False

        def _capture(self): return frame("camp_4_locked")

        def _detect_state(self, ss):
            self.looks += 1
            if self.looks <= unread:
                return at.ArmyState.UNKNOWN
            return at.ArmyState.ARMY_MENU_OPEN if self.tapped else at.ArmyState.ENTRY

        def _click_strip_offset(self, name, offset, ss):
            self.tapped = True
            return True

    task = Opening(object(), at.ArmyConfig())
    assert task._open_army_menu() is opened and task.looks <= 6
