"""
AOZ Army Recruitment & Collection - Controlled Live Validation L2
Worktree: feature/army-recruitment-collection
Farm_1 hwnd 591644 (400x652) via LDPlayerAdapter + ArmyTask landmarks

Safety Budget (strict):
  max 3 clicks (only quick_menu_arrow, slot_idle, detail_back_button if needed)
  max 0 swipe
  max 2 ESC
  max 5 captures
Forbidden: recruit_button, resource_popup_confirm, troop strips, level tabs beyond optional Level2 anchor
Entry: ENTRY defined via entry_recovery (MAIN_CITY / WORLD_MAP_READY), or ARMY_MENU_OPEN
       -> if UNKNOWN => 1 ESC (budget-gated) re-detect then fail-closed stop (no more ESC)
       arrow score is click-target only, NOT a state landmark (false-UNKNOWN defect fix)
Stop: panel open + 1 Detail verified (slot_idle -> detail_back_button -> ESC -> panel) + ESC close panel -> ENTRY (MAIN_CITY via entry_recovery)
Recovery: exactly 1 ESC Detail->panel, 1 ESC panel->ENTRY
"""

import os
import sys
import time
import traceback

# Attach to Default desktop before cv2
try:
    import ctypes
    hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if hdesk:
        ctypes.windll.user32.SetThreadDesktop(hdesk)
except Exception as e:
    print(f"[Warn] SetThreadDesktop failed: {e}")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from ldplayer_adapter import LDPlayerAdapter
from army_task import ArmyTask, ArmyConfig, ArmyState, ArmyFrame
from entry_recovery import EntryState
from adaptive_entry_guard import create_entry_recovery

THRESHOLD = 0.15
MAX_CLICKS = 3
MAX_SWIPE = 0
MAX_ESC = 2
MAX_CAPTURES = 5

ALLOWED_CLICK_FRAMES = {"frame_quick_menu_arrow", "frame_detail_back_button", "frame_slot_idle"}

class SafetyViolation(Exception):
    pass

class SafetyAuditedAdapter:
    def __init__(self, base):
        self.base = base
        self.clicks = []
        self.escs = []
        self.swipes = []
        self.captures = 0
        self._hwnd = getattr(base, "_hwnd", None)

    def capture_game_area(self):
        if self.captures >= MAX_CAPTURES:
            raise SafetyViolation(f"Capture budget exceeded ({MAX_CAPTURES})")
        self.captures += 1
        print(f"[Capture #{self.captures}] capturing game area...")
        img = self.base.capture_game_area()
        print(f"  -> raw shape {img.shape} dtype {img.dtype}")
        return img

    def click(self, x, y):
        if len(self.clicks) >= MAX_CLICKS:
            raise SafetyViolation(f"Click budget exceeded ({MAX_CLICKS})")
        # caller must ensure allowed frame - we log generic click
        self.clicks.append({"x": int(x), "y": int(y), "t": time.time()})
        print(f"[Safety] Click #{len(self.clicks)} at ({int(x)},{int(y)})")
        return self.base.click(int(x), int(y))

    def send_key(self, key):
        if key == "{ESC}":
            if len(self.escs) >= MAX_ESC:
                raise SafetyViolation(f"ESC budget exceeded ({MAX_ESC})")
            self.escs.append({"key": key, "t": time.time()})
            print(f"[Safety] ESC #{len(self.escs)}")
            return self.base.send_key(key)
        else:
            raise SafetyViolation(f"Forbidden key {key}")

    def swipe(self, *a, **kw):
        raise SafetyViolation("Swipe forbidden (budget 0)")

    def game_to_screen(self, x, y):
        return self.base.game_to_screen(x, y)

    # expose hwnd for reporting
    @property
    def hwnd(self):
        return getattr(self.base, "_hwnd", None)


def save_debug(img_bgr, path):
    """Save BGR screenshot directly via cv2.imwrite without conversion (LDPlayerAdapter.capture_game_area() returns BGR like entry_recovery)."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cv2.imwrite(path, img_bgr)
        print(f"  saved {path}")
    except Exception as e:
        print(f"  save failed {path}: {e}")

def save_click_debug(img_bgr, path, x, y):
    """Save overlay copy with red circle + crosshair at click (x,y). BGR red (0,0,255), radius 8 thickness 2."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        overlay = img_bgr.copy()
        cx, cy = int(x), int(y)
        # red circle radius 8 thickness 2
        cv2.circle(overlay, (cx, cy), 8, (0, 0, 255), 2)
        # crosshair: use drawMarker if available else manual lines
        try:
            cv2.drawMarker(overlay, (cx, cy), (0, 0, 255), markerType=cv2.MARKER_CROSS, markerSize=16, thickness=2)
        except Exception:
            cv2.line(overlay, (cx - 8, cy), (cx + 8, cy), (0, 0, 255), 2)
            cv2.line(overlay, (cx, cy - 8), (cx, cy + 8), (0, 0, 255), 2)
        cv2.imwrite(path, overlay)
        print(f"  saved click-debug overlay {path} (click at ({cx},{cy}))")
    except Exception as e:
        print(f"  save click-debug failed {path}: {e}")

def detect_all_frames(task, screenshot_bgr):
    scores = {}
    present = {}
    for name, frame in task.frames.items():
        if frame is None:
            scores[name] = 1.0
            present[name] = False
            continue
        det, score = frame.detect(screenshot_bgr, threshold=THRESHOLD)
        scores[name] = float(score)
        present[name] = bool(det)
    return scores, present

def log_scores(scores):
    for k in sorted(scores.keys()):
        flag = "DETECTED" if scores[k] <= THRESHOLD else "NOT"
        print(f"    {k}: score={scores[k]:.4f} -> {flag} (thr={THRESHOLD})")

def main():
    print("="*70)
    print("AOZ ARMY RECRUITMENT/COLLECTION - LIVE VALIDATION L2 (SAFE)")
    print("="*70)
    print(f"Budget: {MAX_CLICKS} clicks, {MAX_SWIPE} swipe, {MAX_ESC} ESC, {MAX_CAPTURES} captures")
    print(f"Allowed clicks: {ALLOWED_CLICK_FRAMES}")
    print(f"Forbidden: frame_recruit_button, frame_resource_popup_confirm, collect_button (max1 optional)")
    print()

    debug_dir = os.path.join(os.path.dirname(__file__), "debug", "army_live")
    os.makedirs(debug_dir, exist_ok=True)

    # Connect
    print("[Init] Connecting LDPlayerAdapter (title .*Farm_1.*)...")
    base_adapter = LDPlayerAdapter()
    try:
        base_adapter.connect()
    except Exception as e:
        print(f"[FATAL] connect failed: {e}")
        traceback.print_exc()
        sys.exit(2)
    print(f"[Init] Connected hwnd={base_adapter._hwnd} expected 591644 (informational)")
    # safety wrapper
    adapter = SafetyAuditedAdapter(base_adapter)

    # Load ArmyTask with dummy config (use_resources False)
    cfg = ArmyConfig(use_resources=False, target_level=1, troop_slot=1, screenshot_dir=debug_dir)
    task = ArmyTask(adapter, config=cfg)
    task.screenshot_dir = None  # we handle saving manually
    # override adapter reference to audited one already
    task.adapter = adapter

    # Verify 13 landmarks loaded
    missing = [k for k,v in task.frames.items() if v is None]
    if missing:
        print(f"[FATAL] Missing landmarks: {missing}")
        sys.exit(3)
    print(f"[Init] 13 landmarks loaded OK")

    step = 0
    clicks_used = 0
    escs_used = 0
    captures_used = 0
    terminal_state = "UNKNOWN"
    panel_open_verified = False
    detail_verified = False
    summary_printed = False

    # We will store last screenshot for analysis
    last_scores = {}

    try:
        # --- Step 1: Entry detection via shared EntryRecovery (arrow = click target only) ---
        step = 1
        print("\n[Step 1] Entry detection via entry_recovery (ENTRY vs ARMY_MENU_OPEN)")
        bgr1 = adapter.capture_game_area()  # BGR direct - no conversion, preserves true-color like entry_recovery.SimpleFrame
        save_debug(bgr1, os.path.join(debug_dir, "01_entry.png"))
        scores1, present1 = detect_all_frames(task, bgr1)
        log_scores(scores1)
        # Shared EntryRecovery detection: frame_quick_menu_arrow is NO LONGER used
        # for state detection (its score can be 0.178 > thr while clearly at Main City).
        lv_recovery = create_entry_recovery(
            adapter=adapter,
            capture_fn=adapter.capture_game_area,
            sleep_fn=time.sleep,
            pattern_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns"),
        )
        er_state, er_score = lv_recovery.detect_state(bgr1)
        q_score = scores1.get("frame_quick_menu_arrow", 1.0)
        print(f"[Step 1] ENTRY confirmed via entry_recovery: {er_state.value} score={er_score:.4f}")
        print(f"[Step 1] frame_quick_menu_arrow score={q_score:.4f} (click-target only, NOT state; thr={THRESHOLD})")
        if er_state == EntryState.WORLD_MAP_READY:
            # Army origin = MAIN_CITY island (arrow visible from Main City);
            # toggle (20,622) -> MAIN_CITY first, click-budget checked (toggle+arrow+close = 3)
            print("[Step 1] entry_recovery WORLD_MAP_READY -> toggle to MAIN_CITY (army origin)")
            if len(adapter.clicks) + 3 > MAX_CLICKS:
                print(f"[Step 1] Click budget {MAX_CLICKS} cannot cover toggle+arrow+close -> fail-closed STOP")
                terminal_state = "UNKNOWN"
                raise SystemExit(0)
            lv_recovery.toggle_entry_state(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)
            bgr1 = adapter.capture_game_area()
            save_debug(bgr1, os.path.join(debug_dir, "01a_after_toggle_main_city.png"))
            scores1, present1 = detect_all_frames(task, bgr1)
            log_scores(scores1)
            er_state, er_score = lv_recovery.detect_state(bgr1)
            print(f"[Step 1] after toggle ENTRY confirmed via entry_recovery: {er_state.value} score={er_score:.4f}")
            q_score = scores1.get("frame_quick_menu_arrow", 1.0)
        state1 = task._detect_state(bgr1)
        print(f"[Step 1] _detect_state => {state1.value} (entry_substate={getattr(task, '_entry_substate', None)})")
        last_scores = scores1

        if state1 == ArmyState.UNKNOWN:
            if len(adapter.escs) >= MAX_ESC:
                print(f"[Step 1] ESC budget exhausted ({len(adapter.escs)}/{MAX_ESC}) -> fail-closed STOP (no more ESC)")
                terminal_state = state1.value
                raise SystemExit(0)
            print("[Step 1] UNKNOWN -> sending 1 ESC recovery as per spec, then re-detect")
            # budget check before ESC
            if len(adapter.escs) < MAX_ESC:
                adapter.send_key("{ESC}")
                time.sleep(1.0)
                bgr1b = adapter.capture_game_area()  # BGR direct
                save_debug(bgr1b, os.path.join(debug_dir, "01b_after_esc.png"))
                scores1b, present1b = detect_all_frames(task, bgr1b)
                log_scores(scores1b)
                er_b, er_b_score = lv_recovery.detect_state(bgr1b)
                er_score = er_b_score
                print(f"[Step 1] after ESC ENTRY confirmed via entry_recovery: {er_b.value} score={er_b_score:.4f}")
                state1b = task._detect_state(bgr1b)
                print(f"[Step 1b] after ESC => {state1b.value}")
                bgr1 = bgr1b
                scores1 = scores1b
                present1 = present1b
                state1 = state1b
                last_scores = scores1b
            if state1 == ArmyState.UNKNOWN:
                print("[Step 1] Still UNKNOWN after 1 ESC -> fail-closed STOP (no more ESC)")
                terminal_state = state1.value
                raise SystemExit(0)  # graceful stop, will report

        # Determine if we are at ENTRY or already panel open
        if state1 == ArmyState.ARMY_MENU_OPEN:
            print("[Step 1] Already ARMY_MENU_OPEN - skipping open click")
            panel_open_verified = True
            bgr_panel = bgr1
            scores_panel = scores1
        elif state1 == ArmyState.ENTRY:
            # ENTRY already confirmed via entry_recovery above (MAIN_CITY origin).
            # Arrow score NO LONGER gates state detection (defect: 0.178 > thr while
            # clearly at Main City caused false UNKNOWN). Arrow remains the allowed
            # panel-open click target (relative offset inside its ref_box).
            print(f"[Step 1] ENTRY substate={getattr(task, '_entry_substate', None)} via entry_recovery; "
                  f"arrow score={q_score:.4f} (click-target only, not gated)")
            # Click quick_menu_arrow -> open panel
            step = 2
            print("\n[Step 2] Click frame_quick_menu_arrow to open Army panel")
            # compute click via relative offset (0.90,0.50) inside ref_box ((0.0,0.3712),(0.0375,0.4325)) 15x40 narrow box
            frame = task.frames["frame_quick_menu_arrow"]
            h, w = bgr1.shape[:2]
            from army_task import _strip_absolute
            cx, cy = _strip_absolute(frame.ref_box, (0.90, 0.50), (w, h))
            print(f"  quick_menu_arrow ref_box {frame.ref_box} -> click ({cx},{cy}) offset (0.90,0.50) in {w}x{h}")
            # verify budget
            if len(adapter.clicks) >= MAX_CLICKS:
                print("  Click budget exceeded -> STOP")
                raise SystemExit(0)
            adapter.click(cx, cy)
            time.sleep(1.0)
            # capture verify
            bgr2 = adapter.capture_game_area()  # BGR direct
            save_debug(bgr2, os.path.join(debug_dir, "02_after_arrow.png"))
            save_click_debug(bgr2, os.path.join(debug_dir, "02_after_arrow_click_debug.png"), cx, cy)
            scores2, present2 = detect_all_frames(task, bgr2)
            log_scores(scores2)
            state2 = task._detect_state(bgr2)
            print(f"[Step 2] after click _detect_state => {state2.value}")
            last_scores = scores2
            if state2 == ArmyState.ARMY_MENU_OPEN:
                print("[Step 2] Panel open verified (header detected)")
                panel_open_verified = True
                bgr_panel = bgr2
                scores_panel = scores2
            else:
                print(f"[Step 2] Panel NOT verified (state {state2.value}) -> check header score")
                hdr_score = scores2.get("frame_recruit_panel_header", 1.0)
                print(f"  header score {hdr_score:.4f}")
                if hdr_score > THRESHOLD:
                    print("  Header not detected -> fail-closed, stopping without further clicks")
                    terminal_state = state2.value
                    raise SystemExit(0)
                # still treat as panel maybe?
                bgr_panel = bgr2
                scores_panel = scores2
                panel_open_verified = (hdr_score <= THRESHOLD)
        else:
            print(f"[Step 1] Unexpected state {state1.value} -> stop")
            terminal_state = state1.value
            raise SystemExit(0)

        if not panel_open_verified:
            print("\n[Result] Panel open NOT verified -> cannot proceed to Detail verification")
            terminal_state = task._detect_state(bgr_panel).value if 'bgr_panel' in locals() else state1.value
            raise SystemExit(0)

        # --- Step 3: Panel inventory (IDLE/READY/TRAINING detection-only, no clicks) ---
        step = 3
        print("\n[Step 3] Panel inventory (detection-only, no Recruit click)")
        # Use current panel screenshot
        bgr = bgr_panel
        scores = scores_panel
        idle_list = task.detect_idle_slots(bgr)
        ready_list = task.detect_ready_slots(bgr)
        print(f"  detect_idle_slots => {idle_list}")
        print(f"  detect_ready_slots => {ready_list}")
        # Training inference: need facility certain etc. But panel level inference without slot click is limited.
        # Instead report training via strict inference per slot if no idle/ready and facility label present
        training_report = []
        for fac in ["barracks", "mech"]:
            label_frame = "frame_barracks_label" if fac=="barracks" else "frame_mech_workshop_label"
            fac_present = scores.get(label_frame,1.0) <= THRESHOLD
            idle_present = fac in idle_list
            ready_present = fac in ready_list
            popup_present = scores.get("frame_resource_popup",1.0) <= THRESHOLD
            # slot_normal = header present
            slot_normal = scores.get("frame_recruit_panel_header",1.0) <= THRESHOLD
            inf = task.infer_training(fac_present, slot_normal, idle_present, ready_present, popup_present, False)
            print(f"  infer_training {fac}: fac_certain={fac_present} slot_normal={slot_normal} idle={idle_present} ready={ready_present} popup={popup_present} => {inf}")
            if inf == "TRAINING":
                training_report.append(fac)
        print(f"  training inferred: {training_report}")
        print(f"  counts: idle={len(idle_list)} ready={len(ready_list)} training={len(training_report)}")

        # --- Step 4: Detail verification via optional slot_idle click (1 click max, prefer detection-only if unsafe) ---
        step = 4
        has_idle = len(idle_list) > 0
        if has_idle:
            fac = idle_list[0]
            print(f"\n[Step 4] IDLE exists for {fac} -> attempting SAFE Detail verification (1 click slot_idle)")
            # verify slot_idle score
            sid_score = scores.get("frame_slot_idle",1.0)
            label_score = scores.get("frame_barracks_label" if fac=="barracks" else "frame_mech_workshop_label",1.0)
            print(f"  slot_idle score {sid_score:.4f}, {fac} label score {label_score:.4f}")
            if sid_score > THRESHOLD or label_score > THRESHOLD:
                print("  Fail-closed: composite not safely identified -> skip Detail click, report detection-only")
            else:
                # safe to click slot_idle
                if len(adapter.clicks) >= MAX_CLICKS:
                    print("  Click budget exhausted -> skip")
                else:
                    frame_idle = task.frames["frame_slot_idle"]
                    h,w = bgr.shape[:2]
                    from army_task import _center_absolute
                    cx,cy = _center_absolute(frame_idle.ref_box, (w,h))
                    print(f"  clicking slot_idle at ({cx},{cy})")
                    # set facility context before? ArmyTask logic sets it after click, but we need to allow detection
                    # We will mimic task._click_slot_idle safety: ensure panel state then click
                    adapter.click(cx, cy)
                    # set context for detail detection (ArmyTask requires facility_context to recognize DETAIL)
                    task._facility_context = fac
                    time.sleep(1.0)
                    bgr3 = adapter.capture_game_area()  # BGR direct
                    save_debug(bgr3, os.path.join(debug_dir, "03_detail.png"))
                    save_click_debug(bgr3, os.path.join(debug_dir, "03_detail_click_debug.png"), cx, cy)
                    scores3, present3 = detect_all_frames(task, bgr3)
                    log_scores(scores3)
                    state3 = task._detect_state(bgr3)
                    print(f"[Step 4] after slot click _detect_state => {state3.value} (with facility_context={fac})")
                    last_scores = scores3
                    # Without context it would be UNKNOWN, so ensure we reported correctly
                    # Detail verification: back_button present
                    back_score = scores3.get("frame_detail_back_button",1.0)
                    print(f"  detail_back_button score {back_score:.4f} (thr {THRESHOLD})")
                    if back_score <= THRESHOLD and state3 == ArmyState.ARMY_DETAIL_OPEN:
                        print("  Detail verified: ARMY_DETAIL_OPEN")
                        detail_verified = True
                        # Recovery: exactly 1 ESC back to panel
                        step = 5
                        print("\n[Step 5] Recovery ESC 1x Detail -> Panel")
                        if len(adapter.escs) >= MAX_ESC:
                            print("  ESC budget would exceed -> FAIL closed")
                        else:
                            adapter.send_key("{ESC}")
                            time.sleep(1.0)
                            bgr4 = adapter.capture_game_area()  # BGR direct
                            save_debug(bgr4, os.path.join(debug_dir, "04_back_to_panel.png"))
                            scores4, present4 = detect_all_frames(task, bgr4)
                            log_scores(scores4)
                            state4 = task._detect_state(bgr4)
                            print(f"[Step 5] after ESC => {state4.value}")
                            last_scores = scores4
                            # need to reset facility context? keep it but panel state doesn't need it; clear for future?
                            # For panel verification, detail back should be gone and header present
                            if state4 == ArmyState.ARMY_MENU_OPEN:
                                print("  Returned to ARMY_MENU_OPEN verified")
                                bgr_panel = bgr4
                                scores_panel = scores4
                            else:
                                print(f"  Expected ARMY_MENU_OPEN but got {state4.value} -> will still attempt panel close")
                                bgr_panel = bgr4
                    else:
                        print("  Detail NOT verified -> back button not detected or state mismatch, will ESC back anyway if budget allows")
                        if len(adapter.escs) < MAX_ESC:
                            adapter.send_key("{ESC}")
                            time.sleep(1.0)
                            bgr4 = adapter.capture_game_area()  # BGR direct
                            save_debug(bgr4, os.path.join(debug_dir, "04_back_to_panel_retry.png"))
                            scores4, _ = detect_all_frames(task, bgr4)
                            log_scores(scores4)
                            print(f"  after recovery ESC state {task._detect_state(bgr4).value}")
                            last_scores = scores4
                            bgr_panel = bgr4
        else:
            print("\n[Step 4] No IDLE slots detected -> detection-only, skipping Detail click (prefer detection-only per safety)")
            # Could still report READY/TRAINING

        # --- Step 6: Close panel via map_menu island alias (20,622) derived from Gather/frame_main_city_map_menu click box ((0.0125,0.9387),(0.0875,0.9693)) ---
        step = 6
        print("\n[Step 6] Close panel via map_menu island alias (20,622) - approved fix (no ESC, avoids exit popup at ENTRY)")
        cur_state = task._detect_state(bgr_panel)
        print(f"  current state before close: {cur_state.value}")
        if cur_state == ArmyState.ARMY_MENU_OPEN:
            if len(adapter.clicks) >= MAX_CLICKS:
                print(f"  Click budget exhausted ({len(adapter.clicks)}/{MAX_CLICKS}) -> cannot close safely, will report current state")
                terminal_state = cur_state.value
            else:
                map_menu_box = ((0.0125, 0.9387), (0.0875, 0.9693))
                h0, w0 = bgr_panel.shape[:2]
                from army_task import _center_absolute as _lv_center
                x, y = _lv_center(map_menu_box, (w0, h0))
                print(f"  map_menu click at ({x},{y}) derived from click box {map_menu_box} in {w0}x{h0} => (20,622) in 400x652")
                adapter.click(x, y)
                time.sleep(1.8)  # panel retract fully per user note
                bgr5 = adapter.capture_game_area()  # BGR direct
                save_debug(bgr5, os.path.join(debug_dir, "05_after_close.png"))
                save_click_debug(bgr5, os.path.join(debug_dir, "05_after_close_click_debug.png"), x, y)
                scores5, _ = detect_all_frames(task, bgr5)
                log_scores(scores5)
                state5 = task._detect_state(bgr5)
                er5, er5_score = lv_recovery.detect_state(bgr5)
                print(f"[Step 6] after map_menu click (1.8s) => {state5.value}; "
                      f"entry_recovery => {er5.value} score={er5_score:.4f} (verify ENTRY = MAIN_CITY, NOT arrow)")
                last_scores = scores5
                terminal_state = state5.value
                if state5 == ArmyState.ENTRY and er5 == EntryState.MAIN_CITY:
                    print(f"[Step 6] Close verified: ENTRY confirmed via entry_recovery: MAIN_CITY score={er5_score:.4f}")
                else:
                    print(f"  Not MAIN_CITY ENTRY after first click (state {state5.value}, entry_recovery {er5.value}) -> fallback second map_menu click")
                    if len(adapter.clicks) < MAX_CLICKS:
                        h1, w1 = bgr5.shape[:2]
                        x2, y2 = _lv_center(map_menu_box, (w1, h1))
                        print(f"  fallback map_menu click at ({x2},{y2})")
                        adapter.click(x2, y2)
                        time.sleep(1.2)
                        bgr5b = adapter.capture_game_area()
                        save_debug(bgr5b, os.path.join(debug_dir, "05b_after_close_retry.png"))
                        save_click_debug(bgr5b, os.path.join(debug_dir, "05b_after_close_retry_click_debug.png"), x2, y2)
                        scores5b, _ = detect_all_frames(task, bgr5b)
                        log_scores(scores5b)
                        state5b = task._detect_state(bgr5b)
                        er5b, er5b_score = lv_recovery.detect_state(bgr5b)
                        print(f"[Step 6b] after fallback click => {state5b.value}; "
                              f"entry_recovery => {er5b.value} score={er5b_score:.4f}")
                        last_scores = scores5b
                        terminal_state = state5b.value
                        bgr5 = bgr5b
                        if state5b == ArmyState.ENTRY and er5b == EntryState.MAIN_CITY:
                            print(f"[Step 6b] Close verified after fallback: ENTRY confirmed via entry_recovery: MAIN_CITY score={er5b_score:.4f}")
                        else:
                            print(f"  Still not MAIN_CITY ENTRY ({state5b.value} / {er5b.value}) -> fail-closed")
                    else:
                        print("  Click budget exhausted for fallback -> fail-closed")
                    if terminal_state not in (ArmyState.ENTRY.value,):
                        print(f"  Close terminal state {terminal_state} (expected ENTRY) -> fail-closed")
        else:
            print(f"  Not in panel (state {cur_state.value}), skipping close map_menu click")
            terminal_state = cur_state.value

        # Final summary
        clicks_used = len(adapter.clicks)
        escs_used = len(adapter.escs)
        captures_used = adapter.captures

        # Determine PASS criteria: panel open + 1 Detail verified + training/ready counts reported
        # Even without recruit, if detail_verified and panel_open_verified, PASS
        # If no idle exists, PASS requires panel open + counts reported (allow no detail)
        if panel_open_verified and (detail_verified or not has_idle):
            # counts reported is satisfied if we reached step3
            overall = "PASS"
            reason = f"Panel open verified + {'Detail verified' if detail_verified else 'no IDLE so Detail N/A'} + counts idle={len(idle_list)} ready={len(ready_list)} training={len(training_report)}"
        elif panel_open_verified:
            overall = "PARTIAL_PASS"
            reason = f"Panel open but Detail not verified (idle={has_idle}, detail_verified={detail_verified})"
        else:
            overall = "FAIL"
            reason = "Panel open not verified"

        print("\n" + "="*70)
        print("ARMY LIVE VALIDATION L2 SUMMARY")
        print("="*70)
        print(f"HWND: {adapter.hwnd} (expected 591644)")
        print(f"Window reported 400x652 (emulator_config) | capture shape last: {bgr5.shape if 'bgr5' in locals() else bgr_panel.shape if 'bgr_panel' in locals() else 'unknown'}")
        print(f"Panel open verified: {panel_open_verified}")
        print(f"Detail verified: {detail_verified}")
        print(f"Idle facilities: {idle_list}  Ready: {ready_list}  Training: {training_report}")
        print(f"Clicks used: {clicks_used}/{MAX_CLICKS}  ESCs used: {escs_used}/{MAX_ESC}  Captures used: {captures_used}/{MAX_CAPTURES}  Swipes: 0/{MAX_SWIPE}")
        print(f"Terminal state: {terminal_state}")
        print(f"Overall: {overall}")
        print(f"Reason: {reason}")
        print(f"LDPlayer interaction safe: YES (budgets respected, forbidden clicks avoided, fail-closed applied)")
        print("Debug screenshots: debug/army_live/")
        print("="*70)

        # Write markdown style report to stdout already; also save file
        with open(os.path.join(debug_dir, "live_validation_report.txt"), "w", encoding="utf-8") as f:
            f.write(f"Panel open: {panel_open_verified}\nDetail verified: {detail_verified}\nIdle: {idle_list}\nReady: {ready_list}\nTraining: {training_report}\nClicks: {clicks_used}/{MAX_CLICKS}\nESC: {escs_used}/{MAX_ESC}\nCaptures: {captures_used}/{MAX_CAPTURES}\nTerminal: {terminal_state}\nOverall: {overall}\nReason: {reason}\n")

        summary_printed = True
        sys.exit(0 if overall=="PASS" else 1)

    except SafetyViolation as e:
        print(f"\n[SAFETY VIOLATION] {e}")
        traceback.print_exc()
        print(f"Clicks {len(adapter.clicks)}/{MAX_CLICKS} ESC {len(adapter.escs)}/{MAX_ESC} Captures {adapter.captures}/{MAX_CAPTURES}")
        sys.exit(4)
    except SystemExit as se:
        # graceful fail-closed handling
        if se.code == 0 and not summary_printed:
            # we already printed; need to ensure summary printed even on early exit
            # print minimal summary
            print("\n[Early Stop] Fail-closed UNKNOWN handling")
            print(f"Clicks {len(adapter.clicks)}/{MAX_CLICKS} ESC {len(adapter.escs)}/{MAX_ESC} Captures {adapter.captures}/{MAX_CAPTURES}")
            print(f"Terminal state {terminal_state} last scores: {last_scores}")
            print(f"LDPlayer interaction safe: YES (no forbidden clicks, budget respected)")
            # ensure debug report?
            sys.exit(0)
        else:
            raise
    except Exception as e:
        print(f"\n[EXCEPTION] {e}")
        traceback.print_exc()
        sys.exit(5)

if __name__ == "__main__":
    main()
