"""Fail-closed live acceptance runner for AllianceTechTask on Phone 07."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

import cv2


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alliance_tech_task import (  # noqa: E402
    AllianceTechConfig,
    AllianceTechResult,
    AllianceTechState,
    AllianceTechTask,
)
from entry_recovery import EntryRecovery, EntryState  # noqa: E402
from phone_farm_adapter import PhoneFarmAdapter  # noqa: E402
from roi_adapter import adapt_box_pixel, get_anchor_for_frame  # noqa: E402


SERIAL = "R58M3717TZZ"
PACKAGE = "com.camelgames.aoz.vn"
EXPECTED_WIDTH = 400
EXPECTED_HEIGHT = 844
REPORT_DIR = ROOT / "reports" / "alliance_tech_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_alliance_tech_before.png"
AFTER_PATH = REPORT_DIR / "phone07_alliance_tech_after.png"
TRACE_PATH = REPORT_DIR / "phone07_alliance_tech_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_alliance_tech_live.log"
REPORT_PATH = REPORT_DIR / "phone07_alliance_tech_acceptance.md"
DRAWER_DIAGNOSTIC_PATH = REPORT_DIR / "phone07_alliance_tech_drawer_diagnostic.png"
DETAIL_DIAGNOSTIC_PATH = REPORT_DIR / "phone07_alliance_tech_detail_diagnostic.png"


class Tee:
    def __init__(self, *streams: Any) -> None:
        self.streams = streams

    def write(self, data: str) -> int:
        for stream in self.streams:
            stream.write(data)
            stream.flush()
        return len(data)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


class AuditedPhoneFarmAdapter:
    """Guard and record every input sent to the physical phone."""

    CLICKABLE_TEMPLATES = (
        "frame_quick_menu_arrow",
        "slot_alliance_donation",
        "icon_tech_recommended_star",
        "top_item_donation_tech",
        "btn_alliance_donate_blue",
        "btn_quick_donate_confirm_green",
        "frame_main_city_island",
    )
    BACK_FORBIDDEN_STATES = {
        AllianceTechState.UNKNOWN,
        AllianceTechState.ENTRY,
        AllianceTechState.MAIN_CITY,
        AllianceTechState.QUICK_MENU_OPEN,
        AllianceTechState.COMPLETE,
        AllianceTechState.FAILED,
    }

    def __init__(self, serial: str) -> None:
        if serial != SERIAL:
            raise RuntimeError(f"Refusing unexpected serial {serial!r}; expected {SERIAL!r}")
        self.serial = serial
        self.inner = PhoneFarmAdapter(serial=serial)
        self.trace: List[Dict[str, Any]] = []
        self.violations: List[str] = []
        self.task: Optional[AllianceTechTask] = None
        self.allowed_regions: List[Tuple[str, Tuple[int, int, int, int]]] = []
        self.alliance_capture_count = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def attach_task(self, task: AllianceTechTask) -> None:
        self.task = task
        width, height = self.get_normalized_dimensions()
        if (width, height) != (EXPECTED_WIDTH, EXPECTED_HEIGHT):
            raise RuntimeError(
                f"Unexpected normalized viewport {width}x{height}; "
                f"expected {EXPECTED_WIDTH}x{EXPECTED_HEIGHT}"
            )
        regions: List[Tuple[str, Tuple[int, int, int, int]]] = []
        for name in self.CLICKABLE_TEMPLATES:
            template = task.templates.get(name)
            if template is None or template.click_box is None:
                raise RuntimeError(f"Missing audited click box for {name}")
            ((x1, y1), (x2, y2)) = adapt_box_pixel(
                template.click_box,
                width,
                height,
                anchor=get_anchor_for_frame(name, template.click_box),
            )
            pad = 45
            regions.append((name, (
                max(0, x1 - pad), max(0, y1 - pad),
                min(width, x2 + pad), min(height, y2 + pad),
            )))
        self.allowed_regions = regions

    def _state(self) -> str:
        return self.task._state.value if self.task is not None else "PRE_FLIGHT"

    def _record(self, event: Dict[str, Any]) -> None:
        event = {"sequence": len(self.trace) + 1, "timestamp": time.time(), **event}
        self.trace.append(event)
        logging.info("AUDIT %s", json.dumps(event, ensure_ascii=False, sort_keys=True))

    def click(self, norm_x: int, norm_y: int) -> None:
        width, height = self.get_normalized_dimensions()
        x, y = int(norm_x), int(norm_y)
        if not (0 <= x < width and 0 <= y < height):
            message = f"Rejected out-of-bounds click ({x}, {y}) for {width}x{height}"
            self.violations.append(message)
            raise RuntimeError(message)

        matches = [
            name for name, (x1, y1, x2, y2) in self.allowed_regions
            if x1 <= x < x2 and y1 <= y < y2
        ]
        if not matches:
            message = f"Rejected unaudited/blind click ({x}, {y}) in state {self._state()}"
            self.violations.append(message)
            raise RuntimeError(message)

        self._record({
            "type": "click",
            "normalized": {"x": x, "y": y, "width": width, "height": height},
            "authorized_by": matches,
            "task_state": self._state(),
        })
        self.inner.click(x, y)

    def capture(self) -> Any:
        image = self.inner.capture()
        if self._state() == AllianceTechState.QUICK_MENU_OPEN.value:
            cv2.imwrite(str(DRAWER_DIAGNOSTIC_PATH), image)
        elif self._state() == AllianceTechState.ALLIANCE_TECH_SCREEN.value:
            self.alliance_capture_count += 1
            cv2.imwrite(
                str(REPORT_DIR / f"phone07_alliance_tech_screen_{self.alliance_capture_count:02d}.png"),
                image,
            )
            cv2.imwrite(str(DETAIL_DIAGNOSTIC_PATH), image)
        return image

    def capture_screenshot(self) -> Any:
        return self.capture()

    def capture_game_area(self) -> Any:
        return self.capture()

    def android_keyevent(self, keycode: int) -> None:
        code = int(keycode)
        state = self.task._state if self.task is not None else AllianceTechState.UNKNOWN
        if code != 4:
            message = f"Rejected non-BACK keyevent {code}"
            self.violations.append(message)
            raise RuntimeError(message)
        if state in self.BACK_FORBIDDEN_STATES:
            message = f"Rejected BACK/ESC in protected state {state.value}"
            self.violations.append(message)
            raise RuntimeError(message)
        self._record({"type": "keyevent", "keycode": code, "task_state": state.value})
        self.inner.android_keyevent(code)

    def send_key(self, key: str) -> None:
        if key not in ("{ESC}", "esc"):
            raise RuntimeError(f"Rejected key {key!r}")
        self.android_keyevent(4)

    def press_key(self, key: str) -> None:
        self.send_key(key)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def adb_text(adapter: AuditedPhoneFarmAdapter, args: List[str]) -> str:
    result = adapter.inner._run_adb_cmd(args, timeout=10)
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"ADB command failed {args}: {stderr.strip()}")
    return result.stdout.decode("utf-8", errors="replace")


def foreground_dump(adapter: AuditedPhoneFarmAdapter) -> str:
    window_dump = adb_text(adapter, ["shell", "dumpsys", "window"])
    activity_dump = adb_text(adapter, ["shell", "dumpsys", "activity", "activities"])
    return window_dump + "\n" + activity_dump


def foreground_verified(adapter: AuditedPhoneFarmAdapter) -> bool:
    dump = foreground_dump(adapter)
    focus_lines = [
        line.strip() for line in dump.splitlines()
        if (
            "mCurrentFocus" in line
            or "mFocusedApp" in line
            or "mResumedActivity" in line
            or "ResumedActivity" in line
        )
    ]
    logging.info("Foreground evidence: %s", " | ".join(focus_lines[:6]))
    return any(PACKAGE in line for line in focus_lines)


def save_png(path: Path, image: Any) -> None:
    if image is None or image.shape[:2] != (EXPECTED_HEIGHT, EXPECTED_WIDTH):
        shape = None if image is None else image.shape
        raise RuntimeError(f"Invalid screenshot for {path.name}: shape={shape}")
    if not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Failed to save screenshot {path}")


def write_trace(adapter: Optional[AuditedPhoneFarmAdapter]) -> None:
    payload = {
        "serial": SERIAL,
        "account": "Peach",
        "normalized_viewport": {"width": EXPECTED_WIDTH, "height": EXPECTED_HEIGHT},
        "events": adapter.trace if adapter else [],
        "violations": adapter.violations if adapter else [],
    }
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_report(context: Dict[str, Any]) -> None:
    payload = context.get("payload") or {}
    checks = context.get("checks", {})
    lines = [
        "# AllianceTechTask Live Acceptance — Phone 07",
        "",
        f"- Device: Samsung Galaxy S10+ (SM-G975U1), `{SERIAL}`",
        "- Account: Peach (alliance VNM)",
        f"- Result: **{context.get('result', 'NOT_RUN')}**",
        f"- Exit code: **{context.get('exit_code', 1)}**",
        f"- Started: {context.get('started', '')}",
        f"- Finished: {context.get('finished', '')}",
        "",
        "## Acceptance checks",
        "",
    ]
    for name, passed in checks.items():
        lines.append(f"- {'PASS' if passed else 'FAIL'} — {name}")
    lines.extend([
        "",
        "## Task outcome",
        "",
        f"- Donations recorded: {payload.get('chances_donated', 0)}",
        f"- Target: {payload.get('target_type')}",
        f"- Quick donate accepted: {payload.get('quick_donate_accepted', False)}",
        f"- Cooldown reached: {payload.get('cooldown_reached', False)}",
        f"- Final task state: {payload.get('state')}",
        f"- Error: {payload.get('error')}",
        "",
        "## Evidence",
        "",
        f"- BEFORE SHA-256: `{context.get('before_sha256', 'unavailable')}`",
        f"- AFTER SHA-256: `{context.get('after_sha256', 'unavailable')}`",
        f"- Audited input events: {context.get('trace_count', 0)}",
        f"- Safety violations: {context.get('violation_count', 0)}",
        "- Files: `phone07_alliance_tech_before.png`, `phone07_alliance_tech_after.png`, "
        "`phone07_alliance_tech_click_trace.json`, `phone07_alliance_tech_live.log`",
    ])
    if context.get("exception"):
        lines.extend(["", "## Exception", "", f"```text\n{context['exception']}\n```"])
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    context: Dict[str, Any] = {
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "result": "NOT_RUN",
        "exit_code": 1,
        "checks": {},
    }
    adapter: Optional[AuditedPhoneFarmAdapter] = None
    task: Optional[AllianceTechTask] = None

    with LOG_PATH.open("w", encoding="utf-8", buffering=1) as log_file:
        original_stdout, original_stderr = sys.stdout, sys.stderr
        sys.stdout = Tee(original_stdout, log_file)
        sys.stderr = Tee(original_stderr, log_file)
        logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s", force=True)
        try:
            logging.info("Starting Phone 07 AllianceTechTask live acceptance")
            adapter = AuditedPhoneFarmAdapter(SERIAL)
            adapter.connect()
            context["checks"]["ADB serial is exactly Phone 07"] = adapter.serial == SERIAL
            if adapter.serial != SERIAL:
                raise RuntimeError("Serial verification failed")

            width, height = adapter.get_normalized_dimensions()
            context["checks"]["Normalized viewport is 400x844"] = (width, height) == (EXPECTED_WIDTH, EXPECTED_HEIGHT)
            if (width, height) != (EXPECTED_WIDTH, EXPECTED_HEIGHT):
                raise RuntimeError(f"Unexpected viewport {width}x{height}")

            initial_foreground = foreground_verified(adapter)
            context["checks"]["Game package is foreground before run"] = initial_foreground
            if not initial_foreground:
                raise RuntimeError(f"Foreground window does not contain {PACKAGE}")

            before = adapter.capture()
            save_png(BEFORE_PATH, before)
            context["before_sha256"] = sha256(BEFORE_PATH)

            recovery = EntryRecovery(adapter=adapter, pattern_dir=str(ROOT / "patterns"))
            initial_state, initial_score = recovery.detect_state(before)
            logging.info("Initial state=%s score=%.4f", initial_state.value, initial_score)
            context["checks"]["Initial screen is MAIN_CITY"] = initial_state == EntryState.MAIN_CITY
            if initial_state != EntryState.MAIN_CITY:
                raise RuntimeError(f"Initial screen is {initial_state.value}, not MAIN_CITY")

            task = AllianceTechTask(adapter=adapter, config=AllianceTechConfig())
            adapter.attach_task(task)
            result = task.run()
            structured = task.last_result()
            context["result"] = result.value
            context["payload"] = structured.payload if structured else {}
            logging.info("Task result=%s structured=%s", result.value, structured.as_dict() if structured else None)

            after = adapter.capture()
            save_png(AFTER_PATH, after)
            context["after_sha256"] = sha256(AFTER_PATH)
            final_state, final_score = recovery.detect_state(after)
            logging.info("Final state=%s score=%.4f", final_state.value, final_score)

            final_foreground = foreground_verified(adapter)
            clean_result = result in (AllianceTechResult.SUCCESS, AllianceTechResult.NO_CHANCES_REMAINING)
            context["checks"]["Task returned an accepted terminal result"] = clean_result
            context["checks"]["Final screen is MAIN_CITY"] = final_state == EntryState.MAIN_CITY
            context["checks"]["Game package remains foreground"] = final_foreground
            context["checks"]["No audited safety violations"] = not adapter.violations
            context["checks"]["No BACK/ESC was sent in protected Main City states"] = all(
                event.get("type") != "keyevent" or event.get("task_state") not in {
                    "UNKNOWN", "ENTRY", "MAIN_CITY", "QUICK_MENU_OPEN", "COMPLETE", "FAILED"
                }
                for event in adapter.trace
            )

            passed = all(context["checks"].values())
            context["exit_code"] = 0 if passed else 1
        except Exception:
            context["exception"] = traceback.format_exc()
            logging.exception("Live acceptance failed closed")
            if adapter is not None:
                try:
                    after = adapter.capture()
                    save_png(AFTER_PATH, after)
                    context["after_sha256"] = sha256(AFTER_PATH)
                except Exception:
                    logging.exception("Unable to capture failure AFTER screenshot")
            context["exit_code"] = 1
        finally:
            context["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            context["trace_count"] = len(adapter.trace) if adapter else 0
            context["violation_count"] = len(adapter.violations) if adapter else 0
            write_trace(adapter)
            write_report(context)
            logging.info("BEFORE SHA-256: %s", context.get("before_sha256", "unavailable"))
            logging.info("AFTER SHA-256: %s", context.get("after_sha256", "unavailable"))
            logging.info("Acceptance result=%s exit_code=%s", context.get("result"), context["exit_code"])
            sys.stdout, sys.stderr = original_stdout, original_stderr

    return int(context["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
