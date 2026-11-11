"""Gate 1: orphan overrides cannot resurrect a profile assignment (offline)."""
import json

import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.mark.parametrize("bridge_type", [ProfileBridge, ScriptBridge])
def test_unassign_reload_and_restart_preserves_other_profile(tmp_path, bridge_type):
    path = str(tmp_path / "gate1.enc")
    storage = EncryptedLocalStorage(storage_path=path, machine_id="gate1")
    ps, ss = ProfileService(storage), ScriptService(storage)
    p1 = ps.create_profile("Profile 01", "PHONE", "offline-01")
    p2 = ps.create_profile("Profile 02", "PHONE", "offline-02")
    a = ps.add_farm_account(p1.id, "A", "a", "fake")
    b = ps.add_farm_account(p2.id, "B", "b", "fake")
    script = ss.create_script("Shared")
    for profile, account in [(p1, a), (p2, b)]:
        ss.set_profile_script_toggle(profile.id, script.id, True)
        ss.set_account_script_toggle(account.id, script.id, True)
    bridge = bridge_type(ps, ss) if bridge_type is ProfileBridge else bridge_type(ss)
    assert len(json.loads(bridge.getAccountEffectiveScripts(p1.id, a.id))["scripts"]) == 1
    assert ps.delete_profile_override(p1.id, script.id)
    assert json.loads(bridge.getAccountEffectiveScripts(p1.id, a.id))["scripts"] == []
    # Legacy orphan deliberately remains on disk: filtering must survive a new storage instance.
    storage = EncryptedLocalStorage(storage_path=path, machine_id="gate1")
    ps, ss = ProfileService(storage), ScriptService(storage)
    bridge = bridge_type(ps, ss) if bridge_type is ProfileBridge else bridge_type(ss)
    assert json.loads(bridge.getAccountEffectiveScripts(p1.id, a.id))["scripts"] == []
    assert storage.get_script(script.id)
    assert storage.get_override(b.id, script.id)
    assert len(json.loads(bridge.getAccountEffectiveScripts(p2.id, b.id))["scripts"]) == 1
    assert not json.loads(bridge.getAccountEffectiveScripts(p1.id, b.id))["success"]
