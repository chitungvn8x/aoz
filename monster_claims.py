"""
Monster claims shared by every phone running in this process.

Cities of the farm stand close together, so two phones often find the same
monster. Only the first fleet gets it and the other one drives home for
nothing. A phone therefore claims the monster's map coordinates before it
attacks; another phone that finds the same monster searches again.

Gathering uses the same list for mines (MINE_CLAIMS).
"""

import re
import threading
import time
from typing import List, Optional, Tuple

import cv2
import numpy as np

Coords = Tuple[str, str]

# Search -> formation -> Set Out takes well under 2 minutes.
PENDING_TTL_S = 120.0
# Kept after Set Out until the fleet has reached the monster. Drives of up to
# 214 s were seen on the farm (2026-12-22).
DISPATCHED_TTL_S = 300.0
# Once the fleet has arrived the mine stays taken for hours, so a long hold is free.
MINE_DISPATCHED_TTL_S = 600.0

# "Tiếp tục" is pressed again this many times when the target found is already
# targeted by another phone; after that the search goes one level lower, and
# further down (one search per level) while that target is taken as well.
CLAIM_SEARCH_RETRIES = 3
CLAIM_MAX_LEVELS_LOWER = 5

# (x0, x1) of the X and Y numbers and distance of their row from the frame
# bottom, measured on 400 px wide phone frames (2026-12-20/21, Note10+).
_PANEL_LAYOUT = {"from_bottom": 208, "x": (136, 163), "y": (230, 257)}
_MAP_LAYOUT = {"from_bottom": 126, "x": (157, 184), "y": (210, 237)}
_ROW_HEIGHT = 22
# LDPlayer frames (400x652) use another layout that was never measured.
MIN_FRAME_HEIGHT = 780


def read_map_coords(screenshot, panel_open: bool, ocr_reader=None) -> Optional[Coords]:
    """Read "X 693  Y 585" from the coordinate bar; None when unreadable.

    The bar sits above the search panel while that is open (panel_open=True)
    and above the chat line otherwise (world map, monster card).
    """
    if not isinstance(screenshot, np.ndarray) or screenshot.ndim != 3:
        return None
    h, w = screenshot.shape[:2]
    if w != 400 or h < MIN_FRAME_HEIGHT:
        return None
    if ocr_reader is None:
        from gather_scheduler import get_easyocr_reader
        ocr_reader = get_easyocr_reader()
    if ocr_reader is None:
        return None
    from roi_adapter import get_viewport_insets
    layout = _PANEL_LAYOUT if panel_open else _MAP_LAYOUT
    y0 = h - get_viewport_insets(h)[1] - layout["from_bottom"]
    values = []
    for axis in ("x", "y"):
        x0, x1 = layout[axis]
        gray = cv2.cvtColor(screenshot[y0:y0 + _ROW_HEIGHT, x0:x1], cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
        try:
            text = "".join(str(t) for t in ocr_reader.readtext(gray, allowlist="0123456789", detail=0))
        except Exception as exc:
            print(f"[MonsterClaims] Coordinate OCR failed: {exc}")
            return None
        if not re.fullmatch(r"\d{2,4}", text):
            return None
        values.append(text)
    return values[0], values[1]


def _edits(a: str, b: str) -> int:
    """Edit distance; strings here have at most 4 characters."""
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


def same_monster(a: Coords, b: Coords) -> bool:
    """Equal coordinates, allowing one digit misread by the OCR."""
    return _edits(a[0], b[0]) + _edits(a[1], b[1]) <= 1


class MonsterClaimRegistry:
    """Thread-safe list of monsters currently targeted, one thread per phone."""

    def __init__(self, clock=time.monotonic, dispatched_ttl_s: float = DISPATCHED_TTL_S,
                 own_dispatches_block: bool = False):
        """own_dispatches_block: a fleet sent earlier by the same phone (another
        account on it) counts as a competitor too."""
        self._clock = clock
        self._dispatched_ttl_s = dispatched_ttl_s
        self._own_dispatches_block = own_dispatches_block
        self._lock = threading.Lock()
        self._claims: List[dict] = []

    def claim(self, owner: str, coords: Coords) -> bool:
        """Claim *coords* for *owner*; False when another phone holds it.

        Replaces the owner's previous claim that was not dispatched yet.
        """
        with self._lock:
            now = self._clock()
            self._claims = [c for c in self._claims if c["expires"] > now]
            if any((c["owner"] != owner or (self._own_dispatches_block and not c["pending"]))
                   and same_monster(c["coords"], coords) for c in self._claims):
                return False
            self._drop_pending(owner)
            self._claims.append({"owner": owner, "coords": coords, "pending": True,
                                 "expires": now + PENDING_TTL_S})
            return True

    def confirm(self, owner: str) -> None:
        """The fleet left: keep the claim while it drives to the monster."""
        with self._lock:
            for c in self._claims:
                if c["owner"] == owner and c["pending"]:
                    c["pending"] = False
                    c["expires"] = self._clock() + self._dispatched_ttl_s

    def release(self, owner: str) -> None:
        """No fleet was sent: free the monster for the other phones."""
        with self._lock:
            self._drop_pending(owner)

    def _drop_pending(self, owner: str) -> None:
        self._claims = [c for c in self._claims if not (c["owner"] == owner and c["pending"])]


MONSTER_CLAIMS = MonsterClaimRegistry()
MINE_CLAIMS = MonsterClaimRegistry(dispatched_ttl_s=MINE_DISPATCHED_TTL_S, own_dispatches_block=True)
