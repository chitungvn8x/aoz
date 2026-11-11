"""
End-to-End Visual Screenshot Capture & Production Layout Regression Suite

Executes real WebEngine offscreen rendering across 1366x768 and 1920x1080,
verifying V4.6 3-column layout parity, schedule positioning, inline task expansion,
schedule mode switching (Gather, Cron), stress scenarios, and interaction handlers.
"""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

import json
import time
import shutil
import tempfile
from typing import Dict, Any, List, Optional

# Enforce clean high-DPI scaling before any Qt imports
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
os.environ["QT_SCALE_FACTOR"] = "1"
os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"

from aoz_desktop.shell.webview import AOZWebEngineView
try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer, QEventLoop, Qt
except ImportError:
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QTimer, QEventLoop, Qt

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry


REPORTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "reports", "screenshots"))
PRE_INTERACTION_DIR = os.path.abspath(os.path.join(REPORTS_DIR, "pre_interaction"))
RESPONSIVE_GATHER_DIR = os.path.abspath(os.path.join(REPORTS_DIR, "responsive_gather"))
os.makedirs(REPORTS_DIR, exist_ok=True)
os.makedirs(PRE_INTERACTION_DIR, exist_ok=True)
os.makedirs(RESPONSIVE_GATHER_DIR, exist_ok=True)


class WebEngineTestRunner:
    def __init__(self, storage: EncryptedLocalStorage):
        self.storage = storage
        self.app = QApplication.instance() or QApplication(sys.argv)
        self.view = AOZWebEngineView(storage=self.storage)
        self.view.show()
        self._wait_for_load()

    def _wait_for_load(self, timeout_ms: int = 12000):
        loop = QEventLoop()
        self.view.loadFinished.connect(lambda ok: loop.quit())
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()

        # Let QWebChannel and initial DOM render stabilize
        self.wait_ms(1500)

    def wait_ms(self, ms: int):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def run_js(self, js_code: str, timeout_ms: int = 5000) -> Any:
        loop = QEventLoop()
        results = []

        def callback(val):
            results.append(val)
            loop.quit()

        self.view.page().runJavaScript(js_code, callback)
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        return results[0] if results else None

    def resize(self, width: int, height: int):
        self.view.setFixedSize(width, height)
        self.view.resize(width, height)
        self.wait_ms(400)

    def capture(self, filename: str, target_dir: Optional[str] = None) -> str:
        out_dir = target_dir or REPORTS_DIR
        os.makedirs(out_dir, exist_ok=True)
        filepath = os.path.join(out_dir, filename)
        pixmap = self.view.grab()
        pixmap.save(filepath, "PNG")
        print(f"[CAPTURE] Saved {filename} ({pixmap.width()}x{pixmap.height()}) -> {filepath}")
        return filepath

    def close(self):
        self.view.close()
        self.wait_ms(200)


def create_temp_env():
    temp_dir = tempfile.mkdtemp(prefix="aoz_screenshot_test_")
    db_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=db_path)
    return temp_dir, storage



def capture_pre_interaction_integrity(target_dir: str = PRE_INTERACTION_DIR) -> Dict[str, str]:
    """
    Captures the 7 mandatory pre-interaction integrity offscreen WebEngine screenshots:
    1. 01_overview_zero_state.png (Overview 0 profiles: Run All disabled, Stop All disabled, empty state)
    2. 02_profiles_no_selection.png (Profiles with no selection: actions disabled, clean empty state)
    3. 03_script_studio_zero_state.png (Script Studio 0 scripts: script actions disabled, Schedule Editor disabled, title 'Chưa có Kịch bản')
    4. 04_task_warehouse_icons.png (Kho tác vụ clean SVG icons, no raw text like 'wheat'/'atom', '+ Thêm' buttons visible and disabled)
    5. 05_create_script_modal_schedule.png (Modal 'Tạo Kịch Bản Mới' open with shared ScheduleEditor, Gather mode disabled with notice)
    6. 06_custom_dropdown_open.png (Custom AozSelect open displaying dark-themed menu, zero native white popup)
    7. 07_schedule_editor_disabled.png (Schedule Editor in disabled / empty state)
    """
    print("\n================================================================================")
    print("CAPTURING PRE-INTERACTION INTEGRITY SUITE (7 WebEngine Screenshots)")
    print("================================================================================")
    results = {}
    tmp_dir, storage = create_temp_env()
    runner = WebEngineTestRunner(storage)
    try:
        runner.resize(1366, 768)

        # ----------------------------------------------------------------------
        # 1. 01_overview_zero_state.png
        # ----------------------------------------------------------------------
        runner.run_js("if (typeof switchTab === 'function') switchTab('overview');")
        runner.wait_ms(800)
        run_all_disabled = runner.run_js("(() => { const b = document.getElementById('btn-run-all'); return b ? b.disabled : null; })()")
        stop_all_disabled = runner.run_js("(() => { const b = document.getElementById('btn-stop-all'); return b ? b.disabled : null; })()")
        empty_row = runner.run_js("document.getElementById('overview-empty-row') !== null")
        print(f"[PRE-01] Overview zero-state: btn-run-all disabled={run_all_disabled}, btn-stop-all disabled={stop_all_disabled}, empty_row={empty_row}")
        results["01_overview_zero_state"] = runner.capture("01_overview_zero_state.png", target_dir)

        # ----------------------------------------------------------------------
        # 2. 02_profiles_no_selection.png
        # ----------------------------------------------------------------------
        runner.run_js("if (typeof switchTab === 'function') switchTab('profiles');")
        runner.wait_ms(800)
        profile_actions_disabled = runner.run_js("""
            (() => {
                const ids = ['btn-view-screen', 'btn-clone-ld', 'btn-check-conn', 'btn-delete-profile', 'btn-add-account'];
                return ids.every(id => {
                    const b = document.getElementById(id);
                    return b && b.disabled;
                });
            })()
        """)
        profile_name = runner.run_js("(() => { const el = document.getElementById('detail-profile-name'); return el ? el.innerText : ''; })()")
        print(f"[PRE-02] Profiles no-selection: actions disabled={profile_actions_disabled}, title={profile_name}")
        results["02_profiles_no_selection"] = runner.capture("02_profiles_no_selection.png", target_dir)

        # ----------------------------------------------------------------------
        # 3. 03_script_studio_zero_state.png
        # ----------------------------------------------------------------------
        runner.run_js("if (typeof switchTab === 'function') switchTab('scripts');")
        runner.wait_ms(800)
        script_actions_disabled = runner.run_js("""
            (() => {
                const ids = ['btn-apply-script', 'btn-dup-script', 'btn-save-script', 'btn-delete-script'];
                return ids.every(id => {
                    const b = document.getElementById(id);
                    return b && b.disabled;
                });
            })()
        """)
        script_title = runner.run_js("(() => { const el = document.getElementById('studio-script-title'); return el ? el.innerText : ''; })()")
        print(f"[PRE-03] Script Studio zero-state: actions disabled={script_actions_disabled}, title={script_title}")
        results["03_script_studio_zero_state"] = runner.capture("03_script_studio_zero_state.png", target_dir)

        # ----------------------------------------------------------------------
        # 4. 04_task_warehouse_icons.png
        # ----------------------------------------------------------------------
        runner.run_js("""
            (() => {
                const col2 = document.querySelector('.script-editor-column');
                if (col2) col2.scrollTop = col2.scrollHeight;
                const grid = document.getElementById('available-tasks-grid');
                if (grid) grid.scrollIntoView({ behavior: 'instant', block: 'center' });
            })()
        """)
        runner.wait_ms(600)
        warehouse_stats = runner.run_js("""
            (() => {
                const grid = document.getElementById('available-tasks-grid');
                if (!grid) return null;
                const cards = grid.querySelectorAll('.card-elevated');
                const addBtns = grid.querySelectorAll('button');
                const allDisabled = Array.from(addBtns).every(b => b.disabled);
                const hasSvgIcons = Array.from(cards).every(c => c.querySelector('svg.task-icon-svg') !== null);
                return {
                    count: cards.length,
                    all_disabled: allDisabled,
                    has_svg_icons: hasSvgIcons
                };
            })()
        """)
        print(f"[PRE-04] Task Warehouse Icons: {warehouse_stats}")
        results["04_task_warehouse_icons"] = runner.capture("04_task_warehouse_icons.png", target_dir)

        # ----------------------------------------------------------------------
        # 5. 05_create_script_modal_schedule.png
        # ----------------------------------------------------------------------
        runner.run_js("""
            (() => {
                if (typeof openModal === 'function') openModal('modal-create-script');
            })()
        """)
        runner.wait_ms(800)
        modal_stats = runner.run_js("""
            (() => {
                const m = document.getElementById('modal-create-script');
                const isOpen = m && (m.classList.contains('active') || m.style.display !== 'none');
                const gatherRadio = document.getElementById('new_script-radio-gather');
                const isGatherDisabled = gatherRadio ? gatherRadio.disabled : false;
                const schedAccordion = document.getElementById('new_script-schedule-accordion');
                return {
                    is_open: isOpen,
                    gather_disabled: isGatherDisabled,
                    has_schedule_accordion: !!schedAccordion
                };
            })()
        """)
        print(f"[PRE-05] Create Script Modal: {modal_stats}")
        results["05_create_script_modal_schedule"] = runner.capture("05_create_script_modal_schedule.png", target_dir)

        # Close modal
        runner.run_js("if (typeof closeModal === 'function') closeModal('modal-create-script');")
        runner.wait_ms(400)

        # ----------------------------------------------------------------------
        # 6. 06_custom_dropdown_open.png
        # ----------------------------------------------------------------------
        runner.run_js("if (typeof switchTab === 'function') switchTab('logs');")
        runner.wait_ms(600)
        runner.run_js("""
            (() => {
                const sel = document.getElementById('filterLogLevel');
                if (sel && sel._aozSelect) {
                    sel._aozSelect.open();
                } else {
                    const trigger = document.querySelector('.aoz-select-trigger');
                    if (trigger) trigger.click();
                }
            })()
        """)
        runner.wait_ms(500)
        dropdown_open = runner.run_js("""
            (() => {
                const dd = document.querySelector('.aoz-select-dropdown');
                return dd && dd.style.display !== 'none';
            })()
        """)
        print(f"[PRE-06] Custom AozSelect Dropdown Open: {dropdown_open}")
        results["06_custom_dropdown_open"] = runner.capture("06_custom_dropdown_open.png", target_dir)

        # ----------------------------------------------------------------------
        # 7. 07_schedule_editor_disabled.png
        # ----------------------------------------------------------------------
        runner.run_js("if (typeof switchTab === 'function') switchTab('scripts');")
        runner.wait_ms(600)
        runner.run_js("""
            (() => {
                const c3 = document.querySelector('.studio-layout > .schedule-column');
                if (c3) c3.scrollIntoView({ behavior: 'instant', block: 'start' });
            })()
        """)
        runner.wait_ms(400)
        sched_disabled_stats = runner.run_js("""
            (() => {
                const schedBox = document.getElementById('studio-schedule-accordion');
                const notice = document.getElementById('studio-sched-empty-notice');
                const inputs = schedBox ? schedBox.querySelectorAll('input') : [];
                const allDisabled = Array.from(inputs).every(i => i.disabled);
                return {
                    has_sched_box: !!schedBox,
                    opacity: schedBox ? schedBox.style.opacity : null,
                    all_inputs_disabled: allDisabled,
                    notice_visible: notice ? notice.style.display !== 'none' : false
                };
            })()
        """)
        print(f"[PRE-07] Schedule Editor Disabled State: {sched_disabled_stats}")
        results["07_schedule_editor_disabled"] = runner.capture("07_schedule_editor_disabled.png", target_dir)

    finally:
        runner.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("================================================================================")
    print("PRE-INTERACTION INTEGRITY SCREENSHOTS CAPTURED SUCCESSFULLY")
    print("================================================================================\n")
    return results


def capture_responsive_gather_suite(target_dir: str = RESPONSIVE_GATHER_DIR) -> Dict[str, str]:
    """
    Captures the 4 mandatory responsive action bar & gather capability screenshots:
    1. 01_windowed_1280x800.png (Windowed 1280x800: Column 2 header not squeezed, Column 3 action footer displayed)
    2. 02_maximized_1920x1080.png (Maximized 1920x1080: standard 3-column layout, Column 3 footer actions)
    3. 03_gather_schedule_disabled.png (Script 0 tasks: Gather mode disabled, opacity 0.45, warning text in red)
    4. 04_gather_schedule_enabled.png (Script with Gather task: Gather mode enabled, radio ready, opacity 1)
    """
    print("\n================================================================================")
    print("CAPTURING RESPONSIVE GATHER SUITE (4 WebEngine Screenshots)")
    print("================================================================================")
    results = {}
    tmp_dir, storage = create_temp_env()
    reg = TaskRegistry()
    ss = ScriptService(storage, registry=reg)

    # Create 2 scripts: one without gather task, one with gather task
    s_empty = ss.create_script("Kịch bản Mới (Chưa có tác vụ)")

    s_gather = ss.create_script("Chiến dịch Thu gom & Tuần tra Nông trại")
    ss.append_task_to_script(s_gather.id, "city_harvest_task")
    ss.append_task_to_script(s_gather.id, "gather_task")
    ss.append_task_to_script(s_gather.id, "daily_login_task")

    runner = WebEngineTestRunner(storage)
    try:
        # Switch to scripts view
        runner.run_js("if (typeof switchTab === 'function') switchTab('scripts');")
        runner.wait_ms(800)

        # ----------------------------------------------------------------------
        # 1. 01_windowed_1280x800.png
        # ----------------------------------------------------------------------
        runner.resize(1280, 800)
        runner.run_js(f"if (window.AOZApp) AOZApp.selectScript('{s_gather.id}');")
        runner.wait_ms(800)

        header_buttons_count = runner.run_js("""
            (() => {
                const header = document.querySelector('.script-editor-column .card:first-child > div:first-child');
                return header ? header.querySelectorAll('button').length : -1;
            })()
        """)
        footer_buttons_count = runner.run_js("""
            (() => {
                const footer = document.querySelector('.schedule-column .studio-actions-footer');
                return footer ? footer.querySelectorAll('button').length : -1;
            })()
        """)
        print(f"[RESPONSIVE 01] 1280x800 Header buttons: {header_buttons_count}, Footer buttons: {footer_buttons_count}")
        results["01_windowed_1280x800"] = runner.capture("01_windowed_1280x800.png", target_dir)

        # ----------------------------------------------------------------------
        # 2. 02_maximized_1920x1080.png
        # ----------------------------------------------------------------------
        runner.resize(1920, 1080)
        runner.wait_ms(600)
        results["02_maximized_1920x1080"] = runner.capture("02_maximized_1920x1080.png", target_dir)

        # ----------------------------------------------------------------------
        # 3. 03_gather_schedule_disabled.png
        # ----------------------------------------------------------------------
        runner.resize(1366, 768)
        runner.run_js(f"if (window.AOZApp) AOZApp.selectScript('{s_empty.id}');")
        runner.wait_ms(800)

        disabled_stats = runner.run_js("""
            (() => {
                const rGather = document.getElementById('radio-mode-gather');
                const optGather = document.getElementById('studio-opt-gather');
                const subtext = document.getElementById('gather-mode-subtext');
                return {
                    gather_disabled: rGather ? rGather.disabled : null,
                    opacity: optGather ? optGather.style.opacity : null,
                    has_red_subtext: subtext ? (subtext.style.color === 'rgb(239, 68, 68)' || subtext.style.color === '#ef4444') : false,
                    subtext: subtext ? subtext.innerText : null
                };
            })()
        """)
        print(f"[RESPONSIVE 03] Gather disabled stats: {disabled_stats}")
        results["03_gather_schedule_disabled"] = runner.capture("03_gather_schedule_disabled.png", target_dir)

        # ----------------------------------------------------------------------
        # 4. 04_gather_schedule_enabled.png
        # ----------------------------------------------------------------------
        runner.run_js(f"if (window.AOZApp) AOZApp.selectScript('{s_gather.id}');")
        runner.wait_ms(800)

        enabled_stats = runner.run_js("""
            (() => {
                const rGather = document.getElementById('radio-mode-gather');
                const optGather = document.getElementById('studio-opt-gather');
                const subtext = document.getElementById('gather-mode-subtext');
                if (rGather) rGather.checked = true;
                if (typeof onStudioScheduleModeSelect === 'function') onStudioScheduleModeSelect('GATHER');
                return {
                    gather_disabled: rGather ? rGather.disabled : null,
                    opacity: optGather ? optGather.style.opacity : null,
                    subtext: subtext ? subtext.innerText : null
                };
            })()
        """)
        runner.wait_ms(400)
        print(f"[RESPONSIVE 04] Gather enabled stats: {enabled_stats}")
        results["04_gather_schedule_enabled"] = runner.capture("04_gather_schedule_enabled.png", target_dir)

    finally:
        runner.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("================================================================================")
    print("RESPONSIVE GATHER SCREENSHOTS CAPTURED SUCCESSFULLY")
    print("================================================================================\n")
    return results


def run_all_checks_and_captures():
    results = {}
    print("================================================================================")
    print("STARTING AOZ WEBENGINE AUTOMATED VISUAL & REGRESSION SUITE")
    print("================================================================================")

    # --------------------------------------------------------------------------
    # SCENARIO 1: Clean Empty State (0 profiles, 0 accounts, 0 scripts)
    # --------------------------------------------------------------------------
    print("\n--- SCENARIO 1: Clean Empty State ---")
    tmp_dir1, storage1 = create_temp_env()
    runner1 = WebEngineTestRunner(storage1)
    try:
        runner1.resize(1366, 768)

        # 1. Overview empty
        runner1.run_js("if (typeof switchTab === 'function') switchTab('overview');")
        runner1.wait_ms(600)
        p3 = runner1.capture("03_overview_empty_1366x768.png")
        results["03_overview_empty_1366x768"] = p3

        empty_row = runner1.run_js("document.getElementById('overview-empty-row') !== null")
        total_stat = runner1.run_js("document.getElementById('stat-total-profiles').innerText")
        print(f"Empty row present: {empty_row}, Stat total profiles: {total_stat}")
        assert empty_row is True, "Empty row in overview not found"
        assert total_stat == "0", f"Expected 0 profiles, got {total_stat}"

        # 2. Profiles empty
        runner1.run_js("if (typeof switchTab === 'function') switchTab('profiles');")
        runner1.wait_ms(600)
        p4 = runner1.capture("04_profiles_empty_1366x768.png")
        results["04_profiles_empty_1366x768"] = p4

        profiles_count = runner1.run_js("document.querySelectorAll('#profiles-master-list .profile-card-item').length")
        print(f"Profiles count in list: {profiles_count}")
        assert profiles_count == 0, f"Expected 0 profiles in master list, got {profiles_count}"

    finally:
        runner1.close()
        shutil.rmtree(tmp_dir1, ignore_errors=True)

    # --------------------------------------------------------------------------
    # SCENARIO 2: Standard Script Studio (3 Columns, Inline Task, Sched Modes)
    # --------------------------------------------------------------------------
    print("\n--- SCENARIO 2: Standard Script Studio ---")
    tmp_dir2, storage2 = create_temp_env()
    reg = TaskRegistry()
    ss2 = ScriptService(storage2, registry=reg)

    s1 = ss2.create_script("Chiến dịch Thu hoạch & Tuần tra")
    ss2.append_task_to_script(s1.id, "city_harvest_task")
    ss2.append_task_to_script(s1.id, "gather_task")
    ss2.append_task_to_script(s1.id, "daily_login_task")

    s2 = ss2.create_script("Tiêu diệt Quái vật & Boss")
    ss2.append_task_to_script(s2.id, "monster_task")

    runner2 = WebEngineTestRunner(storage2)
    try:
        # Switch to scripts view and select script 1
        runner2.run_js("if (typeof switchTab === 'function') switchTab('scripts');")
        runner2.wait_ms(600)
        runner2.run_js(f"if (window.AOZApp && AOZApp.selectScript) AOZApp.selectScript('{s1.id}');")
        runner2.wait_ms(800)

        # 1. 01_script_studio_1366x768.png
        runner2.resize(1366, 768)
        runner2.wait_ms(400)
        p1 = runner2.capture("01_script_studio_1366x768.png")
        results["01_script_studio_1366x768"] = p1

        # Programmatic 3-column layout verification at 1366x768
        layout_metrics_1366 = runner2.run_js("""
            (() => {
                const c1 = document.querySelector('.studio-layout > .master-list-panel');
                const c2 = document.querySelector('.studio-layout > .script-editor-column');
                const c3 = document.querySelector('.studio-layout > .schedule-column');
                if (!c1 || !c2 || !c3) return null;
                const r1 = c1.getBoundingClientRect();
                const r2 = c2.getBoundingClientRect();
                const r3 = c3.getBoundingClientRect();
                return {
                    c1: { left: r1.left, right: r1.right, width: r1.width, top: r1.top },
                    c2: { left: r2.left, right: r2.right, width: r2.width, top: r2.top },
                    c3: { left: r3.left, right: r3.right, width: r3.width, top: r3.top },
                    side_by_side: (r1.right <= r2.left && r2.right <= r3.left),
                    schedule_not_at_bottom: (r3.top < r2.bottom && Math.abs(r3.top - r2.top) < 10)
                };
            })()
        """)
        print(f"Layout Metrics (1366x768): {layout_metrics_1366}")
        assert layout_metrics_1366 is not None, "Failed to retrieve layout metrics"
        assert layout_metrics_1366["side_by_side"] is True, "Columns are NOT side-by-side at 1366x768"
        assert layout_metrics_1366["schedule_not_at_bottom"] is True, "Schedule dropped to bottom at 1366x768"

        # 2. 02_script_studio_1920x1080.png
        runner2.resize(1920, 1080)
        runner2.wait_ms(400)
        p2 = runner2.capture("02_script_studio_1920x1080.png")
        results["02_script_studio_1920x1080"] = p2

        layout_metrics_1920 = runner2.run_js("""
            (() => {
                const c1 = document.querySelector('.studio-layout > .master-list-panel');
                const c2 = document.querySelector('.studio-layout > .script-editor-column');
                const c3 = document.querySelector('.studio-layout > .schedule-column');
                const r1 = c1.getBoundingClientRect();
                const r2 = c2.getBoundingClientRect();
                const r3 = c3.getBoundingClientRect();
                return {
                    side_by_side: (r1.right <= r2.left && r2.right <= r3.left),
                    schedule_not_at_bottom: (r3.top < r2.bottom && Math.abs(r3.top - r2.top) < 10)
                };
            })()
        """)
        print(f"Layout Metrics (1920x1080): {layout_metrics_1920}")
        assert layout_metrics_1920["side_by_side"] is True, "Columns not side-by-side at 1920x1080"
        assert layout_metrics_1920["schedule_not_at_bottom"] is True, "Schedule dropped at 1920x1080"

        # 3. 05_task_expanded.png (Inline config expanded)
        runner2.resize(1366, 768)
        runner2.run_js("if (window.AOZApp && AOZApp.toggleTaskInline) AOZApp.toggleTaskInline(0);")
        runner2.wait_ms(800)
        p5 = runner2.capture("05_task_expanded.png")
        results["05_task_expanded"] = p5

        expanded_visible = runner2.run_js("""
            (() => {
                const p = document.getElementById('task-inline-panel-0');
                return p && p.style.display === 'block' && p.offsetHeight > 20;
            })()
        """)
        print(f"Task 0 Inline Config Expanded and Visible: {expanded_visible}")
        assert expanded_visible is True, "Task inline config panel was not expanded"

        # 4. 06_schedule_gather.png (Schedule in Gather mode)
        runner2.run_js("""
            (() => {
                if (typeof onStudioScheduleModeSelect === 'function') {
                    onStudioScheduleModeSelect('GATHER');
                } else if (typeof onUnifiedScheduleChange === 'function') {
                    onUnifiedScheduleChange('studio', 'GATHER');
                }
                const rad = document.getElementById('radio-mode-gather');
                if (rad) rad.checked = true;
            })()
        """)
        runner2.wait_ms(600)
        p6 = runner2.capture("06_schedule_gather.png")
        results["06_schedule_gather"] = p6

        gather_active = runner2.run_js("""
            (() => {
                const opt = document.getElementById('studio-opt-gather');
                return opt && opt.classList.contains('active');
            })()
        """)
        print(f"Schedule Gather Mode Active: {gather_active}")
        assert gather_active is True, "Gather mode option was not marked active"

        # 5. 07_schedule_cron.png (Schedule in Cron mode)
        runner2.run_js("""
            (() => {
                if (typeof onStudioScheduleModeSelect === 'function') {
                    onStudioScheduleModeSelect('CRON');
                } else if (typeof onUnifiedScheduleChange === 'function') {
                    onUnifiedScheduleChange('studio', 'CRON');
                }
                const rad = document.getElementById('radio-mode-cron');
                if (rad) rad.checked = true;

                // Add sample cron pills if empty
                const container = document.getElementById('studio-cron-pills') || document.getElementById('studio-cron-pill-container');
                if (container && container.children.length === 0) {
                    ['08:00', '12:30', '18:00', '22:00'].forEach(t => {
                        const pill = document.createElement('span');
                        pill.className = 'cron-pill';
                        pill.innerHTML = `${t} <span onclick="this.parentElement.remove()" style="cursor: pointer; margin-left: 4px;">&times;</span>`;
                        container.appendChild(pill);
                    });
                }
            })()
        """)
        runner2.wait_ms(600)
        p7 = runner2.capture("07_schedule_cron.png")
        results["07_schedule_cron"] = p7

        cron_active = runner2.run_js("""
            (() => {
                const opt = document.getElementById('studio-opt-cron');
                return opt && opt.classList.contains('active');
            })()
        """)
        print(f"Schedule Cron Mode Active: {cron_active}")
        assert cron_active is True, "Cron mode option was not marked active"

    finally:
        runner2.close()
        shutil.rmtree(tmp_dir2, ignore_errors=True)

    # --------------------------------------------------------------------------
    # SCENARIO 3: Stress / Large Data / Long Names (10 scripts, 14 tasks)
    # --------------------------------------------------------------------------
    print("\n--- SCENARIO 3: Stress / Large Data / Long Names ---")
    tmp_dir3, storage3 = create_temp_env()
    ss3 = ScriptService(storage3, registry=reg)

    long_title = "Kịch bản Thu hoạch Siêu Cấp Chiến Lược Vùng Biên Giới"
    s_long = ss3.create_script(long_title)

    # Add 14 tasks to s_long to cause vertical overflow
    task_keys = [
        "city_harvest_task", "gather_task", "daily_login_task", "monster_task",
        "alliance_help_task", "alliance_tech_task", "quest_task",
        "officer_recruit_task", "bio_exploration_task", "army_task",
        "commander_skill_task", "wounded_healing_task", "read_email_task", "city_harvest_task"
    ]
    for tk in task_keys:
        ss3.append_task_to_script(s_long.id, tk)

    # Create 9 additional scripts to stress left panel
    for i in range(1, 10):
        ss3.create_script(f"Kịch bản Vận hành Đội hình Dự phòng #{i}")

    runner3 = WebEngineTestRunner(storage3)
    try:
        runner3.resize(1366, 768)
        runner3.run_js("if (typeof switchTab === 'function') switchTab('scripts');")
        runner3.wait_ms(600)
        runner3.run_js(f"if (window.AOZApp && AOZApp.selectScript) AOZApp.selectScript('{s_long.id}');")
        runner3.wait_ms(1000)

        # 08_large_data_long_names.png
        p8 = runner3.capture("08_large_data_long_names.png")
        results["08_large_data_long_names"] = p8

        stress_metrics = runner3.run_js("""
            (() => {
                const c1 = document.querySelector('.studio-layout > .master-list-panel');
                const c2 = document.querySelector('.studio-layout > .script-editor-column');
                const c3 = document.querySelector('.studio-layout > .schedule-column');
                const titleEl = document.getElementById('studio-script-title');
                const taskRows = document.querySelectorAll('#studio-sequence-list .task-row');
                
                const r1 = c1.getBoundingClientRect();
                const r2 = c2.getBoundingClientRect();
                const r3 = c3.getBoundingClientRect();
                
                const titleStyle = window.getComputedStyle(titleEl);
                const firstTaskHeader = document.querySelector('.task-header-row div div:first-child');
                const firstTaskStyle = firstTaskHeader ? window.getComputedStyle(firstTaskHeader) : null;

                return {
                    scripts_count: document.querySelectorAll('#studio-script-list .profile-card-item').length,
                    tasks_count: taskRows.length,
                    c2_scroll_height: c2.scrollHeight,
                    c2_client_height: c2.clientHeight,
                    c2_can_scroll_vertically: (c2.scrollHeight > c2.clientHeight),
                    side_by_side: (r1.right <= r2.left && r2.right <= r3.left),
                    schedule_not_dropped: (Math.abs(r3.top - r2.top) < 10),
                    title_has_ellipsis: (titleStyle.textOverflow === 'ellipsis' || titleStyle.whiteSpace === 'nowrap'),
                    no_word_by_word_collapse: (firstTaskStyle ? firstTaskStyle.whiteSpace === 'nowrap' : true)
                };
            })()
        """)
        print(f"Stress Metrics: {stress_metrics}")
        assert stress_metrics["scripts_count"] == 10, f"Expected 10 scripts, found {stress_metrics['scripts_count']}"
        assert stress_metrics["tasks_count"] == 14, f"Expected 14 tasks, found {stress_metrics['tasks_count']}"
        assert stress_metrics["c2_can_scroll_vertically"] is True, "Column 2 should be vertically scrollable"
        assert stress_metrics["side_by_side"] is True, "Layout broke side-by-side arrangement"
        assert stress_metrics["schedule_not_dropped"] is True, "Schedule dropped below Column 2"
        assert stress_metrics["title_has_ellipsis"] is True, "Long script title has no ellipsis/nowrap"

    finally:
        runner3.close()
        shutil.rmtree(tmp_dir3, ignore_errors=True)

    # --------------------------------------------------------------------------
    # SCENARIO 4: Full Frontend Interaction Regression
    # --------------------------------------------------------------------------
    print("\n--- SCENARIO 4: Full Frontend Interaction Regression ---")
    tmp_dir4, storage4 = create_temp_env()
    ss4 = ScriptService(storage4, registry=reg)
    s_base = ss4.create_script("Kịch bản Kiểm thử Tương tác")
    ss4.append_task_to_script(s_base.id, "city_harvest_task")

    runner4 = WebEngineTestRunner(storage4)
    try:
        runner4.resize(1366, 768)

        # 1. Navigation switching
        views = ["overview", "profiles", "scripts", "logs", "settings"]
        for v in views:
            active_id = runner4.run_js(f"""
                (() => {{
                    if (typeof switchTab === 'function') switchTab('{v}');
                    const activeView = document.querySelector('.view-content.active');
                    return activeView ? activeView.id : null;
                }})()
            """)
            print(f"Navigated to {v} -> Active view: {active_id}")
            assert active_id == f"view-{v}", f"Navigation to {v} failed"

        # Return to scripts
        runner4.run_js("if (typeof switchTab === 'function') switchTab('scripts');")
        runner4.wait_ms(400)
        runner4.run_js(f"if (window.AOZApp) AOZApp.selectScript('{s_base.id}');")
        runner4.wait_ms(600)

        # 2. Add Task from Available Tasks
        initial_task_count = runner4.run_js("document.querySelectorAll('#studio-sequence-list .task-row').length")
        print(f"Initial task count: {initial_task_count}")
        runner4.run_js("""
            (() => {
                const addBtn = document.querySelector('#available-tasks-grid button');
                if (addBtn) addBtn.click();
            })()
        """)
        runner4.wait_ms(600)
        after_add_count = runner4.run_js("document.querySelectorAll('#studio-sequence-list .task-row').length")
        print(f"Task count after adding from warehouse: {after_add_count}")
        assert after_add_count == initial_task_count + 1, "Failed to add task from Available Tasks"

        # 3. Remove Task from sequence
        runner4.run_js("""
            (() => {
                const removeBtn = document.querySelector('#studio-sequence-list .task-row:last-child button[title="Xóa tác vụ"]');
                if (removeBtn) removeBtn.click();
            })()
        """)
        runner4.wait_ms(600)
        after_remove_count = runner4.run_js("document.querySelectorAll('#studio-sequence-list .task-row').length")
        print(f"Task count after removal: {after_remove_count}")
        assert after_remove_count == initial_task_count, "Failed to remove task from sequence"

        # 4. Modals presence & open/close test
        modals = [
            ("openApplyScriptModal", "modal-apply-script"),
            ("openDuplicateScriptModal", "modal-duplicate-script"),
            ("confirmDeleteCurrentScript", "modal-confirm-delete-script"),
        ]
        for fn_name, modal_id in modals:
            opened = runner4.run_js(f"""
                (() => {{
                    if (typeof {fn_name} === 'function') {{
                        {fn_name}();
                        const m = document.getElementById('{modal_id}');
                        const isOpen = m && (m.classList.contains('active') || m.style.display !== 'none');
                        if (typeof closeModal === 'function') closeModal('{modal_id}');
                        return isOpen;
                    }}
                    return false;
                }})()
            """)
            print(f"Modal {modal_id} triggered by {fn_name}: {opened}")
            assert opened is True, f"Modal {modal_id} failed to open"

        print("All interaction handlers passed successfully!")

    finally:
        runner4.close()
        shutil.rmtree(tmp_dir4, ignore_errors=True)

    print("\n================================================================================")
    print("ALL TESTS & VISUAL SCREENSHOTS COMPLETED SUCCESSFULLY!")
    print(json.dumps(results, indent=2))
    print("================================================================================")
    return results


if __name__ == "__main__":
    if "--pre-only" in sys.argv:
        res = capture_pre_interaction_integrity()
        print(f"Captured {len(res)} pre-interaction screenshots.")
    elif "--responsive-gather-only" in sys.argv:
        res = capture_responsive_gather_suite()
        print(f"Captured {len(res)} responsive gather screenshots.")
    else:
        capture_pre_interaction_integrity()
        capture_responsive_gather_suite()
        run_all_checks_and_captures()
