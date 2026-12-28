"""
Quest Task - Daily Quest -> Growth Quest -> safe Main City exit.

Daily scope:
    MAIN_CITY -> inspect Quest button reward indicator ->
    open Quest -> verify QUEST_DAILY -> claim completed Daily rewards.

Growth scope:
    QUEST_DAILY -> detect GROWTH_TAB_ACTION -> click Growth Quest tab ->
    verify QUEST_GROWTH -> detect visible group(s) with gift icon ->
    expand reward groups and claim available rewards until complete.

Final exit scope:
    GROWTH_COMPLETE -> retract the Quest drawer by clicking the Main City
    island anchor (or outside the dialog) -> MAIN_CITY.  ESC is never used
    for drawer retraction because it can open the Exit Game modal.

Usage:
    task = QuestTask(adapter)
    result = task.run()
"""

import os
import pickle
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple

import cv2
import numpy as np

from gather_task import GatherFrame
from roi_adapter import get_viewport_insets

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
# If MAIN_CITY is not detected before the guard is exhausted: fail closed.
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
            th, tw = self.pattern.shape[:2]
            if ref_region.shape[0] < th or ref_region.shape[1] < tw:
                ref_region = cv2.resize(ref_region, (tw, th))

            result = cv2.matchTemplate(ref_region, self.pattern, cv2.TM_SQDIFF_NORMED)
            min_score = float(result.min())
            if min_score > threshold and ref_region.ndim == 3 and ref_region.shape[2] == 3:
                conv = cv2.cvtColor(ref_region, cv2.COLOR_RGB2BGR)
                result_c = cv2.matchTemplate(conv, self.pattern, cv2.TM_SQDIFF_NORMED)
                min_c = float(result_c.min())
                if min_c < min_score:
                    min_score = min_c
            return min_score <= threshold, min_score
        except Exception:
            return False, 1.0

    def detect_crop(self, crop: cv2.Mat, threshold: float = 0.15) -> Tuple[bool, float]:
        if crop.size == 0:
            return False, 1.0
        th, tw = self.pattern.shape[:2]
        ch, cw = crop.shape[:2]
        if ch < th or cw < tw:
            crop = cv2.resize(crop, (tw, th))
        try:
            result = cv2.matchTemplate(crop, self.pattern, cv2.TM_SQDIFF_NORMED)
            min_score = float(result.min())
            if min_score > threshold and crop.ndim == 3 and crop.shape[2] == 3:
                conv = cv2.cvtColor(crop, cv2.COLOR_RGB2BGR)
                result_c = cv2.matchTemplate(conv, self.pattern, cv2.TM_SQDIFF_NORMED)
                min_c = float(result_c.min())
                if min_c < min_score:
                    min_score = min_c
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

    @staticmethod
    def _tab_rois(screenshot: cv2.Mat):
        """Return Daily/Growth tab crops for LDPlayer and Phone Farm layouts."""
        if screenshot is None or screenshot.size == 0:
            return None, None

        h, w = screenshot.shape[:2]
        if w < 350 or h < 100:
            return None, None

        y1, y2 = (45, 75) if h > 700 else (45, 85)
        return (
            screenshot[y1:min(y2, h), 55:min(195, w)],
            screenshot[y1:min(y2, h), 205:min(345, w)],
        )

    @staticmethod
    def _active_tab(tab1_roi: cv2.Mat, tab2_roi: cv2.Mat, tab: int) -> bool:
        """Distinguish the selected Quest tab from the darker inactive tab."""
        if tab1_roi is None or tab2_roi is None or tab1_roi.size == 0 or tab2_roi.size == 0:
            return False
        mean1 = float(np.mean(cv2.cvtColor(tab1_roi, cv2.COLOR_BGR2GRAY)))
        mean2 = float(np.mean(cv2.cvtColor(tab2_roi, cv2.COLOR_BGR2GRAY)))
        selected, other = (mean1, mean2) if tab == 1 else (mean2, mean1)
        return selected > 80.0 and selected > other + 15.0

    @staticmethod
    def _has_quest_dialog_header(screenshot: cv2.Mat) -> bool:
        """Confirm Quest chrome before applying the tab-brightness fallback."""
        if screenshot is None or screenshot.size == 0:
            return False

        h, w = screenshot.shape[:2]
        if h < 45 or w < 300:
            return False

        header = screenshot[0:45, 100:300]
        if header.size > 0 and float(np.mean(header)) < 60.0:
            return True

        arrow_path = os.path.join("patterns", "Shared", "top_left_back_arrow.png")
        arrow = cv2.imread(arrow_path) if os.path.exists(arrow_path) else None
        if arrow is None:
            return False

        arrow_h, arrow_w = arrow.shape[:2]
        top_left = screenshot[0:min(100, h), 0:min(120, w)]
        if top_left.shape[0] < arrow_h or top_left.shape[1] < arrow_w:
            return False
        try:
            result = cv2.matchTemplate(top_left, arrow, cv2.TM_SQDIFF_NORMED)
            return float(result.min()) <= 0.30
        except cv2.error:
            return False

    def __init__(self):
        self.frames = {}
        self._load_frames()

        # Known Daily chest positions and crop boxes (400x652 screenshot)
        # Derived from source screenshot analysis
        # (x1, y1, x2, y2) crop regions for each chest
        self.daily_chest_crops = [
            (30, 115, 90, 170),    # 30pts
            (80, 115, 135, 170),   # 60pts
            (125, 115, 185, 170),  # 150pts
            (195, 115, 255, 170),  # 210pts
            (250, 115, 315, 170),  # 270pts
            (330, 115, 395, 170),  # 360pts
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

    def get_daily_chest_crops(self, h: int = 652) -> List[Tuple[int, int, int, int]]:
        """Return height-adapted Daily chest crops."""
        if h == 652:
            return self.daily_chest_crops
        if h > 700:
            return [(x1, y1 + 10, x2, y2 + 10) for x1, y1, x2, y2 in self.daily_chest_crops]
        scale_y = h / 652.0
        center_y = int(129 * scale_y)
        return [(x1, max(0, center_y - 38), x2, center_y + 41) for x1, _, x2, _ in self.daily_chest_crops]

    def get_daily_chest_positions(self, h: int = 652) -> List[Tuple[int, int]]:
        """Return height-adapted Daily chest click targets."""
        if h == 652:
            return self.daily_chest_positions
        if h > 700:
            return [(x, y + 10) for x, y in self.daily_chest_positions]
        center_y = int(129 * (h / 652.0))
        return [(x, center_y) for x, _ in self.daily_chest_positions]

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
        if "quest_daily" in self.frames:
            detected, score = self.frames["quest_daily"].detect(screenshot)
            if detected:
                return True, score

        # Bilingual / Layout-based detection: check if daily chest bar is present
        # In Daily Quest screen, chests are at y=95..160
        if "daily_chest_closed_small" in self.frames or "daily_chest_opened_small" in self.frames:
            chest_matches = 0
            best_score = 1.0
            for crop_box in self.get_daily_chest_crops(screenshot.shape[0])[:3]:
                st, score_c, _ = self.detect_daily_chest_state(screenshot, crop_box)
                if st in (DailyChestState.CLOSED, DailyChestState.OPENED) and score_c <= self.THRESHOLD:
                    chest_matches += 1
                    best_score = min(best_score, score_c)
            if chest_matches >= 1:
                return True, best_score

        if self._has_quest_dialog_header(screenshot):
            tab1_roi, tab2_roi = self._tab_rois(screenshot)
            if self._active_tab(tab1_roi, tab2_roi, tab=1):
                return True, 0.05

        return False, 1.0

    def detect_daily_has_reward(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        if "daily_has_reward" in self.frames:
            detected, score = self.frames["daily_has_reward"].detect(screenshot)
            if detected:
                return True, score

        if screenshot is not None and screenshot.size > 0:
            h, w = screenshot.shape[:2]
            # 1. Vietnamese client: Red badge on Daily Quest tab (x: 42%..55%, y: 4%..10%)
            badge_roi = screenshot[int(0.04 * h):int(0.10 * h), int(0.42 * w):int(0.55 * w)]
            if badge_roi.size > 0:
                hsv_b = cv2.cvtColor(badge_roi, cv2.COLOR_BGR2HSV)
                red_badge = ((hsv_b[:, :, 0] < 10) | (hsv_b[:, :, 0] > 170)) & (hsv_b[:, :, 1] > 100) & (hsv_b[:, :, 2] > 100)
                if int(np.sum(red_badge)) >= 25:
                    return True, 0.05

            # 2. Check if the next unopened milestone number is green (y: 185..200)
            num_roi = screenshot[185:200, :]
            if num_roi.size > 0:
                hsv_n = cv2.cvtColor(num_roi, cv2.COLOR_BGR2HSV)
                green_mask = (hsv_n[:, :, 0] >= 35) & (hsv_n[:, :, 0] <= 85) & (hsv_n[:, :, 1] >= 80) & (hsv_n[:, :, 2] >= 100)
                opened_count = 0
                for crop in self.get_daily_chest_crops(h):
                    st, _, _ = self.detect_daily_chest_state(screenshot, crop)
                    if st == DailyChestState.OPENED:
                        opened_count += 1
                    else:
                        break
                milestone_ranges = [(40, 80), (90, 130), (150, 195), (220, 260), (275, 315), (360, 400)]
                if opened_count < len(milestone_ranges):
                    next_x1, next_x2 = milestone_ranges[opened_count]
                    if np.sum(green_mask[:, next_x1:min(next_x2, w)]) >= 20:
                        return True, 0.05

        return False, 1.0

    def detect_mc_quest_reward(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """
        Detect MAIN_CITY quest reward indicator using connected-component analysis.
        Supports both English (left badge) and Vietnamese (bottom-bar badge).
        """
        # 1. English: Tight ROI around left badge location (30, 390) to (50, 410)
        roi = screenshot[390:410, 30:50]
        if roi.size > 0:
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            blue_mask = ((hsv[:, :, 0] > 100) & (hsv[:, :, 0] < 130) &
                         (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 180))
            num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
                blue_mask.astype(np.uint8) * 255)
            if num_labels > 1:
                largest_area = stats[1:, cv2.CC_STAT_AREA].max()
                if largest_area > 50:
                    return True, float(largest_area)

        # 2. Vietnamese / Bottom-bar: Red badge on 'Nhiệm vụ' (x=115..140, y=595..620)
        h, w = screenshot.shape[:2]
        x1, x2 = int(0.28 * w), int(0.35 * w)
        y1, y2 = int(0.91 * h), int(0.96 * h)
        q_roi = screenshot[y1:y2, x1:x2]
        if q_roi.size > 0:
            hsv_q = cv2.cvtColor(q_roi, cv2.COLOR_BGR2HSV)
            mask1 = cv2.inRange(hsv_q, (0, 100, 100), (10, 255, 255))
            mask2 = cv2.inRange(hsv_q, (170, 100, 100), (180, 255, 255))
            red_count = int(np.sum((mask1 > 0) | (mask2 > 0)))
            if red_count >= 15:
                return True, float(red_count)

        return False, 0.0

    def detect_quest_button(self, screenshot: cv2.Mat) -> Tuple[bool, float, Optional[Tuple[int, int, int, int]]]:
        """
        Detect QUEST_BUTTON in bottom navigation bar or left overlay.
        Supports both English and Vietnamese Binh Doan Z.
        """
        if screenshot is None or screenshot.size == 0:
            return False, 1.0, None

        # 1. English template
        if "quest_button" in self.frames:
            detected, score = self.frames["quest_button"].detect(screenshot)
            if detected:
                h, w = screenshot.shape[:2]
                ref_box = self.frames["quest_button"].ref_box
                ref_x1 = int(ref_box[0][0] * w)
                ref_y1 = int(ref_box[0][1] * h)
                ref_x2 = int(ref_box[1][0] * w)
                ref_y2 = int(ref_box[1][1] * h)
                return True, score, (ref_x1, ref_y1, ref_x2, ref_y2)

        # 2. Vietnamese template (template_quest_button_vn.png)
        vn_paths = [
            os.path.join("patterns", "Quest", "template_quest_button_vn.png"),
            os.path.join("patterns", "Quest", "Archive", "template_quest_button_vn.png"),
        ]
        for vn_path in vn_paths:
            if not os.path.exists(vn_path):
                continue
            vn_tmpl = cv2.imread(vn_path)
            if vn_tmpl is not None:
                res = cv2.matchTemplate(screenshot, vn_tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    bx1, by1 = min_loc
                    bx2, by2 = bx1 + vn_tmpl.shape[1], by1 + vn_tmpl.shape[0]
                    return True, float(min_val), (bx1, by1, bx2, by2)

        # 3. Universal bottom bar fallback (x=90..140, y=595..650)
        h, w = screenshot.shape[:2]
        return True, 0.05, (int(0.225 * w), int(0.912 * h), int(0.35 * w), int(0.997 * h))

    def detect_quest_reward_popup(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """
        Detect QUEST_REWARD_POPUP using the approved dual-layer strategy.

        The popup contains the text "Congratulations, you got" which appears
        after claiming a Daily Quest chest reward.

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if QUEST_REWARD_POPUP detected
        - score: Template matching score (lower is better for TM_SQDIFF_NORMED)
        """
        if screenshot is None or screenshot.size == 0:
            return False, 1.0

        # F4 primary: canonical QuestFrame template/ref-box matching.
        if "quest_reward_popup" in self.frames:
            detected, score = self.frames["quest_reward_popup"].detect(screenshot)
            if detected:
                return True, score

        # F4 fallback: Vietnamese "Chúc mừng, Ngài đã nhận được" red ribbon.
        h, w = screenshot.shape[:2]
        roi = screenshot[200:min(350, h), 70:min(330, w)]
        if roi.size > 0:
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            low_red = cv2.inRange(hsv, (0, 150, 100), (10, 255, 255))
            high_red = cv2.inRange(hsv, (170, 150, 100), (180, 255, 255))
            red_pixels = int(np.count_nonzero((low_red > 0) | (high_red > 0)))
            if red_pixels >= 1500:
                return True, 0.05

        return False, 1.0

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
        Supports both English (Growth Quest) and Vietnamese (Nhiệm vụ trưởng thành).

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if Growth Quest tab is selected
        - score: Template matching score
        """
        if screenshot is None:
            return False, 1.0

        # 1. English template
        if "quest_growth" in self.frames:
            detected, score = self.frames["quest_growth"].detect(screenshot)
            if detected:
                return True, score

        # 2. Vietnamese template (text_quest_growth_vn.png)
        vn_txt_path = os.path.join("patterns", "Quest", "text_quest_growth_vn.png")
        if os.path.exists(vn_txt_path):
            vn_txt = cv2.imread(vn_txt_path)
            if vn_txt is not None:
                h, w = screenshot.shape[:2]
                roi = screenshot[int(0.08 * h):int(0.16 * h), int(0.45 * w):int(0.85 * w)]
                if roi.shape[0] >= vn_txt.shape[0] and roi.shape[1] >= vn_txt.shape[1]:
                    roi_gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                    txt_gray = cv2.cvtColor(vn_txt, cv2.COLOR_BGR2GRAY)
                    res = cv2.matchTemplate(roi_gray, txt_gray, cv2.TM_SQDIFF_NORMED)
                    min_v = float(res.min())
                    if min_v <= 0.18:
                        return True, min_v

        # 3. Vietnamese Quest title fallback ("Nhiệm vụ" header)
        vn_title_path = os.path.join("patterns", "Quest", "title_quest_vn.png")
        if os.path.exists(vn_title_path):
            title_pat = cv2.imread(vn_title_path)
            if title_pat is not None:
                roi_title = screenshot[10:50, 150:250]
                if roi_title.shape[0] >= title_pat.shape[0] and roi_title.shape[1] >= title_pat.shape[1]:
                    res_t = cv2.matchTemplate(roi_title, title_pat, cv2.TM_SQDIFF_NORMED)
                    if float(res_t.min()) <= 0.15:
                        return True, float(res_t.min())

        if self._has_quest_dialog_header(screenshot):
            tab1_roi, tab2_roi = self._tab_rois(screenshot)
            if self._active_tab(tab1_roi, tab2_roi, tab=2):
                return True, 0.05

        return False, 1.0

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
        Detect Claim buttons in right column (both Daily and Growth).
        Supports both English ('Claim') and Vietnamese ('Nhận' / 'Nhận thưởng').

        Parameters:
        - screenshot: BGR screenshot (400x652)

        Returns:
        - detected: True if at least one Claim button found
        - score: Best (lowest) score among all matches
        - match_boxes: List of (x1, y1, x2, y2) bounding boxes sorted top-to-bottom
        """
        if screenshot is None:
            return False, 1.0, []

        h, w = screenshot.shape[:2]
        all_boxes = []
        best_score = 1.0

        # Search region: right column of quest list (y in [120..600], x in [int(0.65 * w)..w])
        roi_y1 = 120
        roi_y2 = min(h - 50, 600)
        roi_x1 = int(0.65 * w)
        roi_x2 = w
        roi = screenshot[roi_y1:roi_y2, roi_x1:roi_x2]
        if roi.size == 0:
            return False, 1.0, []

        templates = []
        if "growth_claim_action" in self.frames and self.frames["growth_claim_action"].pattern is not None:
            templates.append(self.frames["growth_claim_action"].pattern)

        for pat_rel in [
            os.path.join("patterns", "Quest", "template_growth_claim_action.png"),
            os.path.join("patterns", "Shared", "btn_nhan_thuong.png"),
            os.path.join("patterns", "Shared", "btn_nhan_thuong_green.png"),
            os.path.join("patterns", "Shared", "btn_daily_claim_green.png"),
            os.path.join("patterns", "Quest", "Archive", "btn_nhan_thuong_growth.png"),
            os.path.join("patterns", "Quest", "Archive", "btn_nhan_thuong_teal.png"),
        ]:
            if os.path.exists(pat_rel):
                t_img = cv2.imread(pat_rel)
                if t_img is not None:
                    templates.append(t_img)

        for tmpl in templates:
            th, tw = tmpl.shape[:2]
            if roi.shape[0] >= th and roi.shape[1] >= tw:
                try:
                    result = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                    locations = np.where(result <= 0.15)
                    for py, px in zip(locations[0], locations[1]):
                        all_boxes.append((roi_x1 + px, roi_y1 + py, roi_x1 + px + tw, roi_y1 + py + th))
                        best_score = min(best_score, float(result[py, px]))
                except Exception:
                    pass

        if not all_boxes:
            return False, 1.0, []

        # Cluster matches (minimum vertical distance 20px) and sort top-to-bottom
        all_boxes.sort(key=lambda b: b[1])
        clustered = []
        last_y = -999
        for b in all_boxes:
            if b[1] - last_y >= 20:
                clustered.append(b)
                last_y = b[1]

        return len(clustered) > 0, best_score, clustered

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
        for crop in self.get_daily_chest_crops(screenshot.shape[0]):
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

        chest_positions = self.get_daily_chest_positions(screenshot.shape[0])
        if target_index is not None and target_index < len(chest_positions):
            target_x, target_y = chest_positions[target_index]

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

    def __init__(
        self,
        adapter,
        config: Optional[QuestConfig] = None,
        enable_daily_quest: bool = True,
        enable_growth_quest: bool = True,
    ):
        self.adapter = adapter
        self.config = config or QuestConfig()
        # F7 Option B: legacy toggles are accepted for compatibility but cannot
        # disable either phase.  Every run is Daily -> Growth -> Exit.
        self.enable_daily_quest = True
        self.enable_growth_quest = True
        self.screenshot_dir = self.config.screenshot_dir or "debug/quest"
        os.makedirs(self.screenshot_dir, exist_ok=True)

        self.detector = QuestDetector()
        self.screenshot_count = 0
        self._top_inset = 0

        self._main_city_frame = GatherFrame("main_city_map_menu")
        try:
            self._main_city_island_frame = GatherFrame(
                "main_city_island", pattern_dir=os.path.join("patterns", "Shared")
            )
        except (FileNotFoundError, ValueError):
            self._main_city_island_frame = None

    def _capture_screenshot(self) -> cv2.Mat:
        screenshot = self.adapter.capture_game_area()
        self.screenshot_count += 1

        if self.screenshot_dir:
            filename = f"quest_{self.screenshot_count:04d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            cv2.imwrite(filepath, screenshot)

        # Quest positions are measured from the top of the game picture. Phones
        # that hide the camera cutout behind a black bar push it all down.
        self._top_inset = get_viewport_insets(screenshot.shape[0])[0]
        return screenshot[self._top_inset:]

    def _click(self, x: int, y: int) -> None:
        self.adapter.click(x, y + self._top_inset)

    def _full_frame(self, screenshot: cv2.Mat) -> cv2.Mat:
        """Put the black bar back for detectors that expect the whole screen."""
        if not self._top_inset:
            return screenshot
        return cv2.copyMakeBorder(screenshot, self._top_inset, 0, 0, 0, cv2.BORDER_CONSTANT)

    def _detect_main_city(self, screenshot: cv2.Mat) -> bool:
        """
        Detect MAIN_CITY using EntryRecovery or shared Gather landmarks.
        """
        try:
            from entry_recovery import EntryRecovery, EntryState
            st, _ = EntryRecovery().detect_state(screenshot)
            if st == EntryState.MAIN_CITY:
                return True
        except Exception:
            pass

        try:
            detected, _ = self._main_city_frame.detect(
                screenshot, threshold=0.15, adapter=self.adapter
            )
            if detected:
                return True
        except Exception:
            pass

        try:
            for name, pattern_dir in [
                ("main_city_island", os.path.join("patterns", "Shared")),
                ("main_city_map_menu", "patterns/Gather"),
            ]:
                try:
                    gf = GatherFrame(name, pattern_dir=pattern_dir)
                    det, _ = gf.detect(
                        screenshot, threshold=0.15, adapter=self.adapter
                    )
                    if det:
                        return True
                except Exception:
                    pass
        except Exception:
            pass

        return False

    def _where_am_i(self, screenshot: cv2.Mat) -> Tuple[bool, bool]:
        """(in main city, on world map). On new accounts a guide ring sweeps over the
        landmark icon now and then, so one failed look is not enough to give up."""
        for attempt in range(3):
            if attempt:
                time.sleep(0.7)
                screenshot = self._capture_screenshot()
            is_city = self._detect_main_city(self._full_frame(screenshot))
            is_map = self._detect_world_map(self._full_frame(screenshot))
            if is_city or is_map:
                return is_city, is_map
        return False, False

    def _open_quest(self) -> bool:
        screenshot = self._capture_screenshot()

        # F7: an already-open Growth tab must still return to Daily first.
        qd_already, _ = self.detector.detect_quest_daily(screenshot)
        qg_already, _ = self.detector.detect_quest_growth(screenshot)
        if qd_already or qg_already:
            # The tab check goes by brightness: glittering water over a dark top bar passed for Growth (28/12).
            full = self._full_frame(screenshot)
            if self._detect_main_city(full) or self._detect_world_map(full):
                print("[QuestTask] City or map is showing; the quest dialog is not open")
                qd_already = qg_already = False
        if qd_already:
            print("[QuestTask] Quest dialog is already open on Daily Quest")
            return True
        if qg_already:
            tab1_center = (125, 60) if screenshot.shape[0] > 700 else (130, 65)
            print("[QuestTask] Quest dialog is on Growth; switching to Daily first")
            self._click(*tab1_center)
            time.sleep(1.5)
            daily_screen = self._capture_screenshot()
            daily_detected, _ = self.detector.detect_quest_daily(daily_screen)
            return daily_detected

        is_city, is_map = self._where_am_i(screenshot)

        if not (is_city or is_map):
            print("[QuestTask] Not in MAIN_CITY or WORLD_MAP, cannot open Quest")
            return False

        has_reward, blue_bright = self.detector.detect_mc_quest_reward(screenshot)
        print(f"[QuestTask] Quest reward indicator: {has_reward} (badge_metric={blue_bright:.0f})")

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
        self._click(click_x, click_y)

        # Wait for Quest dialog to open (either QUEST_DAILY or QUEST_GROWTH)
        start_wait = time.time()
        while time.time() - start_wait < 8.0:
            time.sleep(0.5)
            screenshot = self._capture_screenshot()
            quest_daily_detected, score = self.detector.detect_quest_daily(screenshot)
            if quest_daily_detected:
                print(f"[QuestTask] QUEST_DAILY detected (score={score:.4f})")
                return True

            quest_growth_detected, growth_score = self.detector.detect_quest_growth(screenshot)
            if quest_growth_detected:
                print(f"[QuestTask] Opened to remembered tab QUEST_GROWTH (score={growth_score:.4f}).")
                # Try to switch to Daily Quest tab
                print("[QuestTask] Switching to Daily Quest tab...")
                tab1_center = (125, 60) if screenshot.shape[0] > 700 else (130, 65)
                self._click(*tab1_center)
                time.sleep(1.5)
                screenshot = self._capture_screenshot()
                qd, s = self.detector.detect_quest_daily(screenshot)
                if qd:
                    print(f"[QuestTask] Switched to QUEST_DAILY successfully (score={s:.4f})")
                    return True
                else:
                    print(f"[QuestTask] Daily Quest not detected after mandatory tab switch (score={s:.4f})")
                    return False

        print("[QuestTask] Timeout waiting for Quest dialog to open")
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
        self._click(click_x, click_y)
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

    def _handle_any_modal_or_congrats(self, screenshot: cv2.Mat) -> bool:
        """Dismiss congrats / reward popup if it appeared after a claim."""
        try:
            p_det, _ = self.detector.detect_quest_reward_popup(screenshot)
            if p_det:
                print("[QuestTask] Reward popup detected after claim, dismissing with ESC...")
                self.adapter.send_key("{ESC}")
                time.sleep(0.8)
                return True
            from entry_recovery import EntryRecovery
            er = EntryRecovery(self.adapter)
            if er.handle_login_reward_or_modal(self._full_frame(screenshot)):
                time.sleep(0.8)
                return True
        except Exception:
            pass
        return False

    def _claim_all_daily_missions(self) -> int:
        """
        Claim all visible completed daily missions in QUEST_DAILY.
        Returns total number of daily missions claimed.
        """
        print("[QuestTask] Checking and claiming completed Daily Missions...")
        claimed_count = 0
        swipe_count = 0
        max_swipes = 2

        while True:
            screenshot = self._capture_screenshot()
            # Only search below chests: y >= 165
            claim_detected, score, claim_boxes = self.detector.detect_growth_claim_action(screenshot)
            # Filter boxes below chest bar
            mission_boxes = [b for b in claim_boxes if b[1] > 165]

            if mission_boxes:
                b = mission_boxes[0]
                cx = (b[0] + b[2]) // 2
                cy = (b[1] + b[3]) // 2
                print(f"[QuestTask] Daily Mission Claim detected at ({cx}, {cy}), clicking...")
                self._click(cx, cy)
                claimed_count += 1
                time.sleep(1.0)

                # Check if a reward popup / modal opened and close it
                sc = self._capture_screenshot()
                self._handle_any_modal_or_congrats(sc)
                continue

            # If no visible claim buttons, try scrolling down once or twice
            if swipe_count < max_swipes and hasattr(self.adapter, "swipe"):
                print(f"[QuestTask] Scrolling Daily Quest list (scroll {swipe_count + 1}/{max_swipes})...")
                self.adapter.swipe(200, 480, 200, 260, duration_ms=500)
                swipe_count += 1
                time.sleep(1.0)
                sc_after = self._capture_screenshot()
                cd, _, cb = self.detector.detect_growth_claim_action(sc_after)
                if any(b[1] > 165 for b in cb):
                    continue

            break

        # If we scrolled, scroll back to top so chests are fully visible
        if swipe_count > 0 and hasattr(self.adapter, "swipe"):
            print("[QuestTask] Scrolling back to top of Daily Quest for chest processing...")
            self.adapter.swipe(200, 260, 200, 480, duration_ms=500)
            time.sleep(1.0)

        print(f"[QuestTask] Finished Daily Missions claiming: {claimed_count} claimed")
        return claimed_count

    def _claim_all_daily_chests(self) -> int:
        """
        Check and claim all available Daily milestone chests (30, 60, 90, 120, 150 pts...).
        Returns number of chests claimed.
        """
        print("[QuestTask] Checking Daily milestone chests...")
        claimed_chests = 0

        screenshot = self._capture_screenshot()
        chest_positions = self.detector.get_daily_chest_positions(screenshot.shape[0])
        chest_crops = self.detector.get_daily_chest_crops(screenshot.shape[0])
        # Tap each chest in sequence from left to right
        for idx, (cx, cy) in enumerate(chest_positions):
            # Check chest state via detector if possible
            if idx < len(chest_crops):
                crop = chest_crops[idx]
                st, cs, os_score = self.detector.detect_daily_chest_state(screenshot, crop)
                if st == DailyChestState.OPENED:
                    print(f"[QuestTask] Chest #{idx + 1} at ({cx}, {cy}) already OPENED (score={os_score:.4f}), skipping")
                    continue

            print(f"[QuestTask] Tapping Daily Chest #{idx + 1} at ({cx}, {cy})...")
            self._click(cx, cy)
            time.sleep(1.2)

            sc_after = self._capture_screenshot()
            # Check if popup appeared
            popup_detected, popup_score = self.detector.detect_quest_reward_popup(sc_after)
            if popup_detected:
                print(f"[QuestTask] Daily Chest #{idx + 1} claimed! (popup score={popup_score:.4f}). Dismissing with ESC...")
                self.adapter.send_key("{ESC}")
                claimed_chests += 1
                time.sleep(1.2)
                screenshot = self._capture_screenshot()
            else:
                # Also check congrats / reward popup via EntryRecovery
                try:
                    from entry_recovery import EntryRecovery
                    er = EntryRecovery(self.adapter)
                    if er.handle_login_reward_or_modal(self._full_frame(sc_after)):
                        print(f"[QuestTask] Daily Chest #{idx + 1} modal dismissed.")
                        claimed_chests += 1
                        time.sleep(1.0)
                        screenshot = self._capture_screenshot()
                        continue
                except Exception:
                    pass
                print(f"[QuestTask] Chest #{idx + 1} not ready or no popup")
                screenshot = sc_after

        print(f"[QuestTask] Finished Daily Chests: {claimed_chests} claimed")
        return claimed_chests

    def _run_slice3_growth_quest(self) -> QuestResult:
        """
        Slice 3: Growth Quest — process all available reward groups and claims.
        """
        print("[QuestTask] Starting Slice 3: Growth Quest processing")

        # Step 1: Verify current state (QUEST_DAILY or QUEST_GROWTH)
        screenshot = self._capture_screenshot()
        growth_detected, growth_score = self.detector.detect_quest_growth(screenshot)
        if growth_detected:
            print(f"[QuestTask] Already in QUEST_GROWTH (score={growth_score:.4f}), skipping tab switch")
        else:
            quest_daily_detected, score = self.detector.detect_quest_daily(screenshot)
            if not quest_daily_detected:
                print("[QuestTask] Entry state is neither QUEST_DAILY nor QUEST_GROWTH")
                return QuestResult.TRANSITION_FAILED
            print(f"[QuestTask] QUEST_DAILY verified (score={score:.4f})")

            # Step 2: Detect GROWTH_TAB_ACTION or use Tab 2 coordinate
            print("[QuestTask] Detecting GROWTH_TAB_ACTION...")
            tab_detected, tab_score, tab_box = self.detector.detect_growth_tab_action(screenshot)
            if tab_detected and tab_box is not None:
                tab_center = ((tab_box[0] + tab_box[2]) // 2, (tab_box[1] + tab_box[3]) // 2)
                print(f"[QuestTask] GROWTH_TAB_ACTION detected (score={tab_score:.4f}, box={tab_box})")
            else:
                tab_center = (275, 75) if screenshot.shape[0] > 700 else (270, 65)
                print(f"[QuestTask] Using Tab 2 fallback coordinate: {tab_center}")

            # Step 3: Click Growth Quest tab
            print("[QuestTask] Clicking Growth Quest tab...")
            self._click(tab_center[0], tab_center[1])
            time.sleep(2)

            # Step 4: Verify QUEST_GROWTH
            screenshot = self._capture_screenshot()
            growth_detected, growth_score = self.detector.detect_quest_growth(screenshot)
            if not growth_detected:
                print("[QuestTask] QUEST_GROWTH not detected after tab click")
                return QuestResult.TRANSITION_FAILED
            print(f"[QuestTask] QUEST_GROWTH verified (score={growth_score:.4f})")

        # Step 5: Multi-group, multi-item Claim Loop
        # Flow:
        # A. Click topmost Claim button repeatedly until no more Claim buttons are visible.
        #    (No congrats modal/ESC in Growth Quest — items claim directly in-place).
        # B. When current group is exhausted of Claim buttons, locate next collapsed group with gift icon.
        #    Click the gift box to expand it.
        # C. Repeat Step A for the newly expanded group.
        # D. Fully complete when neither Claim buttons nor gift reward groups exist.
        claim_click_count = 0
        loop_iterations = 0

        while loop_iterations < GROWTH_LOOP_MAX:
            loop_iterations += 1

            # 1. Detect Claim buttons in current view
            claim_detected, claim_score, claim_boxes = self.detector.detect_growth_claim_action(screenshot)

            if claim_detected and len(claim_boxes) > 0:
                claim_box = claim_boxes[0]
                claim_center = (int((claim_box[0] + claim_box[2]) // 2), int((claim_box[1] + claim_box[3]) // 2))
                print(f"[QuestTask] Growth Claim #{claim_click_count + 1} detected at {claim_center} (score={claim_score:.4f}, total visible={len(claim_boxes)}). Clicking...")

                self._click(claim_center[0], claim_center[1])
                claim_click_count += 1
                # Short pause for reward claim animation/update (Growth quest has no modal, no ESC)
                time.sleep(0.7)

                screenshot = self._capture_screenshot()
                continue

            # 2. No more Claim buttons in current group: check for collapsed groups with gift rewards
            groups = self.detector.detect_growth_group_has_reward(screenshot)
            if groups:
                group_to_expand = groups[0]
                print(f"[QuestTask] Current group exhausted. Found {len(groups)} collapsed group(s) with reward! Expanding group at {group_to_expand.center} (score={group_to_expand.score:.4f})...")
                self._click(group_to_expand.center[0], group_to_expand.center[1])
                time.sleep(1.0)
                screenshot = self._capture_screenshot()
                continue

            # 3. Neither Claim buttons nor reward groups exist: fully exhausted
            print(f"[QuestTask] Growth processing COMPLETE after {claim_click_count} total Claims")
            return QuestResult.GROWTH_COMPLETE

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
            from entry_recovery import EntryRecovery, EntryState
            st, _ = EntryRecovery().detect_state(screenshot)
            if st == EntryState.WORLD_MAP_READY:
                return True
        except Exception:
            pass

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

    @staticmethod
    def _top_left_back_arrow_center(screenshot: cv2.Mat) -> Optional[Tuple[int, int]]:
        """Return the detected Quest back-arrow center in screenshot coordinates."""
        if screenshot is None or screenshot.size == 0:
            return None

        arrow_path = os.path.join("patterns", "Shared", "top_left_back_arrow.png")
        arrow = cv2.imread(arrow_path) if os.path.exists(arrow_path) else None
        if arrow is None:
            return None

        h, w = screenshot.shape[:2]
        arrow_h, arrow_w = arrow.shape[:2]
        top_left = screenshot[0:min(100, h), 0:min(120, w)]
        if top_left.shape[0] < arrow_h or top_left.shape[1] < arrow_w:
            return None

        try:
            result = cv2.matchTemplate(top_left, arrow, cv2.TM_SQDIFF_NORMED)
            min_score, _, min_location, _ = cv2.minMaxLoc(result)
        except cv2.error:
            return None

        if min_score > 0.30:
            return None
        return (
            int(min_location[0] + arrow_w / 2),
            int(min_location[1] + arrow_h / 2),
        )

    def _run_final_exit(self) -> Tuple[QuestResult, int]:
        """
        Close Quest through its top-left Back arrow.

        ESC is forbidden here because it opens the Exit Game modal when the
        dialog has already returned the game to Main City.
        """
        print("[QuestTask] Starting safe final Quest exit")
        action_count = 0

        for exit_step in range(FINAL_EXIT_MAX_STEPS):
            # Capture fresh screenshot
            screenshot = self._capture_screenshot()

            # Detect terminal states
            is_main_city = self._detect_main_city(self._full_frame(screenshot))
            is_world_map = self._detect_world_map(self._full_frame(screenshot))

            print(f"[QuestTask] Final exit step {exit_step + 1}: MAIN_CITY={is_main_city}, WORLD_MAP={is_world_map}")

            if is_main_city:
                print(f"[QuestTask] Terminal state reached: MAIN_CITY (actions used: {action_count})")
                return QuestResult.SUCCESS_MAIN_CITY, action_count

            if is_world_map:
                print(f"[QuestTask] Terminal state reached: WORLD_MAP (actions used: {action_count})")
                return QuestResult.SUCCESS_WORLD_MAP, action_count

            exit_target = self._top_left_back_arrow_center(screenshot) or (27, 23)
            self._click(*exit_target)

            action_count += 1
            print(f"[QuestTask] Clicked top-left Back arrow target {exit_target}")
            time.sleep(1.5)

        # Guard exhausted — fail closed
        print(f"[QuestTask] Final exit guard exhausted ({FINAL_EXIT_MAX_STEPS} steps)")
        return QuestResult.FINAL_EXIT_FAILED, action_count

    def run(self) -> Tuple[QuestResult, Optional[DailyChestTarget]]:
        print("[QuestTask] Starting Quest task (Slices 1-3)")

        screenshot = self._capture_screenshot()
        is_main_city, is_world_map = self._where_am_i(screenshot)

        if not (is_main_city or is_world_map):
            print("[QuestTask] Entry state is neither MAIN_CITY nor WORLD_MAP")
            return QuestResult.TRANSITION_FAILED, None

        if is_main_city:
            print("[QuestTask] MAIN_CITY verified")
        else:
            print("[QuestTask] WORLD_MAP verified")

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

        # Check if opened to QUEST_DAILY or QUEST_GROWTH
        screenshot = self._capture_screenshot()
        quest_daily_detected, daily_score = self.detector.detect_quest_daily(screenshot)

        if not quest_daily_detected:
            print("[QuestTask] Mandatory QUEST_DAILY phase was not detected after opening Quest")
            return QuestResult.TRANSITION_FAILED, None

        chest_target = None
        if quest_daily_detected:
            print(f"[QuestTask] QUEST_DAILY verified (score={daily_score:.4f})")
            chest_target = self.detector.analyze_daily_chests(screenshot)
            print(f"[QuestTask] DAILY_HAS_REWARD: {chest_target.has_reward}")

            if chest_target.has_reward and chest_target.target_index is not None:
                while chest_target.has_reward and chest_target.target_index is not None:
                    print(f"[QuestTask] Chest states: {[s.value for s in chest_target.chest_states]}")
                    print(
                        f"[QuestTask] Target chest: index={chest_target.target_index} "
                        f"position=({chest_target.target_x}, {chest_target.target_y})"
                    )
                    prev_idx = chest_target.target_index
                    slice2_success, quest_daily_restored = self._run_slice2_daily_reward(chest_target)

                    if not slice2_success:
                        print("[QuestTask] Slice 2 failed")
                        return QuestResult.TRANSITION_FAILED, chest_target

                    if not quest_daily_restored:
                        print("[QuestTask] QUEST_DAILY not restored after Slice 2")
                        return QuestResult.TRANSITION_FAILED, chest_target

                    print(f"[QuestTask] Slice 2 complete (Chest #{prev_idx + 1}), QUEST_DAILY restored")
                    sc_after = self._capture_screenshot()
                    next_target = self.detector.analyze_daily_chests(sc_after)
                    if (
                        next_target.has_reward
                        and next_target.target_index is not None
                        and next_target.target_index > prev_idx
                    ):
                        chest_target = next_target
                    else:
                        break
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
        print(f"[QuestTask] Final exit result: {final_result.value}, steps used: {final_esc_count}")

        return final_result, chest_target
