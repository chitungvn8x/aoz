"""
ReadEmail Task - State machine for reading email (Slice 1 + Slice 2).

Slice 1 scope:
  Accept: MAIN_CITY | WORLD_MAP_READY
  Flow:
    detect MAIL_BADGE
    if absent -> NO_UNREAD_MAIL, zero Mail click, done
    if present -> click Mail once -> wait -> detect MAIL_SCREEN (landmark "System") -> done
  Result: NO_UNREAD_MAIL | MAIL_SCREEN_REACHED

Slice 2 scope (extends from MAIL_SCREEN):
  Flow:
    click "..." -> wait -> detect MAIL_SELECTION_MODE (bottom action bar)
    -> click Select All -> wait -> detect MAIL_ALL_SELECTED (green checkmark)
    -> STOP
  Result: MAIL_ALL_SELECTED_REACHED

NOT implemented:
  Read All, Claim All, Read All + Claim All,
  Congratulations popup, ESC recovery, full E2E,
  Task registry, Script Runner integration.

Usage:
    task = ReadEmailTask(adapter, config)
    result = task.run()
"""

import cv2
import numpy as np
import time
import os
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, Tuple

from gather_task import GatherFrame


class ReadEmailResult(Enum):
    """Terminal results for the ReadEmail task."""
    NO_UNREAD_MAIL = "NO_UNREAD_MAIL"
    MAIL_SCREEN_REACHED = "MAIL_SCREEN_REACHED"
    MAIL_ALL_SELECTED_REACHED = "MAIL_ALL_SELECTED_REACHED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    MAIL_CLICK_FAILED = "MAIL_CLICK_FAILED"
    MAIL_SCREEN_NOT_DETECTED = "MAIL_SCREEN_NOT_DETECTED"
    DOTS_CLICK_FAILED = "DOTS_CLICK_FAILED"
    SELECTION_MODE_NOT_DETECTED = "SELECTION_MODE_NOT_DETECTED"
    SELECT_ALL_CLICK_FAILED = "SELECT_ALL_CLICK_FAILED"
    ALL_SELECTED_NOT_DETECTED = "ALL_SELECTED_NOT_DETECTED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class ReadEmailGameState(Enum):
    """Game states detected by the ReadEmail task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    MAIL_SCREEN = "MAIL_SCREEN"
    MAIL_SELECTION_MODE = "MAIL_SELECTION_MODE"
    MAIL_ALL_SELECTED = "MAIL_ALL_SELECTED"
    UNKNOWN = "UNKNOWN"


@dataclass
class ReadEmailConfig:
    """Configuration for the ReadEmail task."""
    transition_timeout: float = 8.0
    poll_interval: float = 0.5
    screenshot_dir: Optional[str] = None
    green_check_threshold: float = 0.05


class ReadEmailTask:
    """
    ReadEmail task - Slice 1 + Slice 2.

    Slice 1 Flow:
      1. Verify entry state is MAIN_CITY or WORLD_MAP_READY
      2. Detect MAIL_BADGE
      3. If absent -> NO_UNREAD_MAIL (zero Mail click)
      4. If present -> click Mail once -> wait -> detect MAIL_SCREEN -> done

    Slice 2 Flow (from MAIL_SCREEN):
      5. Click "..." once -> wait -> detect MAIL_SELECTION_MODE
      6. Click Select All once -> wait -> detect MAIL_ALL_SELECTED -> done
    """

    ENTRY_STATES = {ReadEmailGameState.MAIN_CITY, ReadEmailGameState.WORLD_MAP_READY}

    def __init__(self, adapter, config: Optional[ReadEmailConfig] = None):
        self.adapter = adapter
        self.config = config or ReadEmailConfig()
        self.screenshot_dir = self.config.screenshot_dir or "debug/read_email"
        os.makedirs(self.screenshot_dir, exist_ok=True)

        self.frames = {}
        self._load_frames()

        self.screenshot_count = 0
        self.last_result = None

    def _load_frames(self):
        frame_names = ["mail_badge", "mail_screen", "mail_icon"]
        for name in frame_names:
            try:
                self.frames[name] = GatherFrame(
                    name, pattern_dir="patterns/ReadEmailTask"
                )
            except FileNotFoundError as e:
                print(f"[ReadEmailTask] Warning: Could not load frame {name}: {e}")

        # Slice 2 frames
        slice2_frames = ["mail_selection_mode", "mail_dots_button",
                         "mail_green_check", "mail_select_all"]
        for name in slice2_frames:
            try:
                self.frames[name] = GatherFrame(
                    name, pattern_dir="patterns/ReadEmailTask"
                )
            except FileNotFoundError as e:
                print(f"[ReadEmailTask] Warning: Could not load frame {name}: {e}")

        # Load MAIN_CITY detector from Gather patterns
        try:
            self.main_city_frame = GatherFrame("main_city_map_menu")
        except FileNotFoundError:
            self.main_city_frame = None

        # Load WORLD_MAP_READY detector from Gather patterns
        try:
            self.world_map_frame = GatherFrame("world_map_ready")
        except FileNotFoundError:
            self.world_map_frame = None

    def _capture_screenshot(self):
        screenshot = self.adapter.capture_game_area()
        screenshot = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
        self.screenshot_count += 1

        if self.screenshot_dir:
            filename = f"read_email_{self.screenshot_count:04d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            cv2.imwrite(filepath, screenshot)

        return screenshot

    def _detect_game_state(self, screenshot) -> ReadEmailGameState:
        # MAIL_SCREEN has highest priority (if already there)
        if "mail_screen" in self.frames:
            detected, _ = self.frames["mail_screen"].detect(screenshot)
            if detected:
                return ReadEmailGameState.MAIL_SCREEN

        # WORLD_MAP_READY
        if self.world_map_frame:
            detected, _ = self.world_map_frame.detect(screenshot)
            if detected:
                return ReadEmailGameState.WORLD_MAP_READY

        # MAIN_CITY
        if self.main_city_frame:
            detected, _ = self.main_city_frame.detect(screenshot)
            if detected:
                return ReadEmailGameState.MAIN_CITY

        return ReadEmailGameState.UNKNOWN

    def _detect_mail_badge(self, screenshot) -> Tuple[bool, float]:
        if "mail_badge" not in self.frames:
            return False, 1.0
        return self.frames["mail_badge"].detect(screenshot)

    def _detect_mail_screen(self, screenshot) -> Tuple[bool, float]:
        if "mail_screen" not in self.frames:
            return False, 1.0
        return self.frames["mail_screen"].detect(screenshot)

    def _detect_mail_selection_mode(self, screenshot) -> Tuple[bool, float]:
        if "mail_selection_mode" not in self.frames:
            return False, 1.0
        return self.frames["mail_selection_mode"].detect(screenshot)

    def _detect_mail_all_selected(self, screenshot) -> Tuple[bool, float]:
        """Detect MAIL_ALL_SELECTED using green checkmark pixel analysis.

        Uses HSV green pixel ratio in the checkmark region instead of
        template matching, because the gift box icon in selection mode
        has similar shape to the green checkmark causing false positives.
        """
        if "mail_green_check" not in self.frames:
            return False, 1.0

        frame = self.frames["mail_green_check"]
        h, w = screenshot.shape[:2]

        # Extract ref region
        ref_x1 = int(frame.ref_box[0][0] * w)
        ref_y1 = int(frame.ref_box[0][1] * h)
        ref_x2 = int(frame.ref_box[1][0] * w)
        ref_y2 = int(frame.ref_box[1][1] * h)

        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if region.size == 0:
            return False, 1.0

        # HSV green detection
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        green_mask = cv2.inRange(hsv, (35, 50, 50), (85, 255, 255))
        green_ratio = np.sum(green_mask > 0) / green_mask.size

        detected = green_ratio > self.config.green_check_threshold
        # Return ratio as score (inverted: lower = more green = detected)
        score = 1.0 - green_ratio
        return detected, score

    def _click_mail(self, screenshot) -> bool:
        if "mail_icon" not in self.frames:
            return False
        return self.frames["mail_icon"].click_box("click", self.adapter, screenshot)

    def _click_dots(self, screenshot) -> bool:
        if "mail_dots_button" not in self.frames:
            return False
        return self.frames["mail_dots_button"].click_box(
            "click", self.adapter, screenshot
        )

    def _click_select_all(self, screenshot) -> bool:
        if "mail_select_all" not in self.frames:
            return False
        return self.frames["mail_select_all"].click_box(
            "click", self.adapter, screenshot
        )

    def _wait_for_state(self, detect_fn, timeout: float) -> Tuple[bool, float]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(self.config.poll_interval)
            screenshot = self._capture_screenshot()
            detected, score = detect_fn(screenshot)
            if detected:
                return True, score
        return False, 1.0

    def run(self) -> ReadEmailResult:
        screenshot = self._capture_screenshot()
        game_state = self._detect_game_state(screenshot)

        if game_state not in self.ENTRY_STATES:
            self.last_result = ReadEmailResult.ENTRY_STATE_INVALID
            return self.last_result

        badge_detected, badge_score = self._detect_mail_badge(screenshot)

        if not badge_detected:
            self.last_result = ReadEmailResult.NO_UNREAD_MAIL
            return self.last_result

        # MAIL_BADGE present -> click Mail once
        click_ok = self._click_mail(screenshot)
        if not click_ok:
            self.last_result = ReadEmailResult.MAIL_CLICK_FAILED
            return self.last_result

        # Wait for MAIL_SCREEN
        screen_detected, screen_score = self._wait_for_state(
            self._detect_mail_screen, self.config.transition_timeout
        )

        if not screen_detected:
            self.last_result = ReadEmailResult.MAIL_SCREEN_NOT_DETECTED
            return self.last_result

        # === Slice 2: From MAIL_SCREEN -> click "..." -> MAIL_SELECTION_MODE ===
        screenshot = self._capture_screenshot()

        # Verify clean base: MAIL_SCREEN=True, not already in selection mode
        mail_screen_ok, _ = self._detect_mail_screen(screenshot)
        sel_mode_already, _ = self._detect_mail_selection_mode(screenshot)
        all_selected_already, _ = self._detect_mail_all_selected(screenshot)

        if not mail_screen_ok:
            self.last_result = ReadEmailResult.MAIL_SCREEN_NOT_DETECTED
            return self.last_result

        if sel_mode_already or all_selected_already:
            self.last_result = ReadEmailResult.TECHNICAL_FAILURE
            return self.last_result

        # Click "..." once
        dots_ok = self._click_dots(screenshot)
        if not dots_ok:
            self.last_result = ReadEmailResult.DOTS_CLICK_FAILED
            return self.last_result

        # Wait for MAIL_SELECTION_MODE
        sel_detected, sel_score = self._wait_for_state(
            self._detect_mail_selection_mode, self.config.transition_timeout
        )

        if not sel_detected:
            self.last_result = ReadEmailResult.SELECTION_MODE_NOT_DETECTED
            return self.last_result

        # === Slice 2: MAIL_SELECTION_MODE -> click Select All -> MAIL_ALL_SELECTED ===
        screenshot = self._capture_screenshot()

        # Verify clean base: selection mode active, not already all selected
        sel_ok, _ = self._detect_mail_selection_mode(screenshot)
        all_sel_already, _ = self._detect_mail_all_selected(screenshot)

        if not sel_ok:
            self.last_result = ReadEmailResult.SELECTION_MODE_NOT_DETECTED
            return self.last_result

        if all_sel_already:
            self.last_result = ReadEmailResult.TECHNICAL_FAILURE
            return self.last_result

        # Click Select All once
        select_ok = self._click_select_all(screenshot)
        if not select_ok:
            self.last_result = ReadEmailResult.SELECT_ALL_CLICK_FAILED
            return self.last_result

        # Wait for MAIL_ALL_SELECTED
        all_sel_detected, all_sel_score = self._wait_for_state(
            self._detect_mail_all_selected, self.config.transition_timeout
        )

        if not all_sel_detected:
            self.last_result = ReadEmailResult.ALL_SELECTED_NOT_DETECTED
            return self.last_result

        self.last_result = ReadEmailResult.MAIL_ALL_SELECTED_REACHED
        return self.last_result
