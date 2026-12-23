"""
On phones a running training shows a white 'MM:SS' above the anchored idle box.
It was read as UNKNOWN, so army_task failed twice while everything was fine
(Farm_Phone_02, 2026-12-23).
"""

from __future__ import annotations

import os

import cv2
import numpy as np
import pytest

import army_task
from army_task import COLLECT_SLOT_IDS, ArmySlotState, ArmyState, ArmyTask

_FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


class _Adapter:
    device_type = "PHONE"
    target_width = 400
    norm_height = 822


def _screen(name):
    crop = cv2.imread(os.path.join(_FIXTURES, f"army_slots_{name}.png"))
    screen = np.zeros((822, 400, 3), dtype=np.uint8)
    screen[190:190 + crop.shape[0], :crop.shape[1]] = crop
    return screen


@pytest.mark.parametrize("name,expected", [
    ("training", ArmySlotState.NOT_READY),
    ("idle", ArmySlotState.NOT_READY),
    ("ready", ArmySlotState.READY),
])
def test_slot_states_on_real_phone_frames(name, expected):
    states = ArmyTask(adapter=_Adapter()).detect_collection_slot_states(_screen(name))
    assert states == {slot: expected for slot in COLLECT_SLOT_IDS}


@pytest.mark.parametrize("name,hits", [("training", list(COLLECT_SLOT_IDS)), ("idle", []), ("ready", [])])
def test_only_timers_count_as_training(name, hits):
    assert ArmyTask(adapter=_Adapter()).detect_training_slot_hits(_screen(name)) == hits


def _collection_task(monkeypatch, sequence):
    task = ArmyTask(adapter=_Adapter())
    reads = iter(sequence)
    calls = []
    monkeypatch.setattr(army_task.time, "sleep", lambda s: None)
    monkeypatch.setattr(task, "_open_army_menu", lambda: True)
    monkeypatch.setattr(task, "_capture", lambda: None)
    monkeypatch.setattr(task, "_detect_state", lambda s: ArmyState.ARMY_MENU_OPEN)
    monkeypatch.setattr(task, "_recover_to_main_city_best_effort", lambda: None)

    def states(_):
        calls.append(1)
        return {slot: next(reads) if slot == "r1c1" else ArmySlotState.NOT_READY for slot in COLLECT_SLOT_IDS}

    monkeypatch.setattr(task, "detect_collection_slot_states", states)
    return task, calls


def test_slot_hidden_by_a_toast_is_read_again(monkeypatch):
    task, calls = _collection_task(monkeypatch, [ArmySlotState.UNKNOWN, ArmySlotState.NOT_READY])
    assert task.run_collection(close_menu_on_exit=False).success
    assert len(calls) == 2


def test_slot_that_stays_unknown_still_fails(monkeypatch):
    task, calls = _collection_task(monkeypatch, [ArmySlotState.UNKNOWN] * 10)
    assert not task.run_collection(close_menu_on_exit=False).success
    assert len(calls) == 1 + ArmyTask.COLLECTION_UNKNOWN_RESCANS
