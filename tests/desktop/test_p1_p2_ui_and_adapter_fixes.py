"""Gate 2: QtWebEngine storage/UI integration and fail-closed phone adapter mocks."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest

from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.core.task_ui_schema_adapter import ENUM_LOCALIZATION_VI
from phone_farm_adapter import PhoneFarmAdapter

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def qt_evidence():
    result = subprocess.run([sys.executable, str(ROOT/'scratch/capture_gate2_qt.py')], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
    (ROOT/'scratch/gate2_qt_test_console.txt').write_text(result.stdout+'\n'+result.stderr, encoding='utf-8')
    assert result.returncode == 0, result.stdout+'\n'+result.stderr
    return json.loads((ROOT/'scratch/gate2_qt_results.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('level', range(1, 7))
def test_p1_c_script_and_account_levels_persist(qt_evidence, level):
    assert level in qt_evidence['army_script_levels']
    assert level in qt_evidence['army_account_levels']
    assert qt_evidence['army_legacy_precedence']
    assert qt_evidence['device_commands'] == 0


def test_p1_d_ordering_preserves_attributes_isolation_and_disabled_edges(qt_evidence):
    assert qt_evidence['ordering_preservation_isolation_boundaries']


def test_p1_e_duration_and_checkbox_preserve_inline_and_modal(qt_evidence):
    assert qt_evidence['gather_inline_no_reload']
    assert qt_evidence['gather_modal_stays_open']


@pytest.mark.parametrize('selected,toolbar,verified,expected', [
    (True, None, False, True),
    (False, (40, 700), True, True),
    (False, (40, 700), False, False),
    (False, None, False, False),
])
def test_p1_f_selection_shortcut_toolbar_verification_and_fail_closed(selected, toolbar, verified, expected, capsys):
    # Bypass constructor so no device or ADB object is created.
    adapter = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
    adapter.android_long_press = Mock()
    adapter.capture_game_area = Mock(side_effect=['menu', 'selected'])
    adapter._text_selection_visible = Mock(side_effect=[selected, verified])
    adapter._select_all_toolbar_center = Mock(return_value=toolbar)
    adapter.click = Mock()
    with patch('phone_farm_adapter.time.sleep'):
        assert adapter.select_all_text(20, 618, 1800) is expected
    adapter.android_long_press.assert_called_once_with(20, 618, 1800)
    if selected:
        adapter._select_all_toolbar_center.assert_not_called()
        adapter.click.assert_not_called()
        assert adapter.capture_game_area.call_count == 1
        assert 'Text already selected after long-press; proceeding directly' in capsys.readouterr().out
    elif toolbar:
        adapter._select_all_toolbar_center.assert_called_once_with('menu')
        adapter.click.assert_called_once_with(*toolbar)
        assert adapter.capture_game_area.call_count == 2
    else:
        adapter.click.assert_not_called()
        assert adapter.capture_game_area.call_count == 1


BUILDINGS = dict(zip([
    'main_hall', 'garage', 'depot', 'hospital', 'academy', 'embassy',
    'recon_center', 'city_wall', 'farm', 'oil_refinery', 'steel_mill',
    'training_grounds', 'mineral_mine', 'medic_station', 'camp', 'factory',
    'workshop', 'dispatch_center', 'house',
], [
    'Chủ thành', 'Xưởng xe', 'Kho tài nguyên', 'Bệnh viện', 'Trung tâm khoa học',
    'Đại sứ quán', 'Trung tâm trinh sát', 'Tường thành', 'Nông trại', 'Mỏ dầu',
    'Mỏ thép', 'Bãi tập binh', 'Mỏ khoáng sản', 'Căn cứ phục hồi', 'Doanh trại Dũng sĩ',
    'Xưởng công nghệ', 'Xưởng cơ giới', 'Trung tâm điều hành', 'Nhà dân',
]))
BUILDINGS = {'building_'+k: v for k,v in BUILDINGS.items()}


def test_p2_g_all_19_canonical_keys_exact_vietnamese_labels():
    registry = TaskRegistry()
    for schema in [registry.get_task_config_schema('building_upgrade_task'), registry.get_task_ui_schema('building_upgrade_task')]:
        prop = schema.get('properties',schema)['target_building']
        assert prop['enum'] == list(BUILDINGS)
        assert prop.get('enum_titles',prop.get('enumTitles')) == BUILDINGS
    assert ENUM_LOCALIZATION_VI['target_building'] == BUILDINGS
    assert all('(' not in v and ')' not in v for v in BUILDINGS.values())


def test_p2_g_rendered_values_and_qt_screenshots(qt_evidence):
    assert {o['value']:o['label'] for o in qt_evidence['building_options']} == BUILDINGS
    for filename in ['gate2_p1_c_troop_training_dropdown.png', 'gate2_p1_d_task_ordering_buttons.png', 'gate2_p1_e_gather_settings_modal.png', 'gate2_p2_g_building_upgrade_pure_vi.png']:
        assert (ROOT/'scratch'/filename).stat().st_size > 30000
