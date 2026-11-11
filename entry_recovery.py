"""
entry_recovery.py - Universal Entry State Guard & Ads Dismissal Module.

This module provides standard, safe entry state recovery for AOZ tasks.
It guarantees the game reaches the requested entry state (WORLD_MAP_READY or MAIN_CITY)
regardless of the initial screen (modals, reward banners, promotion ads, submenus).

Core recovery policies:
1. Priority Check: If already at target EntryState, return immediately (0 clicks, 0 ESCs).
2. Direct Toggle: If at reciprocal EntryState (MAIN_CITY <-> WORLD_MAP_READY),
   click bottom-left toggle at (20, 622) and wait for transition.
3. Unknown Screen / Modal Recovery:
   - Primary: Send {ESC} keyevent (android keyevent 4) and wait briefly.
   - Stop Condition: Immediately stop sending ESC once an EntryState is detected,
     preventing triggering of the "Exit Game" confirmation dialog.
   - Secondary (Ads / Modal Fallback): If screen remains UNKNOWN after ESC,
     detect top-right Close X buttons (x1, x2, x3 from patterns/Shared/) within
     ROI x in [300, 390], y in [80, 200] and click the match center.
4. Bounded Execution: Maximum attempts (default 6 iterations) to prevent infinite loops.
"""

from enum import Enum
import glob
import os
import pickle
import time
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np


class EntryState(Enum):
    """Entry states supported across AOZ tasks."""
    WORLD_MAP_READY = "WORLD_MAP_READY"
    MAIN_CITY = "MAIN_CITY"
    UNKNOWN = "UNKNOWN"


class SimpleFrame:
    """Lightweight frame wrapper for template detection without circular dependencies."""

    def __init__(self, name: str, pattern_dir: str = "patterns/Gather"):
        self.name = name
        pattern_path = os.path.join(pattern_dir, f"frame_{name}.png")
        pickle_path = os.path.join(pattern_dir, f"frame_{name}.pickle")

        if not os.path.exists(pattern_path):
            raise FileNotFoundError(f"Pattern not found: {pattern_path}")
        if not os.path.exists(pickle_path):
            raise FileNotFoundError(f"Pickle not found: {pickle_path}")

        self.pattern = cv2.imread(pattern_path)
        with open(pickle_path, "rb") as f:
            data = pickle.load(f)

        if "ref_box" in data:
            self.ref_box = data["ref_box"]
        elif "rectangles" in data:
            boxes = data["rectangles"]
            if "ref" in boxes:
                self.ref_box = boxes["ref"]
            else:
                first_key = next(iter(boxes))
                self.ref_box = boxes[first_key]
        else:
            raise ValueError(f"No ref_box or rectangles in {pickle_path}")

    def detect(self, screenshot: np.ndarray, threshold: float = 0.15) -> Tuple[bool, float]:
        """Detect if this frame is present in the screenshot."""
        if screenshot is None:
            return False, 1.0

        h, w = screenshot.shape[:2]
        ref_x1 = max(0, min(int(self.ref_box[0][0] * w), w - 1))
        ref_y1 = max(0, min(int(self.ref_box[0][1] * h), h - 1))
        ref_x2 = max(ref_x1 + 1, min(int(self.ref_box[1][0] * w), w))
        ref_y2 = max(ref_y1 + 1, min(int(self.ref_box[1][1] * h), h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if ref_region.size == 0:
            return False, 1.0

        try:
            res = cv2.matchTemplate(ref_region, self.pattern, cv2.TM_SQDIFF_NORMED)
            min_score = float(res.min())
            if min_score <= threshold:
                return True, min_score
            # Color resilience: if caller passed RGB instead of BGR (or vice versa), swap channels and re-test
            if len(ref_region.shape) == 3 and ref_region.shape[2] == 3:
                swapped = cv2.cvtColor(ref_region, cv2.COLOR_BGR2RGB)
                res_swap = cv2.matchTemplate(swapped, self.pattern, cv2.TM_SQDIFF_NORMED)
                swap_score = float(res_swap.min())
                if swap_score <= threshold:
                    return True, swap_score
                return False, min(min_score, swap_score)
            return False, min_score
        except Exception:
            return False, 1.0

    def click_box(self, box_name: str, adapter, screenshot: np.ndarray) -> bool:
        """Click center of ref_box or named box."""
        h, w = screenshot.shape[:2]
        box = self.ref_box
        cx = int((box[0][0] + box[1][0]) / 2 * w)
        cy = int((box[0][1] + box[1][1]) / 2 * h)
        if adapter is not None and hasattr(adapter, "click"):
            adapter.click(cx, cy)
            return True
        return False


class EntryRecovery:
    """Universal Entry State recovery and ads/popup dismissal coordinator."""

    def __init__(
        self,
        adapter=None,
        pattern_dir: str = "patterns",
        capture_fn: Optional[Callable[[], np.ndarray]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.adapter = adapter
        self.pattern_dir = pattern_dir
        self.capture_fn = capture_fn
        self.sleep_fn = sleep_fn

        # Load entry landmarks
        gather_dir = os.path.join(pattern_dir, "Gather")
        self.frames: Dict[str, SimpleFrame] = {}
        for name in ["world_map_ready", "world_map_castle", "main_city_map_menu", "main_city_island"]:
            try:
                self.frames[name] = SimpleFrame(name, pattern_dir=gather_dir)
            except Exception:
                self.frames[name] = None

        # Load close X patterns dynamically from Shared
        self.close_patterns: List[Tuple[str, np.ndarray]] = []
        shared_dir = os.path.join(pattern_dir, "Shared")
        if os.path.exists(shared_dir):
            for pat_name in sorted(os.listdir(shared_dir)):
                if (pat_name.startswith("x") or pat_name.startswith("close_x")) and pat_name.endswith(".png"):
                    pat_path = os.path.join(shared_dir, pat_name)
                    img = cv2.imread(pat_path)
                    if img is not None:
                        self.close_patterns.append((pat_name, img))

        # Load reward patterns
        self.reward_patterns: Dict[str, np.ndarray] = {}
        if os.path.exists(shared_dir):
            for r_name in [
                "header_daily_login_vn.png",
                "header_login_reward_vi.png",
                "header_login_reward_en.png",
                "header_congrats.png",
                "btn_daily_claim_green.png",
                "btn_login_claim_teal.png",
                "btn_nhan_thuong.png",
                "top_left_back_arrow.png",
            ]:
                r_path = os.path.join(shared_dir, r_name)
                if os.path.exists(r_path):
                    r_img = cv2.imread(r_path)
                    if r_img is not None:
                        self.reward_patterns[r_name] = r_img

    def capture_screenshot(self) -> Optional[np.ndarray]:
        """Capture screenshot using configured capture_fn or adapter."""
        if self.capture_fn is not None:
            return self.capture_fn()

        if self.adapter is None:
            return None

        if hasattr(self.adapter, "capture_game_area"):
            return self.adapter.capture_game_area()
        if hasattr(self.adapter, "capture_screenshot"):
            return self.adapter.capture_screenshot()
        if hasattr(self.adapter, "screencap"):
            return self.adapter.screencap()

        return None

    def press_esc(self) -> None:
        """Send a single ESC keyevent to emulator safely."""
        if self.adapter is None:
            return

        if hasattr(self.adapter, "android_keyevent"):
            self.adapter.android_keyevent(4)
        elif hasattr(self.adapter, "send_key"):
            self.adapter.send_key("{ESC}")

    def click(self, x: int, y: int) -> None:
        """Click at coordinate."""
        if self.adapter is not None and hasattr(self.adapter, "click"):
            self.adapter.click(x, y)

    def detect_state(self, screenshot: Optional[np.ndarray]) -> Tuple[EntryState, float]:
        """
        Detect whether screenshot is WORLD_MAP_READY, MAIN_CITY, or UNKNOWN.
        Supports both English and Vietnamese (Binh Doan Z) clients.

        Returns:
            (EntryState, score)
        """
        if screenshot is None:
            return EntryState.UNKNOWN, 1.0

        # 1. Check WORLD_MAP_READY via radar_frame (search icon) or castle landmark
        radar_frame = self.frames.get("world_map_ready")
        castle_frame = self.frames.get("world_map_castle")

        radar_det, radar_score = (False, 1.0)
        if radar_frame is not None:
            radar_det, radar_score = radar_frame.detect(screenshot, threshold=0.15)

        castle_det, castle_score = (False, 1.0)
        if castle_frame is not None:
            castle_det, castle_score = castle_frame.detect(screenshot, threshold=0.15)

        if radar_det or castle_det:
            best_wm = min(radar_score, castle_score)
            return EntryState.WORLD_MAP_READY, best_wm

        # 2. Check MAIN_CITY via floating island (Binh Doan Z) or blue globe (AoO)
        for city_key in ["main_city_island", "main_city_map_menu"]:
            city_frame = self.frames.get(city_key)
            if city_frame is not None:
                th = 0.40 if "island" in city_key else 0.15
                city_det, city_score = city_frame.detect(screenshot, threshold=th)
                if city_det:
                    return EntryState.MAIN_CITY, city_score

        # 3. Fallback: If bottom-bar Bag icon is visible, but not World Map landmarks
        for bag_name in ["bag_icon_vn.png", "bag_icon_en.png"]:
            bag_pat = self.reward_patterns.get(bag_name)
            if bag_pat is None:
                p = os.path.join(self.pattern_dir, "Shared", bag_name)
                if os.path.exists(p):
                    bag_pat = cv2.imread(p)
            if bag_pat is not None:
                roi_bag = screenshot[600:652, 140:210]
                if roi_bag.shape[0] >= bag_pat.shape[0] and roi_bag.shape[1] >= bag_pat.shape[1]:
                    res_b = cv2.matchTemplate(roi_bag, bag_pat, cv2.TM_SQDIFF_NORMED)
                    min_b = float(res_b.min())
                    if min_b <= 0.12:
                        return EntryState.MAIN_CITY, min_b
                    # Color resilience fallback
                    if len(roi_bag.shape) == 3 and roi_bag.shape[2] == 3:
                        swapped_bag = cv2.cvtColor(roi_bag, cv2.COLOR_BGR2RGB)
                        res_sb = cv2.matchTemplate(swapped_bag, bag_pat, cv2.TM_SQDIFF_NORMED)
                        if float(res_sb.min()) <= 0.12:
                            return EntryState.MAIN_CITY, float(res_sb.min())

        return EntryState.UNKNOWN, 1.0

    def find_close_x_button(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.12,
        roi_bounds: Tuple[int, int, int, int] = (80, 200, 300, 390),
    ) -> Optional[Tuple[int, int]]:
        """
        Scan for modal / ads Close X buttons in the top-right dialog region.

        Args:
            screenshot: Full emulator screenshot (400x652)
            threshold: Match threshold (<= threshold means detected)
            roi_bounds: (y1, y2, x1, x2) search region

        Returns:
            (center_x, center_y) if found, else None
        """
        if screenshot is None or not self.close_patterns:
            return None

        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)

        h, w = screenshot.shape[:2]
        y1, y2, x1, x2 = roi_bounds
        y1, y2 = max(0, y1), min(h, y2)
        x1, x2 = max(0, x1), min(w, x2)

        if y2 <= y1 or x2 <= x1:
            return None

        roi = screenshot[y1:y2, x1:x2]
        best_score = 1.0
        best_center = None

        # Test both direct and channel-swapped ROI to handle both BGR and RGB adapter screenshot streams
        roi_candidates = [roi]
        if len(roi.shape) == 3 and roi.shape[2] == 3:
            roi_candidates.append(cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))

        for sc_roi in roi_candidates:
            for name, pat in self.close_patterns:
                ph, pw = pat.shape[:2]
                if sc_roi.shape[0] < ph or sc_roi.shape[1] < pw:
                    continue

                res = cv2.matchTemplate(sc_roi, pat, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)

                if min_val < best_score:
                    best_score = min_val
                    best_center = (
                        x1 + min_loc[0] + pw // 2,
                        y1 + min_loc[1] + ph // 2,
                    )

        if best_score <= threshold:
            return best_center

        return None

    def handle_login_reward_or_modal(self, screenshot: np.ndarray, allow_esc: bool = True) -> bool:
        """
        Detect and claim/dismiss login rewards, congratulations banners, or sub-menu pages.

        Args:
            screenshot: Full emulator screenshot (400x652).
            allow_esc: When False, NO ESC keyevent may be emitted by this handler
                (the sub-page back-arrow branch skips its ESC press). Default True
                preserves existing callers.
        """
        if screenshot is None or screenshot.ndim != 3 or screenshot.shape[2] != 3:
            return False
        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)

        candidates = [screenshot]
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            candidates.append(cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB))

        for sc in candidates:
            sh, sw = sc.shape[:2]

            # 1. Check congratulations banner
            h_cong = self.reward_patterns.get("header_congrats.png")
            if h_cong is not None and sh >= h_cong.shape[0] and sw >= h_cong.shape[1]:
                res = cv2.matchTemplate(sc, h_cong, cv2.TM_SQDIFF_NORMED)
                if cv2.minMaxLoc(res)[0] <= 0.12:
                    print("[EntryRecovery] Congratulations banner detected. Tapping neutral area (200, 500)...")
                    self.click(200, 500)
                    self.sleep_fn(1.2)
                    return True

            # 2. Check login reward dialog (VI or EN)
            for h_name in ["header_daily_login_vn.png", "header_login_reward_vi.png", "header_login_reward_en.png"]:
                h_pat = self.reward_patterns.get(h_name)
                if h_pat is not None and sh >= h_pat.shape[0] and sw >= h_pat.shape[1]:
                    res = cv2.matchTemplate(sc, h_pat, cv2.TM_SQDIFF_NORMED)
                    if cv2.minMaxLoc(res)[0] <= 0.12:
                        print(f"[EntryRecovery] Login reward dialog detected ({h_name}). Claiming reward...")
                        # Click green or teal claim button or standard coordinates (200, 522)
                        clicked_btn = False
                        for b_name in ["btn_daily_claim_green.png", "btn_login_claim_teal.png"]:
                            btn_pat = self.reward_patterns.get(b_name)
                            if btn_pat is not None and sh >= btn_pat.shape[0] and sw >= btn_pat.shape[1]:
                                res_b = cv2.matchTemplate(sc, btn_pat, cv2.TM_SQDIFF_NORMED)
                                min_v, _, min_l, _ = cv2.minMaxLoc(res_b)
                                if min_v <= 0.15:
                                    cx = min_l[0] + btn_pat.shape[1] // 2
                                    cy = min_l[1] + btn_pat.shape[0] // 2
                                    self.click(cx, cy)
                                    clicked_btn = True
                                    break
                        if not clicked_btn:
                            self.click(200, 522)
                        self.sleep_fn(1.5)
                        # Tap neutral area to dismiss congrats
                        self.click(200, 500)
                        self.sleep_fn(1.0)
                        return True

            # 3. Check 'Nhan thuong' event button (e.g. world stage change)
            btn_nhan = self.reward_patterns.get("btn_nhan_thuong.png")
            if btn_nhan is not None and sh >= btn_nhan.shape[0] and sw >= btn_nhan.shape[1]:
                res = cv2.matchTemplate(sc, btn_nhan, cv2.TM_SQDIFF_NORMED)
                min_v, _, min_l, _ = cv2.minMaxLoc(res)
                if min_v <= 0.12:
                    cx = min_l[0] + btn_nhan.shape[1] // 2
                    cy = min_l[1] + btn_nhan.shape[0] // 2
                    print(f"[EntryRecovery] Event reward button detected at ({cx}, {cy}). Claiming...")
                    self.click(cx, cy)
                    self.sleep_fn(1.5)
                    return True

            # 4. Check sub-page back arrow (x=10..70, y=10..55)
            back_pat = self.reward_patterns.get("top_left_back_arrow.png")
            if back_pat is not None and sh >= 55 and sw >= 70:
                roi_back = sc[10:55, 10:70]
                if roi_back.shape[0] >= back_pat.shape[0] and roi_back.shape[1] >= back_pat.shape[1]:
                    res = cv2.matchTemplate(roi_back, back_pat, cv2.TM_SQDIFF_NORMED)
                    if cv2.minMaxLoc(res)[0] <= 0.25:
                        if allow_esc:
                            print("[EntryRecovery] Sub-page back arrow detected. Pressing ESC to return...")
                            self.press_esc()
                            self.sleep_fn(1.5)
                        else:
                            print("[EntryRecovery] Sub-page back arrow detected. ESC suppressed (allow_esc=False).")
                            self.sleep_fn(1.5)
                        return True

        return False

    def toggle_entry_state(
        self,
        current_state: EntryState,
        target_state: EntryState,
        timeout: float = 12.0,
        poll_interval: float = 0.5,
    ) -> bool:
        """
        Toggle between MAIN_CITY and WORLD_MAP_READY via bottom-left buttons.
        """
        if current_state == target_state:
            return True

        if current_state == EntryState.WORLD_MAP_READY and target_state == EntryState.MAIN_CITY:
            # Tap bottom-left Castle icon at (45, 620) to return to Main City
            print("[EntryRecovery] Switching from WORLD_MAP_READY to MAIN_CITY (tap Castle at 45, 620)...")
            self.click(45, 620)
        else:
            # Tap bottom-left Floating Island/Globe icon at (45, 620) to switch to World Map
            print("[EntryRecovery] Switching from MAIN_CITY to WORLD_MAP_READY (tap Island/Globe at 45, 620)...")
            self.click(45, 620)

        self.sleep_fn(3.5)  # Wait for transition loading screen

        # Wait for target state
        start = time.time()
        while time.time() - start < timeout:
            sc = self.capture_screenshot()
            st, _ = self.detect_state(sc)
            if st == target_state:
                return True
            self.sleep_fn(poll_interval)

        return False

    def ensure_entry_state(
        self,
        target_state: EntryState = EntryState.WORLD_MAP_READY,
        max_attempts: int = 8,
        allow_esc: bool = False,
    ) -> Tuple[bool, EntryState]:
        """
        Ensure emulator reaches target_state safely without sending blind ESC at Entry.

        Execution steps:
        1. Check current state.
           - If already at target_state, return True immediately.
           - If at reciprocal entry state, click toggle (20, 622 or 35, 626) safely.
        2. If UNKNOWN:
           - Check and claim/dismiss login rewards, congrats banners, or sub-menus.
           - Scan for ads/event banner Close X buttons.
           - If side drawer is open, tap neutral area.
        3. Repeat up to max_attempts.

        Returns:
            (success: bool, final_state: EntryState)
        """
        for attempt in range(max_attempts):
            screenshot = self.capture_screenshot()
            if screenshot is None:
                self.sleep_fn(0.5)
                continue

            # Step 1: Detect entry state first.
            state, _ = self.detect_state(screenshot)

            # Already at target state
            if state == target_state:
                return True, state

            # At reciprocal entry state -> click toggle safely
            if state in (EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY):
                toggled = self.toggle_entry_state(state, target_state)
                if toggled:
                    return True, target_state
                continue

            # Step 2: Screen is UNKNOWN. Check for login rewards, congratulations banners, or sub-menus
            handled_modal = self.handle_login_reward_or_modal(screenshot, allow_esc=allow_esc)
            if handled_modal:
                self.sleep_fn(1.2)
                continue

            # Step 3: Screen is UNKNOWN. Check if obstructed by modal / ads banner (Close X)
            close_pos = self.find_close_x_button(screenshot, threshold=0.12)
            if close_pos is not None:
                print(f"[EntryRecovery] Dismissing ads/event banner via Close X at {close_pos}...")
                self.click(close_pos[0], close_pos[1])
                self.sleep_fn(1.2)
                continue

            # Step 4: UNKNOWN dialog without Close X
            if allow_esc:
                self.press_esc()
                self.sleep_fn(0.8)
            else:
                # Tap neutral space to dismiss unpinned overlays (e.g. side drawer)
                self.click(350, 400)
                self.sleep_fn(1.0)

        # Final check after exhausting attempts
        final_sc = self.capture_screenshot()
        final_state, _ = self.detect_state(final_sc)
        if final_state in (EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY) and final_state != target_state:
            self.toggle_entry_state(final_state, target_state)
            final_sc = self.capture_screenshot()
            final_state, _ = self.detect_state(final_sc)

        return final_state == target_state, final_state

    def dismiss_all_popups(
        self,
        max_attempts: int = 8,
    ) -> Tuple[bool, EntryState]:
        """
        Dismiss any modal popups or promotional ads banners by clicking Close X buttons
        or claiming login rewards, until reaching either MAIN_CITY or WORLD_MAP_READY safely.
        NEVER sends blind ESC to avoid triggering game exit confirmation dialog.

        Returns:
            (success: bool, final_state: EntryState)
        """
        for attempt in range(max_attempts):
            screenshot = self.capture_screenshot()
            if screenshot is None:
                self.sleep_fn(0.5)
                continue

            # Priority 1: Check if already at clean entry state (no ads obstructing)
            state, _ = self.detect_state(screenshot)
            if state in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
                return True, state

            # Priority 2: Check for login rewards or sub-menus
            handled_modal = self.handle_login_reward_or_modal(screenshot, allow_esc=False)
            if handled_modal:
                self.sleep_fn(1.2)
                continue

            # Priority 3: Screen is UNKNOWN. Check for Close X button on promotional ads
            close_pos = self.find_close_x_button(screenshot, threshold=0.12)
            if close_pos is not None:
                print(f"[EntryRecovery] Dismissing ads/event banner via Close X at {close_pos}...")
                self.click(close_pos[0], close_pos[1])
                self.sleep_fn(1.2)
                continue

            # Tap neutral area if drawer is open
            self.click(350, 400)
            self.sleep_fn(1.0)
            self.sleep_fn(0.8)

        final_sc = self.capture_screenshot()
        final_state, _ = self.detect_state(final_sc)
        return final_state in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY), final_state


def ensure_entry_state(
    adapter,
    target_state: EntryState = EntryState.WORLD_MAP_READY,
    max_attempts: int = 6,
    allow_esc: bool = False,
    pattern_dir: str = "patterns",
) -> Tuple[bool, EntryState]:
    """
    Convenience function for tasks to ensure entry state in one call.
    """
    recovery = EntryRecovery(adapter=adapter, pattern_dir=pattern_dir)
    return recovery.ensure_entry_state(target_state=target_state, max_attempts=max_attempts, allow_esc=allow_esc)


def dismiss_all_popups(
    adapter,
    max_attempts: int = 6,
    pattern_dir: str = "patterns",
) -> Tuple[bool, EntryState]:
    """
    Convenience function to dismiss any popups/ads without toggling city/map.
    """
    recovery = EntryRecovery(adapter=adapter, pattern_dir=pattern_dir)
    return recovery.dismiss_all_popups(max_attempts=max_attempts)
