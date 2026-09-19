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
        for name in ["world_map_ready", "world_map_castle", "main_city_map_menu"]:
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
            # 3a. Primary: Send ESC once
            self.press_esc()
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
    pattern_dir: str = "patterns",
) -> Tuple[bool, EntryState]:
    """
    Convenience function for tasks to ensure entry state in one call.
    """
    recovery = EntryRecovery(adapter=adapter, pattern_dir=pattern_dir)
    return recovery.ensure_entry_state(target_state=target_state, max_attempts=max_attempts)
