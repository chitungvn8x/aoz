"""Gather shares the troops among the vehicles the monster run of the same visit has counted (user, 2027-01-02)."""
from unittest.mock import MagicMock, patch

import pytest

from aoz_desktop.core.task_adapter import TaskExecutionResult
from tests.desktop.test_city_development_skip import env  # noqa: F401


@pytest.mark.parametrize("telemetry, passed_on", [({"vehicles": 1}, 1), ({}, None)])
def test_engine_hands_the_count_to_the_gather_run_of_the_same_visit(env, telemetry, passed_on):  # noqa: F811
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.runtime.scheduler import PriorityScheduler
    from entry_recovery import EntryState
    _, profiles, scripts, profile, account = env
    script = scripts.create_script("S")
    keys = ["monster_task", "quest_task", "gather_task"]
    for key in keys:
        scripts.append_task_to_script(script.id, key)
    runner = ProfileRunner(profile_id=profile.id, profile_service=profiles, script_service=scripts,
                           scheduler=PriorityScheduler(), device_adapter_factory=lambda _: MagicMock())
    runner._device_adapter = MagicMock()
    given = []

    def adapter(**kwargs):
        key = kwargs["task_key"]

        def execute(*args, **kw):
            cfg = next(a for a in [*args, *kw.values()] if isinstance(a, dict))
            given.append((key, cfg.get("_vehicles")))
            return TaskExecutionResult(key, True, "COMPLETED", "COMPLETED", "x",
                                       telemetry=dict(telemetry) if key == "monster_task" else {})
        return MagicMock(execute=execute)

    runner._switch_to_account_if_needed = lambda *a: True
    scripts.is_script_assigned_enabled = lambda *a: True
    with patch("entry_recovery.EntryRecovery") as recovery, \
            patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter", side_effect=adapter):
        rec = recovery.return_value
        rec.detect_state.side_effect = lambda *a, **k: (
            EntryState.WORLD_MAP_READY if runner._current_task_key != "quest_task" else EntryState.MAIN_CITY, 0.01)
        rec.ensure_entry_state.return_value = (True, EntryState.WORLD_MAP_READY)
        rec.is_modal_container_confirmed.return_value = (False, "")
        rec.safe_return_to_target.side_effect = lambda target_state=None, **k: (True, target_state, "OK")
        runner._vehicles_seen = 9                       # left over from the account before: must be forgotten
        runner._execute_script_pipeline_locked(profiles.get_profile(profile.id), account.id, script.id, 0)
    assert given[0] == ("monster_task", None) and given[-1] == ("gather_task", passed_on)
