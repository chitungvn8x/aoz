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

from roi_adapter import adapt_box_pixel, get_anchor_for_frame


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
        ((ref_x1, ref_y1), (ref_x2, ref_y2)) = adapt_box_pixel(
            self.ref_box,
            w,
            h,
            anchor=get_anchor_for_frame(f"frame_{self.name}", self.ref_box),
        )

        region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if region.shape[0] != self.pattern.shape[0] or region.shape[1] != self.pattern.shape[1]:
            try:
                region = cv2.resize(region, (self.pattern.shape[1], self.pattern.shape[0]))
            except Exception:
                return False, 1.0

        res = cv2.matchTemplate(region, self.pattern, cv2.TM_SQDIFF_NORMED)
        score = float(res[0][0])
        return score <= threshold, score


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
            except Exception as e:
                # Keep resilient if individual frame is not present
                self.frames[name] = None

        # Load close X patterns from Shared
        self.close_patterns: List[Tuple[str, np.ndarray]] = []
        shared_dir = os.path.join(pattern_dir, "Shared")
        if os.path.exists(shared_dir):
            for pat_name in ["x1.png", "x2.png", "x3.png", "x4.png", "close_x_gold.png", "close_x_silver.png", "close_x_white.png"]:
                pat_path = os.path.join(shared_dir, pat_name)
                if os.path.exists(pat_path):
                    img = cv2.imread(pat_path)
                    if img is not None:
                        self.close_patterns.append((pat_name, img))

        # Load login-reward / modal patterns from Shared
        self.reward_patterns: Dict[str, np.ndarray] = {}
        if os.path.exists(shared_dir):
            for r_name in ["header_congrats.png", "header_daily_login_vn.png", "header_login_reward_vi.png", "header_login_reward_en.png", "btn_daily_claim_green.png", "btn_login_claim_teal.png", "btn_nhan_thuong.png", "top_left_back_arrow.png"]:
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

        Returns:
            (EntryState, score)
        """
        if screenshot is None:
            return EntryState.UNKNOWN, 1.0

        # Check WORLD_MAP_READY (composite: radar AND castle)
        radar_frame = self.frames.get("world_map_ready")
        castle_frame = self.frames.get("world_map_castle")

        if radar_frame is not None:
            radar_det, radar_score = radar_frame.detect(screenshot)
            if radar_det:
                if castle_frame is not None:
                    castle_det, castle_score = castle_frame.detect(screenshot)
                    if castle_det:
                        return EntryState.WORLD_MAP_READY, min(radar_score, castle_score)
                    # Radar matched but castle missing -> this is Main City circular element
                    return EntryState.MAIN_CITY, radar_score
                return EntryState.WORLD_MAP_READY, radar_score

        # Check MAIN_CITY via main_city_map_menu
        city_frame = self.frames.get("main_city_map_menu")
        if city_frame is not None:
            city_det, city_score = city_frame.detect(screenshot)
            if city_det:
                return EntryState.MAIN_CITY, city_score

        # Physical phones use a taller normalized viewport than the legacy
        # 400x652 captures.  The anchored bottom-left island remains a stable,
        # bounded Main City landmark even when the small map-menu crop changes.
        island_frame = self.frames.get("main_city_island")
        if island_frame is not None:
            island_det, island_score = island_frame.detect(screenshot, threshold=0.65)
            if island_det:
                return EntryState.MAIN_CITY, island_score

        return EntryState.UNKNOWN, 1.0

    def find_close_x_button(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.06,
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

        h, w = screenshot.shape[:2]
        y1, y2, x1, x2 = roi_bounds
        y1, y2 = max(0, y1), min(h, y2)
        x1, x2 = max(0, x1), min(w, x2)

        if y2 <= y1 or x2 <= x1:
            return None

        roi = screenshot[y1:y2, x1:x2]
        best_score = 1.0
        best_center = None

        for name, pat in self.close_patterns:
            ph, pw = pat.shape[:2]
            if roi.shape[0] < ph or roi.shape[1] < pw:
                continue

            res = cv2.matchTemplate(roi, pat, cv2.TM_SQDIFF_NORMED)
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

        sh, sw = screenshot.shape[:2]

        # Branch 1: congratulations banner -> neutral tap
        h_cong = self.reward_patterns.get("header_congrats.png")
        if h_cong is not None and sh >= h_cong.shape[0] and sw >= h_cong.shape[1]:
            res = cv2.matchTemplate(screenshot, h_cong, cv2.TM_SQDIFF_NORMED)
            if cv2.minMaxLoc(res)[0] <= 0.12:
                self.click(200, 500)
                self.sleep_fn(1.2)
                return True

        # Branch 2: login reward dialog (VI or EN) -> claim button else fallback coords
        for h_name in ["header_daily_login_vn.png", "header_login_reward_vi.png", "header_login_reward_en.png"]:
            h_pat = self.reward_patterns.get(h_name)
            if h_pat is not None and sh >= h_pat.shape[0] and sw >= h_pat.shape[1]:
                res = cv2.matchTemplate(screenshot, h_pat, cv2.TM_SQDIFF_NORMED)
                if cv2.minMaxLoc(res)[0] <= 0.12:
                    clicked_btn = False
                    for b_name in ["btn_daily_claim_green.png", "btn_login_claim_teal.png"]:
                        btn_pat = self.reward_patterns.get(b_name)
                        if btn_pat is not None and sh >= btn_pat.shape[0] and sw >= btn_pat.shape[1]:
                            res_b = cv2.matchTemplate(screenshot, btn_pat, cv2.TM_SQDIFF_NORMED)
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
                    # Neutral tap to dismiss follow-on congrats
                    self.click(200, 500)
                    self.sleep_fn(1.0)
                    return True

        # Branch 3: 'Nhan thuong' event button -> click center
        btn_nhan = self.reward_patterns.get("btn_nhan_thuong.png")
        if btn_nhan is not None and sh >= btn_nhan.shape[0] and sw >= btn_nhan.shape[1]:
            res = cv2.matchTemplate(screenshot, btn_nhan, cv2.TM_SQDIFF_NORMED)
            min_v, _, min_l, _ = cv2.minMaxLoc(res)
            if min_v <= 0.12:
                cx = min_l[0] + btn_nhan.shape[1] // 2
                cy = min_l[1] + btn_nhan.shape[0] // 2
                self.click(cx, cy)
                self.sleep_fn(1.5)
                return True

        # Branch 4: sub-page back arrow in ROI [10:55, 10:70], threshold 0.25
        back_pat = self.reward_patterns.get("top_left_back_arrow.png")
        if back_pat is not None and sh >= 55 and sw >= 70:
            roi_back = screenshot[10:55, 10:70]
            if roi_back.shape[0] >= back_pat.shape[0] and roi_back.shape[1] >= back_pat.shape[1]:
                res = cv2.matchTemplate(roi_back, back_pat, cv2.TM_SQDIFF_NORMED)
                if cv2.minMaxLoc(res)[0] <= 0.25:
                    if allow_esc:
                        self.press_esc()
                        self.sleep_fn(1.5)
                    else:
                        self.sleep_fn(1.5)
                    return True

        return False

    def toggle_entry_state(
        self,
        current_state: EntryState,
        target_state: EntryState,
        timeout: float = 6.0,
        poll_interval: float = 0.5,
    ) -> bool:
        """
        Toggle between MAIN_CITY and WORLD_MAP_READY via bottom-left button (20, 622).
        """
        if current_state == target_state:
            return True

        # Click bottom-left toggle
        self.click(20, 622)
        self.sleep_fn(1.2)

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
        max_attempts: int = 6,
        allow_esc: bool = True,
    ) -> Tuple[bool, EntryState]:
        """
        Ensure emulator reaches target_state safely.

        Execution steps:
        1. Check current state. If already target_state, return True immediately.
        2. If reciprocal state, click toggle (20, 622).
        3. If UNKNOWN:
           - Send ESC keyevent.
           - Check state again. If reached EntryState, stop sending ESC immediately.
           - If still UNKNOWN, check for Close X button and click if detected.
        4. Repeat up to max_attempts.

        Returns:
            (success: bool, final_state: EntryState)
        """
        for attempt in range(max_attempts):
            screenshot = self.capture_screenshot()
            state, _ = self.detect_state(screenshot)

            # Step 1: Already at target
            if state == target_state:
                return True, state

            # Step 2: At reciprocal entry state
            if state in (EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY):
                toggled = self.toggle_entry_state(state, target_state)
                if toggled:
                    return True, target_state
                # If toggle failed, continue loop
                continue

            # Step 3: UNKNOWN (popup, banner, dialog, submenu)
            # 3a. First: login rewards / congrats / sub-menu pages (ESC-gated inside)
            handled_modal = self.handle_login_reward_or_modal(screenshot, allow_esc=allow_esc)
            if handled_modal:
                continue

            # 3b. Primary: Send ESC once (gated by allow_esc)
            if allow_esc:
                self.press_esc()
                self.sleep_fn(0.6)
            else:
                # ESC suppressed: neutral tap instead (ZERO ESC emission)
                self.click(350, 400)
                self.sleep_fn(0.6)

            # Re-check state immediately after ESC to prevent over-ESCing
            screenshot = self.capture_screenshot()
            state, _ = self.detect_state(screenshot)

            if state == target_state:
                return True, state

            if state in (EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY):
                toggled = self.toggle_entry_state(state, target_state)
                if toggled:
                    return True, target_state
                continue

            # 3b. Fallback: Close X button (for ads / modals where ESC is ignored)
            close_pos = self.find_close_x_button(screenshot)
            if close_pos is not None:
                self.click(close_pos[0], close_pos[1])
                self.sleep_fn(0.6)

                screenshot = self.capture_screenshot()
                state, _ = self.detect_state(screenshot)
                if state == target_state:
                    return True, state
                if state in (EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY):
                    toggled = self.toggle_entry_state(state, target_state)
                    if toggled:
                        return True, target_state

        # Final check after exhausting attempts
        final_sc = self.capture_screenshot()
        final_state, _ = self.detect_state(final_sc)
        return final_state == target_state, final_state


def ensure_entry_state(
    adapter,
    target_state: EntryState = EntryState.WORLD_MAP_READY,
    max_attempts: int = 6,
    allow_esc: bool = True,
    pattern_dir: str = "patterns",
) -> Tuple[bool, EntryState]:
    """
    Convenience function for tasks to ensure entry state in one call.
    """
    recovery = EntryRecovery(adapter=adapter, pattern_dir=pattern_dir)
    return recovery.ensure_entry_state(target_state=target_state, max_attempts=max_attempts, allow_esc=allow_esc)
