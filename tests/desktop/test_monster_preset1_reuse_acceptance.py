"""
Acceptance tests for Monster formation presets, run against the actual
monster_task.py formation block (AST) and live helpers.

Rule (2026-12-19): 2 fleets -> #1 50% + save slot 1, #2 100% (no preset);
>=3 fleets -> #1 save slot 1, #2 save slot 2 (carries the Queen titan),
#3+ select slot 1. Slot 1 alone for fleet 2 left it without the Queen.
"""

import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
import pytest

from monster_task import MonsterTask
from formation_ratio import TOP_PRESET_COORDS, select_formation_preset, calculate_fleet_ratio

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def formation_block():
    tree = ast.parse((ROOT / 'monster_task.py').read_text(encoding='utf-8'))
    task = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'MonsterTask')
    method = next(n for n in task.body if isinstance(n, ast.FunctionDef) and n.name == '_handle_attack_and_march')
    start = next(
        i for i, n in enumerate(method.body)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == 'fleet_count' for t in n.targets)
    )
    assert isinstance(method.body[start + 1], ast.If)
    return compile(ast.Module(body=method.body[start:start + 2], type_ignores=[]), 'monster_task.py', 'exec')


def test_initial_ratio_calculations():
    # 1 fleet -> None (full troops, no slider adjustment needed)
    assert calculate_fleet_ratio(fleet_count=1, current_fleet_index=1) is None
    # 2 fleets -> 50% (75k out of 150k)
    assert calculate_fleet_ratio(fleet_count=2, current_fleet_index=1) == 50
    # 3 fleets -> 33%
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=1) == 33


def _ns(task, ratio_mock, save_mock, selector, sleep_mock):
    return {
        "self": task,
        "calculate_fleet_ratio": calculate_fleet_ratio,
        "apply_formation_ratio": ratio_mock,
        "save_formation_preset": save_mock,
        "select_formation_preset": selector,
        "TOP_PRESET_COORDS": TOP_PRESET_COORDS,
        "time": SimpleNamespace(sleep=sleep_mock),
        "cv2": SimpleNamespace(imwrite=Mock()),
        "os": SimpleNamespace(makedirs=Mock(), path=SimpleNamespace(join=Mock())),
    }


def _task(adapter, fleet_count, plan_size):
    return SimpleNamespace(
        config=SimpleNamespace(fleet_count=fleet_count, use_preset=True, override_preset=True, screenshot_dir=None),
        current_fleet_index=1,
        current_dispatch_number=1,
        _dispatch_plan_size=plan_size,
        formation_plan=MonsterTask.formation_plan,
        adapter=adapter,
        _saved_presets=set(),
        _capture_screenshot=Mock(return_value=None),
    )


def test_two_fleets_second_goes_full_without_preset(formation_block):
    adapter = SimpleNamespace(click=Mock(return_value=True))
    task = _task(adapter, fleet_count=2, plan_size=2)
    ratio_mock, save_mock, selector, sleep_mock = Mock(), Mock(), Mock(), Mock()
    ns = _ns(task, ratio_mock, save_mock, selector, sleep_mock)

    # Dispatch 1: 50% and save slot 1
    exec(formation_block, ns)
    ratio_mock.assert_called_once_with(adapter, 50)
    save_mock.assert_called_once_with(adapter, slot_index=1)
    selector.assert_not_called()
    assert sleep_mock.call_args_list == [call(0.5), call(0.5)]

    # Dispatch 2: 100% remaining troops, no preset at all (keeps the Queen)
    for m in (ratio_mock, save_mock, selector, sleep_mock):
        m.reset_mock()
    task.current_dispatch_number = 2
    exec(formation_block, ns)
    ratio_mock.assert_not_called()
    save_mock.assert_not_called()
    selector.assert_not_called()

    # Dispatch 3 (fleet 1 returned): reuse slot 1
    task.current_dispatch_number = 3
    exec(formation_block, ns)
    selector.assert_called_once_with(adapter, preset_index=1)
    save_mock.assert_not_called()


@pytest.mark.parametrize("plan,r1,r2", [(3, 33, 50), (4, 25, 33)])
def test_three_plus_fleets_save_slot_1_and_2_then_select_slot_1(formation_block, plan, r1, r2):
    adapter = SimpleNamespace(click=Mock(return_value=True))
    task = _task(adapter, fleet_count=plan, plan_size=plan)
    ratio_mock, save_mock, selector, sleep_mock = Mock(), Mock(), Mock(), Mock()
    ns = _ns(task, ratio_mock, save_mock, selector, sleep_mock)

    exec(formation_block, ns)
    assert ratio_mock.call_args == call(adapter, r1)
    assert save_mock.call_args == call(adapter, slot_index=1)

    task.current_dispatch_number = 2
    exec(formation_block, ns)
    assert ratio_mock.call_args == call(adapter, r2)
    assert save_mock.call_args == call(adapter, slot_index=2)
    selector.assert_not_called()
    assert task._saved_presets == {1, 2}

    for k in range(3, plan + 3):
        ratio_mock.reset_mock()
        save_mock.reset_mock()
        selector.reset_mock()
        task.current_dispatch_number = k
        exec(formation_block, ns)
        ratio_mock.assert_not_called()
        save_mock.assert_not_called()
        selector.assert_called_once_with(adapter, preset_index=1)


def test_failed_set_out_retry_reuses_saved_slot_instead_of_resaving(formation_block):
    adapter = SimpleNamespace(click=Mock(return_value=True))
    task = _task(adapter, fleet_count=3, plan_size=3)
    ratio_mock, save_mock, selector, sleep_mock = Mock(), Mock(), Mock(), Mock()
    ns = _ns(task, ratio_mock, save_mock, selector, sleep_mock)

    exec(formation_block, ns)  # dispatch 1 saves slot 1, Set Out then fails
    save_mock.reset_mock()
    exec(formation_block, ns)  # same dispatch number retried
    save_mock.assert_not_called()
    selector.assert_called_once_with(adapter, preset_index=1)
