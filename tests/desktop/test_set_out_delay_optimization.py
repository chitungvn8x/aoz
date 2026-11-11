"""Targeted acceptance tests for EasyOCR prewarm and Set Out latency timing."""

from __future__ import annotations

import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

import gather_scheduler
import gather_task
from formation_ratio import FormationLandmarks, save_formation_preset


def _reset_easyocr_singleton():
    gather_scheduler._EASYOCR_READER = None
    gather_scheduler._EASYOCR_INIT_THREAD = None
    gather_scheduler._EASYOCR_READER_LOCK = threading.Lock()
    gather_scheduler._EASYOCR_THREAD_LOCK = threading.Lock()


def test_async_prewarm_is_daemon_thread_safe_and_initializes_once():
    _reset_easyocr_singleton()
    started = threading.Event()
    release = threading.Event()
    calls = []
    reader = object()

    def make_reader(*args, **kwargs):
        calls.append((args, kwargs))
        started.set()
        assert release.wait(2.0)
        return reader

    fake_easyocr = SimpleNamespace(Reader=make_reader)
    with patch.dict(sys.modules, {"easyocr": fake_easyocr}):
        first = gather_scheduler.prewarm_easyocr_reader(async_init=True)
        assert isinstance(first, threading.Thread)
        assert first.daemon is True
        assert started.wait(1.0)
        second = gather_scheduler.prewarm_easyocr_reader(async_init=True)
        assert second is first
        release.set()
        first.join(timeout=2.0)

    assert not first.is_alive()
    assert gather_scheduler.get_easyocr_reader() is reader
    assert len(calls) == 1
    _reset_easyocr_singleton()


def test_gather_task_constructor_starts_async_easyocr_prewarm():
    adapter = MagicMock()
    config = gather_task.GatherConfig(resource_type="oil_field")
    sentinel_thread = object()

    with (
        patch.object(
            gather_task.gather_scheduler,
            "prewarm_easyocr_reader",
            return_value=sentinel_thread,
        ) as prewarm,
        patch.object(gather_task, "GatherFrame", side_effect=FileNotFoundError("missing")),
        patch.object(gather_task.os.path, "exists", return_value=False),
        patch.object(gather_task.os, "makedirs"),
    ):
        task = gather_task.GatherTask(adapter, config)

    prewarm.assert_called_once_with(async_init=True)
    assert task._easyocr_prewarm is sentinel_thread


class _SetOutFrame:
    boxes = {"set_out": ((0.1, 0.1), (0.2, 0.2))}

    def __init__(self):
        self.clicks = 0

    def click_box(self, name, adapter, screenshot):
        assert name == "set_out"
        self.clicks += 1
        adapter.click(275, 434)
        return True


def test_set_out_logs_monotonic_ocr_and_total_elapsed(capsys):
    task = gather_task.GatherTask.__new__(gather_task.GatherTask)
    frame = _SetOutFrame()
    task.frames = {"gather_formation": frame}
    task.config = SimpleNamespace(fleet_count=None)
    task.adapter = MagicMock()
    task.set_out_button_vn = None
    task.successful_dispatches = 0
    screenshot = np.zeros((652, 400, 3), dtype=np.uint8)

    with (
        patch.object(gather_scheduler, "read_formation_travel_time", return_value=241),
        patch.object(
            gather_task.time,
            "perf_counter",
            side_effect=[100.0, 101.0, 101.12, 102.0],
        ),
    ):
        assert task._click_set_out(screenshot) is True

    output = capsys.readouterr().out
    assert "[TIMING] Travel time OCR read -> elapsed: 0.12s (travel_sec=241s)" in output
    assert "[TIMING] Set Out button clicked -> total elapsed from formation complete: 2.00s" in output
    assert task.last_travel_time_seconds == 241
    assert task._pending_fleet_travel_time == 241
    assert frame.clicks == 1


class _PresetLandmarks:
    def get_save_floppy_coord(self, adapter=None):
        return 200, 100

    def get_save_dialog_slot_coord(self, slot_index=1, adapter=None):
        return 100 + slot_index, 340

    def get_confirm_overwrite_coord(self, adapter=None, screenshot=None):
        return 275, 349

    check_and_click_confirm_overwrite = FormationLandmarks.check_and_click_confirm_overwrite


class _PresetAdapter:
    def __init__(self, reject_first=False):
        self.clicks = []
        self.reject_first = reject_first

    def click(self, x, y):
        self.clicks.append((x, y))
        if self.reject_first and len(self.clicks) == 1:
            return False
        return None


def test_save_preset_uses_three_safe_point_three_second_waits_and_timing(capsys):
    adapter = _PresetAdapter()
    sleeps = []

    with patch("formation_ratio.time.perf_counter", side_effect=[10.0, 10.3]):
        ok = save_formation_preset(
            adapter,
            slot_index=2,
            sleep_fn=sleeps.append,
            landmarks=_PresetLandmarks(),
        )

    assert ok is True
    assert adapter.clicks == [(200, 100), (102, 340), (275, 349)]
    assert sleeps == [0.3, 0.3, 0.3]
    assert "[TIMING] Preset Overwrite confirmed -> elapsed: 0.30s" in capsys.readouterr().out


def test_save_preset_remains_fail_closed_when_adapter_rejects_click():
    adapter = _PresetAdapter(reject_first=True)
    sleeps = []

    ok = save_formation_preset(
        adapter,
        slot_index=1,
        sleep_fn=sleeps.append,
        landmarks=_PresetLandmarks(),
    )

    assert ok is False
    assert adapter.clicks == [(200, 100)]
    assert sleeps == []

