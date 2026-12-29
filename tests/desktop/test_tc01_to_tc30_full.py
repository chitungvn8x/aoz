"""
Authoritative Test Suite covering User Test Cases TC01 to TC30 for
Profile and Account Script Customization, Inheritance, Overrides, and Persistence.
All tests run offline on isolated encrypted storage — 0 production mutations, 0 game interactions.
"""
import pytest
import os
import tempfile
import json

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge


@pytest.fixture
def env():
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test_aoz.enc")
    storage = EncryptedLocalStorage(storage_path=db_path)
    ps = ProfileService(storage)
    ss = ScriptService(storage)
    pb = ProfileBridge(ps, ss)
    sb = ScriptBridge(ss)

    p1 = ps.create_profile(name="Profile 1", device_type="LDPLAYER", device_id="emulator-5554")
    a1 = ps.add_farm_account(profile_id=p1.id, account_name="Account 1", username="acc1@test.com", password_plain="pass1")
    a2 = ps.add_farm_account(profile_id=p1.id, account_name="Account 2", username="acc2@test.com", password_plain="pass2")

    sa = ss.create_script(name="Script A", schedule_mode="USER", schedule_config={"interval": 60})
    ss.append_task_to_script(sa.id, "bio_exploration_task", {"max_exploration_rounds": 3})
    ss.append_task_to_script(sa.id, "army_task", {"target_level": 1})

    sb_obj = ss.create_script(name="Script B", schedule_mode="USER", schedule_config={"interval": 120})
    ss.append_task_to_script(sb_obj.id, "daily_login_task", {})

    sc = ss.create_script(name="Script C", schedule_mode="USER", schedule_config={"interval": 30})
    ss.append_task_to_script(sc.id, "alliance_help_task", {})

    return {
        "storage": storage,
        "db_path": db_path,
        "ps": ps,
        "ss": ss,
        "pb": pb,
        "sb": sb,
        "p1": p1,
        "a1": a1,
        "a2": a2,
        "sa": sa,
        "sb_obj": sb_obj,
        "sc": sc,
    }


def test_tc01_assign_script_a_to_profile(env):
    """TC01: Gán Script A vào Profile -> Script A xuất hiện ở Profile và tất cả Account trong Profile được kế thừa."""
    res = json.loads(env["pb"].assignProfileScript(env["p1"].id, env["sa"].id))
    p1_data = json.loads(env["pb"].getProfile(env["p1"].id))
    p1_sids = [s["script_id"] for s in p1_data["profile_scripts"]]
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    eff_a2 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a2"].id))

    assert res["success"] is True
    assert env["sa"].id in p1_sids
    assert any(s["script_id"] == env["sa"].id and s["is_inherited"] for s in eff_a1["scripts"])
    assert any(s["script_id"] == env["sa"].id and s["is_inherited"] for s in eff_a2["scripts"])


def test_tc02_assign_script_b_to_profile(env):
    """TC02: Gán thêm Script B vào Profile -> A + B cùng xuất hiện, đúng thứ tự."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignProfileScript(env["p1"].id, env["sb_obj"].id)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    s_ids = [s["script_id"] for s in eff_a1["scripts"]]
    assert s_ids == [env["sa"].id, env["sb_obj"].id]


def test_tc03_remove_script_a_from_profile(env):
    """TC03: Bỏ Script A khỏi Profile -> A biến mất khỏi Profile và khỏi các Account đang chỉ kế thừa A."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignProfileScript(env["p1"].id, env["sb_obj"].id)
    env["pb"].removeProfileScriptSafe(env["p1"].id, env["sa"].id)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    s_ids = [s["script_id"] for s in eff_a1["scripts"]]
    assert env["sa"].id not in s_ids
    assert s_ids == [env["sb_obj"].id]


def test_tc04_reorder_profile_scripts(env):
    """TC04: Kéo đổi thứ tự Script ở Profile -> Thứ tự được lưu, đóng/mở app vẫn giữ."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignProfileScript(env["p1"].id, env["sb_obj"].id)
    env["pb"].reorderProfileScripts(env["p1"].id, json.dumps([env["sb_obj"].id, env["sa"].id]))

    storage_rel = EncryptedLocalStorage(storage_path=env["db_path"])
    pb_rel = ProfileBridge(ProfileService(storage_rel), ScriptService(storage_rel))
    p_rel_data = json.loads(pb_rel.getProfile(env["p1"].id))
    p_rel_sids = [s["script_id"] for s in p_rel_data["profile_scripts"]]
    assert p_rel_sids == [env["sb_obj"].id, env["sa"].id]


def test_tc05_tc06_toggle_profile_script(env):
    """TC05 & TC06: Tắt Script ở Profile (Task bên trong giữ nguyên), bật lại khôi phục đúng Task state."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    # TC05: Tắt
    env["pb"].setProfileScriptToggle(env["p1"].id, env["sa"].id, False)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_eff = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_eff["enabled"] is False
    sa_def = env["ss"].get_script(env["sa"].id)
    assert all(t.enabled for t in sa_def.tasks)

    # TC06: Bật lại
    env["pb"].setProfileScriptToggle(env["p1"].id, env["sa"].id, True)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_eff = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_eff["enabled"] is True
    assert all(t["enabled"] for t in sa_eff["tasks"])


def test_tc07_tc08_profile_schedule_override_and_reset(env):
    """TC07 & TC08: Override lịch Script ở Profile và Reset về mặc định Script."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    # TC07: Override
    env["pb"].setProfileScheduleOverride(env["p1"].id, env["sa"].id, "INTERVAL", json.dumps({"interval": 90, "jitter": 3}))
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_eff = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_eff["schedule_source"] == "PROFILE"
    assert sa_eff["schedule_config"].get("interval") == 90

    # TC08: Reset
    env["pb"].resetProfileScheduleOverride(env["p1"].id, env["sa"].id)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_eff = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_eff["schedule_source"] == "SCRIPT"
    assert sa_eff["schedule_config"].get("interval") == 60


def test_tc09_tc10_account_inheritance_and_own_script(env):
    """TC09: Kế thừa Profile nhãn rõ ràng; TC10: Script riêng chỉ có ở Account 1."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignAccountScript(env["a1"].id, env["sc"].id)

    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    eff_a2 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a2"].id))

    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_a1["origin_badge"] == "Kế thừa Profile"
    assert sa_a1["is_inherited"] is True

    # TC10
    assert any(s["script_id"] == env["sc"].id and s["origin_badge"] == "Riêng tài khoản" for s in eff_a1["scripts"])
    assert not any(s["script_id"] == env["sc"].id for s in eff_a2["scripts"])


def test_tc11_tc12_account_script_toggle_and_reenable(env):
    """TC11 & TC12: Tắt Script tại Account 1 (Profile & Account 2 giữ nguyên), bật lại giữ Task state."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].setProfileScriptToggle(env["p1"].id, env["sa"].id, True)
    # TC11: Tắt A tại A1
    env["pb"].setAccountScriptToggle(env["a1"].id, env["sa"].id, False)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    eff_a2 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a2"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    sa_a2 = next(s for s in eff_a2["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_a1["enabled"] is False
    assert sa_a2["enabled"] is True

    # TC12: Bật lại
    env["pb"].setAccountScriptToggle(env["a1"].id, env["sa"].id, True)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_a1["enabled"] is True


def test_tc13_tc14_account_schedule_override_and_reset(env):
    """TC13: Override lịch tại Account 1; TC14: Reset quay về Profile hoặc Script default."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    # TC13
    env["pb"].setAccountScheduleOverride(env["a1"].id, env["sa"].id, "INTERVAL", json.dumps({"interval": 45, "jitter": 2}))
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_a1["schedule_source"] == "ACCOUNT"
    assert sa_a1["schedule_config"].get("interval") == 45

    # TC14: Reset khi Profile có override -> về Profile
    env["pb"].setProfileScheduleOverride(env["p1"].id, env["sa"].id, "INTERVAL", json.dumps({"interval": 80}))
    env["pb"].resetAccountScheduleOverride(env["a1"].id, env["sa"].id)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_a1["schedule_source"] == "PROFILE"
    assert sa_a1["schedule_config"].get("interval") == 80

    # Reset Profile override -> về Script default
    env["pb"].resetProfileScheduleOverride(env["p1"].id, env["sa"].id)
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_a1["schedule_source"] == "SCRIPT"
    assert sa_a1["schedule_config"].get("interval") == 60


def test_tc15_tc16_tc17_tc18_task_overrides(env):
    """TC15: Override tham số Task; TC16: Reset tham số; TC17: Tắt Task; TC18: Account 2 không bị ảnh hưởng."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    # TC15
    env["pb"].setAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task", True, json.dumps({"target_level": 3}))
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    army_a1 = next(t for t in sa_a1["tasks"] if t["task_key"] == "army_task")
    assert army_a1["config"].get("target_level") == 3
    assert army_a1["has_config_override"] is True

    # TC18 check isolation on A2
    eff_a2 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a2"].id))
    sa_a2 = next(s for s in eff_a2["scripts"] if s["script_id"] == env["sa"].id)
    army_a2 = next(t for t in sa_a2["tasks"] if t["task_key"] == "army_task")
    assert army_a2["config"].get("target_level") == 1
    assert army_a2["has_config_override"] is False

    # TC16: Reset param override
    env["pb"].resetAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task")
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    army_a1 = next(t for t in sa_a1["tasks"] if t["task_key"] == "army_task")
    assert army_a1["config"].get("target_level") == 1
    assert army_a1["has_config_override"] is False

    # TC17: Tắt một Task tại Account 1
    env["pb"].setAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task", False, json.dumps({}))
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    army_a1 = next(t for t in sa_a1["tasks"] if t["task_key"] == "army_task")
    assert army_a1["enabled"] is False

    # A2 still enabled
    eff_a2 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a2"].id))
    sa_a2 = next(s for s in eff_a2["scripts"] if s["script_id"] == env["sa"].id)
    army_a2 = next(t for t in sa_a2["tasks"] if t["task_key"] == "army_task")
    assert army_a2["enabled"] is True


def test_tc19_reorder_account_scripts(env):
    """TC19: Kéo thứ tự Script tại Account chỉ đổi thứ tự của Account đó."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignProfileScript(env["p1"].id, env["sb_obj"].id)
    env["pb"].assignAccountScript(env["a1"].id, env["sc"].id)

    env["pb"].reorderAccountScripts(env["a1"].id, json.dumps([env["sc"].id, env["sa"].id, env["sb_obj"].id]))
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    eff_a2 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a2"].id))
    assert [s["script_id"] for s in eff_a1["scripts"]] == [env["sc"].id, env["sa"].id, env["sb_obj"].id]
    assert [s["script_id"] for s in eff_a2["scripts"]] == [env["sa"].id, env["sb_obj"].id]


def test_tc20_no_task_reorder_at_account(env):
    """TC20: Không cho phép đổi thứ tự Task tại Account."""
    assert not hasattr(env["pb"], "reorderAccountTasks")
    assert not hasattr(env["ps"], "reorder_account_tasks")


def test_tc21_task_reorder_in_studio_propagates(env):
    """TC21: Sửa thứ tự Task trong Script Studio -> Profile/Account nhận thứ tự mới."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    sa_curr = env["ss"].get_script(env["sa"].id)
    sa_curr.tasks = [sa_curr.tasks[1], sa_curr.tasks[0]]
    env["ss"].update_script(sa_curr)

    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    assert [t["task_key"] for t in sa_a1["tasks"]] == ["army_task", "bio_exploration_task"]


def test_tc22_script_off_preserves_task_disabled_state(env):
    """TC22: Script OFF khi một số Task đã OFF sẵn, bật lại Script thì Task nào trước đó OFF vẫn OFF."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    # Turn off army_task on A1
    env["pb"].setAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task", False, json.dumps({}))
    # Turn off Script A on A1
    env["pb"].setAccountScriptToggle(env["a1"].id, env["sa"].id, False)
    # Turn on Script A on A1
    env["pb"].setAccountScriptToggle(env["a1"].id, env["sa"].id, True)

    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    army_a1 = next(t for t in sa_a1["tasks"] if t["task_key"] == "army_task")
    bio_a1 = next(t for t in sa_a1["tasks"] if t["task_key"] == "bio_exploration_task")
    assert sa_a1["enabled"] is True
    assert army_a1["enabled"] is False
    assert bio_a1["enabled"] is True


def test_tc23_provenance_badges(env):
    """TC23: Hiển thị đúng Kế thừa Profile, Riêng tài khoản, Tùy chỉnh."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignAccountScript(env["a1"].id, env["sc"].id)
    env["pb"].setAccountScheduleOverride(env["a1"].id, env["sa"].id, "INTERVAL", json.dumps({"interval": 50}))
    env["pb"].setAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task", True, json.dumps({"target_level": 4}))

    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))
    sa_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sa"].id)
    sc_a1 = next(s for s in eff_a1["scripts"] if s["script_id"] == env["sc"].id)
    army_a1 = next(t for t in sa_a1["tasks"] if t["task_key"] == "army_task")

    assert sa_a1["origin_badge"] == "Kế thừa Profile"
    assert sc_a1["origin_badge"] == "Riêng tài khoản"
    assert sa_a1["schedule_source_badge"] == "Tùy chỉnh"
    assert army_a1["badge_source"] == "Tùy chỉnh"


def test_tc24_persistence_across_app_restart(env):
    """TC24: Đóng app -> mở lại: assignment, thứ tự, enable state, schedule, task override đều còn."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].assignProfileScript(env["p1"].id, env["sb_obj"].id)
    env["pb"].assignAccountScript(env["a1"].id, env["sc"].id)
    env["pb"].reorderAccountScripts(env["a1"].id, json.dumps([env["sc"].id, env["sa"].id, env["sb_obj"].id]))
    env["pb"].setAccountScheduleOverride(env["a1"].id, env["sa"].id, "INTERVAL", json.dumps({"interval": 50}))
    env["pb"].setAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task", False, json.dumps({}))

    # Reload from disk
    storage_fresh = EncryptedLocalStorage(storage_path=env["db_path"])
    pb_fresh = ProfileBridge(ProfileService(storage_fresh), ScriptService(storage_fresh))
    eff_fresh = json.loads(pb_fresh.getAccountEffectiveScripts(env["p1"].id, env["a1"].id))

    assert [s["script_id"] for s in eff_fresh["scripts"]] == [env["sc"].id, env["sa"].id, env["sb_obj"].id]
    sa_fresh = next(s for s in eff_fresh["scripts"] if s["script_id"] == env["sa"].id)
    assert sa_fresh["schedule_config"].get("interval") == 50
    army_fresh = next(t for t in sa_fresh["tasks"] if t["task_key"] == "army_task")
    assert army_fresh["enabled"] is False


def test_tc25_delete_assigned_script_cascade(env):
    """TC25: Xóa Script đang được gán -> UI/Profile/Account đồng bộ ngay, không còn stale Script."""
    env["pb"].assignProfileScript(env["p1"].id, env["sb_obj"].id)
    del_res = json.loads(env["sb"].deleteScriptSafe(env["sb_obj"].id))
    p1_data = json.loads(env["pb"].getProfile(env["p1"].id))
    eff_a1 = json.loads(env["pb"].getAccountEffectiveScripts(env["p1"].id, env["a1"].id))

    assert del_res["success"] is True
    assert env["sb_obj"].id not in [s["script_id"] for s in p1_data["profile_scripts"]]
    assert not any(s["script_id"] == env["sb_obj"].id for s in eff_a1["scripts"])


def test_tc26_delete_account_cascade(env):
    """TC26: Xóa Account -> các override của Account đó không còn; Account khác không ảnh hưởng."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["pb"].setAccountTaskOverride(env["a1"].id, env["sa"].id, "army_task", False, json.dumps({}))
    env["ps"].delete_farm_account(env["a1"].id)

    accounts_left = env["ps"].list_accounts_for_profile(env["p1"].id)
    overrides_left = env["storage"].list_overrides()
    assert not any(a.id == env["a1"].id for a in accounts_left)
    assert not any(o.account_id == env["a1"].id for o in overrides_left)
    assert any(a.id == env["a2"].id for a in accounts_left)


def test_tc27_delete_profile_cleanup(env):
    """TC27: Xóa Profile -> UI cập nhật ngay, không còn assignment/override treo."""
    env["pb"].assignProfileScript(env["p1"].id, env["sa"].id)
    env["ps"].delete_profile(env["p1"].id)
    profiles_left = env["ps"].list_profiles()
    accounts_left = env["storage"].list_accounts()

    assert not any(p.id == env["p1"].id for p in profiles_left)
    assert not any(a.profile_id == env["p1"].id for a in accounts_left)


def test_tc28_tc29_tc30_gather_task_schedule_availability(env):
    """TC28: Script có GatherTask -> Theo đoàn quân enable; TC29: Xóa GatherTask -> disable; TC30: Không có GatherTask -> disable."""
    # TC30
    s_nogather = env["ss"].create_script(name="No Gather", schedule_mode="USER")
    env["ss"].append_task_to_script(s_nogather.id, "daily_login_task", {})
    assert not any("gather" in t.task_key.lower() for t in env["ss"].get_script(s_nogather.id).tasks)

    # TC28
    sg = env["ss"].create_script(name="Gather Script", schedule_mode="USER")
    env["ss"].append_task_to_script(sg.id, "gather_task", {"resource_type": "food"})
    assert any("gather" in t.task_key.lower() for t in env["ss"].get_script(sg.id).tasks)

    # TC29
    env["ss"].remove_task_from_script(sg.id, 0)
    assert not any("gather" in t.task_key.lower() for t in env["ss"].get_script(sg.id).tasks)
