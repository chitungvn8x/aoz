"""
AOZ Army Troop Collection (thu nhận binh sĩ / collect) - Controlled Live Validation
Worktree: AOZ_MIMO_ARMY (L0). COLLECTION flow only - no recruitment, no Detail.

Safety budget (strict - NO spare click, click thừa tốn ESC nguy hiểm):
  MAX_CLICKS   = 10  (2 + MAX_COLLECTS: quick_menu_arrow once + up to 8 collect + 1 close)
  MAX_COLLECTS = 8
  MAX_ESC      = 1   (Step-1 UNKNOWN recovery only; close panel uses map_menu, never ESC)
  MAX_SWIPE    = 0
  MAX_CAPTURES = 8   (entry, after arrow, per collect verify, after close + spares)
Allowed click targets: frame_quick_menu_arrow, frame_collect_button, map_menu (20,622)
Forbidden click targets: frame_slot_idle, frame_detail_back_button,
                         frame_recruit_button, frame_resource_popup_confirm

Entry: adaptive entry_recovery via create_entry_recovery (same as live_validation_army
       Step 1). Confirm MAIN_CITY. WORLD_MAP_READY -> toggle to MAIN_CITY (budget-checked).
       UNKNOWN -> at most 1 ESC then re-detect; still not MAIN_CITY -> fail-closed STOP.
Panel: click frame_quick_menu_arrow offset (0.90,0.50) -> verify ARMY_MENU_OPEN via
       frame_recruit_panel_header.
Collect loop: ArmyTask.detect_collect_targets (ALL positive thu-nhan boxes via
        ArmyFrame.detect_all at threshold 0.16) + facility_label composite gate.
        NEVER click frame_slot_idle, NEVER open Detail. Each pass clicks the first
        target whose facility is not yet failed, wait ~0.8s, capture, re-detect ALL
        boxes. Click EVERY detected collect badge across iterations ("bấm hết").
       Facility not reduced after 2 attempts -> mark failed_facility, skip, continue others.
Close: click map_menu (20,622) derived from ((0.0125,0.9387),(0.0875,0.9693)), wait 1.8s,
       verify ENTRY via entry_recovery MAIN_CITY. ONE close click (2nd map_menu only if
       first verify fails AND click budget remains).
Detection-only: ready=0 at start -> PASS_DETECTION_ONLY with idle/ready/training counts;
       still open+verify+close panel to prove navigation, no collect clicks.
Fail-closed: not MAIN_CITY entry after 1 ESC; panel not open; collect not reducing ready
       after 2 attempts on same facility; close not MAIN_CITY after allowed map_menu
       click(es); any safety violation.
Exit code: 0 on PASS or PASS_DETECTION_ONLY, 1 on FAIL.
Debug PNGs: debug/army_collection/ 01_entry, 02_panel, 03_after_collect_NN, 04_close
       (+ _click_debug overlays with red circle+cross at each click).
"""

import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

try:
    import ctypes
    hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if hdesk:
        ctypes.windll.user32.SetThreadDesktop(hdesk)
except Exception as e:
    print(f"[Warn] SetThreadDesktop failed: {e}")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2

from army_task import ArmyTask, ArmyConfig, _strip_absolute, _center_absolute
from entry_recovery import EntryState
from adaptive_entry_guard import create_entry_recovery

THRESHOLD = 0.15
MAX_COLLECTS = 8
MAX_CLICKS = 2 + MAX_COLLECTS  # 10 = arrow + 8 collect + 1 close
MAX_ESC = 1
MAX_SWIPE = 0
MAX_CAPTURES = 8

MAP_MENU_BOX = ((0.0125, 0.9387), (0.0875, 0.9693))
MAP_MENU_POINT = (20, 622)

ALLOWED_CLICK_FRAMES = {"frame_quick_menu_arrow", "frame_collect_button", "map_menu"}
FORBIDDEN_CLICK_FRAMES = {
    "frame_slot_idle",
    "frame_detail_back_button",
    "frame_recruit_button",
    "frame_resource_popup_confirm",
}


class SafetyViolation(Exception):
    pass


class _StopFlow(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _stop(reason: str):
    print(f"  [Fail-closed] {reason}")
    raise _StopFlow(reason)


class SafetyAuditedAdapter:
    """Budget-enforcing wrapper copied from live_validation_army pattern (new file, not imported)."""

    def __init__(self, base):
        self.base = base
        self.clicks: List[Dict[str, Any]] = []
        self.escs: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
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

    def click(self, x, y, target=None):
        tgt = target
        if tgt is None:
            if abs(int(x) - MAP_MENU_POINT[0]) <= 4 and abs(int(y) - MAP_MENU_POINT[1]) <= 4:
                tgt = "map_menu"
            else:
                raise SafetyViolation(
                    f"Unlabeled click target at ({int(x)},{int(y)}) - "
                    f"only {sorted(ALLOWED_CLICK_FRAMES)} allowed"
                )
        if tgt in FORBIDDEN_CLICK_FRAMES:
            raise SafetyViolation(f"Forbidden click target {tgt}")
        if tgt not in ALLOWED_CLICK_FRAMES:
            raise SafetyViolation(
                f"Click target {tgt} not in ALLOWED_CLICK_FRAMES {sorted(ALLOWED_CLICK_FRAMES)}"
            )
        if len(self.clicks) >= MAX_CLICKS:
            raise SafetyViolation(f"Click budget exceeded ({MAX_CLICKS})")
        self.clicks.append({"x": int(x), "y": int(y), "target": tgt, "t": time.time()})
        print(f"[Safety] Click #{len(self.clicks)} target={tgt} at ({int(x)},{int(y)})")
        return self.base.click(int(x), int(y))

    def send_key(self, key):
        if key == "{ESC}":
            if len(self.escs) >= MAX_ESC:
                raise SafetyViolation(f"ESC budget exceeded ({MAX_ESC})")
            self.escs.append({"key": key, "t": time.time()})
            print(f"[Safety] ESC #{len(self.escs)}")
            return self.base.send_key(key)
        raise SafetyViolation(f"Forbidden key {key}")

    def swipe(self, *a, **kw):
        raise SafetyViolation("Swipe forbidden (budget 0)")

    def game_to_screen(self, x, y):
        return self.base.game_to_screen(x, y)

    @property
    def hwnd(self):
        return getattr(self.base, "_hwnd", None)


@dataclass
class CollectionReport:
    overall: str = "FAIL"
    reason: str = ""
    exit_code: int = 1
    panel_open: bool = False
    close_verified: bool = False
    detection_only: bool = False
    initial_ready: List[str] = field(default_factory=list)
    ready_final: List[str] = field(default_factory=list)
    idle_list: List[str] = field(default_factory=list)
    training_list: List[str] = field(default_factory=list)
    collected: int = 0
    collect_clicks: int = 0
    failed_facilities: List[str] = field(default_factory=list)
    clicks: List[Dict[str, Any]] = field(default_factory=list)
    escs_used: int = 0
    captures_used: int = 0
    terminal_state: str = "UNKNOWN"
    safety_violation: Optional[str] = None


def save_debug(img_bgr, path):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cv2.imwrite(path, img_bgr)
        print(f"  saved {path}")
    except Exception as e:
        print(f"  save failed {path}: {e}")


def save_click_debug(img_bgr, path, x, y):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        overlay = img_bgr.copy()
        cx, cy = int(x), int(y)
        cv2.circle(overlay, (cx, cy), 8, (0, 0, 255), 2)
        try:
            cv2.drawMarker(overlay, (cx, cy), (0, 0, 255), markerType=cv2.MARKER_CROSS,
                           markerSize=16, thickness=2)
        except Exception:
            cv2.line(overlay, (cx - 8, cy), (cx + 8, cy), (0, 0, 255), 2)
            cv2.line(overlay, (cx, cy - 8), (cx, cy + 8), (0, 0, 255), 2)
        cv2.imwrite(path, overlay)
        print(f"  saved click-debug overlay {path} (click at ({cx},{cy}))")
    except Exception as e:
        print(f"  save click-debug failed {path}: {e}")


def _count_panel(task, bgr, ready_list):
    idle_list = task.detect_idle_slots(bgr)
    training_list = []
    for fac, label_frame in (("barracks", "frame_barracks_label"),
                             ("mech", "frame_mech_workshop_label")):
        fac_present = task._is_present(label_frame, bgr)
        slot_normal = task._is_present("frame_recruit_panel_header", bgr)
        idle_present = fac in idle_list
        ready_present = fac in ready_list
        popup_present = task._is_present("frame_resource_popup", bgr)
        inf = task.infer_training(fac_present, slot_normal, idle_present,
                                  ready_present, popup_present, False)
        print(f"  infer_training {fac}: fac_certain={fac_present} slot_normal={slot_normal} "
              f"idle={idle_present} ready={ready_present} popup={popup_present} => {inf}")
        if inf == "TRAINING":
            training_list.append(fac)
    return idle_list, training_list


def _print_summary(report: CollectionReport, debug_dir: str):
    print("\n" + "=" * 70)
    print("ARMY COLLECTION LIVE VALIDATION SUMMARY")
    print("=" * 70)
    print(f"Panel open verified: {report.panel_open}")
    print(f"Close verified (ENTRY MAIN_CITY): {report.close_verified}")
    print(f"Idle facilities: {report.idle_list}  Ready at start: {report.initial_ready}  "
          f"Training: {report.training_list}")
    print(f"Ready final: {report.ready_final}  Failed facilities: {report.failed_facilities}")
    print(f"Collected: {report.collected}  Collect clicks: {report.collect_clicks}")
    click_desc = ", ".join(f"#{i+1}:{c['target']}({c['x']},{c['y']})"
                           for i, c in enumerate(report.clicks)) or "(none)"
    print(f"Clicks used: {len(report.clicks)}/{MAX_CLICKS}  ESCs used: {report.escs_used}/{MAX_ESC}  "
          f"Captures used: {report.captures_used}/{MAX_CAPTURES}  Swipes: 0/{MAX_SWIPE}")
    print(f"Click log: {click_desc}")
    print(f"Terminal state: {report.terminal_state}")
    print(f"Overall: {report.overall}")
    print(f"Reason: {report.reason}")
    print(f"Exit code: {report.exit_code}")
    print("LDPlayer interaction safe: "
          + ("NO (safety violation)" if report.safety_violation else
             "YES (budgets respected, forbidden clicks avoided, fail-closed applied)"))
    print(f"Debug screenshots: {debug_dir}/")
    print("=" * 70)
    try:
        with open(os.path.join(debug_dir, "army_collection_report.txt"), "w",
                  encoding="utf-8") as f:
            f.write(
                f"Overall: {report.overall}\n"
                f"Reason: {report.reason}\n"
                f"Panel open: {report.panel_open}\n"
                f"Close verified: {report.close_verified}\n"
                f"Detection only: {report.detection_only}\n"
                f"Idle: {report.idle_list}\n"
                f"Ready start: {report.initial_ready}\n"
                f"Ready final: {report.ready_final}\n"
                f"Training: {report.training_list}\n"
                f"Collected: {report.collected}\n"
                f"Collect clicks: {report.collect_clicks}\n"
                f"Failed facilities: {report.failed_facilities}\n"
                f"Clicks: {len(report.clicks)}/{MAX_CLICKS}\n"
                f"ESC: {report.escs_used}/{MAX_ESC}\n"
                f"Captures: {report.captures_used}/{MAX_CAPTURES}\n"
                f"Terminal: {report.terminal_state}\n"
                f"Exit code: {report.exit_code}\n"
            )
    except Exception as e:
        print(f"  report file write failed: {e}")


def run_controlled_collection(
    base_adapter,
    debug_dir: Optional[str] = None,
    sleep_fn=None,
    task: Optional[ArmyTask] = None,
    entry_recovery=None,
) -> CollectionReport:
    sleep_fn = sleep_fn if sleep_fn is not None else time.sleep
    if debug_dir is None:
        debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "debug", "army_collection")
    os.makedirs(debug_dir, exist_ok=True)

    adapter = SafetyAuditedAdapter(base_adapter)
    report = CollectionReport()
    detection_only = False

    try:
        if task is None:
            cfg = ArmyConfig(use_resources=False, target_level=1, troop_slot=1,
                             screenshot_dir=debug_dir)
            task = ArmyTask(adapter, config=cfg)
        task.screenshot_dir = None
        task.adapter = adapter

        if entry_recovery is None:
            entry_recovery = create_entry_recovery(
                adapter=adapter,
                capture_fn=adapter.capture_game_area,
                sleep_fn=sleep_fn,
                pattern_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns"),
            )

        missing = [k for k, v in task.frames.items() if v is None]
        if missing:
            _stop(f"Missing landmarks: {missing}")

        print("=" * 70)
        print("AOZ ARMY TROOP COLLECTION - LIVE VALIDATION (SAFE)")
        print("=" * 70)
        print(f"Budget: {MAX_CLICKS} clicks (MAX_COLLECTS={MAX_COLLECTS}), {MAX_SWIPE} swipe, "
              f"{MAX_ESC} ESC, {MAX_CAPTURES} captures")
        print(f"Allowed clicks: {sorted(ALLOWED_CLICK_FRAMES)}")
        print(f"Forbidden: {sorted(FORBIDDEN_CLICK_FRAMES)}")
        print()

        # --- Step 1: Entry via adaptive entry_recovery (confirm MAIN_CITY) ---
        print("[Step 1] Entry detection via entry_recovery (adaptive, confirm MAIN_CITY)")
        bgr1 = adapter.capture_game_area()
        save_debug(bgr1, os.path.join(debug_dir, "01_entry.png"))
        er_state, er_score = entry_recovery.detect_state(bgr1)
        report.terminal_state = er_state.value
        print(f"[Step 1] ENTRY via entry_recovery: {er_state.value} score={er_score:.4f}")

        if er_state == EntryState.WORLD_MAP_READY:
            print("[Step 1] WORLD_MAP_READY -> toggle to MAIN_CITY (budget-checked)")
            if len(adapter.clicks) + 3 > MAX_CLICKS:
                _stop(f"Click budget {MAX_CLICKS} cannot cover toggle+arrow+close -> STOP")
            entry_recovery.toggle_entry_state(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)
            bgr1 = adapter.capture_game_area()
            save_debug(bgr1, os.path.join(debug_dir, "01a_after_toggle_main_city.png"))
            er_state, er_score = entry_recovery.detect_state(bgr1)
            report.terminal_state = er_state.value
            print(f"[Step 1] after toggle ENTRY via entry_recovery: {er_state.value} "
                  f"score={er_score:.4f}")

        if er_state == EntryState.UNKNOWN:
            if len(adapter.escs) >= MAX_ESC:
                _stop(f"UNKNOWN and ESC budget exhausted ({len(adapter.escs)}/{MAX_ESC}) -> STOP")
            print("[Step 1] UNKNOWN -> sending 1 ESC recovery, then re-detect")
            adapter.send_key("{ESC}")
            sleep_fn(1.0)
            bgr1 = adapter.capture_game_area()
            save_debug(bgr1, os.path.join(debug_dir, "01b_after_esc.png"))
            er_state, er_score = entry_recovery.detect_state(bgr1)
            report.terminal_state = er_state.value
            print(f"[Step 1] after ESC ENTRY via entry_recovery: {er_state.value} "
                  f"score={er_score:.4f}")

        if er_state != EntryState.MAIN_CITY:
            _stop(f"Entry not MAIN_CITY after bounded recovery (got {er_state.value}) -> STOP")
        print(f"[Step 1] ENTRY confirmed: MAIN_CITY score={er_score:.4f}")

        # --- Step 2: Open panel via frame_quick_menu_arrow offset (0.90,0.50) ---
        print("\n[Step 2] Click frame_quick_menu_arrow offset (0.90,0.50) to open Army panel")
        arrow_frame = task.frames["frame_quick_menu_arrow"]
        if arrow_frame is None:
            _stop("frame_quick_menu_arrow missing")
        h1, w1 = bgr1.shape[:2]
        ax, ay = _strip_absolute(arrow_frame.ref_box, (0.90, 0.50), (w1, h1))
        print(f"  quick_menu_arrow ref_box {arrow_frame.ref_box} -> click ({ax},{ay}) "
              f"offset (0.90,0.50) in {w1}x{h1}")
        if len(adapter.clicks) >= MAX_CLICKS:
            _stop(f"Click budget exhausted before arrow ({len(adapter.clicks)}/{MAX_CLICKS})")
        adapter.click(ax, ay, target="frame_quick_menu_arrow")
        sleep_fn(1.0)
        bgr_panel = adapter.capture_game_area()
        save_debug(bgr_panel, os.path.join(debug_dir, "02_panel.png"))
        save_click_debug(bgr_panel, os.path.join(debug_dir, "02_panel_click_debug.png"), ax, ay)
        header_frame = task.frames["frame_recruit_panel_header"]
        if header_frame is None:
            _stop("frame_recruit_panel_header missing")
        hdr_det, hdr_score = header_frame.detect(bgr_panel)
        print(f"[Step 2] frame_recruit_panel_header score={hdr_score:.4f} -> "
              f"{'DETECTED' if hdr_det else 'NOT'} (thr={THRESHOLD})")
        if not hdr_det:
            _stop(f"Panel NOT open (header score {hdr_score:.4f} > thr) -> STOP")
        report.panel_open = True
        print("[Step 2] Panel open verified (ARMY_MENU_OPEN via frame_recruit_panel_header)")

        # --- Step 3: Collection loop (CORE - bam het, detection-only if ready=0) ---
        print("\n[Step 3] Collection loop (detect_collect_targets ALL boxes -> click each -> re-detect)")
        ready = list(task.detect_ready_slots(bgr_panel))
        idle_list, training_list = _count_panel(task, bgr_panel, ready)
        report.initial_ready = list(ready)
        report.idle_list = list(idle_list)
        report.training_list = list(training_list)
        print(f"  counts: idle={len(idle_list)} ready={len(ready)} training={len(training_list)}")
        print(f"  detect_ready_slots => {ready}  detect_idle_slots => {idle_list}")

        if not ready:
            detection_only = True
            report.detection_only = True
            print("  ready=0 at start (all idle/training) -> PASS_DETECTION_ONLY "
                  "(no collect clicks; still close panel to prove navigation)")
        else:
            attempts: Dict[str, int] = {}
            failed_facilities: List[str] = []
            collect_n = 0
            # Multi-collect ("bam het"): every pass re-detects ALL positive
            # thu-nhan boxes on the CURRENT screenshot and clicks the first
            # one whose facility is not yet failed; re-capture + re-detect
            # after each click. Stop when no positive collect box remains.
            while True:
                targets = task.detect_collect_targets(bgr_panel)
                pending = [t for t in targets
                           if t["facility"] not in failed_facilities]
                if not pending:
                    if targets:
                        print("  All remaining collect targets belong to "
                              "failed facilities -> stop collecting")
                    break
                if collect_n >= MAX_COLLECTS:
                    print(f"  MAX_COLLECTS {MAX_COLLECTS} reached -> stop collecting")
                    break
                if len(adapter.clicks) + 2 > MAX_CLICKS:
                    print(f"  Click budget reserve for close "
                          f"({len(adapter.clicks)}/{MAX_CLICKS}) -> stop collecting")
                    break
                collect_frame = task.frames["frame_collect_button"]
                if collect_frame is None:
                    _stop("frame_collect_button missing")
                tgt = pending[0]
                fac = tgt["facility"]
                ph, pw = bgr_panel.shape[:2]
                # Fail-closed: click the box that positively matched on THIS
                # screenshot (never a stale/imagined position).
                cx, cy = _center_absolute(tgt["box"], (pw, ph))
                ready_before = list(ready)
                collect_n += 1
                adapter.click(cx, cy, target="frame_collect_button")
                sleep_fn(0.8)
                bgr_c = adapter.capture_game_area()
                save_debug(bgr_c, os.path.join(debug_dir, f"03_after_collect_{collect_n:02d}.png"))
                save_click_debug(bgr_c, os.path.join(debug_dir,
                                                     f"03_after_collect_{collect_n:02d}_click_debug.png"),
                                 cx, cy)
                ready = list(task.detect_ready_slots(bgr_c))
                bgr_panel = bgr_c
                report.collect_clicks = collect_n
                reduced = fac not in ready
                print(f"  collect click #{collect_n} facility={fac} box={tgt['box']} "
                      f"score={tgt['score']:.4f}, ready before={ready_before} after={ready} -> "
                      f"{'reduced' if reduced else 'NOT reduced'}")
                if reduced:
                    report.collected += 1
                    attempts[fac] = 0
                else:
                    attempts[fac] = attempts.get(fac, 0) + 1
                    if attempts[fac] >= 2:
                        failed_facilities.append(fac)
                        print(f"  facility={fac} not reduced after 2 attempts -> "
                              f"mark failed_facility, skip (continue others)")
            report.failed_facilities = list(failed_facilities)
            report.ready_final = list(ready)
            final_targets = task.detect_collect_targets(bgr_panel)
            if final_targets:
                _stop(f"Collect targets remain after collect loop "
                      f"(targets={[(t['facility'], t['score']) for t in final_targets]}, "
                      f"failed={failed_facilities}) -> bam het not achieved")
            if ready:
                _stop(f"READY remains after collect loop (ready={ready}, "
                      f"failed={failed_facilities}) -> bam het not achieved")
            if failed_facilities:
                _stop(f"failed_facilities={failed_facilities} -> fail-closed")
            # Clean exit (0 targets, 0 ready, 0 failed): every click claimed a
            # thu-nhan badge - count them all (multi-badge facilities like mech
            # row1+row2 only "reduce" the facility name once in detect_ready_slots).
            report.collected = collect_n
            print(f"  collection done: ready cleared, collected={report.collected}, "
                  f"collect_clicks={collect_n}")

        # --- Step 4: Close via map_menu (20,622), verify MAIN_CITY (ONE close click) ---
        print("\n[Step 4] Close panel via map_menu (20,622), wait 1.8s, verify MAIN_CITY")
        if len(adapter.clicks) + 1 > MAX_CLICKS:
            _stop(f"No click budget left for close ({len(adapter.clicks)}/{MAX_CLICKS})")
        h0, w0 = bgr_panel.shape[:2]
        mx, my = _center_absolute(MAP_MENU_BOX, (w0, h0))
        print(f"  map_menu click at ({mx},{my}) derived from click box {MAP_MENU_BOX} "
              f"in {w0}x{h0} => (20,622) in 400x652")
        adapter.click(mx, my, target="map_menu")
        sleep_fn(1.8)
        bgr_close = adapter.capture_game_area()
        save_debug(bgr_close, os.path.join(debug_dir, "04_close.png"))
        save_click_debug(bgr_close, os.path.join(debug_dir, "04_close_click_debug.png"), mx, my)
        er5, er5_score = entry_recovery.detect_state(bgr_close)
        report.terminal_state = er5.value
        print(f"[Step 4] after map_menu (1.8s) entry_recovery => {er5.value} "
              f"score={er5_score:.4f} (verify ENTRY = MAIN_CITY)")
        if er5 == EntryState.MAIN_CITY:
            report.close_verified = True
            print(f"[Step 4] Close verified: ENTRY via entry_recovery MAIN_CITY "
                  f"score={er5_score:.4f}")
        else:
            print(f"  Not MAIN_CITY after first map_menu ({er5.value}) -> "
                  f"allow ONE second map_menu click only if budget remains")
            if len(adapter.clicks) >= MAX_CLICKS:
                _stop(f"No click budget for 2nd map_menu ({len(adapter.clicks)}/{MAX_CLICKS})")
            h2, w2 = bgr_close.shape[:2]
            mx2, my2 = _center_absolute(MAP_MENU_BOX, (w2, h2))
            adapter.click(mx2, my2, target="map_menu")
            sleep_fn(1.2)
            bgr_retry = adapter.capture_game_area()
            save_debug(bgr_retry, os.path.join(debug_dir, "04_close_retry.png"))
            save_click_debug(bgr_retry, os.path.join(debug_dir,
                                                     "04_close_retry_click_debug.png"), mx2, my2)
            er6, er6_score = entry_recovery.detect_state(bgr_retry)
            report.terminal_state = er6.value
            print(f"[Step 4b] after 2nd map_menu entry_recovery => {er6.value} "
                  f"score={er6_score:.4f}")
            if er6 == EntryState.MAIN_CITY:
                report.close_verified = True
                print("[Step 4b] Close verified after 2nd map_menu click")
            else:
                _stop(f"Close not MAIN_CITY after 2nd map_menu ({er6.value}) -> STOP")

        if detection_only:
            report.overall = "PASS_DETECTION_ONLY"
            report.reason = (f"Panel open + close verified, ready=0 at start "
                             f"(idle={len(idle_list)} ready=0 training={len(training_list)}), "
                             f"no collect clicks")
        else:
            report.overall = "PASS"
            report.reason = (f"Collected {report.collected} (bam het ready cleared), "
                             f"panel open + close verified MAIN_CITY")

    except SafetyViolation as e:
        report.overall = "FAIL"
        report.safety_violation = str(e)
        report.reason = f"Safety violation: {e}"
        print(f"\n[SAFETY VIOLATION] {e}")
        traceback.print_exc()
    except _StopFlow as st:
        report.overall = "FAIL"
        report.reason = st.reason
    except Exception as e:
        report.overall = "FAIL"
        report.reason = f"Exception: {e}"
        print(f"\n[EXCEPTION] {e}")
        traceback.print_exc()
    finally:
        report.clicks = [dict(c) for c in adapter.clicks]
        report.escs_used = len(adapter.escs)
        report.captures_used = adapter.captures

    report.exit_code = 0 if report.overall in ("PASS", "PASS_DETECTION_ONLY") else 1
    _print_summary(report, debug_dir)
    return report


def main():
    print("=" * 70)
    print("AOZ ARMY TROOP COLLECTION - LIVE VALIDATION (SAFE)")
    print("=" * 70)
    print(f"Budget: {MAX_CLICKS} clicks (MAX_COLLECTS={MAX_COLLECTS}), {MAX_SWIPE} swipe, "
          f"{MAX_ESC} ESC, {MAX_CAPTURES} captures")
    print(f"Allowed clicks: {sorted(ALLOWED_CLICK_FRAMES)}")
    print(f"Forbidden: {sorted(FORBIDDEN_CLICK_FRAMES)}")
    print()

    debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "debug", "army_collection")
    os.makedirs(debug_dir, exist_ok=True)

    print("[Init] Connecting LDPlayerAdapter (title .*Farm_1.*)...")
    from ldplayer_adapter import LDPlayerAdapter
    base_adapter = LDPlayerAdapter()
    try:
        base_adapter.connect()
    except Exception as e:
        print(f"[FATAL] connect failed: {e}")
        traceback.print_exc()
        sys.exit(2)
    print(f"[Init] Connected hwnd={base_adapter._hwnd}")

    report = run_controlled_collection(base_adapter, debug_dir=debug_dir)
    sys.exit(report.exit_code)


if __name__ == "__main__":
    main()
