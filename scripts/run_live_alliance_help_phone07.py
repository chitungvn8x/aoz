"""Fail-closed live acceptance runner for AllianceHelpTask on Phone 07.

This runner is intentionally device-specific.  It permits only a detector-gated
Alliance Help badge tap and blocks every key event, swipe, text action, and
unrecognised click.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from pathlib import Path
import sys
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Optional, TextIO

import cv2


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from alliance_help_task import (  # noqa: E402
    AllianceHelpConfig,
    AllianceHelpResult,
    AllianceHelpState,
    AllianceHelpTask,
)
from entry_recovery import EntryRecovery, EntryState  # noqa: E402
from phone_farm_adapter import PhoneFarmAdapter  # noqa: E402
from roi_adapter import AnchorType, adapt_box_pixel  # noqa: E402


EXPECTED_SERIAL = "R58M3717TZZ"
EXPECTED_PACKAGE = "com.camelgames.aoz.vn"
EXPECTED_WIDTH = 400
EXPECTED_HEIGHT = 844
ACCOUNT = "Peach"
REPORT_DIR = REPO_ROOT / "reports" / "alliance_help_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_alliance_help_before.png"
AFTER_PATH = REPORT_DIR / "phone07_alliance_help_after.png"
TRACE_PATH = REPORT_DIR / "phone07_alliance_help_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_alliance_help_live.log"
REPORT_PATH = REPORT_DIR / "phone07_alliance_help_acceptance.md"


class SafetyViolation(RuntimeError):
    """Raised immediately when an operation is not explicitly permitted."""


class Tee:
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


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha256_file(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_png(path: Path, image: Any) -> None:
    if image is None or not hasattr(image, "shape"):
        raise RuntimeError(f"Cannot save invalid screenshot to {path}")
    ok = cv2.imwrite(str(path), image)
    if not ok:
        raise RuntimeError(f"cv2.imwrite failed for {path}")


class AuditedAdapter:
    """Narrow, audited facade over PhoneFarmAdapter.

    A badge click is armed by AllianceHelpTask's transition into CLICKING_HELP.
    The arm is single-use and its coordinate must remain inside the task's
    bottom-anchored badge search ROI.  All other mutations fail closed.
    """

    def __init__(self, delegate: PhoneFarmAdapter):
        self._delegate = delegate
        self.serial = delegate.serial
        self.click_trace: list[dict[str, Any]] = []
        self.blocked_operations: list[dict[str, Any]] = []
        self._help_click_armed = False

    def arm_help_click(self) -> None:
        self._help_click_armed = True
        print("[SAFETY] Armed one detector-gated Alliance Help badge click")

    def capture(self):
        return self._delegate.capture()

    def capture_game_area(self):
        return self.capture()

    def capture_screenshot(self):
        return self.capture()

    def get_scale(self):
        return self._delegate.get_scale()

    def get_normalized_dimensions(self):
        return self._delegate.get_normalized_dimensions()

    def get_device_dimensions(self):
        return self._delegate.get_device_dimensions()

    @property
    def device_type(self):
        return self._delegate.device_type

    def _block(self, operation: str, detail: Any) -> None:
        event = {
            "timestamp_utc": utc_now(),
            "operation": operation,
            "detail": detail,
            "allowed": False,
        }
        self.blocked_operations.append(event)
        raise SafetyViolation(f"Blocked unsafe operation {operation}: {detail}")

    def click(self, norm_x: int, norm_y: int) -> None:
        width, height = self.get_normalized_dimensions()
        x, y = int(norm_x), int(norm_y)
        entry = {
            "timestamp_utc": utc_now(),
            "normalized": {"x": x, "y": y, "viewport": [width, height]},
            "allowed": False,
            "reason": None,
        }

        if not (0 <= x < width and 0 <= y < height):
            entry["reason"] = "out_of_normalized_bounds"
            self.click_trace.append(entry)
            self._block("click", entry)

        if not self._help_click_armed:
            entry["reason"] = "click_not_detector_gated"
            self.click_trace.append(entry)
            self._block("click", entry)

        (x1, y1), (x2, y2) = adapt_box_pixel(
            AllianceHelpTask.DEFAULT_REF_BOX,
            width,
            height,
            anchor=AnchorType.BOTTOM,
        )
        # Production detection uses this exact 15 px padded ROI.
        safe_box = [max(0, x1 - 15), max(0, y1 - 15), min(width, x2 + 15), min(height, y2 + 15)]
        entry["detector_roi"] = safe_box
        if not (safe_box[0] <= x < safe_box[2] and safe_box[1] <= y < safe_box[3]):
            self._help_click_armed = False
            entry["reason"] = "outside_alliance_help_detector_roi"
            self.click_trace.append(entry)
            self._block("click", entry)

        self._help_click_armed = False
        dev_x, dev_y = self._delegate.map_to_device(x, y)
        entry.update(
            {
                "allowed": True,
                "reason": "alliance_help_badge_detector_gated",
                "device": {"x": dev_x, "y": dev_y},
            }
        )
        self.click_trace.append(entry)
        print(f"[AUDIT] Allowed badge click norm=({x}, {y}) device=({dev_x}, {dev_y})")
        self._delegate.click(x, y)

    def send_key(self, key: str) -> None:
        self._block("send_key", key)

    def android_keyevent(self, keycode: int) -> None:
        label = "BACK/ESC" if int(keycode) == 4 else str(keycode)
        self._block("android_keyevent", label)

    def swipe(self, *args, **kwargs) -> None:
        self._block("swipe", {"args": args, "kwargs": kwargs})

    def input_text(self, text: str) -> None:
        self._block("input_text", "redacted")

    def android_input_text(self, text: str) -> None:
        self._block("android_input_text", "redacted")

    def android_long_press(self, *args, **kwargs) -> None:
        self._block("android_long_press", {"args": args, "kwargs": kwargs})


class FailClosedEntryRecovery(EntryRecovery):
    """Entry detector that never performs task-level recovery mutations."""

    PHONE07_CITY_THRESHOLD = 0.40

    def detect_state(self, screenshot):
        state, score = super().detect_state(screenshot)
        if state is not EntryState.UNKNOWN or screenshot is None:
            return state, score

        # Phone 07 uses a newer city-island skin than the legacy Gather crop.
        # Keep the production detector authoritative, then apply the same
        # landmark with correct bottom anchoring and BGR/RGB tolerance.  The
        # 0.40 ceiling admits the observed Phone 07 city score (~0.33) while
        # rejecting repository world-map evidence (~0.565).
        frame = self.frames.get("main_city_map_menu")
        if frame is None or frame.pattern is None:
            return state, score
        height, width = screenshot.shape[:2]
        (x1, y1), (x2, y2) = adapt_box_pixel(
            frame.ref_box,
            width,
            height,
            anchor=AnchorType.BOTTOM,
        )
        roi = screenshot[y1:y2, x1:x2]
        if roi.size == 0:
            return state, score
        pattern_height, pattern_width = frame.pattern.shape[:2]
        if roi.shape[:2] != (pattern_height, pattern_width):
            roi = cv2.resize(roi, (pattern_width, pattern_height), interpolation=cv2.INTER_AREA)
        candidates = (roi, cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))
        phone_score = min(
            float(cv2.matchTemplate(candidate, frame.pattern, cv2.TM_SQDIFF_NORMED).min())
            for candidate in candidates
        )
        print(
            f"[DETECT] Phone 07 bottom-anchored MAIN_CITY landmark score={phone_score:.6f} "
            f"(threshold={self.PHONE07_CITY_THRESHOLD:.2f})"
        )
        if phone_score <= self.PHONE07_CITY_THRESHOLD:
            return EntryState.MAIN_CITY, phone_score
        return state, score

    def ensure_entry_state(
        self,
        target_state: EntryState = EntryState.MAIN_CITY,
        max_attempts: int = 8,
        allow_esc: bool = False,
    ):
        screenshot = self.capture_screenshot()
        state, score = self.detect_state(screenshot)
        print(f"[SAFETY] Entry state={state.value}, score={score:.6f}")
        if target_state is not EntryState.MAIN_CITY:
            raise SafetyViolation(f"Unsupported target state: {target_state.value}")
        if state is not EntryState.MAIN_CITY:
            raise SafetyViolation(
                f"Fail-closed: expected MAIN_CITY, detected {state.value}; no recovery click or key sent"
            )
        return True, state

    def handle_login_reward_or_modal(self, screenshot, allow_esc: bool = False) -> bool:
        # Reward claiming and neutral dismissal coordinates are outside this
        # acceptance test's authorised action set.
        return False

    def find_close_x_button(self, screenshot, threshold: float = 0.12, **kwargs):
        pos = super().find_close_x_button(screenshot, threshold=threshold, **kwargs)
        if pos is not None:
            raise SafetyViolation(
                f"Fail-closed: detected overlay close target at {pos}; acceptance permits only help badge clicks"
            )
        return None

    def click(self, x: int, y: int) -> None:
        raise SafetyViolation(f"Entry recovery click blocked at ({x}, {y})")

    def press_esc(self) -> None:
        raise SafetyViolation("BACK/ESC blocked by Drawer Retraction Rule")


def foreground_window(adapter: PhoneFarmAdapter) -> str:
    evidence: list[str] = []
    checks = (
        (["shell", "dumpsys", "window"], ("mCurrentFocus", "mFocusedApp", "mFocusedWindow")),
        (["shell", "dumpsys", "activity", "activities"], ("mResumedActivity", "ResumedActivity")),
    )
    errors: list[str] = []
    for command, markers in checks:
        result = adapter._run_adb_cmd(command, timeout=8)
        if result.returncode != 0:
            errors.append(result.stderr.decode("utf-8", errors="replace"))
            continue
        output = result.stdout.decode("utf-8", errors="replace")
        lines = [
            line.strip()
            for line in output.splitlines()
            if any(marker in line for marker in markers)
        ]
        evidence.extend(lines)
        if any(EXPECTED_PACKAGE in line for line in lines):
            return "\n".join(evidence)
    if errors and not evidence:
        raise RuntimeError(f"Unable to inspect foreground window: {'; '.join(errors)}")
    return "\n".join(evidence)


def write_trace(adapter: Optional[AuditedAdapter], metadata: dict[str, Any]) -> None:
    payload = {
        "schema_version": 1,
        "device": {"serial": EXPECTED_SERIAL, "account": ACCOUNT},
        "policy": {
            "back_esc_budget": 0,
            "swipe_budget": 0,
            "resource_spend_budget": 0,
            "permitted_click": "detector-gated alliance help badge only",
        },
        "clicks": adapter.click_trace if adapter else [],
        "blocked_operations": adapter.blocked_operations if adapter else [],
        "metadata": metadata,
    }
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_report(data: dict[str, Any]) -> None:
    passed = bool(data.get("passed"))
    status = "PASS" if passed else "FAIL"
    actions = data.get("actions", [])
    action_lines = "\n".join(f"- {item}" for item in actions) or "- None"
    body = f"""# AllianceHelpTask Phone 07 Live Acceptance

**Verdict:** {status}

## Execution

- Device: Phone 07 — Samsung Galaxy S10+ (SM-G975U1)
- Serial: `{EXPECTED_SERIAL}`
- Account: `{ACCOUNT}`
- Foreground package required: `{EXPECTED_PACKAGE}`
- Started (UTC): `{data.get('started_utc')}`
- Finished (UTC): `{data.get('finished_utc')}`
- Runner exit code: `{data.get('exit_code')}`
- Task result: `{data.get('result')}`
- Task lifecycle: `{data.get('lifecycle')}`
- Final entry state: `{data.get('final_state')}`
- Final state score: `{data.get('final_score')}`
- Audited clicks: `{data.get('click_count', 0)}`
- Blocked operations: `{data.get('blocked_count', 0)}`

## Evidence

- BEFORE: `{BEFORE_PATH.name}`
- BEFORE SHA-256: `{data.get('before_sha256')}`
- AFTER: `{AFTER_PATH.name}`
- AFTER SHA-256: `{data.get('after_sha256')}`
- Click trace: `{TRACE_PATH.name}`
- Detailed log: `{LOG_PATH.name}`

## Actions

{action_lines}

## Safety outcome

- BACK/ESC sent: **0**
- Swipes sent: **0**
- Gold spent: **0**
- Diamonds spent: **0**
- Bag resources spent: **0**
- Failure detail: `{data.get('error') or 'None'}`
"""
    REPORT_PATH.write_text(body, encoding="utf-8")


def execute() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    run: dict[str, Any] = {
        "started_utc": utc_now(),
        "finished_utc": None,
        "passed": False,
        "exit_code": 1,
        "result": None,
        "lifecycle": None,
        "final_state": None,
        "final_score": None,
        "before_sha256": None,
        "after_sha256": None,
        "click_count": 0,
        "blocked_count": 0,
        "actions": [],
        "error": None,
    }
    audited: Optional[AuditedAdapter] = None
    task: Optional[AllianceHelpTask] = None
    recovery: Optional[FailClosedEntryRecovery] = None
    before_saved = False

    with LOG_PATH.open("w", encoding="utf-8", buffering=1) as log_handle:
        tee_out = Tee(sys.stdout, log_handle)
        tee_err = Tee(sys.stderr, log_handle)
        with contextlib.redirect_stdout(tee_out), contextlib.redirect_stderr(tee_err):
            try:
                print(f"[START] AllianceHelpTask live acceptance at {run['started_utc']}")
                base = PhoneFarmAdapter(serial=EXPECTED_SERIAL)
                if base.serial != EXPECTED_SERIAL:
                    raise SafetyViolation(f"Serial mismatch: {base.serial}")
                base.connect()
                if base.serial != EXPECTED_SERIAL:
                    raise SafetyViolation(f"Connected serial mismatch: {base.serial}")
                run["actions"].append(f"Connected PhoneFarmAdapter to serial {base.serial}.")

                width, height = base.get_normalized_dimensions()
                print(
                    f"[VERIFY] viewport={width}x{height}, scale={base.get_scale():.9f}, "
                    f"raw={base.get_device_dimensions()}"
                )
                if (width, height) != (EXPECTED_WIDTH, EXPECTED_HEIGHT):
                    raise SafetyViolation(
                        f"Unexpected normalized viewport {width}x{height}; expected "
                        f"{EXPECTED_WIDTH}x{EXPECTED_HEIGHT}"
                    )

                focus = foreground_window(base)
                print(f"[VERIFY] Foreground window:\n{focus}")
                if EXPECTED_PACKAGE not in focus:
                    raise SafetyViolation(
                        f"Foreground verification failed; {EXPECTED_PACKAGE} absent from focus lines"
                    )
                run["actions"].append(f"Verified foreground package {EXPECTED_PACKAGE}.")

                audited = AuditedAdapter(base)
                recovery = FailClosedEntryRecovery(
                    adapter=audited,
                    pattern_dir=str(REPO_ROOT / "patterns"),
                    sleep_fn=time.sleep,
                )

                before = audited.capture()
                save_png(BEFORE_PATH, before)
                before_saved = True
                run["before_sha256"] = sha256_file(BEFORE_PATH)
                run["actions"].append("Captured BEFORE screenshot.")

                initial_state, initial_score = recovery.detect_state(before)
                print(f"[VERIFY] Initial state={initial_state.value}, score={initial_score:.6f}")
                if initial_state is not EntryState.MAIN_CITY:
                    raise SafetyViolation(
                        f"Initial post-condition prerequisite failed: {initial_state.value}"
                    )

                def on_state_change(old_state, new_state):
                    print(f"[STATE] {old_state.value} -> {new_state.value}")
                    if new_state is AllianceHelpState.CLICKING_HELP:
                        audited.arm_help_click()

                def on_progress(step, message):
                    print(f"[PROGRESS] {step}: {message}")

                config = AllianceHelpConfig()
                task = AllianceHelpTask(
                    adapter=audited,
                    config=config,
                    entry_recovery=recovery,
                    on_state_change=on_state_change,
                    on_progress=on_progress,
                )
                result = task.run()
                run["result"] = result.value
                status = task.status()
                run["lifecycle"] = status.get("lifecycle")
                print(f"[RESULT] task={result.value}, lifecycle={run['lifecycle']}")

                success_results = {
                    AllianceHelpResult.ALL_HELPED,
                    AllianceHelpResult.HELP_SENT,
                    AllianceHelpResult.NO_HELP_NEEDED,
                }
                if result not in success_results:
                    raise RuntimeError(f"Non-acceptance terminal task result: {result.value}")
                if result is AllianceHelpResult.NO_HELP_NEEDED:
                    run["actions"].append("Badge absent; task returned NO_HELP_NEEDED without clicking.")
                else:
                    run["actions"].append(
                        f"Badge present; detector-gated help click completed with {result.value}."
                    )

            except Exception as exc:
                run["error"] = f"{type(exc).__name__}: {exc}"
                print(f"[FAIL] {run['error']}")
                traceback.print_exc()
            finally:
                if audited is not None:
                    try:
                        after = audited.capture()
                        save_png(AFTER_PATH, after)
                        run["after_sha256"] = sha256_file(AFTER_PATH)
                        run["actions"].append("Captured AFTER screenshot.")
                        if recovery is not None:
                            final_state, final_score = recovery.detect_state(after)
                            run["final_state"] = final_state.value
                            run["final_score"] = round(float(final_score), 6)
                            print(
                                f"[POST] Final state={final_state.value}, "
                                f"score={final_score:.6f}"
                            )
                    except Exception as after_exc:
                        detail = f"AFTER capture/post-condition failed: {type(after_exc).__name__}: {after_exc}"
                        run["error"] = f"{run['error']}; {detail}" if run["error"] else detail
                        print(f"[FAIL] {detail}")

                run["before_sha256"] = run["before_sha256"] or (
                    sha256_file(BEFORE_PATH) if before_saved else None
                )
                run["after_sha256"] = run["after_sha256"] or sha256_file(AFTER_PATH)
                run["click_count"] = len(audited.click_trace) if audited else 0
                run["blocked_count"] = len(audited.blocked_operations) if audited else 0
                accepted_result = run["result"] in {
                    AllianceHelpResult.ALL_HELPED.value,
                    AllianceHelpResult.HELP_SENT.value,
                    AllianceHelpResult.NO_HELP_NEEDED.value,
                }
                run["passed"] = bool(
                    accepted_result
                    and run["final_state"] == EntryState.MAIN_CITY.value
                    and run["blocked_count"] == 0
                    and run["error"] is None
                    and run["before_sha256"]
                    and run["after_sha256"]
                )
                run["exit_code"] = 0 if run["passed"] else 1
                run["finished_utc"] = utc_now()
                write_trace(audited, run)
                write_report(run)
                print(
                    f"[DONE] verdict={'PASS' if run['passed'] else 'FAIL'}, "
                    f"exit_code={run['exit_code']}, before_sha256={run['before_sha256']}, "
                    f"after_sha256={run['after_sha256']}"
                )

    return int(run["exit_code"])


if __name__ == "__main__":
    raise SystemExit(execute())
