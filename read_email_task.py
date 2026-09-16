"""
ReadEmail Task - State machine for reading email (Slice 1).

Slice 1 scope:
  Accept: MAIN_CITY | WORLD_MAP_READY
  Flow:
    detect MAIL_BADGE
    if absent -> NO_UNREAD_MAIL, zero Mail click, done
    if present -> click Mail once -> wait -> detect MAIL_SCREEN (landmark "System") -> done
  Result: NO_UNREAD_MAIL | MAIL_SCREEN_REACHED

NOT implemented in Slice 1:
  click "...", Select All, Read All, Claim All,
  Congratulations popup, ESC recovery, full E2E,
  Task registry, Script Runner integration.

Usage:
    task = ReadEmailTask(adapter, config)
    result = task.run()
"""

import cv2
import time
import os
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, Tuple

from gather_task import GatherFrame


class ReadEmailResult(Enum):
    """Terminal results for the ReadEmail task (Slice 1)."""
    NO_UNREAD_MAIL = "NO_UNREAD_MAIL"
    MAIL_SCREEN_REACHED = "MAIL_SCREEN_REACHED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    MAIL_CLICK_FAILED = "MAIL_CLICK_FAILED"
    MAIL_SCREEN_NOT_DETECTED = "MAIL_SCREEN_NOT_DETECTED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class ReadEmailGameState(Enum):
    """Game states detected by the ReadEmail task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    MAIL_SCREEN = "MAIL_SCREEN"
    UNKNOWN = "UNKNOWN"


@dataclass
class ReadEmailConfig:
    """Configuration for the ReadEmail task."""
    transition_timeout: float = 8.0
    poll_interval: float = 0.5
    screenshot_dir: Optional[str] = None


class ReadEmailTask:
    """
    ReadEmail task - Slice 1.

    Flow:
      1. Verify entry state is MAIN_CITY or WORLD_MAP_READY
      2. Detect MAIL_BADGE
      3. If absent -> NO_UNREAD_MAIL (zero Mail click)
      4. If present -> click Mail once -> wait -> detect MAIL_SCREEN -> done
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

    def _click_mail(self, screenshot) -> bool:
        if "mail_icon" not in self.frames:
            return False
        return self.frames["mail_icon"].click_box("click", self.adapter, screenshot)

    def _wait_for_mail_screen(self, timeout: float) -> Tuple[bool, ReadEmailGameState]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(self.config.poll_interval)
            screenshot = self._capture_screenshot()
            detected, score = self._detect_mail_screen(screenshot)
            if detected:
                return True, ReadEmailGameState.MAIL_SCREEN
        return False, ReadEmailGameState.UNKNOWN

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
        screen_detected, screen_state = self._wait_for_mail_screen(
            self.config.transition_timeout
        )

        if screen_detected:
            self.last_result = ReadEmailResult.MAIL_SCREEN_REACHED
        else:
            self.last_result = ReadEmailResult.MAIL_SCREEN_NOT_DETECTED

        return self.last_result
