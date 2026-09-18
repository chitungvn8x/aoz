"""
Quest Task - State machine for Quest analysis (Slices 1-3 + Final Exit).

Slice 1.1 scope:
    MAIN_CITY -> inspect Quest button reward indicator ->
    CASE A: reward present -> open Quest -> verify QUEST_DAILY ->
            DAILY_HAS_REWARD -> inspect chest states -> target chest -> STOP
    CASE B: no reward -> NO_QUEST_REWARD_AVAILABLE -> STOP

Slice 2 scope:
    QUEST_DAILY -> click Daily chest -> QUEST_REWARD_POPUP -> ESC -> QUEST_DAILY -> STOP

Slice 3 scope:
    QUEST_DAILY -> detect GROWTH_TAB_ACTION -> click Growth Quest tab ->
    verify QUEST_GROWTH -> detect visible group(s) with gift icon ->
    select one reward group deterministically -> click gift icon to expand ->
    detect green Claim button -> STOP

Do NOT click Claim in Slice 3.
Do NOT implement claim loop.

Slice 4 (Final Exit) scope:
    GROWTH_COMPLETE -> navigate to MAIN_CITY or WORLD_MAP using ESC ->
    either terminal state is acceptable -> STOP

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
from gather_task import GatherFrame

# Emergency infinite-loop safety guard.
# This is NOT a business reward limit.
# Normal Growth completion is determined ONLY by:
#   Claim count == 0 AND gift count == 0
# Current known legitimate workload ceiling:
#   Construction Quest: ~18 claims, Armaments Quest: ~14, Other: ~10
#   Total ~42 claims + group transitions.
# 200 is a conservative technical ceiling well above legitimate workload.
GROWTH_LOOP_MAX = 200

# Technical emergency guard for final exit navigation.
# This is NOT a business-state assumption.
# If neither MAIN_CITY nor WORLD_MAP is detected before the guard is
# exhausted: FAIL CLOSED. Do not send further ESC.
FINAL_EXIT_MAX_STEPS = 8


class QuestResult(Enum):
    """Terminal results for the Quest task (Slices 1-3 + Final Exit)."""
    NO_QUEST_REWARD_AVAILABLE = "NO_QUEST_REWARD_AVAILABLE"
    DAILY_NO_REWARD = "DAILY_NO_REWARD"
    DAILY_TARGET_FOUND = "DAILY_TARGET_FOUND"
    DAILY_ALL_OPENED = "DAILY_ALL_OPENED"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    QUEST_NOT_OPENED = "QUEST_NOT_OPENED"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    SLICE3_GROWTH_CLAIM_DETECTED = "SLICE3_GROWTH_CLAIM_DETECTED"
    GROWTH_COMPLETE = "GROWTH_COMPLETE"
    GROWTH_LOOP_EXCEEDED = "GROWTH_LOOP_EXCEEDED"
    GROWTH_EXPAND_FAILED = "GROWTH_EXPAND_FAILED"
    GROWTH_STATE_LOST = "GROWTH_STATE_LOST"
    SUCCESS_MAIN_CITY = "SUCCESS_MAIN_CITY"
    SUCCESS_WORLD_MAP = "SUCCESS_WORLD_MAP"
    FINAL_EXIT_FAILED = "FINAL_EXIT_FAILED"


class QuestGameState(Enum):
    """Game states detected by the Quest task."""
    MAIN_CITY = "MAIN_CITY"
    QUEST_DAILY = "QUEST_DAILY"
    QUEST_GROWTH = "QUEST_GROWTH"
    UNKNOWN = "UNKNOWN"


@dataclass
class GrowthGiftMatch:
    """Result of a gift icon match."""
    detected: bool
    score: float
    box: Optional[Tuple[int, int, int, int]] = None
    center: Optional[Tuple[int, int]] = None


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
            "growth_tab_action",
            "quest_growth",
            "growth_group_has_reward",
            "growth_claim_action",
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

    def detect_growth_tab_action(self, screenshot: cv2.Mat) -> Tuple[bool, float, Optional[Tuple[int, int, int, int]]]:
        """
        Detect GROWTH_TAB_ACTION - Growth Quest tab when NOT selected.

        The tab appears grayed out when Daily Quest is selected.
        Use this to detect and click to switch to Growth Quest.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if Growth Quest tab detected (not selected)
        - score: Template matching score
        - match_box: (x1, y1, x2, y2) bounding box of the match
        """
        if "growth_tab_action" not in self.frames:
            return False, 1.0, None

        detected, score = self.frames["growth_tab_action"].detect(screenshot)

        if not detected:
            return False, score, None

        # Get match location
        h, w = screenshot.shape[:2]
        ref_box = self.frames["growth_tab_action"].ref_box
        ref_x1 = int(ref_box[0][0] * w)
        ref_y1 = int(ref_box[0][1] * h)
        ref_x2 = int(ref_box[1][0] * w)
        ref_y2 = int(ref_box[1][1] * h)

        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        result = cv2.matchTemplate(ref_region, self.frames["growth_tab_action"].pattern, cv2.TM_SQDIFF_NORMED)
        _, _, min_loc, _ = cv2.minMaxLoc(result)

        match_x = ref_x1 + min_loc[0]
        match_y = ref_y1 + min_loc[1]
        match_w = self.frames["growth_tab_action"].pattern.shape[1]
        match_h = self.frames["growth_tab_action"].pattern.shape[0]

        match_box = (match_x, match_y, match_x + match_w, match_y + match_h)

        return True, score, match_box

    def detect_quest_growth(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """
        Detect QUEST_GROWTH state - Growth Quest tab in SELECTED state.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if Growth Quest tab is selected
        - score: Template matching score
        """
        if "quest_growth" not in self.frames:
            return False, 1.0
        return self.frames["quest_growth"].detect(screenshot)

    def detect_growth_group_has_reward(self, screenshot: cv2.Mat) -> List[GrowthGiftMatch]:
        """
        Detect GROWTH_GROUP_HAS_REWARD - gift icons on Growth Quest group headers.

        The gift icon indicates a group has rewards to process.
        Can detect multiple gift icons if multiple reward groups are visible.

        Search region covers the full Growth group list area (y=60..600),
        not just the first group, so lower/remaining groups are also detected.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - List of GrowthGiftMatch objects, sorted top-to-bottom by center Y
        """
        if "growth_group_has_reward" not in self.frames:
            return []

        matches = []
        h, w = screenshot.shape[:2]
        template = self.frames["growth_group_has_reward"].pattern
        template_h, template_w = template.shape[:2]

        # Expanded search region: full Growth group list column
        # x: 250-400 (gift icon column on right side)
        # y: 60-600 (below tab bar, covers all visible groups)
        # Excludes top notification badge area (y < 50)
        search_x1 = max(0, int(0.625 * w))
        search_y1 = max(0, int(0.09 * h))
        search_x2 = w
        search_y2 = min(h, int(0.92 * h))

        search_region = screenshot[search_y1:search_y2, search_x1:search_x2]

        if search_region.size == 0:
            return []

        try:
            result = cv2.matchTemplate(search_region, template, cv2.TM_SQDIFF_NORMED)

            # Find all matches below threshold
            locations = np.where(result <= self.THRESHOLD)

            # Group nearby matches (non-maximum suppression)
            if len(locations[0]) > 0:
                # Create list of (score, y, x) tuples
                raw_matches = []
                for pt_y, pt_x in zip(*locations):
                    score = result[pt_y, pt_x]
                    raw_matches.append((score, pt_y, pt_x))

                # Sort by score (best first)
                raw_matches.sort(key=lambda x: x[0])

                # Apply simple NMS
                used_locations = []
                for score, pt_y, pt_x in raw_matches:
                    # Check if this location is too close to an existing match
                    is_duplicate = False
                    for used_y, used_x in used_locations:
                        if abs(pt_y - used_y) < template_h // 2 and abs(pt_x - used_x) < template_w // 2:
                            is_duplicate = True
                            break

                    if not is_duplicate:
                        used_locations.append((pt_y, pt_x))

                        # Calculate match box in screenshot coordinates
                        match_x = int(search_x1 + pt_x)
                        match_y = int(search_y1 + pt_y)
                        match_box = (match_x, match_y, int(match_x + template_w), int(match_y + template_h))
                        center = (int(match_x + template_w // 2), int(match_y + template_h // 2))

                        matches.append(GrowthGiftMatch(
                            detected=True,
                            score=score,
                            box=match_box,
                            center=center
                        ))

            # Sort by center Y (top-to-bottom)
            matches.sort(key=lambda m: m.center[1] if m.center else 0)

        except Exception as e:
            print(f"[QuestDetector] Error in detect_growth_group_has_reward: {e}")

        return matches

    def detect_growth_claim_action(self, screenshot: cv2.Mat) -> Tuple[bool, float, List[Tuple[int, int, int, int]]]:
        """
        Detect GROWTH_CLAIM_ACTION - green Claim buttons.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if at least one Claim button found
        - score: Best (lowest) score among all matches
        - match_boxes: List of (x1, y1, x2, y2) bounding boxes
        """
        if "growth_claim_action" not in self.frames:
            return False, 1.0, []

        h, w = screenshot.shape[:2]
        ref_box = self.frames["growth_claim_action"].ref_box
        ref_x1 = int(ref_box[0][0] * w)
        ref_y1 = int(ref_box[0][1] * h)
        ref_x2 = int(ref_box[1][0] * w)
        ref_y2 = int(ref_box[1][1] * h)

        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]

        if ref_region.size == 0:
            return False, 1.0, []

        try:
            result = cv2.matchTemplate(ref_region, self.frames["growth_claim_action"].pattern, cv2.TM_SQDIFF_NORMED)
            template_h, template_w = self.frames["growth_claim_action"].pattern.shape[:2]

            # Find all matches below threshold
            locations = np.where(result <= self.THRESHOLD)

            match_boxes = []
            best_score = 1.0

            if len(locations[0]) > 0:
                # Group nearby matches (simple NMS)
                raw_matches = []
                for pt_y, pt_x in zip(*locations):
                    score = result[pt_y, pt_x]
                    raw_matches.append((score, pt_y, pt_x))

                raw_matches.sort(key=lambda x: x[0])

                used_locations = []
                for score, pt_y, pt_x in raw_matches:
                    is_duplicate = False
                    for used_y, used_x in used_locations:
                        if abs(pt_y - used_y) < template_h // 2 and abs(pt_x - used_x) < template_w // 2:
                            is_duplicate = True
                            break

                    if not is_duplicate:
                        used_locations.append((pt_y, pt_x))
                        match_x = int(ref_x1 + pt_x)
                        match_y = int(ref_y1 + pt_y)
                        match_box = (match_x, match_y, int(match_x + template_w), int(match_y + template_h))
                        match_boxes.append(match_box)
                        if score < best_score:
                            best_score = score

            detected = len(match_boxes) > 0
            return detected, best_score, match_boxes

        except Exception:
            return False, 1.0, []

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

        if not has_reward and blue_bright >= 35:
            time.sleep(0.3)
            screenshot = self._capture_screenshot()
            has_reward, blue_bright = self.detector.detect_mc_quest_reward(screenshot)
            print(f"[QuestTask] MAIN_CITY quest reward indicator (recheck): {has_reward} (blue_bright={blue_bright:.0f})")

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

        # Wait for Quest dialog to open (either QUEST_DAILY or QUEST_GROWTH)
        start_wait = time.time()
        while time.time() - start_wait < 6.0:
            time.sleep(0.5)
            screenshot = self._capture_screenshot()
            quest_daily_detected, score = self.detector.detect_quest_daily(screenshot)
            if quest_daily_detected:
                print(f"[QuestTask] QUEST_DAILY detected (score={score:.4f})")
                return True

            quest_growth_detected, growth_score = self.detector.detect_quest_growth(screenshot)
            if quest_growth_detected:
                print(f"[QuestTask] Opened to remembered tab QUEST_GROWTH (score={growth_score:.4f}). Switching to Daily Quest tab...")
                self.adapter.click(115, 55)
                time.sleep(1.5)
                screenshot = self._capture_screenshot()
                qd, s = self.detector.detect_quest_daily(screenshot)
                if qd:
                    print(f"[QuestTask] Switched to QUEST_DAILY successfully (score={s:.4f})")
                    return True
                else:
                    print(f"[QuestTask] Failed to switch to QUEST_DAILY from remembered tab (score={s:.4f})")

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

    def _run_slice2_daily_reward(self, chest_target: DailyChestTarget) -> Tuple[bool, bool]:
        """
        Slice 2: Click Daily chest, handle reward popup, restore QUEST_DAILY.

        Flow:
        1. Click Daily chest exactly once
        2. Wait for QUEST_REWARD_POPUP
        3. If popup detected: ESC once to dismiss
        4. Verify QUEST_DAILY restored

        Args:
            chest_target: The target chest from Slice 1 analysis

        Returns:
            Tuple of (slice2_success, quest_daily_restored)
        """
        print("[QuestTask] Starting Slice 2: Daily reward handling")

        # Step 1: Click Daily chest exactly once
        if not self._click_daily_chest(chest_target):
            print("[QuestTask] Failed to click Daily chest")
            return False, False

        print("[QuestTask] Daily chest clicked exactly once")

        # Step 2: Wait for QUEST_REWARD_POPUP
        popup_detected, popup_score = self._wait_for_popup(timeout=5.0)

        if popup_detected:
            print(f"[QuestTask] QUEST_REWARD_POPUP detected (score={popup_score:.4f})")

            # Step 3: Dismiss popup with ESC exactly once
            popup_closed, quest_daily_verified = self._dismiss_popup()

            if not popup_closed:
                print("[QuestTask] Popup not closed after ESC")
                return False, False

            if not quest_daily_verified:
                print("[QuestTask] QUEST_DAILY not verified after popup dismissal")
                return False, False

            print("[QuestTask] Slice 2 complete: popup dismissed, QUEST_DAILY restored")
            return True, True
        else:
            print("[QuestTask] No reward popup detected")
            # Even without popup, check if QUEST_DAILY is still visible
            screenshot = self._capture_screenshot()
            quest_daily_detected, _ = self.detector.detect_quest_daily(screenshot)
            if quest_daily_detected:
                print("[QuestTask] QUEST_DAILY still visible, Slice 2 complete")
                return True, True
            else:
                print("[QuestTask] QUEST_DAILY not visible after chest click")
                return False, False

    def _run_slice3_growth_quest(self) -> QuestResult:
        """
        Slice 3: Growth Quest — process the CURRENT auto-expanded group only.

        Business scope (FINAL):
            Opening Growth Quest auto-expands one reward group.
            Production Claims rewards from that CURRENT auto-expanded group.
            When no Claim remains, Growth processing for THIS run is COMPLETE.
            Remaining Growth rewards may be processed on a FUTURE QuestTask run.

        GROWTH_COMPLETE means:
            "The current auto-expanded Growth reward group for this Task run
             has been processed and no Claim remains."
            It does NOT mean all Growth reward groups are exhausted.

        Flow:
            1. Verify QUEST_DAILY
            2. Detect GROWTH_TAB_ACTION
            3. Click Growth tab ONCE
            4. Verify QUEST_GROWTH
            5. Loop: detect Claim → click → fresh screenshot → verify → repeat
            6. When Claim=0 → return GROWTH_COMPLETE

        Production must NOT:
            - detect GROWTH_GROUP_HAS_REWARD
            - click Gift
            - expand another Growth group
            - scan other groups
            - scroll
            - try to exhaust all Growth rewards

        Returns:
            QuestResult terminal state
        """
        print("[QuestTask] Starting Slice 3: Growth Quest processing")

        # Step 1: Verify QUEST_DAILY
        screenshot = self._capture_screenshot()
        quest_daily_detected, score = self.detector.detect_quest_daily(screenshot)
        if not quest_daily_detected:
            print("[QuestTask] Entry state is not QUEST_DAILY")
            return QuestResult.TRANSITION_FAILED
        print(f"[QuestTask] QUEST_DAILY verified (score={score:.4f})")

        # Step 2: Detect GROWTH_TAB_ACTION
        print("[QuestTask] Detecting GROWTH_TAB_ACTION...")
        tab_detected, tab_score, tab_box = self.detector.detect_growth_tab_action(screenshot)
        if not tab_detected or tab_box is None:
            print("[QuestTask] GROWTH_TAB_ACTION not detected")
            return QuestResult.TRANSITION_FAILED

        tab_center = ((tab_box[0] + tab_box[2]) // 2, (tab_box[1] + tab_box[3]) // 2)
        print(f"[QuestTask] GROWTH_TAB_ACTION detected (score={tab_score:.4f}, box={tab_box})")
        print(f"[QuestTask] Tab center: {tab_center}")

        # Step 3: Click Growth Quest tab (ONE click only)
        print("[QuestTask] Clicking Growth Quest tab...")
        self.adapter.click(tab_center[0], tab_center[1])
        time.sleep(2)

        # Step 4: Verify QUEST_GROWTH
        screenshot = self._capture_screenshot()
        growth_detected, growth_score = self.detector.detect_quest_growth(screenshot)
        if not growth_detected:
            print("[QuestTask] QUEST_GROWTH not detected after tab click")
            return QuestResult.TRANSITION_FAILED
        print(f"[QuestTask] QUEST_GROWTH verified (score={growth_score:.4f})")

        # Step 5: Claim loop — process current expanded group only
        claim_click_count = 0
        loop_iterations = 0

        while loop_iterations < GROWTH_LOOP_MAX:
            loop_iterations += 1

            # Fresh detect Claim buttons
            claim_detected, claim_score, claim_boxes = self.detector.detect_growth_claim_action(screenshot)

            if claim_detected and len(claim_boxes) > 0:
                # Select topmost Claim (first in list, already sorted top-to-bottom)
                claim_box = claim_boxes[0]
                claim_center = (int((claim_box[0] + claim_box[2]) // 2), int((claim_box[1] + claim_box[3]) // 2))
                print(f"[QuestTask] Claim detected: {len(claim_boxes)} button(s), clicking topmost at {claim_center}")

                # Click Claim exactly once
                self.adapter.click(claim_center[0], claim_center[1])
                claim_click_count += 1
                time.sleep(1)

                # Fresh screenshot and verify QUEST_GROWTH
                screenshot = self._capture_screenshot()
                growth_still, _ = self.detector.detect_quest_growth(screenshot)
                if not growth_still:
                    print("[QuestTask] QUEST_GROWTH lost after Claim click")
                    return QuestResult.GROWTH_STATE_LOST

                # Continue loop to re-detect Claims (lower ones shift up)
                continue

            # No Claim detected — current group exhausted
            print(f"[QuestTask] Growth processing COMPLETE after {claim_click_count} Claims")
            return QuestResult.GROWTH_COMPLETE

        # Loop guard exceeded (technical emergency — should not happen in normal operation)
        print(f"[QuestTask] Growth loop guard exceeded ({GROWTH_LOOP_MAX} iterations)")
        return QuestResult.GROWTH_LOOP_EXCEEDED

    def _detect_world_map(self, screenshot: cv2.Mat) -> bool:
        """
        Detect WORLD_MAP using existing project patterns (read-only).

        Uses composite detection: radar landmark AND castle landmark must both
        be present to confirm WORLD_MAP. This prevents false-positives.

        Reuses:
        - patterns/Gather/frame_world_map_ready.png (radar landmark)
        - patterns/Gather/frame_world_map_castle.png (castle landmark, bottom-left)
        """
        try:
            radar_frame = GatherFrame("world_map_ready")
            castle_frame = GatherFrame("world_map_castle")

            radar_detected, radar_score = radar_frame.detect(screenshot)
            if not radar_detected:
                return False

            castle_detected, castle_score = castle_frame.detect(screenshot)
            if not castle_detected:
                return False

            print(f"[QuestTask] WORLD_MAP detected (radar={radar_score:.4f}, castle={castle_score:.4f})")
            return True
        except Exception as e:
            print(f"[QuestTask] WORLD_MAP detection failed: {e}")
            return False

    def _run_final_exit(self) -> Tuple[QuestResult, int]:
        """
        Final exit navigation after GROWTH_COMPLETE.

        Navigate from intermediate Quest/UI screens to either MAIN_CITY or
        WORLD_MAP using ESC as the primary action.

        Flow:
            1. Capture fresh screenshot
            2. Detect MAIN_CITY
            3. Detect WORLD_MAP
            4. If either terminal state detected: return SUCCESS immediately
            5. Otherwise: send ESC once
            6. Capture NEW fresh screenshot
            7. Re-detect both terminal states
            8. Repeat until terminal state or technical safety guard

        Returns:
            Tuple of (QuestResult, final_exit_esc_count)
        """
        print("[QuestTask] Starting final exit navigation")
        esc_count = 0

        for exit_step in range(FINAL_EXIT_MAX_STEPS):
            # Capture fresh screenshot
            screenshot = self._capture_screenshot()

            # Detect terminal states
            is_main_city = self._detect_main_city(screenshot)
            is_world_map = self._detect_world_map(screenshot)

            print(f"[QuestTask] Final exit step {exit_step + 1}: MAIN_CITY={is_main_city}, WORLD_MAP={is_world_map}")

            if is_main_city:
                print(f"[QuestTask] Terminal state reached: MAIN_CITY (ESC used: {esc_count})")
                return QuestResult.SUCCESS_MAIN_CITY, esc_count

            if is_world_map:
                print(f"[QuestTask] Terminal state reached: WORLD_MAP (ESC used: {esc_count})")
                return QuestResult.SUCCESS_WORLD_MAP, esc_count

            # Neither terminal state — send ESC once
            print(f"[QuestTask] Sending ESC (step {exit_step + 1}/{FINAL_EXIT_MAX_STEPS})")
            self.adapter.send_key("{ESC}")
            esc_count += 1
            time.sleep(1)

        # Guard exhausted — fail closed
        print(f"[QuestTask] Final exit guard exhausted ({FINAL_EXIT_MAX_STEPS} steps)")
        return QuestResult.FINAL_EXIT_FAILED, esc_count

    def run(self) -> Tuple[QuestResult, Optional[DailyChestTarget]]:
        print("[QuestTask] Starting Quest task (Slices 1-3)")

        screenshot = self._capture_screenshot()
        is_main_city = self._detect_main_city(screenshot)

        if not is_main_city:
            print("[QuestTask] Entry state is not MAIN_CITY")
            return QuestResult.TRANSITION_FAILED, None

        print("[QuestTask] MAIN_CITY verified")

        has_reward, blue_bright = self.detector.detect_mc_quest_reward(screenshot)
        print(f"[QuestTask] Quest reward indicator: {has_reward} (blue_bright={blue_bright:.0f})")

        if not has_reward and blue_bright >= 35:
            time.sleep(0.3)
            screenshot = self._capture_screenshot()
            has_reward, blue_bright = self.detector.detect_mc_quest_reward(screenshot)
            print(f"[QuestTask] Quest reward indicator (recheck): {has_reward} (blue_bright={blue_bright:.0f})")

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

        if chest_target.has_reward and chest_target.target_index is not None:
            print(f"[QuestTask] Chest states: {[s.value for s in chest_target.chest_states]}")
            print(
                f"[QuestTask] Target chest: index={chest_target.target_index} "
                f"position=({chest_target.target_x}, {chest_target.target_y})"
            )
            # Slice 2: Click Daily chest, handle popup, restore QUEST_DAILY
            slice2_success, quest_daily_restored = self._run_slice2_daily_reward(chest_target)

            if not slice2_success:
                print("[QuestTask] Slice 2 failed")
                return QuestResult.TRANSITION_FAILED, chest_target

            if not quest_daily_restored:
                print("[QuestTask] QUEST_DAILY not restored after Slice 2")
                return QuestResult.TRANSITION_FAILED, chest_target

            print("[QuestTask] Slice 2 complete, QUEST_DAILY restored")
        else:
            print("[QuestTask] No Daily chest to claim, proceeding to Growth Quest")

        # Slice 3: Growth Quest processing
        slice3_result = self._run_slice3_growth_quest()

        if slice3_result == QuestResult.GROWTH_COMPLETE:
            print("[QuestTask] Slice 3 complete: Growth processing finished")
        elif slice3_result == QuestResult.SLICE3_GROWTH_CLAIM_DETECTED:
            print("[QuestTask] Slice 3 complete: GROWTH_CLAIM_ACTION detected")
            return QuestResult.SLICE3_GROWTH_CLAIM_DETECTED, chest_target
        else:
            print(f"[QuestTask] Slice 3 failed: {slice3_result.value}")
            return slice3_result, chest_target

        # Final exit: navigate to MAIN_CITY or WORLD_MAP
        final_result, final_esc_count = self._run_final_exit()
        print(f"[QuestTask] Final exit result: {final_result.value}, ESC used: {final_esc_count}")

        return final_result, chest_target
