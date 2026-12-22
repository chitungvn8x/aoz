"""Retry/time savings: building safe stops, commander skill confirmation, OCR prewarm."""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import app_desktop
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from commander_skill_task import CommanderSkillConfig, CommanderSkillResult, CommanderSkillTask
from entry_recovery import EntryState


def _run_engine(task_key, result_type, summary=""):
    script_service = MagicMock()
    script_service.get_effective_task_config.return_value = {}
    runner = ProfileRunner("profile", MagicMock(), script_service, PriorityScheduler(),
                           startup_orchestrator=MagicMock())
    runner._device_adapter = MagicMock()
    runner._emit = MagicMock()
    runner._safe_skip_to_main_city = MagicMock(return_value=True)
    result = TaskExecutionResult(task_key=task_key, success=False, status="FAILED",
                                 result_type=result_type, summary=summary)
    target = EntryState.WORLD_MAP_READY if task_key == "monster_task" else EntryState.MAIN_CITY
    recovery = MagicMock()
    recovery.capture_screenshot.return_value = np.zeros((822, 400, 3), np.uint8)
    recovery.detect_state.return_value = (target, 0.0)
    recovery.is_modal_container_confirmed.return_value = (False, "")
    recovery.safe_return_to_target.return_value = (True, target, "OK")
    recovery.ensure_entry_state.return_value = (True, target)
    with patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter") as adapter_cls, \
         patch("aoz_desktop.runtime.engine.EntryRecovery", return_value=recovery, create=True), \
         patch("entry_recovery.EntryRecovery", return_value=recovery), \
         patch("aoz_desktop.runtime.engine.save_debug_frame"), \
         patch("aoz_desktop.runtime.engine.time.sleep"):
        adapter_cls.return_value.execute.return_value = result
        runner._execute_single_task_with_recovery(
            MagicMock(id="profile"), "account", "script", 0, task_key)
        return adapter_cls.return_value.execute.call_count


@pytest.mark.parametrize("result_type", ["QUEUE_BUSY", "INSUFFICIENT_RESOURCES", "GOLD_CONFIRMATION_BLOCKED", "PLAZA_NOT_LIBERATED"])
def test_building_safe_stop_is_not_retried(result_type):
    assert _run_engine("building_upgrade_task", result_type) == 1


def test_ambiguous_queue_and_other_failures_are_still_retried():
    assert _run_engine("building_upgrade_task", "QUEUE_BUSY",
                       "error=Construction queue state is ambiguous: x") == 2
    assert _run_engine("building_upgrade_task", "RESET_TO_MAIN_ZONE_FAILED") == 2
    assert _run_engine("quest_task", "INSUFFICIENT_RESOURCES") == 2


def _commander(ready_after_use, cooldown_after_esc=False, end_state=EntryState.MAIN_CITY):
    recovery = MagicMock()
    recovery.ensure_entry_state.side_effect = [(True, EntryState.MAIN_CITY), (True, end_state)]
    recovery.detect_state.return_value = (EntryState.UNKNOWN, 1.0)
    recovery.handle_login_reward_or_modal.return_value = False
    recovery.handle_exit_game_modal.return_value = False
    recovery.capture_screenshot.return_value = np.full((822, 400, 3), 60, np.uint8)
    task = CommanderSkillTask(adapter=MagicMock(), entry_recovery=recovery, sleep_fn=lambda _: None,
                              config=CommanderSkillConfig(max_wait_congrats_s=0.02))
    hit = MagicMock()
    hit.match.return_value = (True, 0.0, (100, 100))
    miss = MagicMock()
    miss.match.return_value = (False, 1.0, (0, 0))
    task.landmarks.update(title_commander_skills=hit, icon_skill_harvest=hit,
                          btn_skill_use=hit, header_congrats_vi=miss)
    ready = iter([(True, 0.0, (10, 10)), (ready_after_use, 0.0, (10, 10))])
    task._check_skill_ready = lambda _sc: next(ready)
    task._check_diamond_or_recharge_prompt = lambda _sc: False
    task._check_harvest_cooldown_started = lambda _sc: cooldown_after_esc and recovery.press_esc.called
    return task.run()


def test_skill_spent_after_use_is_success_without_congrats():
    assert _commander(ready_after_use=False) == CommanderSkillResult.SKILL_ACTIVATED


def test_cooldown_seen_after_closing_popup_is_success():
    assert _commander(ready_after_use=True, cooldown_after_esc=True) == CommanderSkillResult.SKILL_ACTIVATED


def test_skill_still_ready_after_use_still_fails():
    assert _commander(ready_after_use=True) == CommanderSkillResult.TECHNICAL_FAILURE


def test_not_ready_off_main_city_is_not_a_confirmation():
    assert _commander(ready_after_use=False, end_state=EntryState.UNKNOWN) == CommanderSkillResult.TECHNICAL_FAILURE


def test_ocr_prewarm_is_background_and_never_fatal():
    with patch("gather_scheduler.prewarm_easyocr_reader", side_effect=RuntimeError("x")) as warm:
        timer = app_desktop._schedule_ocr_prewarm(0.0)
        timer.join(5)
    assert timer.daemon
    warm.assert_called_once_with(async_init=False)
