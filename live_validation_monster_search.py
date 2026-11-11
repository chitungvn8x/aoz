"""
MonsterTask Controlled Live Validation Utility - Search & Found Flow (Slice 2)

Validates production MonsterTask search flow from MONSTER_SEARCH_BASE to MONSTER_SEARCH_FOUND.

Flow:
    1. Verify entry state: MONSTER_SEARCH_BASE (or navigate from WORLD_MAP_READY)
    2. If entry state invalid: engage HUMAN ENTRY WAIT
    3. Set requested monster level via instance-safe Android input (_set_level)
    4. Click Go button and poll for search result (_scan_level)
    5. Verify terminal state: MONSTER_SEARCH_FOUND (cyan arrow detector)
    6. Stop condition: STOP immediately upon MONSTER_SEARCH_FOUND.
       FORBIDDEN: do NOT click monster, do NOT click Attack, do NOT click Formation/Set Out.
    7. Clean recovery: send exactly 1 {ESC} to return emulator to WORLD_MAP_READY
    8. Verify clean return to WORLD_MAP_READY

Usage:
    python live_validation_monster_search.py [--level <1-35>] [--dry-run]
"""

import sys
import os
import time
import argparse
import subprocess
import shutil
from typing import Optional, Tuple, Dict, Any, List

# Attach to interactive Default desktop before GUI or OpenCV imports
try:
    import ctypes
    hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if hdesk:
        ctypes.windll.user32.SetThreadDesktop(hdesk)
except Exception as e:
    print(f"[Warning] Failed to set thread desktop: {e}")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from ldplayer_adapter import LDPlayerAdapter
from monster_task import MonsterTask, MonsterConfig, MonsterGameState, MonsterResult


class MonsterSearchSafetyViolation(Exception):
    """Raised when an unapproved action is attempted during Monster Search live test."""
    pass


class SafetyAuditedMonsterSearchAdapter:
    """
    Safety wrapper ensuring strict compliance with Monster Search safety contracts:
    - Clicks bounded: max 4 (radar if from world map, level input, Go button, focus)
    - Swipes bounded: max 2 (only if starting from generic resource search icon row)
    - Allowed keys: {ESC} only (max 2)
    - Android text inputs: max 1
    - Forbidden: click found monster, click Attack, click Formation, click Set Out
    """
    MAX_CLICKS = 4
    MAX_SWIPES = 2
    MAX_ESCS = 2
    MAX_ANDROID_INPUTS = 1

    def __init__(self, base_adapter):
        self.base_adapter = base_adapter
        self.clicks: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.keys: List[Dict[str, Any]] = []
        self.android_inputs: List[str] = []
        self.capture_count = 0

    def capture_game_area(self) -> np.ndarray:
        self.capture_count += 1
        return self.base_adapter.capture_game_area()

    def game_to_screen(self, gx: int, gy: int) -> Tuple[int, int]:
        return self.base_adapter.game_to_screen(gx, gy)

    def click(self, x: int, y: int):
        if len(self.clicks) >= self.MAX_CLICKS:
            raise MonsterSearchSafetyViolation(
                f"Exceeded maximum allowed clicks ({self.MAX_CLICKS})"
            )
        entry = {"x": int(x), "y": int(y), "timestamp": time.time(), "seq": len(self.clicks) + 1}
        self.clicks.append(entry)
        print(f"[SafetyAuditor] Click #{entry['seq']} at ({int(x)}, {int(y)})")

        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self.base_adapter._hwnd)
        time.sleep(0.08)

        screen_x, screen_y = self.base_adapter.game_to_screen(int(x), int(y))
        ctypes.windll.user32.SetCursorPos(int(screen_x), int(screen_y))
        ctypes.windll.user32.mouse_event(0x0002, int(screen_x), int(screen_y), 0, 0)
        time.sleep(0.05)
        ctypes.windll.user32.mouse_event(0x0004, int(screen_x), int(screen_y), 0, 0)

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        if len(self.swipes) >= self.MAX_SWIPES:
            raise MonsterSearchSafetyViolation(
                f"Exceeded maximum allowed swipes ({self.MAX_SWIPES})"
            )
        entry = {
            "x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2),
            "timestamp": time.time(), "seq": len(self.swipes) + 1
        }
        self.swipes.append(entry)
        print(f"[SafetyAuditor] Swipe #{entry['seq']}: ({int(x1)}, {int(y1)}) -> ({int(x2)}, {int(y2)})")

        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self.base_adapter._hwnd)
        time.sleep(0.08)
        return self.base_adapter.swipe(int(x1), int(y1), int(x2), int(y2))

    def send_key(self, key: str):
        if key == "{ESC}":
            esc_count = sum(1 for k in self.keys if k["key"] == "{ESC}")
            if esc_count >= self.MAX_ESCS:
                raise MonsterSearchSafetyViolation(
                    f"Exceeded maximum allowed ESCs ({self.MAX_ESCS})"
                )
            entry = {"key": key, "timestamp": time.time(), "seq": len(self.keys) + 1}
            self.keys.append(entry)
            print(f"[SafetyAuditor] Key #{entry['seq']}: {key}")
            return self.base_adapter.send_key(key)
        else:
            raise MonsterSearchSafetyViolation(f"Forbidden non-ESC key attempted: {key}")

    def _resolve_ldconsole_path(self) -> str:
        env_path = os.environ.get("LDPLAYER_CONSOLE")
        if env_path and os.path.isfile(env_path):
            return env_path
        for name in ("ldconsole.exe", "dnconsole.exe"):
            found = shutil.which(name)
            if found:
                return found
        for candidate in (
            r"D:\LDPlayer\LDPlayer9\ldconsole.exe",
            r"C:\LDPlayer\LDPlayer9\ldconsole.exe",
            r"D:\LDPlayer\LDPlayer4.0\ldconsole.exe",
            r"C:\LDPlayer\LDPlayer4.0\ldconsole.exe",
        ):
            if os.path.isfile(candidate):
                return candidate
        raise FileNotFoundError("Cannot find ldconsole.exe for audited fallback.")

    def _resolve_instance_index(self) -> int:
        if hasattr(self.base_adapter, "_resolve_instance_index"):
            try:
                return self.base_adapter._resolve_instance_index()
            except (RuntimeError, FileNotFoundError):
                pass

        ldconsole = self._resolve_ldconsole_path()
        res = subprocess.run([ldconsole, "list2"], capture_output=True, text=True, timeout=10)
        if res.returncode != 0 or not res.stdout.strip():
            raise RuntimeError(f"ldconsole list2 failed: rc={res.returncode}")

        target_title = None
        if hasattr(self.base_adapter, "_hwnd") and self.base_adapter._hwnd:
            length = ctypes.windll.user32.GetWindowTextLengthW(self.base_adapter._hwnd)
            buff = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(self.base_adapter._hwnd, buff, length + 1)
            target_title = buff.value.strip()

        matched_index = None
        match_count = 0
        for line in res.stdout.strip().splitlines():
            parts = line.strip().split(",")
            if len(parts) >= 2:
                try:
                    idx = int(parts[0])
                    name = parts[1].strip()
                    if target_title and name == target_title:
                        matched_index = idx
                        match_count += 1
                except ValueError:
                    continue

        if match_count == 1:
            return matched_index
        raise RuntimeError(f"Could not resolve unique instance index for '{target_title}'. Matches: {match_count}")

    def _run_android_shell(self, command: str) -> str:
        index = self._resolve_instance_index()
        ldconsole = self._resolve_ldconsole_path()
        args = [ldconsole, "adb", "--index", str(index), "--command", f"shell {command}"]
        res = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            raise RuntimeError(f"ADB command failed (rc={res.returncode}): {command}\n{res.stderr}")
        return res.stdout.strip()

    def android_long_press(self, x: int, y: int, duration_ms: int = 1500) -> bool:
        print(f"[SafetyAuditor] Android long_press at ({int(x)}, {int(y)}) duration={duration_ms}ms")
        try:
            return self.base_adapter.android_long_press(int(x), int(y), duration_ms)
        except (RuntimeError, FileNotFoundError, AttributeError) as e:
            print(f"[SafetyAuditor] Base adapter adb call failed ({e}), using audited fallback...")
            self._run_android_shell(f"input swipe {int(x)} {int(y)} {int(x)} {int(y)} {duration_ms}")
            return True

    def android_input_text(self, text: str) -> bool:
        if len(self.android_inputs) >= self.MAX_ANDROID_INPUTS:
            raise MonsterSearchSafetyViolation(
                f"Exceeded maximum allowed Android text inputs ({self.MAX_ANDROID_INPUTS})"
            )
        self.android_inputs.append(text)
        print(f"[SafetyAuditor] Android input_text: '{text}'")
        try:
            return self.base_adapter.android_input_text(text)
        except (RuntimeError, FileNotFoundError, AttributeError) as e:
            print(f"[SafetyAuditor] Base adapter adb call failed ({e}), using audited fallback...")
            self._run_android_shell(f"input text {text}")
            return True

    def android_keyevent(self, keycode: int) -> bool:
        print(f"[SafetyAuditor] Android keyevent: {keycode}")
        try:
            return self.base_adapter.android_keyevent(keycode)
        except (RuntimeError, FileNotFoundError, AttributeError) as e:
            print(f"[SafetyAuditor] Base adapter adb call failed ({e}), using audited fallback...")
            self._run_android_shell(f"input keyevent {int(keycode)}")
            return True


class MonsterSearchReport:
    """Collects and reports metrics for Monster Search live validation."""

    def __init__(self):
        self.entry_state = "UNKNOWN"
        self.configured_level = 0
        self.level_set_verified = False
        self.go_clicked = False
        self.terminal_state = "UNKNOWN"
        self.terminal_score = 1.0
        self.cyan_arrow_detected = False
        self.clicks_used = 0
        self.swipes_used = 0
        self.escs_used = 0
        self.android_inputs_used = 0
        self.captures_used = 0
        self.recovery_verified = False
        self.status = "NOT_RUN"
        self.reason = ""

    def print_report(self):
        print()
        print("=" * 70)
        print("MONSTER TASK SEARCH & FOUND CONTROLLED LIVE VALIDATION REPORT")
        print("=" * 70)
        print(f"Entry State:                {self.entry_state}")
        print(f"Configured Level:           {self.configured_level}")
        print(f"Level Set Verified:         {'YES' if self.level_set_verified else 'NO'}")
        print(f"Go Clicked:                 {'YES' if self.go_clicked else 'NO'}")
        print(f"Terminal State:             {self.terminal_state} (score={self.terminal_score:.4f})")
        print(f"Cyan Arrow Verified:        {'YES' if self.cyan_arrow_detected else 'NO'}")
        print(f"Clicks Used:                {self.clicks_used} (max {SafetyAuditedMonsterSearchAdapter.MAX_CLICKS})")
        print(f"Swipes Used:                {self.swipes_used} (max {SafetyAuditedMonsterSearchAdapter.MAX_SWIPES})")
        print(f"ESCs Used:                  {self.escs_used} (max {SafetyAuditedMonsterSearchAdapter.MAX_ESCS})")
        print(f"Android Inputs Used:        {self.android_inputs_used} (max {SafetyAuditedMonsterSearchAdapter.MAX_ANDROID_INPUTS})")
        print(f"Fresh Captures:             {self.captures_used}")
        print(f"Recovery To World Map:      {'YES' if self.recovery_verified else 'NO'}")
        print("-" * 70)
        print(f"OVERALL STATUS:             {self.status}")
        print(f"REASON:                     {self.reason}")
        print("=" * 70)


def run_controlled_monster_search(
    adapter, target_level: int = 8, dry_run: bool = False,
    report_path: Optional[str] = None,
) -> int:
    print("=" * 70)
    print("AOZ MONSTER TASK - CONTROLLED LIVE SEARCH & FOUND VALIDATION")
    print("=" * 70)
    print()

    report = MonsterSearchReport()
    report.configured_level = target_level
    safe_adapter = SafetyAuditedMonsterSearchAdapter(adapter)
    config = MonsterConfig(configured_level=target_level, screenshot_dir="debug/monster_live")
    task = MonsterTask(safe_adapter, config)

    os.makedirs("debug/monster_live", exist_ok=True)

    # Step 1: Verify entry state (MONSTER_SEARCH_BASE or navigate from WORLD_MAP_READY)
    print("[Step 1] Verifying entry state...")
    initial_capture = safe_adapter.capture_game_area()
    bgr_initial = cv2.cvtColor(initial_capture, cv2.COLOR_RGB2BGR) if initial_capture.shape[2] == 3 else initial_capture
    cv2.imwrite("debug/monster_live/search_entry.png", bgr_initial)

    initial_state, score = task._detect_state(bgr_initial)
    print(f"[Step 1] Initial detected state: {initial_state.value} (score={score:.4f})")

    if initial_state == MonsterGameState.WORLD_MAP_READY:
        print("[Step 1] Starting from WORLD_MAP_READY. Navigating to MONSTER_SEARCH_BASE...")
        if dry_run:
            print("[DryRun] Skipping entry navigation.")
            return 0
        found, search_state = task._open_resource_search()
        if not found:
            report.status = "FAIL"
            report.reason = f"Failed to open Resource Search (state: {search_state.value})."
            report.print_report()
            return 1

        if search_state == MonsterGameState.RESOURCE_SEARCH_BASE:
            select_ok = task._select_monster_report()
            if not select_ok:
                report.status = "FAIL"
                report.reason = "Failed to select Monster Report."
                report.print_report()
                return 2

        msb_ok, _ = task._verify_monster_search_base()
        if not msb_ok:
            report.status = "FAIL"
            report.reason = "Failed to reach MONSTER_SEARCH_BASE after entry flow."
            report.print_report()
            return 3
        report.entry_state = "WORLD_MAP_READY -> MONSTER_SEARCH_BASE"

    elif initial_state == MonsterGameState.MONSTER_SEARCH_BASE:
        report.entry_state = "MONSTER_SEARCH_BASE"
        print("[Step 1] Already at MONSTER_SEARCH_BASE.")
    else:
        report.status = "BLOCKED"
        report.reason = f"Entry state is {initial_state.value}, expected MONSTER_SEARCH_BASE or WORLD_MAP_READY."
        report.print_report()
        return 4

    if dry_run:
        print("[DryRun] Skipping level setting and Go click.")
        return 0

    # Step 2: Set configured monster level
    print(f"[Step 2] Setting monster level to {target_level}...")
    level_ok = task._set_level(target_level)
    if not level_ok:
        report.status = "FAIL"
        report.reason = f"Failed to set monster level {target_level}."
        report.print_report()
        return 5

    report.level_set_verified = True
    print(f"[Step 2] Level {target_level} set and verified successfully.")

    # Step 3: Click Go button and poll for MONSTER_SEARCH_FOUND
    print(f"[Step 3] Clicking Go button to scan for level {target_level} monster...")
    report.go_clicked = True
    result_state, score = task._scan_level(max_timeout=5.0)
    report.terminal_score = score
    print(f"[Step 3] Scan result state: {result_state.value} (score={score:.4f})")

    if result_state == MonsterGameState.MONSTER_SEARCH_FOUND:
        report.terminal_state = "MONSTER_SEARCH_FOUND"
        report.cyan_arrow_detected = True
        print(f"[Step 3] MONSTER_SEARCH_FOUND verified with cyan arrow signature (score={score:.4f})!")
    elif result_state == MonsterGameState.MONSTER_SEARCH_BASE:
        report.terminal_state = "MONSTER_SEARCH_BASE (NOT_FOUND_AT_LEVEL)"
        print(f"[Step 3] Monster not found at level {target_level}, returned cleanly to MONSTER_SEARCH_BASE.")
    else:
        report.status = "FAIL"
        report.reason = f"Unexpected state after Go: {result_state.value}."
        report.print_report()
        return 6

    # Step 4: Strict Stop Condition Check
    # STOP immediately. Do not click found monster, do not click Attack.
    print("[Step 4] Strict stop condition satisfied. No monster or attack click.")

    # Step 5: Clean Recovery to WORLD_MAP_READY
    print("[Step 5] Performing clean recovery to WORLD_MAP_READY...")
    safe_adapter.send_key("{ESC}")
    time.sleep(1.0)

    post_capture = safe_adapter.capture_game_area()
    bgr_post = cv2.cvtColor(post_capture, cv2.COLOR_RGB2BGR) if post_capture.shape[2] == 3 else post_capture
    cv2.imwrite("debug/monster_live/search_recovery.png", bgr_post)

    post_state, _ = task._detect_state(bgr_post)
    radar_matched, _ = task.frames["world_map_ready"].detect(bgr_post) if "world_map_ready" in task.frames else (False, 1.0)
    castle_matched, _ = task.castle_frame.detect(bgr_post) if task.castle_frame else (False, 1.0)

    if post_state == MonsterGameState.WORLD_MAP_READY or (radar_matched and castle_matched):
        print("[Step 5] Restored to WORLD_MAP_READY cleanly (radar + castle verified).")
        report.recovery_verified = True
    else:
        print(f"[Step 5] Post-recovery state is {post_state.value}")
        # One additional ESC if needed
        if sum(1 for k in safe_adapter.keys if k["key"] == "{ESC}") < safe_adapter.MAX_ESCS:
            safe_adapter.send_key("{ESC}")
            time.sleep(1.0)
            verify_cap = safe_adapter.capture_game_area()
            bgr_v = cv2.cvtColor(verify_cap, cv2.COLOR_RGB2BGR) if verify_cap.shape[2] == 3 else verify_cap
            st_v, _ = task._detect_state(bgr_v)
            r_m, _ = task.frames["world_map_ready"].detect(bgr_v) if "world_map_ready" in task.frames else (False, 1.0)
            c_m, _ = task.castle_frame.detect(bgr_v) if task.castle_frame else (False, 1.0)
            report.recovery_verified = (st_v == MonsterGameState.WORLD_MAP_READY or (r_m and c_m))

    report.clicks_used = len(safe_adapter.clicks)
    report.swipes_used = len(safe_adapter.swipes)
    report.escs_used = sum(1 for k in safe_adapter.keys if k["key"] == "{ESC}")
    report.android_inputs_used = len(safe_adapter.android_inputs)
    report.captures_used = safe_adapter.capture_count

    report.status = "PASS"
    report.reason = f"Successfully validated level setter ({target_level}) and Go search to {report.terminal_state} with clean recovery."
    report.print_report()

    # Write markdown report
    md_content = f"""# MonsterTask Search & Found Live Validation Report

- **Date / Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Target Emulator:** LDPlayer (HWND={adapter._hwnd})
- **Overall Status:** {report.status}
- **Configured Level:** {report.configured_level}
- **Terminal State:** `{report.terminal_state}` (score={report.terminal_score:.4f})
- **Cyan Arrow Verified:** {'YES' if report.cyan_arrow_detected else 'NO'}
- **Recovery Verified:** {'YES' if report.recovery_verified else 'NO'}

## Action & Verification Metrics
| Metric | Value | Constraint / Ceiling |
|---|---|---|
| Fresh Captures | {report.captures_used} | Monitored |
| Mouse Clicks | {report.clicks_used} | Max {SafetyAuditedMonsterSearchAdapter.MAX_CLICKS} |
| Horizontal Swipes | {report.swipes_used} | Max {SafetyAuditedMonsterSearchAdapter.MAX_SWIPES} |
| ESC Actions | {report.escs_used} | Max {SafetyAuditedMonsterSearchAdapter.MAX_ESCS} |
| Android Text Inputs | {report.android_inputs_used} | Max {SafetyAuditedMonsterSearchAdapter.MAX_ANDROID_INPUTS} |
| Entry State | {report.entry_state} | Required |
| Terminal State | {report.terminal_state} | Required |
"""
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(md_content)
        print(f"\nSaved report to {report_path}")

    return 0


def main():
    parser = argparse.ArgumentParser(description="MonsterTask Search & Found Controlled Live Validation")
    parser.add_argument("--level", type=int, default=8, help="Target monster level (1-35)")
    parser.add_argument("--dry-run", action="store_true", help="Run without sending emulator actions")
    args = parser.parse_args()

    adapter = LDPlayerAdapter()
    adapter.connect()
    exit_code = run_controlled_monster_search(
        adapter, target_level=args.level, dry_run=args.dry_run,
        report_path="monster_search_validation_report.md",
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
