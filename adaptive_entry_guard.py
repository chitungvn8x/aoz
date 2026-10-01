"""
Adaptive Entry Guard — channel-order-tolerant entry detection wrapper.

Does NOT modify entry_recovery.py or pattern files. Opt-in for new tasks only.

Defect context: some user-cropped landmark patterns (e.g.
patterns/Gather/frame_main_city_map_menu.png) have B/R channels swapped relative
to the live BGR game capture, so a native-only TM_SQDIFF_NORMED match exceeds the
0.15 threshold even at the true state. Game capture and pattern files on disk
stay untouched (ground truth / user crops preserved). At detect time IN RAM ONLY
this guard tries two candidates — (1) pattern as-is, (2) pattern with B<->R
channels swapped (pattern[:, :, ::-1]) — and takes the better (lower SQDIFF)
score. The winning channel order is cached per frame instance so subsequent
detects run a single match.
"""

import time
from typing import Callable, Optional, Tuple

import cv2
import numpy as np

from entry_recovery import EntryRecovery, SimpleFrame

# Observed swapped score 0.1739 on true MAIN_CITY; native wrong-channel 0.3531;
# 0.20 admits swapped, rejects wrong-channel and non-entry screens.
ADAPTIVE_ENTRY_MATCH_THRESHOLD = 0.20


class AdaptiveSimpleFrame(SimpleFrame):
    """SimpleFrame that also tests a B<->R-swapped copy of the pattern (RAM only)."""

    def __init__(self, name: str, pattern_dir: str = "patterns/Gather"):
        super().__init__(name, pattern_dir=pattern_dir)
        self._init_adaptive()

    def _init_adaptive(self) -> None:
        # B<->R swap; G unchanged. .copy() materializes a contiguous array.
        if self.pattern is not None and getattr(self.pattern, "ndim", 0) == 3:
            self._pattern_swapped = self.pattern[:, :, ::-1].copy()
        else:
            self._pattern_swapped = None
        self._winner: Optional[str] = None  # None | "native" | "swapped"
        self.match_threshold: float = 0.15

    @classmethod
    def wrap(cls, frame: SimpleFrame) -> "AdaptiveSimpleFrame":
        """Adapt an already-loaded SimpleFrame, reusing its pattern/ref_box (no disk I/O)."""
        inst = cls.__new__(cls)
        inst.name = frame.name
        inst.pattern = frame.pattern
        inst.ref_box = frame.ref_box
        inst._init_adaptive()
        return inst

    def reset_winner(self) -> None:
        """Clear the cached channel-order winner (tests / forced re-evaluation)."""
        self._winner = None

    @staticmethod
    def _match(region: np.ndarray, pat: np.ndarray) -> float:
        """TM_SQDIFF_NORMED score between region and one pattern order."""
        res = cv2.matchTemplate(region, pat, cv2.TM_SQDIFF_NORMED)
        return float(res.min())

    def _crop_region(self, screenshot) -> Optional[np.ndarray]:
        """Crop ref_box region and resize to pattern size (same logic as SimpleFrame.detect)."""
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
        region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if region.size == 0:
            return None
        if region.shape[0] < self.pattern.shape[0] or region.shape[1] < self.pattern.shape[1]:
            try:
                region = cv2.resize(region, (max(self.pattern.shape[1], region.shape[1]), max(self.pattern.shape[0], region.shape[0])))
            except Exception:
                return None
        return region

    def detect(self, screenshot, threshold: Optional[float] = None) -> Tuple[bool, float]:
        """
        Detect with channel-order tolerance.

        First call: score native and swapped patterns, keep the lower score.
        The winner is cached ONLY when the chosen score <= effective threshold
        (successful detect); if both orders fail, _winner stays None so the next
        call re-evaluates BOTH orders (prevents winner-cache poisoning by e.g. a
        dark non-entry screenshot). Later successful calls: only the cached order
        is matched. Returns (score <= threshold, score).
        """
        if threshold is None:
            threshold = self.match_threshold
        if screenshot is None or self.pattern is None:
            return False, 1.0
        region = self._crop_region(screenshot)
        if region is None:
            return False, 1.0

        if self._winner == "native":
            score = self._match(region, self.pattern)
        elif self._winner == "swapped":
            score = self._match(region, self._pattern_swapped) if self._pattern_swapped is not None else 1.0
        else:
            # winner is None: always compute both until one succeeds.
            score_native = self._match(region, self.pattern)
            score_swapped = self._match(region, self._pattern_swapped) if self._pattern_swapped is not None else 1.0
            if score_swapped < score_native:
                score = score_swapped
                if score <= threshold:
                    self._winner = "swapped"
            else:
                score = score_native
                if score <= threshold:
                    self._winner = "native"
            return score <= threshold, score
        if score > threshold:
            # Cached order failed on this screenshot: clear so next call
            # re-evaluates both orders (fresh screenshot may match other order).
            self._winner = None
        return score <= threshold, score


class AdaptiveEntryRecovery(EntryRecovery):
    """
    EntryRecovery whose landmark frames are AdaptiveSimpleFrame (channel-order tolerant).

    detect_state / ensure_entry_state / toggle_entry_state are intentionally NOT
    overridden — inherited ESC / Close-X / bounded logic stays identical to the
    stable entry_recovery.EntryRecovery.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, frame in list(self.frames.items()):
            if frame is None:
                continue
            # Wrap already-loaded SimpleFrame: reuse pattern/ref_box, no re-read from disk.
            wrapped = AdaptiveSimpleFrame.wrap(frame)
            wrapped.match_threshold = ADAPTIVE_ENTRY_MATCH_THRESHOLD
            self.frames[name] = wrapped


def create_entry_recovery(
    adapter=None,
    capture_fn: Optional[Callable[[], np.ndarray]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    pattern_dir: str = "patterns",
) -> AdaptiveEntryRecovery:
    """Convenience factory for new tasks. Default pattern_dir matches EntryRecovery."""
    return AdaptiveEntryRecovery(
        adapter=adapter,
        capture_fn=capture_fn,
        sleep_fn=sleep_fn,
        pattern_dir=pattern_dir,
    )
