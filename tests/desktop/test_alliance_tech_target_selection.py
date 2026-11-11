"""Fix 019: offline target selection; all interaction is recorded by mocks."""
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from alliance_tech_task import AllianceTechConfig, AllianceTechTask, AllianceTechTemplate

ROOT = Path(__file__).resolve().parents[2]
MISS = (False, 0.0, None, None)


@pytest.fixture
def task():
    instance = AllianceTechTask(
        adapter=Mock(),
        entry_recovery=Mock(),
        config=AllianceTechConfig(pattern_dir=str(ROOT / "patterns")),
        sleep_fn=lambda _: None,
    )
    instance._click = Mock()
    return instance


def mock_detection(task, star=None, top=None, header=True):
    def detect(name, screenshot, threshold=None, search_roi=True):
        if name == "header_alliance_tech" and header:
            return True, 0.99, (200, 16), (136, 4, 268, 30)
        if name == "icon_tech_recommended_star" and star:
            assert search_roi is False
            x, y = star
            return True, 0.99, star, (x - 10, y - 10, x + 10, y + 10)
        if name == "top_item_donation_tech" and top:
            assert search_roi is True
            return True, 0.99, top, (41, 134, 364, 199)
        return MISS
    task._detect_template = Mock(side_effect=detect)


def load_evidence(path):
    image = cv2.imread(str(path))
    assert image is not None, f"Required saved evidence is missing: {path}"
    return image


def test_target_selection_with_star_standard_resolution(task):
    mock_detection(task, star=(47, 143), top=(202, 166))
    assert task._select_tech_target(np.zeros((652, 400, 3), np.uint8)) == (True, "RECOMMENDED_STAR")
    task._click.assert_called_once_with(47, 143)


def test_target_selection_with_star_phone_resolution(task):
    mock_detection(task, star=(47, 143))
    assert task._select_tech_target(np.zeros((822, 400, 3), np.uint8)) == (True, "RECOMMENDED_STAR")
    task._click.assert_called_once_with(47, 143)


@pytest.mark.parametrize("star_y", [260, 380])
def test_target_selection_with_star_on_lower_row(task, star_y):
    mock_detection(task, star=(47, star_y), top=(202, 166))
    assert task._select_tech_target(np.zeros((822, 400, 3), np.uint8)) == (True, "RECOMMENDED_STAR")
    task._click.assert_called_once_with(47, star_y)


def test_target_selection_no_star_fallback_to_top_item_mocked(task):
    mock_detection(task, top=(202, 166))
    assert task._select_tech_target(np.zeros((652, 400, 3), np.uint8)) == (True, "TOP_ITEM_FALLBACK")
    task._click.assert_called_once_with(202, 166)


@pytest.mark.parametrize("height", [652, 822])
def test_target_selection_no_star_content_independent_roi_fallback(task, height):
    mock_detection(task)
    # Graphic texture with no technology text; no template image is needed.
    task.templates["top_item_donation_tech"] = AllianceTechTemplate(
        "top_item_donation_tech", ref_box=((0.1, 0.21), (0.9, 0.30)),
        click_box=((0.1, 0.21), (0.9, 0.30)),
    )
    image = np.zeros((height, 400, 3), np.uint8)
    image[137:195, 40:360:2] = 255
    assert task._select_tech_target(image) == (True, "TOP_ITEM_FALLBACK")
    task._click.assert_called_once_with(200, 165)


def test_target_selection_real_phone4_screenshot_lime(task):
    image = load_evidence(ROOT / "artifacts/codex_review_20261105/live_phone04_03_tech.png")
    assert image.shape[:2] == (1110, 540)
    assert task._detect_template("header_alliance_tech", image)[0]
    assert not task._detect_template("icon_tech_recommended_star", image, search_roi=False)[0]
    assert not task._detect_template("top_item_donation_tech", image)[0]
    assert task._select_tech_target(image) == (True, "TOP_ITEM_FALLBACK")
    task._click.assert_called_once()
    x, y = task._click.call_args.args
    # Independently observed first-row bounds in the saved 540x1110 screenshot.
    assert 17 <= x <= 523 and 190 <= y <= 298, (x, y)


def test_target_selection_real_screen_with_star(task):
    image = load_evidence(Path("D:/Automation AI Tool/AOZ/screenshots/Uu tien cong hien.png"))
    assert task._select_tech_target(image) == (True, "RECOMMENDED_STAR")
    task._click.assert_called_once_with(47, 143)


def test_target_selection_invalid_screen_fails_closed(task):
    mock_detection(task, star=(47, 143), top=(202, 166), header=False)
    assert task._select_tech_target(np.ones((652, 400, 3), np.uint8)) == (False, None)
    task._click.assert_not_called()
    assert [c.args[0] for c in task._detect_template.call_args_list] == ["header_alliance_tech"]


@pytest.mark.parametrize("value", [0, 255])
def test_target_selection_blank_screen_fails_closed(task, value):
    assert task._select_tech_target(np.full((822, 400, 3), value, np.uint8)) == (False, None)
    task._click.assert_not_called()


def test_target_selection_none_screenshot_fails_closed(task):
    task._detect_template = Mock(side_effect=AssertionError("Do not detect an absent screenshot"))
    assert task._select_tech_target(None) == (False, None)
    task._click.assert_not_called()


@pytest.mark.parametrize("shape", [(199, 400, 3), (652, 199, 3)])
def test_target_selection_small_screenshot_fails_closed(task, shape):
    assert task._select_tech_target(np.zeros(shape, np.uint8)) == (False, None)
    task._click.assert_not_called()


def test_target_selection_blank_roi_fails_closed_with_mocked_header(task):
    mock_detection(task)
    assert task._select_tech_target(np.zeros((822, 400, 3), np.uint8)) == (False, None)
    task._click.assert_not_called()


@pytest.mark.parametrize("star_y", [260, 380])
def test_target_selection_lower_row_star_with_real_matcher(task, star_y):
    image = np.zeros((822, 400, 3), np.uint8)
    star_image = task.templates["icon_tech_recommended_star"].image
    assert star_image is not None
    height, width = star_image.shape[:2]
    image[star_y:star_y + height, 37:37 + width] = star_image
    detect = task._detect_template

    def header_and_real_star(name, screenshot, **kwargs):
        if name == "header_alliance_tech":
            return True, 0.99, (200, 16), (136, 4, 268, 30)
        return detect(name, screenshot, **kwargs)

    task._detect_template = header_and_real_star
    assert task._select_tech_target(image) == (True, "RECOMMENDED_STAR")
    task._click.assert_called_once_with(37 + width // 2, star_y + height // 2)
