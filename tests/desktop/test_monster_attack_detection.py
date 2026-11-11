"""Offline regression coverage for Monster Action Menu detection."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from monster_task import MonsterConfig, MonsterGameState, MonsterTask


ROOT = Path(__file__).resolve().parents[2]
CLEAN_PHONE = ROOT / "scratch" / "phone02_live_clean.png"
ACTION_MENU = ROOT / "new_parterns" / "screen_monster_action_menu_01.png"
ATTACK_TEMPLATE = ROOT / "patterns" / "Monster" / "monster_attack_button.png"


class _OfflineAdapter:
    pass


@pytest.fixture(scope="module")
def task():
    return MonsterTask(_OfflineAdapter(), MonsterConfig())


def _read(path):
    image = cv2.imread(str(path))
    assert image is not None, f"Missing regression fixture: {path}"
    return image


def test_phone02_clean_map_rejects_attack_and_is_world_map(task):
    screenshot = _read(CLEAN_PHONE)

    matched, score, _ = task._detect_monster_attack_button(screenshot)
    state, _ = task._detect_state(screenshot)

    assert matched is False
    assert score > 0.15
    assert state is MonsterGameState.WORLD_MAP_READY


def test_real_action_menu_finds_attack_button_and_state(task):
    screenshot = _read(ACTION_MENU)

    matched, score, center = task._detect_monster_attack_button(screenshot)
    state, _ = task._detect_state(screenshot)

    assert matched is True
    assert score <= 0.15
    assert center == pytest.approx((200, 438), abs=2)
    assert state is MonsterGameState.MONSTER_ATTACK_MENU


def test_exact_match_above_action_menu_roi_is_ignored(task):
    screenshot = np.zeros((822, 400, 3), dtype=np.uint8)
    template = _read(ATTACK_TEMPLATE)
    y, x = 280, 100
    th, tw = template.shape[:2]
    screenshot[y:y + th, x:x + tw] = template

    matched, score, center = task._detect_monster_attack_button(screenshot)

    assert matched is False
    assert score > 0.15
    assert center != (x + tw // 2, y + th // 2)


def test_missing_attack_templates_fails_closed():
    task = object.__new__(MonsterTask)
    task.attack_button_templates = []
    task.attack_button_path = str(ROOT / "patterns" / "Monster" / "missing.png")

    result = task._detect_monster_attack_button(np.zeros((652, 400, 3), dtype=np.uint8))

    assert result == (False, 1.0, (200, 438))
