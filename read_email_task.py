"""
ReadEmail Task - State machine for reading email (Slice 1 + Reward Gate + Slice 2 + Slice 3).

Slice 1 scope:
  Accept: MAIN_CITY | WORLD_MAP_READY
  Flow:
    detect MAIL_BADGE
    if absent -> NO_UNREAD_MAIL, zero Mail click, done
    if present -> click Mail once -> wait -> detect MAIL_SCREEN (landmark "System")
  Result: NO_UNREAD_MAIL | MAIL_SCREEN_REACHED

Reward Gate (after MAIL_SCREEN):
  Flow:
    detect REWARD_MAIL_AVAILABLE (gift icon in mail list)
    if absent -> ESC once -> verify neutral -> NO_REWARD_MAIL, done
    if present -> continue to Slice 2
  Result: NO_REWARD_MAIL (if no reward)

Slice 2 scope (extends from MAIL_SCREEN when reward available):
  Flow:
    click "..." -> wait -> detect MAIL_SELECTION_MODE (bottom action bar)
    -> click Select All -> wait -> detect MAIL_ALL_SELECTED (green checkmark)
    -> STOP
  Result: MAIL_ALL_SELECTED_REACHED

Slice 3 scope (extends from MAIL_ALL_SELECTED):
  Flow:
    verify MAIL_ALL_SELECTED=True, CONGRATULATIONS_REWARD=False
    -> click Read All + Claim All once -> wait
    -> detect CONGRATULATIONS_REWARD (landmark "Congratulations, you got")
    -> STOP
  Result: CONGRATULATIONS_REWARD_REACHED

After Slice 3 succeeds, the reward popup is dismissed and the task makes up to
four attempts to return to a neutral MAIN_CITY or WORLD_MAP_READY entry state.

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


_PATTERNS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns")


class ReadEmailResult(Enum):
    """Terminal results for the ReadEmail task."""
    NO_UNREAD_MAIL = "NO_UNREAD_MAIL"
    NO_REWARD_MAIL = "NO_REWARD_MAIL"
    MAIL_SCREEN_REACHED = "MAIL_SCREEN_REACHED"
    MAIL_ALL_SELECTED_REACHED = "MAIL_ALL_SELECTED_REACHED"
    CONGRATULATIONS_REWARD_REACHED = "CONGRATULATIONS_REWARD_REACHED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    MAIL_CLICK_FAILED = "MAIL_CLICK_FAILED"
    MAIL_SCREEN_NOT_DETECTED = "MAIL_SCREEN_NOT_DETECTED"
    DOTS_CLICK_FAILED = "DOTS_CLICK_FAILED"
    SELECTION_MODE_NOT_DETECTED = "SELECTION_MODE_NOT_DETECTED"
    SELECT_ALL_CLICK_FAILED = "SELECT_ALL_CLICK_FAILED"
    ALL_SELECTED_NOT_DETECTED = "ALL_SELECTED_NOT_DETECTED"
    READ_ALL_CLAIM_ALL_CLICK_FAILED = "READ_ALL_CLAIM_ALL_CLICK_FAILED"
    CONGRATULATIONS_NOT_DETECTED = "CONGRATULATIONS_NOT_DETECTED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class ReadEmailGameState(Enum):
    """Game states detected by the ReadEmail task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    MAIL_SCREEN = "MAIL_SCREEN"
    MAIL_SELECTION_MODE = "MAIL_SELECTION_MODE"
    MAIL_ALL_SELECTED = "MAIL_ALL_SELECTED"
    CONGRATULATIONS_REWARD = "CONGRATULATIONS_REWARD"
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

        # Slice 3 frames
        slice3_frames = ["mail_read_all_claim_all", "mail_congratulations_reward"]
        for name in slice3_frames:
            try:
                self.frames[name] = GatherFrame(
                    name, pattern_dir="patterns/ReadEmailTask"
                )
            except FileNotFoundError as e:
                print(f"[ReadEmailTask] Warning: Could not load frame {name}: {e}")

        # Bilingual congratulations detectors (Vietnamese Binh Doan Z + English)
        for cand_name, cand_dir in [
            ("header_congrats_vi", "patterns/NewTasks"),
            ("header_congrats", "patterns/Shared"),
            ("quest_reward_popup", "patterns/Quest"),
        ]:
            try:
                self.frames[cand_name] = GatherFrame(cand_name, pattern_dir=cand_dir)
            except Exception:
                pass

        # Reward gate frame
        try:
            self.frames["mail_reward_gift"] = GatherFrame(
                "mail_reward_gift", pattern_dir="patterns/ReadEmailTask"
            )
        except FileNotFoundError as e:
            print(f"[ReadEmailTask] Warning: Could not load frame mail_reward_gift: {e}")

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
        self.screenshot_count += 1

        if self.screenshot_dir:
            filename = f"read_email_{self.screenshot_count:04d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            cv2.imwrite(filepath, screenshot)

        return screenshot

    def _detect_game_state(self, screenshot) -> ReadEmailGameState:
        # MAIL_SCREEN has highest priority (if already there)
        if "mail_screen" in self.frames:
            detected, _ = self.frames["mail_screen"].detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                return ReadEmailGameState.MAIL_SCREEN

        # MAIN_CITY detection
        if self.main_city_frame:
            detected, _ = self.main_city_frame.detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                return ReadEmailGameState.MAIN_CITY

        # WORLD_MAP_READY detection
        if self.world_map_frame:
            detected, _ = self.world_map_frame.detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                return ReadEmailGameState.WORLD_MAP_READY

        # Check EntryRecovery as fallback (supports both English and Vietnamese Binh Doan Z)
        try:
            from entry_recovery import EntryRecovery, EntryState
            st, _ = EntryRecovery().detect_state(screenshot)
            if st == EntryState.MAIN_CITY:
                return ReadEmailGameState.MAIN_CITY
            if st == EntryState.WORLD_MAP_READY:
                return ReadEmailGameState.WORLD_MAP_READY
        except Exception:
            pass

        return ReadEmailGameState.UNKNOWN

    def _detect_mail_badge(self, screenshot) -> Tuple[bool, float]:
        if "mail_badge" in self.frames:
            detected, score = self.frames["mail_badge"].detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                return True, score

        # Bilingual / VN: circular notification badge with white digit
        # Located at top-right corner of bottom-bar Mail icon (approx x=254..276, y=586..612)
        h, w = screenshot.shape[:2]
        x1, x2 = int(0.635 * w), int(0.690 * w)
        y1, y2 = int(0.900 * h), int(0.940 * h)
        roi = screenshot[y1:y2, x1:x2]
        if roi.size > 0:
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            red_mask = ((hsv[:, :, 0] <= 10) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 100)
            white_mask = (hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 180)
            red_count = int(np.sum(red_mask))
            white_count = int(np.sum(white_mask))
            if red_count >= 30 and white_count >= 4:
                return True, 0.05

        return False, 1.0

    def _detect_mail_screen(self, screenshot) -> Tuple[bool, float]:
        # 1. English header
        if "mail_screen" in self.frames:
            detected, score = self.frames["mail_screen"].detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                return True, score

        # 2. Bilingual / Language-independent: dots button ("...") present at bottom-right
        if "mail_dots_button" in self.frames:
            threshold = 0.20 if screenshot.shape[0] != 652 else 0.15
            detected, score = self.frames["mail_dots_button"].detect(
                screenshot, threshold=threshold, adapter=self.adapter
            )
            if detected:
                return True, score

        return self._find_dots_button(screenshot)

    def _find_dots_button(self, screenshot) -> Tuple[bool, float]:
        """The "..." button anywhere in the top-right corner. The system broadcast covers the header the checks above
        rely on (farm log 2026-12-25), and phones draw the button about 10% larger than the template."""
        pat = cv2.imread(os.path.join(_PATTERNS_DIR, "ReadEmailTask", "frame_mail_dots_button.png"))
        h, w = screenshot.shape[:2]
        if pat is None or screenshot.ndim != 3 or h < 200:
            return False, 1.0
        corner = screenshot[:int(0.13 * h), int(0.85 * w):].astype(np.uint8)
        best = 1.0
        for scale in (1.0, 1.1, 1.2):
            scaled = cv2.resize(pat, None, fx=scale, fy=scale)
            if scaled.shape[0] > corner.shape[0] or scaled.shape[1] > corner.shape[1]:
                continue
            diff, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(corner, scaled, cv2.TM_SQDIFF_NORMED))
            shape = cv2.matchTemplate(corner, scaled, cv2.TM_CCOEFF_NORMED)[y, x]
            if diff <= 0.12 and shape >= 0.8:
                return True, float(diff)
            best = min(best, float(diff))
        return False, best

    def _detect_mail_selection_mode(self, screenshot) -> Tuple[bool, float]:
        if "mail_selection_mode" not in self.frames:
            return False, 1.0
        return self.frames["mail_selection_mode"].detect(
            screenshot, adapter=self.adapter
        )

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

        # Extract ref region with ROI adaptation
        if h != 652:
            try:
                from roi_adapter import adapt_box_pixel, AnchorType
                (ref_x1, ref_y1), (ref_x2, ref_y2) = adapt_box_pixel(
                    frame.ref_box, w, h, anchor=AnchorType.TOP
                )
            except Exception:
                ref_x1 = int(frame.ref_box[0][0] * w)
                ref_y1 = int(frame.ref_box[0][1] * h)
                ref_x2 = int(frame.ref_box[1][0] * w)
                ref_y2 = int(frame.ref_box[1][1] * h)
        else:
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
        if "mail_icon" in self.frames:
            det, _ = self.frames["mail_icon"].detect(
                screenshot, adapter=self.adapter
            )
            if det:
                return self.frames["mail_icon"].click_box(
                    "click", self.adapter, screenshot
                )

        # Bilingual / VN bottom-bar mail button coordinate (x=245, y=625 on LDPlayer 652)
        h = screenshot.shape[0] if screenshot is not None else 652
        click_y = h - (652 - 625) if h != 652 else 625
        self.adapter.click(245, click_y)
        return True

    def _click_dots(self, screenshot) -> bool:
        if "mail_dots_button" not in self.frames:
            return False
        return self.frames["mail_dots_button"].click_box(
            "click", self.adapter, screenshot
        )

    def _click_select_all(self, screenshot) -> bool:
        if "mail_select_all" not in self.frames:
            return False
        threshold = 0.20 if screenshot.shape[0] != 652 else 0.15
        detected, _ = self.frames["mail_select_all"].detect(
            screenshot, threshold=threshold, adapter=self.adapter
        )
        if not detected:
            return False
        return self.frames["mail_select_all"].click_box(
            "click", self.adapter, screenshot
        )

    def _detect_congratulations_reward(self, screenshot) -> Tuple[bool, float]:
        # 1. English congratulations detector
        if "mail_congratulations_reward" in self.frames:
            det, score = self.frames["mail_congratulations_reward"].detect(
                screenshot, adapter=self.adapter
            )
            if det:
                return True, score

        # 2. Vietnamese congratulations detectors ("Chúc mừng nhận được")
        for cand in ["header_congrats_vi", "header_congrats", "quest_reward_popup"]:
            if cand in self.frames:
                det, score = self.frames[cand].detect(
                    screenshot, threshold=0.18, adapter=self.adapter
                )
                if det:
                    return True, score

        # 3. Direct template match fallback across common landmark locations
        for p_cand in [
            "patterns/NewTasks/header_congrats_vi.png",
            "patterns/Shared/header_congrats.png",
            "patterns/Quest/template_quest_reward_popup.png",
        ]:
            if os.path.exists(p_cand):
                tpl = cv2.imread(p_cand)
                if tpl is not None:
                    h, w = screenshot.shape[:2]
                    th, tw = tpl.shape[:2]
                    roi = screenshot[int(0.20 * h):int(0.35 * h), int(0.15 * w):int(0.85 * w)]
                    if roi.shape[0] >= th and roi.shape[1] >= tw:
                        try:
                            res = cv2.matchTemplate(roi, tpl, cv2.TM_SQDIFF_NORMED)
                            if float(res.min()) <= 0.18:
                                return True, float(res.min())
                            if roi.ndim == 3 and roi.shape[2] == 3:
                                conv = cv2.cvtColor(roi, cv2.COLOR_RGB2BGR)
                                res_c = cv2.matchTemplate(conv, tpl, cv2.TM_SQDIFF_NORMED)
                                if float(res_c.min()) <= 0.18:
                                    return True, float(res_c.min())
                        except Exception:
                            pass

        # 4. Ribbon banner check (warm red/orange/gold ribbon in reward popup header)
        h, w = screenshot.shape[:2]
        ribbon_roi = screenshot[int(0.22 * h):int(0.34 * h), int(0.18 * w):int(0.82 * w)]
        if ribbon_roi.size > 0:
            hsv = cv2.cvtColor(ribbon_roi, cv2.COLOR_BGR2HSV)
            # Check warm gold/red tones (H in [10, 35] or [165, 180])
            warm_mask = (((hsv[:, :, 0] >= 10) & (hsv[:, :, 0] <= 35)) | (hsv[:, :, 0] >= 165)) & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 100)
            if int(np.sum(warm_mask > 0)) > 150:
                return True, 0.05

        return False, 1.0

    def _click_read_all_claim_all(self, screenshot) -> bool:
        if "mail_read_all_claim_all" not in self.frames:
            return False
        return self.frames["mail_read_all_claim_all"].click_box(
            "click", self.adapter, screenshot
        )

    def _detect_reward_mail_available(self, screenshot) -> Tuple[bool, float]:
        if "mail_reward_gift" not in self.frames:
            return False, 1.0
        return self.frames["mail_reward_gift"].detect(
            screenshot, adapter=self.adapter
        )

    def _detect_main_city(self, screenshot) -> Tuple[bool, float]:
        try:
            from entry_recovery import EntryRecovery, EntryState
            st, sc = EntryRecovery().detect_state(screenshot)
            if st == EntryState.MAIN_CITY:
                return True, sc
        except Exception:
            pass
        if self.main_city_frame is None:
            return False, 1.0
        return self.main_city_frame.detect(screenshot, adapter=self.adapter)

    def _esc_once(self):
        self.adapter.send_key("{ESC}")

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

        # === Reward Gate: MAIL_SCREEN -> check REWARD_MAIL_AVAILABLE ===
        screenshot = self._capture_screenshot()

        # Verify MAIL_SCREEN is still active
        mail_screen_ok, _ = self._detect_mail_screen(screenshot)
        if not mail_screen_ok:
            self.last_result = ReadEmailResult.MAIL_SCREEN_NOT_DETECTED
            return self.last_result

        reward_available, reward_score = self._detect_reward_mail_available(screenshot)

        if not reward_available:
            # No reward mail -> ESC once -> verify neutral -> NO_REWARD_MAIL
            self._esc_once()
            time.sleep(1.0)

            exit_screenshot = self._capture_screenshot()
            st_exit = self._detect_game_state(exit_screenshot)
            if st_exit not in self.ENTRY_STATES:
                self.last_result = ReadEmailResult.TECHNICAL_FAILURE
                return self.last_result

            self.last_result = ReadEmailResult.NO_REWARD_MAIL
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

        # === Slice 3: From MAIL_ALL_SELECTED -> click Read All + Claim All -> CONGRATULATIONS_REWARD ===
        screenshot = self._capture_screenshot()

        # Verify clean base: MAIL_ALL_SELECTED=True, CONGRATULATIONS_REWARD=False
        all_sel_ok, _ = self._detect_mail_all_selected(screenshot)
        cong_already, _ = self._detect_congratulations_reward(screenshot)

        if not all_sel_ok:
            self.last_result = ReadEmailResult.ALL_SELECTED_NOT_DETECTED
            return self.last_result

        if cong_already:
            self.last_result = ReadEmailResult.TECHNICAL_FAILURE
            return self.last_result

        # Click Read All + Claim All once
        raca_ok = self._click_read_all_claim_all(screenshot)
        if not raca_ok:
            self.last_result = ReadEmailResult.READ_ALL_CLAIM_ALL_CLICK_FAILED
            return self.last_result

        # Wait for CONGRATULATIONS_REWARD
        cong_detected, cong_score = self._wait_for_state(
            self._detect_congratulations_reward, self.config.transition_timeout
        )

        if not cong_detected:
            self.last_result = ReadEmailResult.CONGRATULATIONS_NOT_DETECTED
            return self.last_result

        # Dismiss the reward popup, then unwind Mail back to a neutral state.
        # Cleanup is best-effort: claiming the reward remains a successful result.
        self.adapter.click(200, 500)
        time.sleep(1.0)
        for _ in range(4):
            exit_screenshot = self._capture_screenshot()
            if self._detect_game_state(exit_screenshot) in self.ENTRY_STATES:
                break
            self._esc_once()
            time.sleep(1.0)

        self.last_result = ReadEmailResult.CONGRATULATIONS_REWARD_REACHED
        return self.last_result
