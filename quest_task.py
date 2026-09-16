"""
Quest Task - State machine for Daily Quest analysis (Slice 1.1).

Slice 1.1 scope:
    MAIN_CITY -> inspect Quest button reward indicator ->
    CASE A: reward present -> open Quest -> verify QUEST_DAILY ->
            DAILY_HAS_REWARD -> inspect chest states -> target chest -> STOP
    CASE B: no reward -> NO_QUEST_REWARD_AVAILABLE -> STOP

Do NOT actually click the Daily reward chest in Slice 1.1.

Usage:
    task = QuestTask(adapter)
    result = task.run()
"""

import cv2
import pickle
import time
import os
import numpy as np
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, Tuple, List

from aooutils.Navigator import Frame


class QuestResult(Enum):
    """Terminal results for the Quest task (Slice 1.1)."""
    NO_QUEST_REWARD_AVAILABLE = "NO_QUEST_REWARD_AVAILABLE"
    DAILY_NO_REWARD = "DAILY_NO_REWARD"
    DAILY_TARGET_FOUND = "DAILY_TARGET_FOUND"
    DAILY_ALL_OPENED = "DAILY_ALL_OPENED"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    QUEST_NOT_OPENED = "QUEST_NOT_OPENED"
    UNKNOWN_STATE = "UNKNOWN_STATE"


class QuestGameState(Enum):
    """Game states detected by the Quest task."""
    MAIN_CITY = "MAIN_CITY"
    QUEST_DAILY = "QUEST_DAILY"
    UNKNOWN = "UNKNOWN"


class DailyChestState(Enum):
    """State of an individual Daily Quest chest."""
    OPENED = "OPENED"
    CLOSED = "CLOSED"
    UNKNOWN = "UNKNOWN"


@dataclass
class DailyChestTarget:
    """Result of Daily chest analysis."""
    has_reward: bool
    chest_states: List[DailyChestState] = field(default_factory=list)
    target_index: Optional[int] = None
    target_x: Optional[int] = None
    target_y: Optional[int] = None


@dataclass
class QuestConfig:
    """Configuration for the Quest task."""
    screenshot_dir: Optional[str] = None


class QuestFrame:
    """
    Represents a Quest-specific frame for state detection.

    Uses the project's template matching convention:
    cv2.TM_SQDIFF_NORMED, threshold 0.15.
    """

    def __init__(self, name: str, pattern_dir: str = "patterns/Quest"):
        self.name = name
        pattern_path = os.path.join(pattern_dir, f"template_{name}.png")
        pickle_path = os.path.join(pattern_dir, f"template_{name}.pickle")

        if not os.path.exists(pattern_path):
            raise FileNotFoundError(f"Pattern not found: {pattern_path}")
        if not os.path.exists(pickle_path):
            raise FileNotFoundError(f"Pickle not found: {pickle_path}")

        self.pattern = cv2.imread(pattern_path)
        with open(pickle_path, 'rb') as f:
            data = pickle.load(f)

        self.ref_box = data['ref_box']

    def detect(self, screenshot: cv2.Mat, threshold: float = 0.15) -> Tuple[bool, float]:
        h, w = screenshot.shape[:2]
        ref_x1 = int(self.ref_box[0][0] * w)
        ref_y1 = int(self.ref_box[0][1] * h)
        ref_x2 = int(self.ref_box[1][0] * w)
        ref_y2 = int(self.ref_box[1][1] * h)

        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if ref_region.size == 0:
            return False, 1.0

        try:
            result = cv2.matchTemplate(ref_region, self.pattern, cv2.TM_SQDIFF_NORMED)
            min_score = result.min()
            return min_score <= threshold, min_score
        except Exception:
            return False, 1.0

    def detect_crop(self, crop: cv2.Mat, threshold: float = 0.15) -> Tuple[bool, float]:
        if crop.size == 0:
            return False, 1.0
        th, tw = self.pattern.shape[:2]
        ch, cw = crop.shape[:2]
        if ch < th or cw < tw:
            return False, 1.0
        try:
            result = cv2.matchTemplate(crop, self.pattern, cv2.TM_SQDIFF_NORMED)
            min_score = result.min()
            return min_score <= threshold, min_score
        except Exception:
            return False, 1.0


class QuestDetector:
    """
    Detector for Quest-related game states.

    Uses tightly cropped semantic templates with cv2.TM_SQDIFF_NORMED.
    Standard threshold: 0.15.
    """

    THRESHOLD = 0.15

    def __init__(self):
        self.frames = {}
        self._load_frames()

        # Known Daily chest positions and crop boxes (400x652 screenshot)
        # Derived from source screenshot analysis
        # (x1, y1, x2, y2) crop regions for each chest
        self.daily_chest_crops = [
            (30, 95, 85, 160),    # 30pts
            (80, 95, 130, 160),   # 60pts
            (125, 90, 180, 160),  # 150pts
            (195, 90, 250, 160),  # 210pts
            (250, 90, 310, 160),  # 270pts
            (330, 85, 395, 160),  # 360pts
        ]

        # Click targets (center of each chest)
        self.daily_chest_positions = [
            (57, 129),   # 30pts
            (105, 129),  # 60pts
            (152, 129),  # 150pts
            (222, 129),  # 210pts
            (280, 129),  # 270pts
            (362, 129),  # 360pts
        ]

    def _load_frames(self):
        frame_names = [
            "quest_daily",
            "daily_has_reward",
            "daily_chest_closed_small",
            "daily_chest_opened_small",
            "daily_chest_closed_large",
            "mc_quest_reward",
            "quest_button",
            "quest_reward_popup",
        ]
        for name in frame_names:
            try:
                self.frames[name] = QuestFrame(name)
            except FileNotFoundError as e:
                print(f"[QuestDetector] Warning: Could not load frame {name}: {e}")

    def detect_quest_daily(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        if "quest_daily" not in self.frames:
            return False, 1.0
        return self.frames["quest_daily"].detect(screenshot)

    def detect_daily_has_reward(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        if "daily_has_reward" not in self.frames:
            return False, 1.0
        return self.frames["daily_has_reward"].detect(screenshot)

    def detect_mc_quest_reward(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """
        Detect MAIN_CITY quest reward indicator using connected-component analysis.

        Method: Find blue badge pixels in the Quest button area, then analyze
        the largest connected component. The reward badge is a coherent circular
        blue region, while no-reward Quest button artwork consists of multiple
        small blue regions.

        Parameters:
        - ROI: x=30-50, y=390-410 (tight around badge location)
        - HSV bounds: H=100-130, S>100, V>180 (blue pixels)
        - Feature: largest connected component area
        - Threshold: > 50 pixels in largest component = reward present

        Measured evidence (tight ROI 20x20 = 400 pixels):
        - offline_reward: largest component = 149 pixels (37.2%)
        - offline_no_reward: largest component = 44 pixels (11.0%)
        - live: largest component = 55 pixels (13.8%)
        - Decision boundary: 50 pixels
        - Min positive: 55, Max negative: 44
        - Absolute margin: +11 pixels
        - Relative margin: +25%
        """
        # Tight ROI around badge location (30, 390) to (50, 410)
        roi = screenshot[390:410, 30:50]
        if roi.size == 0:
            return False, 1.0

        # Convert to HSV
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        # Create blue mask (H=100-130, S>100, V>180)
        blue_mask = ((hsv[:, :, 0] > 100) & (hsv[:, :, 0] < 130) &
                     (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 180))

        # Find connected components
        num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
            blue_mask.astype(np.uint8) * 255)

        if num_labels <= 1:
            # No blue components found
            return False, 0.0

        # Find largest component area (excluding background label 0)
        largest_area = stats[1:, cv2.CC_STAT_AREA].max()

        # Threshold: reward badge has > 50 pixels in largest component
        has_reward = largest_area > 50

        return has_reward, float(largest_area)

    def detect_quest_button(self, screenshot: cv2.Mat) -> Tuple[bool, float, Optional[Tuple[int, int, int, int]]]:
        """
        Detect QUEST_BUTTON in bottom navigation bar using template matching.

        The Quest button is the second button from the left in the bottom navigation bar.
        It contains the Quest icon and the label "Quest" below it.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if QUEST_BUTTON detected
        - score: Template matching score (lower is better for TM_SQDIFF_NORMED)
        - match_box: (x1, y1, x2, y2) bounding box of the match, or None if not detected
        """
        if "quest_button" not in self.frames:
            return False, 1.0, None

        detected, score = self.frames["quest_button"].detect(screenshot)

        if not detected:
            return False, score, None

        # Get the match location from the frame
        # We need to recalculate to get the match box
        h, w = screenshot.shape[:2]
        ref_box = self.frames["quest_button"].ref_box
        ref_x1 = int(ref_box[0][0] * w)
        ref_y1 = int(ref_box[0][1] * h)
        ref_x2 = int(ref_box[1][0] * w)
        ref_y2 = int(ref_box[1][1] * h)

        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]

        # Perform template matching to get the match location
        result = cv2.matchTemplate(ref_region, self.frames["quest_button"].pattern, cv2.TM_SQDIFF_NORMED)
        _, _, min_loc, _ = cv2.minMaxLoc(result)

        # Calculate match box in screenshot coordinates
        match_x = ref_x1 + min_loc[0]
        match_y = ref_y1 + min_loc[1]
        match_w = self.frames["quest_button"].pattern.shape[1]
        match_h = self.frames["quest_button"].pattern.shape[0]

        match_box = (match_x, match_y, match_x + match_w, match_y + match_h)

        return True, score, match_box

    def detect_quest_reward_popup(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """
        Detect QUEST_REWARD_POPUP using template matching.

        The popup contains the text "Congratulations, you got" which appears
        after claiming a Daily Quest chest reward.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if QUEST_REWARD_POPUP detected
        - score: Template matching score (lower is better for TM_SQDIFF_NORMED)
        """
        if "quest_reward_popup" not in self.frames:
            return False, 1.0
        return self.frames["quest_reward_popup"].detect(screenshot)

    def detect_daily_chest_state(
        self, screenshot: cv2.Mat, chest_crop: Tuple[int, int, int, int]
    ) -> Tuple[DailyChestState, float, float]:
        x1, y1, x2, y2 = chest_crop
        crop = screenshot[y1:y2, x1:x2]
        if crop.size == 0:
            return DailyChestState.UNKNOWN, 1.0, 1.0

        closed_score = 1.0
        opened_score = 1.0

        for name in ["daily_chest_closed_small", "daily_chest_closed_large"]:
            if name in self.frames:
                detected, score = self.frames[name].detect_crop(crop, self.THRESHOLD)
                if score < closed_score:
                    closed_score = score

        for name in ["daily_chest_opened_small"]:
            if name in self.frames:
                detected, score = self.frames[name].detect_crop(crop, self.THRESHOLD)
                if score < opened_score:
                    opened_score = score

        closed_match = closed_score <= self.THRESHOLD
        opened_match = opened_score <= self.THRESHOLD

        if opened_match and not closed_match:
            return DailyChestState.OPENED, closed_score, opened_score
        elif closed_match and not opened_match:
            return DailyChestState.CLOSED, closed_score, opened_score
        elif closed_match and opened_match:
            if closed_score <= opened_score:
                return DailyChestState.CLOSED, closed_score, opened_score
            else:
                return DailyChestState.OPENED, closed_score, opened_score
        else:
            if closed_score < opened_score:
                return DailyChestState.CLOSED, closed_score, opened_score
            else:
                return DailyChestState.OPENED, closed_score, opened_score

    def analyze_daily_chests(self, screenshot: cv2.Mat) -> DailyChestTarget:
        has_reward, reward_score = self.detect_daily_has_reward(screenshot)

        if not has_reward:
            return DailyChestTarget(has_reward=False)

        chest_states = []
        for crop in self.daily_chest_crops:
            state, cs, os = self.detect_daily_chest_state(screenshot, crop)
            chest_states.append(state)

        target_index = None
        target_x = None
        target_y = None

        opened_count = sum(1 for s in chest_states if s == DailyChestState.OPENED)

        if opened_count == 0:
            target_index = 0
        else:
            opened_start = None
            for i, state in enumerate(chest_states):
                if state == DailyChestState.OPENED:
                    opened_start = i
                    break

            if opened_start is not None:
                opened_end = opened_start
                for i in range(opened_start, len(chest_states)):
                    if chest_states[i] == DailyChestState.OPENED:
                        opened_end = i + 1
                    else:
                        break

                if opened_end < len(chest_states):
                    target_index = opened_end

        if target_index is not None and target_index < len(self.daily_chest_positions):
            target_x, target_y = self.daily_chest_positions[target_index]

        return DailyChestTarget(
            has_reward=True,
            chest_states=chest_states,
            target_index=target_index,
            target_x=target_x,
            target_y=target_y,
        )


class QuestTask:
    """
    Quest task (Slice 1.1).

    Flow:
    1. Start from MAIN_CITY
    2. Detect MAIN_CITY using existing Navigator pattern (read-only)
    3. Detect Quest button reward indicator
    4. CASE A (reward present): open Quest, verify QUEST_DAILY,
       analyze Daily chests, determine target -> STOP
    5. CASE B (no reward): NO_QUEST_REWARD_AVAILABLE -> STOP

    Do NOT click chest in this slice.
    """

    def __init__(self, adapter, config: Optional[QuestConfig] = None):
        self.adapter = adapter
        self.config = config or QuestConfig()
        self.screenshot_dir = self.config.screenshot_dir or "debug/quest"
        os.makedirs(self.screenshot_dir, exist_ok=True)

        self.detector = QuestDetector()
        self.screenshot_count = 0

        # Use shared Frame class with map_menu landmark for MAIN_CITY detection
        self._main_city_frame = Frame("main_city", "map_menu")

    def _capture_screenshot(self) -> cv2.Mat:
        screenshot = self.adapter.capture_game_area()
        screenshot = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
        self.screenshot_count += 1

        if self.screenshot_dir:
            filename = f"quest_{self.screenshot_count:04d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            cv2.imwrite(filepath, screenshot)

        return screenshot

    def _detect_main_city(self, screenshot: cv2.Mat) -> bool:
        """
        Detect MAIN_CITY using the shared Frame.am_i_here() method.

        Uses the approved map_menu landmark via the shared Navigator Frame class.
        """
        try:
            return self._main_city_frame.am_i_here(screenshot)
        except Exception:
            return False

    def _open_quest(self) -> bool:
        screenshot = self._capture_screenshot()

        if not self._detect_main_city(screenshot):
            print("[QuestTask] Not in MAIN_CITY, cannot open Quest")
            return False

        has_reward, blue_bright = self.detector.detect_mc_quest_reward(screenshot)
        print(f"[QuestTask] MAIN_CITY quest reward indicator: {has_reward} (blue_bright={blue_bright:.0f})")

        if not has_reward:
            print("[QuestTask] No quest reward indicator on MAIN_CITY")
            return False

        # Detect QUEST_BUTTON using template matching
        quest_detected, quest_score, quest_box = self.detector.detect_quest_button(screenshot)

        if not quest_detected or quest_box is None:
            print("[QuestTask] QUEST_BUTTON not detected")
            return False

        # Calculate click target from match box center
        click_x = (quest_box[0] + quest_box[2]) // 2
        click_y = (quest_box[1] + quest_box[3]) // 2

        print(f"[QuestTask] QUEST_BUTTON detected (score={quest_score:.4f}, box={quest_box})")
        print(f"[QuestTask] Clicking Quest button at ({click_x}, {click_y})")
        self.adapter.click(click_x, click_y)
        time.sleep(2)

        screenshot = self._capture_screenshot()
        quest_daily_detected, score = self.detector.detect_quest_daily(screenshot)
        if quest_daily_detected:
            print(f"[QuestTask] QUEST_DAILY detected (score={score:.4f})")
            return True

        for _ in range(3):
            self.adapter.send_key("{ESC}")
            time.sleep(0.5)
            screenshot = self._capture_screenshot()
            if self._detect_main_city(screenshot):
                break

        return False

    def _wait_for_state(
        self,
        target_state: QuestGameState,
        timeout: float = 10.0,
        interval: float = 0.5,
    ) -> Tuple[bool, QuestGameState]:
        start_time = time.time()
        state = QuestGameState.UNKNOWN
        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            state = self._detect_state(screenshot)
            if state == target_state:
                return True, state
            time.sleep(interval)
        return False, state

    def _detect_state(self, screenshot: cv2.Mat) -> QuestGameState:
        quest_daily_detected, score = self.detector.detect_quest_daily(screenshot)
        if quest_daily_detected:
            return QuestGameState.QUEST_DAILY
        return QuestGameState.UNKNOWN

    def _click_daily_chest(self, chest_target: DailyChestTarget) -> bool:
        """
        Click the selected Daily chest exactly once.

        Args:
            chest_target: The target chest to click

        Returns:
            True if click was executed, False if target cannot be resolved
        """
        if chest_target.target_x is None or chest_target.target_y is None:
            print("[QuestTask] Cannot click chest: target not resolved")
            return False

        click_x = chest_target.target_x
        click_y = chest_target.target_y

        print(f"[QuestTask] Clicking Daily chest at ({click_x}, {click_y})")
        self.adapter.click(click_x, click_y)
        time.sleep(2)  # Wait for transition

        return True

    def _wait_for_popup(self, timeout: float = 5.0) -> Tuple[bool, float]:
        """
        Wait for QUEST_REWARD_POPUP to appear after chest click.

        Args:
            timeout: Maximum time to wait for popup

        Returns:
            Tuple of (detected, score)
        """
        start_time = time.time()
        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            detected, score = self.detector.detect_quest_reward_popup(screenshot)
            if detected:
                return True, score
            time.sleep(0.5)
        return False, 1.0

    def _dismiss_popup(self) -> Tuple[bool, bool]:
        """
        Dismiss the QUEST_REWARD_POPUP by pressing ESC once.

        Returns:
            Tuple of (popup_closed, quest_daily_verified)
        """
        print("[QuestTask] Pressing ESC to dismiss popup")
        self.adapter.send_key("{ESC}")
        time.sleep(1)

        screenshot = self._capture_screenshot()

        # Verify popup is closed
        popup_detected, _ = self.detector.detect_quest_reward_popup(screenshot)
        popup_closed = not popup_detected

        # Verify QUEST_DAILY is still visible
        quest_daily_detected, _ = self.detector.detect_quest_daily(screenshot)
        quest_daily_verified = quest_daily_detected

        print(f"[QuestTask] Popup closed: {popup_closed}")
        print(f"[QuestTask] QUEST_DAILY verified: {quest_daily_verified}")

        return popup_closed, quest_daily_verified

    def run(self) -> Tuple[QuestResult, Optional[DailyChestTarget]]:
        print("[QuestTask] Starting Quest task (Slice 1.1)")

        screenshot = self._capture_screenshot()
        is_main_city = self._detect_main_city(screenshot)

        if not is_main_city:
            print("[QuestTask] Entry state is not MAIN_CITY")
            return QuestResult.TRANSITION_FAILED, None

        print("[QuestTask] MAIN_CITY verified")

        has_reward, blue_bright = self.detector.detect_mc_quest_reward(screenshot)
        print(f"[QuestTask] Quest reward indicator: {has_reward} (blue_bright={blue_bright:.0f})")

        if not has_reward:
            print("[QuestTask] NO_QUEST_REWARD_AVAILABLE")
            return QuestResult.NO_QUEST_REWARD_AVAILABLE, None

        if not self._open_quest():
            print("[QuestTask] Failed to open Quest screen")
            return QuestResult.QUEST_NOT_OPENED, None

        found, state = self._wait_for_state(QuestGameState.QUEST_DAILY, timeout=5)
        if not found:
            print("[QuestTask] QUEST_DAILY not detected after opening Quest")
            return QuestResult.TRANSITION_FAILED, None

        print("[QuestTask] QUEST_DAILY verified")

        screenshot = self._capture_screenshot()
        chest_target = self.detector.analyze_daily_chests(screenshot)

        print(f"[QuestTask] DAILY_HAS_REWARD: {chest_target.has_reward}")

        if not chest_target.has_reward:
            print("[QuestTask] No Daily reward available")
            return QuestResult.DAILY_NO_REWARD, chest_target

        print(f"[QuestTask] Chest states: {[s.value for s in chest_target.chest_states]}")

        if chest_target.target_index is not None:
            print(
                f"[QuestTask] Target chest: index={chest_target.target_index} "
                f"position=({chest_target.target_x}, {chest_target.target_y})"
            )
            return QuestResult.DAILY_TARGET_FOUND, chest_target
        else:
            print("[QuestTask] All chests appear opened")
            return QuestResult.DAILY_ALL_OPENED, chest_target
