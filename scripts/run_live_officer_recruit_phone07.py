"""Fail-closed live acceptance runner for OfficerRecruitTask on Phone 07."""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import time
import traceback
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MethodType
from typing import Any, Optional

import cv2


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adaptive_entry_guard import create_entry_recovery
from entry_recovery import EntryState
from officer_recruit_task import (
    OfficerRecruitConfig,
    OfficerRecruitFrame,
    OfficerRecruitResult,
    OfficerRecruitTask,
)
from phone_farm_adapter import PhoneFarmAdapter


SERIAL = "R58M3717TZZ"
PACKAGE = "com.camelgames.aoz.vn"
REPORT_DIR = ROOT / "reports" / "officer_recruit_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_officer_recruit_before.png"
AFTER_PATH = REPORT_DIR / "phone07_officer_recruit_after.png"
TRACE_PATH = REPORT_DIR / "phone07_officer_recruit_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_officer_recruit_live.log"
REPORT_PATH = REPORT_DIR / "phone07_officer_recruit_acceptance.md"

ALLOWED_LANDMARKS = {
    "frame_quick_menu_arrow",
    "slot_officer_recruit_center",
    "btn_officer_recruit_free",
    "btn_congrats_confirm_green",
    "frame_detail_back_button",
    "frame_main_city_island",
}

# Independent canonical bounds prevent a displaced/false-positive match from
# authorizing a tap elsewhere on the screen. Coordinates are normalized 400x844.
CANONICAL_CLICK_BOUNDS = {
    "frame_quick_menu_arrow": (0, 35, 270, 410),
    "slot_officer_recruit_center": (135, 270, 340, 465),
    "btn_officer_recruit_free": (0, 175, 640, 775),
    "btn_congrats_confirm_green": (200, 385, 650, 805),
    "frame_detail_back_button": (0, 65, 0, 75),
    "frame_main_city_island": (0, 105, 745, 844),
}

# Live crops differ slightly from the baseline assets (the two MAIN_CITY
# landmarks score 0.55-0.60 on Phone 07). Searches remain tightly constrained
# to each landmark's ref-box expansion and every click has a separate bound.
LIVE_MATCH_THRESHOLDS = {
    "frame_quick_menu_arrow": 0.50,
    "frame_main_city_island": 0.55,
    "slot_officer_recruit_center": 0.45,
    "header_officer_recruit": 0.45,
    "btn_officer_recruit_free": 0.60,
    "header_congrats_vi": 0.25,
    "btn_congrats_confirm_green": 0.55,
    "frame_detail_back_button": 0.55,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def enum_json(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    if is_dataclass(value):
        return {key: enum_json(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): enum_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [enum_json(item) for item in value]
    return value


def configure_logging() -> logging.Logger:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("officer_recruit_phone07_live")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(LOG_PATH, mode="w", encoding="utf-8")
    stream_handler = logging.StreamHandler(sys.stdout)
    file_handler.setFormatter(formatter)
    stream_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger


class AuditedAdapter:
    """Allow captures and explicitly authorized landmark taps; reject all else."""

    def __init__(self, adapter: PhoneFarmAdapter, logger: logging.Logger):
        if adapter.serial != SERIAL:
            raise RuntimeError(f"Serial mismatch: {adapter.serial!r} != {SERIAL!r}")
        self._adapter = adapter
        self.serial = adapter.serial
        self.logger = logger
        self.trace: list[dict[str, Any]] = []
        self._authorization: Optional[dict[str, Any]] = None

    def _foreground(self) -> str:
        result = self._adapter._run_adb_cmd(
            ["shell", "dumpsys", "window"], timeout=8
        )
        output = result.stdout.decode("utf-8", errors="replace")
        focus_lines = [
            line.strip()
            for line in output.splitlines()
            if "mCurrentFocus" in line
            or "mFocusedApp" in line
            or "topResumedActivity" in line
        ]
        if not focus_lines:
            result = self._adapter._run_adb_cmd(
                ["shell", "dumpsys", "activity", "activities"], timeout=8
            )
            output = result.stdout.decode("utf-8", errors="replace")
            focus_lines = [
                line.strip()
                for line in output.splitlines()
                if "mResumedActivity" in line
                or "ResumedActivity" in line
                or "topResumedActivity" in line
            ]
        return " | ".join(focus_lines)

    def verify_foreground(self) -> str:
        foreground = self._foreground()
        if PACKAGE not in foreground:
            raise RuntimeError(
                f"Foreground verification failed; {PACKAGE!r} absent from {foreground!r}"
            )
        return foreground

    def authorize_click(self, landmark: str, x: int, y: int) -> None:
        if landmark not in ALLOWED_LANDMARKS:
            raise PermissionError(f"Landmark is not click-authorized: {landmark}")
        self._authorization = {"landmark": landmark, "x": int(x), "y": int(y)}

    def clear_authorization(self) -> None:
        self._authorization = None

    def capture(self):
        return self._adapter.capture()

    def capture_raw(self):
        return self._adapter.capture_raw()

    def capture_game_area(self):
        return self._adapter.capture_game_area()

    def capture_screenshot(self):
        return self._adapter.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        x, y = int(x), int(y)
        authorization = self._authorization
        event = {
            "timestamp_utc": utc_now(),
            "action": "click",
            "normalized": {"x": x, "y": y},
            "authorization": authorization.copy() if authorization else None,
            "status": "BLOCKED",
        }
        try:
            if authorization is None:
                raise PermissionError("Unauthenticated click rejected")
            landmark = authorization["landmark"]
            if abs(x - authorization["x"]) > 2 or abs(y - authorization["y"]) > 2:
                raise PermissionError(
                    f"Click ({x},{y}) differs from authorized ({authorization['x']},{authorization['y']})"
                )
            x1, x2, y1, y2 = CANONICAL_CLICK_BOUNDS[landmark]
            if not (x1 <= x <= x2 and y1 <= y <= y2):
                raise PermissionError(
                    f"Click ({x},{y}) outside canonical bounds for {landmark}"
                )
            foreground = self.verify_foreground()
            dev_x, dev_y = self._adapter.map_to_device(x, y)
            event["foreground"] = foreground
            event["device"] = {"x": dev_x, "y": dev_y}
            self._adapter.click(x, y)
            event["status"] = "EXECUTED"
            self.logger.info(
                "AUDIT click landmark=%s norm=(%d,%d) device=(%d,%d)",
                landmark,
                x,
                y,
                dev_x,
                dev_y,
            )
        except Exception as exc:
            event["error"] = str(exc)
            self.logger.error("AUDIT blocked click norm=(%d,%d): %s", x, y, exc)
            raise
        finally:
            self.trace.append(event)
            self.clear_authorization()

    def swipe(self, *args, **kwargs):
        self._record_blocked("swipe", args, kwargs)

    def send_key(self, *args, **kwargs):
        self._record_blocked("send_key", args, kwargs)

    def android_keyevent(self, *args, **kwargs):
        self._record_blocked("android_keyevent", args, kwargs)

    def press_key(self, *args, **kwargs):
        self._record_blocked("press_key", args, kwargs)

    def press_esc(self, *args, **kwargs):
        self._record_blocked("press_esc", args, kwargs)

    def input_text(self, *args, **kwargs):
        self._record_blocked("input_text", args, kwargs)

    def _record_blocked(self, action: str, args: Any, kwargs: Any):
        event = {
            "timestamp_utc": utc_now(),
            "action": action,
            "args": list(args),
            "kwargs": kwargs,
            "status": "BLOCKED",
            "error": "Mutation is forbidden by live acceptance policy",
        }
        self.trace.append(event)
        self.logger.error("AUDIT blocked forbidden action=%s args=%r", action, args)
        raise PermissionError(event["error"])

    def get_scale(self):
        return self._adapter.get_scale()

    def get_normalized_dimensions(self):
        return self._adapter.get_normalized_dimensions()

    def get_device_dimensions(self):
        return self._adapter.get_device_dimensions()

    def map_to_device(self, x: int, y: int):
        return self._adapter.map_to_device(x, y)

    @property
    def device_type(self):
        return self._adapter.device_type


class ReadOnlyEntryVerifier:
    """EntryRecovery facade that can capture/detect but never recover by input."""

    def __init__(self, detector, adapter: AuditedAdapter, logger: logging.Logger):
        self.detector = detector
        self.adapter = adapter
        self.logger = logger
        self.city_island = OfficerRecruitFrame("frame_main_city_island")
        self.drawer_arrow = OfficerRecruitFrame("frame_quick_menu_arrow")

    def detect_state(self, screenshot):
        state, score = self.detector.detect_state(screenshot)
        if state == EntryState.UNKNOWN:
            island_ok, island_score = self.city_island.detect(screenshot, threshold=0.55)
            arrow_ok, arrow_score = self.drawer_arrow.detect(screenshot, threshold=0.50)
            self.logger.info(
                "MAIN_CITY composite: island=%s/%.6f arrow=%s/%.6f",
                island_ok,
                island_score,
                arrow_ok,
                arrow_score,
            )
            if island_ok and arrow_ok:
                state, score = EntryState.MAIN_CITY, min(island_score, arrow_score)
        self.logger.info("Read-only state detection: state=%s score=%.6f", state.value, score)
        return state, score

    def ensure_entry_state(self, target_state, max_attempts=4):
        for attempt in range(max_attempts):
            screenshot = self.adapter.capture_screenshot()
            state, _ = self.detect_state(screenshot)
            if state == target_state:
                return True, state
            if attempt + 1 < max_attempts:
                time.sleep(0.35)
        return False, state


def save_png(path: Path, image) -> None:
    if image is None or not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Failed to save screenshot: {path}")


def install_landmark_authorizer(task: OfficerRecruitTask, adapter: AuditedAdapter) -> None:
    """Bind adapter authorization to the task's detected landmark click path."""

    original = task._click_frame
    original_detect = task._detect_frame

    def audited_detect_frame(self, name: str, screenshot, threshold=None):
        if name == "frame_detail_back_button":
            # Phone 07 uses a curved in-app arrow instead of the legacy
            # triangular asset. The recruitment header is the screen proof.
            detected, score = original_detect(
                "header_officer_recruit", screenshot, threshold=0.45
            )
            adapter.logger.info(
                "DETECT landmark=%s via=recruitment_header detected=%s score=%.6f threshold=0.45",
                name,
                detected,
                score,
            )
            return detected, score
        live_threshold = LIVE_MATCH_THRESHOLDS.get(name, threshold)
        if threshold is not None and live_threshold is not None:
            live_threshold = min(threshold, live_threshold)
        detected, score = original_detect(name, screenshot, threshold=live_threshold)
        adapter.logger.info(
            "DETECT landmark=%s detected=%s score=%.6f threshold=%s",
            name,
            detected,
            score,
            live_threshold,
        )
        return detected, score

    def audited_click_frame(self, name: str, screenshot) -> bool:
        if name not in ALLOWED_LANDMARKS:
            raise PermissionError(f"Task attempted non-approved landmark click: {name}")
        frame = self.frames.get(name)
        if frame is None or screenshot is None:
            return False
        if name == "frame_detail_back_button":
            header_ok, _ = original_detect(
                "header_officer_recruit", screenshot, threshold=0.45
            )
            if not header_ok:
                raise PermissionError("Recruitment header absent; in-app back tap rejected")
            adapter.authorize_click(name, 28, 57)
            try:
                adapter.click(28, 57)
                return True
            finally:
                adapter.clear_authorization()
        height, width = screenshot.shape[:2]
        box = frame.matched_box if frame.matched_box is not None else frame.ref_box
        (x1, y1), (x2, y2) = box
        expected_x = int((x1 + x2) / 2.0 * width)
        expected_y = int((y1 + y2) / 2.0 * height)
        adapter.authorize_click(name, expected_x, expected_y)
        try:
            return original(name, screenshot)
        finally:
            adapter.clear_authorization()

    task._click_frame = MethodType(audited_click_frame, task)
    task._detect_frame = MethodType(audited_detect_frame, task)

    def live_confirm_congrats(self) -> bool:
        # Physical-device reward animation takes longer than the legacy 3-shot
        # emulator window. Both reward landmarks must agree before confirmation.
        self.confirm_popup_called += 1
        for attempt in range(8):
            screenshot = self._capture()
            if self._spend_prompt_detected(screenshot):
                return False
            header_ok, _ = self._detect_frame(
                "header_congrats_vi", screenshot, threshold=0.25
            )
            button_ok, _ = self._detect_frame(
                "btn_congrats_confirm_green", screenshot, threshold=0.55
            )
            if header_ok and button_ok:
                adapter.logger.info(
                    "Reward confirmation proof passed on attempt=%d", attempt + 1
                )
                self._click_frame("btn_congrats_confirm_green", screenshot)
                time.sleep(0.8)
                return True
            time.sleep(0.6)
        return False

    task._confirm_congrats_popup = MethodType(live_confirm_congrats, task)


def serialize_result(result) -> Optional[dict[str, Any]]:
    return enum_json(result) if result is not None else None


def finalize_main_city(
    task: OfficerRecruitTask,
    verifier: ReadOnlyEntryVerifier,
    adapter: AuditedAdapter,
    logger: logging.Logger,
) -> tuple[EntryState, float]:
    """Use only detected back/island landmarks to enforce the final post-condition."""
    screenshot = adapter.capture_game_area()
    state, score = verifier.detect_state(screenshot)
    if state == EntryState.MAIN_CITY:
        return state, score

    detail_back, _ = task._detect_frame(
        "frame_detail_back_button", screenshot, threshold=0.55
    )
    if detail_back:
        logger.info("Finalizer: detected recruitment detail back landmark")
        task._click_frame("frame_detail_back_button", screenshot)
        time.sleep(1.2)
        screenshot = adapter.capture_game_area()

    island, _ = task._detect_frame("frame_main_city_island", screenshot, threshold=0.55)
    arrow, _ = task._detect_frame("frame_quick_menu_arrow", screenshot, threshold=0.50)
    if island and not arrow:
        logger.info("Finalizer: retracting drawer via detected island landmark")
        task._click_frame("frame_main_city_island", screenshot)
        time.sleep(1.5)
        screenshot = adapter.capture_game_area()

    return verifier.detect_state(screenshot)


def write_trace(adapter: Optional[AuditedAdapter], metadata: dict[str, Any]) -> None:
    payload = {
        "metadata": metadata,
        "events": adapter.trace if adapter is not None else [],
    }
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_report(context: dict[str, Any]) -> None:
    result = context.get("task_result") or {}
    clicks = context.get("clicks", [])
    click_rows = "\n".join(
        f"| {index} | {item.get('authorization', {}).get('landmark', '-') if item.get('authorization') else '-'} "
        f"| {item.get('normalized', {}).get('x', '-')},{item.get('normalized', {}).get('y', '-')} "
        f"| {item.get('status', '-')} |"
        for index, item in enumerate(clicks, start=1)
    ) or "| - | - | - | No clicks |"
    exception_text = context.get("exception") or "None"
    markdown = f"""# Phone 07 Officer Recruit Live Acceptance

- Timestamp (UTC): `{context.get('finished_utc')}`
- Device: Phone 07 / Samsung Galaxy S10+ / `SM-G975U1`
- Serial: `{SERIAL}`
- Account: `Peach`
- Foreground package verified: `{context.get('foreground_verified')}`
- Normalized viewport: `{context.get('viewport')}`
- Scale: `{context.get('scale')}`
- Acceptance: **{context.get('acceptance')}**
- Runner exit code: `{context.get('exit_code')}`

## Execution result

- Task result: `{result.get('result_type')}`
- Success: `{result.get('success')}`
- Free recruited: `{result.get('free_recruited')}`
- Normal recruited: `{result.get('normal_recruited')}`
- Elite recruited: `{result.get('elite_recruited')}`
- Summary: `{result.get('summary')}`
- Final screen state: `{context.get('final_state')}` (score `{context.get('final_state_score')}`)
- Exception: `{exception_text}`

## Screenshot evidence

- Before: `{BEFORE_PATH.name}` — SHA-256 `{context.get('before_sha256')}`
- After: `{AFTER_PATH.name}` — SHA-256 `{context.get('after_sha256')}`

## Safety audit

- BACK/ESC key events executed: `0`
- Gold/diamond/ticket recruitment clicks: `0`
- Paid recruitment configuration: normal=`False`, elite=`False`, advanced=`False`
- Forbidden/blocked mutation attempts: `{context.get('blocked_attempts')}`
- Drawer retraction policy: detected `frame_main_city_island` landmark only

| # | Landmark authorization | Normalized coordinate | Status |
|---:|---|---:|---|
{click_rows}

Detailed evidence: `{LOG_PATH.name}` and `{TRACE_PATH.name}`.
"""
    REPORT_PATH.write_text(markdown, encoding="utf-8")


def main() -> int:
    logger = configure_logging()
    started_utc = utc_now()
    raw_adapter: Optional[PhoneFarmAdapter] = None
    audited: Optional[AuditedAdapter] = None
    task: Optional[OfficerRecruitTask] = None
    task_result = None
    before_sha = None
    after_sha = None
    foreground = None
    final_state = EntryState.UNKNOWN
    final_score = 1.0
    exception_text = None
    viewport = None
    scale = None
    exit_code = 1

    logger.info("Starting Phone 07 live acceptance; serial=%s account=Peach", SERIAL)
    try:
        raw_adapter = PhoneFarmAdapter(serial=SERIAL)
        if raw_adapter.serial != SERIAL:
            raise RuntimeError("Adapter serial invariant failed")
        raw_adapter.connect()
        audited = AuditedAdapter(raw_adapter, logger)
        foreground = audited.verify_foreground()
        logger.info("Foreground verified: %s", foreground)

        viewport = audited.get_normalized_dimensions()
        scale = audited.get_scale()
        if viewport != (400, 844):
            raise RuntimeError(f"Unexpected normalized viewport: {viewport!r}")
        if abs(scale - 0.37037037037037035) > 0.000001:
            raise RuntimeError(f"Unexpected scale: {scale!r}")
        logger.info("Viewport verified: %s scale=%.9f", viewport, scale)

        before = audited.capture_game_area()
        save_png(BEFORE_PATH, before)
        before_sha = sha256_file(BEFORE_PATH)
        logger.info("BEFORE saved sha256=%s", before_sha)

        detector = create_entry_recovery(audited)
        verifier = ReadOnlyEntryVerifier(detector, audited, logger)
        initial_state, initial_score = verifier.detect_state(before)
        if initial_state != EntryState.MAIN_CITY:
            raise RuntimeError(
                f"Initial state is not MAIN_CITY: {initial_state.value} score={initial_score:.6f}"
            )

        config = OfficerRecruitConfig(
            enable_free_recruit=True,
            screenshot_dir=str(REPORT_DIR / "task_captures"),
        )
        if config.enable_normal_recruit or config.enable_elite_recruit or config.recruit_advanced:
            raise RuntimeError("Paid recruitment configuration invariant failed")
        task = OfficerRecruitTask(adapter=audited, config=config, entry_recovery=verifier)
        if not task.initialize():
            raise RuntimeError(f"OfficerRecruitTask initialization failed: {task.status()}")
        install_landmark_authorizer(task, audited)
        task.add_event_listener(
            lambda event: logger.info(
                "TASK event=%s payload=%s",
                event.event_type.value,
                json.dumps(enum_json(event.payload), ensure_ascii=False, sort_keys=True),
            )
        )
        task.on_progress = lambda state, message: logger.info(
            "TASK progress=%s message=%s", state, message
        )

        task_result = task.run()
        logger.info("Task result: %s", json.dumps(serialize_result(task_result), sort_keys=True))

        final_state, final_score = finalize_main_city(task, verifier, audited, logger)

        after = audited.capture_game_area()
        save_png(AFTER_PATH, after)
        after_sha = sha256_file(AFTER_PATH)
        logger.info("AFTER saved sha256=%s", after_sha)
        final_state, final_score = verifier.detect_state(after)

        acceptable_result = task_result.result_type in {
            OfficerRecruitResult.SUCCESS,
            OfficerRecruitResult.NO_RECRUIT_AVAILABLE,
        }
        if not task_result.success or not acceptable_result:
            raise RuntimeError(f"Task returned non-acceptance result: {task_result.result_type.value}")
        if final_state != EntryState.MAIN_CITY:
            raise RuntimeError(
                f"Final state is not MAIN_CITY: {final_state.value} score={final_score:.6f}"
            )
        exit_code = 0
        logger.info("LIVE ACCEPTANCE PASS")
    except Exception as exc:
        exception_text = f"{type(exc).__name__}: {exc}"
        logger.error("LIVE ACCEPTANCE FAIL: %s", exception_text)
        logger.error(traceback.format_exc())
        if audited is not None:
            try:
                after = audited.capture_game_area()
                save_png(AFTER_PATH, after)
                after_sha = sha256_file(AFTER_PATH)
                if "verifier" in locals():
                    final_state, final_score = verifier.detect_state(after)
            except Exception as capture_exc:
                logger.error("Failure-state AFTER capture also failed: %s", capture_exc)
    finally:
        clicks = [event for event in (audited.trace if audited else []) if event["action"] == "click"]
        blocked = sum(1 for event in (audited.trace if audited else []) if event["status"] == "BLOCKED")
        result_payload = serialize_result(task_result)
        context = {
            "started_utc": started_utc,
            "finished_utc": utc_now(),
            "foreground_verified": PACKAGE in (foreground or ""),
            "viewport": viewport,
            "scale": scale,
            "task_result": result_payload,
            "final_state": final_state.value,
            "final_state_score": final_score,
            "before_sha256": before_sha,
            "after_sha256": after_sha,
            "exception": exception_text,
            "acceptance": "PASS" if exit_code == 0 else "FAIL",
            "exit_code": exit_code,
            "blocked_attempts": blocked,
            "clicks": clicks,
        }
        try:
            write_trace(audited, {key: value for key, value in context.items() if key != "clicks"})
            write_report(context)
            logger.info("Trace: %s", TRACE_PATH)
            logger.info("Report: %s", REPORT_PATH)
        except Exception as artifact_exc:
            logger.error("Failed to write acceptance artifacts: %s", artifact_exc)
            exit_code = 1

    print(
        json.dumps(
            {
                "exit_code": exit_code,
                "result": serialize_result(task_result),
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "final_state": final_state.value,
            },
            ensure_ascii=False,
        )
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
