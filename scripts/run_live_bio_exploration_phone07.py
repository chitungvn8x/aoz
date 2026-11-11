"""Fail-closed live acceptance runner for BioExplorationTask on Phone 07."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
from typing import Any, Optional, Tuple

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bio_exploration_task import (  # noqa: E402
    BioExplorationConfig,
    BioExplorationResult,
    BioExplorationState,
    BioExplorationTask,
)
from entry_recovery import EntryRecovery, EntryState  # noqa: E402
from phone_farm_adapter import PhoneFarmAdapter  # noqa: E402
from roi_adapter import AnchorType, adapt_box_center, adapt_box_pixel  # noqa: E402


EXPECTED_SERIAL = "R58M3717TZZ"
EXPECTED_PACKAGE = "com.camelgames.aoz.vn"
REPORT_DIR = ROOT / "reports" / "bio_exploration_phone07_live"
BEFORE_PATH = REPORT_DIR / "phone07_bio_exploration_before.png"
AFTER_PATH = REPORT_DIR / "phone07_bio_exploration_after.png"
TRACE_PATH = REPORT_DIR / "phone07_bio_exploration_click_trace.json"
LOG_PATH = REPORT_DIR / "phone07_bio_exploration_live.log"
REPORT_PATH = REPORT_DIR / "phone07_bio_exploration_acceptance.md"
BASELINE_HEIGHT = 652
PHONE07_UI_SCALE = 1.09
PHONE07_UI_Y_OFFSET = 87


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, data):
        for stream in self.streams:
            stream.write(data)
            stream.flush()

    def flush(self):
        for stream in self.streams:
            stream.flush()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_png(path: Path, image: np.ndarray) -> None:
    if image is None or image.ndim != 3:
        raise RuntimeError(f"Invalid screenshot for {path}")
    if not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Failed to save screenshot: {path}")


class TallViewportEntryRecovery(EntryRecovery):
    """Entry-state and Close-X detection with 652px baseline anchoring."""

    @staticmethod
    def _detect_frame(frame, screenshot: np.ndarray, anchor: AnchorType, threshold: float):
        if frame is None or screenshot is None:
            return False, 1.0
        h, w = screenshot.shape[:2]
        (x1, y1), (x2, y2) = adapt_box_pixel(
            frame.ref_box, w, h, baseline_height=BASELINE_HEIGHT, anchor=anchor
        )
        roi = screenshot[y1:y2, x1:x2]
        pattern = frame.pattern
        if roi.shape[0] < pattern.shape[0] or roi.shape[1] < pattern.shape[1]:
            return False, 1.0
        scores = []
        for candidate in (roi, cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)):
            try:
                scores.append(float(cv2.minMaxLoc(
                    cv2.matchTemplate(candidate, pattern, cv2.TM_SQDIFF_NORMED)
                )[0]))
            except cv2.error:
                pass
        score = min(scores) if scores else 1.0
        return score <= threshold, score

    def detect_state(self, screenshot: Optional[np.ndarray]):
        if screenshot is None:
            return EntryState.UNKNOWN, 1.0
        candidates = (
            ("world_map_ready", EntryState.WORLD_MAP_READY, 0.15),
            ("world_map_castle", EntryState.WORLD_MAP_READY, 0.15),
            ("main_city_island", EntryState.MAIN_CITY, 0.48),
            ("main_city_map_menu", EntryState.MAIN_CITY, 0.15),
        )
        best = (EntryState.UNKNOWN, 1.0)
        for name, state, threshold in candidates:
            detected, score = self._detect_frame(
                self.frames.get(name), screenshot, AnchorType.BOTTOM, threshold
            )
            if score < best[1]:
                best = (state if detected else EntryState.UNKNOWN, score)
            if detected:
                return state, score
        return EntryState.UNKNOWN, best[1]

    def find_close_x_button(self, screenshot, threshold=0.12, roi_bounds=None):
        if screenshot is None:
            return None
        h, w = screenshot.shape[:2]
        if h <= BASELINE_HEIGHT:
            return super().find_close_x_button(
                screenshot, threshold=threshold, roi_bounds=roi_bounds or (80, 200, 300, 390)
            )

        # Phone 07 renders this modal at about 1.09x the 400x652 reference
        # assets.  Search only the modal header so a decorative X elsewhere in
        # MAIN_CITY can never authorize the close click.
        y1, y2, x1, x2 = roi_bounds or (120, 230, 300, 390)
        roi = screenshot[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        best_score = 1.0
        best_center = None
        for candidate in (roi, cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)):
            for _, pattern in self.close_patterns:
                for scale in np.arange(1.04, 1.151, 0.01):
                    scaled = cv2.resize(
                        pattern, None, fx=float(scale), fy=float(scale),
                        interpolation=cv2.INTER_LINEAR,
                    )
                    ph, pw = scaled.shape[:2]
                    if candidate.shape[0] < ph or candidate.shape[1] < pw:
                        continue
                    score, _, location, _ = cv2.minMaxLoc(
                        cv2.matchTemplate(candidate, scaled, cv2.TM_SQDIFF_NORMED)
                    )
                    if score < best_score:
                        best_score = float(score)
                        best_center = (x1 + location[0] + pw // 2, y1 + location[1] + ph // 2)
        return best_center if best_score <= threshold else None


class TallViewportBioExplorationTask(BioExplorationTask):
    """BioExplorationTask with center-anchored panel ROIs on a 400x844 phone."""

    @staticmethod
    def _adapt_phone07_box(box, w: int, h: int):
        if h <= BASELINE_HEIGHT:
            return adapt_box_pixel(
                box, w, h, baseline_height=BASELINE_HEIGHT, anchor=AnchorType.CENTER
            )
        (x1, y1), (x2, y2) = box
        scale = PHONE07_UI_SCALE

        def tx(value):
            return int(round((w / 2.0) + ((value * w) - (w / 2.0)) * scale))

        def ty(value):
            return int(round(value * BASELINE_HEIGHT * scale + PHONE07_UI_Y_OFFSET))

        return (
            (max(0, tx(x1)), max(0, ty(y1))),
            (min(w, tx(x2)), min(h, ty(y2))),
        )

    def _box_to_pixel(self, box, w: int, h: int) -> Tuple[int, int]:
        (x1, y1), (x2, y2) = self._adapt_phone07_box(box, w, h)
        return (x1 + x2) // 2, (y1 + y2) // 2

    @staticmethod
    def _scaled_match(roi, pattern, min_scale=1.04, max_scale=1.15):
        best_score = 1.0
        for candidate in (roi, cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)):
            for scale in np.arange(min_scale, max_scale + 0.001, 0.01):
                scaled = cv2.resize(
                    pattern, None, fx=float(scale), fy=float(scale),
                    interpolation=cv2.INTER_LINEAR,
                )
                if candidate.shape[0] < scaled.shape[0] or candidate.shape[1] < scaled.shape[1]:
                    continue
                try:
                    score = float(cv2.minMaxLoc(
                        cv2.matchTemplate(candidate, scaled, cv2.TM_SQDIFF_NORMED)
                    )[0])
                    best_score = min(best_score, score)
                except cv2.error:
                    pass
        return best_score

    def _match_box(self, screenshot, pattern, box, threshold=0.15):
        if screenshot is None or pattern is None:
            return False, 1.0
        h, w = screenshot.shape[:2]
        if h <= BASELINE_HEIGHT:
            return super()._match_box(screenshot, pattern, box, threshold=threshold)
        (x1, y1), (x2, y2) = self._adapt_phone07_box(box, w, h)
        # A small tolerance accommodates animation and the 1 px quantization
        # difference between the raw 1080-wide capture and normalized viewport.
        x1, y1 = max(0, x1 - 5), max(0, y1 - 5)
        x2, y2 = min(w, x2 + 5), min(h, y2 + 5)
        roi = screenshot[y1:y2, x1:x2]
        if roi.size == 0:
            return False, 1.0
        score = self._scaled_match(roi, pattern)
        return score <= threshold, score

    def _detect_pattern(self, name, screenshot, threshold=None):
        detected, score = super()._detect_pattern(name, screenshot, threshold=threshold)
        if detected or name != "title_bio_exploration" or screenshot is None:
            return detected, score
        # Explicit header fallback requested for Phone 07.  This remains tightly
        # bounded to the centered modal header and cannot match MAIN_CITY text.
        pattern = self.patterns[name].image
        roi = screenshot[120:220, 100:300]
        header_score = self._scaled_match(roi, pattern)
        limit = threshold if threshold is not None else self.config.threshold
        return header_score <= limit, min(score, header_score)

    def _detect_slot_tier(self, screenshot, slot_idx):
        if screenshot is None:
            return self.TIER_UNKNOWN, 1.0
        # The parent method's direct tier templates now pass through the
        # scale-aware _match_box above, preserving Purple > Blue > Green.
        return super()._detect_slot_tier(screenshot, slot_idx)


class AuditedAdapter:
    """Input firewall: bounds checks, visual evidence, trace, and BACK gating."""

    def __init__(self, inner: PhoneFarmAdapter):
        self.inner = inner
        self.task: Optional[TallViewportBioExplorationTask] = None
        self.recovery: Optional[TallViewportEntryRecovery] = None
        self.trace = []
        self.safety_violations = []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def bind(self, task, recovery):
        self.task = task
        self.recovery = recovery

    def _record(self, action: str, executed: bool, **details):
        item = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "action": action,
            "executed": executed,
            "task_state": self.task._state.value if self.task is not None else None,
            **details,
        }
        self.trace.append(item)
        print(f"[AUDIT] {json.dumps(item, ensure_ascii=False)}")

    def _inside(self, point, box, w, h):
        (x1, y1), (x2, y2) = self.task._adapt_phone07_box(box, w, h)
        return x1 <= point[0] < x2 and y1 <= point[1] < y2

    def _validate_click(self, x: int, y: int):
        if self.task is None or self.recovery is None:
            return False, "runner_not_bound"
        shot = self.inner.capture_screenshot()
        h, w = shot.shape[:2]
        if not (0 <= x < w and 0 <= y < h and w == 400):
            return False, f"outside_normalized_bounds_400x{h}"
        state = self.task._state
        point = (x, y)

        if state == BioExplorationState.LOCATING_BIO_BUILDING:
            visible, score, coords = self.task._find_floating_radar(shot)
            if visible and coords and abs(coords[0] - x) <= 20 and abs(coords[1] - y) <= 20:
                return True, f"visual_radar(score={score:.4f})"

        if state == BioExplorationState.CLAIMING_REWARDS:
            visible, score = self.task._detect_pattern("btn_bio_claim_reward", shot)
            pat = self.task.patterns.get("btn_bio_claim_reward")
            if visible and pat and self._inside(point, pat.ref_box, w, h):
                return True, f"visual_claim(score={score:.4f})"

        if state == BioExplorationState.REFRESHING_FREE:
            visible, score = self.task._detect_pattern("btn_bio_refresh_free", shot)
            pat = self.task.patterns.get("btn_bio_refresh_free")
            if visible and pat and self._inside(point, pat.ref_box, w, h):
                return True, f"visual_free_refresh(score={score:.4f})"

        if state == BioExplorationState.DISPATCHING_EXPLORE:
            for idx, box in enumerate(self.task.SLOT_EXPLORE_BOXES):
                if self._inside(point, box, w, h) and self.task._is_slot_explorable(shot, idx):
                    return True, f"visual_explore_slot_{idx}"
            pat = self.task.patterns.get("btn_bio_claim_reward")
            claim, claim_score = self.task._detect_pattern("btn_bio_claim_reward", shot)
            mining, mining_score = self.task._detect_pattern("title_bio_mining", shot)
            if pat and self._inside(point, pat.ref_box, w, h) and (claim or mining):
                return True, (
                    f"visual_mining_claim(claim={claim_score:.4f},mining={mining_score:.4f})"
                )

        if state == BioExplorationState.CLOSING_PANEL:
            close = self.recovery.find_close_x_button(shot)
            if close and abs(close[0] - x) <= 3 and abs(close[1] - y) <= 3:
                return True, "visual_close_x"

        return False, "no_visual_evidence_for_current_state"

    def click(self, norm_x: int, norm_y: int):
        x, y = int(norm_x), int(norm_y)
        allowed, evidence = self._validate_click(x, y)
        self._record("click", allowed, normalized={"x": x, "y": y}, evidence=evidence)
        if not allowed:
            self.safety_violations.append(f"Rejected click ({x},{y}): {evidence}")
            raise RuntimeError(self.safety_violations[-1])
        self.inner.click(x, y)

    def swipe(self, x1, y1, x2, y2, duration_ms=500):
        # Live acceptance forbids moving the city to search for an absent icon.
        self._record(
            "swipe_blocked", False,
            normalized={"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2)},
            evidence="fail_closed_no_city_search_swipe",
        )

    def android_keyevent(self, keycode: int):
        allowed = False
        evidence = "back_not_proven_inside_congrats_modal"
        if self.task is not None and int(keycode) == 4:
            shot = self.inner.capture_screenshot()
            congrats, score = self.task._detect_pattern("header_congrats_vi", shot)
            allowed_state = self.task._state in (
                BioExplorationState.CLAIMING_REWARDS,
                BioExplorationState.DISPATCHING_EXPLORE,
            )
            if congrats and allowed_state:
                allowed = True
                evidence = f"visual_congrats_modal(score={score:.4f})"
        self._record("keyevent", allowed, keycode=int(keycode), evidence=evidence)
        if not allowed:
            self.safety_violations.append(f"Rejected keyevent {keycode}: {evidence}")
            raise RuntimeError(self.safety_violations[-1])
        self.inner.android_keyevent(int(keycode))

    def send_key(self, key: str):
        if key == "{ESC}":
            return self.android_keyevent(4)
        self._record("keyevent", False, key=key, evidence="non_back_key_prohibited")
        self.safety_violations.append(f"Rejected key: {key}")
        raise RuntimeError(self.safety_violations[-1])


def foreground_window(adapter: PhoneFarmAdapter) -> str:
    for args in (["shell", "dumpsys", "window"], ["shell", "dumpsys", "activity", "activities"]):
        res = adapter._run_adb_cmd(list(args), timeout=8)
        text = res.stdout.decode("utf-8", errors="ignore")
        lines = [
            line.strip() for line in text.splitlines()
            if any(token in line for token in ("mCurrentFocus", "mFocusedApp", "mResumedActivity"))
        ]
        joined = " | ".join(lines)
        if EXPECTED_PACKAGE in joined:
            return joined
    return ""


def write_trace(adapter: Optional[AuditedAdapter]) -> None:
    payload = {
        "serial": EXPECTED_SERIAL,
        "normalized_viewport": [400, 844],
        "events": adapter.trace if adapter else [],
        "executed_click_count": sum(
            1 for event in (adapter.trace if adapter else [])
            if event["action"] == "click" and event["executed"]
        ),
        "executed_key_count": sum(
            1 for event in (adapter.trace if adapter else [])
            if event["action"] == "keyevent" and event["executed"]
        ),
        "safety_violations": adapter.safety_violations if adapter else [],
    }
    TRACE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def write_report(data: dict) -> None:
    lines = [
        "# BioExplorationTask Live Acceptance — Phone 07",
        "",
        f"- **Timestamp:** {data.get('timestamp', 'N/A')}",
        f"- **Device:** Samsung Galaxy S10+ (SM-G975U1), `{EXPECTED_SERIAL}`",
        "- **Account:** Peach",
        f"- **Foreground:** `{data.get('foreground', 'unverified')}`",
        f"- **Viewport:** `{data.get('viewport', 'unverified')}`",
        f"- **Result:** **{data.get('result', 'TECHNICAL_FAILURE')}**",
        f"- **Final screen:** **{data.get('final_state', 'UNKNOWN')}**",
        f"- **Exit code:** `{data.get('exit_code', 1)}`",
        "",
        "## Evidence",
        "",
        f"- Before: `{BEFORE_PATH.name}` — SHA-256 `{data.get('before_sha256', 'N/A')}`",
        f"- After: `{AFTER_PATH.name}` — SHA-256 `{data.get('after_sha256', 'N/A')}`",
        f"- Executed clicks: `{data.get('clicks', 0)}`",
        f"- Executed keys: `{data.get('keys', 0)}`",
        f"- Free refreshes: `{data.get('refreshes', 0)}`",
        f"- Safety violations: `{data.get('safety_violations', 0)}`",
        "- Premium currency spent: `0` (premium prompts are terminal and no confirmation is permitted)",
        "",
        "## Actions",
        "",
    ]
    actions = data.get("actions") or ["Runner stopped before task execution."]
    lines.extend(f"- {action}" for action in actions)
    if data.get("error"):
        lines += ["", "## Error", "", f"`{data['error']}`"]
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "actions": [],
        "exit_code": 1,
    }
    audited: Optional[AuditedAdapter] = None
    task = None
    result = BioExplorationResult.TECHNICAL_FAILURE

    with LOG_PATH.open("w", encoding="utf-8") as log_handle:
        old_stdout, old_stderr = sys.stdout, sys.stderr
        sys.stdout = Tee(old_stdout, log_handle)
        sys.stderr = Tee(old_stderr, log_handle)
        try:
            print("[LIVE] Starting Phone 07 BioExplorationTask acceptance")
            raw = PhoneFarmAdapter(serial=EXPECTED_SERIAL)
            if raw.serial != EXPECTED_SERIAL:
                raise RuntimeError(f"Serial mismatch: {raw.serial}")
            raw.connect()
            dims = raw.get_normalized_dimensions()
            if dims != (400, 844):
                raise RuntimeError(f"Unexpected normalized viewport: {dims}")
            data["viewport"] = f"{dims[0]}x{dims[1]} (scale={raw.get_scale():.6f})"

            focus = foreground_window(raw)
            if EXPECTED_PACKAGE not in focus:
                raise RuntimeError("AOZ package is not the foreground window")
            data["foreground"] = focus
            print(f"[LIVE] Foreground verified: {focus}")

            audited = AuditedAdapter(raw)
            recovery = TallViewportEntryRecovery(adapter=audited, pattern_dir=str(ROOT / "patterns"))
            task = TallViewportBioExplorationTask(
                adapter=audited,
                config=BioExplorationConfig(pattern_dir=str(ROOT / "patterns" / "NewTasks")),
                entry_recovery=recovery,
                on_progress=lambda step, msg: print(f"[PROGRESS] {step}: {msg}"),
            )
            audited.bind(task, recovery)

            before = raw.capture_screenshot()
            save_png(BEFORE_PATH, before)
            data["before_sha256"] = sha256_file(BEFORE_PATH)
            initial_state, initial_score = recovery.detect_state(before)
            if initial_state != EntryState.MAIN_CITY:
                raise RuntimeError(
                    f"Fail-closed: initial screen is {initial_state.value} (score={initial_score:.4f})"
                )
            data["actions"].append("Verified serial, foreground package, 400x844 viewport, and initial MAIN_CITY.")

            radar_visible, radar_score, _ = task._find_floating_radar(before)
            data["actions"].append(
                f"Preflight radar visibility: {radar_visible} (best score {radar_score:.4f})."
            )
            result = task.run()
            print(f"[LIVE] Task result: {result.value}")

            after = raw.capture_screenshot()
            save_png(AFTER_PATH, after)
            data["after_sha256"] = sha256_file(AFTER_PATH)
            final_state, final_score = recovery.detect_state(after)
            data["final_state"] = final_state.value
            if final_state != EntryState.MAIN_CITY:
                raise RuntimeError(
                    f"Final post-condition failed: {final_state.value} (score={final_score:.4f})"
                )

            executed_clicks = [e for e in audited.trace if e["action"] == "click" and e["executed"]]
            executed_keys = [e for e in audited.trace if e["action"] == "keyevent" and e["executed"]]
            if result == BioExplorationResult.NO_EXPLORATION_AVAILABLE and (executed_clicks or executed_keys):
                raise RuntimeError("Absent-radar branch emitted click/key input")
            if audited.safety_violations:
                raise RuntimeError("Input firewall recorded safety violations")
            accepted_results = {
                BioExplorationResult.NO_EXPLORATION_AVAILABLE,
                BioExplorationResult.EXPLORATION_DISPATCHED,
                BioExplorationResult.ALL_SLOTS_BUSY,
                BioExplorationResult.SUCCESS,
            }
            if result not in accepted_results:
                raise RuntimeError(f"Non-acceptance task result: {result.value}")

            data["result"] = result.value
            data["clicks"] = len(executed_clicks)
            data["keys"] = len(executed_keys)
            data["refreshes"] = sum(
                1 for e in executed_clicks if str(e.get("evidence", "")).startswith("visual_free_refresh")
            )
            data["safety_violations"] = 0
            data["actions"].append(f"Executed BioExplorationTask with result {result.value}.")
            data["actions"].append("Verified final MAIN_CITY with no premium confirmation action.")
            data["exit_code"] = 0
        except Exception as exc:
            data["result"] = result.value
            data["error"] = f"{type(exc).__name__}: {exc}"
            data["safety_violations"] = len(audited.safety_violations) if audited else 0
            print(f"[LIVE][FAIL] {data['error']}")
            traceback.print_exc()
            if audited is not None:
                data["clicks"] = sum(
                    1 for e in audited.trace if e["action"] == "click" and e["executed"]
                )
                data["keys"] = sum(
                    1 for e in audited.trace if e["action"] == "keyevent" and e["executed"]
                )
            try:
                if 'raw' in locals():
                    after = raw.capture_screenshot()
                    save_png(AFTER_PATH, after)
                    data["after_sha256"] = sha256_file(AFTER_PATH)
            except Exception as capture_exc:
                print(f"[LIVE][FAIL] Could not capture failure-state AFTER image: {capture_exc}")
        finally:
            write_trace(audited)
            write_report(data)
            sys.stdout, sys.stderr = old_stdout, old_stderr

    print(f"RESULT={data.get('result')}")
    print(f"BEFORE_SHA256={data.get('before_sha256', 'N/A')}")
    print(f"AFTER_SHA256={data.get('after_sha256', 'N/A')}")
    print(f"FINAL_STATE={data.get('final_state', 'UNKNOWN')}")
    print(f"CLICKS={data.get('clicks', 0)} KEYS={data.get('keys', 0)}")
    print(f"REPORT={REPORT_PATH}")
    return int(data["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
