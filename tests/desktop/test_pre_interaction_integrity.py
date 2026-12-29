"""
Pre-Interaction Integrity & Capability Matrix Automated Test Suite

Covers:
1. Zero Profile Capability Matrix: Run All, Stop All, and profile actions disabled at profiles=0 / selectedProfile=null.
2. Zero Script Capability Matrix: Script actions, task warehouse additions, and schedule inputs disabled at scripts=0 / selectedScript=null.
3. No Icon Identifier Leak: Raw identifier strings ('wheat', 'atom', 'shield-halved', 'user-astronaut', 'crosshairs', 'dragon', 'envelope-open', 'radar') never rendered as plain text nodes.
4. No Native Select in Critical UI: AozSelect presence, auto-upgrade compliance across HTML and JS templates, strict detection of un-upgraded selects.
5. Create Script Modal Schedule Editor: Modal embeds shared ScheduleEditor with Gather mode disabled and warning notice.
6. Capability Button ID Consistency: Audit of getElementById references in JS against index.html DOM IDs.
"""

from __future__ import annotations

import os
import re
from bs4 import BeautifulSoup
import pytest


@pytest.fixture
def web_dir() -> str:
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), '..', '..', 'aoz_desktop', 'web')
    )


@pytest.fixture
def index_html_content(web_dir: str) -> str:
    path = os.path.join(web_dir, 'index.html')
    assert os.path.isfile(path), f'index.html not found at {path}'
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


@pytest.fixture
def app_js_content(web_dir: str) -> str:
    path = os.path.join(web_dir, 'scripts', 'app.js')
    assert os.path.isfile(path), f'app.js not found at {path}'
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


@pytest.fixture
def prototype_base_js_content(web_dir: str) -> str:
    path = os.path.join(web_dir, 'scripts', 'prototype_base.js')
    assert os.path.isfile(path), f'prototype_base.js not found at {path}'
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def test_zero_profile_capability_matrix(index_html_content: str, app_js_content: str):
    """
    Verify buttons btn-run-all, btn-stop-all, btn-view-screen, btn-clone-ld,
    btn-check-conn, btn-delete-profile, btn-add-account are disabled when profiles=0
    or selectedProfile=null.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')
    
    profile_button_ids = [
        'btn-run-all',
        'btn-stop-all',
        'btn-view-screen',
        'btn-clone-ld',
        'btn-check-conn',
        'btn-add-account'
    ]
    
    # 1. Verify existence and initial disabled state in HTML
    for btn_id in profile_button_ids:
        btn = soup.find('button', {'id': btn_id})
        assert btn is not None, f'Profile button #{btn_id} must exist in index.html'
        assert btn.has_attr('disabled'), f'Profile button #{btn_id} must be disabled by default in zero-state HTML'

    # 2. Verify dynamic runtime handling in updateUIStateMatrix in app.js
    assert 'updateUIStateMatrix' in app_js_content, 'app.js must define updateUIStateMatrix'
    
    # Check that Run All and Stop All check readyProfiles / runningProfiles
    assert 'btnRunAll.disabled' in app_js_content
    assert 'btnStopAll.disabled' in app_js_content

    # Check profile buttons handled when hasProfile is false
    for btn_id in ['btn-view-screen', 'btn-clone-ld', 'btn-check-conn', 'btn-add-account']:
        assert btn_id in app_js_content, f'Button {btn_id} must be governed in app.js capability matrix'


def test_zero_script_capability_matrix(index_html_content: str, app_js_content: str):
    """
    Verify buttons btn-apply-script, btn-dup-script, btn-save-script, btn-delete-script,
    task add buttons, and schedule inputs are disabled when scripts=0 or selectedScript=null.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    script_button_ids = [
        'btn-apply-script',
        'btn-dup-script',
        'btn-save-script',
        'btn-delete-script'
    ]

    # 1. Verify script action buttons existence and initial disabled attribute in HTML
    for btn_id in script_button_ids:
        btn = soup.find('button', {'id': btn_id})
        assert btn is not None, f'Script button #{btn_id} must exist in index.html'
        assert btn.has_attr('disabled'), f'Script button #{btn_id} must be disabled by default in zero-state HTML'

    # 2. Verify studio schedule accordion inputs are disabled initially
    sched_box = soup.find('div', {'id': 'studio-schedule-accordion'})
    assert sched_box is not None, '#studio-schedule-accordion must exist in index.html'
    
    sched_inputs = sched_box.find_all('input')
    assert len(sched_inputs) >= 4, f'Expected at least 4 schedule inputs, found {len(sched_inputs)}'
    for inp in sched_inputs:
        assert inp.has_attr('disabled'), f'Schedule input #{inp.get("id")} must be disabled in zero state'

    # 3. Verify app.js enforces disabling when !hasScript
    assert 'hasScript' in app_js_content
    assert 'btn.disabled = !hasScript' in app_js_content
    assert '#available-tasks-grid button' in app_js_content
    assert 'schedElements.forEach' in app_js_content


def test_no_icon_identifier_leak(index_html_content: str, app_js_content: str):
    """
    Scan index.html, app.js, and rendered task warehouse DOM to assert raw icon identifier
    strings ('wheat', 'atom', 'shield-halved', 'user-astronaut', 'crosshairs', 'dragon',
    'envelope-open', 'radar') are NEVER rendered as innerText/text nodes.
    """
    forbidden_raw_icons = [
        'wheat',
        'atom',
        'shield-halved',
        'user-astronaut',
        'crosshairs',
        'dragon',
        'envelope-open',
        'radar'
    ]

    soup = BeautifulSoup(index_html_content, 'html.parser')
    all_texts = [text.strip().lower() for text in soup.stripped_strings]

    for icon in forbidden_raw_icons:
        # Assert none of the raw icon strings exist as standalone text nodes in index.html
        assert icon not in all_texts, f'Raw icon identifier string "{icon}" was found leaked as text in index.html!'

    # Check app.js getTaskIconSvg returns SVG elements and never raw icon names
    assert 'getTaskIconSvg' in app_js_content, 'app.js must implement getTaskIconSvg'
    assert '<svg class="task-icon-svg"' in app_js_content, 'getTaskIconSvg must return SVG markup'

    # Verify task warehouse template does not render ${task.icon} directly as a text node
    assert '>${task.icon}<' not in app_js_content, 'app.js must not interpolate task.icon directly as text node'
    assert ('this.getTaskIconSvg(task)' in app_js_content)


def test_no_native_select_in_critical_ui(web_dir: str, index_html_content: str):
    """
    Assert that AozSelect is present in index.html and user-facing dropdowns
    (Settings, Logs, Create Script, Task config enums) do not use un-upgraded
    native <select> popups.
    Strict check: Also scans JS template strings for dynamically injected <select>
    tags to catch un-upgraded selects (such as prototype_base.js:380).
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    # 1. AozSelect script tag present
    aoz_select_script = soup.find('script', {'src': 'scripts/aoz_select.js'})
    assert aoz_select_script is not None, 'aoz_select.js must be loaded in index.html'

    # 2. Check all selects in index.html have 'select-field' class for AozSelect upgrade
    selects_in_html = soup.find_all('select')
    assert len(selects_in_html) > 0, 'index.html should have select dropdowns'
    for sel in selects_in_html:
        classes = sel.get('class', [])
        is_native = sel.get('data-native') == 'true'
        assert ('select-field' in classes) or is_native, (
            f'Native select #{sel.get("id")} missing "select-field" class or data-native attribute'
        )

    # 3. Strict JS template scan: Any <select> in scripts must have class="select-field" or data-native
    unupgraded_js_selects = []
    scripts_dir = os.path.join(web_dir, 'scripts')
    select_regex = re.compile(r'<select[^>]*>', re.IGNORECASE)

    for fname in sorted(os.listdir(scripts_dir)):
        if not fname.endswith('.js'):
            continue
        fpath = os.path.join(scripts_dir, fname)
        with open(fpath, 'r', encoding='utf-8') as f:
            content = f.read()

        lines = content.split('\n')
        for match in select_regex.finditer(content):
            tag = match.group(0)
            line_no = content[:match.start()].count('\n') + 1
            line_text = lines[line_no - 1].strip()
            # Ignore comments
            if line_text.startswith('*') or line_text.startswith('//') or line_text.startswith('/*'):
                continue
            has_select_field = 'select-field' in tag
            has_native_flag = 'data-native="true"' in tag or "data-native='true'" in tag
            if not has_select_field and not has_native_flag:
                unupgraded_js_selects.append(f'{fname}:{line_no} -> {tag}')

    assert len(unupgraded_js_selects) == 0, (
        f'Found un-upgraded native <select> elements in JS templates (QtWebEngine white popup risk):\n'
        + '\n'.join(unupgraded_js_selects)
    )


def test_create_script_modal_schedule_editor(index_html_content: str):
    """
    Assert modal-create-script contains the shared ScheduleEditor and that
    Gather mode is disabled with required notice.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    modal = soup.find('div', {'id': 'modal-create-script'})
    assert modal is not None, '#modal-create-script must exist in index.html'

    # Check shared schedule editor container inside modal
    sched_box = modal.find('div', {'id': 'new_script-schedule-accordion'})
    assert sched_box is not None, '#new_script-schedule-accordion must exist in modal-create-script'

    # Check 3 schedule mode options
    opt_interval = sched_box.find('div', {'id': 'new_script-opt-interval'})
    opt_gather = sched_box.find('div', {'id': 'new_script-opt-gather'})
    opt_cron = sched_box.find('div', {'id': 'new_script-opt-cron'})
    assert opt_interval is not None, 'Interval mode option missing in modal schedule editor'
    assert opt_gather is not None, 'Gather mode option missing in modal schedule editor'
    assert opt_cron is not None, 'Cron mode option missing in modal schedule editor'

    # Check Gather mode is explicitly disabled in new script creation
    gather_radio = opt_gather.find('input', {'id': 'new_script-radio-gather'})
    assert gather_radio is not None, '#new_script-radio-gather missing'
    assert gather_radio.has_attr('disabled'), 'Gather mode radio must be disabled in new script modal'

    # Check warning notice for Gather mode
    gather_text = opt_gather.get_text()
    assert 'Thu gom' in gather_text, 'Notice must mention Thu gom requirement'
    assert ('Kịch bản mới chưa có tác vụ này' in gather_text or 'Cần có tác vụ' in gather_text), (
        f'Expected Gather requirement notice, got: {gather_text}'
    )


def test_capability_button_id_references_exist(index_html_content: str, app_js_content: str, prototype_base_js_content: str):
    """
    Verify that every button ID referenced in app.js and prototype_base.js
    getElementById calls for capability buttons actually exists in index.html.
    Detects ID mismatches (e.g. btn-check-connection vs btn-check-conn,
    btn-clone-ldplayer vs btn-clone-ld).
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')
    html_ids = set()
    for el in soup.find_all(attrs={'id': True}):
        html_ids.add(el['id'])

    # Find getElementById calls matching button patterns
    get_elem_regex = re.compile(r"getElementById\(['\"](btn-[a-zA-Z0-9_-]+)['\"]\)")
    
    missing_ids = []
    
    for src_name, js_code in [('app.js', app_js_content), ('prototype_base.js', prototype_base_js_content)]:
        for match in get_elem_regex.finditer(js_code):
            btn_id = match.group(1)
            line_no = js_code[:match.start()].count('\n') + 1
            if btn_id not in html_ids:
                missing_ids.append(f'{src_name}:{line_no} referenced #{btn_id} which does not exist in index.html')

    assert len(missing_ids) == 0, (
        f'Found button ID mismatches where JS references IDs not present in index.html:\n'
        + '\n'.join(missing_ids)
    )


def test_account_override_ui_elements_and_bindings(index_html_content: str, app_js_content: str):
    """
    Verify stabilization fixes:
    1. #account-effective-scripts-list does not contain hardcoded mock scripts.
    2. #col3-task-dynamic-form exists in #col3-task-editor-container.
    3. app.js openAddAccountScriptModal sets targetAccountScriptId with currentOverrideAccountId fallback.
    4. app.js addScriptToAccountOnly checks currentOverrideAccountId and refreshes loadAccountEffectiveScripts.
    5. TaskConfigRenderer is invoked in selectTaskInOverrideCol3 and saveTaskSettingsCol3.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    # 1. No static mock scripts in #account-effective-scripts-list
    effective_list = soup.find(id='account-effective-scripts-list')
    assert effective_list is not None, "Missing #account-effective-scripts-list"
    assert effective_list.find(class_='acc-script-item') is None, (
        "Static mock .acc-script-item elements must not remain in #account-effective-scripts-list"
    )

    # 2. #col3-task-dynamic-form exists
    dyn_form = soup.find(id='col3-task-dynamic-form')
    assert dyn_form is not None, "Missing #col3-task-dynamic-form in index.html"

    # 3. openAddAccountScriptModal fallback
    assert "this.targetAccountScriptId = accountId || this.currentOverrideAccountId || null;" in app_js_content, (
        "openAddAccountScriptModal must have fallback to this.currentOverrideAccountId"
    )

    # 4. addScriptToAccountOnly fallback and refresh
    assert "this.targetAccountScriptId || this.currentOverrideAccountId" in app_js_content, (
        "addScriptToAccountOnly must fallback to this.currentOverrideAccountId"
    )
    assert "this.loadAccountEffectiveScripts(accId)" in app_js_content, (
        "addScriptToAccountOnly must call this.loadAccountEffectiveScripts(accId)"
    )

    # 5. TaskConfigRenderer integration in selectTaskInOverrideCol3 and saveTaskSettingsCol3
    assert "TaskConfigRenderer.render(dynContainer, schema" in app_js_content, (
        "selectTaskInOverrideCol3 must render via TaskConfigRenderer"
    )
    assert "TaskConfigRenderer.collectValues(dynContainer)" in app_js_content, (
        "saveTaskSettingsCol3 must collect values via TaskConfigRenderer"
    )


def test_profile_ui_ux_v5_contract(index_html_content: str, app_js_content: str):
    """
    Verify PROFILE UI UX UPDATE contracts:
    UI-01:
      - The cards of the phone wall have no delete button, so the detail panel has the only one (prototype 3).
      - #modal-confirm-delete-profile exists and contains #delete-profile-confirm-msg and #delete-ldplayer-option-container.
      - app.js renders per-profile delete action button (.btn-delete-profile-item) with stopPropagation and confirmDeleteProfile.
      - confirmDeleteProfile stops running/busy profiles and handles modal.
    UI-02:
      - #btn-rename-profile in the detail panel renames in place, without a dialog (prototype 3).
      - #modal-rename-profile is removed from index.html.
      - app.js attaches dblclick on .profile-card-title to startInlineRenameProfile.
      - startInlineRenameProfile validates non-empty and case-insensitive duplicates, invokes renameProfile bridge, and updates detail header.
    UI-03:
      - Omission of raw USER badge/label in UI script lists, overrides, and studio cards.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    # UI-01: one delete button, in the detail panel; it goes through the confirm dialog
    buttons = soup.find_all('button', {'id': 'btn-delete-profile'})
    assert len(buttons) == 1 and 'confirmDeleteCurrentProfile()' in buttons[0]['onclick']

    # UI-01: Confirm delete modal exists with dynamic message element and LDPlayer option
    modal_del = soup.find('div', {'id': 'modal-confirm-delete-profile'})
    assert modal_del is not None, "#modal-confirm-delete-profile must exist"
    assert soup.find(id='delete-profile-confirm-msg') is not None, (
        "#delete-profile-confirm-msg must exist in delete modal"
    )
    assert soup.find(id='delete-ldplayer-option-container') is not None, (
        "#delete-ldplayer-option-container must exist in delete modal"
    )

    # UI-01: Per-profile delete button in app.js
    assert 'btn-delete-profile-item' in app_js_content, (
        "app.js must render .btn-delete-profile-item in profile card"
    )
    assert 'confirmDeleteProfile' in app_js_content, (
        "app.js must define confirmDeleteProfile"
    )
    assert 'executeDeleteProfile' in app_js_content, (
        "app.js must define executeDeleteProfile"
    )

    # UI-02: rename in place from the detail panel, no rename dialog
    assert soup.find('button', {'id': 'btn-rename-profile'})['onclick'] == 'AOZApp.renameCurrentProfile()'
    assert soup.find('div', {'id': 'modal-rename-profile'}) is None, (
        "#modal-rename-profile must be removed from index.html"
    )

    # UI-02: Inline rename in app.js
    assert 'startInlineRenameProfile' in app_js_content, (
        "app.js must define startInlineRenameProfile"
    )
    assert 'profile-inline-rename-input' in app_js_content, (
        "app.js must use .profile-inline-rename-input for inline editing"
    )
    assert 'ondblclick' in app_js_content, (
        "app.js must bind ondblclick for inline rename"
    )

    # UI-03: USER label handled and cleaned from UI rendering
    assert 'schedDesc !== \'USER\'' in app_js_content or 'schedDesc !== "USER"' in app_js_content, (
        "app.js must guard against rendering USER badge in profile script list"
    )
    assert 'modeText !== \'USER\'' in app_js_content or 'modeText !== "USER"' in app_js_content, (
        "app.js must guard against rendering USER text in account script list"
    )


# ==============================================================================
# BUG-01: GATHER MODE ELIGIBILITY, METADATA IDENTIFICATION & NO SILENT MUTATION
# ==============================================================================
def test_bug01_gather_mode_eligibility_and_validation_contract(
    index_html_content: str, app_js_content: str, web_dir: str
):
    """
    Assert full BUG-01 technical requirements:
    1. Canonical identification via metadata (gather_task, supports_dynamic_wake, GATHER), not Vietnamese labels.
    2. Dynamic eligibility: disabled with opacity 0.45 and subtext 'Chỉ khả dụng khi kịch bản có tác vụ thu gom'.
    3. No Silent Mutation: removing gather task does NOT change mode to INTERVAL; displays warning badge instead.
    4. Validation: validateScriptSchedule blocks save/apply when mode is GATHER without gather tasks.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    # 1. index.html baseline check
    radio_gather = soup.find('input', {'id': 'radio-mode-gather'})
    assert radio_gather is not None, "#radio-mode-gather must exist in index.html"
    assert radio_gather.has_attr('disabled'), "#radio-mode-gather must be disabled by default"

    subtext = soup.find(id='gather-mode-subtext')
    assert subtext is not None, "#gather-mode-subtext must exist in index.html"

    # 2. schedule_editor.js checks
    sched_editor_path = os.path.join(web_dir, 'scripts', 'schedule_editor.js')
    assert os.path.isfile(sched_editor_path)
    with open(sched_editor_path, 'r', encoding='utf-8') as f:
        sched_editor_content = f.read()

    assert 'isGatherTask' in sched_editor_content, "schedule_editor.js must define isGatherTask helper"
    assert 'gather_task' in sched_editor_content, "Canonical task_key 'gather_task' must be checked"
    assert 'is_gather_march' in sched_editor_content, "Semantic capability is_gather_march must be checked"

    # Assert no silent mutation in schedule_editor.js
    assert 'onStudioScheduleModeSelect(\'INTERVAL\')' not in sched_editor_content, (
        "schedule_editor.js must NOT silently mutate to INTERVAL on gather task loss"
    )
    assert 'gather-mode-warning-badge' in sched_editor_content, (
        "schedule_editor.js must create a warning badge when gather mode is selected without gather tasks"
    )
    assert 'Chỉ khả dụng khi kịch bản có tác vụ thu gom' in sched_editor_content, (
        "schedule_editor.js must display standardized explanation subtext when gather task is absent"
    )

    # 3. app.js validation checks
    assert 'validateScriptSchedule' in app_js_content, "app.js must define validateScriptSchedule"
    assert 'Theo đoàn quân thu gom' in app_js_content, "Validation message must cite Theo đoàn quân thu gom"
    assert 'this.validateScriptSchedule' in app_js_content, "saveCurrentScript must invoke validateScriptSchedule"
    assert 'updateGatherModeAvailability' in app_js_content, "app.js must define updateGatherModeAvailability"


# ==============================================================================
# BUG-02: APPLY SCRIPT MODAL POPULATION, HIERARCHY SELECTION & EXECUTION
# ==============================================================================
def test_bug02_apply_script_modal_dynamic_population_and_bridge_execution(
    index_html_content: str, app_js_content: str
):
    """
    Assert full BUG-02 technical requirements:
    1. Dynamic target population & script ID binding: openApplyScriptModal(scriptId), #apply-script-title binding.
    2. Hierarchy rendering: profile cards with PHONE/LDPLAYER badges, online/offline status, accounts sub-list.
    3. Inheritance vs Account-only selection: toggleApplyProfileTarget and toggleApplyAccountTarget.
    4. Real-time filtering: filterApplyHierarchy, filterApplyKind, selectAllApplyTargets.
    5. Execution: executeApplyScript with validation and bridge dispatch.
    """
    soup = BeautifulSoup(index_html_content, 'html.parser')

    # 1. index.html DOM structure check
    modal = soup.find('div', {'id': 'modal-apply-script'})
    assert modal is not None, "#modal-apply-script must exist in index.html"

    title_el = modal.find(id='apply-script-title')
    assert title_el is not None, "#apply-script-title must exist inside #modal-apply-script"

    targets_list = modal.find(id='apply-targets-list')
    assert targets_list is not None, "#apply-targets-list container must exist inside #modal-apply-script"

    exec_btn = modal.find('button', {'id': 'btn-execute-apply-script'})
    assert exec_btn is not None, "#btn-execute-apply-script button must exist inside modal footer"
    assert 'executeApplyScript()' in exec_btn.get('onclick', ''), (
        "#btn-execute-apply-script must execute executeApplyScript()"
    )

    # 2. app.js implementation checks
    assert 'openApplyScriptModal' in app_js_content, "app.js must define openApplyScriptModal"
    assert 'renderApplyTargetsList' in app_js_content, "app.js must define renderApplyTargetsList"
    assert 'apply-profile-card' in app_js_content, "app.js must render .apply-profile-card"
    assert 'apply-account-row' in app_js_content, "app.js must render .apply-account-row"
    assert 'toggleApplyProfileTarget' in app_js_content, "app.js must define toggleApplyProfileTarget"
    assert 'toggleApplyAccountTarget' in app_js_content, "app.js must define toggleApplyAccountTarget"
    assert 'filterApplyHierarchy' in app_js_content, "app.js must define filterApplyHierarchy"
    assert 'filterApplyKind' in app_js_content, "app.js must define filterApplyKind"
    assert 'selectAllApplyTargets' in app_js_content, "app.js must define selectAllApplyTargets"
    assert 'executeApplyScript' in app_js_content, "app.js must define executeApplyScript"

    # Bridge method wiring checks
    assert 'assignProfileDefaultScript' in app_js_content or 'assignProfileScript' in app_js_content, (
        "executeApplyScript must invoke profile assignment bridge"
    )
    assert 'assignAccountScript' in app_js_content, (
        "executeApplyScript must invoke account assignment bridge"
    )

    # Global window exposure checks
    for fn in [
        'openApplyScriptModal',
        'filterApplyHierarchy',
        'filterApplyKind',
        'selectAllApplyTargets',
        'executeApplyScript',
    ]:
        assert f'window.{fn}' in app_js_content, f"window.{fn} must be exposed globally in app.js"



