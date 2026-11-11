import json
import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge

@pytest.fixture
def bridge_setup(tmp_path):
    storage_file = tmp_path / "test_storage.enc"
    storage = EncryptedLocalStorage(storage_path=str(storage_file))
    registry = TaskRegistry()
    profile_service = ProfileService(storage=storage)
    script_service = ScriptService(storage=storage, registry=registry)
    bridge = ProfileBridge(profile_service, script_service=script_service)

    p = profile_service.create_profile(name="Test Profile", device_type="LDPLAYER", device_id="emulator-5554")
    s = script_service.create_script(
        name="Daily Routine",
        schedule_mode="USER",
        schedule_config={"ui_mode": "INTERVAL", "interval": 60, "jitter": 5}
    )
    # Assign script to profile
    script_service.set_profile_script_toggle(p.id, s.id, True)

    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "bridge": bridge,
        "profile": p,
        "script": s
    }

def test_profile_auto_schedule_toggle_lifecycle_and_persistence(bridge_setup):
    bridge = bridge_setup["bridge"]
    p = bridge_setup["profile"]
    s = bridge_setup["script"]

    # 1. Initial State: should be ON (True)
    res_prof_str = bridge.getProfile(p.id)
    res_prof = json.loads(res_prof_str)
    scr = next(it for it in res_prof["profile_scripts"] if it["script_id"] == s.id)
    assert scr["auto_schedule_enabled"] is True

    # 2. Toggle ON -> OFF
    res_toggle_off_str = bridge.setProfileAutoScheduleToggle(p.id, s.id, False)
    res_toggle_off = json.loads(res_toggle_off_str)
    assert res_toggle_off["success"] is True
    assert res_toggle_off["auto_schedule_enabled"] is False

    # Verify via getProfile
    res_prof_str2 = bridge.getProfile(p.id)
    res_prof2 = json.loads(res_prof_str2)
    scr2 = next(it for it in res_prof2["profile_scripts"] if it["script_id"] == s.id)
    assert scr2["auto_schedule_enabled"] is False

    # 3. Simulate "Luu c?u hình Profile" (saveProfileScheduleOverride)
    # Setting schedule override must NOT overwrite or wipe auto_schedule_enabled = False
    res_override_str = bridge.setProfileScheduleOverride(
        p.id, s.id, "INTERVAL", json.dumps({"interval": 90, "jitter": 10})
    )
    res_override = json.loads(res_override_str)
    assert res_override["success"] is True

    # Check persistence: still False
    res_prof_str3 = bridge.getProfile(p.id)
    res_prof3 = json.loads(res_prof_str3)
    scr3 = next(it for it in res_prof3["profile_scripts"] if it["script_id"] == s.id)
    assert scr3["auto_schedule_enabled"] is False
    assert scr3["schedule_config"]["interval"] == 90

    # 4. Toggle OFF -> ON
    res_toggle_on_str = bridge.setProfileAutoScheduleToggle(p.id, s.id, True)
    res_toggle_on = json.loads(res_toggle_on_str)
    assert res_toggle_on["success"] is True
    assert res_toggle_on["auto_schedule_enabled"] is True

    # Verify via getProfile
    res_prof_str4 = bridge.getProfile(p.id)
    res_prof4 = json.loads(res_prof_str4)
    scr4 = next(it for it in res_prof4["profile_scripts"] if it["script_id"] == s.id)
    assert scr4["auto_schedule_enabled"] is True

    # 5. Save schedule override again: must remain True
    bridge.setProfileScheduleOverride(
        p.id, s.id, "INTERVAL", json.dumps({"interval": 120, "jitter": 5})
    )
    res_prof_str5 = bridge.getProfile(p.id)
    res_prof5 = json.loads(res_prof_str5)
    scr5 = next(it for it in res_prof5["profile_scripts"] if it["script_id"] == s.id)
    assert scr5["auto_schedule_enabled"] is True
    assert scr5["schedule_config"]["interval"] == 120

def test_html_css_toggle_bindings():
    with open("aoz_desktop/web/styles/app.css", "r", encoding="utf-8") as f:
        css = f.read()

    # Reused standard toggle: no custom override hacks for auto-sched
    assert "#prof-modal-auto-sched-toggle" not in css
    assert ".auto-sched-switch" not in css
    assert ".switch input:checked + .slider" in css
    assert "translateX(16px)" in css

    with open("aoz_desktop/web/index.html", "r", encoding="utf-8") as f:
        html = f.read()

    assert 'id="prof-modal-auto-sched-toggle"' in html
    assert 'AOZApp.onProfModalAutoScheduleChange(this.checked)' in html
    assert 'AOZApp.toggleProfModalAutoSchedule' not in html
    assert 'auto-sched-switch' not in html

    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()

    assert "onProfModalAutoScheduleChange: function" in js
    assert "toggleProfModalAutoSchedule:" not in js
