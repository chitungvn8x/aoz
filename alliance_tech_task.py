"""
alliance_tech_task.py - Alliance Technology Donation Automation Task for AOZ.

Automates the routine donation of alliance technology:
1. Verify / stabilize at MAIN_CITY.
2. Open left drawer panel via frame_quick_menu_arrow.
3. Check slot_alliance_donation:
   - If badge_donation_zero_chances detected (or chances == 0), close panel via
     frame_main_city_island and terminate cleanly with NO_CHANCES_REMAINING.
4. If chances > 0, click slot_alliance_donation to open Alliance Tech screen (header_alliance_tech).
5. Tech selection:
   - Check icon_tech_recommended_star -> if found, click star icon.
   - Fallback anchor: If no star found, locate top_item_donation_tech and click its bounding box center.
6. In donation detail modal (header_tech_donation_detail):
   - Click btn_alliance_donate_blue up to 4 times or until popup appears.
   - If popup btn_quick_donate_confirm_green ("Hoàn thành nhanh 12 lần") appears -> click green button to confirm.
   - If popup popup_tech_cooldown_reset appears -> send ESC to dismiss strictly without spending gold.
7. Exit recovery:
   - Send ESC to close donation modal.
   - Send ESC to close tech screen.
   - Click frame_main_city_island to close panel.
   - Verify screen returns to clean MAIN_CITY.
   - Return SUCCESS.

Adheres to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed AllianceTechConfig dataclass
  - Standard AllianceTechState and AllianceTechResult enums
  - Public contract methods: __init__, run, cancel, status, is_running
  - Fail-closed error handling and safety rules (SR-AT-001 through SR-AT-005)
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
import pickle
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

try:
    from entry_recovery import EntryRecovery, EntryState
except ImportError:
    # Graceful fallback when executed in an isolated environment
    class EntryState(Enum):
        WORLD_MAP_READY = "WORLD_MAP_READY"
        MAIN_CITY = "MAIN_CITY"
        UNKNOWN = "UNKNOWN"

    class EntryRecovery:  # type: ignore
        def __init__(self, adapter=None, pattern_dir="patterns", sleep_fn=time.sleep):
            self.adapter = adapter
            self.pattern_dir = pattern_dir
            self.sleep_fn = sleep_fn

        def detect_state(self, screenshot: Optional[np.ndarray]) -> Tuple[EntryState, float]:
            return EntryState.MAIN_CITY, 0.0

        def ensure_entry_state(self, target_state=EntryState.MAIN_CITY, max_attempts=6, allow_esc=False):
            return True, target_state

        def capture_screenshot(self) -> Optional[np.ndarray]:
            if self.adapter and hasattr(self.adapter, "capture_game_area"):
                return self.adapter.capture_game_area()
            return None

        def press_esc(self) -> None:
            if self.adapter and hasattr(self.adapter, "press_key"):
                self.adapter.press_key("esc")

        def click(self, x: int, y: int) -> None:
            if self.adapter and hasattr(self.adapter, "click"):
                self.adapter.click(x, y)


try:
    from roi_adapter import adapt_box_pixel, adapt_box_center, get_anchor_for_frame, AnchorType
except ImportError:
    class AnchorType(Enum):  # type: ignore
        TOP = "TOP"
        BOTTOM = "BOTTOM"
        CENTER = "CENTER"

    def adapt_box_pixel(box, sw, sh, anchor=None):  # type: ignore
        return (int(box[0][0] * sw), int(box[0][1] * sh)), (int(box[1][0] * sw), int(box[1][1] * sh))

    def adapt_box_center(box, sw, sh, anchor=None):  # type: ignore
        return int((box[0][0] + box[1][0]) / 2 * sw), int((box[0][1] + box[1][1]) / 2 * sh)

    def get_anchor_for_frame(name, box=None):  # type: ignore
        return AnchorType.CENTER


class AllianceTechState(Enum):
    """Execution states for the Alliance Technology Donation task."""
    ENTRY = "ENTRY"
    MAIN_CITY = "MAIN_CITY"
    QUICK_MENU_OPEN = "QUICK_MENU_OPEN"
    ALLIANCE_TECH_SCREEN = "ALLIANCE_TECH_SCREEN"
    DONATION_DETAIL_MODAL = "DONATION_DETAIL_MODAL"
    QUICK_DONATE_POPUP_SHOWN = "QUICK_DONATE_POPUP_SHOWN"
    COOLDOWN_POPUP_SHOWN = "COOLDOWN_POPUP_SHOWN"
    EXIT_RECOVERY = "EXIT_RECOVERY"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class AllianceTechResult(Enum):
    """Terminal outcomes for the Alliance Technology Donation task."""
    SUCCESS = "SUCCESS"
    NO_CHANCES_REMAINING = "NO_CHANCES_REMAINING"
    SKIPPED_NO_DONATION = "SKIPPED_NO_DONATION"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    ZERO_CHANCES_SKIPPED = "NO_CHANCES_REMAINING"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    PANEL_OPEN_FAILED = "PANEL_OPEN_FAILED"
    DONATION_SLOT_NOT_FOUND = "DONATION_SLOT_NOT_FOUND"
    TECH_SCREEN_LOAD_FAILED = "TECH_SCREEN_LOAD_FAILED"
    DONATION_TARGET_NOT_FOUND = "DONATION_TARGET_NOT_FOUND"
    DETAIL_MODAL_LOAD_FAILED = "DETAIL_MODAL_LOAD_FAILED"
    EXIT_RECOVERY_FAILED = "EXIT_RECOVERY_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class AllianceTechEventType(Enum):
    """Typed application-observable event names (application-contract events facet)."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class AllianceTechErrorCode(Enum):
    """Standard ERR-* error taxonomy (application-contract error facet)."""
    ERR_ENTRY_STATE_INVALID = "ERR-ENTRY_STATE_INVALID"
    ERR_PANEL_OPEN_FAILED = "ERR-PANEL_OPEN_FAILED"
    ERR_DONATION_SLOT = "ERR-DONATION_SLOT"
    ERR_TECH_SCREEN = "ERR-TECH_SCREEN"
    ERR_TARGET_NOT_FOUND = "ERR-TARGET_NOT_FOUND"
    ERR_DETAIL_MODAL = "ERR-DETAIL_MODAL"
    ERR_EXIT_FAILED = "ERR-EXIT_FAILED"
    ERR_CANCELLED = "ERR-CANCELLED"
    ERR_TECHNICAL = "ERR-TECHNICAL"


# Terminal AllianceTechResult -> (error_code, recoverable, recovery_action)
_RESULT_ERROR_INFO: Dict[AllianceTechResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    AllianceTechResult.SUCCESS: (None, None, None),
    AllianceTechResult.NO_CHANCES_REMAINING: (None, None, None),
    AllianceTechResult.ENTRY_STATE_INVALID: (
        AllianceTechErrorCode.ERR_ENTRY_STATE_INVALID.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    AllianceTechResult.PANEL_OPEN_FAILED: (
        AllianceTechErrorCode.ERR_PANEL_OPEN_FAILED.value,
        True,
        "REOPEN_PANEL",
    ),
    AllianceTechResult.DONATION_SLOT_NOT_FOUND: (
        AllianceTechErrorCode.ERR_DONATION_SLOT.value,
        True,
        "REOPEN_PANEL",
    ),
    AllianceTechResult.TECH_SCREEN_LOAD_FAILED: (
        AllianceTechErrorCode.ERR_TECH_SCREEN.value,
        True,
        "ESC_AND_RETRY",
    ),
    AllianceTechResult.DONATION_TARGET_NOT_FOUND: (
        AllianceTechErrorCode.ERR_TARGET_NOT_FOUND.value,
        True,
        "ESC_AND_RETRY",
    ),
    AllianceTechResult.DETAIL_MODAL_LOAD_FAILED: (
        AllianceTechErrorCode.ERR_DETAIL_MODAL.value,
        True,
        "ESC_AND_RETRY",
    ),
    AllianceTechResult.EXIT_RECOVERY_FAILED: (
        AllianceTechErrorCode.ERR_EXIT_FAILED.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    AllianceTechResult.CANCELLED: (
        AllianceTechErrorCode.ERR_CANCELLED.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    AllianceTechResult.TECHNICAL_FAILURE: (
        AllianceTechErrorCode.ERR_TECHNICAL.value,
        False,
        "INSPECT_LOGS",
    ),
}

DEFAULT_THRESHOLDS: Dict[str, float] = {
    "slot_alliance_donation": 0.80,
    "badge_donation_zero_chances": 0.82,
    "header_alliance_tech": 0.70,
    "icon_tech_recommended_star": 0.70,
    "top_item_donation_tech": 0.78,
    "header_tech_donation_detail": 0.80,
    "btn_alliance_donate_blue": 0.55,
    "btn_quick_donate_confirm_green": 0.55,
    "popup_tech_cooldown_reset": 0.80,
    "frame_quick_menu_arrow": 0.75,
    "frame_main_city_island": 0.60,
}


@dataclass
class AllianceTechConfig:
    """Strongly-typed configuration for Alliance Technology Donation."""
    max_individual_donations: int = 4
    accept_quick_donate: bool = True
    timeout_s: float = 45.0
    pattern_dir: str = "patterns"
    match_threshold: float = 0.80


@dataclass
class AllianceTechTaskResult:
    """Structured execution result (application-contract result facet)."""
    success: bool
    result_type: str
    payload: Dict[str, Any]
    summary: str
    error_code: Optional[str] = None
    recoverable: Optional[bool] = None
    recovery_action: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "result_type": self.result_type,
            "payload": dict(self.payload),
            "summary": self.summary,
            "error_code": self.error_code,
            "recoverable": self.recoverable,
            "recovery_action": self.recovery_action,
        }


class AllianceTechTemplate:
    """Template wrapper managing pattern image, pickle bounding box and matching."""

    def __init__(
        self,
        name: str,
        image: Optional[np.ndarray] = None,
        ref_box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None,
        click_box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None,
        default_threshold: float = 0.80,
    ):
        self.name = name
        self.image = image
        self.ref_box = ref_box
        self.click_box = click_box
        self.default_threshold = default_threshold

    @classmethod
    def load(cls, name: str, pattern_dir: str = "patterns") -> "AllianceTechTemplate":
        """Search and load pattern PNG and pickle from standard candidate paths."""
        threshold = DEFAULT_THRESHOLDS.get(name, 0.80)
        candidates = [
            os.path.join(pattern_dir, "AllianceTech", name),
            os.path.join(pattern_dir, "Shared", name),
            os.path.join(pattern_dir, "Gather", name),
            os.path.join(pattern_dir, "Army", name),
            os.path.join(pattern_dir, name),
            os.path.join("d:/Automation AI Tool/AOZ_ALLIANCE_TECH/patterns/AllianceTech", name),
            os.path.join("d:/Automation AI Tool/AOZ_ALLIANCE_TECH/patterns/Shared", name),
            os.path.join("d:/Automation AI Tool/AOZ/patterns/AllianceTech", name),
            os.path.join("d:/Automation AI Tool/AOZ/patterns/Shared", name),
            os.path.join("d:/Automation AI Tool/AOZ/patterns/Gather", name),
        ]

        img: Optional[np.ndarray] = None
        ref_box = None
        click_box = None

        for base in candidates:
            png_path = f"{base}.png"
            if os.path.isfile(png_path):
                img = cv2.imread(png_path)
                break

        for base in candidates:
            pkl_path = f"{base}.pickle"
            if os.path.isfile(pkl_path):
                try:
                    with open(pkl_path, "rb") as f:
                        data = pickle.load(f)
                    if isinstance(data, dict):
                        ref_box = data.get("ref_box")
                        click_box = data.get("click")
                        if ref_box is None and "rectangles" in data:
                            rects = data["rectangles"]
                            ref_box = rects.get("ref") or next(iter(rects.values()), None)
                except Exception:
                    pass
                break

        return cls(name=name, image=img, ref_box=ref_box, click_box=click_box, default_threshold=threshold)

    def detect(
        self,
        screenshot: Optional[np.ndarray],
        threshold: Optional[float] = None,
        search_roi: bool = True,
    ) -> Tuple[bool, float, Optional[Tuple[int, int]], Optional[Tuple[int, int, int, int]]]:
        """
        Detect template in screenshot.

        Returns:
            (matched, score, (cx, cy), (x1, y1, x2, y2))
        """
        if screenshot is None or self.image is None:
            return False, 0.0, None, None

        th = threshold if threshold is not None else self.default_threshold
        sh, sw = screenshot.shape[:2]
        ih, iw = self.image.shape[:2]

        if ih > sh or iw > sw:
            return False, 0.0, None, None

        def _match_region(region):
            res = cv2.matchTemplate(region, self.image, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            best_s = float(max_val)
            best_l = max_loc
            if region.ndim == 3 and region.shape[2] == 3 and best_s < th:
                conv = cv2.cvtColor(region, cv2.COLOR_RGB2BGR)
                res_c = cv2.matchTemplate(conv, self.image, cv2.TM_CCOEFF_NORMED)
                _, max_c, _, max_lc = cv2.minMaxLoc(res_c)
                if float(max_c) > best_s:
                    best_s = float(max_c)
                    best_l = max_lc

                # Dual metric fallback for Phone Farm antialiased text
                if best_s < th:
                    res_sq = cv2.matchTemplate(region, self.image, cv2.TM_SQDIFF_NORMED)
                    min_sq, _, min_sq_loc, _ = cv2.minMaxLoc(res_sq)
                    res_sq_c = cv2.matchTemplate(conv, self.image, cv2.TM_SQDIFF_NORMED)
                    min_sq_c, _, min_sq_c_loc, _ = cv2.minMaxLoc(res_sq_c)
                    if min_sq_c < min_sq:
                        min_sq = min_sq_c
                        min_sq_loc = min_sq_c_loc
                    sq_threshold = 0.28 if ("header" in self.name or "slot" in self.name) else 0.16
                    if min_sq <= sq_threshold:
                        sq_score = 1.0 - float(min_sq)
                        if sq_score > best_s:
                            best_s = sq_score
                            best_l = min_sq_loc
            return best_s, best_l

        # 1. Bounded ROI search if ref_box is defined and requested
        if search_roi and self.ref_box is not None:
            if sh != 652:
                anc = get_anchor_for_frame(self.name, self.ref_box)
                (rx1, ry1), (rx2, ry2) = adapt_box_pixel(self.ref_box, sw, sh, anchor=anc)
                rx1 = max(0, rx1 - 15)
                ry1 = max(0, ry1 - 15)
                rx2 = min(sw, rx2 + 15)
                ry2 = min(sh, ry2 + 15)
            else:
                rx1 = max(0, int(self.ref_box[0][0] * sw) - 15)
                ry1 = max(0, int(self.ref_box[0][1] * sh) - 15)
                rx2 = min(sw, int(self.ref_box[1][0] * sw) + 15)
                ry2 = min(sh, int(self.ref_box[1][1] * sh) + 15)

            roi = screenshot[ry1:ry2, rx1:rx2]
            if roi.shape[0] >= ih and roi.shape[1] >= iw:
                try:
                    score, loc = _match_region(roi)
                    if score >= th:
                        mx = rx1 + loc[0]
                        my = ry1 + loc[1]
                        box = (mx, my, mx + iw, my + ih)
                        if self.click_box:
                            if sh != 652:
                                anc_c = get_anchor_for_frame(self.name, self.click_box)
                                cx, cy = adapt_box_center(self.click_box, sw, sh, anchor=anc_c)
                            else:
                                cx = int((self.click_box[0][0] + self.click_box[1][0]) / 2 * sw)
                                cy = int((self.click_box[0][1] + self.click_box[1][1]) / 2 * sh)
                        else:
                            cx = mx + iw // 2
                            cy = my + ih // 2
                        return True, score, (cx, cy), box
                except Exception:
                    pass

        # 2. Full-screen search fallback
        try:
            score, loc = _match_region(screenshot)
            if score >= th:
                mx, my = loc
                box = (mx, my, mx + iw, my + ih)
                if self.click_box:
                    if sh != 652:
                        anc_c = get_anchor_for_frame(self.name, self.click_box)
                        cx, cy = adapt_box_center(self.click_box, sw, sh, anchor=anc_c)
                    else:
                        cx = int((self.click_box[0][0] + self.click_box[1][0]) / 2 * sw)
                        cy = int((self.click_box[0][1] + self.click_box[1][1]) / 2 * sh)
                else:
                    cx = mx + iw // 2
                    cy = my + ih // 2
                return True, score, (cx, cy), box
            return False, score, None, None
        except Exception:
            return False, 0.0, None, None


class AllianceTechTask:
    """
    Alliance Technology Donation Task conforming to ADR-0005 Programmatic Integration Contract.

    Execution Flow:
      1. ENTRY: verify / recover game screen to MAIN_CITY.
      2. QUICK_MENU_OPEN: open left drawer panel via frame_quick_menu_arrow.
      3. CHECK_DONATION_CHANCES: inspect slot_alliance_donation for zero chances badge.
         - If chances == 0: close panel via frame_main_city_island, terminate with NO_CHANCES_REMAINING.
      4. ALLIANCE_TECH_SCREEN: click slot to enter alliance tech interface.
      5. SELECT_TECH: select recommended star tech if present, else fallback to top item.
      6. DONATION_DETAIL_MODAL: donate up to 4 times or until quick donate / cooldown popup.
         - Quick donate popup: confirm with green button.
         - Cooldown popup: dismiss strictly with ESC (protect Gold).
      7. EXIT_RECOVERY: ESC from modal, ESC from tech screen, click island to close panel.
      8. COMPLETE: terminal success.
    """

    _LIFECYCLE: List[str] = [
        "CREATED",
        "INITIALIZED",
        "READY",
        "RUNNING",
        "PAUSED",
        "STOPPING",
        "STOPPED",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
    ]

    _ALLOWED_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
        "CREATED": ("INITIALIZED",),
        "INITIALIZED": ("READY", "FAILED"),
        "READY": ("RUNNING", "CANCELLED"),
        "RUNNING": ("PAUSED", "STOPPING", "COMPLETED", "FAILED", "CANCELLED"),
        "PAUSED": ("RUNNING", "STOPPING", "CANCELLED"),
        "STOPPING": ("STOPPED", "FAILED"),
        "STOPPED": ("INITIALIZED", "READY"),
        "COMPLETED": ("INITIALIZED", "READY"),
        "FAILED": ("INITIALIZED", "READY"),
        "CANCELLED": ("INITIALIZED", "READY"),
    }

    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 10.0,
        "MAIN_CITY": 20.0,
        "QUICK_MENU_OPEN": 30.0,
        "ALLIANCE_TECH_SCREEN": 50.0,
        "DONATION_DETAIL_MODAL": 70.0,
        "QUICK_DONATE_POPUP_SHOWN": 80.0,
        "COOLDOWN_POPUP_SHOWN": 85.0,
        "EXIT_RECOVERY": 90.0,
        "COMPLETE": 100.0,
    }

    _MAX_EVENT_HISTORY = 200

    def __init__(
        self,
        adapter=None,
        config: Optional[AllianceTechConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[AllianceTechState, AllianceTechState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or AllianceTechConfig()
        self.sleep_fn = sleep_fn
        self.on_state_change = on_state_change
        self.on_progress = on_progress
        self.on_event = on_event

        if entry_recovery is not None:
            self.entry_recovery = entry_recovery
        else:
            self.entry_recovery = EntryRecovery(
                adapter=self.adapter,
                pattern_dir=self.config.pattern_dir,
                sleep_fn=self.sleep_fn,
            )

        # Internal state tracking
        self._state: AllianceTechState = AllianceTechState.UNKNOWN
        self._result: Optional[AllianceTechResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # Domain metrics
        self._chances_donated: int = 0
        self._quick_donate_accepted: bool = False
        self._cooldown_reached: bool = False
        self._target_type: Optional[str] = None

        # Application-contract substance
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[AllianceTechTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Templates cache
        self.templates: Dict[str, AllianceTechTemplate] = {}
        self._load_templates()

    def _load_templates(self) -> None:
        template_names = [
            "slot_alliance_donation",
            "badge_donation_zero_chances",
            "header_alliance_tech",
            "icon_tech_recommended_star",
            "top_item_donation_tech",
            "header_tech_donation_detail",
            "btn_alliance_donate_blue",
            "btn_quick_donate_confirm_green",
            "popup_tech_cooldown_reset",
            "frame_quick_menu_arrow",
            "frame_main_city_island",
        ]
        for name in template_names:
            try:
                self.templates[name] = AllianceTechTemplate.load(name, pattern_dir=self.config.pattern_dir)
            except Exception as e:
                print(f"[AllianceTechTask] Warning: failed loading template {name}: {e}")

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose AllianceTechConfig schema (application-contract configuration facet)."""
        return {
            "max_individual_donations": {
                "type": "integer",
                "default": 4,
                "description": "Số lần bấm cống hiến đơn tối đa trước khi kiểm tra popup",
            },
            "accept_quick_donate": {
                "type": "boolean",
                "default": True,
                "description": "Tự động đồng ý popup hoàn thành nhanh 12 lần nếu xuất hiện",
            },
            "timeout_s": {
                "type": "number",
                "default": 45.0,
                "description": "Thời gian timeout tối đa cho toàn bộ chu trình cống hiến công nghệ",
            },
            "pattern_dir": {
                "type": "string",
                "default": "patterns",
                "description": "Đường dẫn thư mục chứa patterns",
            },
            "match_threshold": {
                "type": "number",
                "default": 0.80,
                "description": "Ngưỡng matching template mặc định",
            },
        }

    def last_result(self) -> Optional[AllianceTechTaskResult]:
        """Return the structured result of the most recent run(), if any."""
        return self._last_result

    @classmethod
    def _can_transition(cls, current: str, target: str) -> bool:
        return target in cls._ALLOWED_TRANSITIONS.get(current, ())

    def _set_lifecycle(self, new_state: str, trigger: str, reason: Optional[str] = None) -> bool:
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            print(f"[AllianceTechTask] Warning: unknown lifecycle state {new_state}")
            return False
        if not self._can_transition(old_state, new_state):
            print(
                f"[AllianceTechTask] Warning: illegal lifecycle transition "
                f"{old_state} -> {new_state} ({trigger}); applying anyway"
            )
        self.lifecycle_state = new_state
        self._lifecycle_history.append(
            {
                "from_state": old_state,
                "to_state": new_state,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "trigger": trigger,
                "reason": reason,
            }
        )
        self._emit_event(
            AllianceTechEventType.STATE_CHANGED.value,
            scope="LIFECYCLE",
            from_state=old_state,
            to_state=new_state,
            trigger=trigger,
            reason=reason,
        )
        return True

    def _ensure_lifecycle_running(self) -> None:
        guard = 0
        while self.lifecycle_state != "RUNNING" and guard <= len(self._LIFECYCLE):
            guard += 1
            for target in ("INITIALIZED", "READY", "RUNNING"):
                if target != self.lifecycle_state and self._can_transition(self.lifecycle_state, target):
                    self._set_lifecycle(target, "CMD_START")
                    break
            else:
                self._set_lifecycle("RUNNING", "CMD_START", reason="forced normalization")
                break

    def _emit_event(self, event_type: str, **payload: Any) -> None:
        event: Dict[str, Any] = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > self._MAX_EVENT_HISTORY:
            del self.events[: len(self.events) - self._MAX_EVENT_HISTORY]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                print(f"[AllianceTechTask] Warning: on_event callback error: {e}")

    def _build_task_result(
        self,
        success: bool,
        error_code: Optional[str],
        recoverable: Optional[bool],
        recovery_action: Optional[str],
    ) -> AllianceTechTaskResult:
        result_value = self._result.value if self._result is not None else None
        elapsed = (self._end_time - self._start_time) if self._start_time and self._end_time else 0.0
        payload: Dict[str, Any] = {
            "state": self._state.value,
            "domain_result": result_value,
            "chances_donated": self._chances_donated,
            "quick_donate_accepted": self._quick_donate_accepted,
            "cooldown_reached": self._cooldown_reached,
            "target_type": self._target_type,
            "lifecycle": self.lifecycle_state,
            "error": self._error,
            "cancelled": self._cancelled,
            "elapsed_time": round(elapsed, 3),
        }
        summary = f"AllianceTech result={result_value}, state={self._state.value}, donated={self._chances_donated}"
        if self._error:
            summary = f"{summary}, error={self._error}"
        return AllianceTechTaskResult(
            success=success,
            result_type=result_value or AllianceTechResult.TECHNICAL_FAILURE.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )

    def _finalize_run(self) -> None:
        try:
            if self._result is None:
                self._result = AllianceTechResult.TECHNICAL_FAILURE
                if self._error is None:
                    self._error = "Run terminated without a result"

            success = self._result in (AllianceTechResult.SUCCESS, AllianceTechResult.NO_CHANCES_REMAINING,
                                       AllianceTechResult.SKIPPED_NO_DONATION)
            error_code, recoverable, recovery_action = _RESULT_ERROR_INFO.get(
                self._result, (None, None, None)
            )
            self._error_code = error_code
            self._recoverable = recoverable
            self._recovery_action = recovery_action
            self._last_result = self._build_task_result(
                success, error_code, recoverable, recovery_action
            )

            if success:
                terminal = "COMPLETED"
            elif self._result is AllianceTechResult.CANCELLED:
                terminal = "CANCELLED"
            else:
                terminal = "FAILED"

            if self.lifecycle_state in ("RUNNING", "PAUSED"):
                self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

            if not success and error_code:
                self._emit_event(
                    AllianceTechEventType.ERROR.value,
                    error_code=error_code,
                    message=self._error or error_code,
                    recoverable=bool(recoverable),
                    recovery_action=recovery_action,
                    result_type=self._result.value,
                )
            self._emit_event(
                AllianceTechEventType.COMPLETED.value,
                success=success,
                summary=self._last_result.summary,
                result_type=self._last_result.result_type,
                error_code=error_code,
            )
        except Exception as e:
            print(f"[AllianceTechTask] Warning: result finalization error: {e}")

    def _set_state(self, new_state: AllianceTechState) -> None:
        old_state = self._state
        self._state = new_state
        if old_state != new_state:
            self._emit_event(
                AllianceTechEventType.STATE_CHANGED.value,
                scope="DOMAIN",
                from_state=old_state.value,
                to_state=new_state.value,
            )
        if self.on_state_change is not None and old_state != new_state:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[AllianceTechTask] Warning: on_state_change callback error: {e}")
                self._emit_event(
                    AllianceTechEventType.WARNING.value,
                    message=f"on_state_change callback error: {e}",
                    operation="STATE_CHANGED",
                )

    def _report_progress(self, step: str, message: str) -> None:
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                print(f"[AllianceTechTask] Warning: on_progress callback error: {e}")
                self._emit_event(
                    AllianceTechEventType.WARNING.value,
                    message=f"on_progress callback error: {e}",
                    operation=step,
                )
        self._progress_pct = self._PROGRESS_PCT.get(step, self._progress_pct)
        self._emit_event(
            AllianceTechEventType.PROGRESS_UPDATED.value,
            percentage=self._progress_pct,
            operation=step,
            message=message,
        )

    def _check_cancellation(self, cancel_token=None) -> bool:
        if self._cancelled:
            return True
        if cancel_token is not None:
            if callable(cancel_token):
                return bool(cancel_token())
            if hasattr(cancel_token, "is_cancelled"):
                val = cancel_token.is_cancelled
                return bool(val() if callable(val) else val)
            if hasattr(cancel_token, "is_set"):
                return bool(cancel_token.is_set())
            if isinstance(cancel_token, bool):
                return cancel_token
        return False

    def _check_timeout(self) -> bool:
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) > self.config.timeout_s

    # Hardware & Adapter interaction primitives
    def _capture_screenshot(self) -> Optional[np.ndarray]:
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "capture_screenshot"):
            img = self.entry_recovery.capture_screenshot()
            if img is not None:
                return img
        if self.adapter is not None:
            if hasattr(self.adapter, "capture_game_area"):
                return self.adapter.capture_game_area()
            if hasattr(self.adapter, "capture_screenshot"):
                return self.adapter.capture_screenshot()
            if hasattr(self.adapter, "screencap"):
                return self.adapter.screencap()
        return None

    def _click(self, x: int, y: int) -> None:
        if self.adapter is not None and hasattr(self.adapter, "click"):
            self.adapter.click(x, y)
        elif self.entry_recovery is not None and hasattr(self.entry_recovery, "click"):
            self.entry_recovery.click(x, y)

    def _press_esc(self) -> None:
        screenshot = self._capture_screenshot()
        tech_overlay = any(self._detect_template(name, screenshot)[0] for name in (
            "header_alliance_tech", "header_tech_donation_detail",
            "popup_tech_cooldown_reset", "btn_quick_donate_confirm_green",
        ))
        if not tech_overlay and self._detect_template("slot_alliance_donation", screenshot)[0]:
            # BACK on the drawer opens Exit Game; retract it via the island instead.
            self._close_quick_menu()
            return
        state, _ = self.entry_recovery.detect_state(screenshot)
        if state == EntryState.MAIN_CITY and not tech_overlay and not self._cleanup_overlay_present(screenshot):
            return
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "press_esc"):
            self.entry_recovery.press_esc()
        elif self.adapter is not None:
            if hasattr(self.adapter, "press_key"):
                self.adapter.press_key("esc")
            elif hasattr(self.adapter, "android_keyevent"):
                self.adapter.android_keyevent(4)
            elif hasattr(self.adapter, "send_key"):
                self.adapter.send_key("{ESC}")

    def _detect_template(
        self,
        name: str,
        screenshot: Optional[np.ndarray],
        threshold: Optional[float] = None,
        search_roi: bool = True,
    ) -> Tuple[bool, float, Optional[Tuple[int, int]], Optional[Tuple[int, int, int, int]]]:
        tmpl = self.templates.get(name)
        if tmpl is None:
            tmpl = AllianceTechTemplate.load(name, pattern_dir=self.config.pattern_dir)
            self.templates[name] = tmpl
        return tmpl.detect(screenshot, threshold=threshold, search_roi=search_roi)

    # Domain Action Methods
    def _open_quick_menu(self) -> bool:
        """Locate and click quick menu arrow to expand left drawer.

        Follows army recruitment pattern:
        1. Checks frame_quick_menu_arrow detection.
        2. If matched, clicks detected center.
        3. If not matched on live game, attempts click via ref_box strip offset (0.90, 0.50).
        4. Verifies drawer opened or retries.
        """
        for attempt in range(2):
            screenshot = self._capture_screenshot()
            matched, score, center, _ = self._detect_template("frame_quick_menu_arrow", screenshot)
            if matched and center:
                self._click(center[0], center[1])
                self.sleep_fn(1.2)
                return True

            # Fallback to ref_box offset (0.90, 0.50) in live environments
            tmpl = self.templates.get("frame_quick_menu_arrow")
            if tmpl is not None and getattr(tmpl, "ref_box", None) is not None and screenshot is not None and hasattr(screenshot, "shape"):
                sh, sw = screenshot.shape[:2]
                if sh != 652:
                    (rx1, ry1), (rx2, ry2) = adapt_box_pixel(tmpl.ref_box, sw, sh, anchor=AnchorType.CENTER)
                    cx = int(rx1 + (rx2 - rx1) * 0.90)
                    cy = int(ry1 + (ry2 - ry1) * 0.50)
                else:
                    (x1, y1), (x2, y2) = tmpl.ref_box
                    cx = int((x1 + (x2 - x1) * 0.90) * sw)
                    cy = int((y1 + (y2 - y1) * 0.50) * sh)
                self._click(cx, cy)
                self.sleep_fn(1.2)
                # Verify if drawer content opened
                ss_after = self._capture_screenshot()
                slot_found, _, _, _ = self._detect_template("slot_alliance_donation", ss_after)
                zero_found, _, _, _ = self._detect_template("badge_donation_zero_chances", ss_after)
                if slot_found or zero_found:
                    return True

            self.sleep_fn(0.4)
        return False

    def _cleanup_overlay_present(self, screenshot) -> bool:
        # Reuse the validated Hospital drawer detector. Alliance's historical
        # SQDIFF/full-screen fallback also matches clean city and is unsafe here.
        from wounded_healing_task import HospitalFrame
        if HospitalFrame("slot_logistics_center").detect(screenshot)[0]:
            return True
        if screenshot is None:
            return False
        sh, sw = screenshot.shape[:2]
        for name in ("header_alliance_tech", "header_tech_donation_detail"):
            template = self.templates.get(name)
            if template is None or template.image is None or template.ref_box is None:
                continue
            (x1, y1), (x2, y2) = adapt_box_pixel(
                template.ref_box, sw, sh, anchor=get_anchor_for_frame(name, template.ref_box))
            roi = screenshot[max(0,y1-15):min(sh,y2+15), max(0,x1-15):min(sw,x2+15)]
            ih, iw = template.image.shape[:2]
            if roi.shape[0] >= ih and roi.shape[1] >= iw:
                score = cv2.minMaxLoc(cv2.matchTemplate(roi, template.image, cv2.TM_CCOEFF_NORMED))[1]
                if score >= template.default_threshold:
                    return True
        return False

    def _close_quick_menu(self) -> None:
        """Click island icon to close left drawer panel.

        Follows army recruitment pattern:
        Clicks frame_main_city_island (or bottom-left map/island button at 0.10, 0.95),
        then sleeps 1.5s to allow drawer panel to fully retract.
        """
        screenshot = self._capture_screenshot()
        matched, score, center, _ = self._detect_template("frame_main_city_island", screenshot)
        if matched and center:
            self._click(center[0], center[1])
        else:
            # Fallback anchor from frame_main_city_island click box (bottom-left)
            sh, sw = (652, 400)
            if screenshot is not None and hasattr(screenshot, "shape"):
                sh, sw = screenshot.shape[:2]
            if sh != 652:
                # Verified: click_box center ((0.025+0.175)/2, (0.9202+0.9893)/2) = (0.10, 0.9548)
                # At 400x822: (40, 785). Empirically tested at (40, 792) on Note10+.
                cx = int(0.10 * sw)
                cy = int(0.9548 * sh)
            else:
                cx = int(0.10 * sw)
                cy = int(0.95 * sh)
            self._click(cx, cy)
        self.sleep_fn(1.5)

    def _check_chances_remaining(self, screenshot: Optional[np.ndarray]) -> Optional[int]:
        if screenshot is None:
            return None
        matched, _, _, _ = self._detect_template("badge_donation_zero_chances", screenshot)
        if matched:
            return 0
        # Phone Farm's zero text can match while the historical badge does not.
        from drawer_early_exit import inspect_status
        status = inspect_status(screenshot, "donation")
        return 0 if status.get("state") == "ZERO" else 1

    def _select_donation_slot(self) -> bool:
        """Click slot_alliance_donation in left drawer."""
        screenshot = self._capture_screenshot()
        matched, score, center, _ = self._detect_template("slot_alliance_donation", screenshot)
        if matched and center:
            self._click(center[0], center[1])
            return True
        return False

    def _select_tech_target(self, screenshot: Optional[np.ndarray]) -> Tuple[bool, Optional[str]]:
        """
        Select Alliance Technology target for donation.

        Rules:
        1. Does not depend on technology name or text content.
        2. Priority 1: Recommended Star icon (icon_tech_recommended_star).
        3. Priority 2: Fallback to the first technology row in the list using verified ROI.
        4. Validates that the Alliance Technology screen is present before interacting.
        """
        if screenshot is None or not hasattr(screenshot, "shape"):
            return False, None

        sh, sw = screenshot.shape[:2]
        if sh < 200 or sw < 200:
            return False, None

        # 0. Gate: Verify Alliance Technology header is present
        header_ok, _, _, _ = self._detect_template("header_alliance_tech", screenshot)
        if not header_ok:
            return False, None

        # 1. Priority 1: Recommended Star icon across the list
        star_matched, _, star_center, star_box = self._detect_template(
            "icon_tech_recommended_star", screenshot, search_roi=False
        )
        if star_matched:
            # Use detected bounding box center if available, otherwise star_center
            if star_box is not None:
                scx = (star_box[0] + star_box[2]) // 2
                scy = (star_box[1] + star_box[3]) // 2
            elif star_center is not None:
                scx, scy = star_center
            else:
                scx, scy = None, None

            if scx is not None and scy is not None:
                # Verify star center is within reasonable list bounds (between header and bottom bar)
                if int(sh * 0.12) <= scy <= int(sh * 0.90):
                    self._click(scx, scy)
                    return True, "RECOMMENDED_STAR"

        # 2. Priority 2: Fallback to top item row using verified ROI (content/text-independent)
        # Check if template matching succeeds (backwards compatibility / mocked tests)
        top_matched, _, top_center, _ = self._detect_template(
            "top_item_donation_tech", screenshot, search_roi=True
        )
        if top_matched and top_center:
            self._click(top_center[0], top_center[1])
            return True, "TOP_ITEM_FALLBACK"

        # Content-independent fallback via top_item_donation_tech bounding box
        tmpl = self.templates.get("top_item_donation_tech")
        if tmpl is None:
            tmpl = AllianceTechTemplate.load("top_item_donation_tech", pattern_dir=self.config.pattern_dir)
            self.templates["top_item_donation_tech"] = tmpl

        ref_box = getattr(tmpl, "ref_box", None) or getattr(tmpl, "click_box", None)
        if ref_box is not None:
            if sh != 652:
                scale_x = sw / 400.0
                base_h = int(652 * scale_x)
                anc = get_anchor_for_frame("top_item_donation_tech", ref_box)
                (rx1, ry1), (rx2, ry2) = adapt_box_pixel(ref_box, sw, sh, baseline_height=base_h, anchor=anc)
                anc_c = get_anchor_for_frame("top_item_donation_tech", getattr(tmpl, "click_box", ref_box))
                cx, cy = adapt_box_center(getattr(tmpl, "click_box", ref_box), sw, sh, baseline_height=base_h, anchor=anc_c)
            else:
                rx1 = int(ref_box[0][0] * sw)
                ry1 = int(ref_box[0][1] * sh)
                rx2 = int(ref_box[1][0] * sw)
                ry2 = int(ref_box[1][1] * sh)
                cx = (rx1 + rx2) // 2
                cy = (ry1 + ry2) // 2

            # Verify ROI is valid, non-empty, and has graphic content
            if 0 <= ry1 < ry2 <= sh and 0 <= rx1 < rx2 <= sw:
                roi = screenshot[ry1:ry2, rx1:rx2]
                if roi.size > 0 and float(np.std(roi)) > 5.0:
                    self._click(cx, cy)
                    return True, "TOP_ITEM_FALLBACK"

        return False, None

    def _dismiss_cooldown_popup(self) -> None:
        """Strictly dismiss cooldown popup via ESC to protect Gold."""
        self._press_esc()

    def _close_donation_detail(self) -> None:
        """Dismiss donation detail modal via ESC."""
        self._press_esc()

    def _close_alliance_tech(self) -> None:
        """Dismiss alliance tech screen via ESC."""
        self._press_esc()

    # Main Task Execution
    def run(self, cancel_token=None) -> AllianceTechResult:
        """
        Execute the Alliance Technology Donation workflow.

        Args:
            cancel_token: Optional token or callable checked at every step.

        Returns:
            AllianceTechResult enum reflecting final outcome.
        """
        self._is_running = True
        self._error = None
        self._result = None
        self._error_code = None
        self._recoverable = None
        self._recovery_action = None
        self._last_result = None
        self._start_time = time.time()
        self._end_time = None
        self._chances_donated = 0
        self._quick_donate_accepted = False
        self._cooldown_reached = False
        self._target_type = None

        self._ensure_lifecycle_running()

        try:
            # Immediate pre-flight cancellation check
            if self._check_cancellation(cancel_token):
                self._set_state(AllianceTechState.FAILED)
                self._result = AllianceTechResult.CANCELLED
                return self._result

            # Step 1: Initial Entry Check & Recovery
            self._set_state(AllianceTechState.ENTRY)
            self._report_progress("ENTRY", "Verifying MAIN_CITY entry state")

            if self._check_cancellation(cancel_token):
                self._set_state(AllianceTechState.FAILED)
                self._result = AllianceTechResult.CANCELLED
                return self._result

            reached_entry, current_entry = self.entry_recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY,
                max_attempts=6,
                allow_esc=False,
            )

            if not reached_entry or current_entry != EntryState.MAIN_CITY:
                self._set_state(AllianceTechState.FAILED)
                self._error = f"Unable to reach MAIN_CITY; current state is {current_entry}"
                self._result = AllianceTechResult.ENTRY_STATE_INVALID
                return self._result

            self._set_state(AllianceTechState.MAIN_CITY)
            self._report_progress("MAIN_CITY", "Game screen confirmed at MAIN_CITY")

            if self._check_cancellation(cancel_token):
                self._set_state(AllianceTechState.FAILED)
                self._result = AllianceTechResult.CANCELLED
                return self._result

            # Step 2: Open Quick Menu Drawer
            if not self._open_quick_menu():
                self._set_state(AllianceTechState.FAILED)
                self._error = "Failed to locate or click quick menu arrow (frame_quick_menu_arrow)"
                self._result = AllianceTechResult.PANEL_OPEN_FAILED
                return self._result

            self.sleep_fn(0.8)
            self._set_state(AllianceTechState.QUICK_MENU_OPEN)
            self._report_progress("QUICK_MENU_OPEN", "Quick menu panel opened")

            if self._check_cancellation(cancel_token):
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._result = AllianceTechResult.CANCELLED
                return self._result

            # Step 3: Check Donation Slot & Chances
            screenshot = self._capture_screenshot()
            slot_found, _, _, _ = self._detect_template("slot_alliance_donation", screenshot)
            if not slot_found:
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._error = "Alliance donation slot not found in drawer (slot_alliance_donation)"
                self._result = AllianceTechResult.DONATION_SLOT_NOT_FOUND
                return self._result

            chances = self._check_chances_remaining(screenshot)
            if chances is None:
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._error = "Donation status UNKNOWN; no slot click authorized"
                self._result = AllianceTechResult.UNKNOWN_STATE
                return self._result
            if chances == 0:
                self._report_progress("QUICK_MENU_OPEN", "0 donation chances remaining; closing panel")
                self._close_quick_menu()
                self.sleep_fn(0.5)
                clean, state = self.entry_recovery.ensure_entry_state(
                    target_state=EntryState.MAIN_CITY, max_attempts=2, allow_esc=False)
                if not clean or state != EntryState.MAIN_CITY:
                    self._set_state(AllianceTechState.FAILED)
                    self._result = AllianceTechResult.EXIT_RECOVERY_FAILED
                    return self._result
                self._set_state(AllianceTechState.COMPLETE)
                self._result = AllianceTechResult.SKIPPED_NO_DONATION
                return self._result

            # Step 4: Click Slot to Open Alliance Tech Screen
            if not self._select_donation_slot():
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._error = "Failed to click slot_alliance_donation"
                self._result = AllianceTechResult.DONATION_SLOT_NOT_FOUND
                return self._result

            # Wait for Alliance Tech Screen
            tech_screen_loaded = False
            for _ in range(6):
                if self._check_cancellation(cancel_token):
                    self._close_alliance_tech()
                    self._close_quick_menu()
                    self._set_state(AllianceTechState.FAILED)
                    self._result = AllianceTechResult.CANCELLED
                    return self._result

                self.sleep_fn(0.6)
                sc = self._capture_screenshot()
                loaded, _, _, _ = self._detect_template("header_alliance_tech", sc)
                if loaded:
                    tech_screen_loaded = True
                    break

            if not tech_screen_loaded:
                self._close_alliance_tech()
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._error = "Alliance Tech screen failed to load (header_alliance_tech)"
                self._result = AllianceTechResult.TECH_SCREEN_LOAD_FAILED
                return self._result

            self._set_state(AllianceTechState.ALLIANCE_TECH_SCREEN)
            self._report_progress("ALLIANCE_TECH_SCREEN", "Alliance Tech screen loaded")

            if self._check_cancellation(cancel_token):
                self._close_alliance_tech()
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._result = AllianceTechResult.CANCELLED
                return self._result

            # Step 5: Select Tech Target (Star or Top Fallback)
            sc = self._capture_screenshot()
            target_selected, target_name = self._select_tech_target(sc)
            if not target_selected:
                self._close_alliance_tech()
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._error = "Neither recommended star nor top tech item could be located"
                self._result = AllianceTechResult.DONATION_TARGET_NOT_FOUND
                return self._result

            self._target_type = target_name

            # Wait for Donation Detail Modal
            detail_loaded = False
            for _ in range(6):
                if self._check_cancellation(cancel_token):
                    self._close_donation_detail()
                    self._close_alliance_tech()
                    self._close_quick_menu()
                    self._set_state(AllianceTechState.FAILED)
                    self._result = AllianceTechResult.CANCELLED
                    return self._result

                self.sleep_fn(0.5)
                sc = self._capture_screenshot()
                loaded, _, _, _ = self._detect_template("header_tech_donation_detail", sc)
                if loaded:
                    detail_loaded = True
                    break

            if not detail_loaded:
                self._close_donation_detail()
                self._close_alliance_tech()
                self._close_quick_menu()
                self._set_state(AllianceTechState.FAILED)
                self._error = "Donation detail modal failed to load (header_tech_donation_detail)"
                self._result = AllianceTechResult.DETAIL_MODAL_LOAD_FAILED
                return self._result

            self._set_state(AllianceTechState.DONATION_DETAIL_MODAL)
            self._report_progress("DONATION_DETAIL_MODAL", "Donation detail modal opened")

            # Step 6: Donation Click Loop (up to max_individual_donations)
            for click_idx in range(self.config.max_individual_donations):
                if self._check_cancellation(cancel_token):
                    self._close_donation_detail()
                    self._close_alliance_tech()
                    self._close_quick_menu()
                    self._set_state(AllianceTechState.FAILED)
                    self._result = AllianceTechResult.CANCELLED
                    return self._result

                if self._check_timeout():
                    self._close_donation_detail()
                    self._close_alliance_tech()
                    self._close_quick_menu()
                    self._set_state(AllianceTechState.FAILED)
                    self._error = "Task timed out during donation loop"
                    self._result = AllianceTechResult.TECHNICAL_FAILURE
                    return self._result

                sc = self._capture_screenshot()

                # Priority A: Check for Quick Donate popup (green confirm button)
                quick_found, _, q_center, _ = self._detect_template("btn_quick_donate_confirm_green", sc, threshold=0.55)
                if quick_found:
                    self._set_state(AllianceTechState.QUICK_DONATE_POPUP_SHOWN)
                    self._report_progress("QUICK_DONATE_POPUP_SHOWN", "Quick donate 12x popup detected")
                    if self.config.accept_quick_donate:
                        cx, cy = q_center if q_center else (int(0.246 * sc.shape[1]), int(0.560 * sc.shape[0]))
                        self._click(cx, cy)
                        self._quick_donate_accepted = True
                        self._chances_donated += 12
                        self.sleep_fn(0.8)
                    break

                # Priority B: Check for Cooldown Reset popup
                cd_found, _, _, _ = self._detect_template("popup_tech_cooldown_reset", sc, threshold=0.72)
                if cd_found:
                    self._set_state(AllianceTechState.COOLDOWN_POPUP_SHOWN)
                    self._report_progress("COOLDOWN_POPUP_SHOWN", "Cooldown popup detected; dismissing via ESC")
                    self._cooldown_reached = True
                    self._dismiss_cooldown_popup()
                    self.sleep_fn(0.5)
                    break

                # Priority C: Locate or fallback to Blue Donate Button center
                blue_found, _, b_center, _ = self._detect_template("btn_alliance_donate_blue", sc, threshold=0.55)
                if not (blue_found and b_center):
                    tmpl = self.templates.get("btn_alliance_donate_blue")
                    if tmpl and tmpl.ref_box and sc is not None and hasattr(sc, "shape"):
                        sh, sw = sc.shape[:2]
                        if sh != 652:
                            cx, cy = adapt_box_center(tmpl.ref_box, sw, sh, anchor=AnchorType.CENTER)
                        else:
                            cx = int((tmpl.ref_box[0][0] + tmpl.ref_box[1][0]) / 2 * sw)
                            cy = int((tmpl.ref_box[0][1] + tmpl.ref_box[1][1]) / 2 * sh)
                        b_center = (cx, cy)
                    else:
                        if sc is not None and hasattr(sc, "shape") and sc.shape[0] != 652:
                            cy = int(sc.shape[0] / 2 + (418 - 326))
                            b_center = (124, cy)
                        else:
                            b_center = (124, 418)

                self._report_progress("DONATION_DETAIL_MODAL", f"Executing donation click {click_idx + 1}/{self.config.max_individual_donations}")
                self._click(b_center[0], b_center[1])
                self._chances_donated += 1
                self.sleep_fn(1.5)  # Wait for popup to fully render before detection

                # Post-click verification for immediate popups triggered by this click
                post_sc = self._capture_screenshot()

                # Immediate quick donate popup check FIRST (before cooldown)
                # Must be checked before cooldown: quick donate has lower visual priority but appears first
                q_pre_post, _, qp_pre_center, _ = self._detect_template("btn_quick_donate_confirm_green", post_sc, threshold=0.55)
                if q_pre_post:
                    self._set_state(AllianceTechState.QUICK_DONATE_POPUP_SHOWN)
                    self._report_progress("QUICK_DONATE_POPUP_SHOWN", "Quick donate popup detected immediately after donate click")
                    if self.config.accept_quick_donate:
                        qcx, qcy = qp_pre_center if qp_pre_center else (int(0.246 * post_sc.shape[1]), int(0.560 * post_sc.shape[0]))
                        self._click(qcx, qcy)
                        self._quick_donate_accepted = True
                        self._chances_donated += 12
                        self.sleep_fn(0.8)
                    else:
                        # Dismiss with Huy button (cancel) — it is to the RIGHT of the green confirm button
                        # Green button is at left-center, Huy (cancel) is at right-center of popup
                        # Offset ~0.45*width to the right to reach Huy from green button center
                        if qp_pre_center:
                            huy_cx = min(post_sc.shape[1] - 20, qp_pre_center[0] + int(0.45 * post_sc.shape[1]))
                            huy_cy = qp_pre_center[1]
                        else:
                            huy_cx = int(0.70 * post_sc.shape[1])
                            huy_cy = int(0.57 * post_sc.shape[0])
                        self._click(huy_cx, huy_cy)
                        self.sleep_fn(0.5)
                    break

                # Immediate cooldown check (strict gold protection)
                cd_post, _, _, _ = self._detect_template("popup_tech_cooldown_reset", post_sc, threshold=0.72)
                if cd_post:
                    self._set_state(AllianceTechState.COOLDOWN_POPUP_SHOWN)
                    self._report_progress(
                        "COOLDOWN_POPUP_SHOWN", "Cooldown popup detected post-click; dismissing via ESC"
                    )
                    self._cooldown_reached = True
                    self._dismiss_cooldown_popup()
                    self.sleep_fn(0.5)
                    break

                # Immediate quick donate check
                q_post, _, qp_center, _ = self._detect_template("btn_quick_donate_confirm_green", post_sc, threshold=0.55)
                if q_post:
                    self._set_state(AllianceTechState.QUICK_DONATE_POPUP_SHOWN)
                    self._report_progress(
                        "QUICK_DONATE_POPUP_SHOWN", "Quick donate popup detected post-click"
                    )
                    if self.config.accept_quick_donate:
                        cx, cy = qp_center if qp_center else (int(0.246 * post_sc.shape[1]), int(0.560 * post_sc.shape[0]))
                        self._click(cx, cy)
                        self._quick_donate_accepted = True
                        self._chances_donated += 12
                        self.sleep_fn(0.8)
                    break

            # Step 7: Exit Recovery
            self._set_state(AllianceTechState.EXIT_RECOVERY)
            self._report_progress("EXIT_RECOVERY", "Closing modals and returning to MAIN_CITY")

            # 1. Close donation modal
            self._close_donation_detail()
            self.sleep_fn(0.5)

            # 2. Close alliance tech screen
            self._close_alliance_tech()
            self.sleep_fn(0.5)

            # 3. Close drawer panel via island icon
            self._close_quick_menu()
            self.sleep_fn(0.8)

            # 4. Verify clean MAIN_CITY return
            reached_exit, cur_exit = self.entry_recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY,
                max_attempts=3,
                allow_esc=False,
            )
            if not reached_exit or cur_exit != EntryState.MAIN_CITY:
                self._set_state(AllianceTechState.FAILED)
                self._error = f"Failed to restore clean MAIN_CITY; current is {cur_exit}"
                self._result = AllianceTechResult.EXIT_RECOVERY_FAILED
                return self._result

            # Step 8: Terminal Complete
            self._set_state(AllianceTechState.COMPLETE)
            self._report_progress("COMPLETE", "Alliance Technology Donation completed successfully")
            self._result = AllianceTechResult.SUCCESS
            return self._result

        except Exception as e:
            self._set_state(AllianceTechState.FAILED)
            self._error = f"Technical exception during alliance tech execution: {e}"
            self._result = AllianceTechResult.TECHNICAL_FAILURE
            return self._result

        finally:
            self._is_running = False
            self._end_time = time.time()
            self._finalize_run()

    def cancel(self) -> None:
        """Signal the task to gracefully cancel at the next opportunity."""
        self._cancelled = True
        if self._can_transition(self.lifecycle_state, "CANCELLED"):
            self._set_lifecycle("CANCELLED", "CMD_CANCEL")

    def is_running(self) -> bool:
        """Return True if task is currently executing."""
        return self._is_running

    def status(self) -> Dict[str, Any]:
        """
        Return structured telemetry and execution status conforming to ADR-0005.
        """
        now = time.time()
        start = self._start_time or now
        end = self._end_time or now
        elapsed = end - start if self._start_time else 0.0

        return {
            "state": self._state.value,
            "result": self._result.value if self._result else None,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "error": self._error,
            "elapsed_time": round(elapsed, 3),
            "lifecycle": self.lifecycle_state,
            "lifecycle_history": list(self._lifecycle_history),
            "last_result": self._last_result.as_dict() if self._last_result else None,
            "error_code": self._error_code,
            "recoverable": self._recoverable,
            "recovery_action": self._recovery_action,
        }
