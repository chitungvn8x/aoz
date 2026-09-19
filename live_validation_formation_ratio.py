"""
Live Validation Script: Formation Ratio Adjustment on LDPlayer Farm_1.
Task: SHARED-FORMATION-RATIO-001

Audited safe execution:
1. Connects to LDPlayer Farm_1 via Direct ADB / Win32.
2. Runs MonsterTask with fleet_count=3 (Fleet 1/3 -> target ratio 33%).
3. Enters Formation Screen, applies ratio 33% via ADB input.
4. Saves proof screenshot proof_formation_ratio_33.png.
5. Dispatches fleet, monitors march completion, restores WORLD_MAP_READY.
6. Enforces strict safety ceilings (clicks <= 8, swipes <= 1, ESC <= 4).
"""

import os
import sys
import time
import subprocess
from dataclasses import dataclass, field
from typing import Optional, Tuple, List, Dict, Any

import cv2
import numpy as np

from ldplayer_adapter import LDPlayerAdapter
from monster_task import MonsterTask, MonsterConfig, MonsterGameState, MonsterResult
from formation_ratio import calculate_fleet_ratio, apply_formation_ratio
from gather_task import GatherFrame


class FormationRatioSafetyViolation(Exception):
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
        if key.upper() == "ESC":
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


class SafetyAuditedFormationAdapter:
    """Safety wrapper enforcing strict limits on live interactions."""

    MAX_CLICKS = 8
    MAX_SWIPES = 1
    MAX_ESCS = 4

    def __init__(self, base_adapter):
        self.base_adapter = base_adapter
        self.clicks: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.escs: List[float] = []
        self.text_inputs: List[str] = []
        self.capture_count = 0

    def capture_game_area(self) -> np.ndarray:
        self.capture_count += 1
        return self.base_adapter.capture_game_area()

    def click(self, x: int, y: int):
        if len(self.clicks) >= self.MAX_CLICKS:
            raise FormationRatioSafetyViolation(
                f"Exceeded maximum allowed clicks ({self.MAX_CLICKS})"
            )
        entry = {"x": int(x), "y": int(y), "timestamp": time.time(), "seq": len(self.clicks) + 1}
        self.clicks.append(entry)
        print(f"[SafetyAuditor] Click #{len(self.clicks)} at ({x}, {y})")
        return self.base_adapter.click(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        if len(self.swipes) >= self.MAX_SWIPES:
            raise FormationRatioSafetyViolation(
                f"Exceeded maximum allowed swipes ({self.MAX_SWIPES})"
            )
        self.swipes.append({"from": (x1, y1), "to": (x2, y2), "timestamp": time.time()})
        print(f"[SafetyAuditor] Swipe ({x1}, {y1}) -> ({x2}, {y2})")
        return self.base_adapter.swipe(x1, y1, x2, y2)

    def send_key(self, key: str):
        if key.upper() == "ESC":
            if len(self.escs) >= self.MAX_ESCS:
                raise FormationRatioSafetyViolation(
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
        self.text_inputs.append(text)
        return self.base_adapter.android_input_text(text)

    def android_keyevent(self, keycode: int):
        print(f"[SafetyAuditor] Keyevent: {keycode}")
        return self.base_adapter.android_keyevent(keycode)


@dataclass
class FormationRatioLiveReport:
    """Detailed live validation metrics and outcome."""
    success: bool = False
    configured_level: int = 8
    fleet_count: int = 3
    target_ratio: int = 33
    ratio_applied: bool = False
    task_result: str = "UNKNOWN"
    final_state: str = "UNKNOWN"
    duration_s: float = 0.0
    clicks_used: int = 0
    swipes_used: int = 0
    escs_used: int = 0
    fresh_captures: int = 0
    text_inputs: List[str] = field(default_factory=list)
    proof_screenshot: Optional[str] = None
    error_message: Optional[str] = None


def run_live_formation_ratio_validation(
    artifact_dir: Optional[str] = None
) -> Tuple[FormationRatioLiveReport, Optional[SafetyAuditedFormationAdapter]]:
    """Execute live validation of formation ratio via MonsterTask on LDPlayer Farm_1."""
    report = FormationRatioLiveReport()
    start_time = time.time()

    if artifact_dir is None:
        artifact_dir = "C:/Users/chitu/.gemini/antigravity/brain/b4df965a-2cab-4a41-b72e-6e6b6a1a8a54"

    print("=" * 60)
    print("LIVE VALIDATION: SHARED FORMATION TROOP RATIO (100 / N FLEETS)")
    print("=" * 60)

    # 1. Connect Adapter (Direct ADB)
    base_adapter = DirectAdbAdapter()
    audited = SafetyAuditedFormationAdapter(base_adapter)

    # 2. Configure MonsterTask with fleet_count=3
    config = MonsterConfig(
        configured_level=8,
        search_only=False,
        march_timeout=120.0,
        poll_interval=3.0,
        screenshot_dir=artifact_dir,
        fleet_count=3,
    )

    task = MonsterTask(audited, config)

    # 3. Execute MonsterTask.run()
    try:
        result = task.run()
        report.task_result = result.value
        report.final_state = task.last_world_state.value if task.last_world_state else "UNKNOWN"
    except Exception as e:
        report.error_message = f"MonsterTask execution exception: {e}"
        print(f"[ERROR] {report.error_message}")
        report.task_result = "EXCEPTION"

    report.clicks_used = len(audited.clicks)
    report.swipes_used = len(audited.swipes)
    report.escs_used = len(audited.escs)
    report.fresh_captures = audited.capture_count
    report.text_inputs = audited.text_inputs
    report.duration_s = time.time() - start_time

    # Check ratio applied
    report.ratio_applied = ("33" in audited.text_inputs)
    proof_file = os.path.join(artifact_dir, "proof_formation_ratio_33.png")
    if os.path.exists(proof_file):
        report.proof_screenshot = proof_file

    report.success = bool(
        report.task_result == MonsterResult.SUCCESS.value and
        report.ratio_applied and
        report.final_state == MonsterGameState.WORLD_MAP_READY.value
    )

    print("\n" + "=" * 60)
    print(f"LIVE VALIDATION RESULT: {'PASS' if report.success else 'FAIL'}")
    print(f"Task Result: {report.task_result}")
    print(f"Final State: {report.final_state}")
    print(f"Ratio 33% Applied: {report.ratio_applied}")
    print(f"Clicks: {report.clicks_used}/{audited.MAX_CLICKS}")
    print(f"Swipes: {report.swipes_used}/{audited.MAX_SWIPES}")
    print(f"ESCs: {report.escs_used}/{audited.MAX_ESCS}")
    print(f"Inputs: {report.text_inputs}")
    print(f"Proof Screenshot: {report.proof_screenshot}")
    print(f"Total Duration: {report.duration_s:.2f}s")
    print("=" * 60)

    return report, audited


if __name__ == "__main__":
    rep, _ = run_live_formation_ratio_validation()
    sys.exit(0 if rep.success else 1)
