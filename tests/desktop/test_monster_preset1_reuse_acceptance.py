"""
Targeted Acceptance Tests for Monster Preset 1 Reuse.
Tests against actual monster_task.py AST block and live classes.
"""

import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
import pytest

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


@pytest.mark.parametrize("fleet_count,expected_ratio", [(2, 50), (3, 33)])
def test_preset1_live_ast_lifecycle(formation_block, fleet_count, expected_ratio):
    adapter = SimpleNamespace(click=Mock(return_value=True))

    # Dispatch 1: Initial setup -> Overrides and saves Preset 1 with calculated ratio
    task = SimpleNamespace(
        config=SimpleNamespace(fleet_count=fleet_count, use_preset=True, override_preset=True, screenshot_dir=None),
        current_fleet_index=1,
        adapter=adapter,
        _saved_presets=set(),
        _capture_screenshot=Mock(return_value=None),
    )
    landmarks = SimpleNamespace(get_preset_slot_coord=Mock(return_value=(150, 107)))

    def select(adapter, preset_index):
        return select_formation_preset(adapter, preset_index=preset_index,
                                      sleep_fn=lambda _: None, landmarks=landmarks)

    selector = Mock(side_effect=select)
    ratio_mock = Mock()
    save_mock = Mock()
    sleep_mock = Mock()

    ns = {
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

    exec(formation_block, ns)
    ratio_mock.assert_called_once_with(adapter, expected_ratio)
    save_mock.assert_called_once_with(adapter, slot_index=1)
    selector.assert_not_called()
    assert 1 in task._saved_presets
    # Confirm sleep(0.5) is preserved
    assert sleep_mock.call_args_list == [call(0.5), call(0.5)]

    # Dispatch 2: Subsequent dispatch -> MUST select Preset 1 (NO ratio re-calc, NO preset 2/3, NO 100%)
    ratio_mock.reset_mock()
    save_mock.reset_mock()
    selector.reset_mock()
    sleep_mock.reset_mock()
    task.current_fleet_index = 2

    exec(formation_block, ns)
    ratio_mock.assert_not_called()
    save_mock.assert_not_called()
    selector.assert_called_once_with(adapter, preset_index=1)
    assert sleep_mock.call_args_list == [call(0.5)]

    # Dispatch 3: Subsequent dispatch -> MUST select Preset 1
    selector.reset_mock()
    sleep_mock.reset_mock()
    task.current_fleet_index = 3

    exec(formation_block, ns)
    ratio_mock.assert_not_called()
    save_mock.assert_not_called()
    selector.assert_called_once_with(adapter, preset_index=1)
    assert sleep_mock.call_args_list == [call(0.5)]


def test_preset1_never_calls_preset_2_or_3(formation_block):
    adapter = SimpleNamespace(click=Mock(return_value=True))
    task = SimpleNamespace(
        config=SimpleNamespace(fleet_count=3, use_preset=True, override_preset=True, screenshot_dir=None),
        current_fleet_index=1,
        adapter=adapter,
        _saved_presets=set(),
        _capture_screenshot=Mock(return_value=None),
    )
    save_mock = Mock()
    select_mock = Mock()
    ns = {
        "self": task,
        "calculate_fleet_ratio": calculate_fleet_ratio,
        "apply_formation_ratio": Mock(),
        "save_formation_preset": save_mock,
        "select_formation_preset": select_mock,
        "TOP_PRESET_COORDS": TOP_PRESET_COORDS,
        "time": SimpleNamespace(sleep=Mock()),
        "cv2": SimpleNamespace(imwrite=Mock()),
        "os": SimpleNamespace(makedirs=Mock(), path=SimpleNamespace(join=Mock())),
    }

    # Dispatch 1
    exec(formation_block, ns)
    assert save_mock.call_args == call(adapter, slot_index=1)

    # Dispatches 2 to 5
    for idx in [2, 3, 1, 2]:
        task.current_fleet_index = idx
        select_mock.reset_mock()
        exec(formation_block, ns)
        assert select_mock.call_args == call(adapter, preset_index=1)
