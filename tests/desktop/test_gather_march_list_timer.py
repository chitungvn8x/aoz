"""Gather wake time read from the World Map march list (Mode B / queue-full).

2026-12-20 farm log: 19/19 Mode B reads and 98/98 queue-full reads failed
because patterns/Gather/frame_march_queue_bar.* was never shipped, so every
account fell back to the 60-min schedule.  The timer is now read from the
"Thu thập (Tiến hành) HH:MM:SS" bars located by their green right button.
"""

import os
import sys

import numpy as np
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fleet_tracker  # noqa: E402
from fleet_tracker import FleetTracker, _parse_bar_timer, read_march_rows  # noqa: E402

GREEN = (40, 180, 40)  # BGR, inside the HSV green range used by _find_bar_rows


def _map_with_rows(row_tops, h=822, w=400):
    img = np.full((h, w, 3), 60, dtype=np.uint8)
    for top in row_tops:
        img[top:top + 25, 125:195] = GREEN  # right-hand "Quay về" button
        img[top:top + 25, 30:125] = GREEN   # status bar with the timer
    return img


class FakeReader:
    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = 0

    def readtext(self, _img, detail=0, paragraph=False):
        self.calls += 1
        return [self.texts.pop(0)] if self.texts else []


@pytest.mark.parametrize("text, expected", [
    ("Thu thap (Tien hanh) | 01.45.58", 6358),
    ("Thuulap (ien hanh) | 08.16", 496),
    ("ThuUiap (iei lianh) | 01.3241", 5561),     # one separator dropped
    ("Thujtiap (len hanh) | 0133.21", 5601),
    ("Thuulap (Quay ve) | 00 40", 40),
    ("Thu tiap (ien hanh) | 3 | 05*41.17", 20477),  # live S10+ 2026-12-21
    ("Thu thap (Tien hanh) | 02.31348", None),    # garbled: no guess
    ("Thu thap (Tien hanh)", None),
])
def test_parse_bar_timer(text, expected):
    assert _parse_bar_timer(text) == expected


def test_read_march_rows_reads_gathering_and_skips_returning(monkeypatch):
    monkeypatch.setattr(fleet_tracker, "_top_inset", lambda _s: 0)
    img = _map_with_rows([124, 158])
    reader = FakeReader(["Thuthap (Tien hanh) | 02.59.48", "Thu thap (Quay ve) | 14.21"])
    rows = read_march_rows(img, ocr_reader=reader)
    assert [r["seconds"] for r in rows] == [10788, 861]
    assert [r["gathering"] for r in rows] == [True, False]
    assert rows[0]["row"][0] == 124


def test_read_march_queue_gather_time_uses_march_list_without_bar_template(monkeypatch):
    import gather_scheduler
    monkeypatch.setattr(fleet_tracker, "_top_inset", lambda _s: 0)
    img = _map_with_rows([124, 158])
    reader = FakeReader(["Thu thap (Tien hanh) | 01.45.58", "Thu thap (Tien hanh) | 02.59.48"])
    sec = gather_scheduler.read_march_queue_gather_time(
        img, pattern_dir=os.path.join(ROOT, "patterns", "Gather"), ocr_reader=reader,
        default_fallback_seconds=None,
    )
    assert sec == 10788


def test_list_toggle_requires_more_label(monkeypatch):
    monkeypatch.setattr(fleet_tracker, "_top_inset", lambda _s: 0)
    img = _map_with_rows([124, 158])
    monkeypatch.setattr(FleetTracker, "_find_dropdown_triangle",
                        staticmethod(lambda region, pointing_down=True: (59, 23, 10, 8)))
    # Yellow mine tiles: triangle-like blob but no "Nhiều hơn" text -> never tap.
    assert FleetTracker(ocr_reader=FakeReader([])).find_list_toggle(img) is None
    assert FleetTracker(ocr_reader=FakeReader(["1 Nhieu hon"])).find_list_toggle(img) == (64, 212)  # row bottom 183 + 2 + ty 23 + th//2 4


def test_adapter_expands_hidden_marches_and_takes_longest(monkeypatch):
    from aoz_desktop.core import task_adapter as ta

    collapsed = _map_with_rows([124, 158])
    expanded = _map_with_rows([124, 158, 192])
    texts = {
        id(collapsed): [{"text": "a", "seconds": 600, "gathering": True},
                        {"text": "b", "seconds": 900, "gathering": True}],
        id(expanded): [{"text": "a", "seconds": 600, "gathering": True},
                       {"text": "b", "seconds": 900, "gathering": True},
                       {"text": "c", "seconds": 7200, "gathering": True}],
    }
    monkeypatch.setattr(fleet_tracker, "read_march_rows", lambda s, ocr_reader=None: texts[id(s)])
    monkeypatch.setattr(FleetTracker, "find_list_toggle",
                        lambda self, s, expanded=False: (64, 300) if expanded else (64, 210))
    monkeypatch.setattr(ta.time, "sleep", lambda _s: None)

    class Dev:
        def __init__(self):
            self.clicks = []

        def click(self, x, y):
            self.clicks.append((x, y))

        def capture_game_area(self):
            return expanded

    adapter = ta.UnifiedTaskAdapter.__new__(ta.UnifiedTaskAdapter)
    adapter.device_adapter = Dev()
    assert adapter._read_gather_remaining_seconds(collapsed) == 7200
    assert adapter.device_adapter.clicks == [(64, 210), (64, 300)]  # expand, then collapse


def test_adapter_no_toggle_uses_visible_rows(monkeypatch):
    from aoz_desktop.core import task_adapter as ta

    img = _map_with_rows([124, 158])
    monkeypatch.setattr(fleet_tracker, "read_march_rows", lambda s, ocr_reader=None: [
        {"text": "a", "seconds": 3637, "gathering": True},
        {"text": "b", "seconds": 3722, "gathering": True},
    ])
    monkeypatch.setattr(FleetTracker, "find_list_toggle", lambda self, s, expanded=False: None)

    class Dev:
        def click(self, x, y):
            raise AssertionError("must not tap without a confirmed toggle")

    adapter = ta.UnifiedTaskAdapter.__new__(ta.UnifiedTaskAdapter)
    adapter.device_adapter = Dev()
    assert adapter._read_gather_remaining_seconds(img) == 3722


def test_adapter_timer_read_never_raises(monkeypatch):
    """A failing tap/capture must not escape: task exceptions BLOCK the profile."""
    from aoz_desktop.core import task_adapter as ta

    img = _map_with_rows([124, 158])
    monkeypatch.setattr(fleet_tracker, "read_march_rows", lambda s, ocr_reader=None: [
        {"text": "a", "seconds": 600, "gathering": True},
        {"text": "b", "seconds": 900, "gathering": True},
    ])
    monkeypatch.setattr(FleetTracker, "find_list_toggle", lambda self, s, expanded=False: (64, 212))

    class Dev:
        def click(self, x, y):
            raise RuntimeError("adb device offline")

    adapter = ta.UnifiedTaskAdapter.__new__(ta.UnifiedTaskAdapter)
    adapter.device_adapter = Dev()
    assert adapter._read_gather_remaining_seconds(img) is None


def test_no_gathering_rows_returns_none(monkeypatch):
    """Marches still travelling to the mine or returning home: no timer, no exception."""
    from aoz_desktop.core import task_adapter as ta

    img = _map_with_rows([124])
    monkeypatch.setattr(fleet_tracker, "read_march_rows", lambda s, ocr_reader=None: [
        {"text": "Thu thap (Quay ve) | 14.21", "seconds": 861, "gathering": False},
    ])
    adapter = ta.UnifiedTaskAdapter.__new__(ta.UnifiedTaskAdapter)
    adapter.device_adapter = object()
    assert adapter._read_gather_remaining_seconds(img) is None


@pytest.mark.parametrize("text, gathering", [
    ("Thu thap (Tien hanh) | 01.45.58", True),
    ("ThuUiap (iei lianh) | 01.3241", True),
    ("ThuUiap (ieihanh) | 01.45.58", True),
    ("Thujtiap (len hanh) | 02.59.48", True),
    ("Thu thap (Tren duong) | 00.58", False),   # travelling to the mine
    ("Thu thap (ren duong) | 01.05", False),
    ("Thuulap (Quay ve) | 00 40", False),       # returning home
    ("Uhu | (Quay ve) | 14.21 | Miap", False),
])
def test_only_in_progress_gather_rows_count(text, gathering):
    assert fleet_tracker._is_gathering_status(text) is gathering


def test_live_s10_expanded_list_texts():
    """OCR texts captured live on S10+ (2026-12-21): 1 returning, 1 travelling, 2 gathering."""
    texts = ["Thu Mep (Quayvel | 00.06", "Tuthap (Tren duong | 08.59",
             "Thu tiap (ien hanh) | 3 | 05*41.17", "Thu thap (Ilen hanh) | 06.14.45"]
    gathering = [t for t in texts if fleet_tracker._is_gathering_status(t)]
    assert gathering == texts[2:]
    assert [_parse_bar_timer(t) for t in gathering] == [20477, 22485]


def test_yellow_blob_without_real_dropdown_adds_no_phantom_fleet(monkeypatch):
    """2026-12-20: yellow mine tiles under bar 2 were counted as '1 Nhiều hơn' (+1 fleet)."""
    import cv2
    monkeypatch.setattr(fleet_tracker, "_top_inset", lambda _s: 0)
    img = _map_with_rows([124, 158])
    pts = np.array([[55, 197], [66, 197], [60, 204]], dtype=np.int32)
    cv2.fillPoly(img, [pts], (0, 230, 255))  # yellow triangle-ish blob, not the real control
    tracker = FleetTracker(pattern_dir=os.path.join(ROOT, "patterns", "Monster"), ocr_reader=FakeReader([]))
    assert tracker.detect_more_fleets(img, visible_bars=2) == 0

    real = cv2.imread(os.path.join(ROOT, "patterns", "Monster", "dropdown_triangle.png"))
    img2 = _map_with_rows([124, 158])
    img2[208:208 + real.shape[0], 59:59 + real.shape[1]] = real
    tracker2 = FleetTracker(pattern_dir=os.path.join(ROOT, "patterns", "Monster"), ocr_reader=FakeReader(["1 Nhieu hon"]))
    assert tracker2.detect_more_fleets(img2, visible_bars=2) == 1
