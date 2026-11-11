import sys
import os
import json
import pytest

sys.path.insert(0, os.path.abspath("."))
sys.stdout.reconfigure(encoding="utf-8")

from aoz_desktop.shell.webview import QWebEngineView, QUrl
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QEventLoop

def test_qwebengine_toggle_real_ui():
    app = QApplication.instance() or QApplication(sys.argv)
    view = QWebEngineView()
    html_path = os.path.abspath("aoz_desktop/web/index.html")

    loop = QEventLoop()
    view.loadFinished.connect(lambda ok: loop.quit())
    view.load(QUrl.fromLocalFile(html_path))
    loop.exec()

    def run_js(js):
        _loop = QEventLoop()
        res = None
        def _cb(r):
            nonlocal res
            res = r
            _loop.quit()
        view.page().runJavaScript(js, _cb)
        _loop.exec()
        return res

    setup_script = """
    (() => {
        window.bridgeLog = [];
        window.mockState = {
            isScriptEnabled: true,
            isAutoSchedEnabled: true
        };

        window.AOZApp.bridges = {
            profile_bridge: {
                getProfile: function(profId, cb) {
                    cb(JSON.stringify({
                        id: 'prof-1',
                        name: 'Test Profile',
                        profile_scripts: [{
                            script_id: 'scr-1',
                            name: 'Auto Farm',
                            enabled: window.mockState.isScriptEnabled,
                            auto_schedule_enabled: window.mockState.isAutoSchedEnabled,
                            schedule_mode: 'INTERVAL',
                            schedule_config: { interval: 60, jitter: 5 },
                            task_count: 3
                        }]
                    }));
                },
                setProfileAutoScheduleToggle: function(profId, scriptId, enabled, cb) {
                    window.mockState.isAutoSchedEnabled = enabled;
                    window.bridgeLog.push({ type: 'auto_schedule', enabled });
                    if (cb) cb(JSON.stringify({ success: true, auto_schedule_enabled: enabled }));
                },
                setProfileScriptToggle: function(profId, scriptId, enabled, cb) {
                    window.mockState.isScriptEnabled = enabled;
                    window.bridgeLog.push({ type: 'profile_script', enabled });
                    if (cb) cb(JSON.stringify({ success: true, enabled }));
                }
            }
        };

        window.AOZApp.selectedProfileId = 'prof-1';
        window.AOZApp.profiles = [{ id: 'prof-1', name: 'Test Profile' }];

        switchTab('profiles');

        // Render reference toggle
        window.AOZApp.renderProfileDefaultScripts([{
            script_id: 'scr-1',
            name: 'Auto Farm',
            enabled: window.mockState.isScriptEnabled,
            auto_schedule_enabled: window.mockState.isAutoSchedEnabled,
            schedule_mode: 'INTERVAL',
            schedule_config: { interval: 60, jitter: 5 },
            task_count: 3
        }]);

        // Open schedule modal
        window.AOZApp.openProfileScheduleModal('scr-1');

        return {
            modalOpen: document.getElementById('modal-profile-schedule').classList.contains('open')
        };
    })()
    """

    init_res = run_js(setup_script)
    assert init_res["modalOpen"] is True, "Modal must be open"

    get_state_js = """
    (() => {
        const autoInput = document.getElementById('prof-modal-auto-sched-toggle');
        const autoLabel = autoInput.closest('label');
        const autoSlider = autoLabel.querySelector('.slider');
        const autoBadge = document.getElementById('prof-modal-auto-sched-badge');

        const refInput = document.querySelector('#profile-default-scripts-list .switch input');
        const refLabel = refInput ? refInput.closest('label') : null;
        const refSlider = refLabel ? refLabel.querySelector('.slider') : null;

        return {
            auto: {
                checked: autoInput.checked,
                matchesChecked: autoSlider.matches('.switch input:checked + .slider'),
                labelClass: autoLabel.className,
                hasAutoSchedSwitchClass: autoLabel.classList.contains('auto-sched-switch'),
                sliderHasOnclick: autoSlider.hasAttribute('onclick'),
                badgeText: autoBadge ? autoBadge.innerText : null,
                badgeClass: autoBadge ? autoBadge.className : null
            },
            ref: {
                checked: refInput ? refInput.checked : null,
                matchesChecked: refSlider ? refSlider.matches('.switch input:checked + .slider') : null,
                labelClass: refLabel ? refLabel.className : null,
                hasAutoSchedSwitchClass: refLabel ? refLabel.classList.contains('auto-sched-switch') : false,
                sliderHasOnclick: refSlider ? refSlider.hasAttribute('onclick') : false
            }
        };
    })()
    """

    # --- 1. INITIAL STATE: ON ---
    state_on = run_js(get_state_js)
    print("\n--- PHASE 1: INITIAL STATE (ON) ---", flush=True)
    print("Auto:", state_on["auto"], flush=True)
    print("Ref: ", state_on["ref"], flush=True)

    assert state_on["auto"]["checked"] is True, "Auto schedule checkbox must be checked"
    assert state_on["auto"]["badgeText"] == "BẬT", "Badge must be BẬT"
    assert "badge-success" in state_on["auto"]["badgeClass"]
    assert state_on["auto"]["labelClass"] == "switch", "Must use standard .switch class"
    assert state_on["auto"]["hasAutoSchedSwitchClass"] is False, "Must not have custom auto-sched-switch class"
    assert state_on["auto"]["sliderHasOnclick"] is False, "Slider must NOT have inline onclick handler"
    assert state_on["auto"]["matchesChecked"] is True, "Must match .switch input:checked + .slider (knob on right, green)"

    # Structure comparison with working toggle:
    assert state_on["auto"]["labelClass"] == state_on["ref"]["labelClass"], "DOM class must match working toggle"
    assert state_on["auto"]["sliderHasOnclick"] == state_on["ref"]["sliderHasOnclick"], "DOM structure must match working toggle"
    assert state_on["auto"]["matchesChecked"] == state_on["ref"]["matchesChecked"], "Selector matching must match working toggle"

    # --- 2. CLICK OFF ---
    click_off_js = """
    (() => {
        document.getElementById('prof-modal-auto-sched-toggle').closest('label').click();
        const refLabel = document.querySelector('#profile-default-scripts-list .switch');
        if (refLabel) refLabel.click();
    })()
    """
    run_js(click_off_js)

    state_off = run_js(get_state_js)
    print("\n--- PHASE 2: CLICK TO OFF ---", flush=True)
    print("Auto:", state_off["auto"], flush=True)
    print("Ref: ", state_off["ref"], flush=True)

    assert state_off["auto"]["checked"] is False, "Auto schedule checkbox must be unchecked"
    assert state_off["auto"]["badgeText"] == "TẮT", "Badge must be TẮT"
    assert "badge-neutral" in state_off["auto"]["badgeClass"]
    assert state_off["auto"]["matchesChecked"] is False, "Must NOT match input:checked (knob on left, dark neutral)"

    # Structure & behavior comparison with working toggle:
    assert state_off["auto"]["checked"] == state_off["ref"]["checked"], "Checked state must match working toggle"
    assert state_off["auto"]["matchesChecked"] == state_off["ref"]["matchesChecked"], "Selector matching must match working toggle"

    # Check persistence:
    bridge_log = run_js("window.bridgeLog")
    auto_calls = [c for c in bridge_log if c.get("type") == "auto_schedule"]
    assert len(auto_calls) >= 1
    assert auto_calls[-1]["enabled"] is False, "Must persist auto_schedule_enabled = False"

    # --- 3. CLICK ON AGAIN ---
    click_on_js = """
    (() => {
        document.getElementById('prof-modal-auto-sched-toggle').closest('label').click();
        const refLabel = document.querySelector('#profile-default-scripts-list .switch');
        if (refLabel) refLabel.click();
    })()
    """
    run_js(click_on_js)

    state_on2 = run_js(get_state_js)
    print("\n--- PHASE 3: CLICK TO ON AGAIN ---", flush=True)
    print("Auto:", state_on2["auto"], flush=True)
    print("Ref: ", state_on2["ref"], flush=True)

    assert state_on2["auto"]["checked"] is True, "Auto schedule checkbox must be checked again"
    assert state_on2["auto"]["badgeText"] == "BẬT", "Badge must be BẬT"
    assert "badge-success" in state_on2["auto"]["badgeClass"]
    assert state_on2["auto"]["matchesChecked"] is True, "Must match input:checked again (knob on right, green)"

    # Structure & behavior comparison with working toggle:
    assert state_on2["auto"]["checked"] == state_on2["ref"]["checked"], "Checked state must match working toggle"
    assert state_on2["auto"]["matchesChecked"] == state_on2["ref"]["matchesChecked"], "Selector matching must match working toggle"

    bridge_log2 = run_js("window.bridgeLog")
    auto_calls2 = [c for c in bridge_log2 if c.get("type") == "auto_schedule"]
    assert len(auto_calls2) >= 2
    assert auto_calls2[-1]["enabled"] is True, "Must persist auto_schedule_enabled = True"

    print("\n[SUCCESS] REAL QWEBENGINE UI COMPARISON TESTS PASSED 100%!", flush=True)

if __name__ == "__main__":
    test_qwebengine_toggle_real_ui()
