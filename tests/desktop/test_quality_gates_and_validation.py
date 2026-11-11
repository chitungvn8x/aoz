"""
test_quality_gates_and_validation.py - Comprehensive Quality Gate & Validation Test Suite.

Verifies strict enforcement of the 6-stage lifecycle and prevention of False-Pass results:
1. TASK_DISPATCHED but not started -> NOT_VERIFIED
2. TASK_STARTED but Entry not reached -> ENTRY_FAILED / NOT_VERIFIED
3. ENTRY_REACHED but static screen (no action executed) -> ACTION_MISSING
4. Technical SUCCESS returned without business proof -> BUSINESS_NOT_VERIFIED
5. UNSUPPORTED_ON_DEVICE hardware capability -> Classified strictly as SKIPPED (Never PASS)
6. Complete proof (Entry + Action + Business proof) -> BUSINESS_VERIFIED (PASS)
7. Pixel difference mechanism blocks static screens (< threshold)
8. Log-only stdout prints without visual/state proof rejected
9. State transition verification (MAIN_CITY -> WORLD_MAP_READY)
10. Click inside bezel/margin rejected from action execution
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from aoz_desktop.runtime.quality_gate_evaluator import (
    QualityGateEvaluator,
    QualityGateStage,
    QualityGateVerdict,
    QualityGateEvaluation,
    QualityGateValidator,
)


@pytest.fixture
def evaluator():
    return QualityGateEvaluator(min_pixel_delta=12.0)


@pytest.fixture
def sample_screens():
    """Produce deterministic synthetic game screens for testing."""
    # Screen 1: baseline dark pattern
    img1 = np.full((1110, 540, 3), 40, dtype=np.uint8)
    # Screen 2: identical copy of screen 1 (static)
    img2_static = img1.copy()
    # Screen 3: slightly jittered copy (mean diff < 8.4, still static)
    noise = np.random.RandomState(42).randint(-3, 4, img1.shape)
    img3_slight_noise = np.clip(img1.astype(int) + noise, 0, 255).astype(np.uint8)
    # Screen 4: mutated screen with active battle / march (mean diff > 40)
    img4_mutated = img1.copy()
    img4_mutated[200:800, 100:440] = 210  # large bright UI modal / battle dispatch

    return {
        "baseline": img1,
        "static": img2_static,
        "slight_noise": img3_slight_noise,
        "mutated": img4_mutated,
    }


# ==============================================================================
# Scenario 1: TASK_DISPATCHED but not started -> NOT_VERIFIED
# ==============================================================================
def test_scenario_1_task_dispatched_not_started(evaluator):
    """Task queued in runner but execute() has not begun."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=False,
    )
    assert res.stage == QualityGateStage.TASK_STARTED
    assert res.verdict == QualityGateVerdict.NOT_VERIFIED
    assert res.is_pass is False
    assert "not started" in res.summary.lower()


# ==============================================================================
# Scenario 2: TASK_STARTED but Entry not reached -> ENTRY_FAILED
# ==============================================================================
def test_scenario_2_task_started_entry_not_reached(evaluator, sample_screens):
    """monster_task started while phone is stuck at MAIN_CITY instead of WORLD_MAP_READY."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",  # Wrong entry! monster_task requires WORLD_MAP_READY
        screen_before=sample_screens["baseline"],
    )
    assert res.stage == QualityGateStage.ENTRY_REACHED
    assert res.verdict == QualityGateVerdict.ENTRY_FAILED
    assert res.is_pass is False
    assert "entry state mismatch" in res.summary.lower()
    assert res.entry_state == "MAIN_CITY"


# ==============================================================================
# Scenario 3: ENTRY_REACHED but no action / static screen -> ACTION_MISSING
# ==============================================================================
def test_scenario_3_entry_reached_static_screen_rejected(evaluator, sample_screens):
    """Screen is at WORLD_MAP_READY but clicks didn't execute and screen remained static."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["static"],  # Zero delta
        click_coords=(200, 500),
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.ACTION_MISSING
    assert res.is_pass is False
    assert res.pixel_delta == 0.0
    assert "static screen rejected" in res.summary.lower()


# ==============================================================================
# Scenario 4: Technical SUCCESS without business proof -> BUSINESS_NOT_VERIFIED
# ==============================================================================
def test_scenario_4_technical_success_without_business_proof(evaluator, sample_screens):
    """Task returns technical SUCCESS code (e.g. from timeout) but 0 marches were dispatched."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(200, 500),
        raw_result="SUCCESS",
        business_metrics={
            "dispatched_fleets": 0,  # 0 marches!
            "march_dispatched": False,
        },
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.BUSINESS_NOT_VERIFIED
    assert res.is_pass is False
    assert "false-pass rejected" in res.summary.lower()
    assert "0 marches were dispatched" in res.summary.lower()


# ==============================================================================
# Scenario 5: UNSUPPORTED_ON_DEVICE -> Classified as SKIPPED (Never PASS)
# ==============================================================================
def test_scenario_5_unsupported_on_device_is_skipped(evaluator, sample_screens):
    """city_harvest_task terminates with UNSUPPORTED_ON_DEVICE on phone farm."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="city_harvest_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(100, 300),
        raw_result="UNSUPPORTED_ON_DEVICE",
        error_code="UNSUPPORTED_ON_DEVICE",
        business_metrics={"unsupported_on_device": True},
    )
    assert res.stage == QualityGateStage.SKIPPED
    assert res.verdict == QualityGateVerdict.SKIPPED
    assert res.is_pass is False
    assert "classified as skipped" in res.summary.lower()
    assert "never pass" in res.rejection_reason.lower()


# ==============================================================================
# Scenario 6: Full Proof (Entry + Action + Business Evidence) -> BUSINESS_VERIFIED
# ==============================================================================
def test_scenario_6_full_proof_business_verified(evaluator, sample_screens):
    """Valid monster task with confirmed entry, visual mutation, and verified dispatch."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(250, 500),
        raw_result="SUCCESS",
        business_metrics={
            "dispatched_fleets": 1,
            "march_dispatched": True,
            "target_level": 8,
        },
    )
    assert res.stage == QualityGateStage.BUSINESS_VERIFIED
    assert res.verdict == QualityGateVerdict.PASS
    assert res.is_pass is True
    assert res.pixel_delta > 12.0
    assert "business verified" in res.summary.lower()


# ==============================================================================
# Scenario 7: Pixel delta < threshold (< 12.0) blocks False-Pass
# ==============================================================================
def test_scenario_7_pixel_delta_below_threshold_blocked(evaluator, sample_screens):
    """Even with slight visual noise (diff ~ 1.5), static screen is blocked."""
    mut_ok, delta, msg = evaluator.verify_screen_mutation(
        sample_screens["baseline"],
        sample_screens["slight_noise"],
        threshold=12.0,
    )
    assert mut_ok is False
    assert delta < 8.4  # Matches forensic finding
    assert "static screen rejected" in msg.lower()


# ==============================================================================
# Scenario 8: Log-only stdout prints without visual proof rejected
# ==============================================================================
def test_scenario_8_log_only_stdout_rejected(evaluator):
    """Attempting to claim action execution purely from log lines without screenshots."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="alliance_tech_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=None,  # No screenshots!
        screen_after=None,
        action_logs=["[INFO] Running 'alliance_tech_task'", "[INFO] cycle finished for account"],
        allow_log_only=False,
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.ACTION_MISSING
    assert res.is_pass is False
    assert "log-only verification rejected" in res.summary.lower()


# ==============================================================================
# Scenario 9: State Transition Verification (MAIN_CITY -> WORLD_MAP_READY)
# ==============================================================================
def test_scenario_9_entry_state_transition_validation(evaluator):
    """Entry state verification for city-based vs world-map-based tasks."""
    # City task expects MAIN_CITY
    ok_city, norm1, err1 = evaluator.verify_entry_reached("alliance_tech_task", "MAIN_CITY")
    assert ok_city is True
    assert norm1 == "MAIN_CITY"
    assert err1 is None

    # City task rejects WORLD_MAP_READY
    fail_city, norm2, err2 = evaluator.verify_entry_reached("alliance_tech_task", "WORLD_MAP_READY")
    assert fail_city is False
    assert "mismatch" in err2.lower()

    # Monster task expects WORLD_MAP_READY
    ok_monster, norm3, err3 = evaluator.verify_entry_reached("monster_task", "WORLD_MAP_READY")
    assert ok_monster is True
    assert norm3 == "WORLD_MAP_READY"
    assert err3 is None

    # Monster task rejects MAIN_CITY
    fail_monster, norm4, err4 = evaluator.verify_entry_reached("monster_task", "MAIN_CITY")
    assert fail_monster is False
    assert "mismatch" in err4.lower()


# ==============================================================================
# Scenario 10: Click landed in bezel/black margin is rejected
# ==============================================================================
def test_scenario_10_bezel_click_rejected(evaluator, sample_screens):
    """Click at x=20 (bezel margin < 30) is flagged as miss/bezel click."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(20, 1068),  # x=20 is inside left bezel (< 30)
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.ACTION_MISSING
    assert res.is_pass is False
    assert "bezel margin" in res.summary.lower()


# ==============================================================================
# Scenario 11: Alliance Tech with 0 donations rejected from PASS
# ==============================================================================
def test_scenario_11_alliance_tech_zero_donations_rejected(evaluator, sample_screens):
    """alliance_tech_task returns success but 0 donations were made."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="alliance_tech_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(100, 300),
        raw_result="SUCCESS",
        business_metrics={"donations_count": 0, "points_gained": 0},
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.BUSINESS_NOT_VERIFIED
    assert res.is_pass is False
    assert "recorded 0 donations" in res.summary.lower()


# ==============================================================================
# Scenario 12: City Harvest with 0 harvest rejected from PASS
# ==============================================================================
def test_scenario_12_city_harvest_zero_harvest_rejected(evaluator, sample_screens):
    """city_harvest_task safe-skips without collected resources."""
    res = evaluator.evaluate_task_lifecycle(
        task_key="city_harvest_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(100, 300),
        raw_result="COMPLETED",
        business_metrics={"harvested_count": 0, "resources_gained": False},
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.BUSINESS_NOT_VERIFIED
    assert res.is_pass is False
    assert "0 resources were collected" in res.summary.lower()


# ==============================================================================
# Scenario 13: Session binding mismatch rejected
# ==============================================================================
def test_scenario_13_session_binding_mismatch_rejected(evaluator, sample_screens):
    """Evidence with mismatched run_id or device_serial is rejected."""
    expected_sess = {
        "run_id": "run_phone02_001",
        "device_serial": "24c1eb9c021c7ece",
        "profile_id": "profile_farm_phone_02",
        "account_id": "Hermes",
    }
    # Provided run_id does not match expected session
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(100, 300),
        raw_result="COMPLETED",
        business_metrics={"dispatched_fleets": 1},
        run_id="run_phone02_SPOOFED",
        device_serial="24c1eb9c021c7ece",
        profile_id="profile_farm_phone_02",
        account_id="Hermes",
        expected_session=expected_sess,
    )
    assert res.stage == QualityGateStage.TASK_DISPATCHED
    assert res.verdict == QualityGateVerdict.NOT_VERIFIED
    assert res.is_pass is False
    assert "session binding mismatch" in res.summary.lower()


# ==============================================================================
# Scenario 14: Stale screenshot / replay rejected
# ==============================================================================
def test_scenario_14_stale_screenshot_replay_rejected(evaluator, sample_screens):
    """Screenshot timestamp older than session start time is rejected as replay."""
    session_start = 2000.0
    stale_timestamp = 1800.0  # 200s before session started

    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
        screen_after=sample_screens["mutated"],
        click_coords=(100, 300),
        raw_result="COMPLETED",
        business_metrics={"dispatched_fleets": 1},
        session_start_time=session_start,
        screen_before_timestamp=stale_timestamp,
        screen_after_timestamp=session_start + 10.0,
    )
    assert res.stage == QualityGateStage.ACTION_EXECUTED
    assert res.verdict == QualityGateVerdict.ACTION_MISSING
    assert res.is_pass is False
    assert "stale screenshot rejected" in res.summary.lower()


# ==============================================================================
# Scenario 15: Quality Gate error / exception handling fail-closed
# ==============================================================================
def test_scenario_15_evaluator_exception_fail_closed(evaluator, sample_screens, monkeypatch):
    """When an unexpected exception occurs in verification, gate fails closed (FAIL/NOT_VERIFIED)."""
    def broken_verify(*args, **kwargs):
        raise RuntimeError("Simulated crash in vision component")

    monkeypatch.setattr(evaluator, "verify_action_executed", broken_verify)

    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        screen_before=sample_screens["baseline"],
    )
    assert res.stage == QualityGateStage.FAILED
    assert res.verdict == QualityGateVerdict.FAIL
    assert res.is_pass is False
    assert "internal execution error" in res.summary.lower()


# ==============================================================================
# Scenario 16: Worker attempts to bypass Quality Gate
# ==============================================================================
def test_scenario_16_worker_bypass_empty_evidence_rejected(evaluator):
    """Worker reporting success without visual/state proof is blocked from PASS."""
    # Worker reports COMPLETED but passes no screenshots and no business telemetry
    res = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="WORLD_MAP_READY",
        raw_result="SUCCESS",
        business_metrics={},  # Empty metrics
    )
    assert res.is_pass is False
    assert res.verdict in (QualityGateVerdict.ACTION_MISSING, QualityGateVerdict.BUSINESS_NOT_VERIFIED)

    # Session validator also rejects bypassed run
    all_ok, summary, _ = evaluator.validate_live_session([res], required_tasks=["monster_task"])
    assert all_ok is False
    assert "Session rejected" in summary


# ==============================================================================
# Scenario 17: Live Test 03 real artifact re-evaluation (All 3 tasks FAIL)
# ==============================================================================
def test_scenario_17_live_test_03_artifacts_rejected(evaluator):
    """Re-evaluate the real Live Test 03 PNG artifacts: all 3 tasks MUST be rejected."""
    art_dir = Path("artifacts")
    g1_path = art_dir / "phone02_e2e3_gate1_baseline.png"
    g3_path = art_dir / "phone02_e2e3_gate3_monster.png"
    g4_path = art_dir / "phone02_e2e3_gate4_city_harvest.png"
    g5_path = art_dir / "phone02_e2e3_gate5_alliance_tech.png"

    if not (g1_path.exists() and g3_path.exists() and g4_path.exists() and g5_path.exists()):
        pytest.skip("Live Test 03 PNG artifacts not available in artifacts directory.")

    img_g1 = cv2.imread(str(g1_path))
    img_g3 = cv2.imread(str(g3_path))
    img_g4 = cv2.imread(str(g4_path))
    img_g5 = cv2.imread(str(g5_path))

    # 1. monster_task: started from MAIN_CITY instead of WORLD_MAP_READY
    res_monster = evaluator.evaluate_task_lifecycle(
        task_key="monster_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=img_g1,
        screen_after=img_g3,
        click_coords=(27, 1068),  # bezel margin
        business_metrics={"dispatched_fleets": 0},
    )
    assert res_monster.is_pass is False
    assert res_monster.verdict in (QualityGateVerdict.ENTRY_FAILED, QualityGateVerdict.ACTION_MISSING)

    # 2. city_harvest_task: unsupported capability / 0 harvest
    res_harvest = evaluator.evaluate_task_lifecycle(
        task_key="city_harvest_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=img_g3,
        screen_after=img_g4,
        error_code="UNSUPPORTED_ON_DEVICE",
        business_metrics={"harvested_count": 0, "unsupported_on_device": True},
    )
    assert res_harvest.is_pass is False
    assert res_harvest.verdict in (QualityGateVerdict.SKIPPED, QualityGateVerdict.ACTION_MISSING)

    # 3. alliance_tech_task: unrendered menu / 0 donations
    res_tech = evaluator.evaluate_task_lifecycle(
        task_key="alliance_tech_task",
        is_dispatched=True,
        is_started=True,
        detected_entry_state="MAIN_CITY",
        screen_before=img_g4,
        screen_after=img_g5,
        business_metrics={"donations_count": 0, "points_gained": 0},
    )
    assert res_tech.is_pass is False

    # Complete session rejection
    all_ok, summary, _ = evaluator.validate_live_session([res_monster, res_harvest, res_tech])
    assert all_ok is False
    assert "Session rejected" in summary


# ==============================================================================
# Scenario 18: Save and validate structured verification manifest
# ==============================================================================
def test_scenario_18_save_verification_manifest(evaluator, sample_screens):
    """Manifest file is written as valid JSON containing full evaluation telemetry."""
    manifest_file = Path("artifacts/test_manifest_tmp.json")
    try:
        res_pass = evaluator.evaluate_task_lifecycle(
            task_key="alliance_help_task",
            is_dispatched=True,
            is_started=True,
            detected_entry_state="MAIN_CITY",
            screen_before=sample_screens["baseline"],
            screen_after=sample_screens["mutated"],
            click_coords=(100, 300),
            raw_result="COMPLETED",
            business_metrics={"verified": True, "success": True},
            run_id="run_manifest_test",
            device_serial="24c1eb9c021c7ece",
            profile_id="profile_farm_phone_02",
            account_id="Hermes",
        )
        assert res_pass.is_pass is True

        session_meta = {
            "run_id": "run_manifest_test",
            "device_serial": "24c1eb9c021c7ece",
            "profile_id": "profile_farm_phone_02",
            "account_id": "Hermes",
        }
        saved_path = evaluator.save_verification_manifest(
            filepath=manifest_file,
            evaluations=[res_pass],
            session_meta=session_meta,
            required_tasks=["alliance_help_task"],
        )
        assert Path(saved_path).exists()

        with open(saved_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        assert data["overall_passed"] is True
        assert data["session_metadata"]["run_id"] == "run_manifest_test"
        assert len(data["evaluations"]) == 1
        assert data["evaluations"][0]["task_key"] == "alliance_help_task"
        assert data["evaluations"][0]["is_pass"] is True
    finally:
        if manifest_file.exists():
            manifest_file.unlink(missing_ok=True)


