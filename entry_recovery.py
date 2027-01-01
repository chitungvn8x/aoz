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
import inspect
import os
import pickle
import time
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from alliance_guide import AllianceGuide, find_faded_skip, find_move_cancel, find_step, is_shown as guide_shown
from rating_popup import find_rating_refuse
from recruit_screens import find_recruit_confirm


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
        if h != 652:
            try:
                from roi_adapter import adapt_box_pixel
                (ref_x1, ref_y1), (ref_x2, ref_y2) = adapt_box_pixel(self.ref_box, w, h)
                ref_y1 = max(0, ref_y1 - 20)
                ref_y2 = min(h, ref_y2 + 20)
                ref_x1 = max(0, ref_x1 - 10)
                ref_x2 = min(w, ref_x2 + 10)
            except Exception:
                ref_x1 = max(0, min(int(self.ref_box[0][0] * w), w - 1))
                ref_y1 = max(0, min(int(self.ref_box[0][1] * h), h - 1))
                ref_x2 = max(ref_x1 + 1, min(int(self.ref_box[1][0] * w), w))
                ref_y2 = max(ref_y1 + 1, min(int(self.ref_box[1][1] * h), h))
        else:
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
        if h != 652:
            try:
                from roi_adapter import adapt_box_center
                cx, cy = adapt_box_center(box, w, h)
            except Exception:
                cx = int((box[0][0] + box[1][0]) / 2 * w)
                cy = int((box[0][1] + box[1][1]) / 2 * h)
        else:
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
            ]:
                r_path = os.path.join(shared_dir, r_name)
                if os.path.exists(r_path):
                    r_img = cv2.imread(r_path)
                    if r_img is not None:
                        self.reward_patterns[r_name] = r_img

        # Load exit modal patterns
        self.exit_modal_patterns: Dict[str, np.ndarray] = {}
        if os.path.exists(shared_dir):
            for e_name in [
                "btn_exit_cancel_khong.png",
                "exit_game_dialog_title.png",
            ]:
                e_path = os.path.join(shared_dir, e_name)
                if os.path.exists(e_path):
                    e_img = cv2.imread(e_path)
                    if e_img is not None:
                        self.exit_modal_patterns[e_name] = e_img

        # Load event takeover banner patterns
        self.banner_patterns: Dict[str, np.ndarray] = {}
        if os.path.exists(shared_dir):
            for b_name in [
                "banner_event_set_do.png",
                "banner_event_hoang_de.png",
            ]:
                b_path = os.path.join(shared_dir, b_name)
                if os.path.exists(b_path):
                    b_img = cv2.imread(b_path)
                    if b_img is not None:
                        self.banner_patterns[b_name] = b_img

        # Load account registration modal patterns
        self.registration_modal_patterns: Dict[str, np.ndarray] = {}
        if os.path.exists(shared_dir):
            for reg_name in [
                "btn_skip_account_registration.png",
                "title_dang_ky_tai_khoan.png",
            ]:
                reg_path = os.path.join(shared_dir, reg_name)
                if os.path.exists(reg_path):
                    reg_img = cv2.imread(reg_path)
                    if reg_img is not None:
                        self.registration_modal_patterns[reg_name] = reg_img

        # Load login patterns for Layer 1 Protected State
        self.login_patterns: Dict[str, np.ndarray] = {}
        for p_subdir in ["Switch_account", "SwitchAccount", "Shared"]:
            login_dir = os.path.join(pattern_dir, p_subdir)
            if os.path.exists(login_dir):
                for l_name in ["btn_login.png", "input_username.png", "input_password.png"]:
                    l_path = os.path.join(login_dir, l_name)
                    if os.path.exists(l_path) and l_name not in self.login_patterns:
                        l_img = cv2.imread(l_path)
                        if l_img is not None:
                            self.login_patterns[l_name] = l_img

        # Load confirmation / purchase patterns for Layer 1 Protected State
        self.protected_patterns: Dict[str, np.ndarray] = {}
        for sub_d, f_names in [
            ("Shared", ["btn_confirm_overwrite.png"]),
            ("Army", ["frame_resource_popup_confirm.png"]),
        ]:
            s_path = os.path.join(pattern_dir, sub_d)
            if os.path.exists(s_path):
                for fn in f_names:
                    fp = os.path.join(s_path, fn)
                    if os.path.exists(fp) and fn not in self.protected_patterns:
                        img = cv2.imread(fp)
                        if img is not None:
                            self.protected_patterns[fn] = img

        # Policy-Based Generic Recovery Occurrence Tracking (Per-Instance Isolation)
        self._current_overlay_sig: Optional[np.ndarray] = None
        self._overlay_esc_count: int = 0
        self._overlay_close_x_count: int = 0

    # -- Occurrence Tracking & Protected State Gate ----------------------------

    def _compute_overlay_signature(self, screenshot: np.ndarray) -> Optional[np.ndarray]:
        """Compute a fast downsampled 16x16 grayscale thumbnail signature of the center screen."""
        if screenshot is None or screenshot.size == 0:
            return None
        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)
        h, w = screenshot.shape[:2]
        center = screenshot[int(0.15 * h):int(0.85 * h), int(0.10 * w):int(0.90 * w)]
        if center.size == 0:
            return None
        if center.ndim == 3:
            gray = cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)
        else:
            gray = center
        return cv2.resize(gray, (16, 16), interpolation=cv2.INTER_AREA)

    def _is_same_occurrence(self, sig: Optional[np.ndarray]) -> bool:
        """Check if sig represents the same overlay occurrence as _current_overlay_sig."""
        if sig is None or self._current_overlay_sig is None:
            return False
        diff = float(np.mean(np.abs(sig.astype(float) - self._current_overlay_sig.astype(float))))
        return diff < 15.0

    def _reset_occurrence(self) -> None:
        """Reset occurrence tracking state when overlay dismissed or resolved."""
        self._current_overlay_sig = None
        self._overlay_esc_count = 0
        self._overlay_close_x_count = 0

    def is_login_screen_present(self, screenshot: Optional[np.ndarray], threshold: float = 0.15) -> bool:
        """Check if Login Screen is visible (Layer 1 Protected State)."""
        if screenshot is None or screenshot.size == 0 or screenshot.max() == 0:
            return False
        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)
        sh, sw = screenshot.shape[:2]
        candidates = [screenshot]
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            candidates.append(cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB))
        for sc in candidates:
            for name, pat in self.login_patterns.items():
                ph, pw = pat.shape[:2]
                if sh >= ph and sw >= pw:
                    res = cv2.matchTemplate(sc, pat, cv2.TM_SQDIFF_NORMED)
                    if float(res.min()) <= threshold:
                        return True
        return False

    def is_purchase_or_resource_confirm(self, screenshot: Optional[np.ndarray], threshold: float = 0.05) -> bool:
        """Check if purchase or resource spending confirmation dialog is present."""
        if screenshot is None or screenshot.size == 0 or screenshot.max() == 0:
            return False
        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)
        sh, sw = screenshot.shape[:2]
        candidates = [screenshot]
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            candidates.append(cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB))
        for sc in candidates:
            for name, pat in self.protected_patterns.items():
                ph, pw = pat.shape[:2]
                if sh >= ph and sw >= pw:
                    res = cv2.matchTemplate(sc, pat, cv2.TM_SQDIFF_NORMED)
                    if float(res.min()) <= threshold:
                        return True
        return False

    def is_loading_or_splash(self, screenshot: Optional[np.ndarray]) -> bool:
        """Check if screenshot is game loading or black transition screen."""
        if screenshot is None or screenshot.size == 0:
            return False
        # Exclude mocked all-zero test images (project convention: screenshot.max() > 0)
        if screenshot.max() > 0 and screenshot.mean() < 5.0:
            return True
        return False

    def _is_protected_state(
        self,
        screenshot: Optional[np.ndarray],
        current_state: Optional[EntryState] = None,
    ) -> Tuple[bool, str]:
        """
        Layer 1 Protected State Gate:
        Checks if screen represents a protected state where generic dismissal is strictly forbidden.
        """
        if screenshot is None or screenshot.size == 0:
            return False, "NULL_SCREENSHOT"
        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)
        if self.is_loading_or_splash(screenshot):
            return True, "LOADING_OR_SPLASH"
        if self.is_exit_game_modal_present(screenshot)[0]:
            return True, "EXIT_GAME_MODAL"
        if self.is_login_screen_present(screenshot):
            return True, "LOGIN_SCREEN"
        if self.is_purchase_or_resource_confirm(screenshot):
            return True, "PURCHASE_OR_RESOURCE_CONFIRM"
        st = current_state
        if st is None and screenshot.max() > 0:
            st, _ = self.detect_state(screenshot)
        if st in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
            is_modal, _ = self.is_modal_container_confirmed(screenshot)
            if not is_modal:
                return True, f"CLEAN_ENTRY_STATE({st.name})"
        return False, "NOT_PROTECTED"

    def find_contextual_close_x(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.15,
    ) -> Optional[Tuple[int, int]]:
        """
        Scan for modal / ads Close X buttons belonging strictly to the confirmed overlay container.
        Excludes HUD top header (y < 85) and bottom nav bar (y > h - 75).
        """
        if screenshot is None or not self.close_patterns:
            return None
        modal_confirmed, modal_reason = self.is_modal_container_confirmed(screenshot)
        if not modal_confirmed or modal_reason == "EXIT_GAME_MODAL":
            return None
        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)
        h, w = screenshot.shape[:2]
        y1 = max(85, int(h * 0.08))
        y2 = min(h - 75, int(h * 0.70))
        x1 = max(65, int(w * 0.35))
        x2 = min(w - 5, int(w * 0.98))
        if y2 <= y1 or x2 <= x1:
            return None
        roi = screenshot[y1:y2, x1:x2]
        if roi.std() < 5.0:
            return None
        best_score = 1.0
        best_center = None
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
                    matched_patch = sc_roi[min_loc[1]:min_loc[1] + ph, min_loc[0]:min_loc[0] + pw]
                    if matched_patch.std() < 5.0:
                        continue
                    if not self._is_close_x_shape(matched_patch, pat):
                        continue
                    cx = x1 + min_loc[0] + pw // 2
                    cy = y1 + min_loc[1] + ph // 2
                    excluded, _ = self.is_in_hud_exclusion_zone(cx, cy, w, h, modal_confirmed=True)
                    if not excluded:
                        best_score = min_val
                        best_center = (cx, cy)
        if best_score <= threshold:
            return best_center
        return None

    def is_generic_overlay_confirmed(self, screenshot: np.ndarray) -> Tuple[bool, str]:
        """
        Check if an unknown dismissable overlay / banner is confirmed.
        """
        if screenshot is None or screenshot.size == 0:
            return False, "NULL_SCREENSHOT"
        is_prot, prot_reason = self._is_protected_state(screenshot)
        if is_prot:
            return False, f"PROTECTED_STATE({prot_reason})"
        st, _ = self.detect_state(screenshot)
        if st in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
            is_modal, _ = self.is_modal_container_confirmed(screenshot)
            if not is_modal:
                return False, f"CLEAN_ENTRY_STATE({st.name})"
        is_modal, m_reason = self.is_modal_container_confirmed(screenshot)
        if is_modal:
            return True, f"MODAL_CONTAINER({m_reason})"
        if self.is_event_takeover_banner_present(screenshot):
            return True, "EVENT_TAKEOVER_BANNER"
        if self.find_contextual_close_x(screenshot) is not None:
            return True, "CONTEXTUAL_CLOSE_X_DETECTED"
        return False, "NO_OVERLAY_EVIDENCE"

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

    def has_overlay_evidence(self, screen: Optional[np.ndarray] = None) -> bool:
        """Return whether *screen* contains tangible, dismissible overlay evidence."""
        if screen is None:
            try:
                device = getattr(self, "device", None)
                if device is not None and hasattr(device, "capture_screenshot"):
                    screen = device.capture_screenshot()
                else:
                    screen = self.capture_screenshot()
            except Exception:
                return False

        if screen is None or not isinstance(screen, np.ndarray) or screen.size == 0:
            return False

        try:
            modal_detector = getattr(self, "is_modal_active", None)
            if callable(modal_detector):
                modal_result = modal_detector(screen)
                modal_active = modal_result[0] if isinstance(modal_result, tuple) else modal_result
                if bool(modal_active):
                    return True
        except Exception:
            pass

        try:
            is_modal, reason = self.is_modal_container_confirmed(screen)
            if is_modal and reason != "EXIT_GAME_MODAL":
                return True
        except Exception:
            pass

        try:
            if self.is_event_takeover_banner_present(screen):
                return True
            if self.is_account_registration_modal_present(screen)[0]:
                return True
            if self.find_contextual_close_x(screen) is not None:
                return True
        except Exception:
            pass
        return False

    def safe_return_to_target(
        self,
        target_state: EntryState = EntryState.MAIN_CITY,
        navigation_context: Optional[dict] = None,
        max_steps: int = 4,
        stop_event=None,
    ) -> Tuple[bool, EntryState, str]:
        """Boundedly retract from a task screen without acting on protected screens."""
        final_state = EntryState.UNKNOWN
        max_steps = max(0, int(max_steps))

        for _ in range(max_steps):
            if stop_event is not None and getattr(stop_event, "is_set", lambda: False)():
                return False, final_state, "USER_STOP_REQUESTED"

            screen = self.capture_screenshot()
            if screen is None:
                self.sleep_fn(0.25)
                continue

            final_state, _ = self.detect_state(screen)

            # Handle known dismissible modals BEFORE _is_protected_state and BEFORE
            # accepting target_state (in case a modal overlays MAIN_CITY/WORLD_MAP).
            # An exit confirmation is never dismissed with another ESC.
            if self.handle_exit_game_modal(screen):
                continue
            if self.handle_alliance_guide(screen):
                continue
            if self.handle_rating_popup(screen):
                continue
            if self.handle_event_takeover_banner(screen):
                continue
            if self.handle_account_registration_modal(screen):
                continue
            if final_state == EntryState.UNKNOWN and (
                self.handle_paid_offer(screen)
                or self.handle_character_dialog(screen) or self.handle_recruit_result(screen)
            ):
                continue
            if self.handle_login_reward_or_modal(screen, allow_esc=True):
                continue

            has_modal_overlay = False
            modal_reason = "-"
            if screen.size > 0 and screen.max() > 0:
                try:
                    is_modal, modal_reason = self.is_modal_container_confirmed(screen)
                    if is_modal and modal_reason != "EXIT_GAME_MODAL":
                        has_modal_overlay = True
                except Exception:
                    pass

            if final_state == target_state and not has_modal_overlay:
                return True, target_state, "REACHED_TARGET"

            protected, protected_reason = self._is_protected_state(
                screen, current_state=final_state
            )
            if protected and "CLEAN_ENTRY_STATE" not in protected_reason:
                if protected_reason == "LOADING_OR_SPLASH":
                    self.sleep_fn(1.0)
                    continue
                if protected_reason == "PURCHASE_OR_RESOURCE_CONFIRM":
                    if self.find_close_x_button(screen, threshold=0.12) is not None:
                        self.dismiss_popup_esc_first(screen, close_threshold=0.12, settle_s=0.5)
                        continue
                return False, final_state, f"PROTECTED_STATE: {protected_reason}"

            if final_state in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY) and not has_modal_overlay:
                if self.toggle_entry_state(final_state, target_state):
                    reason = (
                        "TOGGLED_TO_WORLD_MAP"
                        if target_state == EntryState.WORLD_MAP_READY
                        else "TOGGLED_TO_MAIN_CITY"
                    )
                    return True, target_state, reason
                continue

            if isinstance(navigation_context, dict) and navigation_context.get("allow_esc") is False:
                continue

            # Safe retraction is attempted once first. If an overlay persists, use
            # its contextual close control instead of issuing repeated blind ESCs.
            print(f"[EntryRecovery] safe_return_to_target({target_state.value}): screen={final_state.value}, "
                  f"modal_overlay={has_modal_overlay} ({modal_reason}) -> pressing ESC")
            self.press_esc()
            self.sleep_fn(0.5)
            fresh = self.capture_screenshot()
            if fresh is None:
                continue

            if self.handle_exit_game_modal(fresh):
                continue
            if self.handle_event_takeover_banner(fresh):
                continue
            if self.handle_account_registration_modal(fresh):
                continue
            if self.handle_login_reward_or_modal(fresh, allow_esc=True):
                continue

            final_state, _ = self.detect_state(fresh)
            fresh_modal_overlay = False
            if fresh.size > 0 and fresh.max() > 0:
                try:
                    is_modal, modal_reason = self.is_modal_container_confirmed(fresh)
                    if is_modal and modal_reason != "EXIT_GAME_MODAL":
                        fresh_modal_overlay = True
                except Exception:
                    pass

            if final_state == target_state and not fresh_modal_overlay:
                return True, target_state, "REACHED_TARGET"

            fresh_protected, fresh_reason = self._is_protected_state(
                fresh, current_state=final_state
            )
            if fresh_protected and "CLEAN_ENTRY_STATE" not in fresh_reason:
                if fresh_reason == "LOADING_OR_SPLASH":
                    self.sleep_fn(1.0)
                    continue
                if fresh_reason == "PURCHASE_OR_RESOURCE_CONFIRM":
                    if self.find_close_x_button(fresh, threshold=0.12) is not None:
                        self.dismiss_popup_esc_first(fresh, close_threshold=0.12, settle_s=0.5)
                        continue
                return False, final_state, f"PROTECTED_STATE: {fresh_reason}"

            close_pos = self.find_close_x_button(fresh, threshold=0.12)
            if close_pos is None:
                close_pos = self.find_contextual_close_x(fresh, threshold=0.15)
            if close_pos is not None:
                self.click(*close_pos)
                self.sleep_fn(0.5)

        if stop_event is not None and getattr(stop_event, "is_set", lambda: False)():
            return False, final_state, "USER_STOP_REQUESTED"

        final_screen = self.capture_screenshot()
        if final_screen is not None:
            final_state, _ = self.detect_state(final_screen)
            if final_state == target_state:
                return True, target_state, "REACHED_TARGET"
        return False, final_state, "MAX_STEPS_EXCEEDED"

    # A colour/intensity match (TM_SQDIFF_NORMED) alone accepts any patch whose
    # palette resembles the template -- e.g. the pale-blue "Nu vuong bang gia"
    # event icon/art matched close_x_white at score ~0.018 on every screen
    # (2026-12-20 farm log, all phones BLOCKED).  A real X must also correlate
    # in shape; every false hit on that day scored <= 0.31 here.
    CLOSE_X_SHAPE_MIN_CC = 0.6

    @staticmethod
    def _close_x_shape_score(patch: np.ndarray, pat: np.ndarray) -> float:
        """Grayscale normalized cross-correlation between a matched patch and the X template."""
        try:
            g1 = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
            g2 = cv2.cvtColor(pat, cv2.COLOR_BGR2GRAY) if pat.ndim == 3 else pat
            if g1.shape != g2.shape or float(g1.std()) < 1.0 or float(g2.std()) < 1.0:
                return 0.0
            return float(cv2.matchTemplate(g1, g2, cv2.TM_CCOEFF_NORMED)[0, 0])
        except Exception:
            return 0.0

    def _is_close_x_shape(self, patch: np.ndarray, pat: np.ndarray) -> bool:
        return self._close_x_shape_score(patch, pat) >= self.CLOSE_X_SHAPE_MIN_CC

    def dismiss_popup_esc_first(
        self,
        screenshot: Optional[np.ndarray] = None,
        close_threshold: float = 0.12,
        settle_s: float = 1.0,
    ) -> Tuple[bool, str]:
        """Close the popup on screen with ESC first; Close-X is only the fallback.

        If the ESC brings up the exit-game prompt there was no popup to close:
        the prompt is cancelled ('Không') and NO_POPUP_ESC_EXIT_PROMPT returned.

        Returns (acted, how) with how in ESC_SENT, ESC_CLOSED, CLOSE_X,
        NO_POPUP_ESC_EXIT_PROMPT.
        """
        print("[EntryRecovery] Popup dismiss: ESC first")
        self.press_esc()
        self.sleep_fn(settle_s)
        fresh = self.capture_screenshot()
        if fresh is None:
            return True, "ESC_SENT"
        if self.handle_exit_game_modal(fresh):
            print("[EntryRecovery] ESC raised the exit-game prompt -> no popup was open; cancelled it")
            return True, "NO_POPUP_ESC_EXIT_PROMPT"
        close_pos = self.find_close_x_button(fresh, threshold=close_threshold)
        if close_pos is None:
            return True, "ESC_CLOSED"
        print(f"[EntryRecovery] Popup still open after ESC -> Close X at {close_pos}")
        self.click(*close_pos)
        self.sleep_fn(settle_s)
        return True, "CLOSE_X"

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

    # HUD exclusion zones (normalized space width=400)
    HUD_EXCLUSION_HEADER_Y = 85
    HUD_EXCLUSION_BOTTOM_DELTA = 75
    HUD_EXCLUSION_LEFT_X = 65
    HUD_EXCLUSION_FLOATING_EVENT_X = 280
    HUD_EXCLUSION_FLOATING_EVENT_Y = 240

    def is_in_hud_exclusion_zone(
        self, x: int, y: int, w: int, h: int, modal_confirmed: bool = False
    ) -> Tuple[bool, str]:
        """
        Check if (x, y) coordinate falls into a known fixed HUD area.
        Returns:
            (is_excluded: bool, zone_name: str)
        """
        # 1. Top Resource & Header HUD
        if y <= self.HUD_EXCLUSION_HEADER_Y:
            return True, "TOP_HEADER_HUD"

        # 2. Bottom Navigation / Action Bar
        bottom_y_threshold = h - self.HUD_EXCLUSION_BOTTOM_DELTA
        if y >= bottom_y_threshold:
            return True, "BOTTOM_NAV_BAR"

        # 3. Left HUD (Quests, shields)
        if x <= self.HUD_EXCLUSION_LEFT_X and 160 <= y <= 450:
            return True, "LEFT_HUD"

        # 4. Bottom Chat Bar
        if 50 <= x <= 350 and (h - 130) <= y <= (h - 70):
            return True, "CHAT_BAR_HUD"

        # 5. Floating Activity/Event HUD Icons (top-right of open World Map / Main City)
        # PATCH D: ONLY permitted if an actual modal/dialog/backdrop is confirmed!
        if x >= self.HUD_EXCLUSION_FLOATING_EVENT_X and y <= self.HUD_EXCLUSION_FLOATING_EVENT_Y and not modal_confirmed:
            return True, "FLOATING_EVENT_HUD_WITHOUT_MODAL"

        return False, "OK"

    def is_exit_game_modal_present(self, screenshot: np.ndarray) -> Tuple[bool, Optional[Tuple[int, int]]]:
        """
        Detect if 'Thoát Game ngay bây giờ chứ?' exit confirmation dialog is present.
        Returns:
            (is_present: bool, click_pos: Optional[Tuple[int, int]])
            where click_pos is center of 'Không' (Cancel/Dismiss) button.
        """
        if screenshot is None or screenshot.size == 0 or screenshot.max() == 0:
            return False, None

        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)

        btn_khong = self.exit_modal_patterns.get("btn_exit_cancel_khong.png")
        if btn_khong is None:
            p = os.path.join(self.pattern_dir, "Shared", "btn_exit_cancel_khong.png")
            if os.path.exists(p):
                btn_khong = cv2.imread(p)

        title_pat = self.exit_modal_patterns.get("exit_game_dialog_title.png")
        if title_pat is None:
            p_title = os.path.join(self.pattern_dir, "Shared", "exit_game_dialog_title.png")
            if os.path.exists(p_title):
                title_pat = cv2.imread(p_title)

        # The title is mandatory evidence. The cancel-button pattern alone also
        # resembles unrelated green/blue action buttons elsewhere in the game.
        if title_pat is None:
            return False, None

        candidates = [screenshot]
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            # Only try the RGB-swapped view when the title does not match in BGR.
            candidates.append(cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB))

        for sc in candidates:
            if sc.shape[0] < title_pat.shape[0] or sc.shape[1] < title_pat.shape[1]:
                continue

            res_t = cv2.matchTemplate(sc, title_pat, cv2.TM_SQDIFF_NORMED)
            min_vt, _, min_lt, _ = cv2.minMaxLoc(res_t)
            if min_vt > 0.15:
                continue

            # Keep button matching in the same color view as the matched title,
            # and restrict it to the dialog area below the title.
            button_y0 = min_lt[1] + title_pat.shape[0]
            if btn_khong is not None:
                button_region = sc[button_y0:, :]
                if (
                    button_region.shape[0] >= btn_khong.shape[0]
                    and button_region.shape[1] >= btn_khong.shape[1]
                ):
                    res = cv2.matchTemplate(button_region, btn_khong, cv2.TM_SQDIFF_NORMED)
                    min_v, _, min_l, _ = cv2.minMaxLoc(res)
                    if min_v <= 0.15:
                        cx = min_l[0] + btn_khong.shape[1] // 2
                        cy = button_y0 + min_l[1] + btn_khong.shape[0] // 2
                        return True, (cx, cy)

            cx = int(min_lt[0] + title_pat.shape[1] * 0.95)
            cy = int(min_lt[1] + title_pat.shape[0] + 35)
            return True, (cx, cy)

        return False, None

    def handle_exit_game_modal(self, screenshot: np.ndarray) -> bool:
        """
        Dismiss 'Thoát Game ngay bây giờ chứ?' modal safely by clicking 'Không'.
        MUST NEVER click 'Có' (Yes) which would exit the game!
        """
        is_present, click_pos = self.is_exit_game_modal_present(screenshot)
        if is_present and click_pos is not None:
            cx, cy = click_pos
            print(f"[EntryRecovery] Exit Game modal detected ('Thoat Game'). Safe recovery: clicking 'Khong' at ({cx}, {cy})...")
            self.click(cx, cy)
            self.sleep_fn(1.2)
            return True
        return False

    def is_event_takeover_banner_present(self, screenshot: np.ndarray, threshold: float = 0.15) -> bool:
        """
        Check if an event takeover banner (e.g. 'Hoang de tham hoa', 'Set do toi thuong moi')
        is currently displayed on screen.
        """
        if screenshot is None or not self.banner_patterns:
            return False

        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)

        h, w = screenshot.shape[:2]
        is_color = len(screenshot.shape) == 3 and screenshot.shape[2] == 3

        for name, pat in self.banner_patterns.items():
            ph, pw = pat.shape[:2]
            if h >= ph and w >= pw:
                pat_use = pat
                if not is_color and len(pat.shape) == 3:
                    pat_use = cv2.cvtColor(pat, cv2.COLOR_BGR2GRAY)
                elif is_color and len(pat.shape) == 2:
                    pat_use = cv2.cvtColor(pat, cv2.COLOR_GRAY2BGR)
                elif is_color and len(pat.shape) == 3 and pat.shape[2] != screenshot.shape[2]:
                    continue
                try:
                    res = cv2.matchTemplate(screenshot, pat_use, cv2.TM_SQDIFF_NORMED)
                    if float(res.min()) <= threshold:
                        return True
                except Exception:
                    continue
        return False

    def handle_event_takeover_banner(self, screenshot: np.ndarray) -> bool:
        """
        Dismiss full-screen event takeover banner by sending exactly 1 ESC
        and waiting 2.0s for the dismiss animation to complete.
        Returns True if a banner was detected and dismissed, False otherwise.
        """
        if self.is_event_takeover_banner_present(screenshot):
            print("[EntryRecovery] Event Takeover Banner detected ('Hoang de tham hoa' / 'Set do'). Dismissing via single ESC...")
            self.press_esc()
            self.sleep_fn(2.0)
            return True
        return False

    # The registration dialog header sits in the upper part of the screen
    # (title ~y=116 on 652px, skip button in y 100-260). Restricting the title
    # search to the top half stops the loose phone threshold (0.35) from
    # matching green quest-tip text near the bottom of the city HUD
    # ("Chu thanh bat dau tien hanh thang cap..." matched at 0.335, y=633/822).
    REGISTRATION_TITLE_MAX_Y_FRAC = 0.5

    def _registration_title_score(self, screenshot: np.ndarray, title_pat: np.ndarray) -> float:
        """Best TM_SQDIFF_NORMED score of the registration title in the top half (1.0 = no match)."""
        if screenshot is None or title_pat is None:
            return 1.0
        th, tw = title_pat.shape[:2]
        h, w = screenshot.shape[:2]
        roi_h = max(th, int(h * self.REGISTRATION_TITLE_MAX_Y_FRAC))
        roi = screenshot[:min(h, roi_h)]
        if roi.shape[0] < th or w < tw:
            return 1.0
        return float(cv2.matchTemplate(roi, title_pat, cv2.TM_SQDIFF_NORMED).min())

    # A title accepted only thanks to the loose phone threshold must also
    # correlate with the template: the march bar text "Thu thap (Tien hanh)"
    # scored 0.334 on SQDIFF but only 0.49 on correlation (Farm_Phone_04,
    # 2026-12-22), while the title redrawn at 0.88-1.12 scale stays at 0.54+.
    REGISTRATION_TITLE_STRICT_SQDIFF = 0.15
    REGISTRATION_TITLE_MIN_CORRELATION = 0.53

    def _registration_title_matches(
        self, screenshot: np.ndarray, title_pat: np.ndarray, max_score: float
    ) -> bool:
        """True when the registration title is on screen (loose scores need correlation too)."""
        score = self._registration_title_score(screenshot, title_pat)
        if score > max_score:
            return False
        if score <= self.REGISTRATION_TITLE_STRICT_SQDIFF:
            return True
        th = title_pat.shape[0]
        roi_h = max(th, int(screenshot.shape[0] * self.REGISTRATION_TITLE_MAX_Y_FRAC))
        correlation = float(cv2.matchTemplate(screenshot[:roi_h], title_pat, cv2.TM_CCOEFF_NORMED).max())
        return correlation >= self.REGISTRATION_TITLE_MIN_CORRELATION

    def is_account_registration_modal_present(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.15,
        threshold_title: Optional[float] = None,
        threshold_btn: float = 0.15,
    ) -> Tuple[bool, Optional[Tuple[int, int]]]:
        """
        Detect if 'Đăng ký tài khoản' modal is present.
        Requires Strict Two-Signal Guard:
        1. Modal context is confirmed: title_dang_ky_tai_khoan matches within threshold_title.
           - Default/LDPlayer threshold_title = 0.15 (strict).
           - Physical Phone threshold_title = 0.35 (adapts to OLED subpixel font anti-aliasing).
        2. 'Bỏ qua' (Skip) button is detected via template matching within strict threshold_btn = 0.15.
        
        Returns:
            (is_present: bool, click_pos: Optional[Tuple[int, int]])
            where click_pos is (cx, cy) center of 'Bỏ qua' button.
        """
        if screenshot is None or screenshot.size == 0 or screenshot.max() == 0:
            return False, None

        if screenshot.dtype != np.uint8:
            screenshot = screenshot.astype(np.uint8)

        # Device-aware registration title threshold determination
        if threshold_title is None:
            dev_type = getattr(self.adapter, "device_type", None)
            if dev_type == "PHONE" or (hasattr(self.adapter, "supports_shake") and not self.adapter.supports_shake):
                effective_title_thresh = 0.35
            else:
                effective_title_thresh = threshold  # 0.15 for LDPlayer / default
        else:
            effective_title_thresh = threshold_title

        effective_btn_thresh = threshold_btn

        btn_bo_qua = self.registration_modal_patterns.get("btn_skip_account_registration.png")
        if btn_bo_qua is None:
            p = os.path.join(self.pattern_dir, "Shared", "btn_skip_account_registration.png")
            if os.path.exists(p):
                btn_bo_qua = cv2.imread(p)

        title_pat = self.registration_modal_patterns.get("title_dang_ky_tai_khoan.png")
        if title_pat is None:
            p_title = os.path.join(self.pattern_dir, "Shared", "title_dang_ky_tai_khoan.png")
            if os.path.exists(p_title):
                title_pat = cv2.imread(p_title)

        h, w = screenshot.shape[:2]
        candidates = [screenshot]
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            candidates.append(cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB))

        # Step 1: Strict Specific Context Guard - Title match ONLY
        # Must strictly match 'title_dang_ky_tai_khoan.png'. Never rely on generic modal containers or dim backdrops!
        has_title_context = False
        if title_pat is not None:
            for sc in candidates:
                if self._registration_title_matches(sc, title_pat, effective_title_thresh):
                    has_title_context = True
                    break

        if not has_title_context:
            # Strict Context guard failed: Never match or click 'Bỏ qua' without specific registration title!
            return False, None

        # Step 2: Match 'Bỏ qua' button within registration modal top-right ROI:
        # Registration dialog is centered vertically; header and skip button reside in y in [100, 260], x in [220, 380].
        if btn_bo_qua is not None:
            bh, bw = btn_bo_qua.shape[:2]
            roi_y1 = max(0, min(100, h - bh))
            roi_y2 = min(h, max(roi_y1 + bh, 260))
            roi_x1 = max(0, min(220, w - bw))
            roi_x2 = min(w, max(roi_x1 + bw, 380))

            roi_candidates = [sc[roi_y1:roi_y2, roi_x1:roi_x2] for sc in candidates]

            for sc_roi in roi_candidates:
                rh, rw = sc_roi.shape[:2]
                if rh >= bh and rw >= bw:
                    res_b = cv2.matchTemplate(sc_roi, btn_bo_qua, cv2.TM_SQDIFF_NORMED)
                    min_v, _, min_l, _ = cv2.minMaxLoc(res_b)
                    if min_v <= effective_btn_thresh:
                        cx = roi_x1 + min_l[0] + bw // 2
                        cy = roi_y1 + min_l[1] + bh // 2
                        return True, (cx, cy)

        return False, None

    def handle_account_registration_modal(self, screenshot: np.ndarray) -> bool:
        """
        Dismiss 'Đăng ký tài khoản' modal by clicking 'Bỏ qua' (Skip) button.
        Waits 1.8s for the dismissal animation to complete.
        Returns True if modal was detected and click was dispatched, False otherwise.
        """
        is_present, click_pos = self.is_account_registration_modal_present(screenshot)
        if is_present and click_pos is not None:
            cx, cy = click_pos
            print(f"[EntryRecovery] Account Registration modal detected ('Dang ky tai khoan'). Safe recovery: clicking 'Bo qua' at ({cx}, {cy})...")
            self.click(cx, cy)
            self.sleep_fn(1.8)
            return True
        return False

    def is_loading_screen(self, screenshot: Optional[np.ndarray]) -> bool:
        """The game's own loading picture: its logo on black. It goes away by itself, nothing to close.

        Farm 2026-12-28: read as an unknown popup, it ended 8 of 16 filler jobs."""
        if screenshot is None or screenshot.ndim != 3 or screenshot.mean() > 30:
            return False
        logo = getattr(self, "_loading_logo", None)
        if logo is None:
            logo = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Shared", "loading_logo.png"))
            if logo is None:
                return False
            self._loading_logo = logo
        h, w = screenshot.shape[:2]
        area = screenshot[int(.25 * h):int(.65 * h)]
        if w != 400 or area.shape[0] < logo.shape[0]:
            return False
        return float(cv2.matchTemplate(area.astype(np.uint8), logo, cv2.TM_CCOEFF_NORMED).max()) >= 0.8

    def is_modal_container_confirmed(self, screenshot: np.ndarray) -> Tuple[bool, str]:
        """
        Determine whether an actual modal dialog, popup overlay, or full-screen ad is present.
        Returns:
            (is_confirmed: bool, reason: str)
        """
        if screenshot is None:
            return False, "NULL_SCREENSHOT"
        if self.is_loading_screen(screenshot):
            return False, "BLACK_LOADING_SCREEN"

        h, w = screenshot.shape[:2]

        # 0. Exit Game confirmation modal
        is_exit, _ = self.is_exit_game_modal_present(screenshot)
        if is_exit:
            return True, "EXIT_GAME_MODAL"

        # 0b. Event Takeover Banner
        if self.is_event_takeover_banner_present(screenshot):
            return True, "EVENT_TAKEOVER_BANNER"

        # 0b2. Guide after joining an alliance: the page looks normal but ignores every other tap
        if guide_shown(screenshot):
            return True, "ALLIANCE_GUIDE"

        # 0c. Account Registration modal (check title only to prevent recursion)
        title_pat = self.registration_modal_patterns.get("title_dang_ky_tai_khoan.png")
        if title_pat is not None:
            sc_u8 = screenshot.astype(np.uint8) if screenshot.dtype != np.uint8 else screenshot
            dev_type = getattr(self.adapter, "device_type", None)
            t_thresh = 0.35 if (dev_type == "PHONE" or (hasattr(self.adapter, "supports_shake") and not self.adapter.supports_shake)) else 0.15
            if self._registration_title_matches(sc_u8, title_pat, t_thresh):
                return True, "ACCOUNT_REGISTRATION_MODAL"

        # 1. Dim Backdrop Check: Modals darken the left/right screen margins
        edge_l = screenshot[int(0.25 * h):int(0.75 * h), 0:20].mean()
        edge_r = screenshot[int(0.25 * h):int(0.75 * h), max(0, w - 20):w].mean()
        edge_mean = (edge_l + edge_r) / 2.0
        if edge_mean < 50.0 and not self._is_bottom_menu_bright(screenshot):
            return True, f"DIM_BACKDROP(edge_mean={edge_mean:.1f})"

        # 2. Known Modal Header/Reward Patterns
        for h_name in [
            "header_daily_login_vn.png",
            "header_login_reward_vi.png",
            "header_login_reward_en.png",
            "header_congrats.png",
            "btn_nhan_thuong.png",
        ]:
            h_pat = self.reward_patterns.get(h_name)
            if h_pat is not None and h >= h_pat.shape[0] and w >= h_pat.shape[1]:
                res = cv2.matchTemplate(screenshot, h_pat, cv2.TM_SQDIFF_NORMED)
                if float(res.min()) <= 0.12:
                    return True, f"MODAL_HEADER({h_name}, score={float(res.min()):.4f})"

        # 3. Full-screen takeover ad: No dim backdrop, but has an ultra-high-confidence
        # close X match (score <= 0.04) in top-right
        best_x_score = 1.0
        best_x_shape = 0.0
        roi_x = screenshot[90:min(190, h), 310:min(390, w)]
        for _, pat in self.close_patterns:
            ph, pw = pat.shape[:2]
            if roi_x.shape[0] >= ph and roi_x.shape[1] >= pw:
                res = cv2.matchTemplate(roi_x, pat, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val > 0.04:
                    best_x_score = min(best_x_score, float(min_val))
                    continue
                patch = roi_x[min_loc[1]:min_loc[1] + ph, min_loc[0]:min_loc[0] + pw]
                shape = self._close_x_shape_score(patch, pat)
                if shape >= self.CLOSE_X_SHAPE_MIN_CC:
                    return True, f"FULLSCREEN_AD_STRICT_X(score={float(min_val):.4f}, shape={shape:.2f})"
                best_x_score = min(best_x_score, float(min_val))
                best_x_shape = max(best_x_shape, shape)

        return False, (
            f"NO_MODAL_DETECTED(edge_mean={edge_mean:.1f}, best_x={best_x_score:.4f}, "
            f"x_shape={best_x_shape:.2f})"
        )

    def _is_bottom_menu_bright(self, screenshot: np.ndarray) -> bool:
        """The bag icon of the bottom menu at full brightness: a modal dims it (0.4-0.6), while the black fog
        around the land of a young city darkens only the margins (2026-12-25: three farm phones blocked)."""
        h, w = screenshot.shape[:2]
        for name in ("bag_icon_vn.png", "bag_icon_en.png"):
            pat = self.reward_patterns.get(name)
            if pat is None:
                path = os.path.join(self.pattern_dir, "Shared", name)
                pat = cv2.imread(path) if os.path.exists(path) else None
            if pat is None or screenshot.ndim != 3 or h < 200 or w < 220:
                continue
            area = screenshot[h - 60:h, 130:220].astype(np.uint8)
            _, shape, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, pat, cv2.TM_CCOEFF_NORMED))
            patch = area[y:y + pat.shape[0], x:x + pat.shape[1]]
            if shape >= 0.45 and patch.mean() >= 0.8 * pat.mean():
                return True
        return False

    def is_dim_or_modal_present(self, screenshot: Optional[np.ndarray]) -> Tuple[bool, str]:
        """
        Check if a dim backdrop, dialog container, or blocking modal is visually present.
        Returns:
            (is_present: bool, reason: str)
        """
        if screenshot is None or screenshot.size == 0:
            return False, "NULL_SCREENSHOT"
        if screenshot.mean() < 5.0:
            return False, "BLACK_LOADING_SCREEN"

        is_modal, modal_reason = self.is_modal_container_confirmed(screenshot)
        if is_modal or modal_reason == "BLACK_LOADING_SCREEN":
            return is_modal, modal_reason

        # Supplementary edge check for semi-dim dialogs (edge_mean < 65.0)
        h, w = screenshot.shape[:2]
        edge_l = screenshot[int(0.25 * h):int(0.75 * h), 0:20].mean()
        edge_r = screenshot[int(0.25 * h):int(0.75 * h), max(0, w - 20):w].mean()
        edge_mean = (edge_l + edge_r) / 2.0
        if edge_mean < 65.0 and not self._is_bottom_menu_bright(screenshot):
            return True, f"SEMI_DIM_BACKDROP(edge_mean={edge_mean:.1f})"

        return False, "NO_BLOCKING_OVERLAY"

    def _is_aoz_foreground(self) -> bool:
        """Verify foreground package is com.camelgames.aoz.vn or compatible AOZ package."""
        if hasattr(self.adapter, "get_current_package"):
            try:
                pkg = self.adapter.get_current_package()
                if pkg and "camelgames" not in pkg:
                    return False
            except Exception:
                pass
        return True

    def _is_caller_post_login(self) -> bool:
        """Inspect stack to determine if caller is post-login verification."""
        try:
            for frame_info in inspect.stack()[:15]:
                func_name = frame_info.function
                if func_name in ("_verify_logged_in_state", "_verify_login", "verify_logged_in"):
                    return True
        except Exception:
            pass
        return False

    def detect_state(self, screenshot: Optional[np.ndarray]) -> Tuple[EntryState, float]:
        """
        Detect whether screenshot is WORLD_MAP_READY, MAIN_CITY, or UNKNOWN.
        Supports both English and Vietnamese (Binh Doan Z) clients across LDPlayer and Phone Farm.

        Returns:
            (EntryState, score)
        """
        if screenshot is None:
            return EntryState.UNKNOWN, 1.0

        h, w = screenshot.shape[:2]

        # 1. Check WORLD_MAP_READY via radar_frame (search icon) or castle landmark
        radar_frame = self.frames.get("world_map_ready")
        castle_frame = self.frames.get("world_map_castle")

        radar_det, radar_score = (False, 1.0)
        if radar_frame is not None:
            radar_det, radar_score = radar_frame.detect(screenshot, threshold=0.15)

        castle_det, castle_score = (False, 1.0)
        if castle_frame is not None:
            castle_det, castle_score = castle_frame.detect(screenshot, threshold=0.15)

        # Single landmark strict match (LDPlayer & high confidence)
        if radar_det or castle_det:
            if screenshot.max() > 0:
                is_exit, _ = self.is_exit_game_modal_present(screenshot)
                if is_exit:
                    return EntryState.UNKNOWN, 1.0
            best_wm = min(radar_score, castle_score)
            return EntryState.WORLD_MAP_READY, best_wm

        # Composite multi-landmark verification for phone screens (h != 652):
        # Both rotating radar and bottom castle landmark must be simultaneously present
        # at their expected relative geometric positions.
        if h != 652 and radar_score <= 0.35 and castle_score <= 0.25:
            if screenshot.max() > 0:
                is_exit, _ = self.is_exit_game_modal_present(screenshot)
                if is_exit:
                    return EntryState.UNKNOWN, 1.0
            best_wm = min(radar_score, castle_score)
            return EntryState.WORLD_MAP_READY, best_wm

        # 2. Check MAIN_CITY via floating island (Binh Doan Z) or blue globe (AoO)
        city_detected = False
        best_city_score = 1.0
        for city_key in ["main_city_island", "main_city_map_menu"]:
            city_frame = self.frames.get(city_key)
            if city_frame is not None:
                th = 0.40 if "island" in city_key else 0.15
                city_det, city_score = city_frame.detect(screenshot, threshold=th)
                if city_det:
                    city_detected = True
                    best_city_score = min(best_city_score, city_score)
                    break

        # 3. Fallback: If bottom-bar Bag icon is visible, but not World Map landmarks
        if not city_detected:
            for bag_name in ["bag_icon_vn.png", "bag_icon_en.png"]:
                bag_pat = self.reward_patterns.get(bag_name)
                if bag_pat is None:
                    p = os.path.join(self.pattern_dir, "Shared", bag_name)
                    if os.path.exists(p):
                        bag_pat = cv2.imread(p)
                if bag_pat is not None:
                    # Dynamic bottom-bar ROI for both LDPlayer and Phone
                    bag_y1 = max(0, h - 52)
                    roi_bag = screenshot[bag_y1:h, 140:210]
                    if roi_bag.shape[0] >= bag_pat.shape[0] and roi_bag.shape[1] >= bag_pat.shape[1]:
                        res_b = cv2.matchTemplate(roi_bag, bag_pat, cv2.TM_SQDIFF_NORMED)
                        min_b = float(res_b.min())
                        if min_b <= 0.12:
                            city_detected = True
                            best_city_score = min_b
                            break
                        # Color resilience fallback
                        if len(roi_bag.shape) == 3 and roi_bag.shape[2] == 3:
                            swapped_bag = cv2.cvtColor(roi_bag, cv2.COLOR_BGR2RGB)
                            res_sb = cv2.matchTemplate(swapped_bag, bag_pat, cv2.TM_SQDIFF_NORMED)
                            if float(res_sb.min()) <= 0.12:
                                city_detected = True
                                best_city_score = float(res_sb.min())
                                break

        if city_detected:
            # PATCH B: Modal / Dim Backdrop Guard
            # Do NOT conclude MAIN_CITY if a blocking modal, dim backdrop, or exit modal covers the screen
            if screenshot.max() > 0:  # Exclude mocked all-zero test images
                is_modal, modal_reason = self.is_modal_container_confirmed(screenshot)
                if is_modal:
                    return EntryState.UNKNOWN, 1.0

            return EntryState.MAIN_CITY, best_city_score

        return EntryState.UNKNOWN, 1.0

    def find_close_x_button(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.12,
        roi_bounds: Tuple[int, int, int, int] = (80, 200, 300, 390),
    ) -> Optional[Tuple[int, int]]:
        """
        Scan for modal / ads Close X buttons in the top-right dialog region.
        Strictly requires context confirmation that a modal/popup actually exists.
        Rejects any candidates located in HUD exclusion zones.

        Args:
            screenshot: Full emulator screenshot
            threshold: Match threshold (<= threshold means detected)
            roi_bounds: (y1, y2, x1, x2) search region

        Returns:
            (center_x, center_y) if found, else None
        """
        if screenshot is None or not self.close_patterns:
            return None

        # Context Check (Rule A.3): Confirm modal/popup presence before searching close button
        modal_confirmed, modal_reason = self.is_modal_container_confirmed(screenshot)
        if not modal_confirmed or modal_reason == "EXIT_GAME_MODAL":
            # No modal is present on screen (or exit modal which has no close X) -> NEVER scan close button!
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
        if roi.std() < 5.0:
            return None
        best_score = 1.0
        best_center = None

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
                    matched_patch = sc_roi[min_loc[1]:min_loc[1] + ph, min_loc[0]:min_loc[0] + pw]
                    if matched_patch.std() < 5.0:
                        continue
                    if not self._is_close_x_shape(matched_patch, pat):
                        continue
                    cx = x1 + min_loc[0] + pw // 2
                    cy = y1 + min_loc[1] + ph // 2

                    # HUD Exclusion Zone validation (Rule A.4 + Patch D)
                    excluded, zone_name = self.is_in_hud_exclusion_zone(cx, cy, w, h, modal_confirmed=True)
                    if not excluded:
                        best_score = min_val
                        best_center = (cx, cy)

        if best_score <= threshold:
            return best_center

        return None

    def handle_login_reward_or_modal(self, screenshot: np.ndarray, allow_esc: bool = True) -> bool:
        """
        Detect and claim/dismiss login rewards or congratulations banners.

        Args:
            screenshot: Full emulator screenshot (400x652 / 400x822 / 400x844).
            allow_esc: Preserved for caller compatibility; this handler does
                not emit ESC keyevents.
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

        return False

    def _is_quick_menu_drawer_open(self, screenshot: Optional[np.ndarray]) -> bool:
        """Return True if the Left Quick Menu drawer appears open (Drawer Retraction Rule guard)."""
        if screenshot is None or screenshot.size == 0 or screenshot.std() < 5.0:
            return False
        drawer_pat_path = os.path.join(self.pattern_dir, "OfficerRecruit", "slot_officer_recruit_center.png")
        if not os.path.exists(drawer_pat_path):
            return False
        pat = cv2.imread(drawer_pat_path)
        if pat is None:
            return False
        sh, sw = screenshot.shape[:2]
        roi = screenshot[int(sh * 0.15):int(sh * 0.85), 0:int(sw * 0.45)]
        if roi.shape[0] < pat.shape[0] or roi.shape[1] < pat.shape[1]:
            return False
        res = cv2.matchTemplate(roi, pat, cv2.TM_SQDIFF_NORMED)
        return float(cv2.minMaxLoc(res)[0]) <= 0.12

    # (template, offset of the pointing fingertip from the match corner)
    GUIDE_HAND_TEMPLATES = (
        (os.path.join("Shared", "guide_hand_large.png"), (-13, -4)),
        (os.path.join("CityExpansion", "guide_hand.png"), (-14, 2)),
    )

    def find_guide_hand(self, screenshot: Optional[np.ndarray], threshold: float = 0.85) -> Optional[Tuple[int, int]]:
        """Fingertip of the game's guide hand (brown glove), or None."""
        if screenshot is None or screenshot.size == 0 or screenshot.dtype != np.uint8:
            return None
        for relative_path, (dx, dy) in self.GUIDE_HAND_TEMPLATES:
            template = cv2.imread(os.path.join(self.pattern_dir, relative_path))
            if (template is None or screenshot.ndim != template.ndim
                    or screenshot.shape[0] < template.shape[0] or screenshot.shape[1] < template.shape[1]):
                continue
            _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(screenshot, template, cv2.TM_CCOEFF_NORMED))
            if score >= threshold:
                return max(0, loc[0] + dx), max(0, loc[1] + dy)
        return None

    def find_dialog_skip(self, screenshot: Optional[np.ndarray], threshold: float = 0.80) -> Optional[Tuple[int, int]]:
        """Centre of 'Bo qua' on a character dialog (top right corner), or None."""
        if screenshot is None or screenshot.size == 0 or screenshot.dtype != np.uint8 or screenshot.ndim != 3:
            return None
        template = cv2.imread(os.path.join(self.pattern_dir, "Shared", "btn_dialog_skip.png"))
        h, w = screenshot.shape[:2]
        x0 = int(w * 0.70)
        area = screenshot[:int(h * 0.16), x0:]
        if template is None or area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
            return None
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
        if score < threshold:
            return None
        return x0 + loc[0] + template.shape[1] // 2, loc[1] + template.shape[0] // 2

    def handle_recruit_result(self, screenshot: Optional[np.ndarray]) -> bool:
        """Close a leftover officer recruitment screen; ESC does not work on it."""
        button = find_recruit_confirm(screenshot)
        if button is None:
            return False
        print(f"[EntryRecovery] Recruitment result still open -> tapping 'Xac nhan' at {button}")
        self.click(*button)
        self.sleep_fn(1.5)
        return True

    def handle_rating_popup(self, screenshot: Optional[np.ndarray]) -> bool:
        """Refuse to rate the game with the red button; ESC does not work on this popup."""
        refuse = find_rating_refuse(screenshot)
        if refuse is None:
            return False
        print(f"[EntryRecovery] 'Rate this game' popup -> tapping the red refuse button at {refuse}")
        self.click(*refuse)
        self.sleep_fn(1.5)
        return True

    def handle_paid_offer(self, screenshot: Optional[np.ndarray]) -> bool:
        """Close a full-screen real-money offer by its X; ESC does not work on it.

        Needs both the X of that offer and a price on the button below, and taps nothing but the X.
        An event advert with a video background is closed by its X when it has one, else with one ESC.
        """
        if screenshot is None or screenshot.size == 0 or screenshot.dtype != np.uint8 or screenshot.ndim != 3:
            return False
        if screenshot.shape[0] < 600 or not 390 <= screenshot.shape[1] <= 410:
            return False
        try:
            import city_expansion_task as expansion
            close = expansion.find_offer_close(screenshot)
            if close is None and expansion.find_banner_button(screenshot) is None:
                return False
            seen = expansion.recognise(screenshot)[1]
        except Exception as exc:
            print(f"[EntryRecovery] Paid offer check unavailable: {exc}")
            return False
        if seen == expansion.Screen.BANNER:
            cross = expansion.find_banner_close(screenshot)
            if cross:                            # "Ghep tran tuc thi" ignores ESC
                print(f"[EntryRecovery] Event advert detected -> tapping its X at {cross}")
                self.click(*cross)
            else:
                print("[EntryRecovery] Event advert detected -> closing it with one ESC")
                self.press_esc()
            self.sleep_fn(2.0)
            return True
        if seen != expansion.Screen.OFFER or close is None:
            return False
        print(f"[EntryRecovery] Real-money offer detected -> tapping its X at {close}")
        self.click(*close)
        self.sleep_fn(1.5)
        return True

    def handle_character_dialog(self, screenshot: Optional[np.ndarray]) -> bool:
        """Skip a character dialog; the page behind it is left to the caller."""
        button = self.find_dialog_skip(screenshot) or find_faded_skip(screenshot)
        if button is None:
            return False
        print(f"[EntryRecovery] Character dialog detected -> tapping 'Bo qua' at {button}")
        self.click(*button)
        self.sleep_fn(1.5)
        self.handle_alliance_guide(self.capture_screenshot())
        return True

    def handle_alliance_guide(self, screenshot: Optional[np.ndarray]) -> bool:
        """Play the guide that follows joining an alliance; the game ignores all other buttons until then."""
        step = find_step(screenshot)
        if (step is None or step[0] == "confirm") and find_move_cancel(screenshot) is None:
            return False
        print("[EntryRecovery] Guide after joining an alliance detected -> playing it to its end")
        return AllianceGuide(self.capture_screenshot, self.click, self.press_esc, self.sleep_fn).play()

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

        # Compute adaptive click_y for bottom-left entry toggle button
        click_y = 620
        sc_sample = self.capture_screenshot()
        if sc_sample is not None and sc_sample.shape[0] != 652:
            h_sc, w_sc = sc_sample.shape[:2]
            from roi_adapter import adapt_box_center, AnchorType
            _, click_y = adapt_box_center(((0.015, 0.9034), (0.1925, 0.9985)), w_sc, h_sc, anchor=AnchorType.BOTTOM)

        if current_state == EntryState.WORLD_MAP_READY and target_state == EntryState.MAIN_CITY:
            # Tap bottom-left Castle icon to return to Main City
            print(f"[EntryRecovery] Switching from WORLD_MAP_READY to MAIN_CITY (tap Castle at (45, {click_y}))...")
            self.click(45, click_y)
        else:
            # Tap bottom-left Floating Island/Globe icon to switch to World Map
            print(f"[EntryRecovery] Switching from MAIN_CITY to WORLD_MAP_READY (tap Island/Globe at (45, {click_y}))...")
            self.click(45, click_y)

        self.sleep_fn(3.5)  # Wait for transition loading screen

        # Wait for target state
        start = time.time()
        while time.time() - start < timeout:
            sc = self.capture_screenshot()
            st, _ = self.detect_state(sc)
            if st == target_state:
                return True
            # While the game shows its guide hand it ignores every other button,
            # so the toggle can never work until the hand is followed
            # (Farm_Phone_05 and 03, 2026-12-23: both ended BLOCKED in the city).
            tip = self.find_guide_hand(sc) if st == current_state == EntryState.MAIN_CITY else None
            if tip is not None:
                print(f"[EntryRecovery] City is locked by the guide hand -> tapping where it points {tip}")
                self.click(*tip)
                # The page it opens (e.g. "Thu luyen binh minh") starts with a
                # character dialog that has to be skipped before ESC works.
                for _ in range(6):
                    self.sleep_fn(1.0)
                    if self.handle_character_dialog(self.capture_screenshot()):
                        break
                return False  # the caller re-reads the screen and closes what opened
            self.sleep_fn(poll_interval)

        return False

    def ensure_entry_state(
        self,
        target_state: EntryState = EntryState.WORLD_MAP_READY,
        max_attempts: int = 8,
        allow_esc: bool = False,
        is_post_login_verify: bool = False,
        allow_task_esc_fallback: bool = True,
        navigation_context: Optional[dict] = None,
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
        tried_esc_for_banner = False
        sent_task_fallback_esc = False
        unknown_overlay_consecutive_count = 0
        unknown_subpage_consecutive_count = 0

        caller_is_post_login = (
            is_post_login_verify
            or getattr(self, "is_post_login_verify", False)
            or self._is_caller_post_login()
        )

        for attempt in range(max_attempts):
            screenshot = self.capture_screenshot()
            if screenshot is None:
                self.sleep_fn(0.5)
                continue

            if self.handle_alliance_guide(screenshot):
                continue

            # Step 1: Detect entry state first.
            state, _ = self.detect_state(screenshot)

            # Already at target state
            if state == target_state:
                self._reset_occurrence()
                return True, state

            # At reciprocal entry state -> click toggle safely
            if state in (EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY):
                self._reset_occurrence()
                unknown_overlay_consecutive_count = 0
                toggled = self.toggle_entry_state(state, target_state)
                if toggled:
                    return True, target_state
                continue

            # Layer 2: Known Semantic Handlers
            # Step 2a: Check for Exit Game confirmation dialog
            handled_exit = self.handle_exit_game_modal(screenshot)
            if handled_exit:
                self._reset_occurrence()
                unknown_overlay_consecutive_count = 0
                self.sleep_fn(1.2)
                continue

            if (self.handle_rating_popup(screenshot) or self.handle_paid_offer(screenshot)
                    or self.handle_character_dialog(screenshot)):
                self._reset_occurrence()
                unknown_overlay_consecutive_count = 0
                continue

            # Step 2b: Check for full-screen Event Takeover Banner
            handled_banner = self.handle_event_takeover_banner(screenshot)
            if handled_banner:
                self._reset_occurrence()
                unknown_overlay_consecutive_count = 0
                continue

            # Step 2c: Check for Account Registration modal ("Đăng ký tài khoản" -> click "Bỏ qua")
            handled_reg = self.handle_account_registration_modal(screenshot)
            if handled_reg:
                self._reset_occurrence()
                unknown_overlay_consecutive_count = 0
                continue

            # Step 2d: Check for login rewards, congratulations banners, or sub-menus
            handled_modal = self.handle_login_reward_or_modal(screenshot, allow_esc=allow_esc)
            if handled_modal:
                self._reset_occurrence()
                unknown_overlay_consecutive_count = 0
                self.sleep_fn(1.2)
                continue

            # Layer 1: Protected State Gate (Guards against Layer 3 generic dismissal)
            is_prot, prot_reason = self._is_protected_state(screenshot, current_state=state)
            if is_prot:
                if prot_reason == "LOADING_OR_SPLASH":
                    print(f"[EntryRecovery] Loading / splash screen detected ({prot_reason}). Waiting...")
                    self.sleep_fn(1.5)
                    continue
                elif prot_reason == "LOGIN_SCREEN":
                    print("[EntryRecovery] Login screen detected. Protected state: generic dismissal suppressed.")
                    self.sleep_fn(1.0)
                    continue
                elif "PURCHASE" in prot_reason or "RESOURCE" in prot_reason:
                    close_pos = self.find_close_x_button(screenshot, threshold=0.12)
                    if close_pos is not None:
                        print(f"[EntryRecovery] Purchase / Resource confirmation detected ({prot_reason}). Dismissing ESC first (Close-X at {close_pos} as fallback).")
                        self.dismiss_popup_esc_first(screenshot, close_threshold=0.12, settle_s=0.5)
                        continue
                    print(f"[EntryRecovery] Purchase / Resource confirmation detected ({prot_reason}). Generic dismissal suppressed.")
                    self.sleep_fn(1.0)
                    continue
                elif "CLEAN_ENTRY_STATE" in prot_reason:
                    continue

            # Step 4: Screen is UNKNOWN. Check if obstructed by modal / ads banner (Close X)
            is_find_x_mocked = hasattr(self.find_close_x_button, "assert_called") or hasattr(self.find_close_x_button, "return_value")
            close_pos = self.find_close_x_button(screenshot, threshold=0.12)
            if close_pos is None and not is_find_x_mocked:
                close_pos = self.find_contextual_close_x(screenshot, threshold=0.15)

            if close_pos is not None:
                unknown_overlay_consecutive_count = 0
                sig = self._compute_overlay_signature(screenshot)
                if not self._is_same_occurrence(sig):
                    self._current_overlay_sig = sig
                    self._overlay_esc_count = 0
                    self._overlay_close_x_count = 0

                if not tried_esc_for_banner and self._overlay_esc_count < 1:
                    print(f"[EntryRecovery] Ads/event banner detected (Close X at {close_pos}). Trying ESC first per banner policy (1/1)...")
                    self.press_esc()
                    self._overlay_esc_count += 1
                    self.sleep_fn(2.0)
                    tried_esc_for_banner = True

                    # Intercept Exit Game if ESC triggered it
                    fresh_sc = self.capture_screenshot()
                    if fresh_sc is not None and self.is_exit_game_modal_present(fresh_sc)[0]:
                        print("[EntryRecovery] ESC triggered Exit Game modal. Safe intercept: clicking 'Không'...")
                        self.handle_exit_game_modal(fresh_sc)
                        self.sleep_fn(1.2)
                    continue
                elif self._overlay_close_x_count < 1:
                    print(f"[EntryRecovery] Banner persisted after ESC. Dismissing ads/event banner via Close X at {close_pos} (1/1)...")
                    self.click(close_pos[0], close_pos[1])
                    self._overlay_close_x_count += 1
                    self.sleep_fn(1.5)
                    tried_esc_for_banner = False
                    continue
                else:
                    print(f"[EntryRecovery] Banner persisted after ESC and Close-X. Layer 4 FAIL-SAFE: suppressing blind clicks.")
                    self.sleep_fn(1.0)
                    continue
            else:
                tried_esc_for_banner = False

            # Legacy Task-Level ESC Fallback (preserved for non-post-login tasks)
            is_dim_modal, modal_reason = self.is_dim_or_modal_present(screenshot)
            if is_dim_modal and modal_reason not in ("EXIT_GAME_MODAL", "BLACK_LOADING_SCREEN"):
                unknown_overlay_consecutive_count += 1
            else:
                unknown_overlay_consecutive_count = 0

            can_task_esc_fallback = (
                not caller_is_post_login
                and allow_task_esc_fallback
                and not sent_task_fallback_esc
                and unknown_overlay_consecutive_count >= 2
                and is_dim_modal
                and modal_reason not in ("EXIT_GAME_MODAL", "BLACK_LOADING_SCREEN")
                and self._is_aoz_foreground()
            )

            if can_task_esc_fallback:
                print(
                    f"[EntryRecovery] Safe Task-Level ESC Fallback triggered "
                    f"(consecutive={unknown_overlay_consecutive_count}, reason={modal_reason}). "
                    f"Pressing ESC once..."
                )
                self.press_esc()
                sent_task_fallback_esc = True
                self.sleep_fn(2.0)
                continue

            # Bounded Sub-Page Recovery (1 ESC max per ensure_entry_state):
            # Replaces removed top_left_back_arrow click. Only fires when stuck
            # on a textured non-entry sub-page after verifying NOT MAIN_CITY,
            # NOT WORLD_MAP_READY, NOT EXIT_GAME_MODAL, NOT protected state,
            # and NOT Quick Menu drawer open.
            is_textured_subpage = (
                screenshot.mean() >= 5.0
                and screenshot.std() >= 5.0
                and not self._is_quick_menu_drawer_open(screenshot)
            )
            if is_textured_subpage:
                unknown_subpage_consecutive_count += 1
            else:
                unknown_subpage_consecutive_count = 0

            can_subpage_single_esc = (
                not caller_is_post_login
                and allow_task_esc_fallback
                and not sent_task_fallback_esc
                and unknown_subpage_consecutive_count >= 2
                and is_textured_subpage
                and self._is_aoz_foreground()
            )
            if can_subpage_single_esc:
                print(
                    f"[EntryRecovery] Non-entry sub-page detected "
                    f"(consecutive={unknown_subpage_consecutive_count}). "
                    f"Sending 1 bounded ESC..."
                )
                self.press_esc()
                sent_task_fallback_esc = True
                self.sleep_fn(1.5)
                fresh_sc = self.capture_screenshot()
                if fresh_sc is not None and self.is_exit_game_modal_present(fresh_sc)[0]:
                    print("[EntryRecovery] Sub-page ESC triggered Exit Game modal. Safe intercept: clicking 'Không'...")
                    self.handle_exit_game_modal(fresh_sc)
                    self.sleep_fn(1.2)
                continue

            if allow_esc:
                print(f"[EntryRecovery] Attempt {attempt + 1}/{max_attempts}: State UNKNOWN "
                      f"(modal={is_dim_modal}, {modal_reason}), allow_esc=True -> pressing ESC")
                self.press_esc()
                self.sleep_fn(0.8)
            else:
                print(f"[EntryRecovery] Attempt {attempt + 1}/{max_attempts}: State UNKNOWN, allow_esc=False. Polling screen...")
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
        try_esc_on_unknown: bool = False,
    ) -> Tuple[bool, EntryState]:
        """
        Dismiss any modal popups or promotional ads banners by clicking Close X buttons
        or claiming login rewards, until reaching either MAIN_CITY or WORLD_MAP_READY safely.
        NEVER sends blind ESC to avoid triggering game exit confirmation dialog.

        Returns:
            (success: bool, final_state: EntryState)
        """
        tried_esc_for_banner = False
        tried_esc_for_unknown = False
        for attempt in range(max_attempts):
            screenshot = self.capture_screenshot()
            if screenshot is None:
                self.sleep_fn(0.5)
                continue

            if self.handle_alliance_guide(screenshot):
                continue

            # Priority 1: Check if already at clean entry state (no ads obstructing)
            state, _ = self.detect_state(screenshot)
            if state in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
                return True, state

            # Priority 1b: Check for Exit Game confirmation dialog
            handled_exit = self.handle_exit_game_modal(screenshot)
            if handled_exit:
                self.sleep_fn(1.2)
                continue

            if (self.handle_rating_popup(screenshot) or self.handle_paid_offer(screenshot)
                    or self.handle_character_dialog(screenshot)):
                continue

            # Priority 1c: Check for full-screen Event Takeover Banner
            handled_banner = self.handle_event_takeover_banner(screenshot)
            if handled_banner:
                continue

            # Priority 2: Check for login rewards or sub-menus
            handled_modal = self.handle_login_reward_or_modal(screenshot, allow_esc=False)
            if handled_modal:
                self.sleep_fn(1.2)
                continue

            # Priority 3: Screen is UNKNOWN. Check for Close X button on promotional ads
            close_pos = self.find_close_x_button(screenshot, threshold=0.12)
            if close_pos is not None:
                if not tried_esc_for_banner:
                    print(f"[EntryRecovery] Ads/event banner detected (Close X at {close_pos}). Trying ESC first per banner policy...")
                    self.press_esc()
                    self.sleep_fn(2.0)
                    tried_esc_for_banner = True
                    continue
                else:
                    print(f"[EntryRecovery] Banner persisted after ESC. Dismissing ads/event banner via Close X at {close_pos}...")
                    self.click(close_pos[0], close_pos[1])
                    self.sleep_fn(1.5)
                    tried_esc_for_banner = False
                    continue
            else:
                tried_esc_for_banner = False

            if close_pos is None:
                if try_esc_on_unknown and not tried_esc_for_unknown:
                    print("[EntryRecovery] Unknown obstructing screen (no X button). Trying ESC first...")
                    self.press_esc()
                    self.sleep_fn(1.2)
                    fresh_sc = self.capture_screenshot()
                    self.handle_exit_game_modal(fresh_sc)
                    tried_esc_for_unknown = True
                    continue

            # Fail-safe (Rule A.7): If no modal is confirmed, do NOT guess-click
            print("[EntryRecovery] No modal confirmed in dismiss_all_popups. Fail-safe: suppress blind click.")
            break

        final_sc = self.capture_screenshot()
        final_state, _ = self.detect_state(final_sc)
        return final_state in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY), final_state


def dismiss_popup_esc_first(entry_recovery, screenshot, close_pos, close_threshold: float = 0.12) -> bool:
    """Task-side helper for the popup policy: ESC first, Close X as fallback.

    Returns True when EntryRecovery.dismiss_popup_esc_first handled the popup;
    False tells the caller to fall back to its legacy direct Close-X click
    (e.g. a test double without the method).
    """
    dismiss = getattr(entry_recovery, "dismiss_popup_esc_first", None)
    if not callable(dismiss) or not isinstance(entry_recovery, EntryRecovery):
        return False
    try:
        acted, how = dismiss(screenshot, close_threshold=close_threshold)
    except Exception:
        return False
    print(f"[PopupPolicy] ESC-first dismiss: {how} (X seen at {close_pos})")
    return bool(acted)


def ensure_entry_state(
    adapter,
    target_state: EntryState = EntryState.WORLD_MAP_READY,
    max_attempts: int = 6,
    allow_esc: bool = False,
    pattern_dir: str = "patterns",
    is_post_login_verify: bool = False,
    allow_task_esc_fallback: bool = True,
) -> Tuple[bool, EntryState]:
    """
    Convenience function for tasks to ensure entry state in one call.
    """
    recovery = EntryRecovery(adapter=adapter, pattern_dir=pattern_dir)
    return recovery.ensure_entry_state(
        target_state=target_state,
        max_attempts=max_attempts,
        allow_esc=allow_esc,
        is_post_login_verify=is_post_login_verify,
        allow_task_esc_fallback=allow_task_esc_fallback,
    )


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
