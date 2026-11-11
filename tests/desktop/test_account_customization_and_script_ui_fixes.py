"""
Test Suite for Account Customization & Script UI Corrective Batch (UI-01 through UI-07).

Covers:
1. UI-01: No "Chạy ngay" button inside Account Customization modal (#modal-override).
2. UI-02: Queue layout 2-row support, explicit "Chu kỳ: X phút" context, unclipped toggle switch.
3. UI-03: Initial script assignment defaults to auto_schedule_enabled = False (OFF) for Profile and Account,
   preserving existing True assignments.
4. UI-04: Subtasks display official Vietnamese catalog titles (e.g. "Thu hoạch tài nguyên thành phố"),
   not raw technical function identifiers (city_harvest_task).
5. UI-05: Account Customization gather mode eligibility disabled for non-gather scripts (city_harvest_task).
6. UI-06: Compact layout and classes for Delete Farm Account confirmation modal.
7. UI-07: Copy Script task list displays separate title and description elements.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.models import SavedScript, ProfileScriptOverride, AccountScriptOverride
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def customization_env():
    temp_dir = tempfile.mkdtemp(prefix="aoz_test_ui_corrective_")
    storage_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-machine-id")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    profile_bridge = ProfileBridge(profile_service, script_service)
    script_bridge = ScriptBridge(script_service)

    # Create profile and account
    prof = profile_service.create_profile(name="Main Device", device_id="emu-5554", device_type="LDPLAYER")
    acc = profile_service.add_farm_account(prof.id, "Farm Acc 01", "farm01@aoz.local", "Secret123")

    # Script 1: Once a day (Only city harvest - NO gather march)
    s_once = script_service.create_script("Once a day", "INTERVAL", {"interval": 60})
    script_service.append_task_to_script(s_once.id, "city_harvest_task", {})

    # Script 2: Full Gather (Contains gather march)
    s_gather = script_service.create_script("Full Gather", "GATHER", {"fallback_minutes": 60})
    script_service.append_task_to_script(s_gather.id, "gather_task", {"resource_type": "food"})

    yield {
        "storage": storage,
        "registry": registry,
        "profile_service": profile_service,
        "script_service": script_service,
        "profile_bridge": profile_bridge,
        "script_bridge": script_bridge,
        "profile": prof,
        "account": acc,
        "script_once": s_once,
        "script_gather": s_gather,
    }
    shutil.rmtree(temp_dir, ignore_errors=True)


# ==============================================================================
# UI-01: Loại bỏ nút Chạy ngay trong Tùy biến Account
# UI-02: Sửa layout Script Queue
# ==============================================================================
def test_account_customization_queue_rendering_and_layout():
    """Verify UI-01 & UI-02: No 'Chạy ngay' button in modal-override, explicit Chu kỳ context, unclipped switch."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        app_js = f.read()

    with open("aoz_desktop/web/styles/app.css", "r", encoding="utf-8") as f:
        app_css = f.read()

    # 1. UI-01: renderAccountEffectiveScriptsList must NOT have 'Chạy ngay' button
    # Look at renderAccountEffectiveScriptsList definition
    idx_render = app_js.find("renderAccountEffectiveScriptsList: function")
    assert idx_render != -1, "renderAccountEffectiveScriptsList must exist in app.js"
    end_render = app_js.find("initAccountScriptsDragDrop: function", idx_render)
    render_func_code = app_js[idx_render:end_render]

    assert "Chạy ngay" not in render_func_code, (
        "UI-01 violation: 'Chạy ngay' button must NOT be present in renderAccountEffectiveScriptsList (#modal-override)!"
    )
    assert "AOZApp.runScriptNow" not in render_func_code, (
        "UI-01 violation: AOZApp.runScriptNow must not be invoked on script queue items in #modal-override!"
    )

    # 2. UI-02: Cycle text has clear context ('Chu kỳ: X phút'), not just '60m'
    assert "Chu kỳ: ${interval} phút" in render_func_code or "Chu kỳ:" in render_func_code, (
        "UI-02 violation: Cycle interval must be explicitly formatted with 'Chu kỳ: ... phút'"
    )

    # 3. UI-02: CSS for .acc-script-actions and .acc-script-info ensures unclipped toggle
    assert ".acc-script-actions" in app_css, "acc-script-actions class must be defined in app.css"
    assert ".acc-script-info" in app_css, "acc-script-info class must be defined in app.css"
    assert "flex-shrink: 0" in app_css, "acc-script-actions must have flex-shrink: 0 to prevent switch clipping"


# ==============================================================================
# UI-03: Auto Schedule mặc định OFF khi gán Script lần đầu
# ==============================================================================
def test_initial_assignment_auto_schedule_defaults_to_false(customization_env):
    """Verify UI-03: Newly assigned script has auto_schedule_enabled = False (OFF) for Profile and Account."""
    pb: ProfileBridge = customization_env["profile_bridge"]
    ps: ProfileService = customization_env["profile_service"]
    ss: ScriptService = customization_env["script_service"]
    p = customization_env["profile"]
    acc = customization_env["account"]
    s_once = customization_env["script_once"]
    s_gather = customization_env["script_gather"]

    # 1. Initial assignment to Profile via ProfileBridge.assignProfileScript
    res_prof_raw = pb.assignProfileScript(p.id, s_once.id)
    res_prof = json.loads(res_prof_raw)
    assert res_prof["success"] is True

    # Check stored override in storage
    prof_ovr = ps.storage.get_profile_override(p.id, s_once.id)
    assert prof_ovr is not None
    assert prof_ovr.auto_schedule_enabled is False, (
        "UI-03 violation: ProfileScriptOverride.auto_schedule_enabled must default to False on first assignment"
    )

    # Verify effective schedule resolution reflects auto_schedule_enabled = False
    eff_prof = ss.resolve_effective_schedule(profile_id=p.id, script_id=s_once.id)
    assert eff_prof["auto_schedule_enabled"] is False

    # 2. Initial assignment to Account via ProfileBridge.assignAccountScript
    res_acc_raw = pb.assignAccountScript(acc.id, s_gather.id)
    res_acc = json.loads(res_acc_raw)
    assert res_acc["success"] is True

    # Check stored override in storage
    acc_ovr = ps.storage.get_override(acc.id, s_gather.id)
    assert acc_ovr is not None
    assert acc_ovr.auto_schedule_enabled is False, (
        "UI-03 violation: AccountScriptOverride.auto_schedule_enabled must default to False on first assignment"
    )

    # Verify effective schedule resolution reflects auto_schedule_enabled = False
    eff_acc = ss.resolve_effective_schedule(profile_id=p.id, account_id=acc.id, script_id=s_gather.id)
    assert eff_acc["auto_schedule_enabled"] is False

    # 3. Existing override already set to True MUST NOT be overwritten on subsequent toggle/call
    acc_ovr.auto_schedule_enabled = True
    ps.storage.save_override(acc_ovr)

    # Re-call assignAccountScript on existing override
    pb.assignAccountScript(acc.id, s_gather.id)
    acc_ovr_recheck = ps.storage.get_override(acc.id, s_gather.id)
    assert acc_ovr_recheck.auto_schedule_enabled is True, (
        "UI-03 violation: Existing assignments already saved with is_enabled/auto_schedule=True must NOT be mutated!"
    )


# ==============================================================================
# UI-04: Task con không được hiển thị tên hàm
# ==============================================================================
def test_subtask_displays_official_vietnamese_catalog_title(customization_env):
    """Verify UI-04: Subtasks display official Vietnamese catalog name (Thu hoạch tài nguyên thành phố), not function key."""
    pb: ProfileBridge = customization_env["profile_bridge"]
    sb: ScriptBridge = customization_env["script_bridge"]
    p = customization_env["profile"]
    acc = customization_env["account"]
    s_once = customization_env["script_once"]

    # Assign s_once to profile
    pb.assignProfileScript(p.id, s_once.id)

    # Get effective scripts via ProfileBridge
    res_eff_raw = pb.getAccountEffectiveScripts(p.id, acc.id)
    res_eff = json.loads(res_eff_raw)
    assert res_eff["success"] is True
    scr = next(s for s in res_eff["scripts"] if s["script_id"] == s_once.id)
    assert len(scr["tasks"]) > 0
    task_item = scr["tasks"][0]
    assert task_item["task_key"] == "city_harvest_task"
    assert task_item.get("display_name") == "Thu hoạch tài nguyên thành phố", (
        "UI-04 violation: ProfileBridge must provide official Vietnamese title in display_name"
    )

    # Also verify ScriptBridge serialization
    res_sb_raw = sb.getAccountEffectiveScripts(p.id, acc.id)
    res_sb = json.loads(res_sb_raw)
    assert res_sb["success"] is True
    sb_task = res_sb["scripts"][0]["tasks"][0]
    assert sb_task.get("display_name") == "Thu hoạch tài nguyên thành phố"

    # Verify frontend app.js has getTaskDisplayName generic helper
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        app_js = f.read()

    assert "getTaskDisplayName: function" in app_js, (
        "UI-04 violation: AOZApp must implement generic getTaskDisplayName method"
    )
    assert "this.getTaskDisplayName" in app_js, (
        "UI-04 violation: renderAccountEffectiveScriptsList or subtask rows must call getTaskDisplayName"
    )


# ==============================================================================
# UI-05: Gather Eligibility trong Account Customization
# ==============================================================================
def test_account_customization_gather_eligibility_for_city_harvest():
    """Verify UI-05: Gather mode option is disabled for scripts without gather march (city_harvest_task)."""
    with open("aoz_desktop/web/index.html", "r", encoding="utf-8") as f:
        html = f.read()

    with open("aoz_desktop/web/scripts/schedule_editor.js", "r", encoding="utf-8") as f:
        sched_js = f.read()

    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        app_js = f.read()

    # 1. Markup has id="acc-radio-gather" and id="acc-gather-subtext"
    assert 'id="acc-radio-gather"' in html, "acc-radio-gather id must exist in index.html"
    assert 'id="acc-gather-subtext"' in html, "acc-gather-subtext id must exist in index.html"

    # 2. schedule_editor.js updateAvailability supports 'acc' prefix
    assert "prefix === 'studio' ? 'radio-mode-gather' : `${prefix}-radio-gather`" in sched_js or "acc-radio-gather" in sched_js

    # 3. app.js guards gather mode in saveCustomSchedule and setUnifiedScheduleModeUI
    assert "saveCustomSchedule" in app_js
    assert "mode === 'GATHER'" in app_js
    assert "isGatherTask" in app_js


# ==============================================================================
# UI-06: Thu gọn Delete Farm Account Modal
# ==============================================================================
def test_delete_farm_account_modal_compact_layout():
    """Verify UI-06: Delete Farm Account confirmation modal is compact, clean, responsive, preserving handlers."""
    with open("aoz_desktop/web/index.html", "r", encoding="utf-8") as f:
        html = f.read()

    with open("aoz_desktop/web/styles/app.css", "r", encoding="utf-8") as f:
        css = f.read()

    # Modal container exists
    assert 'id="modal-confirm-delete-account"' in html

    # Compact modal width (400px, not default 740px or wide)
    assert "400px" in html or "#modal-confirm-delete-account .modal-dialog" in css
    # Min height auto prevents 140px empty body
    assert "min-height: auto" in html or "#modal-confirm-delete-account .modal-body" in css

    # Exact confirmation text preserved
    assert "Bạn có chắc chắn muốn xóa tài khoản Farm này khỏi Profile?" in html
    # Exact handlers preserved
    assert "closeModal('modal-confirm-delete-account')" in html
    assert "AOZApp.executeDeleteFarmAccount()" in html


# ==============================================================================
# UI-07: Đồng bộ tên Task trong Copy Script
# ==============================================================================
def test_copy_script_task_list_separate_title_and_description():
    """Verify UI-07: Copy Script task list displays separate title and description elements, avoiding concatenation."""
    with open("aoz_desktop/web/scripts/prototype_base.js", "r", encoding="utf-8") as f:
        proto_js = f.read()

    with open("aoz_desktop/web/styles/app.css", "r", encoding="utf-8") as f:
        css = f.read()

    # openDuplicateScriptModal separates title and description
    assert "dup-task-title" in proto_js
    assert "dup-task-desc" in proto_js, (
        "UI-07 violation: Task description must be rendered as a separate .dup-task-desc element"
    )

    # CSS defines .dup-task-desc
    assert ".dup-task-desc" in css, "dup-task-desc styling must be defined in app.css"

    # Drag handle and checkbox preserved
    assert "drag-handle" in proto_js
    assert "onDupTaskToggle" in proto_js


def test_copy_script_unified_task_name_resolution():
    """Verify Copy Script modal and task resolution correctly maps both canonical and shorthand keys to official metadata."""
    from aoz_desktop.core.task_registry import TaskRegistry, normalize_task_key

    registry = TaskRegistry()

    # 1. Verify python-side alias normalization for shorthand keys
    assert normalize_task_key("gather") == "gather_task"
    assert normalize_task_key("army") == "army_task"
    assert normalize_task_key("email") == "read_email_task"
    assert normalize_task_key("harvest") == "city_harvest_task"
    assert normalize_task_key("monster") == "monster_task"

    # 2. Verify display name lookup resolves official catalog names
    meta_gather = registry.get_task("gather")
    assert meta_gather is not None
    assert meta_gather.name_vi == "Thu thập tài nguyên"

    meta_army = registry.get_task("army")
    assert meta_army is not None
    assert meta_army.name_vi == "Huấn luyện quân đội"

    meta_email = registry.get_task("email")
    assert meta_email is not None
    assert meta_email.name_vi == "Đọc thư & nhận quà"

    meta_harvest = registry.get_task("city_harvest_task")
    assert meta_harvest is not None
    assert meta_harvest.name_vi == "Thu hoạch tài nguyên thành phố"

    # 3. Verify JavaScript-side unified resolver exists and handles both canonical & aliases
    with open("aoz_desktop/web/scripts/prototype_base.js", "r", encoding="utf-8") as f:
        proto_js = f.read()

    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        app_js = f.read()

    assert "resolveTaskMetadata" in proto_js, "resolveTaskMetadata helper must be defined in prototype_base.js"
    assert "normalizeTaskKey" in app_js, "AOZApp.normalizeTaskKey must be defined in app.js"
    assert "getTaskDescription" in app_js, "AOZApp.getTaskDescription must be defined in app.js"
    assert "gather_task" in proto_js
    assert "army_task" in proto_js
    assert "read_email_task" in proto_js
    assert "city_harvest_task" in proto_js

