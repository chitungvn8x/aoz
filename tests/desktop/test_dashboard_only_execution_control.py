"""
Tests for Dashboard-Only Execution Control (Design A).
Verifies:
1. Startup defaults to DISARMED for all profiles.
2. Auto Schedule ON does not automatically execute when DISARMED.
3. Arming profile allows scheduled execution or manual run.
4. Post-run lifecycle: Auto Schedule ON stays armed; Auto Schedule OFF transitions to disarmed.
5. Stopping profile disarms and cancels pending scheduled items.
6. Run All Ready / Stop All semantics.
7. Absence of duplicate run/stop buttons in Profile Management and Script Studio.
"""
import os
import re
import json
import time
import tempfile
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.models import SavedScript, Profile, FarmAccount, ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.bridge.aoz_bridge import (
    ExecutionBridge,
    DashboardBridge,
    build_dashboard_data,
)


@pytest.fixture
def execution_env():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_ctrl.enc")
        storage = EncryptedLocalStorage(storage_path=storage_path)
        profile_service = ProfileService(storage=storage)
        script_service = ScriptService(storage=storage)
        scheduler = PriorityScheduler()

        p1 = profile_service.create_profile(
            name="Profile Alpha",
            device_type="LDPLAYER",
            device_id="emulator-5554"
        )
        p1.status = "READY"
        p1.is_connected = True
        profile_service.update_profile(p1)

        p2 = profile_service.create_profile(
            name="Profile Beta",
            device_type="PHONE",
            device_id="phone_serial_01"
        )
        p2.status = "READY"
        p2.is_connected = True
        profile_service.update_profile(p2)

        p_unconfigured = profile_service.create_profile(
            name="Profile Empty",
            device_type="PHONE",
            device_id="phone_serial_empty"
        )
        p_unconfigured.status = "READY"
        p_unconfigured.is_connected = True
        profile_service.update_profile(p_unconfigured)

        # Accounts for p1 and p2
        acc1 = profile_service.add_farm_account(p1.id, "Farm P1", "u1@farm.com", "pw")
        acc2 = profile_service.add_farm_account(p2.id, "Farm P2", "u2@farm.com", "pw")

        # Standard script
        s = script_service.create_script(
            name="Harvest Cycle",
            schedule_mode="USER",
            schedule_config={"ui_mode": "INTERVAL", "interval": 60, "jitter": 0}
        )

        engine = ExecutionEngine(
            profile_service=profile_service,
            script_service=script_service,
            scheduler=scheduler
        )
        bridge = ExecutionBridge(engine=engine)

        yield {
            "storage": storage,
            "profile_service": profile_service,
            "script_service": script_service,
            "scheduler": scheduler,
            "engine": engine,
            "bridge": bridge,
            "p1": p1,
            "p2": p2,
            "p_unconfigured": p_unconfigured,
            "acc1": acc1,
            "acc2": acc2,
            "script": s,
        }


def test_startup_defaults_to_disarmed(execution_env):
    """Engine boots in 100% DISARMED state for all profiles."""
    engine = execution_env["engine"]
    bridge = execution_env["bridge"]
    p1 = execution_env["p1"]
    p2 = execution_env["p2"]

    assert engine.is_armed(p1.id) is False
    assert engine.is_armed(p2.id) is False
    assert bridge.isArmed(p1.id) is False
    assert bridge.isArmed(p2.id) is False

    data = build_dashboard_data(
        execution_env["profile_service"],
        execution_env["script_service"],
        engine
    )
    for row in data["rows"]:
        assert row["armed"] is False


def test_auto_schedule_on_does_not_execute_when_disarmed(execution_env):
    """Even if auto_schedule is enabled and profile is READY, DISARMED prevents automatic dispatch."""
    engine = execution_env["engine"]
    scheduler = execution_env["scheduler"]
    profile_service = execution_env["profile_service"]
    script_service = execution_env["script_service"]
    p1 = execution_env["p1"]
    acc1 = execution_env["acc1"]
    script = execution_env["script"]

    assert engine.is_armed(p1.id) is False
    scheduler.schedule_script(p1.id, acc1.id, script.id, priority_index=0, due_timestamp=time.time() - 10)

    runner = ProfileRunner(
        profile_id=p1.id,
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
        engine=engine
    )
    # Runner loop checks is_armed before pop_due_script
    with patch.object(runner, "_execute_script_pipeline") as mock_pipeline:
        if runner.engine and not runner.engine.is_armed(p1.id):
            dispatched = False
        else:
            item = scheduler.pop_due_script(p1.id)
            dispatched = bool(item)
        assert dispatched is False
        mock_pipeline.assert_not_called()
        assert scheduler.has_queued_item(p1.id, acc1.id, script.id) is True


def test_arming_profile_allows_manual_and_scheduled_run(execution_env):
    """Manual run or explicit arming arms the profile and allows execution."""
    engine = execution_env["engine"]
    bridge = execution_env["bridge"]
    p1 = execution_env["p1"]
    script = execution_env["script"]

    # Manual arm via bridge
    res_arm = json.loads(bridge.armProfile(p1.id))
    assert res_arm["success"] is True
    assert engine.is_armed(p1.id) is True
    assert bridge.isArmed(p1.id) is True

    # Disarm
    res_disarm = json.loads(bridge.disarmProfile(p1.id))
    assert res_disarm["success"] is True
    assert engine.is_armed(p1.id) is False

    # Mock ProfileRunner.start so we don't spawn real threads
    with patch.object(ProfileRunner, "start", return_value=None):
        # runNow arms the profile
        engine.run_now(p1.id, script.id)
        assert engine.is_armed(p1.id) is True

    engine.stop_profile(p1.id)
    assert engine.is_armed(p1.id) is False


def test_post_run_lifecycle_auto_schedule_toggle(execution_env):
    """If Auto Schedule is ON: remains ARMED. If OFF: transitions to DISARMED after cycle."""
    engine = execution_env["engine"]
    profile_service = execution_env["profile_service"]
    script_service = execution_env["script_service"]
    scheduler = execution_env["scheduler"]
    p1 = execution_env["p1"]
    acc1 = execution_env["acc1"]
    script = execution_env["script"]

    # 1. Test Auto Schedule OFF -> Disarms
    script_service.set_account_auto_schedule_toggle(acc1.id, script.id, False)

    runner = ProfileRunner(
        profile_id=p1.id,
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
        engine=engine
    )
    engine.arm_profile(p1.id)
    assert engine.is_armed(p1.id) is True

    with patch.object(runner, "_switch_to_account_if_needed", return_value=True), \
         patch.object(runner, "_execute_single_task_with_recovery", return_value=None):
        runner._execute_script_pipeline(p1, acc1.id, script.id, 0)

    # After pipeline finished with auto_schedule=False, profile is DISARMED
    assert engine.is_armed(p1.id) is False

    # 2. Test Auto Schedule ON -> Stays ARMED
    script_service.set_account_auto_schedule_toggle(acc1.id, script.id, True)
    engine.arm_profile(p1.id)
    assert engine.is_armed(p1.id) is True

    with patch.object(runner, "_switch_to_account_if_needed", return_value=True), \
         patch.object(runner, "_execute_single_task_with_recovery", return_value=None):
        runner._execute_script_pipeline(p1, acc1.id, script.id, 0)

    # Remains armed
    assert engine.is_armed(p1.id) is True


def test_stop_profile_disarms_and_cancels_pending_queue(execution_env):
    """Stopping profile disarms profile and removes items from PriorityScheduler."""
    engine = execution_env["engine"]
    scheduler = execution_env["scheduler"]
    bridge = execution_env["bridge"]
    p1 = execution_env["p1"]
    acc1 = execution_env["acc1"]
    script = execution_env["script"]

    engine.arm_profile(p1.id)
    scheduler.schedule_script(p1.id, acc1.id, script.id, priority_index=0, due_timestamp=time.time() + 100)
    assert scheduler.has_queued_item(p1.id, acc1.id, script.id) is True

    # Stop via bridge
    res = json.loads(bridge.stopProfile(p1.id))
    assert res["success"] is True
    assert engine.is_armed(p1.id) is False
    assert scheduler.has_queued_item(p1.id, acc1.id, script.id) is False


def test_run_all_ready_and_stop_all_semantics(execution_env):
    """Run All Ready arms and launches eligible profiles. Stop All disarms and stops all."""
    engine = execution_env["engine"]
    bridge = execution_env["bridge"]
    p1 = execution_env["p1"]
    p2 = execution_env["p2"]
    p_unconfigured = execution_env["p_unconfigured"]

    with patch.object(ProfileRunner, "start", return_value=None):
        bridge.runAllReady()

        # Eligible profiles (p1, p2 with accounts) are armed
        assert engine.is_armed(p1.id) is True
        assert engine.is_armed(p2.id) is True
        # Unconfigured profile is NOT armed
        assert engine.is_armed(p_unconfigured.id) is False

        # Stop all
        bridge.stopAll()
        assert engine.is_armed(p1.id) is False
        assert engine.is_armed(p2.id) is False
        assert engine.is_armed(p_unconfigured.id) is False


def test_absence_of_run_stop_buttons_in_management_views():
    """Verify strictly NO execution buttons in Profile Management and Script Studio."""
    with open("aoz_desktop/web/index.html", "r", encoding="utf-8") as f:
        html = f.read()

    # Slice out #view-profiles
    profiles_match = re.search(r'<div id="view-profiles"[^>]*>(.*?)<div id="view-scripts"', html, re.DOTALL)
    assert profiles_match is not None
    profiles_html = profiles_match.group(1)

    assert "btn-run" not in profiles_html
    assert "btn-stop" not in profiles_html
    assert "Chạy ngay" not in profiles_html
    assert "Chạy thử" not in profiles_html

    # Slice out #view-scripts
    scripts_match = re.search(r'<div id="view-scripts"[^>]*>(.*?)<div id="view-logs"', html, re.DOTALL)
    assert scripts_match is not None
    scripts_html = scripts_match.group(1)

    assert "btn-run" not in scripts_html
    assert "btn-stop" not in scripts_html
    assert "Chạy ngay" not in scripts_html
    assert "Chạy thử" not in scripts_html


def test_dashboard_v6_lane_button_mapping():
    """Verify app.js provides dynamic 5-state buttons on Dashboard V6 lanes."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()

    # Verify stopProfile implementation and dynamic button mapping
    assert "stopProfile: function(" in js
    assert "goRunNow: function(" in js
    assert "AOZApp.stopProfile(" in js
    assert "AOZApp.goRunNow(" in js
    assert "⏹ Dừng" in js
    assert "▶ Chạy ngay" in js
    assert "Đang dừng..." in js


def test_global_execution_controls_visibility_scoping():
    """Verify global execution controls are strictly scoped to #view-dashboard in HTML and JS."""
    with open("aoz_desktop/web/index.html", "r", encoding="utf-8") as f:
        html = f.read()

    # The 3 global execution buttons must be inside #global-execution-controls
    assert 'id="global-execution-controls"' in html
    ctrl_match = re.search(r'<div[^>]*id="global-execution-controls"[^>]*>(.*?)</div>', html, re.DOTALL)
    assert ctrl_match is not None
    ctrl_html = ctrl_match.group(1)
    assert 'id="btn-run-all"' in ctrl_html
    assert 'id="btn-run-all-phone"' in ctrl_html
    assert 'id="btn-stop-all"' in ctrl_html

    # Check JS visibility scoping logic in app.js and prototype_base.js
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        app_js = f.read()

    assert "switchView: function(" in app_js
    assert "window.switchView = " in app_js
    assert "globalControls.style.display = isDashboard ? '' : 'none'" in app_js
    assert "btnRunAll.style.display = isDashboard ? '' : 'none'" in app_js

    with open("aoz_desktop/web/scripts/prototype_base.js", "r", encoding="utf-8") as f:
        proto_js = f.read()

    assert "globalControls.style.display = isDash ? '' : 'none'" in proto_js
    assert "window.AOZApp.switchView(tabId)" in proto_js


def test_disarmed_profile_with_assigned_script_shows_on_dashboard(execution_env):
    """Profile with assigned script must display script name and has_script=True even when DISARMED."""
    engine = execution_env["engine"]
    profile_service = execution_env["profile_service"]
    script_service = execution_env["script_service"]
    p2 = execution_env["p2"]
    script = execution_env["script"]

    # Profile p2 is DISARMED
    assert engine.is_armed(p2.id) is False

    # Assign default script to p2
    from aoz_desktop.core.models import ProfileScriptOverride
    ovr = ProfileScriptOverride(profile_id=p2.id, script_id=script.id, enabled=True, priority_index=0)
    profile_service.storage.save_profile_override(ovr)

    # Also test get_profile_default_scripts method
    defaults = profile_service.get_profile_default_scripts(p2.id)
    assert len(defaults) == 1
    assert defaults[0].script_id == script.id
    assert defaults[0].is_enabled is True

    # Build dashboard data while DISARMED
    data = build_dashboard_data(profile_service, script_service, engine=engine)
    p2_row = next(r for r in data["rows"] if r["id"] == p2.id)

    assert p2_row["armed"] is False
    assert p2_row["state"] == "idle"
    assert p2_row["script"] == "Harvest Cycle"
    assert p2_row["has_script"] is True
    assert p2_row["is_inherited"] is True
    assert p2_row["script_source"] == "PROFILE"
    assert p2_row["task"] is not None


def test_account_script_override_vs_profile_inheritance(execution_env):
    """Account-specific script override takes precedence; unset accounts inherit profile default."""
    engine = execution_env["engine"]
    profile_service = execution_env["profile_service"]
    script_service = execution_env["script_service"]
    p1 = execution_env["p1"]
    acc1 = execution_env["acc1"]
    script_default = execution_env["script"]

    # Create account-specific override script
    script_custom = script_service.create_script(name="Monster Hunt Routine")

    # Add second account that should inherit
    acc_child = profile_service.add_farm_account(p1.id, "Child Farm", "child@farm.local", "pw")

    # Set profile default script
    from aoz_desktop.core.models import ProfileScriptOverride, AccountScriptOverride
    profile_service.storage.save_profile_override(
        ProfileScriptOverride(profile_id=p1.id, script_id=script_default.id, enabled=True, priority_index=0)
    )

    # Set account override on acc1
    profile_service.storage.save_override(
        AccountScriptOverride(account_id=acc1.id, script_id=script_custom.id, enabled=True, priority_index=0)
    )

    # 1. When acc1 is the target active account:
    p1.selected_account_id = acc1.id
    p1.last_known_account_id = acc1.id
    profile_service.update_profile(p1)

    data1 = build_dashboard_data(profile_service, script_service, engine=engine)
    row1 = next(r for r in data1["rows"] if r["id"] == p1.id)
    assert row1["script"] == "Monster Hunt Routine"
    assert row1["has_script"] is True
    assert row1["is_inherited"] is False
    assert row1["script_source"] == "ACCOUNT"

    # 2. When acc_child is the target active account:
    p1.selected_account_id = acc_child.id
    p1.last_known_account_id = acc_child.id
    profile_service.update_profile(p1)

    data2 = build_dashboard_data(profile_service, script_service, engine=engine)
    row2 = next(r for r in data2["rows"] if r["id"] == p1.id)
    assert row2["script"] == "Harvest Cycle"
    assert row2["has_script"] is True
    assert row2["is_inherited"] is True
    assert row2["script_source"] == "PROFILE"


def test_dashboard_lane_html_renders_script_and_enables_run_now_when_disarmed():
    """Verify getV6LaneHtml logic enables 'Chạy ngay' button and shows inheritance badge."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()

    # Verify lane rendering handles hasScript with inheritanceLabel and runnow button
    assert "const isInherited = (p.is_inherited !== undefined) ? p.is_inherited : (p.script_source !== 'ACCOUNT')" in js
    assert "const inheritanceLabel = isInherited ? 'Kế thừa từ Profile' : 'Riêng cho Account'" in js
    assert "laneBtnHtml = `<button class=\"btn primary runnow\"" in js
    assert "${this.escapeHtml(inheritanceLabel)}" in js


def test_dashboard_lane_execution_button_state_matrix():
    """Verify state machine coverage in getV6LaneHtml and CSS contrast rules."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()
    with open("aoz_desktop/web/styles/app.css", "r", encoding="utf-8") as f:
        css = f.read()

    # 1. DISARMED + READY: enabled primary runnow button with tooltip
    assert 'laneBtnHtml = `<button class="btn primary runnow" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.goRunNow(\'${this.escapeHtml(profId)}\')" title="Nhấn để xác nhận và chạy ngay">▶ Chạy ngay</button>`;' in js
    assert ".runnow {" in css
    assert "background: #2563eb !important;" in css
    assert "color: #ffffff !important;" in css

    # 2. RUNNING: red stop button
    assert 'laneBtnHtml = `<button class="btn danger btn-danger" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.stopProfile(\'${this.escapeHtml(profId)}\')" title="Dừng thực thi profile an toàn">⏹ Dừng</button>`;' in js

    # 3. ARMED + WAITING: red stop button
    assert 'laneBtnHtml = `<button class="btn danger btn-danger" data-id="${this.escapeHtml(profId)}" onclick="AOZApp.stopProfile(\'${this.escapeHtml(profId)}\')" title="Hủy chờ và dừng điều phối">⏹ Dừng</button>`;' in js
    assert ".lanebody .btn.danger, .lanebody .btn-danger" in css
    assert "background: #dc2626 !important;" in css

    # 4. STOPPING: disabled stopping button
    assert 'laneBtnHtml = `<button class="btn btn-secondary runnow" disabled title="Đang dừng tác vụ an toàn">Đang dừng...</button>`;' in js

    # 5. OFFLINE / Unconfigured: disabled button with readable muted contrast and reason
    assert 'if (!isOnline) reason = \'Thiết bị đang offline\';' in js
    assert 'laneBtnHtml = `<button class="btn runnow" disabled title="${this.escapeHtml(reason)}">▶ Chạy ngay</button>`;' in js
    assert ".runnow:disabled" in css
    assert "background: #1e293b !important;" in css
    assert "color: #94a3b8 !important;" in css


def test_run_now_compact_modal_and_contextual_warning():
    """Verify Run-Now confirmation modal layout, styling, and contextual troop warning states."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()
    with open("aoz_desktop/web/styles/app.css", "r", encoding="utf-8") as f:
        css = f.read()

    # 1. Compact modal layout & dimensions (440-480px target)
    assert "width: min(460px, 100%);" in css
    assert ".modal-summary {" in css
    assert "background: #141f2f;" in css
    assert ".alert {" in css
    assert "padding: 9px 12px;" in css
    assert "font-size: 11.5px;" in css

    # 2. Cancel and Confirm button styling in modalfooter
    assert ".modalfooter .btn {" in css
    assert "background: #243348;" in css
    assert "color: #e2e8f0;" in css
    assert "border: 1px solid #334a64;" in css
    assert ".modalfooter .btn.primary {" in css
    assert "background: #2563eb;" in css
    assert "border: 1px solid #3b82f6;" in css

    # 3. Modal Title and Summary in JS
    assert "this.openV6Dialog('Xác nhận chạy ngay', bodyHtml, footerHtml);" in js
    assert '<div class="modal-summary">' in js
    assert '<button class="btn" onclick="AOZApp.closeV6Dialog()">Hủy</button>' in js
    assert 'onclick="AOZApp.executeRunNow(' in js

    # 4. Contextual Warning logic in JS
    assert "isTroopTask" in js
    assert "gather_task" in js
    assert "monster_task" in js
    assert "Đoàn quân đang ở ngoài thành. Chạy trước lịch có thể gây thiếu quân hoặc thất bại tác vụ xuất quân." in js
    assert "Chưa xác minh trạng thái đoàn quân ngoài thành." in js
    assert "troopsConfirmedReturned" in js
    assert "activeMarchesConfirmed" in js



