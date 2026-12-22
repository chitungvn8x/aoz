"""
Troop shares for Gather when it starts while monster fleets are still out.

Every gather fleet should carry (all troops / number of gather fleets), but the
percentage typed on the formation screen applies to the troops in the city.
Monster fleets are taken as equal shares of all troops, so the share at home
follows from how many of them came back. Troop numbers are not read: they
include zombies and the fleet limit, which says nothing about the split.
"""

import re

_GATHER_ROW_RE = re.compile(r"thu|\btu.{0,4}ap|anh|gather|collect", re.IGNORECASE)
# A monster round trip takes minutes; a longer countdown is a gather march.
_LONG_MARCH_S = 1200
# Longest total wait of one Gather run for monster fleets.
MONSTER_WAIT_CEILING_S = 300.0


def is_gather_row(row: dict) -> bool:
    """True for a gather march in any state (OCR of the march bar is loose)."""
    return bool(row.get("gathering") or (row.get("seconds") or 0) > _LONG_MARCH_S
                or _GATHER_ROW_RE.search(row.get("text") or ""))


class GatherSharePlan:
    """monster_fleets = fleets the monster run split its troops into,
    pending = those still out, slots = gather fleets to send in total,
    free = march slots free right now."""

    def __init__(self, monster_fleets: int, pending: int, slots: int, free: int):
        self.monster_fleets = max(1, int(monster_fleets))
        self.pending = max(0, int(pending))
        self.slots = max(1, int(slots))
        self.free = max(0, int(free))
        self.sent = 0
        self.gave_up = False

    def home_share(self) -> float:
        back = max(0, self.monster_fleets - self.pending) / self.monster_fleets
        return max(0.0, back - self.sent / self.slots)

    def must_wait(self) -> bool:
        """No free slot, or not enough troops at home for a full share."""
        if self.pending <= 0 or self.gave_up:
            return False
        return self.free <= 0 or self.home_share() + 1e-6 < 1.0 / self.slots

    def percent(self) -> int:
        """Percentage of the troops in the city for the next fleet (100 = all)."""
        if self.pending <= 0:
            return round(100 / max(1, self.slots - self.sent))
        if self.gave_up:
            return round(100 / max(1, self.free))
        share = self.home_share()
        return 100 if share <= 0 else max(1, min(100, round(100.0 / self.slots / share)))

    def fleet_sent(self) -> None:
        self.sent += 1
        self.free = max(0, self.free - 1)

    def fleets_home(self, count: int) -> None:
        count = min(max(0, count), self.pending)
        self.pending -= count
        self.free += count
