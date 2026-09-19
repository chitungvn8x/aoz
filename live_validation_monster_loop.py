"""
Live Validation Script: Monster Multi-Dispatch Loop on LDPlayer Farm_1.
Task: MONSTER-LOOP-DISPATCH-001

Audited safe execution:
1. Connects to LDPlayer Farm_1 via Direct ADB (emulator-5554).
2. Sets up MonsterTask with fleet_count=3, max_dispatches=2.
3. Executes MonsterTask.run_loop(max_dispatches=2).
   - Dispatch 1: searches monster, applies 33% ratio, dispatches.
   - Dispatch 2: searches monster, applies 50% ratio, dispatches.
   - Handles OUT_OF_MOBILITY or QUEUE_FULL if encountered.
4. Saves proof screenshots to artifact directory.
5. Verifies safe neutral return to WORLD_MAP_READY.
6. Enforces strict safety ceilings (clicks <= 30, swipes <= 4, ESC <= 8).
"""

import os
import sys
import time
import subprocess
from dataclasses import dataclass, field
from typing import Optional, Tuple, List, Dict, Any

import cv2
import numpy as np

from monster_task import MonsterTask, MonsterConfig, MonsterGameState, MonsterResult, MonsterLoopResult
from formation_ratio import calculate_fleet_ratio, apply_formation_ratio
from fleet_tracker import FleetTracker


class MonsterLoopSafetyViolation(Exception):
    """Raised when an operation violates strict safety bounds."""
    pass


class DirectAdbAdapter:
    """Direct ADB adapter executing commands directly against emulator-5554."""

    def __init__(self, serial: str = "emulator-5554", adb_path: str = r"D:\LDPlayer\LDPlayer9\adb.exe"):
        self.serial = serial
        self.adb = adb_path
        self._tmp_remote = "/sdcard/live_cap.png"
        self._tmp_local = r"C:\Users\chitu\.gemini\antigravity\brain\b4df965a-2cab-4a41-b72e-6e6b6a1a8a54\scratch\live_cap.png"
        os.makedirs(os.path.dirname(self._tmp_local), exist_ok=True)

    def connect(self):
        pass

    def capture_game_area(self) -> np.ndarray:
        subprocess.run([self.adb, "-s", self.serial, "shell", "screencap", "-p", self._tmp_remote], check=True)
        subprocess.run([self.adb, "-s", self.serial, "pull", self._tmp_remote, self._tmp_local], check=True, stdout=subprocess.DEVNULL)
        return cv2.imread(self._tmp_local)

    def click(self, x: int, y: int):
        subprocess.run([self.adb, "-s", self.serial, "shell", "input", "tap", str(int(x)), str(int(y))], check=True)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 500):
        subprocess.run([self.adb, "-s", self.serial, "shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(duration_ms))], check=True)

    def send_key(self, key: str):
        if "ESC" in key.upper():
            # Android KEYCODE_BACK = 4
            subprocess.run([self.adb, "-s", self.serial, "shell", "input", "keyevent", "4"], check=True)
        else:
            subprocess.run([self.adb, "-s", self.serial, "shell", "input", "keyevent", str(key)], check=True)


    def android_long_press(self, x: int, y: int, duration_ms: int = 1800):
        subprocess.run([self.adb, "-s", self.serial, "shell", "input", "swipe", str(int(x)), str(int(y)), str(int(x)), str(int(y)), str(int(duration_ms))], check=True)

    def android_input_text(self, text: str):
        subprocess.run([self.adb, "-s", self.serial, "shell", "input", "text", str(text)], check=True)

    def android_keyevent(self, keycode: int):
        subprocess.run([self.adb, "-s", self.serial, "shell", "input", "keyevent", str(int(keycode))], check=True)


class SafetyAuditedMonsterAdapter:
    """Safety wrapper enforcing strict limits on live interactions."""

    MAX_CLICKS = 30
    MAX_SWIPES = 4
    MAX_ESCS = 8

    def __init__(self, base_adapter):
        self.base_adapter = base_adapter
        self.clicks: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.escs: List[float] = []
        self.keyevents: List[int] = []
        self.capture_count = 0

    def capture_game_area(self) -> np.ndarray:
        self.capture_count += 1
        return self.base_adapter.capture_game_area()

    def click(self, x: int, y: int):
        if len(self.clicks) >= self.MAX_CLICKS:
            raise MonsterLoopSafetyViolation(
                f"Exceeded maximum allowed clicks ({self.MAX_CLICKS})"
            )
        entry = {"x": int(x), "y": int(y), "timestamp": time.time(), "seq": len(self.clicks) + 1}
        self.clicks.append(entry)
        print(f"[SafetyAuditor] Click #{len(self.clicks)} at ({x}, {y})")
        return self.base_adapter.click(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        if len(self.swipes) >= self.MAX_SWIPES:
            raise MonsterLoopSafetyViolation(
                f"Exceeded maximum allowed swipes ({self.MAX_SWIPES})"
            )
        self.swipes.append({"from": (x1, y1), "to": (x2, y2), "timestamp": time.time()})
        print(f"[SafetyAuditor] Swipe ({x1}, {y1}) -> ({x2}, {y2})")
        return self.base_adapter.swipe(x1, y1, x2, y2)

    def send_key(self, key: str):
        if "ESC" in key.upper():
            if len(self.escs) >= self.MAX_ESCS:
                raise MonsterLoopSafetyViolation(
                    f"Exceeded maximum allowed ESCs ({self.MAX_ESCS})"
                )
            self.escs.append(time.time())
            print(f"[SafetyAuditor] ESC #{len(self.escs)}")
        return self.base_adapter.send_key(key)


    def android_long_press(self, x: int, y: int, duration_ms: int = 1800):
        print(f"[SafetyAuditor] Long-press at ({x}, {y}) duration={duration_ms}ms")
        return self.base_adapter.android_long_press(x, y, duration_ms)

    def android_input_text(self, text: str):
        print(f"[SafetyAuditor] Input text: '{text}'")
        return self.base_adapter.android_input_text(text)

    def android_keyevent(self, keycode: int):
        print(f"[SafetyAuditor] Keyevent: {keycode}")
        self.keyevents.append(keycode)
        return self.base_adapter.android_keyevent(keycode)


@dataclass
class MonsterLoopLiveReport:
    """Detailed live validation metrics and outcome."""
    success: bool = False
    dispatches_completed: int = 0
    terminal_reason: str = "UNKNOWN"
    final_state: str = "UNKNOWN"
    active_fleets_on_map: int = 0
    duration_s: float = 0.0
    clicks_used: int = 0
    swipes_used: int = 0
    escs_used: int = 0
    fresh_captures: int = 0
    error_message: Optional[str] = None
    proof_screenshots: List[str] = field(default_factory=list)


def run_live_monster_loop(
    max_dispatches: int = 2,
    fleet_count: int = 3,
    configured_level: int = 8,
    artifact_dir: Optional[str] = None
) -> Tuple[MonsterLoopLiveReport, Optional[SafetyAuditedMonsterAdapter]]:
    """Execute live validation of Monster Multi-Dispatch Loop on LDPlayer Farm_1."""
    report = MonsterLoopLiveReport()
    start_time = time.time()

    if artifact_dir is None:
        artifact_dir = "C:/Users/chitu/.gemini/antigravity/brain/b4df965a-2cab-4a41-b72e-6e6b6a1a8a54"

    print("=" * 60)
    print("LIVE VALIDATION: MONSTER MULTI-DISPATCH LOOP (MONSTER-LOOP-DISPATCH-001)")
    print(f"Target: max_dispatches={max_dispatches}, fleet_count={fleet_count}, level={configured_level}")
    print("=" * 60)

    base_adapter = DirectAdbAdapter()
    audited = SafetyAuditedMonsterAdapter(base_adapter)

    config = MonsterConfig(
        configured_level=configured_level,
        search_only=False,
        march_timeout=120.0,
        poll_interval=3.0,
        screenshot_dir=artifact_dir,
        fleet_count=fleet_count,
        max_dispatches=max_dispatches,
    )

    task = MonsterTask(audited, config)

    try:
        loop_res = task.run_loop(max_dispatches=max_dispatches)
        report.dispatches_completed = loop_res.total_dispatches
        report.terminal_reason = loop_res.terminal_reason.value
    except Exception as e:
        report.error_message = f"run_loop exception: {e}"
        print(f"[ERROR] {report.error_message}")
        report.terminal_reason = "EXCEPTION"

    # Capture final state and fleet tracking
    time.sleep(1.0)
    final_sc = audited.capture_game_area()
    final_st, _ = task._detect_state(final_sc)
    report.final_state = final_st.value

    tracker = FleetTracker()
    report.active_fleets_on_map = tracker.count_active_fleets(final_sc)

    # Save final proof screenshot
    proof_final = os.path.join(artifact_dir, "proof_loop_final_world_map.png")
    cv2.imwrite(proof_final, final_sc)
    report.proof_screenshots.append(proof_final)

    report.clicks_used = len(audited.clicks)
    report.swipes_used = len(audited.swipes)
    report.escs_used = len(audited.escs)
    report.fresh_captures = audited.capture_count
    report.duration_s = time.time() - start_time

    # Evaluate success: either reached max_dispatches cleanly OR stopped cleanly on OUT_OF_MOBILITY / QUEUE_FULL
    # while returning to WORLD_MAP_READY
    report.success = bool(
        report.final_state == MonsterGameState.WORLD_MAP_READY.value and
        (
            (report.terminal_reason == MonsterResult.SUCCESS.value and report.dispatches_completed >= 1) or
            report.terminal_reason in (MonsterResult.OUT_OF_MOBILITY.value, MonsterResult.QUEUE_FULL.value)
        )
    )

    print("\n" + "=" * 60)
    print(f"LIVE VALIDATION RESULT: {'PASS' if report.success else 'FAIL'}")
    print(f"Dispatches Completed: {report.dispatches_completed}/{max_dispatches}")
    print(f"Terminal Reason: {report.terminal_reason}")
    print(f"Final State: {report.final_state}")
    print(f"Active Fleets on Map: {report.active_fleets_on_map}")
    print(f"Clicks: {report.clicks_used}/{audited.MAX_CLICKS}")
    print(f"Swipes: {report.swipes_used}/{audited.MAX_SWIPES}")
    print(f"ESCs: {report.escs_used}/{audited.MAX_ESCS}")
    print(f"Total Duration: {report.duration_s:.2f}s")
    print("=" * 60)

    return report, audited


if __name__ == "__main__":
    rep, _ = run_live_monster_loop(max_dispatches=2, fleet_count=3, configured_level=8)
    sys.exit(0 if rep.success else 1)
