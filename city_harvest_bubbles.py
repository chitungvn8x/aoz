"""
city_harvest_bubbles.py - Resource-bubble harvesting helpers for CityHarvestTask.

Physical phones cannot be shaken by software, so on Phone Farm the city is
harvested by tapping the floating resource bubbles instead. Live findings on
Phone 07 (2026-12-17):

  * Tapping ONE bubble collects every bubble of that resource type in the whole
    city (also bubbles that are off-screen / in the other resource region).
  * Bubbles only appear over production buildings, which sit in two regions
    reached from the canonical MAIN_ZONE camera (World Map -> City toggle).
  * A drag whose start point lands on a world icon (rifle, motorbike, bubble)
    is swallowed and the camera does not move; retrying with a shifted start
    point works.
  * The game can get stuck ignoring all world input (also real fingers) while
    UI buttons still work; a drag that never moves the camera exposes it.

All coordinates here are in the adapter's normalized space (the image returned
by ``adapter.capture_game_area()``; ``adapter.click``/``adapter.swipe`` use the
same space).
"""

from dataclasses import dataclass
import glob
import os
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

RESOURCE_TYPES: Tuple[str, ...] = ("food", "oil", "steel", "mineral")

# Camera routes from MAIN_ZONE, as (direction, distance in normalized px).
# Direction follows building_zones.json: LEFT = finger moves right-to-left.
REGION_ROUTES: Dict[str, Tuple[Tuple[str, int], ...]] = {
    # Central farms/oil + southern steel district (same path as ZONE_05_RESOURCE_A).
    "RESOURCE_A": (("LEFT", 260), ("LEFT", 90), ("UP", 300)),
    # North-east oil-well row above the park, near the river.
    # Same path as ZONE_06_RESOURCE_B (re-calibrated live 2026-12-17).
    "RESOURCE_B": (("UP", 150), ("LEFT", 180), ("LEFT", 180)),
    # The mineral mines, off-screen to the east of the RESOURCE_B view (same path as ZONE_09_MINERAL, S10+
    # 2026-12-26). It starts with the RESOURCE_B route, so coming from there needs no camera reset.
    "RESOURCE_MINERAL": (("UP", 150), ("LEFT", 180), ("LEFT", 180), ("LEFT", 180), ("LEFT", 90), ("UP", 90)),
}
DEFAULT_REGION_ORDER: Tuple[str, ...] = ("RESOURCE_A", "RESOURCE_B", "RESOURCE_MINERAL")
# What a region is visited for. A bubble of another type seen there is still collected.
REGION_TYPES: Dict[str, Tuple[str, ...]] = {
    "RESOURCE_A": ("food", "oil", "steel"),
    "RESOURCE_B": ("food", "oil", "steel"),
    "RESOURCE_MINERAL": ("mineral",),
}
MINERAL_HALL_LEVEL = 20                # Main Hall level that unlocks the mineral mines


@dataclass(frozen=True)
class BubbleMatch:
    resource: str
    x: float
    y: float
    score: float


def _box_contains(box: Tuple[float, float, float, float], x: float, y: float) -> bool:
    x0, y0, x1, y1 = box
    return x0 <= x <= x1 and y0 <= y <= y1


def ui_exclusion_boxes(width: int, height: int) -> List[Tuple[float, float, float, float]]:
    """HUD areas where a bubble-looking match must never be tapped.

    Measured on Phone 07 (400x844 normalized). Top elements are anchored to the
    top edge, bottom elements to the bottom edge, so the boxes follow other
    aspect ratios (e.g. Note10+ 400x822).
    """
    w, h = float(width), float(height)
    sx = w / 400.0
    return [
        (0, 0, w, 95),                       # resource / VIP top bar
        (250 * sx, 0, w, 250),               # event + offer icons cluster
        (0, 0, 55 * sx, h),                  # left HUD column
        (0, h - 174, 235 * sx, h - 119),     # green quest banner
        (340 * sx, h - 170, w, h - 120),     # commander avatar
        (0, h - 94, w, h),                   # chat + bottom navigation
    ]


class BubbleDetector:
    """Template-matches resource bubbles (inner icon of the round badge)."""

    def __init__(
        self,
        template_dir: str = os.path.join("patterns", "CityHarvest"),
        threshold: float = 0.80,
        scales: Sequence[float] = (0.9, 1.0, 1.1, 1.2),
        nms_px: float = 12.0,
        templates: Optional[Dict[str, List[np.ndarray]]] = None,
    ):
        self.threshold = threshold
        self.scales = tuple(scales)
        self.nms_px = nms_px
        self.templates: Dict[str, List[np.ndarray]] = (
            {k: list(v) for k, v in templates.items()} if templates is not None else self._load(template_dir)
        )

    @staticmethod
    def _load(template_dir: str) -> Dict[str, List[np.ndarray]]:
        out: Dict[str, List[np.ndarray]] = {}
        for path in sorted(glob.glob(os.path.join(template_dir, "bubble_*.png"))):
            parts = os.path.basename(path).split("_")
            if len(parts) < 3 or parts[1] not in RESOURCE_TYPES:
                continue
            img = cv2.imread(path, cv2.IMREAD_COLOR)
            if img is not None and img.size:
                out.setdefault(parts[1], []).append(img)
        return out

    @property
    def detectable_types(self) -> List[str]:
        return [t for t in RESOURCE_TYPES if self.templates.get(t)]

    def detect(self, screen: Optional[np.ndarray], types: Optional[Sequence[str]] = None,
               area: Tuple[float, float, float, float] = (0, 0, 1, 1)) -> Dict[str, List[BubbleMatch]]:
        """Return matches per resource type, best score first, HUD areas excluded.

        ``types`` and ``area`` (x0, y0, x1, y1 as fractions) limit the search: a whole screen takes 0.75 s.
        """
        result: Dict[str, List[BubbleMatch]] = {t: [] for t in self.detectable_types if types is None or t in types}
        if screen is None or getattr(screen, "size", 0) == 0:
            return result
        if screen.ndim == 2:
            screen = cv2.cvtColor(screen, cv2.COLOR_GRAY2BGR)
        sh, sw = screen.shape[:2]
        excluded = ui_exclusion_boxes(sw, sh)
        left, top = int(area[0] * sw), int(area[1] * sh)
        part = screen[top:int(area[3] * sh), left:int(area[2] * sw)]
        for rtype in result:
            raw: List[Tuple[float, float, float]] = []
            for tpl in self.templates[rtype]:
                for s in self.scales:
                    t = tpl if s == 1.0 else cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_LINEAR)
                    th, tw = t.shape[:2]
                    if th > part.shape[0] or tw > part.shape[1]:
                        continue
                    res = cv2.matchTemplate(part, t, cv2.TM_CCOEFF_NORMED)
                    ys, xs = np.where(res >= self.threshold)
                    for yy, xx in zip(ys, xs):
                        raw.append((float(res[yy, xx]), left + xx + tw / 2.0, top + yy + th / 2.0))
            raw.sort(key=lambda p: p[0], reverse=True)
            kept: List[BubbleMatch] = []
            for score, x, y in raw:
                if any(_box_contains(b, x, y) for b in excluded):
                    continue
                if all((x - k.x) ** 2 + (y - k.y) ** 2 > self.nms_px ** 2 for k in kept):
                    kept.append(BubbleMatch(rtype, x, y, score))
            result[rtype] = kept
        return result


class CityCamera:
    """Moves the city camera from MAIN_ZONE along a route, dodging swallowed drags."""

    def __init__(
        self,
        adapter,
        reset_fn: Callable[[], bool],
        sleep_fn: Callable[[float], None],
        move_threshold: float = 8.0,
        start_offsets: Sequence[int] = (0, -90, 90, -170, 170),
        drag_duration_ms: int = 480,
        settle_s: float = 1.0,
    ):
        self.adapter = adapter
        self.reset_fn = reset_fn
        self.sleep_fn = sleep_fn
        self.move_threshold = move_threshold
        self.start_offsets = tuple(start_offsets)
        self.drag_duration_ms = drag_duration_ms
        self.settle_s = settle_s
        self.last_diffs: List[float] = []

    def capture(self) -> Optional[np.ndarray]:
        return self.adapter.capture_game_area()

    @staticmethod
    def screen_change(a: Optional[np.ndarray], b: Optional[np.ndarray]) -> float:
        """Mean absolute difference of the map area (HUD rows trimmed)."""
        if a is None or b is None or a.shape != b.shape or a.size == 0:
            return float("inf")
        h = a.shape[0]
        top, bottom = int(h * 0.12), int(h * 0.88)
        return float(cv2.absdiff(a[top:bottom], b[top:bottom]).mean())

    def _swipe(self, x1: int, y1: int, x2: int, y2: int) -> None:
        try:
            self.adapter.swipe(x1, y1, x2, y2, duration_ms=self.drag_duration_ms)
        except TypeError:
            self.adapter.swipe(x1, y1, x2, y2)

    def drag(self, direction: str, distance: int) -> bool:
        """Drag the map; retry with shifted start points. True when the camera moved."""
        before = self.capture()
        if before is None:
            return False
        h_img, w_img = before.shape[:2]
        cx, cy = w_img // 2, int(h_img * 0.488)
        half = max(1, int(distance) // 2)
        direction = direction.upper()
        for off in self.start_offsets:
            if direction == "LEFT":
                s, e = (cx + half, cy + off), (cx - half, cy + off)
            elif direction == "RIGHT":
                s, e = (cx - half, cy + off), (cx + half, cy + off)
            elif direction == "UP":
                s, e = (cx + off // 2, cy + half), (cx + off // 2, cy - half)
            elif direction == "DOWN":
                s, e = (cx + off // 2, cy - half), (cx + off // 2, cy + half)
            else:
                raise ValueError(f"Unknown drag direction: {direction}")
            self._swipe(int(s[0]), int(s[1]), int(e[0]), int(e[1]))
            self.sleep_fn(self.settle_s)
            after = self.capture()
            diff = self.screen_change(before, after)
            self.last_diffs.append(diff)
            if diff >= self.move_threshold:
                return True
        return False

    def go_to_region(self, region: str, came_from: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        """Reset to MAIN_ZONE then follow the region route.

        ``came_from`` is the region the camera shows now; when its route is the start of this one only the
        remaining drags are made.

        Returns (ok, failure_kind) with failure_kind in
        {None, "RESET_FAILED", "CAMERA_STUCK", "UNKNOWN_REGION"}.
        """
        route = REGION_ROUTES.get(region)
        if route is None:
            return False, "UNKNOWN_REGION"
        done = REGION_ROUTES.get(came_from or "")
        if done and route[:len(done)] == done:
            route = route[len(done):]
        elif not self.reset_fn():
            return False, "RESET_FAILED"
        for direction, distance in route:
            if not self.drag(direction, distance):
                return False, "CAMERA_STUCK"
        return True, None
