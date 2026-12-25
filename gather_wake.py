"""
When does each gather fleet come home? Pure rules behind the gather wake time.

The phone wakes for the FIRST fleet that is back (sent out again at once), not
for the last one. A fleet at the mine shows its real countdown. A fleet still
travelling uses the gather time the user typed, else UNREAD_GATHER_S. The way
home takes as long as the way out, which is remembered for every fleet.
"""

import re
from typing import Iterable, List, Optional, Sequence

UNREAD_GATHER_S = 4 * 3600      # user decision 2026-12-24: per fleet, when its time could not be read
ARRIVAL_WAIT_S = 180.0          # longest wait for fleets to reach their mines
HOME_BUFFER_S = 120.0
MERGE_WINDOW_S = 600.0          # wakes this close together become one, at the later time
REFILL_RETRY_S = 1800.0         # fleets missing: try again this much later ...
REFILL_RETRY_MAX = 2            # ... at most this many times in a row
DEFAULT_TRAVEL_S = 60
READ_TOLERANCE_S = 10           # OCR takes a few seconds, so the clock between two readings is not exact

TRAVELLING, GATHERING, RETURNING, OTHER = "TRAVELLING", "GATHERING", "RETURNING", "OTHER"

_ATTACK_RE = re.compile(r"\b[ce][o0]n[a-z]?\b", re.IGNORECASE)          # "Cong (Quay ve)"
_GATHER_RE = re.compile(r"th|ap\b|\btu|\buhu|anh|gather|collect", re.IGNORECASE)
_RETURN_RE = re.compile(r"quay|uay|return", re.IGNORECASE)
_AT_MINE_RE = re.compile(r"anh\b", re.IGNORECASE)                       # "(Tien hanh)"


def march_kind(row: dict) -> str:
    """State of one march bar; OTHER = not a gather march."""
    text = str(row.get("text") or "")
    if row.get("gathering"):
        return GATHERING
    if _ATTACK_RE.search(text):
        return OTHER
    if not _GATHER_RE.search(text):
        return OTHER
    if _RETURN_RE.search(text):
        return RETURNING
    return GATHERING if _AT_MINE_RE.search(text) else TRAVELLING


def confirm_rows(first: Sequence[dict], second: Sequence[dict], elapsed_s: float) -> List[dict]:
    """The second reading, keeping only countdowns that went down by the time between the two.

    A misread countdown ("09.38 28" taken for 9m38s) would wake the phone hours early.
    """
    earlier = [(march_kind(r), r["seconds"]) for r in first if r.get("seconds")]
    out = []
    for row in second:
        sec = row.get("seconds")
        ok = bool(sec) and any(k == march_kind(row) and abs(s - elapsed_s - sec) <= READ_TOLERANCE_S
                               for k, s in earlier)
        out.append({**row, "seconds": sec if ok else None})
    # A shorter second list was not unfolded completely: those fleets are still out.
    out += [{**r, "seconds": None} for r in first[len(second):] if march_kind(r) not in (OTHER, RETURNING)]
    return out


def _pair(rows, known, gap, limit_s):
    """Closest (row index, known index) pairs first; every row and every fleet once."""
    pairs = sorted((d, i, j) for i in rows for j in known for d in [gap(i, j)] if d is not None and d <= limit_s)
    out = {}
    for _, i, j in pairs:
        if i not in out and j not in out.values():
            out[i] = j
    return out


def trips_of(rows: Sequence[dict], now: float, known: Sequence[dict]) -> List[Optional[int]]:
    """One-way march time of the fleet in every row, None when unknown.

    known: fleets sent earlier, {"travel": s | None, "arrive_at": time | None, "ends_at": time | None}.
    A travelling fleet is recognised by its arrival, one at the mine by the end of its gathering.
    Rows left over take the longest trip left over, so the phone never wakes too early for them.
    """
    kinds = [march_kind(r) for r in rows]
    left_s = [r.get("seconds") for r in rows]
    fleets = [k for k in known if not (k.get("ends_at") and k["ends_at"] + (k.get("travel") or 0) + 60 < now)]

    def gap(field):
        return lambda i, j: abs(fleets[j][field] - (now + left_s[i])) if fleets[j].get(field) else None

    road = [i for i, k in enumerate(kinds) if k == TRAVELLING and left_s[i]]
    mine = [i for i, k in enumerate(kinds) if k == GATHERING and left_s[i]]
    match = _pair(road, [j for j, f in enumerate(fleets) if not f.get("ends_at")], gap("arrive_at"), 90)
    match.update(_pair(mine, [j for j, f in enumerate(fleets) if f.get("ends_at")], gap("ends_at"), 600))
    rest = [f["travel"] for j, f in enumerate(fleets) if j not in match.values() and f.get("travel")]
    out = []
    for i, kind in enumerate(kinds):
        trip = fleets[match[i]].get("travel") if i in match else None
        if trip is None and kind != OTHER:
            trip = max(rest, default=None)
        if kind == TRAVELLING and left_s[i]:
            trip = max(trip or 0, left_s[i])
        out.append(trip)
    return out


def fleets_seen(rows: Sequence[dict], now: float, trips: Sequence[Optional[int]]) -> List[dict]:
    """What to remember for the next cycle; fleets that are home drop out by themselves."""
    out = []
    for row, trip in zip(rows, trips):
        kind, sec = march_kind(row), row.get("seconds")
        if kind in (TRAVELLING, GATHERING):
            out.append({"travel": trip, "arrive_at": now + sec if sec and kind == TRAVELLING else None,
                        "ends_at": now + sec if sec and kind == GATHERING else None})
    return out


def return_times(rows: Sequence[dict], now: float, estimated_s: Optional[int],
                 trips: Sequence[Optional[int]]) -> List[float]:
    """Home-coming time of every gather fleet in the list, soonest first."""
    gather = estimated_s or UNREAD_GATHER_S
    times = []
    for row, trip in zip(rows, trips):
        kind, sec, trip = march_kind(row), row.get("seconds"), trip or DEFAULT_TRAVEL_S
        if kind == RETURNING:
            times.append(now + (sec or trip) + HOME_BUFFER_S)
        elif kind == GATHERING:
            times.append(now + (sec or UNREAD_GATHER_S) + trip + HOME_BUFFER_S)
        elif kind == TRAVELLING:
            times.append(now + (sec or trip) + gather + trip + HOME_BUFFER_S)
    return sorted(times)


def merge_wakes(times: Iterable[float], window_s: float = MERGE_WINDOW_S) -> Optional[float]:
    """Earliest time, moved to the latest one that follows it within the window."""
    times = sorted(times)
    return max(t for t in times if t - times[0] < window_s) if times else None


def arrival_pause(rows: Sequence[dict], left_s: float) -> Optional[float]:
    """Seconds to wait for the next fleet to reach its mine; None when waiting cannot help any more."""
    travelling = [r.get("seconds") for r in rows if march_kind(r) == TRAVELLING]
    if left_s <= 0 or not travelling:
        return None
    reachable = [s for s in travelling if s and s + 3 <= left_s]
    if reachable:
        return max(reachable) + 3
    return min(15.0, left_s) if any(not s for s in travelling) else None
