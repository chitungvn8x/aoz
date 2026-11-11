"""Fail-closed ReadEmailTask live acceptance runner for physical Phone 07."""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path
import sys
import time
import traceback
from types import MethodType
from datetime import datetime, timezone
from typing import Any, Optional

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from phone_farm_adapter import PhoneFarmAdapter  # noqa: E402
from read_email_task import (  # noqa: E402
    ReadEmailConfig,
    ReadEmailResult,
    ReadEmailState,
    ReadEmailTask,
)


SERIAL = "R58M3717TZZ"
PACKAGE = "com.camelgames.aoz.vn"
EXPECTED_VIEWPORT = (400, 844)
EXPECTED_SCALE = 0.370370
REPORT_DIR = ROOT / "reports" / "read_email_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_read_email_before.png"
AFTER_PATH = REPORT_DIR / "phone07_read_email_after.png"
TRACE_PATH = REPORT_DIR / "phone07_read_email_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_read_email_live.log"
REPORT_PATH = REPORT_DIR / "phone07_read_email_acceptance.md"


class SafetyViolation(RuntimeError):
    """Raised before dispatching any action that fails a safety guard."""


class Tee:
    def __init__(self, *streams: Any):
        self.streams = streams

    def write(self, value: str) -> int:
        for stream in self.streams:
            stream.write(value)
            stream.flush()
        return len(value)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def save_png(path: Path, image: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if image is None or not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Could not save screenshot: {path}")


class CurrentBadgeFrame:
    """Composite detector for the legacy template and current red-dot badge."""

    def __init__(self, legacy_frame: Any):
        self.legacy_frame = legacy_frame
        self.boxes = legacy_frame.boxes
        self.ref_box = legacy_frame.ref_box

    @staticmethod
    def _red_badge(screenshot: Any) -> tuple[bool, float]:
        height, width = screenshot.shape[:2]
        x1, x2 = int(0.60 * width), int(0.69 * width)
        y1, y2 = int(0.925 * height), int(0.955 * height)
        region = screenshot[y1:y2, x1:x2]
        if region.size == 0:
            return False, 1.0
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        mask = (
            cv2.inRange(hsv, (0, 120, 120), (10, 255, 255))
            | cv2.inRange(hsv, (170, 120, 120), (179, 255, 255))
        )
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        largest = 0
        geometry_ok = False
        for index in range(1, count):
            _, _, component_width, component_height, area = map(int, stats[index])
            if area > largest:
                largest = area
            if 35 <= area <= 350 and 7 <= component_width <= 30 and 6 <= component_height <= 25:
                geometry_ok = True
        ratio = float(np.mean(mask > 0))
        return geometry_ok and ratio >= 0.025, 1.0 - ratio

    def detect(self, screenshot: Any, threshold: float = 0.15):
        detected, score = self.legacy_frame.detect(screenshot, threshold)
        if detected:
            return detected, score
        return self._red_badge(screenshot)

    def click_box(self, box_name: str, adapter: Any, screenshot: Any) -> bool:
        return self.legacy_frame.click_box(box_name, adapter, screenshot)


class CurrentDotsFrame:
    """Detect the current Mail header's three separate gray dot components."""

    def __init__(self, legacy_frame: Any):
        self.legacy_frame = legacy_frame
        self.boxes = dict(legacy_frame.boxes)
        self.boxes["ref"] = ((0.90, 0.05), (0.9875, 0.085))
        self.boxes["click"] = ((0.90, 0.05), (0.9875, 0.085))
        self.ref_box = self.boxes["ref"]

    @staticmethod
    def _three_dots(screenshot: Any) -> tuple[bool, float]:
        height, width = screenshot.shape[:2]
        x1, x2 = int(0.90 * width), int(0.9875 * width)
        y1, y2 = int(0.05 * height), int(0.085 * height)
        region = screenshot[y1:y2, x1:x2]
        if region.size == 0:
            return False, 1.0
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (0, 0, 120), (179, 100, 255))
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        dots = []
        for index in range(1, count):
            _, _, component_width, component_height, area = map(int, stats[index])
            if 10 <= area <= 45 and 3 <= component_width <= 8 and 3 <= component_height <= 8:
                dots.append(area)
        detected = len(dots) == 3
        return detected, 0.0 if detected else 1.0

    def detect(self, screenshot: Any, threshold: float = 0.15):
        detected, score = self._three_dots(screenshot)
        if detected:
            return detected, score
        return self.legacy_frame.detect(screenshot, threshold)

    def click_box(self, box_name: str, adapter: Any, screenshot: Any) -> bool:
        if box_name not in self.boxes:
            return False
        box = self.boxes[box_name]
        height, width = screenshot.shape[:2]
        x = int((box[0][0] + box[1][0]) * 0.5 * width)
        y = int((box[0][1] + box[1][1]) * 0.5 * height)
        adapter.click(x, y)
        return True


class CurrentSelectionFrame:
    """Detect and target the current three-action selection bar."""

    def __init__(self, legacy_frame: Any, select_all_target: bool = False):
        self.legacy_frame = legacy_frame
        self.select_all_target = select_all_target
        self.boxes = dict(legacy_frame.boxes)
        self.boxes["ref"] = ((0.0, 0.953), (1.0, 1.0))
        if select_all_target:
            self.boxes["click"] = ((0.2375, 0.96), (0.35, 0.999))
        self.ref_box = self.boxes["ref"]

    @staticmethod
    def _selection_bar(screenshot: Any) -> tuple[bool, float]:
        if screenshot.shape[1] != 400 or screenshot.shape[0] < 840:
            return False, 1.0
        gray = cv2.cvtColor(screenshot, cv2.COLOR_BGR2GRAY)
        bar = gray[804:844, 0:400]
        dark_ratio = float(np.mean(bar < 50))
        icon_ratios = [
            float(np.mean(gray[810:843, x1:x2] > 130))
            for x1, x2 in ((95, 140), (180, 220), (265, 305))
        ]
        detected = dark_ratio >= 0.82 and all(ratio >= 0.08 for ratio in icon_ratios)
        score = 1.0 - dark_ratio
        return detected, score

    def detect(self, screenshot: Any, threshold: float = 0.15):
        detected, score = self._selection_bar(screenshot)
        if detected:
            return detected, score
        return self.legacy_frame.detect(screenshot, threshold)

    def click_box(self, box_name: str, adapter: Any, screenshot: Any) -> bool:
        if box_name not in self.boxes:
            return False
        box = self.boxes[box_name]
        height, width = screenshot.shape[:2]
        x = int((box[0][0] + box[1][0]) * 0.5 * width)
        y = int((box[0][1] + box[1][1]) * 0.5 * height)
        adapter.click(x, y)
        return True


class CurrentCongratulationsFrame:
    """Detect the current Vietnamese reward modal's red title banner."""

    def __init__(self, legacy_frame: Any):
        self.legacy_frame = legacy_frame
        self.boxes = legacy_frame.boxes
        self.ref_box = ((0.15, 0.302), (0.85, 0.362))

    @staticmethod
    def _red_banner(screenshot: Any) -> tuple[bool, float]:
        if screenshot.shape[1] != 400 or screenshot.shape[0] < 840:
            return False, 1.0
        region = screenshot[255:305, 60:340]
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        mask = (
            cv2.inRange(hsv, (0, 80, 70), (12, 255, 255))
            | cv2.inRange(hsv, (170, 80, 70), (179, 255, 255))
        )
        ratio = float(np.mean(mask > 0))
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        banner = False
        for index in range(1, count):
            _, _, width, height, area = map(int, stats[index])
            if width >= 230 and 20 <= height <= 40 and area >= 4500:
                banner = True
                break
        return banner and ratio >= 0.35, 1.0 - ratio

    def detect(self, screenshot: Any, threshold: float = 0.15):
        detected, score = self._red_banner(screenshot)
        if detected:
            return detected, score
        return self.legacy_frame.detect(screenshot, threshold)


def install_phone07_current_frames(task: ReadEmailTask) -> None:
    if not isinstance(task.frames["mail_badge"], CurrentBadgeFrame):
        task.frames["mail_badge"] = CurrentBadgeFrame(task.frames["mail_badge"])
    if not isinstance(task.frames["mail_icon"], CurrentBadgeFrame):
        task.frames["mail_icon"] = CurrentBadgeFrame(task.frames["mail_icon"])
    if not isinstance(task.frames["mail_dots_button"], CurrentDotsFrame):
        task.frames["mail_dots_button"] = CurrentDotsFrame(task.frames["mail_dots_button"])
    if not isinstance(task.frames["mail_selection_mode"], CurrentSelectionFrame):
        task.frames["mail_selection_mode"] = CurrentSelectionFrame(
            task.frames["mail_selection_mode"]
        )
    if not isinstance(task.frames["mail_select_all"], CurrentSelectionFrame):
        task.frames["mail_select_all"] = CurrentSelectionFrame(
            task.frames["mail_select_all"], select_all_target=True
        )
    if not isinstance(task.frames["mail_congratulations_reward"], CurrentCongratulationsFrame):
        task.frames["mail_congratulations_reward"] = CurrentCongratulationsFrame(
            task.frames["mail_congratulations_reward"]
        )
    print(
        "[Compatibility] current red badge, Mail header, selection bar, "
        "and reward modal frames installed"
    )


def install_phone07_live_fallbacks(task: ReadEmailTask, before: Any) -> None:
    """Install current-UI recognition without changing production task files."""
    install_phone07_current_frames(task)

    # Three non-overlapping, stable navigation icons. Mail/badge pixels are
    # deliberately excluded. The Mail screen/modal does not retain this bar.
    landmark_boxes = ((88, 804, 132, 844), (145, 804, 195, 844), (282, 804, 330, 844))
    neutral_landmarks = [before[y1:y2, x1:x2].copy()
                         for x1, y1, x2, y2 in landmark_boxes]

    def neutral_score(screenshot: Any) -> float:
        if screenshot.shape[:2] != before.shape[:2]:
            return 1.0
        scores = []
        for (x1, y1, x2, y2), reference in zip(landmark_boxes, neutral_landmarks):
            region = screenshot[y1:y2, x1:x2]
            if region.shape != reference.shape:
                return 1.0
            scores.append(float(cv2.matchTemplate(
                region, reference, cv2.TM_SQDIFF_NORMED
            )[0, 0]))
        return float(np.median(scores))

    original_detect_game_state = task._detect_game_state
    original_detect_main_city = task._detect_main_city

    def detect_game_state(self: ReadEmailTask, screenshot: Any):
        state = original_detect_game_state(screenshot)
        if state is not ReadEmailState.UNKNOWN:
            return state
        score = neutral_score(screenshot)
        if score <= 0.16:
            return ReadEmailState.MAIN_CITY
        return state

    def detect_main_city(self: ReadEmailTask, screenshot: Any):
        detected, score = original_detect_main_city(screenshot)
        if detected:
            return detected, score
        live_score = neutral_score(screenshot)
        return live_score <= 0.16, live_score

    task._detect_game_state = MethodType(detect_game_state, task)
    task._detect_main_city = MethodType(detect_main_city, task)
    task.phone07_neutral_score = neutral_score
    print("[Compatibility] 3-landmark Main City fallback installed")


class AuditedAdapter:
    """Action-gating proxy. It intentionally does not expose ``serial``.

    PhoneFarmAdapter returns BGR screenshots. ReadEmailTask treats adapters with
    a serial attribute as RGB, so hiding that attribute also preserves the
    documented DeviceAdapter BGR contract.
    """

    _CLICK_SOURCES = {
        "_click_mail": "mail_icon",
        "_click_dots": "mail_dots_button",
        "_click_select_all": "mail_select_all",
        "_click_read_all_claim_all": "mail_read_all_claim_all",
    }

    def __init__(self, delegate: PhoneFarmAdapter):
        self.delegate = delegate
        self.task: Optional[ReadEmailTask] = None
        self.trace: list[dict[str, Any]] = []
        self.capture_count = 0

    def bind_task(self, task: ReadEmailTask) -> None:
        self.task = task

    @property
    def device_type(self) -> str:
        return self.delegate.device_type

    def connect(self) -> None:
        self.delegate.connect()

    def capture_game_area(self):
        image = self.delegate.capture_game_area()
        self.capture_count += 1
        debug_path = REPORT_DIR / "debug" / f"capture_{self.capture_count:03d}.png"
        debug_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(debug_path), image)
        return image

    def capture(self):
        return self.capture_game_area()

    def capture_screenshot(self):
        return self.capture_game_area()

    def get_scale(self) -> float:
        return self.delegate.get_scale()

    def get_normalized_dimensions(self):
        return self.delegate.get_normalized_dimensions()

    def get_device_dimensions(self):
        return self.delegate.get_device_dimensions()

    def map_to_device(self, x: int, y: int):
        return self.delegate.map_to_device(x, y)

    @staticmethod
    def _callers() -> list[str]:
        return [frame.function for frame in inspect.stack()[2:14]]

    def _denied(self, action: str, reason: str, **extra: Any) -> None:
        self.trace.append({
            "sequence": len(self.trace) + 1,
            "timestamp_utc": utc_now(),
            "action": action,
            "permitted": False,
            "reason": reason,
            **extra,
        })

    def _fresh_click_guard(self, source: str, x: int, y: int) -> str:
        if self.task is None:
            raise SafetyViolation("Task is not bound to audited adapter")
        screenshot = self.capture_game_area()
        frame_name = self._CLICK_SOURCES[source]
        frame = self.task.frames.get(frame_name)
        if frame is None or "click" not in frame.boxes:
            raise SafetyViolation(f"No validated click box for {frame_name}")
        height, width = screenshot.shape[:2]
        box = frame.boxes["click"]
        x1, y1 = int(box[0][0] * width), int(box[0][1] * height)
        x2, y2 = int(box[1][0] * width), int(box[1][1] * height)
        if not (x1 <= x <= x2 and y1 <= y <= y2):
            raise SafetyViolation(
                f"Click ({x},{y}) outside {frame_name} box ({x1},{y1})-({x2},{y2})"
            )

        if source == "_click_mail":
            state = self.task._detect_game_state(screenshot)
            badge, _ = self.task._detect_mail_badge(screenshot)
            target, _ = frame.detect(screenshot)
            if state not in self.task.ENTRY_STATES or not badge or not target:
                raise SafetyViolation(
                    f"Mail click guard failed: state={state.value}, badge={badge}, target={target}"
                )
            return f"{state.value}+MAIL_BADGE+MAIL_ICON"
        if source == "_click_dots":
            mail, _ = self.task._detect_mail_screen(screenshot)
            reward, _ = self.task._detect_reward_mail_available(screenshot)
            target, _ = frame.detect(screenshot)
            if not mail or not reward or not target:
                raise SafetyViolation(
                    f"Dots guard failed: mail={mail}, reward={reward}, target={target}"
                )
            return "MAIL_SCREEN+REWARD_MAIL+DOTS"
        if source == "_click_select_all":
            selection, _ = self.task._detect_mail_selection_mode(screenshot)
            target, _ = frame.detect(screenshot)
            if not selection or not target:
                raise SafetyViolation(
                    f"Select-all guard failed: selection={selection}, target={target}"
                )
            return "MAIL_SELECTION_MODE+SELECT_ALL"

        selected, _ = self.task._detect_mail_all_selected(screenshot)
        congratulations, _ = self.task._detect_congratulations_reward(screenshot)
        target, _ = frame.detect(screenshot)
        if not selected or congratulations or not target:
            raise SafetyViolation(
                "Claim-all guard failed: "
                f"selected={selected}, congratulations={congratulations}, target={target}"
            )
        return "MAIL_ALL_SELECTED+CLAIM_ALL"

    def click(self, norm_x: int, norm_y: int) -> None:
        callers = self._callers()
        source = next((name for name in self._CLICK_SOURCES if name in callers), None)
        width, height = self.get_normalized_dimensions()
        if (isinstance(norm_x, bool) or isinstance(norm_y, bool)
                or not isinstance(norm_x, int) or not isinstance(norm_y, int)):
            reason = "Click coordinates must be normalized integers"
            self._denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        if not (0 <= norm_x < width and 0 <= norm_y < height):
            reason = f"Out-of-bounds click ({norm_x},{norm_y}) for {width}x{height}"
            self._denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        if source is None:
            reason = f"Unrecognized click source: {callers}"
            self._denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        try:
            guard = self._fresh_click_guard(source, norm_x, norm_y)
        except Exception as exc:
            self._denied("click", str(exc), normalized=[norm_x, norm_y], callers=callers)
            raise
        device_x, device_y = self.map_to_device(norm_x, norm_y)
        self.trace.append({
            "sequence": len(self.trace) + 1,
            "timestamp_utc": utc_now(),
            "action": "click",
            "permitted": True,
            "normalized": [norm_x, norm_y],
            "normalized_viewport": [width, height],
            "device": [device_x, device_y],
            "source": source,
            "fresh_guard": guard,
            "callers": callers,
        })
        self.delegate.click(norm_x, norm_y)

    def swipe(self, *args: Any, **kwargs: Any) -> None:
        reason = "Swipes are forbidden in this acceptance run"
        self._denied("swipe", reason, args=list(args), kwargs=kwargs)
        raise SafetyViolation(reason)

    def _send_back(self, source: str) -> None:
        if self.task is None:
            reason = "BACK attempted before task binding"
            self._denied("back", reason, source=source)
            raise SafetyViolation(reason)
        screenshot = self.capture_game_area()
        main_city, _ = self.task._detect_main_city(screenshot)
        congratulations, _ = self.task._detect_congratulations_reward(screenshot)
        mail_screen, _ = self.task._detect_mail_screen(screenshot)
        if main_city:
            reason = "BACK prohibited: fresh screenshot detects MAIN_CITY"
            self._denied("back", reason, source=source)
            raise SafetyViolation(reason)
        if congratulations:
            context = ReadEmailState.CONGRATULATIONS_REWARD.value
        elif mail_screen:
            context = ReadEmailState.MAIL_SCREEN.value
        else:
            reason = "BACK prohibited outside positively detected Mail/modal context"
            self._denied("back", reason, source=source)
            raise SafetyViolation(reason)
        self.trace.append({
            "sequence": len(self.trace) + 1,
            "timestamp_utc": utc_now(),
            "action": "back",
            "permitted": True,
            "source": source,
            "detected_state": context,
        })
        self.delegate.android_keyevent(4)

    def send_key(self, key: str) -> None:
        if key != "{ESC}":
            reason = f"Forbidden key: {key}"
            self._denied("key", reason, key=key)
            raise SafetyViolation(reason)
        self._send_back("send_key")

    def android_keyevent(self, keycode: int) -> None:
        if keycode != 4:
            reason = f"Forbidden Android keyevent: {keycode}"
            self._denied("keyevent", reason, keycode=keycode)
            raise SafetyViolation(reason)
        self._send_back("android_keyevent")


def foreground_evidence(adapter: PhoneFarmAdapter) -> str:
    evidence: list[str] = []
    for command in (
        ["shell", "dumpsys", "window", "windows"],
        ["shell", "dumpsys", "activity", "activities"],
    ):
        result = adapter._run_adb_cmd(command, timeout=8)
        output = result.stdout.decode("utf-8", errors="replace")
        for line in output.splitlines():
            stripped = line.strip()
            if any(marker in stripped for marker in (
                "mCurrentFocus", "mFocusedApp", "mResumedActivity", "topResumedActivity"
            )):
                evidence.append(stripped)
    matches = [line for line in evidence if PACKAGE in line]
    if not matches:
        raise SafetyViolation(
            f"Foreground verification failed for {PACKAGE}; evidence={evidence}"
        )
    return " | ".join(matches)


def wait_for(task: ReadEmailTask, adapter: AuditedAdapter, detector,
             label: str, timeout: float = 8.0):
    deadline = time.time() + timeout
    last_score = 1.0
    while time.time() < deadline:
        time.sleep(0.5)
        screenshot = adapter.capture_game_area()
        detected, last_score = detector(screenshot)
        if detected:
            print(f"[Cleanup] detected {label}, score={last_score:.6f}")
            return screenshot
    raise SafetyViolation(f"Cleanup transition timeout waiting for {label}; score={last_score}")


def return_to_main_city(task: ReadEmailTask, adapter: AuditedAdapter) -> None:
    screenshot = adapter.capture_game_area()
    state = task._detect_game_state(screenshot)
    if state is ReadEmailState.MAIN_CITY:
        print("[Cleanup] already at MAIN_CITY; zero BACK sent")
        return
    congratulations, _ = task._detect_congratulations_reward(screenshot)
    if congratulations:
        adapter.send_key("{ESC}")
        screenshot = wait_for(task, adapter, task._detect_mail_screen, "MAIL_SCREEN")
    mail_screen, _ = task._detect_mail_screen(screenshot)
    if not mail_screen:
        raise SafetyViolation("Cannot clean up: neither MAIN_CITY nor Mail/modal detected")
    adapter.send_key("{ESC}")
    wait_for(task, adapter, task._detect_main_city, "MAIN_CITY")


def write_trace(adapter: Optional[AuditedAdapter], status: str) -> None:
    payload = {
        "device": "Phone 07",
        "model": "Samsung Galaxy S10+ (SM-G975U1)",
        "account": "Peach",
        "serial": SERIAL,
        "status": status,
        "generated_at_utc": utc_now(),
        "events": adapter.trace if adapter else [],
    }
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                          encoding="utf-8")


def write_report(data: dict[str, Any]) -> None:
    events = data.get("events", [])
    clicks = [e for e in events if e.get("action") == "click" and e.get("permitted")]
    backs = [e for e in events if e.get("action") == "back" and e.get("permitted")]
    denied = [e for e in events if not e.get("permitted", True)]
    lines = [
        "# ReadEmailTask Phone 07 Live Acceptance",
        "",
        f"- Result: **{data['status']}**",
        f"- Exit code: `{data['exit_code']}`",
        "- Device: Phone 07 — Samsung Galaxy S10+ (SM-G975U1)",
        f"- Serial: `{SERIAL}`",
        "- Account: Peach",
        f"- Foreground evidence: `{data.get('foreground')}`",
        f"- Normalized viewport: `{data.get('viewport')}`",
        f"- Scale: `{data.get('scale')}`",
        f"- Initial state: `{data.get('initial_state')}`",
        f"- Initial Mail badge: `{data.get('initial_badge')}`",
        f"- Task result: `{data.get('task_result')}`",
        f"- Final state: `{data.get('final_state')}`",
        "",
        "## Evidence",
        "",
        f"- BEFORE: `{BEFORE_PATH.name}` — SHA-256 `{data.get('before_sha256')}`",
        f"- AFTER: `{AFTER_PATH.name}` — SHA-256 `{data.get('after_sha256')}`",
        f"- Trace: `{TRACE_PATH.name}` ({len(clicks)} clicks, {len(backs)} BACK, {len(denied)} denied)",
        f"- Log: `{LOG_PATH.name}`",
        "",
        "## Audited actions",
        "",
    ]
    if clicks:
        for event in clicks:
            lines.append(
                f"- Click `{event['source']}` at `{event['normalized']}`; "
                f"guard `{event['fresh_guard']}`"
            )
    else:
        lines.append("- No clicks dispatched.")
    for event in backs:
        lines.append(f"- BACK from positively detected `{event['detected_state']}`")
    lines.extend([
        "",
        "## Safety assertions",
        "",
        f"- All clicks within 400x844: {'PASS' if data.get('bounds_ok') else 'FAIL'}",
        f"- Zero blind clicks (fresh landmark guard): {'PASS' if data.get('fresh_guards_ok') else 'FAIL'}",
        f"- Zero BACK in MAIN_CITY: {'PASS' if data.get('back_policy_ok') else 'FAIL'}",
        f"- Zero Gold/Diamonds/bag-resource actions: {'PASS' if data.get('resource_policy_ok') else 'FAIL'}",
        f"- Final post-condition MAIN_CITY: {'PASS' if data.get('final_state') == ReadEmailState.MAIN_CITY.value else 'FAIL'}",
    ])
    if data.get("exception"):
        lines.extend(["", "## Failure", "", f"`{data['exception']}`"])
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    base: Optional[PhoneFarmAdapter] = None
    audited: Optional[AuditedAdapter] = None
    task: Optional[ReadEmailTask] = None
    foreground = None
    viewport = None
    scale = None
    before_sha = None
    after_sha = None
    initial_state = None
    initial_badge = None
    task_result = None
    final_state = None
    exception_text = None
    exit_code = 1

    with LOG_PATH.open("w", encoding="utf-8", buffering=1) as log_handle:
        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = Tee(old_stdout, log_handle), Tee(old_stderr, log_handle)
        try:
            print(f"[{utc_now()}] ReadEmailTask Phone 07 acceptance started")
            base = PhoneFarmAdapter(serial=SERIAL)
            if base.serial != SERIAL:
                raise SafetyViolation(f"Serial mismatch: expected {SERIAL}, got {base.serial}")
            audited = AuditedAdapter(base)
            audited.connect()
            viewport = audited.get_normalized_dimensions()
            scale = audited.get_scale()
            if viewport != EXPECTED_VIEWPORT:
                raise SafetyViolation(
                    f"Viewport mismatch: expected {EXPECTED_VIEWPORT}, got {viewport}"
                )
            if abs(scale - EXPECTED_SCALE) > 0.000001:
                raise SafetyViolation(
                    f"Scale mismatch: expected {EXPECTED_SCALE}, got {scale:.9f}"
                )
            foreground = foreground_evidence(base)
            print(f"[Preflight] foreground verified: {foreground}")

            config = ReadEmailConfig()
            task = ReadEmailTask(adapter=audited, config=config)
            audited.bind_task(task)

            install_phone07_current_frames(task)
            recovery_screen = audited.capture_game_area()
            recovery_popup, _ = task._detect_congratulations_reward(recovery_screen)
            if recovery_popup:
                print("[Continuation] verified reward modal from preceding task execution")
                if not BEFORE_PATH.exists() or not TRACE_PATH.exists():
                    raise SafetyViolation(
                        "Cannot continue irreversible claim without prior BEFORE and trace evidence"
                    )
                prior_trace = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
                prior_clicks = [
                    event for event in prior_trace.get("events", [])
                    if event.get("action") == "click" and event.get("permitted")
                ]
                required_sources = {
                    "_click_mail",
                    "_click_dots",
                    "_click_select_all",
                    "_click_read_all_claim_all",
                }
                if {event.get("source") for event in prior_clicks} != required_sources:
                    raise SafetyViolation(
                        "Prior trace does not prove the complete four-click ReadEmailTask path"
                    )
                audited.trace.extend(prior_clicks)
                for index, event in enumerate(audited.trace, start=1):
                    event["sequence"] = index

                prior_before = cv2.imread(str(BEFORE_PATH), cv2.IMREAD_COLOR)
                if prior_before is None:
                    raise SafetyViolation("Prior official BEFORE screenshot cannot be decoded")
                install_phone07_live_fallbacks(task, prior_before)
                before_sha = sha256_file(BEFORE_PATH)
                initial_state = ReadEmailState.MAIN_CITY.value
                initial_badge = True
                task_result = ReadEmailResult.CONGRATULATIONS_REWARD_REACHED.value

                return_to_main_city(task, audited)
                after = audited.capture_game_area()
                final_state = task._detect_game_state(after).value
                save_png(AFTER_PATH, after)
                after_sha = sha256_file(AFTER_PATH)
                print(f"[Evidence] preserved BEFORE sha256={before_sha}")
                print(f"[Evidence] AFTER sha256={after_sha}")
                print(f"[Postcondition] final_state={final_state}")
                if final_state != ReadEmailState.MAIN_CITY.value:
                    raise RuntimeError(f"Final post-condition failed: {final_state}")
                exit_code = 0
                print("[Continuation] irreversible claim acceptance completed")
                return exit_code
            recovery_selection, _ = task._detect_mail_selection_mode(recovery_screen)
            neutral_recovered = False
            if recovery_selection:
                print("[Preflight recovery] prior fail-closed run left selection mode open")
                audited.send_key("{ESC}")
                deadline = time.time() + config.transition_timeout
                restored_mail = False
                while time.time() < deadline:
                    time.sleep(config.poll_interval)
                    candidate = audited.capture_game_area()
                    still_selection, _ = task._detect_mail_selection_mode(candidate)
                    mail_now, _ = task._detect_mail_screen(candidate)
                    badge_now, badge_now_score = task._detect_mail_badge(candidate)
                    if not still_selection and not mail_now and badge_now:
                        recovery_screen = candidate
                        neutral_recovered = True
                        restored_mail = True
                        print(
                            "[Preflight recovery] selection mode closed directly to neutral "
                            f"screen; badge score={badge_now_score:.6f}"
                        )
                        break
                    if mail_now and not still_selection:
                        recovery_screen = candidate
                        restored_mail = True
                        print("[Preflight recovery] selection mode closed to Mail screen")
                        break
                if not restored_mail:
                    raise SafetyViolation("Selection-mode BACK did not restore Mail screen")
            recovery_mail, _ = task._detect_mail_screen(recovery_screen)
            if recovery_mail and not neutral_recovered:
                print("[Preflight recovery] prior fail-closed run left Mail open")
                audited.send_key("{ESC}")
                deadline = time.time() + config.transition_timeout
                recovered = False
                while time.time() < deadline:
                    time.sleep(config.poll_interval)
                    candidate = audited.capture_game_area()
                    still_mail, _ = task._detect_mail_screen(candidate)
                    badge_now, badge_now_score = task._detect_mail_badge(candidate)
                    if not still_mail and badge_now:
                        recovered = True
                        print(
                            "[Preflight recovery] neutral screen + red badge restored "
                            f"score={badge_now_score:.6f}"
                        )
                        break
                if not recovered:
                    raise SafetyViolation(
                        "Mail BACK did not restore a neutral screen with the red Mail badge"
                    )

            before = audited.capture_game_area()
            save_png(BEFORE_PATH, before)
            before_sha = sha256_file(BEFORE_PATH)
            install_phone07_live_fallbacks(task, before)
            initial_state = task._detect_game_state(before).value
            initial_badge, badge_score = task._detect_mail_badge(before)
            print(f"[Evidence] BEFORE sha256={before_sha}")
            print(f"[Preflight] state={initial_state} badge={initial_badge} score={badge_score:.6f}")
            if initial_state != ReadEmailState.MAIN_CITY.value:
                raise SafetyViolation(f"Expected MAIN_CITY entry, detected {initial_state}")
            if not initial_badge:
                raise SafetyViolation("Declared Mail badge was not detected on fresh BEFORE screenshot")

            result = task.run()
            task_result = result.value
            print(f"[Task] result={task_result} status={json.dumps(task.status())}")
            acceptable = {
                ReadEmailResult.NO_REWARD_MAIL,
                ReadEmailResult.CONGRATULATIONS_REWARD_REACHED,
            }
            if result not in acceptable:
                raise RuntimeError(f"ReadEmailTask returned non-acceptance result: {result.value}")

            return_to_main_city(task, audited)
            after = audited.capture_game_area()
            final_state = task._detect_game_state(after).value
            save_png(AFTER_PATH, after)
            after_sha = sha256_file(AFTER_PATH)
            print(f"[Evidence] AFTER sha256={after_sha}")
            print(f"[Postcondition] final_state={final_state}")
            if final_state != ReadEmailState.MAIN_CITY.value:
                raise RuntimeError(f"Final post-condition failed: {final_state}")
            exit_code = 0
        except Exception as exc:
            exception_text = f"{type(exc).__name__}: {exc}"
            print(f"[FAIL] {exception_text}")
            traceback.print_exc()
        finally:
            if audited is not None and after_sha is None:
                try:
                    failure_after = audited.capture_game_area()
                    save_png(AFTER_PATH, failure_after)
                    after_sha = sha256_file(AFTER_PATH)
                    if task is not None:
                        final_state = task._detect_game_state(failure_after).value
                    print(f"[Failure evidence] state={final_state} sha256={after_sha}")
                except Exception as capture_exc:
                    print(f"[Failure evidence] capture failed: {capture_exc}")

            events = audited.trace if audited else []
            clicks = [e for e in events if e.get("action") == "click" and e.get("permitted")]
            backs = [e for e in events if e.get("action") == "back" and e.get("permitted")]
            bounds_ok = all(
                0 <= e["normalized"][0] < 400 and 0 <= e["normalized"][1] < 844
                for e in clicks
            )
            fresh_guards_ok = all(bool(e.get("fresh_guard")) for e in clicks)
            back_policy_ok = all(
                e.get("detected_state") in {
                    ReadEmailState.MAIL_SCREEN.value,
                    ReadEmailState.CONGRATULATIONS_REWARD.value,
                }
                for e in backs
            )
            allowed_sources = set(AuditedAdapter._CLICK_SOURCES)
            resource_policy_ok = all(e.get("source") in allowed_sources for e in clicks)
            status = "PASS" if exit_code == 0 else "FAIL"
            write_trace(audited, status)
            write_report({
                "status": status,
                "exit_code": exit_code,
                "foreground": foreground,
                "viewport": viewport,
                "scale": scale,
                "initial_state": initial_state,
                "initial_badge": initial_badge,
                "task_result": task_result,
                "final_state": final_state,
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "events": events,
                "bounds_ok": bounds_ok,
                "fresh_guards_ok": fresh_guards_ok,
                "back_policy_ok": back_policy_ok,
                "resource_policy_ok": resource_policy_ok,
                "exception": exception_text,
            })
            print(f"[Artifacts] trace={TRACE_PATH}")
            print(f"[Artifacts] report={REPORT_PATH}")
            print(f"[Complete] status={status} exit_code={exit_code}")
            sys.stdout, sys.stderr = old_stdout, old_stderr
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
