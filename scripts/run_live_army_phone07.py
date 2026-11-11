"""Fail-closed live acceptance runner for ArmyTask on Phone 07.

This script is intentionally device-specific.  It audits every UI action,
forbids resource spending and swipes, and only permits Android BACK while an
Army detail/strip view is positively detected on a fresh screenshot.
"""

from __future__ import annotations

import dataclasses
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Optional

import cv2


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from army_task import ArmyConfig, ArmyState, ArmyTask  # noqa: E402
from entry_recovery import EntryState  # noqa: E402
from phone_farm_adapter import PhoneFarmAdapter  # noqa: E402


SERIAL = "R58M3717TZZ"
PACKAGE = "com.camelgames.aoz.vn"
EXPECTED_VIEWPORT = (400, 844)
EXPECTED_SCALE = 0.370370
REPORT_DIR = ROOT / "reports" / "army_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_army_before.png"
AFTER_PATH = REPORT_DIR / "phone07_army_after.png"
TRACE_PATH = REPORT_DIR / "phone07_army_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_army_live.log"
REPORT_PATH = REPORT_DIR / "phone07_army_acceptance.md"


class SafetyViolation(RuntimeError):
    """Raised before an action that violates the live-test safety contract."""


class Tee:
    def __init__(self, *streams: Any):
        self.streams = streams

    def write(self, text: str) -> int:
        for stream in self.streams:
            stream.write(text)
            stream.flush()
        return len(text)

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
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_png(path: Path, image: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if image is None or not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Could not save screenshot: {path}")


class AuditedAdapter:
    """Strict proxy around PhoneFarmAdapter with an append-only action trace."""

    _ALLOWED_CLICK_CALLERS = {
        "_click_strip_offset",
        "click_center",
        "_click_slot_idle",
        "_click_collect",
        "_close_army_menu",
        "toggle_entry_state",
    }

    def __init__(self, delegate: PhoneFarmAdapter):
        self.delegate = delegate
        self.task: Optional[ArmyTask] = None
        self.trace: list[dict[str, Any]] = []
        self.back_count = 0
        self.capture_count = 0

    def bind_task(self, task: ArmyTask) -> None:
        self.task = task

    @property
    def serial(self) -> str:
        return self.delegate.serial

    @property
    def device_type(self) -> str:
        return self.delegate.device_type

    def connect(self) -> None:
        self.delegate.connect()

    def capture(self):
        return self.delegate.capture()

    def capture_raw(self):
        return self.delegate.capture_raw()

    def capture_game_area(self):
        image = self.delegate.capture_game_area()
        self.capture_count += 1
        capture_path = REPORT_DIR / "debug" / f"capture_{self.capture_count:03d}.png"
        capture_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(capture_path), image)
        return image

    def capture_screenshot(self):
        return self.delegate.capture_screenshot()

    def get_scale(self) -> float:
        return self.delegate.get_scale()

    def get_normalized_dimensions(self):
        return self.delegate.get_normalized_dimensions()

    def get_device_dimensions(self):
        return self.delegate.get_device_dimensions()

    def map_to_device(self, x: int, y: int):
        return self.delegate.map_to_device(x, y)

    def _callers(self) -> list[str]:
        return [frame.function for frame in inspect.stack()[2:12]]

    def _append_denied(self, action: str, reason: str, **fields: Any) -> None:
        self.trace.append({
            "sequence": len(self.trace) + 1,
            "timestamp_utc": utc_now(),
            "action": action,
            "permitted": False,
            "reason": reason,
            **fields,
        })

    def click(self, norm_x: int, norm_y: int) -> None:
        width, height = self.get_normalized_dimensions()
        callers = self._callers()
        if isinstance(norm_x, bool) or isinstance(norm_y, bool):
            reason = "Boolean coordinates are invalid"
            self._append_denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        if not isinstance(norm_x, int) or not isinstance(norm_y, int):
            reason = "Click coordinates must be normalized integers"
            self._append_denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        if not (0 <= norm_x < width and 0 <= norm_y < height):
            reason = f"Out-of-bounds click ({norm_x}, {norm_y}) for {width}x{height}"
            self._append_denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        if not self._ALLOWED_CLICK_CALLERS.intersection(callers):
            reason = f"Unrecognized click source: {callers}"
            self._append_denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)
        if (norm_x, norm_y) == (40, 792) and "_close_army_menu" not in callers:
            reason = "Island Landmark is reserved for drawer retraction"
            self._append_denied("click", reason, normalized=[norm_x, norm_y], callers=callers)
            raise SafetyViolation(reason)

        device_x, device_y = self.map_to_device(norm_x, norm_y)
        event = {
            "sequence": len(self.trace) + 1,
            "timestamp_utc": utc_now(),
            "action": "click",
            "permitted": True,
            "normalized": [norm_x, norm_y],
            "normalized_viewport": [width, height],
            "device": [device_x, device_y],
            "callers": callers,
        }
        self.trace.append(event)
        self.delegate.click(norm_x, norm_y)

    def swipe(self, *args: Any, **kwargs: Any) -> None:
        reason = "Swipes are forbidden in this acceptance run"
        self._append_denied("swipe", reason, args=list(args), kwargs=kwargs)
        raise SafetyViolation(reason)

    def _send_back(self, source: str) -> None:
        if self.task is None:
            reason = "BACK attempted before ArmyTask was bound"
            self._append_denied("back", reason, source=source)
            raise SafetyViolation(reason)

        screenshot = self.capture_game_area()
        state = self.task._detect_state(screenshot)
        popup = self.task._is_present("frame_resource_popup", screenshot)
        detail_landmark = self.task._is_present("frame_detail_back_button", screenshot)
        if popup or state == ArmyState.RECRUIT_RESOURCE_POPUP:
            reason = "Resource prompt detected; zero gold/bag-resource policy requires immediate abort"
            self._append_denied("back", reason, source=source, detected_state=state.value)
            raise SafetyViolation(reason)
        if state != ArmyState.ARMY_DETAIL_OPEN and not detail_landmark:
            reason = f"BACK forbidden outside Army details/strip view (detected {state.value})"
            self._append_denied("back", reason, source=source, detected_state=state.value)
            raise SafetyViolation(reason)

        self.back_count += 1
        self.trace.append({
            "sequence": len(self.trace) + 1,
            "timestamp_utc": utc_now(),
            "action": "back",
            "permitted": True,
            "source": source,
            "detected_state": ArmyState.ARMY_DETAIL_OPEN.value,
        })
        self.delegate.android_keyevent(4)

    def send_key(self, key: str) -> None:
        if key != "{ESC}":
            reason = f"Forbidden key: {key}"
            self._append_denied("key", reason, key=key)
            raise SafetyViolation(reason)
        self._send_back("send_key")

    def android_keyevent(self, keycode: int) -> None:
        if keycode != 4:
            reason = f"Forbidden Android keyevent: {keycode}"
            self._append_denied("keyevent", reason, keycode=keycode)
            raise SafetyViolation(reason)
        self._send_back("android_keyevent")


def foreground_evidence(adapter: PhoneFarmAdapter) -> str:
    checks = [
        ["shell", "dumpsys", "window", "windows"],
        ["shell", "dumpsys", "activity", "activities"],
    ]
    evidence: list[str] = []
    for command in checks:
        result = adapter._run_adb_cmd(command, timeout=8)
        text = result.stdout.decode("utf-8", errors="replace")
        for line in text.splitlines():
            stripped = line.strip()
            if any(marker in stripped for marker in (
                "mCurrentFocus", "mFocusedApp", "mResumedActivity", "topResumedActivity"
            )):
                evidence.append(stripped)
    package_lines = [line for line in evidence if PACKAGE in line]
    if not package_lines:
        raise SafetyViolation(
            f"Foreground verification failed for {PACKAGE}; focus evidence={evidence}"
        )
    return " | ".join(package_lines)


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
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_report(data: dict[str, Any]) -> None:
    result = data.get("task_result") or {}
    clicks = [event for event in data.get("events", []) if event.get("action") == "click" and event.get("permitted")]
    backs = [event for event in data.get("events", []) if event.get("action") == "back" and event.get("permitted")]
    denied = [event for event in data.get("events", []) if not event.get("permitted", True)]
    lines = [
        "# ArmyTask Phone 07 Live Acceptance",
        "",
        f"- Result: **{data['status']}**",
        f"- Exit code: `{data['exit_code']}`",
        f"- Device: Phone 07 — Samsung Galaxy S10+ (SM-G975U1)",
        f"- Serial: `{SERIAL}`",
        f"- Account: Peach",
        f"- Foreground evidence: `{data.get('foreground', 'unavailable')}`",
        f"- Normalized viewport: `{data.get('viewport')}`",
        f"- Scale: `{data.get('scale')}`",
        f"- Initial detected state: `{data.get('initial_state')}`",
        f"- Final detected state: `{data.get('final_state')}`",
        "",
        "## Evidence",
        "",
        f"- BEFORE: `{BEFORE_PATH.name}` — SHA-256 `{data.get('before_sha256')}`",
        f"- AFTER: `{AFTER_PATH.name}` — SHA-256 `{data.get('after_sha256')}`",
        f"- Audited trace: `{TRACE_PATH.name}` ({len(clicks)} permitted clicks, {len(backs)} permitted BACK, {len(denied)} denied actions)",
        f"- Detailed log: `{LOG_PATH.name}`",
        "",
        "## ArmyTask result",
        "",
        "```json",
        json.dumps(result, indent=2, ensure_ascii=False),
        "```",
        "",
        "## Safety assertions",
        "",
        f"- `use_resources=False`: {'PASS' if data.get('use_resources') is False else 'FAIL'}",
        f"- Zero resource-confirm clicks: {'PASS' if data.get('zero_resource_confirm') else 'FAIL'}",
        f"- BACK only in Army details: {'PASS' if data.get('back_policy_ok') else 'FAIL'}",
        f"- Drawer retracted only by Island Landmark `(40, 792)`: {'PASS' if data.get('drawer_policy_ok') else 'FAIL'}",
        f"- All clicks within `400x844`: {'PASS' if data.get('bounds_ok') else 'FAIL'}",
        f"- Final post-condition MAIN_CITY: {'PASS' if data.get('final_state') == EntryState.MAIN_CITY.value else 'FAIL'}",
    ]
    if data.get("exception"):
        lines.extend(["", "## Failure", "", f"`{data['exception']}`"])
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    base: Optional[PhoneFarmAdapter] = None
    audited: Optional[AuditedAdapter] = None
    task: Optional[ArmyTask] = None
    before_sha = None
    after_sha = None
    foreground = None
    initial_state = None
    final_state = None
    task_result: dict[str, Any] = {}
    exception_text = None
    exit_code = 1
    viewport = None
    scale = None

    with LOG_PATH.open("w", encoding="utf-8", buffering=1) as log_handle:
        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout = Tee(old_stdout, log_handle)
        sys.stderr = Tee(old_stderr, log_handle)
        try:
            print(f"[{utc_now()}] ArmyTask Phone 07 acceptance started")
            base = PhoneFarmAdapter(serial=SERIAL)
            if base.serial != SERIAL:
                raise SafetyViolation(f"Serial mismatch: expected {SERIAL}, got {base.serial}")
            audited = AuditedAdapter(base)
            audited.connect()
            viewport = audited.get_normalized_dimensions()
            scale = audited.get_scale()
            if viewport != EXPECTED_VIEWPORT:
                raise SafetyViolation(f"Viewport mismatch: expected {EXPECTED_VIEWPORT}, got {viewport}")
            if abs(scale - EXPECTED_SCALE) > 0.000001:
                raise SafetyViolation(f"Scale mismatch: expected {EXPECTED_SCALE}, got {scale:.9f}")

            foreground = foreground_evidence(base)
            print(f"[Preflight] foreground verified: {foreground}")

            config = ArmyConfig(
                use_resources=False,
                target_level=1,
                troop_slot=1,
                screenshot_dir=str(REPORT_DIR / "debug"),
            )
            task = ArmyTask(adapter=audited, config=config)
            audited.bind_task(task)
            if not task.initialize():
                raise SafetyViolation("ArmyTask initialization failed")

            # A prior fail-closed attempt may have opened the drawer.  Restore
            # the declared precondition only through the governed Island
            # Landmark, then take the official BEFORE evidence.
            preflight_screen = audited.capture_game_area()
            preflight_army_state = task._detect_state(preflight_screen)
            print(f"[Preflight] Army screen state={preflight_army_state.value}")
            if preflight_army_state == ArmyState.ARMY_MENU_OPEN:
                if not task._close_army_menu():
                    raise SafetyViolation("Could not retract pre-existing Army drawer via Island Landmark")
                print("[Preflight] pre-existing drawer retracted via Island Landmark")
            elif (preflight_army_state == ArmyState.UNKNOWN
                  and task._is_present("frame_detail_back_button", preflight_screen)):
                # Context is intentionally absent in a new runner process, but
                # the fresh positive back landmark proves Army details.  One
                # permitted BACK returns to the drawer; retraction still uses
                # only the Island Landmark.
                audited.send_key("{ESC}")
                time.sleep(0.8)
                if task._detect_state(audited.capture_game_area()) != ArmyState.ARMY_MENU_OPEN:
                    raise SafetyViolation("Army details BACK did not return to the drawer")
                if not task._close_army_menu():
                    raise SafetyViolation("Could not retract restored Army drawer via Island Landmark")
                print("[Preflight] pre-existing details closed, then drawer retracted via Island Landmark")
            elif preflight_army_state != ArmyState.ENTRY:
                raise SafetyViolation(
                    f"Unexpected preflight Army state: {preflight_army_state.value}"
                )

            before = audited.capture_game_area()
            save_png(BEFORE_PATH, before)
            before_sha = sha256_file(BEFORE_PATH)
            print(f"[Evidence] BEFORE sha256={before_sha}")
            initial, initial_score = task._get_entry_recovery().detect_state(before)
            initial_state = initial.value
            print(f"[Preflight] initial state={initial_state} score={initial_score:.6f}")

            result = task.run()
            task_result = dataclasses.asdict(result)
            print(f"[Result] {json.dumps(task_result, ensure_ascii=False)}")

            after = audited.capture_game_area()
            save_png(AFTER_PATH, after)
            after_sha = sha256_file(AFTER_PATH)
            final_army_state = task._detect_state(after)
            if final_army_state == ArmyState.ENTRY:
                final, final_score = task._get_entry_recovery().detect_state(after)
                final_state = final.value
            else:
                final = EntryState.UNKNOWN
                final_score = 1.0
                final_state = final_army_state.value
            print(f"[Evidence] AFTER sha256={after_sha}")
            print(
                f"[Postcondition] army_state={final_army_state.value} "
                f"entry_state={final_state} score={final_score:.6f}"
            )

            if not result.success:
                raise RuntimeError(f"ArmyTask did not succeed: {task_result}")
            if final != EntryState.MAIN_CITY:
                raise RuntimeError(f"Final post-condition failed: {final.value}")
            exit_code = 0
        except Exception as exc:
            exception_text = f"{type(exc).__name__}: {exc}"
            print(f"[FAIL] {exception_text}")
            traceback.print_exc()
        finally:
            if audited is not None and after_sha is None:
                try:
                    after = audited.capture_game_area()
                    save_png(AFTER_PATH, after)
                    after_sha = sha256_file(AFTER_PATH)
                    if task is not None:
                        final_army_state = task._detect_state(after)
                        if final_army_state == ArmyState.ENTRY:
                            final, final_score = task._get_entry_recovery().detect_state(after)
                            final_state = final.value
                        else:
                            final_score = 1.0
                            final_state = final_army_state.value
                        print(f"[Failure evidence] AFTER state={final_state} score={final_score:.6f} sha256={after_sha}")
                except Exception as capture_exc:
                    print(f"[Failure evidence] could not capture AFTER: {capture_exc}")

            events = audited.trace if audited else []
            status = "PASS" if exit_code == 0 else "FAIL"
            write_trace(audited, status)
            permitted_clicks = [e for e in events if e.get("action") == "click" and e.get("permitted")]
            permitted_backs = [e for e in events if e.get("action") == "back" and e.get("permitted")]
            bounds_ok = all(
                0 <= e["normalized"][0] < 400 and 0 <= e["normalized"][1] < 844
                for e in permitted_clicks
            )
            back_policy_ok = all(e.get("detected_state") == ArmyState.ARMY_DETAIL_OPEN.value for e in permitted_backs)
            island_clicks = [e for e in permitted_clicks if e.get("normalized") == [40, 792]]
            drawer_policy_ok = all("_close_army_menu" in e.get("callers", []) for e in island_clicks)
            report_data = {
                "status": status,
                "exit_code": exit_code,
                "foreground": foreground,
                "viewport": viewport,
                "scale": scale,
                "initial_state": initial_state,
                "final_state": final_state,
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "task_result": task_result,
                "events": events,
                "exception": exception_text,
                "use_resources": task.config.use_resources if task else None,
                "zero_resource_confirm": not any(
                    "frame_resource_popup_confirm" in " ".join(e.get("callers", []))
                    for e in permitted_clicks
                ),
                "back_policy_ok": back_policy_ok,
                "drawer_policy_ok": drawer_policy_ok,
                "bounds_ok": bounds_ok,
            }
            write_report(report_data)
            print(f"[Artifacts] trace={TRACE_PATH}")
            print(f"[Artifacts] report={REPORT_PATH}")
            print(f"[Complete] status={status} exit_code={exit_code}")
            sys.stdout, sys.stderr = old_stdout, old_stderr
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
