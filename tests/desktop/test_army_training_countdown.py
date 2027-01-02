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
from aoz_desktop.core import debug_frames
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


def _collection_task(monkeypatch, sequence, odd=("r1c1",)):
    task = ArmyTask(adapter=_Adapter())
    task.saved = []
    monkeypatch.setattr(debug_frames, "save_debug_frame", lambda *a: task.saved.append(a[-1]))
    reads = iter(sequence)
    calls = []
    monkeypatch.setattr(army_task.time, "sleep", lambda s: None)
    monkeypatch.setattr(task, "_open_army_menu", lambda: True)
    monkeypatch.setattr(task, "_capture", lambda: None)
    monkeypatch.setattr(task, "_detect_state", lambda s: ArmyState.ARMY_MENU_OPEN)
    monkeypatch.setattr(task, "_recover_to_main_city_best_effort", lambda: None)

    def states(_):
        calls.append(1)
        read = next(reads)
        return {slot: read if slot in odd else ArmySlotState.NOT_READY for slot in COLLECT_SLOT_IDS}

    monkeypatch.setattr(task, "detect_collection_slot_states", states)
    return task, calls


def test_slot_hidden_by_a_toast_is_read_again(monkeypatch):
    task, calls = _collection_task(monkeypatch, [ArmySlotState.UNKNOWN, ArmySlotState.NOT_READY])
    assert task.run_collection(close_menu_on_exit=False).success
    assert len(calls) == 2


def test_no_readable_slot_still_fails(monkeypatch):
    task, calls = _collection_task(monkeypatch, [ArmySlotState.UNKNOWN] * 10, odd=COLLECT_SLOT_IDS)
    result = task.run_collection(close_menu_on_exit=False)
    assert not result.success and result.result_type == "FAILED" and task.saved == []
    assert len(calls) == 1 + ArmyTask.COLLECTION_UNKNOWN_RESCANS


def test_one_odd_slot_is_left_alone(monkeypatch):
    """City Lv.8-9: the second barracks was never read and all 210 runs ended there (farm, 2026-12-30)."""
    task, calls = _collection_task(monkeypatch, [ArmySlotState.UNKNOWN] * 10, odd=("r1c2",))
    result = task.run_collection(close_menu_on_exit=False)
    assert result.success and result.result_type == "PARTIAL_SUCCESS"
    assert result.summary.endswith("bỏ qua ô không nhận ra: Doanh trại dũng sĩ 2")
    assert task.saved == ["unknown_slot_r1c2"]
    assert len(calls) == 1 + ArmyTask.COLLECTION_UNKNOWN_RESCANS


TOP_ROW = ("r1c1", "r1c2", "r1c3")


@pytest.mark.parametrize("looks", [3, 5, ArmyTask.COLLECTION_RIBBON_RESCANS])
def test_event_ribbon_over_the_top_row_is_waited_out(monkeypatch, looks):
    """Farm, 2027-01-02: 14 runs left finished soldiers behind a ribbon that was gone seconds later."""
    reads = [ArmySlotState.UNKNOWN] * looks + [ArmySlotState.READY, ArmySlotState.NOT_READY]
    task, calls = _collection_task(monkeypatch, reads, odd=TOP_ROW)
    claimed = []
    monkeypatch.setattr(task, "_click_collect", lambda facility, slot_id=None: claimed.append(slot_id) or True)
    result = task.run_collection(close_menu_on_exit=False)
    assert result.success and result.result_type == "SUCCESS" and result.collected_count == 1
    assert claimed == ["r1c1"] and task.saved == [] and len(calls) == looks + 2


def test_top_row_that_stays_covered_is_left_alone(monkeypatch):
    task, calls = _collection_task(monkeypatch, [ArmySlotState.UNKNOWN] * 20, odd=TOP_ROW)
    result = task.run_collection(close_menu_on_exit=False)
    assert result.success and result.result_type == "PARTIAL_SUCCESS" and task.saved == ["unknown_slot_r1c1_r1c2_r1c3"]
    assert len(calls) == 1 + ArmyTask.COLLECTION_RIBBON_RESCANS


def test_second_pass_adds_to_the_first(monkeypatch):
    task, _ = _collection_task(monkeypatch, [ArmySlotState.READY, ArmySlotState.NOT_READY], odd=TOP_ROW)
    monkeypatch.setattr(task, "_click_collect", lambda facility, slot_id=None: True)
    task.collected_count = 4
    assert task.run_collection(close_menu_on_exit=False, again=True).collected_count == 5


def test_building_not_built_yet_is_no_odd_slot(monkeypatch):
    pytest.importorskip("winrt.windows.media.ocr")
    screen = _screen("ready")                            # its technology workshop says "Chưa xây dựng"
    screen[190:265, 88:166] = screen[265:340, 88:166]
    task = ArmyTask(adapter=_Adapter())
    monkeypatch.setattr(task, "detect_training_slot_hits", lambda s: [])
    states = task.detect_collection_slot_states(screen)
    assert states.pop("r1c2") == ArmySlotState.NOT_READY and set(states.values()) == {ArmySlotState.READY}
