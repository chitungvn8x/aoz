"""Fail-closed live acceptance runner for CommanderSkillTask on Phone 07.

This script is intentionally pinned to Samsung Galaxy S10+ serial R58M3717TZZ.
It never permits Android BACK/ESC, rejects out-of-bounds normalized input, and
records every attempted interaction before delegating to PhoneFarmAdapter.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, TextIO

import cv2


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from commander_skill_task import (  # noqa: E402
    CommanderSkillConfig,
    CommanderSkillResult,
    CommanderSkillTask,
)
from entry_recovery import EntryRecovery, EntryState  # noqa: E402
from phone_farm_adapter import PhoneFarmAdapter  # noqa: E402


EXPECTED_SERIAL = "R58M3717TZZ"
EXPECTED_PACKAGE = "com.camelgames.aoz.vn"
EXPECTED_NORM_WIDTH = 400
EXPECTED_NORM_HEIGHT = 844
EXPECTED_SCALE = 0.370370

REPORT_DIR = ROOT / "reports" / "commander_skill_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_commander_skill_before.png"
AFTER_PATH = REPORT_DIR / "phone07_commander_skill_after.png"
TRACE_PATH = REPORT_DIR / "phone07_commander_skill_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_commander_skill_live.log"
ACCEPTANCE_PATH = REPORT_DIR / "phone07_commander_skill_acceptance.md"


class SafetyViolation(RuntimeError):
    """Raised when a governed live-device safety invariant is violated."""


class Tee:
    """Write runner output to both the terminal and the detailed log."""

    def __init__(self, *streams: TextIO):
        self.streams = streams

    def write(self, data: str) -> int:
        for stream in self.streams:
            stream.write(data)
            stream.flush()
        return len(data)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def sha256_file(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class AuditedPhoneFarmAdapter(PhoneFarmAdapter):
    """Phone adapter with mandatory fail-closed interaction auditing."""

    def __init__(self, serial: str):
        if str(serial).strip() != EXPECTED_SERIAL:
            raise SafetyViolation(
                f"SERIAL_MISMATCH: expected {EXPECTED_SERIAL}, got {serial!r}"
            )
        super().__init__(serial=serial, target_width=EXPECTED_NORM_WIDTH)
        self.audit_trace: List[Dict[str, Any]] = []
        self.safety_violations: List[str] = []

    def _call_chain(self) -> List[str]:
        return [frame.function for frame in inspect.stack()[2:10]]

    def _record(self, **entry: Any) -> Dict[str, Any]:
        item = {"timestamp_utc": utc_timestamp(), **entry}
        self.audit_trace.append(item)
        return item

    def _violate(self, message: str, entry: Dict[str, Any]) -> None:
        entry["status"] = "BLOCKED"
        entry["safety_violation"] = message
        self.safety_violations.append(message)
        raise SafetyViolation(message)

    def _validate_point(self, x: int, y: int, entry: Dict[str, Any]) -> None:
        width, height = self.get_normalized_dimensions()
        if not (0 <= x < width and 0 <= y < height):
            self._violate(
                f"OUT_OF_BOUNDS_CLICK: ({x}, {y}) outside {width}x{height}", entry
            )

    def click(self, norm_x: int, norm_y: int) -> None:
        x, y = int(norm_x), int(norm_y)
        chain = self._call_chain()
        latest = self._last_norm_screenshot
        screenshot_hash = (
            hashlib.sha256(latest.tobytes()).hexdigest() if latest is not None else None
        )
        entry = self._record(
            action="click",
            normalized={"x": x, "y": y},
            normalized_viewport={
                "width": self.get_normalized_dimensions()[0],
                "height": self.get_normalized_dimensions()[1],
            },
            source_call_chain=chain,
            evidence_frame_sha256=screenshot_hash,
            status="PENDING",
        )
        self._validate_point(x, y, entry)

        approved_click_contexts = {
            "run",                         # landmark-matched task targets
            "_dismiss_congratulations",   # confirmed success dialog only
            "_retract_drawer_via_island", # detected island or governed anchor
        }
        if not approved_click_contexts.intersection(chain):
            self._violate(
                "BLIND_CLICK_BLOCKED: click did not originate from an approved "
                f"landmark-governed task path; chain={chain!r}",
                entry,
            )

        # Entry recovery contains generic reward/neutral actions. They are not
        # part of this acceptance test and are forbidden as blind side effects.
        if "handle_login_reward_or_modal" in chain:
            self._violate(
                "BLIND_OR_OUT_OF_SCOPE_RECOVERY_CLICK_BLOCKED: "
                "Main City was not clean enough for passive entry",
                entry,
            )

        # Retraction must originate from a positively detected island frame or
        # use the explicitly governed anchor (40, 792).
        if "_retract_drawer_via_island" in chain:
            landmark_click = "click_box" in chain
            governed_anchor = (x, y) == (40, 792)
            if not (landmark_click or governed_anchor):
                self._violate(
                    f"INVALID_DRAWER_RETRACTION: ({x}, {y}) is neither an "
                    "island-landmark click nor governed anchor (40, 792)",
                    entry,
                )
            entry["drawer_retraction_evidence"] = (
                "main_city_island_landmark" if landmark_click else "anchor_40_792"
            )

        dev_x, dev_y = self.map_to_device(x, y)
        entry["device"] = {"x": dev_x, "y": dev_y}
        super().click(x, y)
        entry["status"] = "EXECUTED"

    def send_key(self, key: str) -> None:
        entry = self._record(action="send_key", key=str(key), status="PENDING")
        if str(key).upper() in {"{ESC}", "ESC", "{BACK}", "BACK"}:
            self._violate("BACK_ESC_FORBIDDEN: send_key was blocked", entry)
        super().send_key(key)
        entry["status"] = "EXECUTED"

    def android_keyevent(self, keycode: int) -> None:
        code = int(keycode)
        entry = self._record(action="android_keyevent", keycode=code, status="PENDING")
        if code == 4:
            self._violate("BACK_ESC_FORBIDDEN: Android KEYCODE_BACK was blocked", entry)
        super().android_keyevent(code)
        entry["status"] = "EXECUTED"

    def swipe(
        self,
        norm_x1: int,
        norm_y1: int,
        norm_x2: int,
        norm_y2: int,
        duration_ms: int = 500,
    ) -> None:
        points = [(int(norm_x1), int(norm_y1)), (int(norm_x2), int(norm_y2))]
        entry = self._record(
            action="swipe", normalized_points=points, duration_ms=int(duration_ms), status="PENDING"
        )
        for x, y in points:
            self._validate_point(x, y, entry)
        super().swipe(*points[0], *points[1], duration_ms=duration_ms)
        entry["status"] = "EXECUTED"


class FailClosedCommanderSkillTask(CommanderSkillTask):
    """Escalate a currency modal before any modal-dismissal click can occur."""

    def _check_diamond_or_recharge_prompt(self, screenshot: Any) -> bool:
        detected = super()._check_diamond_or_recharge_prompt(screenshot)
        if detected:
            entry = self.adapter._record(
                action="currency_prompt_detection",
                status="PENDING",
            )
            self.adapter._violate(
                "CURRENCY_PROMPT_ABORTED: diamond/gold/recharge modal detected; "
                "no confirmation or dismissal input was sent",
                entry,
            )
        return False


def save_png(path: Path, image: Any) -> None:
    if image is None or not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Failed to write screenshot: {path}")


def foreground_window(adapter: AuditedPhoneFarmAdapter) -> str:
    result = adapter._run_adb_cmd(
        ["shell", "dumpsys", "window"], timeout=12
    )
    text = result.stdout.decode("utf-8", errors="replace")
    if result.returncode != 0:
        error = result.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"Unable to query foreground window: {error}")
    focused_lines = [
        line.strip()
        for line in text.splitlines()
        if (
            "mCurrentFocus" in line
            or "mFocusedApp" in line
            or "mFocusedWindow" in line
            or "mTopActivityWindow" in line
        )
    ]
    focused = "\n".join(focused_lines)
    current_focus = [
        line.strip() for line in text.splitlines() if "mCurrentFocus=" in line
    ]
    active_focus = current_focus[-1] if current_focus else focused
    if EXPECTED_PACKAGE not in active_focus:
        raise SafetyViolation(
            f"FOREGROUND_PACKAGE_MISMATCH: expected {EXPECTED_PACKAGE}; "
            f"active focus was {active_focus!r}"
        )
    return focused


def verify_awake_and_unlocked(adapter: AuditedPhoneFarmAdapter) -> None:
    """Passively verify the user-supplied awake/unlocked precondition."""
    power = adapter._run_adb_cmd(["shell", "dumpsys", "power"], timeout=12)
    power_text = power.stdout.decode("utf-8", errors="replace")
    if power.returncode != 0:
        raise RuntimeError("Unable to query device power state")
    if "mWakefulness=Awake" not in power_text:
        entry = adapter._record(action="power_state_check", status="PENDING")
        adapter._violate("DEVICE_NOT_AWAKE: refusing to send wake or unlock input", entry)

    policy = adapter._run_adb_cmd(["shell", "dumpsys", "window", "policy"], timeout=12)
    policy_text = policy.stdout.decode("utf-8", errors="replace")
    if "showing=true" in policy_text and "showingAndNotOccluded=true" in policy_text:
        entry = adapter._record(action="keyguard_check", status="PENDING")
        adapter._violate("KEYGUARD_SHOWING: refusing to send unlock input", entry)


def fail_if_secure_keyguard(adapter: AuditedPhoneFarmAdapter) -> None:
    result = adapter._run_adb_cmd(["shell", "dumpsys", "window"], timeout=12)
    text = result.stdout.decode("utf-8", errors="replace")
    current_focus = [
        line.strip() for line in text.splitlines() if "mCurrentFocus=" in line
    ]
    active_focus = current_focus[-1] if current_focus else ""
    if "Bouncer" in active_focus:
        entry = adapter._record(
            action="secure_keyguard_check",
            active_focus=active_focus,
            status="PENDING",
        )
        adapter._violate(
            "SECURE_KEYGUARD_REQUIRES_CREDENTIAL: physical unlock required; "
            "no credential was attempted",
            entry,
        )


def write_trace(adapter: Optional[AuditedPhoneFarmAdapter], metadata: Dict[str, Any]) -> None:
    payload = {
        "schema_version": 1,
        "metadata": metadata,
        "safety_violations": adapter.safety_violations if adapter else [],
        "interactions": adapter.audit_trace if adapter else [],
    }
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_acceptance_report(data: Dict[str, Any]) -> None:
    passed = data.get("acceptance_status") == "PASS"
    result_detail = data.get("last_result") or {}
    clicks = data.get("executed_clicks", [])
    click_lines = [
        f"- `{item['normalized']['x']}, {item['normalized']['y']}` -> "
        f"`{item.get('device', {}).get('x')}, {item.get('device', {}).get('y')}`"
        + (
            f" ({item['drawer_retraction_evidence']})"
            if item.get("drawer_retraction_evidence")
            else ""
        )
        for item in clicks
    ] or ["- None"]
    violations = data.get("safety_violations", [])
    violation_lines = [f"- {item}" for item in violations] or ["- None"]

    foreground_verified = bool(data.get("foreground_evidence"))
    report = f"""# CommanderSkillTask Phone 07 Live Acceptance

## Verdict

- Acceptance: **{'PASS' if passed else 'FAILED / ABORTED'}**
- Terminal result: `{data.get('terminal_result')}`
- Process exit code: `{data.get('exit_code')}`
- Final detected state: `{data.get('final_state')}` (score `{data.get('final_state_score')}`)
- Account/device: Peach / Samsung Galaxy S10+ (`{EXPECTED_SERIAL}`)
- Foreground package verified: `{'YES - ' + EXPECTED_PACKAGE if foreground_verified else 'NO'}`
- Completed UTC: `{data.get('completed_utc')}`

## Evidence

- BEFORE: `{BEFORE_PATH.name}`
  - SHA-256: `{data.get('before_sha256')}`
- AFTER: `{AFTER_PATH.name}`
  - SHA-256: `{data.get('after_sha256')}`
- Normalized viewport: `{data.get('normalized_viewport')}`
- Adapter scale: `{data.get('scale')}`
- Audited interactions: `{data.get('interaction_count')}` total; `{len(clicks)}` executed clicks
- BACK/ESC executed: `0`

## Executed clicks

{chr(10).join(click_lines)}

## Safety violations

{chr(10).join(violation_lines)}

## Task result detail

```json
{json.dumps(result_detail, indent=2, ensure_ascii=False)}
```

## Runner exception

`{data.get('exception') or 'None'}`

The acceptance criterion is satisfied only when the task returns
`SKILL_ACTIVATED` or `SKILL_ON_COOLDOWN`, no safety violation occurs, and the
AFTER screenshot is positively detected as `MAIN_CITY`.
"""
    ACCEPTANCE_PATH.write_text(report, encoding="utf-8")


def run() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)
    # Prevent an aborted attempt from inheriting screenshot evidence from an
    # earlier run. These are the two exact runner-owned output targets only.
    for screenshot_path in (BEFORE_PATH, AFTER_PATH):
        if screenshot_path.exists():
            screenshot_path.unlink()

    adapter: Optional[AuditedPhoneFarmAdapter] = None
    task: Optional[CommanderSkillTask] = None
    terminal_result: Optional[str] = None
    final_state = EntryState.UNKNOWN
    final_score = 1.0
    before_hash: Optional[str] = None
    after_hash: Optional[str] = None
    foreground = ""
    caught_exception: Optional[str] = None
    exit_code = 2

    print(f"[{utc_timestamp()}] Starting Phone 07 CommanderSkill live acceptance")
    try:
        adapter = AuditedPhoneFarmAdapter(serial=EXPECTED_SERIAL)
        adapter.discover_port()
        fail_if_secure_keyguard(adapter)
        adapter.connect()

        if adapter.serial != EXPECTED_SERIAL:
            raise SafetyViolation("SERIAL_MISMATCH after adapter connection")
        width, height = adapter.get_normalized_dimensions()
        if (width, height) != (EXPECTED_NORM_WIDTH, EXPECTED_NORM_HEIGHT):
            raise SafetyViolation(
                f"VIEWPORT_MISMATCH: expected 400x844, got {width}x{height}"
            )
        if abs(adapter.get_scale() - EXPECTED_SCALE) > 0.000001:
            raise SafetyViolation(
                f"SCALE_MISMATCH: expected {EXPECTED_SCALE}, got {adapter.get_scale():.6f}"
            )

        verify_awake_and_unlocked(adapter)
        fail_if_secure_keyguard(adapter)
        foreground = foreground_window(adapter)
        print(f"Foreground verified: {foreground}")

        before = adapter.capture()
        save_png(BEFORE_PATH, before)
        before_hash = sha256_file(BEFORE_PATH)
        preflight_recovery = EntryRecovery(adapter=adapter, pattern_dir="patterns")
        initial_state, initial_score = preflight_recovery.detect_state(before)
        print(f"BEFORE saved: {BEFORE_PATH} sha256={before_hash}")
        print(f"Initial state: {initial_state.value} score={initial_score:.6f}")
        if initial_state != EntryState.MAIN_CITY:
            raise SafetyViolation(
                f"INITIAL_STATE_NOT_MAIN_CITY: {initial_state.value}; refusing recovery clicks"
            )

        def on_progress(step: str, message: str) -> None:
            print(f"TASK [{step}] {message}")

        task = FailClosedCommanderSkillTask(
            adapter=adapter,
            config=CommanderSkillConfig(),
            on_progress=on_progress,
        )
        result = task.run()
        terminal_result = result.value
        print(f"Task terminal result: {terminal_result}")

    except Exception as exc:
        caught_exception = f"{type(exc).__name__}: {exc}"
        print(f"RUNNER ABORT: {caught_exception}")
        traceback.print_exc()
    finally:
        if adapter is not None and adapter.raw_width is not None:
            try:
                after = adapter.capture()
                save_png(AFTER_PATH, after)
                after_hash = sha256_file(AFTER_PATH)
                detector = task.entry_recovery if task is not None else EntryRecovery(
                    adapter=adapter, pattern_dir="patterns"
                )
                final_state, final_score = detector.detect_state(after)
                print(f"AFTER saved: {AFTER_PATH} sha256={after_hash}")
                print(f"Final state: {final_state.value} score={final_score:.6f}")
            except Exception as exc:
                after_error = f"AFTER_CAPTURE_FAILED: {type(exc).__name__}: {exc}"
                caught_exception = f"{caught_exception}; {after_error}" if caught_exception else after_error
                print(after_error)

        successful_result = terminal_result in {
            CommanderSkillResult.SKILL_ACTIVATED.value,
            CommanderSkillResult.SKILL_ON_COOLDOWN.value,
        }
        no_violations = adapter is not None and not adapter.safety_violations
        pass_acceptance = (
            successful_result
            and no_violations
            and final_state == EntryState.MAIN_CITY
            and before_hash is not None
            and after_hash is not None
            and caught_exception is None
        )
        exit_code = 0 if pass_acceptance else (3 if adapter and adapter.safety_violations else 2)

        last_result = task.last_result().as_dict() if task and task.last_result() else None
        interactions = adapter.audit_trace if adapter else []
        executed_clicks = [
            item for item in interactions
            if item.get("action") == "click" and item.get("status") == "EXECUTED"
        ]
        metadata = {
            "serial": EXPECTED_SERIAL,
            "account": "Peach",
            "package": EXPECTED_PACKAGE,
            "foreground_evidence": foreground,
            "normalized_viewport": (
                list(adapter.get_normalized_dimensions())
                if adapter and adapter.norm_height is not None
                else None
            ),
            "scale": adapter.get_scale() if adapter and adapter.raw_width is not None else None,
            "terminal_result": terminal_result,
            "final_state": final_state.value,
            "final_state_score": final_score,
            "acceptance_status": "PASS" if pass_acceptance else "FAILED / ABORTED",
        }
        write_trace(adapter, metadata)
        report_data = {
            **metadata,
            "exit_code": exit_code,
            "completed_utc": utc_timestamp(),
            "before_sha256": before_hash,
            "after_sha256": after_hash,
            "interaction_count": len(interactions),
            "executed_clicks": executed_clicks,
            "safety_violations": adapter.safety_violations if adapter else [],
            "last_result": last_result,
            "exception": caught_exception,
        }
        write_acceptance_report(report_data)
        print(f"Acceptance: {metadata['acceptance_status']} (exit={exit_code})")
        print(f"Trace: {TRACE_PATH}")
        print(f"Report: {ACCEPTANCE_PATH}")

    return exit_code


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    original_stdout, original_stderr = sys.stdout, sys.stderr
    with LOG_PATH.open("w", encoding="utf-8", buffering=1) as log_handle:
        sys.stdout = Tee(original_stdout, log_handle)
        sys.stderr = Tee(original_stderr, log_handle)
        try:
            return run()
        finally:
            sys.stdout = original_stdout
            sys.stderr = original_stderr


if __name__ == "__main__":
    raise SystemExit(main())
