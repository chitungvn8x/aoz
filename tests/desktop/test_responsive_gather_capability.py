"""
Responsive Action Bar & Gather Capability Automated Test Suite

Covers:
1. Column 2 Header contains zero action buttons (relocated to Column 3).
2. Column 3 Footer contains all 4 action buttons in strict hierarchy (Apply -> Save -> Dup / Delete).
3. No duplicate action buttons anywhere in DOM ("Áp dụng kịch bản này", "Lưu lịch kịch bản").
4. Required Test A: New script (0 tasks) -> getScheduleCapabilities returns gatherDriven=False.
5. Required Test B: Adding gather_task (or gather) -> returns gatherDriven=True immediately.
6. Required Test C: 2 Gather tasks, removing 1 -> still True. Removing all -> False.
7. Required Test D: Automatic fallback to INTERVAL mode when last Gather task is removed.
8. Single capability resolver uses canonical task ID and supports_dynamic_wake (never Vietnamese text strings).
"""

from __future__ import annotations

import json
import os
import subprocess
from bs4 import BeautifulSoup
import pytest

from aoz_desktop.ui.widgets.schedule_editor import ScheduleEditor
from PyQt6.QtWidgets import QApplication


@pytest.fixture
def web_dir() -> str:
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "aoz_desktop", "web")
    )


@pytest.fixture
def index_html_content(web_dir: str) -> str:
    path = os.path.join(web_dir, "index.html")
    assert os.path.isfile(path), f"index.html not found at {path}"
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def schedule_editor_js_path(web_dir: str) -> str:
    path = os.path.join(web_dir, "scripts", "schedule_editor.js")
    assert os.path.isfile(path), f"schedule_editor.js not found at {path}"
    return path


def _eval_js_with_node(script_path: str, js_snippet: str) -> dict:
    """Helper executing JavaScript snippet with schedule_editor.js loaded in Node.js."""
    wrapper = f"""
    const fs = require('fs');
    const content = fs.readFileSync({json.dumps(script_path)}, 'utf8');
    const window = {{}};
    eval(content);
    {js_snippet}
    """
    out = subprocess.check_output(["node", "-e", wrapper], text=True, encoding="utf-8")
    return json.loads(out.strip())


# ==============================================================================
# 1. Test 1: Column 2 Header contains no action buttons
# ==============================================================================
def test_column_2_header_contains_no_action_buttons(index_html_content: str):
    """
    Assert that Column 2 Header and entire Column 2 container do not contain
    any script action buttons (btn-apply-script, btn-save-script, btn-dup-script, btn-delete-script).
    """
    soup = BeautifulSoup(index_html_content, "html.parser")
    col2 = soup.find(class_="script-editor-column")
    assert col2 is not None, "Column 2 (.script-editor-column) must exist in index.html"

    action_btn_ids = [
        "btn-apply-script",
        "btn-save-script",
        "btn-dup-script",
        "btn-delete-script",
    ]

    for btn_id in action_btn_ids:
        btn_in_col2 = col2.find("button", {"id": btn_id})
        assert btn_in_col2 is None, (
            f"Button #{btn_id} must NOT be inside Column 2 (.script-editor-column)"
        )

    # Check that Column 2 header area (above studio-sequence-list) only has script title and description
    title_el = col2.find(id="studio-script-title")
    assert title_el is not None, "#studio-script-title must exist in Column 2"
    header_parent = title_el.parent
    header_buttons = header_parent.find_all("button")
    assert len(header_buttons) == 0, (
        f"Column 2 header area must contain zero buttons, found: {header_buttons}"
    )


# ==============================================================================
# 2. Test 2: Column 3 Footer contains all 4 action buttons in hierarchy
# ==============================================================================
def test_column_3_footer_contains_all_action_buttons_in_hierarchy(index_html_content: str):
    """
    Assert that Column 3 Footer (.studio-actions-footer) contains all 4 action buttons
    in strict hierarchy order:
    1. btn-apply-script (Primary action)
    2. btn-save-script (Prominent Secondary action)
    3. btn-dup-script (Secondary action)
    4. btn-delete-script (Danger action, spaced apart)
    """
    soup = BeautifulSoup(index_html_content, "html.parser")
    col3 = soup.find(class_="schedule-column")
    assert col3 is not None, "Column 3 (.schedule-column) must exist in index.html"

    footer = col3.find(class_="studio-actions-footer")
    assert footer is not None, "Column 3 must contain .studio-actions-footer"

    buttons = footer.find_all("button")
    btn_ids = [b.get("id") for b in buttons if b.get("id")]

    # Verify presence of all 4 buttons
    assert "btn-apply-script" in btn_ids, "#btn-apply-script must be in Column 3 footer"
    assert "btn-save-script" in btn_ids, "#btn-save-script must be in Column 3 footer"
    assert "btn-dup-script" in btn_ids, "#btn-dup-script must be in Column 3 footer"
    assert "btn-delete-script" in btn_ids, "#btn-delete-script must be in Column 3 footer"

    # Verify hierarchy ordering
    apply_idx = btn_ids.index("btn-apply-script")
    save_idx = btn_ids.index("btn-save-script")
    dup_idx = btn_ids.index("btn-dup-script")
    del_idx = btn_ids.index("btn-delete-script")

    assert apply_idx < save_idx, "#btn-apply-script must appear before #btn-save-script"
    assert save_idx < dup_idx, "#btn-save-script must appear before #btn-dup-script"
    assert save_idx < del_idx, "#btn-save-script must appear before #btn-delete-script"

    # Verify styling classes
    btn_apply = footer.find("button", {"id": "btn-apply-script"})
    assert "btn-primary" in btn_apply.get("class", []), "#btn-apply-script must be btn-primary"

    btn_save = footer.find("button", {"id": "btn-save-script"})
    assert "btn-secondary" in btn_save.get("class", []), "#btn-save-script must be btn-secondary"

    btn_del = footer.find("button", {"id": "btn-delete-script"})
    del_style = btn_del.get("style", "")
    assert ("color-danger" in del_style) or ("btn-danger" in btn_del.get("class", [])), (
        "#btn-delete-script must have danger styling"
    )


# ==============================================================================
# 3. Test 3: No duplicate buttons
# ==============================================================================
def test_no_duplicate_script_action_buttons(index_html_content: str):
    """
    Assert that deprecated duplicate buttons ('Áp dụng kịch bản này', 'Lưu lịch kịch bản')
    are completely removed and each action button ID appears exactly once.
    """
    soup = BeautifulSoup(index_html_content, "html.parser")

    # 1. No duplicate text
    body_text = soup.get_text()
    assert "Áp dụng kịch bản này" not in body_text, (
        "Duplicate label 'Áp dụng kịch bản này' must be removed from index.html"
    )
    assert "Lưu lịch kịch bản" not in body_text, (
        "Duplicate label 'Lưu lịch kịch bản' must be removed from index.html"
    )

    # 2. Strict single ID occurrence
    action_btn_ids = [
        "btn-apply-script",
        "btn-save-script",
        "btn-dup-script",
        "btn-delete-script",
    ]
    for bid in action_btn_ids:
        matches = soup.find_all("button", {"id": bid})
        assert len(matches) == 1, (
            f"Expected exactly 1 button with id #{bid}, found {len(matches)}"
        )


# ==============================================================================
# 4. Test 4 (Required Test A): New script (0 tasks) -> gatherDriven: False
# ==============================================================================
def test_capability_resolver_zero_tasks(schedule_editor_js_path: str):
    """
    Required Test A:
    Script with 0 tasks -> ScheduleEditor.getScheduleCapabilities returns gatherDriven=False.
    """
    js = """
    const resEmptyObj = window.ScheduleEditor.getScheduleCapabilities({ tasks: [] });
    const resEmptyArr = window.ScheduleEditor.getScheduleCapabilities([]);
    const resNull = window.ScheduleEditor.getScheduleCapabilities(null);
    console.log(JSON.stringify({ resEmptyObj, resEmptyArr, resNull }));
    """
    out = _eval_js_with_node(schedule_editor_js_path, js)
    for key in ["resEmptyObj", "resEmptyArr", "resNull"]:
        cap = out[key]
        assert cap["gatherDriven"] is False, f"{key} expected gatherDriven=False, got {cap['gatherDriven']}"
        assert cap["gatherCount"] == 0, f"{key} expected gatherCount=0, got {cap['gatherCount']}"
        assert cap["interval"] is True
        assert cap["fixedTime"] is True


# ==============================================================================
# 5. Test 5 (Required Test B): Adding gather task -> gatherDriven: True immediately
# ==============================================================================
def test_capability_resolver_with_gather_task(schedule_editor_js_path: str):
    """
    Required Test B:
    Adding gather_task (or gather) -> getScheduleCapabilities returns gatherDriven=True immediately.
    """
    js = """
    const resTaskKey = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ task_key: 'gather_task' }]
    });
    const resKeyAlias = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ key: 'gather' }]
    });
    const resIdAlias = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ id: 'gather_task' }]
    });
    console.log(JSON.stringify({ resTaskKey, resKeyAlias, resIdAlias }));
    """
    out = _eval_js_with_node(schedule_editor_js_path, js)
    for key in ["resTaskKey", "resKeyAlias", "resIdAlias"]:
        cap = out[key]
        assert cap["gatherDriven"] is True, f"{key} expected gatherDriven=True, got {cap['gatherDriven']}"
        assert cap["gatherCount"] == 1, f"{key} expected gatherCount=1, got {cap['gatherCount']}"


# ==============================================================================
# 6. Test 6 (Required Test C): 2 Gather tasks, remove 1 -> still True. Remove all -> False
# ==============================================================================
def test_capability_resolver_multiple_gather_tasks_and_removal(schedule_editor_js_path: str):
    """
    Required Test C:
    2 Gather tasks, removing 1 -> still gatherDriven=True.
    Removing all -> gatherDriven=False.
    """
    js = """
    let tasks = [
        { task_key: 'city_harvest_task' },
        { task_key: 'gather_task' },
        { task_key: 'gather' }
    ];
    const step1 = window.ScheduleEditor.getScheduleCapabilities({ tasks: tasks });

    // Remove 1 gather task
    tasks.splice(1, 1);
    const step2 = window.ScheduleEditor.getScheduleCapabilities({ tasks: tasks });

    // Remove last gather task
    tasks.splice(1, 1);
    const step3 = window.ScheduleEditor.getScheduleCapabilities({ tasks: tasks });

    console.log(JSON.stringify({ step1, step2, step3 }));
    """
    out = _eval_js_with_node(schedule_editor_js_path, js)

    assert out["step1"]["gatherDriven"] is True
    assert out["step1"]["gatherCount"] == 2

    assert out["step2"]["gatherDriven"] is True
    assert out["step2"]["gatherCount"] == 1

    assert out["step3"]["gatherDriven"] is False
    assert out["step3"]["gatherCount"] == 0


# ==============================================================================
# 7. Test 7 (Required Test D): Automatic fallback to INTERVAL on Gather loss
# ==============================================================================
def test_capability_resolver_fallback_to_interval_on_gather_loss(schedule_editor_js_path: str):
    """
    Required Test D:
    Verify automatic fallback to INTERVAL mode when last Gather task is removed.
    Tests both JS DOM updateAvailability simulation and Python ScheduleEditor widget.
    """
    # Part 1: JS updateAvailability logic simulation
    js = """
    // Mock DOM environment
    const elements = {};
    function mockElement(id) {
        return {
            id: id,
            disabled: false,
            checked: false,
            style: {},
            classList: {
                add: function(c) { this[c] = true; },
                remove: function(c) { delete this[c]; },
                contains: function(c) { return !!this[c]; }
            },
            querySelector: function() { return null; }
        };
    }
    const ids = [
        'radio-mode-gather', 'studio-opt-gather', 'label-mode-gather', 'gather-mode-subtext',
        'radio-mode-interval', 'studio-opt-interval', 'radio-mode-cron', 'studio-opt-cron'
    ];
    ids.forEach(id => { elements[id] = mockElement(id); });

    global.document = {
        getElementById: function(id) { return elements[id] || null; }
    };

    let selectedMode = null;
    global.onStudioScheduleModeSelect = function(mode) { selectedMode = mode; };
    global.showToast = function(msg) {};

    // 1. Initially user had Gather task and selected GATHER mode
    elements['radio-mode-gather'].checked = true;
    elements['radio-mode-interval'].checked = false;

    // 2. Script is updated to 0 tasks (Gather removed)
    window.ScheduleEditor.updateAvailability('studio', { tasks: [] }, false);

    const result = {
        gatherDisabled: elements['radio-mode-gather'].disabled,
        gatherOpacity: elements['studio-opt-gather'].style.opacity,
        gatherChecked: elements['radio-mode-gather'].checked,
        intervalChecked: elements['radio-mode-interval'].checked,
        selectedMode: selectedMode
    };
    console.log(JSON.stringify(result));
    """
    out = _eval_js_with_node(schedule_editor_js_path, js)
    assert out["gatherDisabled"] is True, "Gather radio must be disabled when 0 gather tasks"
    assert out["gatherOpacity"] == "0.45", "Gather option opacity must be 0.45"
    assert out["gatherChecked"] is True, "Gather radio must keep checked state without silent mutation"
    assert out["intervalChecked"] is False, "Interval radio must NOT be silently auto-checked"
    assert out["selectedMode"] is None, "onStudioScheduleModeSelect must NOT be triggered silently"

    # Part 2: Python ScheduleEditor widget verification
    app = QApplication.instance() or QApplication([])
    widget = ScheduleEditor(has_gather_task=True)
    widget.radio_gather.setChecked(True)
    assert widget.radio_gather.isChecked() is True

    # Remove gather task
    widget.set_has_gather(False)
    assert widget.radio_gather.isEnabled() is False
    assert widget.radio_interval.isChecked() is True, "Python widget must fallback to Interval"


# ==============================================================================
# 8. Test 8: Single capability resolver uses canonical ID & is_gather_march
# ==============================================================================
def test_capability_resolver_canonical_id_and_semantic_gather_march(schedule_editor_js_path: str):
    """
    Assert resolver relies strictly on canonical IDs ('gather_task', 'gather')
    or is_gather_march capability metadata, never on generic supports_dynamic_wake or Vietnamese text substrings.
    """
    js = """
    // Mock availableTasks in AOZApp
    window.AOZApp = {
        availableTasks: [
            { key: 'gather_task', is_gather_march: true, supports_dynamic_wake: true },
            { key: 'custom_gather_v2', is_gather_march: true, supports_dynamic_wake: true },
            { key: 'city_harvest_task', is_gather_march: false, supports_dynamic_wake: false },
            { key: 'officer_recruit_task', is_gather_march: false, supports_dynamic_wake: true },
            { key: 'monster_task', is_gather_march: false, supports_dynamic_wake: true }
        ]
    };

    // Case 1: Task with Vietnamese label mentioning 'thu gom' but wrong key -> False
    const resFakeVi = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ task_key: 'city_harvest_task', name_vi: 'Tác vụ thu gom tài nguyên giả lập' }]
    });

    // Case 2: Custom gather task with is_gather_march: true metadata -> True
    const resDynamicWake = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ task_key: 'custom_gather_v2' }]
    });

    // Case 3: Standard monster task -> False
    const resMonster = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ task_key: 'monster_task' }]
    });

    // Case 4: Officer recruit (supports_dynamic_wake: true but is_gather_march: false) -> False
    const resOfficer = window.ScheduleEditor.getScheduleCapabilities({
        tasks: [{ task_key: 'officer_recruit_task' }]
    });

    console.log(JSON.stringify({ resFakeVi, resDynamicWake, resMonster, resOfficer }));
    """
    out = _eval_js_with_node(schedule_editor_js_path, js)
    assert out["resFakeVi"]["gatherDriven"] is False, (
        "Vietnamese text substring 'thu gom' must NOT trigger gatherDriven"
    )
    assert out["resDynamicWake"]["gatherDriven"] is True, (
        "is_gather_march: true must trigger gatherDriven"
    )
    assert out["resMonster"]["gatherDriven"] is False, (
        "monster_task must not trigger gatherDriven"
    )
    assert out["resOfficer"]["gatherDriven"] is False, (
        "officer_recruit_task with supports_dynamic_wake: true must NOT trigger gatherDriven"
    )


# ==============================================================================
# 9. Test 9: BUG-01 Verification - City Harvest + Officer Recruit Disabled
# ==============================================================================
def test_gather_eligibility_city_harvest_and_officer_recruit_strictly_disabled(schedule_editor_js_path: str):
    """
    Direct verification for BUG-01:
    - Script with only 'city_harvest_task' and 'officer_recruit_task' MUST have Gather Mode DISABLED.
    - Subtext must be exactly 'Chỉ khả dụng khi kịch bản có tác vụ thu gom ngoài thành'.
    - Adding 'gather_task' re-enables Gather Mode immediately.
    """
    js = """
    const elements = {};
    function mockElement(id) {
        return {
            id: id,
            disabled: false,
            checked: false,
            style: {},
            classList: {
                add: function(c) { this[c] = true; },
                remove: function(c) { delete this[c]; },
                contains: function(c) { return !!this[c]; }
            },
            querySelector: function() { return null; }
        };
    }
    const ids = [
        'radio-mode-gather', 'studio-opt-gather', 'label-mode-gather', 'gather-mode-subtext',
        'radio-mode-interval', 'studio-opt-interval', 'radio-mode-cron', 'studio-opt-cron'
    ];
    ids.forEach(id => { elements[id] = mockElement(id); });

    global.document = {
        getElementById: function(id) { return elements[id] || null; }
    };

    window.AOZApp = {
        availableTasks: [
            { key: 'city_harvest_task', is_gather_march: false, supports_dynamic_wake: false },
            { key: 'officer_recruit_task', is_gather_march: false, supports_dynamic_wake: true },
            { key: 'gather_task', is_gather_march: true, supports_dynamic_wake: true }
        ]
    };

    // Step 1: Script with only city_harvest_task and officer_recruit_task
    const scriptStep1 = {
        tasks: [
            { task_key: 'city_harvest_task', enabled: true },
            { task_key: 'officer_recruit_task', enabled: true }
        ]
    };
    const caps1 = window.ScheduleEditor.getScheduleCapabilities(scriptStep1);
    window.ScheduleEditor.updateAvailability('studio', scriptStep1, false);

    const step1 = {
        gatherDriven: caps1.gatherDriven,
        gatherCount: caps1.gatherCount,
        radioDisabled: elements['radio-mode-gather'].disabled,
        optOpacity: elements['studio-opt-gather'].style.opacity,
        subtext: elements['gather-mode-subtext'].innerText
    };

    // Step 2: Add gather_task (outer city march)
    const scriptStep2 = {
        tasks: [
            { task_key: 'city_harvest_task', enabled: true },
            { task_key: 'officer_recruit_task', enabled: true },
            { task_key: 'gather_task', enabled: true }
        ]
    };
    const caps2 = window.ScheduleEditor.getScheduleCapabilities(scriptStep2);
    window.ScheduleEditor.updateAvailability('studio', scriptStep2, false);

    const step2 = {
        gatherDriven: caps2.gatherDriven,
        gatherCount: caps2.gatherCount,
        radioDisabled: elements['radio-mode-gather'].disabled,
        optOpacity: elements['studio-opt-gather'].style.opacity,
        subtext: elements['gather-mode-subtext'].innerText
    };

    console.log(JSON.stringify({ step1, step2 }));
    """
    out = _eval_js_with_node(schedule_editor_js_path, js)
    # Step 1: City Harvest + Officer Recruit -> Gather MUST be disabled!
    assert out["step1"]["gatherDriven"] is False
    assert out["step1"]["gatherCount"] == 0
    assert out["step1"]["radioDisabled"] is True
    assert out["step1"]["optOpacity"] == "0.45"
    assert out["step1"]["subtext"] == "Chỉ khả dụng khi kịch bản có tác vụ thu gom ngoài thành"

    # Step 2: Added gather_task -> Gather MUST be enabled!
    assert out["step2"]["gatherDriven"] is True
    assert out["step2"]["gatherCount"] == 1
    assert out["step2"]["radioDisabled"] is False
    assert out["step2"]["optOpacity"] == "1"
    assert out["step2"]["subtext"] == "Đánh thức và chạy lại toàn bộ kịch bản khi lính về."


# ==============================================================================
# 10. Test 10: BUG-02 Verification - ScriptBridge createScript 3 args & Persistence
# ==============================================================================
def test_script_bridge_create_script_three_arguments_and_config_persistence():
    """
    Direct verification for BUG-02:
    - ScriptBridge.createScript accepts 3 arguments (name, schedule_mode, schedule_config_json).
    - Mode and config are accurately persisted for INTERVAL, GATHER, and CRON modes.
    - ScriptService get_script reloads all properties faithfully.
    """
    import tempfile, shutil
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.script_service import ScriptService
    from aoz_desktop.core.task_registry import TaskRegistry
    from aoz_desktop.bridge.aoz_bridge import ScriptBridge

    tmpdir = tempfile.mkdtemp(prefix="aoz_createscript_test_")
    try:
        storage = EncryptedLocalStorage(storage_path=os.path.join(tmpdir, "store.json"))
        registry = TaskRegistry()
        service = ScriptService(storage, registry)
        bridge = ScriptBridge(service)

        # 1. Create Script with GATHER mode and custom gather config
        gather_cfg = {"mode": "GATHER", "gather_buffer_seconds": 120, "gather_max_wait_minutes": 45}
        res_json = bridge.createScript("Auto Gather Farm", "GATHER", json.dumps(gather_cfg))
        res = json.loads(res_json)
        assert res["success"] is True, f"createScript failed: {res}"
        gather_script_id = res["id"]

        detail_json = bridge.getScript(gather_script_id)
        detail = json.loads(detail_json)
        assert detail["schedule_mode"] == "GATHER"
        assert detail["schedule_config"]["gather_buffer_seconds"] == 120
        assert detail["schedule_config"]["gather_max_wait_minutes"] == 45

        # 2. Create Script with CRON mode
        cron_cfg = {"mode": "CRON", "cron_times": ["08:00", "14:30", "20:00"]}
        res_cron = json.loads(bridge.createScript("Scheduled Daily", "CRON", json.dumps(cron_cfg)))
        assert res_cron["success"] is True
        detail_cron = json.loads(bridge.getScript(res_cron["id"]))
        assert detail_cron["schedule_mode"] in ("USER", "CRON")
        assert detail_cron["schedule_config"]["ui_mode"] == "CRON"
        assert detail_cron["schedule_config"]["cron_times"] == ["08:00", "14:30", "20:00"]

        # 3. Create Script with INTERVAL mode (default config)
        res_interval = json.loads(bridge.createScript("Loop Patrol", "INTERVAL", json.dumps({"mode": "INTERVAL", "interval_minutes": 45, "jitter_minutes": 5})))
        assert res_interval["success"] is True
        detail_int = json.loads(bridge.getScript(res_interval["id"]))
        assert detail_int["schedule_mode"] in ("USER", "INTERVAL")
        assert detail_int["schedule_config"]["ui_mode"] == "INTERVAL"
        assert detail_int["schedule_config"]["interval_minutes"] == 45
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


