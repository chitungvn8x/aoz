"""The revival plan leaves the already seeded starter script 3 once, and nothing else in it changes."""
from aoz_desktop.core.models import ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.default_scripts import (
    CONTINUOUS_SCRIPT_ID, MIGRATED_SETTING_KEY, NEW_ACCOUNT_SCRIPT_ID, seed_default_scripts,
)
from aoz_desktop.services.script_service import ScriptService

REVIVAL = "revival_plan_task"


def service(tmp_path):
    return ScriptService(EncryptedLocalStorage(storage_path=tmp_path / "s.enc", machine_id="test"))


def keys(scripts, sid=NEW_ACCOUNT_SCRIPT_ID):
    return [t.task_key for t in scripts.get_script(sid).tasks]


def farm_storage(tmp_path):
    """As the farm has it: seeded with the revival plan in place, then edited by the user."""
    scripts = service(tmp_path)
    seed_default_scripts(scripts)
    script = scripts.get_script(NEW_ACCOUNT_SCRIPT_ID)
    script.name = "Của tôi"
    script.schedule_config = {**script.schedule_config, "fallback_minutes": 33}
    script.tasks.insert(1, ScriptTaskItem(task_key=REVIVAL, config={}))
    script.tasks.append(ScriptTaskItem(task_key="alliance_help_task", config={"x": 1}))
    scripts.storage.save_script(script)
    other = scripts.get_script(CONTINUOUS_SCRIPT_ID)
    other.tasks.append(ScriptTaskItem(task_key=REVIVAL, config={}))
    scripts.storage.save_script(other)
    scripts.storage.save_raw_setting(MIGRATED_SETTING_KEY, None)
    return service(tmp_path)


def test_removed_once_and_other_edits_kept(tmp_path):
    scripts = farm_storage(tmp_path)
    before = keys(scripts)
    assert REVIVAL in before
    assert seed_default_scripts(scripts) is False
    scripts = service(tmp_path)                                   # after a restart
    script = scripts.get_script(NEW_ACCOUNT_SCRIPT_ID)
    assert keys(scripts) == [k for k in before if k != REVIVAL]
    assert script.name == "Của tôi" and script.schedule_config["fallback_minutes"] == 33
    assert script.tasks[-1].config == {"x": 1} and script.schedule_mode == "GATHER"
    assert REVIVAL in keys(scripts, CONTINUOUS_SCRIPT_ID)         # another script is the user's business


def test_task_added_back_by_the_user_stays(tmp_path):
    scripts = farm_storage(tmp_path)
    seed_default_scripts(scripts)
    scripts.append_task_to_script(NEW_ACCOUNT_SCRIPT_ID, REVIVAL)
    scripts = service(tmp_path)
    seed_default_scripts(scripts)
    assert keys(scripts)[-1] == REVIVAL


def test_deleted_script_and_first_run(tmp_path):
    scripts = farm_storage(tmp_path)
    scripts.delete_script(NEW_ACCOUNT_SCRIPT_ID)
    seed_default_scripts(scripts)
    assert scripts.get_script(NEW_ACCOUNT_SCRIPT_ID) is None
    fresh = service(tmp_path / "new") if (tmp_path / "new").mkdir() is None else None
    assert seed_default_scripts(fresh) is True and REVIVAL not in keys(fresh)
    fresh.append_task_to_script(NEW_ACCOUNT_SCRIPT_ID, REVIVAL)
    seed_default_scripts(fresh)
    assert REVIVAL in keys(fresh)
