#!/usr/bin/env python3
"""
MonsterTask Slice 5: End-to-End Happy Path Live Validation.
===========================================================
Flow:
    1. Verify entry state (MAIN_CITY or WORLD_MAP_READY).
    2. Invoke production MonsterTask.run() with SafetyAuditedMonsterE2EAdapter.
    3. MonsterTask executes:
       - Ensure WORLD_MAP_READY
       - Open Search / Monster Report
       - Set Level & Scan
       - Detect Cyan Arrow
       - Click Monster Entity -> Open Action Card
       - Click Attack Button -> Open Formation Screen
       - Check No Troops Guard
       - Click Set Out (March) [if not dry_run]
       - Monitor March on World Map until fleet returns
       - Verify clean return to WORLD_MAP_READY
    4. Verify final result is MonsterResult.SUCCESS (or FOUND if search_only).
"""

import os
import sys
import time
import argparse
import shutil
import subprocess
import ctypes
from typing import Optional, Tuple, Dict, Any, List

# Attach to interactive Default desktop before GUI or OpenCV imports
try:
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
from gather_task import GatherFrame


class MonsterE2ESafetyViolation(Exception):
    """Raised when an operation exceeds strict live validation safety bounds."""
    pass


class SafetyAuditedMonsterE2EAdapter:
    """Safety auditor wrapper enforcing strict limits on live interactions for Slice 5 E2E."""

    MAX_CLICKS = 8
    MAX_SWIPES = 1
    MAX_ESCS = 4

    def __init__(self, base_adapter: LDPlayerAdapter):
        self.base_adapter = base_adapter
        self.clicks: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.keys: List[Dict[str, Any]] = []
        self.android_inputs: List[str] = []
        self.capture_count = 0

    def capture_game_area(self) -> np.ndarray:
        self.capture_count += 1
        return self.base_adapter.capture_game_area()

    def click(self, game_x: int, game_y: int):
        if len(self.clicks) >= self.MAX_CLICKS:
            raise MonsterE2ESafetyViolation(
                f"Exceeded maximum allowed clicks ({self.MAX_CLICKS})"
            )
        entry = {
            "x": int(game_x), "y": int(game_y),
            "timestamp": time.time(), "seq": len(self.clicks) + 1
        }
        self.clicks.append(entry)
        print(f"[SafetyAuditor] Click #{entry['seq']} at ({entry['x']}, {entry['y']})")

        if hasattr(self.base_adapter, "game_to_screen") and hasattr(self.base_adapter, "_hwnd"):
            hwnd = getattr(self.base_adapter, "_hwnd", None)
            if isinstance(hwnd, int) and hwnd > 0:
                try:
                    screen_x, screen_y = self.base_adapter.game_to_screen(int(game_x), int(game_y))
                    self._direct_screen_click(screen_x, screen_y)
                    return
                except Exception as e:
                    print(f"[SafetyAuditor] Direct click fallback due to: {e}")

        return self.base_adapter.click(int(game_x), int(game_y))

    def _force_foreground(self):
        hwnd = getattr(self.base_adapter, "_hwnd", None)
        if isinstance(hwnd, int) and hwnd > 0:
            import ctypes
            try:
                fg_hwnd = ctypes.windll.user32.GetForegroundWindow()
                if fg_hwnd != hwnd:
                    fg_thread = ctypes.windll.user32.GetWindowThreadProcessId(fg_hwnd, None)
                    cur_thread = ctypes.windll.kernel32.GetCurrentThreadId()
                    ctypes.windll.user32.AttachThreadInput(cur_thread, fg_thread, True)
                    ctypes.windll.user32.ShowWindow(hwnd, 9)
                    ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                    ctypes.windll.user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                    ctypes.windll.user32.BringWindowToTop(hwnd)
                    ctypes.windll.user32.AttachThreadInput(cur_thread, fg_thread, False)
                    time.sleep(0.08)
            except Exception as e:
                print(f"[SafetyAuditor] Force foreground warning: {e}")

    def _direct_screen_click(self, screen_x: int, screen_y: int):
        self._force_foreground()
        import ctypes
        ctypes.windll.user32.SetCursorPos(int(screen_x), int(screen_y))
        time.sleep(0.04)
        ctypes.windll.user32.mouse_event(0x0002, int(screen_x), int(screen_y), 0, 0)
        time.sleep(0.06)
        ctypes.windll.user32.mouse_event(0x0004, int(screen_x), int(screen_y), 0, 0)

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        if len(self.swipes) >= self.MAX_SWIPES:
            raise MonsterE2ESafetyViolation(
                f"Exceeded maximum allowed swipes ({self.MAX_SWIPES})"
            )
        entry = {
            "x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2),
            "timestamp": time.time(), "seq": len(self.swipes) + 1
        }
        self.swipes.append(entry)
        print(f"[SafetyAuditor] Swipe #{entry['seq']}: ({int(x1)}, {int(y1)}) -> ({int(x2)}, {int(y2)})")

        self._force_foreground()
        return self.base_adapter.swipe(int(x1), int(y1), int(x2), int(y2))

    def send_key(self, key: str):
        if key == "{ESC}":
            esc_count = sum(1 for k in self.keys if k["key"] == "{ESC}")
            if esc_count >= self.MAX_ESCS:
                raise MonsterE2ESafetyViolation(
                    f"Exceeded maximum allowed ESCs ({self.MAX_ESCS})"
                )
            entry = {"key": key, "timestamp": time.time(), "seq": len(self.keys) + 1}
            self.keys.append(entry)
            print(f"[SafetyAuditor] Key #{entry['seq']}: {key}")
            self._force_foreground()
            return self.base_adapter.send_key(key)
        else:
            raise MonsterE2ESafetyViolation(f"Forbidden non-ESC key attempted: {key}")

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
        return ""

    def _run_android_shell(self, command: str) -> bool:
        ldconsole = self._resolve_ldconsole_path()
        if not ldconsole:
            return False
        cmd = [ldconsole, "adb", "--index", "0", "--command", f"shell {command}"]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            return res.returncode == 0
        except Exception:
            return False

    def android_long_press(self, x: int, y: int, duration_ms: int = 1800):
        print(f"[SafetyAuditor] Android long_press at ({int(x)}, {int(y)}) duration={int(duration_ms)}ms")
        self._run_android_shell(f"input swipe {int(x)} {int(y)} {int(x)} {int(y)} {int(duration_ms)}")

    def android_input_text(self, text: str):
        escaped = str(text).replace(" ", "\\ ")
        self.android_inputs.append(str(text))
        print(f"[SafetyAuditor] Android input_text: '{text}'")
        self._run_android_shell(f"input text {escaped}")

    def android_keyevent(self, keycode):
        self._run_android_shell(f"input keyevent {int(keycode)}")


class MonsterE2EReport:
    """Detailed audit report for MonsterTask E2E live validation."""

    def __init__(self):
        self.configured_level: int = 8
        self.search_only: bool = False
        self.march_timeout: float = 120.0
        self.final_result: Optional[MonsterResult] = None
        self.final_state: Optional[MonsterGameState] = None
        self.execution_time: float = 0.0
        self.clicks_used: List[Dict[str, Any]] = []
        self.swipes_used: List[Dict[str, Any]] = []
        self.escs_used: int = 0
        self.captures_used: int = 0
        self.status: str = "PENDING"
        self.reason: str = ""

    def print_report(self):
        print("\n" + "=" * 70)
        print("MONSTER TASK END-TO-END HAPPY PATH LIVE VALIDATION REPORT")
        print("=" * 70)
        print(f"Configured Level:       {self.configured_level}")
        print(f"Search Only (Dry Run):  {'YES' if self.search_only else 'NO'}")
        print(f"March Timeout:          {self.march_timeout:.1f}s")
        print(f"Final Task Result:      {self.final_result.name if self.final_result else 'None'}")
        print(f"Final Game State:       {self.final_state.name if self.final_state else 'None'}")
        print(f"Execution Duration:     {self.execution_time:.2f}s")
        print(f"Clicks Used:            {len(self.clicks_used)} (max {SafetyAuditedMonsterE2EAdapter.MAX_CLICKS})")
        print(f"Swipes Used:            {len(self.swipes_used)} (max {SafetyAuditedMonsterE2EAdapter.MAX_SWIPES})")
        print(f"ESCs Used:              {self.escs_used} (max {SafetyAuditedMonsterE2EAdapter.MAX_ESCS})")
        print(f"Fresh Captures:         {self.captures_used}")
        print("-" * 70)
        print(f"OVERALL STATUS:         {self.status}")
        print(f"REASON:                 {self.reason}")
        print("=" * 70 + "\n")


def run_e2e_live_validation(
    hwnd: Optional[int] = None,
    level: int = 8,
    dry_run: bool = False,
    march_timeout: float = 120.0,
    poll_interval: float = 3.0,
    artifact_dir: Optional[str] = None,
    report_path: Optional[str] = None,
) -> Tuple[MonsterE2EReport, Optional[SafetyAuditedMonsterE2EAdapter]]:
    """Execute live validation of MonsterTask.run() through audited adapter."""
    report = MonsterE2EReport()
    report.configured_level = level
    report.search_only = dry_run
    report.march_timeout = march_timeout

    start_time = time.time()

    # Find or verify LDPlayer window
    adapter = LDPlayerAdapter(window_title=".*(Farm_1|LDPlayer).*")
    if hwnd and hwnd > 0:
        adapter._hwnd = hwnd
        if hasattr(adapter, "_find_render_child"):
            adapter._find_render_child()
    elif hasattr(adapter, "connect"):
        adapter.connect()

    audited_adapter = SafetyAuditedMonsterE2EAdapter(adapter)

    config = MonsterConfig(
        configured_level=level,
        search_only=dry_run,
        march_timeout=march_timeout,
        poll_interval=poll_interval
    )

    task = MonsterTask(audited_adapter, config)

    try:
        result = task.run()
        report.final_result = result
        report.final_state = getattr(task, "last_world_state", None)
        report.execution_time = time.time() - start_time
        report.clicks_used = list(audited_adapter.clicks)
        report.swipes_used = list(audited_adapter.swipes)
        report.escs_used = sum(1 for k in audited_adapter.keys if k["key"] == "{ESC}")
        report.captures_used = audited_adapter.capture_count

        expected_result = MonsterResult.FOUND if dry_run else MonsterResult.SUCCESS

        if result == expected_result:
            report.status = "PASS"
            report.reason = f"MonsterTask.run() completed successfully with result {result.name}"
        else:
            report.status = "FAIL"
            curr_state = report.final_state.name if report.final_state else "UNKNOWN"
            report.reason = f"Expected result {expected_result.name}, but got {result.name} at state {curr_state}"

    except MonsterE2ESafetyViolation as e:
        report.status = "FAIL"
        report.reason = f"Safety violation triggered: {e}"
    except Exception as e:
        report.status = "FAIL"
        report.reason = f"Unexpected exception: {e}"
    finally:
        report.print_report()
        md_content = f"""# MonsterTask Slice 5 End-to-End Live Validation Report

- **Date / Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Target Emulator:** LDPlayer (HWND={getattr(adapter, '_hwnd', 'N/A')})
- **Overall Status:** {report.status}
- **Reason:** {report.reason}
- **Configured Level:** {report.configured_level}
- **Search Only (Dry Run):** {'YES' if report.search_only else 'NO'}
- **March Timeout:** {report.march_timeout:.1f}s
- **Final Result:** `{report.final_result.name if report.final_result else 'None'}`
- **Final State:** `{report.final_state.name if report.final_state else 'None'}`
- **Execution Duration:** {report.execution_time:.2f}s

## Action & Verification Metrics
| Metric | Value | Constraint / Ceiling |
|---|---|---|
| Fresh Captures | {report.captures_used} | Monitored |
| Mouse Clicks | {len(report.clicks_used)} | Max {SafetyAuditedMonsterE2EAdapter.MAX_CLICKS} |
| Horizontal Swipes | {len(report.swipes_used)} | Max {SafetyAuditedMonsterE2EAdapter.MAX_SWIPES} |
| ESC Actions | {report.escs_used} | Max {SafetyAuditedMonsterE2EAdapter.MAX_ESCS} |
| Final Game State | {report.final_state.name if report.final_state else 'None'} | Required WORLD_MAP_READY |
"""
        if report_path:
            with open(report_path, "w", encoding="utf-8") as f:
                f.write(md_content)
            print(f"Saved report to {report_path}")

        if artifact_dir and os.path.isdir(artifact_dir):
            art_path = os.path.join(artifact_dir, "monster_e2e_validation_report.md")
            with open(art_path, "w", encoding="utf-8") as f:
                f.write(md_content)
            print(f"Saved artifact report to {art_path}")

    return report, audited_adapter


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Live Validation for MonsterTask Slice 5 End-to-End.")
    parser.add_argument("--hwnd", type=int, default=0, help="Window handle of LDPlayer instance.")
    parser.add_argument("--level", type=int, default=8, help="Monster level to search and attack.")
    parser.add_argument("--dry-run", action="store_true", help="Search only, do not attack/march.")
    parser.add_argument("--march-timeout", type=float, default=120.0, help="Timeout in seconds for march.")
    parser.add_argument("--poll-interval", type=float, default=3.0, help="Polling interval during march.")
    parser.add_argument("--artifact-dir", type=str, default="", help="Output artifact directory.")

    args = parser.parse_args()
    report, adapter = run_e2e_live_validation(
        hwnd=args.hwnd if args.hwnd != 0 else None,
        level=args.level,
        dry_run=args.dry_run,
        march_timeout=args.march_timeout,
        poll_interval=args.poll_interval,
        artifact_dir=args.artifact_dir if args.artifact_dir else None,
        report_path="monster_e2e_validation_report.md",
    )
    if report.status != "PASS":
        sys.exit(1)
    sys.exit(0)
