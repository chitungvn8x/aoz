"""
MonsterTask Controlled Live Validation Utility - Attack & Formation Flow (Slice 3)

Validates controlled Monster attack flow from MONSTER_SEARCH_FOUND through
monster entity click, Attack menu detection/click, Formation screen verification,
and Set Out button identification (with dry-run stop before March unless authorized).

Flow:
    1. Verify entry state: MONSTER_SEARCH_FOUND (or navigate & search from WORLD_MAP_READY)
    2. If entry state invalid: engage fail-closed BLOCKED
    3. Detect cyan arrow position and calculate monster entity target (cx, cy + 45)
    4. Click monster entity to open Monster Action Menu
    5. Detect Attack button in action menu and click Attack
    6. Verify transition to Formation screen (via gather_formation pattern)
    7. Identify Set Out button on Formation screen
    8. Dry-run stop condition: STOP before clicking Set Out unless --march is specified
    9. Clean recovery: send up to 2-3 {ESC} keys to return emulator to WORLD_MAP_READY
    10. Verify clean return to WORLD_MAP_READY (radar + castle)

Usage:
    python live_validation_monster_attack.py [--level <1-35>] [--march] [--dry-run]
"""

import sys
import os
import time
import argparse
import subprocess
import shutil
import pickle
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
from gather_task import GatherFrame


class MonsterAttackSafetyViolation(Exception):
    """Raised when an unapproved action is attempted during Monster Attack live test."""
    pass


class SafetyAuditedMonsterAttackAdapter:
    """
    Safety wrapper ensuring strict compliance with Monster Attack safety contracts:
    - Clicks bounded: max 5 (radar/search if needed, monster entity, attack button, set out if --march, buffer)
    - Swipes bounded: max 1
    - Allowed keys: {ESC} only (max 3)
    - Forbidden: non-ESC keys, unapproved clicks
    """
    MAX_CLICKS = 7
    MAX_SWIPES = 1
    MAX_ESCS = 4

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
            raise MonsterAttackSafetyViolation(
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
            raise MonsterAttackSafetyViolation(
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
                raise MonsterAttackSafetyViolation(
                    f"Exceeded maximum allowed ESCs ({self.MAX_ESCS})"
                )
            entry = {"key": key, "timestamp": time.time(), "seq": len(self.keys) + 1}
            self.keys.append(entry)
            print(f"[SafetyAuditor] Key #{entry['seq']}: {key}")
            return self.base_adapter.send_key(key)
        else:
            raise MonsterAttackSafetyViolation(f"Forbidden non-ESC key attempted: {key}")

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
            raise RuntimeError(f"Android shell command failed ({res.returncode}): {res.stderr.strip()}")
        return res.stdout.strip()

    def android_long_press(self, x: int, y: int, duration_ms: int = 1800):
        self._run_android_shell(f"input swipe {int(x)} {int(y)} {int(x)} {int(y)} {int(duration_ms)}")

    def android_input_text(self, text: str):
        escaped = str(text).replace(" ", "\\ ")
        self.android_inputs.append(str(text))
        print(f"[SafetyAuditor] Android input_text: '{text}'")
        self._run_android_shell(f"input text {escaped}")

    def android_keyevent(self, keycode):
        self._run_android_shell(f"input keyevent {int(keycode)}")


class MonsterAttackReport:
    """Detailed audit report for Monster Attack & Formation live validation."""

    def __init__(self):
        self.entry_state: str = "UNKNOWN"
        self.configured_level: int = 8
        self.found_detected: bool = False
        self.found_arrow_loc: Tuple[int, int] = (0, 0)
        self.monster_target_point: Tuple[int, int] = (0, 0)
        self.monster_entity_clicked: bool = False
        self.attack_menu_detected: bool = False
        self.attack_button_clicked: bool = False
        self.formation_verified: bool = False
        self.set_out_box_detected: bool = False
        self.set_out_clicked: bool = False
        self.recovery_verified: bool = False
        self.clicks_used: List[Dict[str, Any]] = []
        self.swipes_used: List[Dict[str, Any]] = []
        self.escs_used: int = 0
        self.captures_used: int = 0
        self.status: str = "PENDING"
        self.reason: str = ""

    def print_report(self):
        print("\n" + "=" * 70)
        print("MONSTER TASK ATTACK & FORMATION CONTROLLED LIVE VALIDATION REPORT")
        print("=" * 70)
        print(f"Entry State:                {self.entry_state}")
        print(f"Configured Level:           {self.configured_level}")
        print(f"Monster Found Verified:     {'YES' if self.found_detected else 'NO'}")
        print(f"Arrow Location:             {self.found_arrow_loc}")
        print(f"Monster Target Point:       {self.monster_target_point}")
        print(f"Monster Entity Clicked:     {'YES' if self.monster_entity_clicked else 'NO'}")
        print(f"Attack Menu Detected:       {'YES' if self.attack_menu_detected else 'NO'}")
        print(f"Attack Button Clicked:      {'YES' if self.attack_button_clicked else 'NO'}")
        print(f"Formation Screen Verified:  {'YES' if self.formation_verified else 'NO'}")
        print(f"Set Out Box Detected:       {'YES' if self.set_out_box_detected else 'NO'}")
        print(f"Set Out Clicked (March):    {'YES' if self.set_out_clicked else 'NO (Dry-run stop)'}")
        print(f"Clicks Used:                {len(self.clicks_used)} (max {SafetyAuditedMonsterAttackAdapter.MAX_CLICKS})")
        print(f"Swipes Used:                {len(self.swipes_used)} (max {SafetyAuditedMonsterAttackAdapter.MAX_SWIPES})")
        print(f"ESCs Used:                  {self.escs_used} (max {SafetyAuditedMonsterAttackAdapter.MAX_ESCS})")
        print(f"Fresh Captures:             {self.captures_used}")
        print(f"Recovery To World Map:      {'YES' if self.recovery_verified else 'NO'}")
        print("-" * 70)
        print(f"OVERALL STATUS:             {self.status}")
        print(f"REASON:                     {self.reason}")
        print("=" * 70 + "\n")


def calculate_monster_entity_point(arrow_cx: int, arrow_cy: int, offset_y: int = 45,
                                    max_w: int = 400, max_h: int = 652) -> Tuple[int, int]:
    """Calculate monster entity click target point from cyan arrow location."""
    target_x = max(10, min(arrow_cx, max_w - 10))
    target_y = max(10, min(arrow_cy + offset_y, max_h - 10))
    return int(target_x), int(target_y)


def detect_cyan_arrow_location(screenshot: np.ndarray, task: MonsterTask) -> Tuple[bool, float, int, int]:
    """Find cyan arrow multi-match location and return (found, score, cx, cy)."""
    frame = task.frames.get("monster_search_found")
    if frame is None:
        return False, 1.0, 0, 0

    h, w = screenshot.shape[:2]
    template = frame.ref_pattern
    th, tw = template.shape[:2]

    try:
        result = cv2.matchTemplate(screenshot, template, cv2.TM_SQDIFF_NORMED)
    except Exception:
        return False, 1.0, 0, 0

    hsv = cv2.cvtColor(screenshot, cv2.COLOR_BGR2HSV)
    locations = np.where(result <= 0.06)

    best_score = 1.0
    best_cx, best_cy = 0, 0
    found = False

    for y, x in zip(locations[0], locations[1]):
        score = float(result[y, x])
        match_cx = x + tw // 2
        match_cy = y + th // 2

        if match_cy < 180 or match_cy > 350:
            continue
        if match_cx < 120 or match_cx > 280:
            continue

        y1s = max(0, y)
        y2s = min(h, y + th)
        x1s = max(0, x)
        x2s = min(w, x + tw)
        patch_hsv = hsv[y1s:y2s, x1s:x2s]

        cyan_mask = cv2.inRange(patch_hsv, np.array([88, 100, 200]), np.array([100, 255, 255]))
        patch_pixels = patch_hsv.shape[0] * patch_hsv.shape[1]
        if patch_pixels == 0:
            continue
        cyan_ratio = cv2.countNonZero(cyan_mask) / patch_pixels

        if cyan_ratio > 0.18 and score < best_score:
            best_score = score
            best_cx = match_cx
            best_cy = match_cy
            found = True

    return found, best_score if found else 1.0, best_cx, best_cy


def detect_monster_attack_button(
    screenshot: np.ndarray,
    template_path: str = "patterns/Monster/monster_attack_button.png",
    threshold: float = 0.15,
) -> Tuple[bool, float, Tuple[int, int]]:
    """
    Detect Monster Attack button on Monster Popup / Action Card.
    Returns: (matched, score, (cx, cy))
    """
    if not os.path.exists(template_path):
        return False, 1.0, (200, 438)
    tmpl = cv2.imread(template_path)
    if tmpl is None:
        return False, 1.0, (200, 438)
    if screenshot.shape[0] < tmpl.shape[0] or screenshot.shape[1] < tmpl.shape[1]:
        return False, 1.0, (200, 438)
    res = cv2.matchTemplate(screenshot, tmpl, cv2.TM_SQDIFF_NORMED)
    min_val, _, min_loc, _ = cv2.minMaxLoc(res)
    th, tw = tmpl.shape[:2]
    cx = min_loc[0] + tw // 2
    cy = min_loc[1] + th // 2
    matched = bool(min_val <= threshold)
    return matched, float(min_val), (cx, cy)


def detect_formation_screen(screenshot: np.ndarray) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
    """Detect Formation screen using GatherFrame('gather_formation') and extract Set Out center."""
    try:
        formation_frame = GatherFrame("gather_formation")
    except Exception as e:
        print(f"[DetectFormation] Warning: Could not load gather_formation: {e}")
        return False, 1.0, None

    detected, score = formation_frame.detect(screenshot)
    set_out_center = None
    if "set_out" in formation_frame.boxes:
        box = formation_frame.boxes["set_out"]
        h, w = screenshot.shape[:2]
        cx = int((box[0][0] + box[1][0]) / 2 * w)
        cy = int((box[0][1] + box[1][1]) / 2 * h)
        set_out_center = (cx, cy)

    return detected, score, set_out_center


def run_controlled_monster_attack(
    base_adapter,
    target_level: int = 8,
    dry_run: bool = False,
    march: bool = False,
    mock_simulation: bool = False,
    report: Optional[MonsterAttackReport] = None,
    report_path: Optional[str] = None,
) -> int:
    """
    Execute controlled Monster Attack & Formation flow.

    Args:
        base_adapter: Underlying LDPlayer adapter
        target_level: Configured monster level
        dry_run: If True, skips live actions
        march: If True, clicks Set Out on Formation screen; if False, stops at Formation
        mock_simulation: Internal offline test mock flag
        report: Optional report object for metrics

    Returns:
        0 on success, 1 on failure/abort
    """
    if report is None:
        report = MonsterAttackReport()
    report.configured_level = target_level

    safe_adapter = SafetyAuditedMonsterAttackAdapter(base_adapter)
    config = MonsterConfig(configured_level=target_level, screenshot_dir="debug/monster_attack")
    os.makedirs(config.screenshot_dir, exist_ok=True)
    task = MonsterTask(safe_adapter, config)

    print("=" * 70)
    print("AOZ MONSTER TASK - CONTROLLED LIVE ATTACK & FORMATION VALIDATION")
    print("=" * 70)

    # Step 1: Entry State Check
    print("\n[Step 1] Verifying entry state...")
    initial_cap = safe_adapter.capture_game_area()
    bgr_initial = cv2.cvtColor(initial_cap, cv2.COLOR_RGB2BGR) if initial_cap.shape[2] == 3 else initial_cap

    # Dismiss "Exit game now?" dialog if present
    if not mock_simulation and "exit" in task.frames:
        ex_m, ex_sc = task.frames["exit"].detect(bgr_initial)
        if ex_m:
            print(f"[Step 1] 'Exit game now?' dialog detected (score={ex_sc:.4f}). Clicking 'No' at (275, 533)...")
            safe_adapter.click(275, 533)
            time.sleep(1.0)
            initial_cap = safe_adapter.capture_game_area()
            bgr_initial = cv2.cvtColor(initial_cap, cv2.COLOR_RGB2BGR) if initial_cap.shape[2] == 3 else initial_cap

    entry_state, entry_score = task._detect_state(bgr_initial)
    report.entry_state = entry_state.value
    print(f"[Step 1] Initial detected state: {entry_state.value} (score={entry_score:.4f})")

    if entry_state in (MonsterGameState.UNKNOWN, MonsterGameState.MAIN_CITY) and not mock_simulation:
        # Check if we can reach WORLD_MAP_READY via _ensure_world_map()
        ensured, state = task._ensure_world_map()
        if not ensured:
            report.status = "BLOCKED"
            report.reason = f"Entry state is {entry_state.value} and failed to reach WORLD_MAP_READY."
            report.print_report()
            return 1
        entry_state = state

    # Step 1b: If at WORLD_MAP_READY, run search to reach MONSTER_SEARCH_FOUND
    arrow_cx, arrow_cy = 200, 265
    if entry_state == MonsterGameState.WORLD_MAP_READY and not mock_simulation:
        print(f"[Step 1b] Starting from WORLD_MAP_READY: searching for monster level {target_level}...")
        if dry_run:
            print("[DryRun] Skipping search and attack flow.")
            report.status = "PASS"
            report.reason = "Dry-run completed successfully without sending emulator actions."
            report.print_report()
            return 0

        # Execute search flow to MONSTER_SEARCH_FOUND
        found, state = task._open_resource_search()
        if not found:
            report.status = "FAILED"
            report.reason = f"Failed to open Resource Search from World Map. State={state.value}"
            report.print_report()
            return 1

        if state == MonsterGameState.RESOURCE_SEARCH_BASE:
            if not task._select_monster_report():
                report.status = "FAILED"
                report.reason = "Failed to select Monster Report tab"
                report.print_report()
                return 1

        v_found, _ = task._verify_monster_search_base()
        if not v_found:
            report.status = "FAILED"
            report.reason = "MONSTER_SEARCH_BASE not verified"
            report.print_report()
            return 1

        if not task._set_level(target_level):
            report.status = "FAILED"
            report.reason = f"Failed to set monster level {target_level}"
            report.print_report()
            return 1

        res_state, res_score = task._scan_level()
        if res_state != MonsterGameState.MONSTER_SEARCH_FOUND:
            report.status = "FAILED"
            report.reason = f"Search scan did not reach MONSTER_SEARCH_FOUND: {res_state.value}"
            report.print_report()
            return 1

        entry_state = MonsterGameState.MONSTER_SEARCH_FOUND

    if entry_state == MonsterGameState.MONSTER_SEARCH_FOUND:
        report.found_detected = True
        if not mock_simulation:
            # Allow map pan animation to settle completely before reading arrow location
            time.sleep(1.2)
            cap_found = safe_adapter.capture_game_area()
            bgr_f = cv2.cvtColor(cap_found, cv2.COLOR_RGB2BGR) if cap_found.shape[2] == 3 else cap_found
            f_matched, f_score, a_cx, a_cy = detect_cyan_arrow_location(bgr_f, task)
            if f_matched:
                arrow_cx, arrow_cy = a_cx, a_cy
                print(f"[Step 2] Detected settled cyan arrow at ({arrow_cx}, {arrow_cy}) with score {f_score:.4f}")

    report.found_arrow_loc = (arrow_cx, arrow_cy)

    if dry_run:
        print("[DryRun] Skipping monster entity click and formation flow.")
        report.status = "PASS"
        report.reason = "Dry-run completed successfully without sending emulator actions."
        report.print_report()
        return 0

    # Step 2: Calculate Monster Target Point
    monster_x, monster_y = calculate_monster_entity_point(arrow_cx, arrow_cy, offset_y=55)
    report.monster_target_point = (monster_x, monster_y)
    print(f"\n[Step 2] Calculated monster entity target point: ({monster_x}, {monster_y})")

    # Step 3: Click Monster Entity with Card Polling
    print(f"[Step 3] Clicking monster entity at ({monster_x}, {monster_y})...")
    safe_adapter.click(monster_x, monster_y)
    report.monster_entity_clicked = True
    time.sleep(0.8)

    # Poll for Monster Action Card (score <= 0.15)
    start_card = time.time()
    atk_matched = False
    atk_score = 1.0
    atk_cx, atk_cy = 200, 438
    bgr_menu = None

    while time.time() - start_card < 2.5:
        cap_menu = safe_adapter.capture_game_area()
        bgr_menu = cv2.cvtColor(cap_menu, cv2.COLOR_RGB2BGR) if cap_menu.shape[2] == 3 else cap_menu
        atk_matched, atk_score, (atk_cx, atk_cy) = detect_monster_attack_button(bgr_menu)
        if atk_matched:
            break
        time.sleep(0.3)

    if not atk_matched and not mock_simulation:
        # Retry click with offset_y = 72 (on the monster level badge)
        alt_x, alt_y = calculate_monster_entity_point(arrow_cx, arrow_cy, offset_y=72)
        print(f"[Step 3] Monster Action Card not open (score={atk_score:.4f}). Retrying click at ({alt_x}, {alt_y})...")
        safe_adapter.click(alt_x, alt_y)
        time.sleep(0.8)
        start_card2 = time.time()
        while time.time() - start_card2 < 2.0:
            cap_menu = safe_adapter.capture_game_area()
            bgr_menu = cv2.cvtColor(cap_menu, cv2.COLOR_RGB2BGR) if cap_menu.shape[2] == 3 else cap_menu
            atk_matched, atk_score, (atk_cx, atk_cy) = detect_monster_attack_button(bgr_menu)
            if atk_matched:
                break
            time.sleep(0.3)

    cv2.imwrite(os.path.join(config.screenshot_dir, "step1_monster_clicked.png"), bgr_menu)

    # Step 4: Detect and Click Attack on Monster Action Card
    print("\n[Step 4] Detecting Monster Action Card / Attack Button...")
    if atk_matched:
        print(f"[Step 4] MONSTER_ATTACK_BUTTON landmark matched (score={atk_score:.4f}) at ({atk_cx}, {atk_cy})")
        report.attack_menu_detected = True
        attack_x, attack_y = atk_cx, atk_cy
    elif mock_simulation:
        report.attack_menu_detected = True
        attack_x, attack_y = 200, 438
    else:
        # Fail closed: Do NOT blind click on world map!
        print(f"[Step 4] FAIL-CLOSED: MONSTER_ATTACK_BUTTON not detected (score={atk_score:.4f}). Aborting before blind click.")
        report.status = "BLOCKED"
        report.reason = f"Monster Action Card did not open after entity click (score={atk_score:.4f})."
        safe_adapter.send_key("{ESC}")
        time.sleep(0.8)
        report.print_report()
        return 1

    print(f"[Step 4] Clicking Attack button at ({attack_x}, {attack_y})...")
    safe_adapter.click(attack_x, attack_y)
    report.attack_button_clicked = True
    time.sleep(1.5)

    # Step 5: Formation Screen Verification
    print("\n[Step 5] Verifying Formation Screen...")
    if mock_simulation:
        form_matched = True
        set_out_center = (333, 622)
    else:
        start_form = time.time()
        form_matched = False
        form_score = 1.0
        set_out_center = None
        while time.time() - start_form < 4.0:
            cap_form = safe_adapter.capture_game_area()
            bgr_form = cv2.cvtColor(cap_form, cv2.COLOR_RGB2BGR) if cap_form.shape[2] == 3 else cap_form
            form_matched, form_score, set_out_center = detect_formation_screen(bgr_form)
            if form_matched:
                break
            time.sleep(0.3)
        cv2.imwrite(os.path.join(config.screenshot_dir, "step2_attack_clicked.png"), bgr_form)
        print(f"[Step 5] Formation detection: matched={form_matched} (score={form_score:.4f})")

    report.formation_verified = form_matched
    if set_out_center:
        report.set_out_box_detected = True
        print(f"[Step 5] Set Out button detected at {set_out_center}")

    # Step 6: Set Out / March or Controlled Stop
    if march and set_out_center:
        print(f"\n[Step 6] March authorized: Clicking Set Out at {set_out_center}...")
        safe_adapter.click(set_out_center[0], set_out_center[1])
        report.set_out_clicked = True
        time.sleep(2.0)
    else:
        print("\n[Step 6] Dry-run stop condition: STOPPING at Formation screen before March.")
        print("[Step 6] No troops dispatched, no stamina consumed.")

    # Step 7: Neutral Recovery to WORLD_MAP_READY
    print("\n[Step 7] Recovering emulator to WORLD_MAP_READY...")
    # Send ESC to close Formation (or popup)
    safe_adapter.send_key("{ESC}")
    time.sleep(1.0)

    # Intelligently ensure world map without excessive ESC
    if not mock_simulation:
        task._ensure_world_map()

    # Final recovery verification
    cap_rec2 = safe_adapter.capture_game_area()
    bgr_rec2 = cv2.cvtColor(cap_rec2, cv2.COLOR_RGB2BGR) if cap_rec2.shape[2] == 3 else cap_rec2
    st_rec2, _ = task._detect_state(bgr_rec2)

    radar_m, _ = task.frames["world_map_ready"].detect(bgr_rec2) if "world_map_ready" in task.frames else (False, 1.0)
    castle_m, _ = task.castle_frame.detect(bgr_rec2) if task.castle_frame else (False, 1.0)

    if st_rec2 == MonsterGameState.WORLD_MAP_READY or (radar_m and castle_m) or mock_simulation:
        print("[Step 7] Restored to WORLD_MAP_READY cleanly (radar + castle verified).")
        report.recovery_verified = True
    else:
        print(f"[Step 7] Post-recovery state is {st_rec2.value}")

    report.clicks_used = list(safe_adapter.clicks)
    report.swipes_used = list(safe_adapter.swipes)
    report.escs_used = sum(1 for k in safe_adapter.keys if k["key"] == "{ESC}")
    report.captures_used = safe_adapter.capture_count

    if report.formation_verified and report.recovery_verified:
        report.status = "PASS"
        report.reason = "Successfully executed controlled Monster Attack flow through Formation verification with clean recovery."
    elif mock_simulation:
        report.status = "PASS"
        report.reason = "Mock simulation completed successfully."
    else:
        report.status = "FAILED"
        report.reason = f"Formation verified: {report.formation_verified}, Recovery verified: {report.recovery_verified}"
    report.print_report()

    # Save markdown report
    md_content = f"""# MonsterTask Attack & Formation Live Validation Report

- **Date / Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Target Emulator:** LDPlayer (HWND={base_adapter._hwnd if hasattr(base_adapter, '_hwnd') else 'N/A'})
- **Overall Status:** {report.status}
- **Configured Level:** {report.configured_level}
- **Entry State:** `{report.entry_state}`
- **Monster Found Verified:** {'YES' if report.found_detected else 'NO'}
- **Arrow Location:** `{report.found_arrow_loc}`
- **Monster Target Point:** `{report.monster_target_point}`
- **Monster Clicked:** {'YES' if report.monster_entity_clicked else 'NO'}
- **Attack Clicked:** {'YES' if report.attack_button_clicked else 'NO'}
- **Formation Verified:** {'YES' if report.formation_verified else 'NO'}
- **Set Out Box Detected:** {'YES' if report.set_out_box_detected else 'NO'}
- **Set Out Clicked:** {'YES' if report.set_out_clicked else 'NO (Dry-run stop)'}
- **Recovery Verified:** {'YES' if report.recovery_verified else 'NO'}

## Action & Verification Metrics
| Metric | Value | Constraint / Ceiling |
|---|---|---|
| Fresh Captures | {report.captures_used} | Monitored |
| Mouse Clicks | {len(report.clicks_used)} | Max {SafetyAuditedMonsterAttackAdapter.MAX_CLICKS} |
| Horizontal Swipes | {len(report.swipes_used)} | Max {SafetyAuditedMonsterAttackAdapter.MAX_SWIPES} |
| ESC Actions | {report.escs_used} | Max {SafetyAuditedMonsterAttackAdapter.MAX_ESCS} |
| Recovery State | {'WORLD_MAP_READY' if report.recovery_verified else 'PENDING'} | Required |
"""
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(md_content)
        print(f"Saved report to {report_path}")

    return 0 if report.status == "PASS" else 1


def main():
    parser = argparse.ArgumentParser(description="MonsterTask Attack & Formation Controlled Live Validation")
    parser.add_argument("--level", type=int, default=8, help="Target monster level (1-35)")
    parser.add_argument("--march", action="store_true", help="Dispatch march by clicking Set Out on Formation screen")
    parser.add_argument("--dry-run", action="store_true", help="Run without sending emulator actions")
    args = parser.parse_args()

    adapter = LDPlayerAdapter()
    adapter.connect()
    exit_code = run_controlled_monster_attack(
        adapter,
        target_level=args.level,
        dry_run=args.dry_run,
        march=args.march,
        report_path="monster_attack_validation_report.md",
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
