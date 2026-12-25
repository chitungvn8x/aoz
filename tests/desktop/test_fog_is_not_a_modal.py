"""Farm log of 2026-12-25: three phones blocked in the open city because black fog at the margins read as a modal."""
import os
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from entry_recovery import EntryRecovery, EntryState

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FOG = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "city_fog_edge.png"))
NOTE10 = FOG[22:]                                    # 400x822, as captured on the farm's Note10+


@pytest.fixture
def recovery():
    rec = EntryRecovery(adapter=MagicMock(), pattern_dir=os.path.join(ROOT, "patterns"), sleep_fn=lambda s: None)
    rec.press_esc = MagicMock()
    return rec


@pytest.mark.parametrize("img", [FOG, NOTE10], ids=["s10", "note10"])
def test_city_with_fog_at_the_margins_is_the_city(recovery, img):
    assert recovery.detect_state(img)[0] == EntryState.MAIN_CITY
    assert recovery.is_modal_container_confirmed(img)[0] is False
    assert recovery.is_dim_or_modal_present(img)[0] is False


def test_nothing_is_pressed_there(recovery):
    recovery.capture_fn = lambda: NOTE10
    assert recovery.safe_return_to_target(EntryState.MAIN_CITY)[0] is True
    recovery.press_esc.assert_not_called()


@pytest.mark.parametrize("factor", [0.4, 0.5, 0.6])
def test_the_same_city_dimmed_by_a_modal_is_still_a_modal(recovery, factor):
    img = (NOTE10 * factor).astype(np.uint8)
    assert recovery.is_modal_container_confirmed(img)[1].startswith("DIM_BACKDROP")
    assert recovery.detect_state(img)[0] == EntryState.UNKNOWN
