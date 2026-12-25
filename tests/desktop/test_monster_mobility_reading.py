"""Mobility counter on the formation screen while a system broadcast fades over it (S10+, 2026-12-25)."""
import os
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import monster_task

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _task(reader=None):
    task = monster_task.MonsterTask(SimpleNamespace(), monster_task.MonsterConfig(configured_level=1))
    if reader is not None:
        task._mobility_ocr_reader = reader
    return task


def test_broadcast_over_the_counter_is_not_exhaustion():
    pytest.importorskip("easyocr")
    img = cv2.imread(os.path.join(FIX, "monster_mobility_broadcast_s10.png"))
    assert _task()._detect_out_of_mobility(img) == (False, "ok")          # 10/62 on the picture


@pytest.mark.parametrize("pieces,expected", [
    (["18", "10/62"], (False, "ok")), (["10/81", "308"], (False, "ok")), (["10", "/62"], (False, "ok")),
    (["18", "10/5"], (True, "mobility_under_10")), (["10/", "9"], (True, "mobility_under_10")),
    (["18", "10", "/62"], (False, "not_detected")), (["20/15"], (True, "mobility_under_10")), ([], (False, "not_detected")),
])
def test_counter_pieces(pieces, expected):
    reader = SimpleNamespace(readtext=lambda *a, **k: pieces)
    assert _task(reader)._detect_out_of_mobility(np.zeros((844, 400, 3), np.uint8)) == expected
