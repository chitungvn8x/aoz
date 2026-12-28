"""Forward shows the required building with a blue circle; a blue building is not that circle.

Frames from phone 4 (2026-12-27): Main Hall needs the city wall, the circle is on the gate,
and the bot tapped the blue Bio Research Institute after the circle had gone out.
"""
from pathlib import Path

import cv2
import pytest

import building_upgrade_task as bu

FIXTURES = Path(__file__).parent / "fixtures" / "dependency_ring"
GATE = (.497, .446)
INSTITUTE = (.140, .322)


def frame(name):
    return cv2.imread(str(next(FIXTURES.glob(f"{name}.*"))))


class Adapter:
    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def make(tmp_path, monkeypatch):
    def build(frames):
        """The phone shows ``frames`` one after the other and then keeps the last."""
        task = bu.BuildingUpgradeTask(
            adapter=Adapter(), config=bu.BuildingUpgradeConfig(screenshot_dir=str(tmp_path)), sleep_fn=lambda _: None)
        shown, taps = list(frames), []
        monkeypatch.setattr(task, "_capture_screen", lambda *a, **k: (shown.pop(0) if len(shown) > 1 else shown[0]).copy())
        monkeypatch.setattr(task, "_click_norm", lambda x, y, *a, **k: taps.append((x, y)) or True)
        monkeypatch.setattr(task, "_match_up_menu", lambda *a, **k: None)
        return task, taps
    return build


def near(point, wanted):
    return abs(point[0] - wanted[0]) < .03 and abs(point[1] - wanted[1]) < .03


def test_true_ring_is_the_circle_and_not_the_blue_building():
    assert near(bu.BuildingUpgradeTask._find_true_ring(frame("ring_on_gate")), GATE)
    assert bu.BuildingUpgradeTask._find_true_ring(frame("ring_gone")) is None


def test_the_old_detector_takes_the_blue_building_for_a_ring(make):
    task, _ = make([frame("ring_gone")])
    assert [near(r, INSTITUTE) for r in task._find_focus_rings(frame("ring_gone"))] == [True]


def test_other_screen_width_gives_the_same_point():
    big = cv2.resize(frame("ring_on_gate"), None, fx=1.8, fy=1.8)
    assert near(bu.BuildingUpgradeTask._find_true_ring(big), GATE)


@pytest.mark.parametrize("before", [0, 1, 4])
def test_gate_is_tapped_after_the_ring_went_out(make, before):
    task, taps = make([frame("ring_gone")] * before + [frame("ring_on_gate"), frame("ring_gone")])
    task._open_forward_dependency_panel()
    assert len(taps) == 2 and all(near(t, GATE) for t in taps)


def test_building_alone_is_never_tapped(make):
    task, taps = make([frame("ring_gone")])
    assert task._open_forward_dependency_panel() == bu.BuildingUpgradeResult.TECHNICAL_FAILURE
    assert taps == [] and "it is a building" in task._error


def test_ring_that_shows_up_late_wins(make):
    task, taps = make([frame("ring_gone")] * 9 + [frame("ring_on_gate"), frame("ring_gone")])
    task._open_forward_dependency_panel()
    assert taps and all(near(t, GATE) for t in taps)


def test_weak_ring_that_goes_out_is_still_used(make, monkeypatch):
    """The circle was too faint for the strict check, then it went out: that was no building."""
    task, taps = make([frame("ring_gone")])
    task._dependency_navigation = {}
    monkeypatch.setattr(task, "_find_true_ring", lambda f: None)
    monkeypatch.setattr(task, "_wait_dependency_camera", lambda token=None: frame("ring_on_gate"))
    monkeypatch.setattr(task, "_identify_dependency_target", lambda f: ((*GATE, "CYAN_RING"), "dep_hop_2"))
    task._open_forward_dependency_panel()
    assert taps and all(near(t, GATE) for t in taps)


def test_no_guess_when_the_true_ring_cannot_be_mapped(make, monkeypatch):
    task, taps = make([frame("ring_on_gate"), frame("ring_gone")])
    monkeypatch.setattr(task, "_map_point_between_frames", lambda *a: None)
    assert task._open_forward_dependency_panel() == bu.BuildingUpgradeResult.TECHNICAL_FAILURE
    assert taps == []
