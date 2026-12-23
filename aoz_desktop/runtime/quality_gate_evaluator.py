"""
Quality Gate Evaluator & Validation Module.

Enforces the strict 6-stage lifecycle and prevents False-Pass results:
1. TASK_DISPATCHED
2. TASK_STARTED
3. ENTRY_REACHED
4. ACTION_EXECUTED
5. BUSINESS_VERIFIED
6. FAILED / SKIPPED / BLOCKED

Authoritative Rules:
- Strictly NO inferring BUSINESS_VERIFIED from RUNNING state, technical SUCCESS, or absence of exceptions.
- Static screens (pixel delta < threshold) MUST be rejected from ACTION_EXECUTED / PASS.
- Log-only stdout prints without visual / state proof MUST be rejected.
- UNSUPPORTED_ON_DEVICE MUST be categorized as SKIPPED, never BUSINESS_VERIFIED or PASS.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)


class QualityGateStage(str, Enum):
    TASK_DISPATCHED = "TASK_DISPATCHED"
    TASK_STARTED = "TASK_STARTED"
    ENTRY_REACHED = "ENTRY_REACHED"
    ACTION_EXECUTED = "ACTION_EXECUTED"
    BUSINESS_VERIFIED = "BUSINESS_VERIFIED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"


class QualityGateVerdict(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"
    NOT_VERIFIED = "NOT_VERIFIED"
    ENTRY_FAILED = "ENTRY_FAILED"
    ACTION_MISSING = "ACTION_MISSING"
    BUSINESS_NOT_VERIFIED = "BUSINESS_NOT_VERIFIED"


@dataclass
class QualityGateEvaluation:
    task_key: str
    stage: QualityGateStage
    verdict: QualityGateVerdict
    is_pass: bool
    summary: str
    entry_state: Optional[str] = None
    pixel_delta: float = 0.0
    action_evidence: Dict[str, Any] = field(default_factory=dict)
    business_evidence: Dict[str, Any] = field(default_factory=dict)
    rejection_reason: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    run_id: str = ""
    profile_id: str = ""
    device_serial: str = ""
    account_id: str = ""
    script_id: str = ""
    session_start_time: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_key": self.task_key,
            "stage": self.stage.value,
            "verdict": self.verdict.value,
            "is_pass": self.is_pass,
            "summary": self.summary,
            "entry_state": self.entry_state,
            "pixel_delta": round(self.pixel_delta, 2),
            "action_evidence": self.action_evidence,
            "business_evidence": self.business_evidence,
            "rejection_reason": self.rejection_reason,
            "timestamp": self.timestamp,
            "run_id": self.run_id,
            "profile_id": self.profile_id,
            "device_serial": self.device_serial,
            "account_id": self.account_id,
            "script_id": self.script_id,
            "session_start_time": self.session_start_time,
        }


DEFAULT_TASK_ENTRY_REQUIREMENTS: Dict[str, List[str]] = {
    "monster_task": ["WORLD_MAP_READY", "EntryState.WORLD_MAP_READY"],
    "AttackMonster": ["WORLD_MAP_READY", "EntryState.WORLD_MAP_READY"],
    "gather_task": ["WORLD_MAP_READY", "EntryState.WORLD_MAP_READY"],
    "city_harvest_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "alliance_tech_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "alliance_help_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "army_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "daily_login_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "commander_skill_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "wounded_healing_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "officer_recruit_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "bio_exploration_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "read_email_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "quest_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "city_expansion_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "city_development_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "revival_plan_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
    "seven_day_plan_task": ["MAIN_CITY", "EntryState.MAIN_CITY"],
}


class QualityGateEvaluator:
    """Authoritative quality gate evaluator enforcing real visual and business verification."""

    def __init__(
        self,
        min_pixel_delta: float = 12.0,
        default_bezel_margins: Tuple[int, int, int, int] = (30, 30, 40, 40),
        task_entry_requirements: Optional[Dict[str, List[str]]] = None,
    ):
        self.min_pixel_delta = float(min_pixel_delta)
        self.default_bezel_margins = default_bezel_margins  # (left, right, top, bottom)
        self.task_entry_requirements = (
            dict(task_entry_requirements)
            if task_entry_requirements is not None
            else dict(DEFAULT_TASK_ENTRY_REQUIREMENTS)
        )

    def normalize_entry_state(self, state: Any) -> str:
        """Normalize EntryState enum or string representation."""
        if state is None:
            return "UNKNOWN"
        if hasattr(state, "name"):
            return state.name
        s = str(state).strip()
        if s.startswith("EntryState."):
            return s.split(".", 1)[1]
        return s

    def verify_session_binding(
        self,
        expected: Dict[str, str],
        provided: Dict[str, str],
    ) -> Tuple[bool, str]:
        """Validate that task evaluation is strictly bound to the expected run session."""
        for key in ["run_id", "device_serial", "profile_id", "account_id", "script_id"]:
            exp_val = expected.get(key)
            prov_val = provided.get(key)
            if exp_val and prov_val and exp_val != prov_val:
                return (
                    False,
                    f"Session binding mismatch for '{key}': expected '{exp_val}', got '{prov_val}'.",
                )
            if exp_val and not prov_val:
                return (
                    False,
                    f"Missing mandatory session binding '{key}': expected '{exp_val}'.",
                )
        return True, "Session binding verified."

    def verify_screenshot_freshness(
        self,
        screen_timestamp: Optional[float],
        session_start_time: float,
        tolerance_seconds: float = 5.0,
    ) -> Tuple[bool, str]:
        """Validate screenshot timestamp freshness against session start time (anti-replay)."""
        if screen_timestamp is None:
            if session_start_time > 0:
                return False, "Missing screenshot timestamp: cannot verify evidence freshness."
            return True, "Screenshot timestamp not provided (session start not enforced)."

        if screen_timestamp < (session_start_time - tolerance_seconds):
            return (
                False,
                f"Stale screenshot rejected: capture timestamp ({screen_timestamp:.2f}) "
                f"is older than session start ({session_start_time:.2f}) by >{tolerance_seconds:.1f}s. "
                "Replay of old evidence is strictly rejected.",
            )

        return True, f"Screenshot freshness verified (timestamp {screen_timestamp:.2f})."

    def verify_entry_reached(
        self,
        task_key: str,
        detected_state: Any,
        screen_img: Optional[np.ndarray] = None,
    ) -> Tuple[bool, str, Optional[str]]:
        """Stage 3: Verify entry state strictly according to task flow contract."""
        norm_detected = self.normalize_entry_state(detected_state)
        required_list = self.task_entry_requirements.get(task_key, ["MAIN_CITY"])
        norm_required = [self.normalize_entry_state(r) for r in required_list]

        if norm_detected in norm_required:
            return True, norm_detected, None

        err = (
            f"Entry state mismatch for '{task_key}': detected '{norm_detected}', "
            f"expected one of {norm_required}."
        )
        return False, norm_detected, err

    def verify_screen_mutation(
        self,
        before_img: Optional[np.ndarray],
        after_img: Optional[np.ndarray],
        threshold: Optional[float] = None,
    ) -> Tuple[bool, float, str]:
        """Stage 4: Detect real UI mutations. Reject static screens with delta < threshold."""
        if before_img is None or after_img is None:
            return False, 0.0, "Missing screenshot: cannot verify visual screen mutation."

        th = threshold if threshold is not None else self.min_pixel_delta

        try:
            b_arr = np.asarray(before_img, dtype=np.float32)
            a_arr = np.asarray(after_img, dtype=np.float32)

            if b_arr.shape != a_arr.shape:
                import cv2
                a_arr = cv2.resize(a_arr, (b_arr.shape[1], b_arr.shape[0]))

            diff = float(np.mean(np.abs(b_arr - a_arr)))
        except Exception as e:
            return False, 0.0, f"Failed to compute pixel difference: {e}"

        if diff < th:
            return (
                False,
                diff,
                f"Static screen rejected: mean pixel delta {diff:.2f} < threshold {th:.2f}. "
                "No real visual transition occurred.",
            )

        return True, diff, f"Visual screen mutation verified: mean pixel delta {diff:.2f} >= {th:.2f}."

    def verify_click_validity(
        self,
        click_coords: Tuple[int, int],
        screen_shape: Tuple[int, int] = (1110, 540),
        bezel_margins: Optional[Tuple[int, int, int, int]] = None,
    ) -> Tuple[bool, str]:
        """Stage 4: Check if click coordinates fall inside interactive screen (not in bezel margin)."""
        h, w = screen_shape[:2]
        margins = bezel_margins or self.default_bezel_margins
        m_left, m_right, m_top, m_bottom = margins

        cx, cy = click_coords

        if cx < m_left or cx > (w - m_right) or cy < m_top or cy > (h - m_bottom):
            return (
                False,
                f"Click coordinates ({cx}, {cy}) landed in outer bezel margin or off-screen "
                f"(bounds: x in [{m_left}, {w - m_right}], y in [{m_top}, {h - m_bottom}]).",
            )

        return True, f"Click coordinates ({cx}, {cy}) within interactive bounds."

    def verify_action_executed(
        self,
        task_key: str,
        click_coords: Optional[Tuple[int, int]] = None,
        screen_before: Optional[np.ndarray] = None,
        screen_after: Optional[np.ndarray] = None,
        min_delta: Optional[float] = None,
        action_logs: Optional[List[str]] = None,
        screen_shape: Tuple[int, int] = (1110, 540),
        allow_log_only: bool = False,
    ) -> Tuple[bool, Dict[str, Any], Optional[str]]:
        """Stage 4: Verify physical interaction evidence."""
        evidence: Dict[str, Any] = {}

        # 1. Bezel click check
        if click_coords is not None:
            valid_click, click_msg = self.verify_click_validity(click_coords, screen_shape=screen_shape)
            evidence["click_coords"] = click_coords
            evidence["click_valid"] = valid_click
            evidence["click_message"] = click_msg
            if not valid_click:
                return False, evidence, click_msg

        # 2. Visual screen mutation check
        if screen_before is not None and screen_after is not None:
            mut_ok, delta, mut_msg = self.verify_screen_mutation(screen_before, screen_after, threshold=min_delta)
            evidence["pixel_delta"] = delta
            evidence["mutation_verified"] = mut_ok
            evidence["mutation_message"] = mut_msg
            if not mut_ok:
                return False, evidence, mut_msg
        else:
            evidence["pixel_delta"] = 0.0
            evidence["mutation_verified"] = False
            # Log-only execution check
            if not allow_log_only:
                has_visual = screen_before is not None or screen_after is not None
                if not has_visual and (action_logs is not None or click_coords is None):
                    return (
                        False,
                        evidence,
                        "Log-only verification rejected: Missing pre/post screenshots. "
                        "Cannot verify physical action execution purely from stdout/logs.",
                    )

        return True, evidence, None

    def verify_business_result(
        self,
        task_key: str,
        raw_result: Any,
        business_metrics: Optional[Dict[str, Any]] = None,
        error_code: Optional[str] = None,
    ) -> Tuple[QualityGateVerdict, bool, str, Dict[str, Any]]:
        """Stage 5 & 6: Verify business completion evidence according to task contract."""
        metrics = dict(business_metrics or {})
        if hasattr(raw_result, "telemetry") and isinstance(raw_result.telemetry, dict):
            for k, v in raw_result.telemetry.items():
                if k not in metrics:
                    metrics[k] = v

        # 1. Check disabled / skipped clean non-execution
        if (
            metrics.get("status") == "SKIPPED_DISABLED"
            or metrics.get("reason") == "SKIPPED_DISABLED"
            or metrics.get("skipped") is True
            or str(raw_result) == "SKIPPED_DISABLED"
        ):
            metrics["status"] = "SKIPPED_DISABLED"
            return (
                QualityGateVerdict.PASS,
                True,
                f"Task '{task_key}' is disabled and was cleanly skipped without execution (SKIPPED_DISABLED).",
                metrics,
            )

        # 2. Extract structured fields from TaskExecutionResult or generic objects
        is_exec_obj = hasattr(raw_result, "success") and hasattr(raw_result, "status")
        task_success = getattr(raw_result, "success", None) if is_exec_obj else None

        res_str = ""
        if hasattr(raw_result, "value"):
            res_str = str(raw_result.value).strip()
        elif hasattr(raw_result, "result_type") and raw_result.result_type:
            res_str = str(raw_result.result_type).strip()
        elif hasattr(raw_result, "status") and raw_result.status:
            res_str = str(raw_result.status).strip()
        elif raw_result is not None:
            res_str = str(raw_result).strip()

        err = str(error_code or getattr(raw_result, "error_code", None) or metrics.get("error_code") or "").strip()

        # Check UNSUPPORTED_ON_DEVICE -> SKIPPED (Strictly NEVER PASS)
        is_unsupported = (
            err == "UNSUPPORTED_ON_DEVICE"
            or "UNSUPPORTED_ON_DEVICE" in res_str
            or bool(metrics.get("unsupported_on_device"))
        )
        if is_unsupported:
            metrics["gated_status"] = "UNSUPPORTED_ON_DEVICE"
            return (
                QualityGateVerdict.SKIPPED,
                False,
                f"Task '{task_key}' capability not supported on physical device: "
                "Classified as SKIPPED. Strictly NOT a PASS or Business Verification.",
                metrics,
            )

        # Check explicit execution failure from TaskExecutionResult
        if task_success is False:
            if res_str.upper() in ("MAIN_CITY_UNREACHABLE", "ENTRY_FAILED"):
                return (
                    QualityGateVerdict.ENTRY_FAILED,
                    False,
                    f"Task '{task_key}' failed at entry ({res_str}).",
                    metrics,
                )
            return (
                QualityGateVerdict.FAIL,
                False,
                f"Task '{task_key}' execution failed (success=False, status={res_str or 'FAILED'}).",
                metrics,
            )

        # Check explicit error codes
        if err in ("FAILED", "ERROR", "ERR-TECHNICAL", "CRASH"):
            return QualityGateVerdict.FAIL, False, f"Task '{task_key}' failed with error code: {err}", metrics

        # Check raw result string indicating failure
        if res_str.upper() in ("FAILED", "TRANSITION_FAILED", "EXCEPTION", "CRASH", "TIMEOUT", "INVALID_LEVEL"):
            return QualityGateVerdict.FAIL, False, f"Task '{task_key}' execution failed with result: {res_str}", metrics

        if res_str.upper() in ("MAIN_CITY_UNREACHABLE", "ENTRY_FAILED"):
            return QualityGateVerdict.ENTRY_FAILED, False, f"Task '{task_key}' entry failed ({res_str}).", metrics

        # Specific Task Contracts
        if task_key in ("monster_task", "AttackMonster"):
            dispatched = int(metrics.get("dispatched_fleets", 0))
            march_dispatched = bool(metrics.get("march_dispatched", False))
            target_found = bool(metrics.get("target_found", False))
            stamina_consumed = int(metrics.get("stamina_consumed", 0))

            attacked_level = metrics.get("attacked_level")
            configured_level = metrics.get("configured_level") or metrics.get("target_level")
            search_level = metrics.get("search_level")
            requested_dispatches = metrics.get("max_dispatches", 1)
            stop_reason = metrics.get("stop_reason", res_str)

            metrics["requested_dispatches"] = requested_dispatches
            metrics["actual_dispatches"] = dispatched
            metrics["stop_reason"] = stop_reason

            # Disallow granting PASS if raw_result is not COMPLETED or SUCCESS
            if res_str.upper() not in ("COMPLETED", "SUCCESS", "FOUND"):
                return (
                    QualityGateVerdict.NOT_VERIFIED,
                    False,
                    f"MonsterTask rejected: Raw execution result '{res_str}' does not prove successful dispatch.",
                    metrics,
                )

            # False-Pass trap check: technical SUCCESS returned without genuine march dispatch
            if dispatched == 0 or not march_dispatched:
                return (
                    QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                    False,
                    f"False-Pass rejected for '{task_key}': Task returned success, but 0 marches were dispatched and no troops set out on the World Map (dispatched={dispatched}, march_dispatched={march_dispatched}).",
                    metrics,
                )

            # Level verification
            if attacked_level is not None:
                metrics["verified_level"] = attacked_level

                # Never report PASS on Level 8 if actual attacked level is 1!
                if int(configured_level or 0) == 8 and int(attacked_level) == 1:
                    metrics["fallback_valid"] = False
                    return (
                        QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                        False,
                        f"False-Pass rejected for '{task_key}': Configured level was 8, but actual attacked level was 1 without valid verification.",
                        metrics,
                    )

                if configured_level is not None and int(attacked_level) != int(configured_level):
                    # Flag whether a valid fallback occurred (search_level decreased with evidence)
                    fallback_valid = (
                        search_level is not None
                        and int(search_level) == int(attacked_level)
                        and int(attacked_level) < int(configured_level)
                    )
                    metrics["fallback_valid"] = fallback_valid
                    if not fallback_valid:
                        return (
                            QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                            False,
                            f"False-Pass rejected for '{task_key}': Attacked level ({attacked_level}) does not match configured level ({configured_level}) and no valid fallback occurred (search_level={search_level}).",
                            metrics,
                        )
                    metrics["fallback_level"] = attacked_level
            elif configured_level is not None:
                metrics["verified_level"] = configured_level

            metrics["verified_dispatches"] = dispatched
            return (
                QualityGateVerdict.PASS,
                True,
                f"MonsterTask business verified: march dispatched successfully (fleets={dispatched}, level={metrics.get('verified_level')}).",
                metrics,
            )

        elif task_key == "city_harvest_task":
            harvested = int(metrics.get("harvested_count", 0))
            resources_gained = bool(metrics.get("resources_gained", False))

            if harvested == 0 and not resources_gained:
                return (
                    QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                    False,
                    f"False-Pass rejected for '{task_key}': Safe-skip or execution finished, "
                    "but 0 resources were collected.",
                    metrics,
                )

            return (
                QualityGateVerdict.PASS,
                True,
                f"CityHarvestTask business verified: collected {harvested} resource batches.",
                metrics,
            )

        elif task_key == "alliance_tech_task":
            donations = int(metrics.get("donations_count", 0))
            points_gained = int(metrics.get("points_gained", 0))

            if donations == 0 and points_gained == 0:
                return (
                    QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                    False,
                    f"False-Pass rejected for '{task_key}': Completed cycle but recorded 0 donations.",
                    metrics,
                )

            return (
                QualityGateVerdict.PASS,
                True,
                f"AllianceTechTask business verified: {donations} donations executed successfully.",
                metrics,
            )

        elif task_key == "gather_task":
            fleets = int(metrics.get("gathered_fleets", 0))
            tile_occupied = bool(metrics.get("tile_occupied", False))

            if fleets == 0 and not tile_occupied:
                return (
                    QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                    False,
                    f"False-Pass rejected for '{task_key}': 0 gathering fleets dispatched.",
                    metrics,
                )
            return QualityGateVerdict.PASS, True, f"GatherTask business verified: {fleets} fleets dispatched.", metrics

        elif task_key == "read_email_task":
            mail_count = int(metrics.get("mail_processed_count", 0))
            no_unread = bool(metrics.get("no_unread_mail", False))
            rewards = int(metrics.get("rewards_claimed", 0))

            if mail_count == 0 and not no_unread and rewards == 0:
                return (
                    QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                    False,
                    f"False-Pass rejected for '{task_key}': No mail processed or verified clean.",
                    metrics,
                )
            return QualityGateVerdict.PASS, True, "ReadEmailTask business verified.", metrics

        # Generic Task Fallback: Requires explicit positive business proof
        has_biz_proof = bool(metrics.get("verified", False) or metrics.get("success", False))
        if not has_biz_proof:
            return (
                QualityGateVerdict.BUSINESS_NOT_VERIFIED,
                False,
                f"Task '{task_key}' returned technical success without verifiable business metrics.",
                metrics,
            )

        return QualityGateVerdict.PASS, True, f"Task '{task_key}' business verified.", metrics

    def evaluate_task_lifecycle(
        self,
        task_key: str,
        is_dispatched: bool = True,
        is_started: bool = False,
        detected_entry_state: Optional[Any] = None,
        screen_before: Optional[np.ndarray] = None,
        screen_after: Optional[np.ndarray] = None,
        click_coords: Optional[Tuple[int, int]] = None,
        raw_result: Optional[Any] = None,
        business_metrics: Optional[Dict[str, Any]] = None,
        error_code: Optional[str] = None,
        action_logs: Optional[List[str]] = None,
        allow_log_only: bool = False,
        screen_shape: Tuple[int, int] = (1110, 540),
        run_id: str = "",
        profile_id: str = "",
        device_serial: str = "",
        account_id: str = "",
        script_id: str = "",
        session_start_time: float = 0.0,
        screen_before_timestamp: Optional[float] = None,
        screen_after_timestamp: Optional[float] = None,
        expected_session: Optional[Dict[str, str]] = None,
        tolerance_seconds: float = 5.0,
    ) -> QualityGateEvaluation:
        """Evaluate task through all 6 mandatory lifecycle gates in deterministic sequence."""
        session_kwargs = {
            "run_id": run_id,
            "profile_id": profile_id,
            "device_serial": device_serial,
            "account_id": account_id,
            "script_id": script_id,
            "session_start_time": session_start_time,
        }

        try:
            # Stage 0: Session Identity Validation
            if expected_session:
                sess_ok, sess_msg = self.verify_session_binding(expected_session, session_kwargs)
                if not sess_ok:
                    return QualityGateEvaluation(
                        task_key=task_key,
                        stage=QualityGateStage.TASK_DISPATCHED,
                        verdict=QualityGateVerdict.NOT_VERIFIED,
                        is_pass=False,
                        summary=sess_msg,
                        rejection_reason=sess_msg,
                        **session_kwargs,
                    )

            # Replay & Freshness Protection
            if session_start_time > 0:
                if screen_before is not None:
                    fresh_b, msg_b = self.verify_screenshot_freshness(
                        screen_before_timestamp, session_start_time, tolerance_seconds
                    )
                    if not fresh_b:
                        return QualityGateEvaluation(
                            task_key=task_key,
                            stage=QualityGateStage.ACTION_EXECUTED,
                            verdict=QualityGateVerdict.ACTION_MISSING,
                            is_pass=False,
                            summary=msg_b,
                            rejection_reason=msg_b,
                            **session_kwargs,
                        )
                if screen_after is not None:
                    fresh_a, msg_a = self.verify_screenshot_freshness(
                        screen_after_timestamp, session_start_time, tolerance_seconds
                    )
                    if not fresh_a:
                        return QualityGateEvaluation(
                            task_key=task_key,
                            stage=QualityGateStage.ACTION_EXECUTED,
                            verdict=QualityGateVerdict.ACTION_MISSING,
                            is_pass=False,
                            summary=msg_a,
                            rejection_reason=msg_a,
                            **session_kwargs,
                        )

            # Stage 1: TASK_DISPATCHED
            if not is_dispatched:
                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=QualityGateStage.TASK_DISPATCHED,
                    verdict=QualityGateVerdict.NOT_VERIFIED,
                    is_pass=False,
                    summary=f"Task '{task_key}' has not been dispatched to executor.",
                    rejection_reason="Task not dispatched",
                    **session_kwargs,
                )

            # Stage 2: TASK_STARTED
            if not is_started:
                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=QualityGateStage.TASK_STARTED,
                    verdict=QualityGateVerdict.NOT_VERIFIED,
                    is_pass=False,
                    summary=f"Task '{task_key}' was dispatched but has not started execution.",
                    rejection_reason="Task dispatched but not started",
                    **session_kwargs,
                )

            # Stage 3: ENTRY_REACHED
            entry_ok, norm_entry, entry_err = self.verify_entry_reached(
                task_key, detected_entry_state, screen_before
            )
            if not entry_ok:
                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=QualityGateStage.ENTRY_REACHED,
                    verdict=QualityGateVerdict.ENTRY_FAILED,
                    is_pass=False,
                    summary=entry_err or f"Entry state not reached for '{task_key}'.",
                    entry_state=norm_entry,
                    rejection_reason=entry_err,
                    **session_kwargs,
                )

            # Stage 3.5: Handle Disabled / Skipped Tasks (clean non-touch bypass)
            is_skipped_task = (
                bool(business_metrics and (business_metrics.get("skipped") or business_metrics.get("status") == "SKIPPED_DISABLED"))
                or str(raw_result) == "SKIPPED_DISABLED"
            )
            if is_skipped_task:
                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=QualityGateStage.SKIPPED,
                    verdict=QualityGateVerdict.PASS,
                    is_pass=True,
                    summary=f"Task '{task_key}' is disabled and was cleanly skipped without execution (SKIPPED_DISABLED).",
                    entry_state=norm_entry,
                    pixel_delta=0.0,
                    action_evidence={"skipped": True, "screen_touches": 0, "reason": "SKIPPED_DISABLED"},
                    business_evidence={"skipped": True, "status": "SKIPPED_DISABLED"},
                    **session_kwargs,
                )

            # Stage 4: ACTION_EXECUTED
            act_ok, act_evidence, act_err = self.verify_action_executed(
                task_key=task_key,
                click_coords=click_coords,
                screen_before=screen_before,
                screen_after=screen_after,
                action_logs=action_logs,
                screen_shape=screen_shape,
                allow_log_only=allow_log_only,
            )
            pixel_delta = float(act_evidence.get("pixel_delta", 0.0))
            if not act_ok:
                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=QualityGateStage.ACTION_EXECUTED,
                    verdict=QualityGateVerdict.ACTION_MISSING,
                    is_pass=False,
                    summary=act_err or f"Action execution proof missing for '{task_key}'.",
                    entry_state=norm_entry,
                    pixel_delta=pixel_delta,
                    action_evidence=act_evidence,
                    rejection_reason=act_err,
                    **session_kwargs,
                )

            # Stage 5 & 6: BUSINESS_VERIFIED or SKIPPED / FAILED
            biz_verdict, biz_ok, biz_summary, biz_evidence = self.verify_business_result(
                task_key=task_key,
                raw_result=raw_result,
                business_metrics=business_metrics,
                error_code=error_code,
            )

            if biz_verdict == QualityGateVerdict.SKIPPED:
                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=QualityGateStage.SKIPPED,
                    verdict=QualityGateVerdict.SKIPPED,
                    is_pass=False,
                    summary=biz_summary,
                    entry_state=norm_entry,
                    pixel_delta=pixel_delta,
                    action_evidence=act_evidence,
                    business_evidence=biz_evidence,
                    rejection_reason="Device unsupported capability: SKIPPED (Never PASS)",
                    **session_kwargs,
                )

            if not biz_ok:
                fail_stage = QualityGateStage.ACTION_EXECUTED
                if biz_verdict == QualityGateVerdict.ENTRY_FAILED:
                    fail_stage = QualityGateStage.ENTRY_REACHED
                elif biz_verdict == QualityGateVerdict.FAIL:
                    fail_stage = QualityGateStage.FAILED

                return QualityGateEvaluation(
                    task_key=task_key,
                    stage=fail_stage,
                    verdict=biz_verdict,
                    is_pass=False,
                    summary=biz_summary,
                    entry_state=norm_entry,
                    pixel_delta=pixel_delta,
                    action_evidence=act_evidence,
                    business_evidence=biz_evidence,
                    rejection_reason=biz_summary,
                    **session_kwargs,
                )

            # Assign SKIPPED stage for disabled tasks
            target_stage = QualityGateStage.BUSINESS_VERIFIED
            if biz_evidence.get("status") == "SKIPPED_DISABLED" or biz_evidence.get("skipped") is True:
                target_stage = QualityGateStage.SKIPPED

            return QualityGateEvaluation(
                task_key=task_key,
                stage=target_stage,
                verdict=QualityGateVerdict.PASS,
                is_pass=True,
                summary=biz_summary,
                entry_state=norm_entry,
                pixel_delta=pixel_delta,
                action_evidence=act_evidence,
                business_evidence=biz_evidence,
                **session_kwargs,
            )

        except Exception as e:
            logger.exception("Quality gate evaluation unexpected failure for '%s': %s", task_key, e)
            return QualityGateEvaluation(
                task_key=task_key,
                stage=QualityGateStage.FAILED,
                verdict=QualityGateVerdict.FAIL,
                is_pass=False,
                summary=f"Quality gate internal execution error: {e}",
                rejection_reason=f"Quality gate error: {e}",
                **session_kwargs,
            )

    def validate_live_session(
        self,
        evaluations: Sequence[QualityGateEvaluation],
        required_tasks: Optional[Sequence[str]] = None,
        expected_session: Optional[Dict[str, str]] = None,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Validate an entire live test session across all evaluated tasks.
        Returns (all_passed, summary_message, manifest_data).
        Fails closed if any task failed, is missing, or does not match expected session.
        """
        eval_dicts = [e.to_dict() for e in evaluations]
        evaluated_keys = {e.task_key for e in evaluations}

        if expected_session:
            for ev in evaluations:
                sess_ok, sess_msg = self.verify_session_binding(
                    expected_session,
                    {
                        "run_id": ev.run_id,
                        "device_serial": ev.device_serial,
                        "profile_id": ev.profile_id,
                        "account_id": ev.account_id,
                        "script_id": ev.script_id,
                    },
                )
                if not sess_ok:
                    return False, f"Session binding failure in task '{ev.task_key}': {sess_msg}", {
                        "evaluations": eval_dicts,
                        "session_error": sess_msg,
                    }

        if required_tasks:
            missing = [t for t in required_tasks if t not in evaluated_keys]
            if missing:
                return False, f"Required tasks missing from evaluation: {missing}", {
                    "evaluations": eval_dicts,
                    "missing_tasks": missing,
                }

        if not evaluations:
            return False, "Empty evaluation list: no tasks were verified.", {"evaluations": []}

        failed = [e for e in evaluations if not e.is_pass or e.verdict != QualityGateVerdict.PASS]
        if failed:
            reasons = [f"{f.task_key}: {f.verdict.value} ({f.summary})" for f in failed]
            return False, f"Session rejected. Failed tasks: {'; '.join(reasons)}", {
                "evaluations": eval_dicts,
                "failed_tasks": [f.to_dict() for f in failed],
            }

        return True, "All session tasks verified with valid quality gate proofs.", {
            "evaluations": eval_dicts,
        }

    def save_verification_manifest(
        self,
        filepath: Union[str, Path],
        evaluations: Sequence[QualityGateEvaluation],
        session_meta: Optional[Dict[str, Any]] = None,
        required_tasks: Optional[Sequence[str]] = None,
    ) -> str:
        """Serialize structured verification manifest into JSON artifact."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        meta = dict(session_meta or {})
        meta.setdefault("timestamp", time.time())
        meta.setdefault("datetime", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(meta["timestamp"])))

        expected_sess = {
            k: str(v)
            for k, v in meta.items()
            if k in ("run_id", "profile_id", "device_serial", "account_id", "script_id")
        }
        all_pass, summary, report_data = self.validate_live_session(
            evaluations, required_tasks=required_tasks, expected_session=expected_sess if expected_sess else None
        )

        manifest = {
            "session_metadata": meta,
            "overall_passed": all_pass,
            "summary": summary,
            "evaluations": [e.to_dict() for e in evaluations],
        }

        with open(path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)

        return str(path)


# Top-level alias for convenience and ADR compatibility
QualityGateValidator = QualityGateEvaluator

