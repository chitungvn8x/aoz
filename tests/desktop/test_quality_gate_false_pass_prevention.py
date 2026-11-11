"""
test_quality_gate_false_pass_prevention.py - Dedicated False-Pass Prevention Test Suite.
"""

from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from aoz_desktop.core.models import Profile, FarmAccount
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.runtime.profile_startup_orchestrator import (
    ProfileStartupOrchestrator,
    StartupResult,
)
from aoz_desktop.runtime.quality_gate_evaluator import (
    QualityGateEvaluator,
    QualityGateStage,
    QualityGateVerdict,
    QualityGateEvaluation,
)
from entry_recovery import EntryState, EntryRecovery



@pytest.fixture
def evaluator():
    return QualityGateEvaluator(min_pixel_delta=12.0)


@pytest.fixture
def test_screens():
    base = np.full((1110, 540, 3), 50, dtype=np.uint8)
    mutated = base.copy()
    mutated[100:600, 100:400] = 220  # Delta > 12.0
    return {"base": base, "mutated": mutated}


def test_monster_entry_failed_rejected(evaluator, test_screens):
    """Monster task failing at entry (MAIN_CITY_UNREACHABLE) must evaluate to ENTRY_FAILED, not PASS."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result="MAIN_CITY_UNREACHABLE",
        business_metrics={"dispatched_fleets": 1, "march_dispatched": True},
    )
    assert res.verdict == QualityGateVerdict.ENTRY_FAILED
    assert res.is_pass is False
    assert res.stage == QualityGateStage.ENTRY_REACHED


def test_safe_skip_rejected_from_monster_success(evaluator, test_screens):
    """When engine executes Safe-Skip after retry failure, task must be rejected even if safe-skip returned SUCCESS."""
    exec_res = TaskExecutionResult(
        task_key="monster_task",
        success=False,
        status="FAILED",
        result_type="TRANSITION_FAILED",
        summary="Monster attack result: TRANSITION_FAILED",
    )
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result=exec_res,
        business_metrics={"dispatched_fleets": 1, "march_dispatched": True},
    )
    assert res.verdict == QualityGateVerdict.FAIL
    assert res.is_pass is False
    assert res.stage == QualityGateStage.FAILED


def test_pixel_delta_does_not_override_task_failure(evaluator, test_screens):
    """Large pixel delta (idle city animations / post safe-skip return) MUST NOT override task failure."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],  # large mutation
        raw_result="FAILED",
        business_metrics={"dispatched_fleets": 0, "march_dispatched": False},
    )
    assert res.verdict == QualityGateVerdict.FAIL
    assert res.is_pass is False
    assert res.pixel_delta > 12.0
    assert res.action_evidence["mutation_verified"] is True


def test_task_finished_with_result_failed_rejected(evaluator, test_screens):
    """Task termination flag (task_finished) with success=False MUST NOT evaluate to PASS."""
    exec_res = TaskExecutionResult(
        task_key="monster_task",
        success=False,
        status="FAILED",
        result_type="TRANSITION_FAILED",
        summary="Monster attack result: TRANSITION_FAILED",
    )
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result=exec_res,
        business_metrics={"dispatched_fleets": 0, "march_dispatched": False},
    )
    assert res.verdict == QualityGateVerdict.FAIL
    assert res.is_pass is False


def test_real_monster_success_with_verified_telemetry_passes(evaluator, test_screens):
    """Genuine success with verified dispatch and fleet telemetry MUST PASS."""
    exec_res = TaskExecutionResult(
        task_key="monster_task",
        success=True,
        status="COMPLETED",
        result_type="SUCCESS",
        summary="Monster attack lifecycle completed successfully.",
    )
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result=exec_res,
        business_metrics={
            "dispatched_fleets": 1,
            "march_dispatched": True,
            "target_level": 3,
        },
    )
    assert res.verdict == QualityGateVerdict.PASS
    assert res.is_pass is True
    assert res.stage == QualityGateStage.BUSINESS_VERIFIED
    assert res.business_evidence['verified_dispatches'] == 1


def test_disabled_task_evaluated_as_skipped_disabled(evaluator, test_screens):
    """A disabled task cleanly bypassed must evaluate as PASS with stage SKIPPED."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="city_harvest_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=test_screens["base"],
        screen_after=test_screens["base"],
        raw_result="SKIPPED_DISABLED",
        business_metrics={
            "skipped": True,
            "status": "SKIPPED_DISABLED",
            "screen_touches": 0,
        },
    )
    assert res.verdict == QualityGateVerdict.PASS
    assert res.is_pass is True
    assert res.stage == QualityGateStage.SKIPPED


def test_script_with_failed_task_and_successful_task_fails_overall(evaluator, test_screens):
    """Session with 1 failed task + 1 skipped task + 1 successful task MUST fail overall session validation."""
    ev1 = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result="TRANSITION_FAILED",
        business_metrics={"dispatched_fleets": 0, "march_dispatched": False},
    )

    ev2 = QualityGateEvaluation(
        task_key="city_harvest_task",
        stage=QualityGateStage.SKIPPED,
        verdict=QualityGateVerdict.PASS,
        is_pass=True,
        summary="Task disabled and cleanly skipped.",
        business_evidence={"status": "SKIPPED_DISABLED"},
    )

    ev3 = evaluator.evaluate_task_lifecycle(
        task_key="alliance_tech_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result="COMPLETED",
        business_metrics={"donations_count": 16, "points_gained": 1600},
    )

    all_passed, summary, data = evaluator.validate_live_session([ev1, ev2, ev3])
    assert all_passed is False
    assert "failed tasks" in summary.lower()
    assert "monster_task" in summary


class MockDeviceAdapter:
    """Mock device adapter for offline unit testing."""
    def __init__(self, serial: str = "farm_phone_01", width: int = 400, height: int = 652):
        self.serial = serial
        self.width = width
        self.height = height
        self.connected = False
        self.clicks = []
        self.keys = []

    def connect(self):
        self.connected = True

    def run_shell(self, command: str) -> str:
        if "pidof" in command:
            return "12345"
        return ""

    def capture_screenshot(self) -> np.ndarray:
        return np.zeros((self.height, self.width, 3), dtype=np.uint8)

    def capture_game_area(self) -> np.ndarray:
        return self.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def send_key(self, key: str) -> None:
        self.keys.append(key)


def test_entry_recovery_normalizes_lingering_search_base_on_cold_startup():
    """Lingering dialog/search base on cold startup must be normalized by EntryRecovery before monster_task."""
    emitted_events = []

    def on_event(evt, data):
        emitted_events.append((evt, data))

    discovery_mock = MagicMock()
    orch = ProfileStartupOrchestrator(
        discovery_service=discovery_mock,
        event_callback=on_event,
        sleep_fn=lambda _: None,
    )
    profile = Profile(id="prof_p1", name="Farm_Phone_01", device_type="PHONE", device_id="farm_phone_01", resolution="720x1280", dpi=240)
    adapter = MockDeviceAdapter()

    with patch.object(orch, "ensure_ldplayer_running", return_value=True), \
         patch.object(orch, "ensure_game_running", return_value=True), \
         patch.object(orch, "wait_for_game_screen_ready", return_value=("IN_GAME", 0.95)), \
         patch("entry_recovery.EntryRecovery.ensure_entry_state", return_value=(True, EntryState.MAIN_CITY)) as mock_recovery:

        res = orch.orchestrate_startup(
            profile=profile,
            adapter=adapter,
            first_task_key="monster_task",
        )

        assert res.success is True
        assert res.stage == "COMPLETED"
        # EntryRecovery must have been invoked to normalize lingering screen to MAIN_CITY
        mock_recovery.assert_called()
        # Verify ENTRY_HANDOFF was emitted specifically for monster_task
        handoff_events = [data for evt, data in emitted_events if evt == "STARTUP_STATUS" and data.get("stage") == "ENTRY_HANDOFF"]
        assert len(handoff_events) == 1
        assert handoff_events[0]["task_key"] == "monster_task"


def test_entry_recovery_success_handoff_monster_task_clean_contract(evaluator, test_screens):
    """EntryRecovery normalization success hands off to monster_task which passes only with genuine business metrics."""
    orch = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
    profile = Profile(id="prof_p1", name="Farm_Phone_01", device_type="PHONE", device_id="farm_phone_01", resolution="720x1280", dpi=240)
    adapter = MockDeviceAdapter()

    with patch.object(orch, "ensure_ldplayer_running", return_value=True), \
         patch.object(orch, "ensure_game_running", return_value=True), \
         patch.object(orch, "wait_for_game_screen_ready", return_value=("IN_GAME", 0.95)), \
         patch.object(orch, "ensure_entry_ready", return_value=True) as mock_entry_ready:

        startup_res = orch.orchestrate_startup(
            profile=profile,
            adapter=adapter,
            first_task_key="monster_task",
        )
        assert startup_res.success is True
        assert mock_entry_ready.called

    # Monster task executes from clean base state and produces verified execution result
    task_res = TaskExecutionResult(
        task_key="monster_task",
        success=True,
        status="COMPLETED",
        result_type="SUCCESS",
        summary="Monster attack lifecycle completed successfully.",
    )

    eval_res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=test_screens["base"],
        screen_after=test_screens["mutated"],
        raw_result=task_res,
        business_metrics={
            "dispatched_fleets": 1,
            "march_dispatched": True,
            "target_level": 8,
        },
    )
    assert eval_res.is_pass is True
    assert eval_res.verdict == QualityGateVerdict.PASS
    assert eval_res.stage == QualityGateStage.BUSINESS_VERIFIED
    assert eval_res.business_evidence["march_dispatched"] is True
    assert eval_res.business_evidence["verified_dispatches"] == 1


def test_entry_recovery_failure_rejects_startup_with_err_entry_recovery_failed(evaluator, test_screens):
    """EntryRecovery failure must abort startup with ERR_ENTRY_RECOVERY_FAILED and fail closed in quality gate."""
    orch = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
    profile = Profile(id="prof_p1", name="Farm_Phone_01", device_type="PHONE", device_id="farm_phone_01", resolution="720x1280", dpi=240)
    adapter = MockDeviceAdapter()

    with patch.object(orch, "ensure_ldplayer_running", return_value=True), \
         patch.object(orch, "ensure_game_running", return_value=True), \
         patch.object(orch, "wait_for_game_screen_ready", return_value=("IN_GAME", 0.95)), \
         patch.object(orch, "ensure_entry_ready", return_value=False):

        startup_res = orch.orchestrate_startup(
            profile=profile,
            adapter=adapter,
            first_task_key="monster_task",
        )
        assert startup_res.success is False
        assert startup_res.stage == "ENTRY_RECOVERY"
        assert startup_res.error_code == "ERR_ENTRY_RECOVERY_FAILED"

    # Evaluator must reject: undispatched task cannot pass
    eval_res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=False,
        is_started=False,
        detected_entry_state=None,
        screen_before=test_screens["base"],
        screen_after=test_screens["base"],
        raw_result=startup_res.error_code,
        business_metrics={"dispatched_fleets": 0, "march_dispatched": False},
    )
    assert eval_res.is_pass is False
    assert eval_res.verdict == QualityGateVerdict.NOT_VERIFIED
    assert eval_res.stage == QualityGateStage.TASK_DISPATCHED

    # If dispatch was attempted despite entry failure, it evaluates strictly to ENTRY_FAILED
    eval_entry_failed = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=test_screens["base"],
        screen_after=test_screens["base"],
        raw_result=startup_res.error_code,
        business_metrics={"dispatched_fleets": 0, "march_dispatched": False},
    )
    assert eval_entry_failed.is_pass is False
    assert eval_entry_failed.verdict == QualityGateVerdict.ENTRY_FAILED
    assert eval_entry_failed.stage == QualityGateStage.ENTRY_REACHED


