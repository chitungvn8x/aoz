"""monster_auto.py - Tu chon cap quai de moi xe deu thang (khong dung man hinh, chi co luat va so nho).

Moi xe danh cung mot cap L, xet theo xe yeu nhat (thuong la xe cuoi):
- Lan dau: L = cap cao nhat dang mo ma chien luc quai khong qua chien luc uoc tinh cua xe cuoi.
- Thu L+1 chi bang xe cuoi, khi luot gan nhat thang het va quan du manh; thua thi giu L va nho lai chien luc.
- Thua ngay tai L thi ha mot cap. Khong doc duoc ket qua thi giu cap cu, khong thu len.
"""
from __future__ import annotations

import json
import threading
import time
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from elite_monster import game_day

MAX_LEVEL = 35
# Do tren may that 2026-12-31 (Kiwi, Lime va Pear doc ra cung so).
SEED_POWERS = {1: 600, 2: 900, 3: 1500, 4: 2100, 5: 3600, 6: 4800, 7: 6400, 8: 12420, 9: 20520, 12: 44100, 13: 55100,
               14: 65500, 15: 84100, 16: 118800, 17: 133600, 18: 176900, 19: 214400, 20: 266700}
GROWTH = 1.35           # moi cap tren vung da do: quai tang nhieu nhat chung nay (do duoc 1,12-1,32)
TRY_RATIO = 0.85        # chien luc xe yeu nhat / quai de thu cap chua thua bao gio
RETRY_GAIN = 0.05       # da thua thi ty le phai hon luc thua chung nay
UNPROVEN_RATIO = 0.95   # cap chua thang lan nao: xe nao thap hon muc nay thi khong di
PROVEN_RATIO = 0.70     # duoi muc nay chua tran nao thang (thap nhat do duoc 0,74)
WON_SLACK = 0.02        # cap da thang: xe thap hon tran thang yeu nhat qua muc nay thi khong di

Entry = Dict[str, object]


@dataclass(frozen=True)
class Report:
    """Mot dong trong Thu > Tham hiem diet quai. level None = khong phai quai thuong."""
    level: Optional[int]
    won: bool
    age_s: float        # lam tron xuong: "3 phut truoc" = 180, "Moi day" = 0


class PowerTable:
    """Chien luc quai theo cap, dung chung cho moi tai khoan."""

    KEY = "monster_power_table"
    _lock = threading.Lock()

    def __init__(self, storage=None):
        self._storage = storage
        self._memory: Dict[int, int] = {}

    def _learned(self) -> Dict[int, int]:
        if self._storage is None:
            return dict(self._memory)
        return {int(k): int(v) for k, v in _load(self._storage, self.KEY).items()}

    def known(self) -> Dict[int, int]:
        return {**SEED_POWERS, **self._learned()}

    def power(self, level: int) -> float:
        """So da doc, khong co thi uoc tinh giua hai cap da biet; tren cung thi tinh du ra cho an toan."""
        known = self.known()
        if level in known:
            return float(known[level])
        low = max((k for k in known if k < level), default=None)
        high = min((k for k in known if k > level), default=None)
        if low is None:
            return float(known[high])
        if high is None:
            return known[low] * GROWTH ** (level - low)
        return known[low] * (known[high] / known[low]) ** ((level - low) / (high - low))

    def learn(self, level: int, power: int) -> bool:
        """Chi goi khi hai lan doc khop. Bo so khong hop voi cap duoi va cap tren."""
        if not (1 <= level <= MAX_LEVEL) or power <= 0:
            return False
        with self._lock:
            known = self.known()
            if known.get(level) == power:
                return False
            if any((k < level and v >= power) or (k > level and v <= power) for k, v in known.items()):
                print(f"[MonsterAuto] Bo qua chien luc doc duoc cua Lv.{level}: {power} (khong hop voi cac cap khac).")
                return False
            if self._storage is None:
                self._memory[level] = power
            else:
                self._storage.save_raw_setting(self.KEY, json.dumps({**self._learned(), level: power}))
        print(f"[MonsterAuto] Ghi chien luc quai Lv.{level}: {power}.")
        return True


def highest_level(power: float, limit: int, table: PowerTable) -> int:
    """Cap cao nhat <= limit ma chien luc quai khong qua *power*; it nhat la 1."""
    return max((lv for lv in range(1, min(limit, MAX_LEVEL) + 1) if table.power(lv) <= power), default=1)


def needed_ratio(entry: Entry, level: int) -> float:
    """Ty le chien luc xe yeu nhat / quai can co de thu *level*."""
    if entry.get("lost_level") == level and entry.get("lost_ratio"):
        return float(entry["lost_ratio"]) + RETRY_GAIN
    return TRY_RATIO


def floor_ratio(entry: Entry, level: int, table: PowerTable) -> float:
    """Ty le thap nhat de mot xe duoc di danh *level*.

    Thang mot lan khong co nghia xe yeu hon cung thang: Pear thang Lv.15 voi 0,91 nhung thua voi 0,80.
    """
    won, power = int(entry.get("won_level") or 0), entry.get("won_power")
    if level > won or not power:
        return UNPROVEN_RATIO
    return min(UNPROVEN_RATIO, max(PROVEN_RATIO, float(power) / table.power(won) - WON_SLACK))


def can_try(entry: Entry, level: int, table: PowerTable) -> bool:
    weak = entry.get("weak")
    return bool(weak) and round(float(weak) / table.power(level), 3) >= round(needed_ratio(entry, level), 3)


def plan_level(entry: Entry, limit: Optional[int], table: PowerTable, last_fleet: bool, day: str,
               mid_round: bool = False) -> Tuple[int, bool]:
    """(cap de danh, co phai chuyen thu khong). limit None = khong doc duoc cap dang mo.

    mid_round: xe truoc cua vong nay da di, ca vong danh cung mot cap.
    """
    level = int(entry["level"])
    if limit is None:
        return level, False
    weak = float(entry.get("weak") or 0)
    if entry.get("state") != "unknown" and not mid_round:
        # Cap vua mo ma xe yeu nhat da manh hon quai: khong can thu.
        while level + 1 <= min(limit, MAX_LEVEL) and weak >= table.power(level + 1):
            if (entry.get("lost_level") or MAX_LEVEL + 1) <= level + 1 and not can_try(entry, level + 1, table):
                break
            level += 1
    if level > limit:
        return max(1, limit), False
    if (last_fleet and level == entry["level"] and level + 1 <= min(limit, MAX_LEVEL) and entry.get("state") == "won"
            and entry.get("failed_day") != day and can_try(entry, level + 1, table)):
        return level + 1, True
    return level, False


def match_reports(sent: Sequence[dict], rows: Sequence[Optional[Report]],
                  now: float) -> Tuple[Optional[Dict[int, List[bool]]], bool]:
    """({cap: [thang/thua]} cua dung cac chuyen vua gui hoac None khi chua du, co bi mot hang che khong).

    rows: dong moi nhat truoc; None = dong bi che. Dong cu hon chuyen dau tien khong duoc tinh.
    """
    need = Counter(int(s["level"]) for s in sent)
    elapsed = now - min(float(s["at"]) for s in sent)
    found: Dict[int, List[bool]] = {}
    for row in rows:
        if not +need:
            break
        if row is None:
            return None, True
        if row.age_s > elapsed:
            break
        if row.level is not None and need[row.level] > 0:
            need[row.level] -= 1
            found.setdefault(row.level, []).append(row.won)
    return (None if +need else found), False


def apply_results(entry: Entry, sent: Sequence[dict], results: Optional[Dict[int, List[bool]]],
                  table: PowerTable, day: str, fleets: int = 1, running: Sequence[dict] = ()) -> Entry:
    """Ban ghi moi sau mot vong; results None = khong doc duoc ket qua.

    running: xe da gui ma chua danh xong; chua biet thang thua nhung chien luc thi da biet.
    """
    new = dict(entry)
    powers = [s["power"] for s in sent]
    if powers and all(powers):
        # Chua du mot vong thi chua chac co xe yeu nhat trong do: chi duoc ha, khong duoc nang.
        known = powers + [s["power"] for s in running if s["power"]]
        new["weak"] = min(known) if len(known) >= fleets else min([*known, new.get("weak") or known[0]])
    if results is None:
        new["state"] = "unknown"
        return new

    def lost_at(level: int, tried: bool) -> None:
        # Bao cao khong ghi xe nao: coi nhu cac xe yeu nhat thua, lay xe manh nhat trong so do.
        at = sorted(s["power"] for s in sent if s["level"] == level and bool(s.get("try")) == tried and s["power"])
        power = at[min(len(at), max(1, results[level].count(False))) - 1] if at else None
        new["lost_level"], new["lost_power"] = level, power
        new["lost_ratio"] = round(power / table.power(level), 3) if power else None

    normal = [s for s in sent if not s.get("try")]
    tried = next((s for s in sent if s.get("try")), None)
    lost = sorted({s["level"] for s in normal if not all(results[s["level"]])})
    if lost:
        lost_at(lost[0], False)
        new["level"] = max(1, lost[0] - 1)
        new["won_level"] = min(int(new.get("won_level") or 0), new["level"])
        new["state"] = "lost"
        return new
    if normal:
        top = max(s["level"] for s in normal)
        new["state"] = "won" if all(powers) else "unknown"
        if top >= int(new.get("won_level") or 0):
            at = [s["power"] for s in normal if s["level"] == top and s["power"]]
            if top == new.get("won_level") and new.get("won_power"):
                at.append(new["won_power"])
            new["won_level"], new["won_power"] = top, min(at) if at else None
    if tried is not None:
        if all(results[tried["level"]]):
            up = {**new, "level": tried["level"], "won_level": tried["level"], "won_power": tried["power"], "state": "won"}
            # Xe thu manh hon han (dang co titan) thang thi chua noi gi ve xe yeu nhat.
            if (new.get("weak") or 0) / table.power(tried["level"]) >= floor_ratio(up, tried["level"], table):
                new = up
        else:
            lost_at(tried["level"], True)
            new["failed_day"] = day
    if new.get("lost_level") and new["lost_level"] <= int(new.get("won_level") or 0):
        for key in ("lost_level", "lost_power", "lost_ratio"):
            new.pop(key, None)
    return new


class MonsterLedger:
    """So nho cua mot tai khoan: cap dang danh theo tung so xe, va cac chuyen chua doc ket qua."""

    PREFIX = "monster_auto:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self.clock = storage, f"{self.PREFIX}{account_id}", clock
        self._memory: dict = {}
        self.powers = PowerTable(storage)

    def _data(self) -> dict:
        return dict(self._memory) if self._storage is None else _load(self._storage, self._key)

    def _save(self, data: dict) -> None:
        if self._storage is None:
            self._memory = data
        else:
            self._storage.save_raw_setting(self._key, json.dumps(data))

    def clear(self) -> None:
        """Tai khoan doi sang thanh pho khac: cap da thang o thanh pho cu khong con dung."""
        self._save({})

    def day(self) -> str:
        return game_day(self.clock())

    def entry(self, fleets: int) -> Optional[Entry]:
        return self._data().get("fleets", {}).get(str(fleets))

    def last_level(self) -> Optional[int]:
        data = self._data()
        entry = data.get("fleets", {}).get(str(data.get("last")))
        return int(entry["level"]) if entry else None

    def won_level(self) -> int:
        return max((int(e.get("won_level") or 0) for e in self._data().get("fleets", {}).values()), default=0)

    def put(self, fleets: int, entry: Entry) -> None:
        data = self._data()
        data.setdefault("fleets", {})[str(fleets)] = entry
        data["last"] = fleets
        self._save(data)

    def march_limit(self) -> Optional[int]:
        """So xe toi da game cho xuat, da gap hom nay; mai thu lai vi Xuong xe hoac VIP co the da nang."""
        found = self._data().get("marches") or {}
        return int(found["count"]) if found.get("day") == self.day() else None

    def put_march_limit(self, count: int, fleets_now: int) -> None:
        """Cac chuyen dang cho va cap vua tinh theo so xe cai dat duoc chuyen sang so xe that."""
        data = self._data()
        data["marches"] = {"count": count, "day": self.day()}
        fleets = data.setdefault("fleets", {})
        for s in data.get("pending") or []:
            planned = fleets.get(str(s["fleets"]))
            if planned and str(fleets_now) not in fleets:
                fleets[str(fleets_now)] = dict(planned)
            s["fleets"] = fleets_now
        self._save(data)

    def pending(self) -> List[dict]:
        return list(self._data().get("pending") or [])

    def add_sent(self, fleets: int, level: int, power: Optional[int], tried: bool) -> None:
        data = self._data()
        data["pending"] = [s for s in data.get("pending") or [] if s["fleets"] == fleets] + [
            {"fleets": fleets, "level": level, "power": power, "try": tried, "at": self.clock()}]
        data["last"] = fleets
        self._save(data)

    def settle(self, rows: Optional[Sequence[Optional[Report]]], final: bool) -> bool:
        """Tinh ket qua cua cac chuyen dang cho. final=False: chuyen chua danh xong thi de lan sau doc."""
        data = self._data()
        sent = data.get("pending") or []
        if not sent:
            return True
        fleets = int(sent[0]["fleets"])
        results, running = None, []
        for count in range(len(sent), 0 if final else max(0, len(sent) - fleets), -1):
            # Vai xe gui sau cung co the con dang tren duong.
            results = match_reports(sent[:count], rows, self.clock())[0] if rows else None
            if results is not None or final:
                sent, running = sent[:count], sent[count:]
                break
        if results is None and not final:
            return False
        key = str(fleets)
        entry = data.get("fleets", {}).get(key)
        if entry is not None:
            data["fleets"][key] = new = apply_results(entry, sent, results, self.powers, self.day(), fleets, running)
            print(f"[MonsterAuto] {key} xe: ket qua {results} -> {new}")
        data["pending"] = running
        self._save(data)
        return results is not None

    def describe(self) -> str:
        """Mot dong tieng Viet cho giao dien; "" khi chua co gi."""
        data = self._data()
        entry = data.get("fleets", {}).get(str(data.get("last")))
        if not entry:
            return ""
        level = int(entry["level"])
        text = f"Đang đánh Lv.{level} với {data['last']} xe"
        if level >= MAX_LEVEL:
            return text
        if entry.get("state") == "unknown":
            return f"{text}; lượt trước chưa đọc được kết quả nên giữ nguyên cấp"
        if not can_try(entry, level + 1, self.powers):
            return f"{text}; Lv.{level + 1} cần thêm quân"
        if entry.get("failed_day") == self.day():
            return f"{text}; hôm nay đã thử Lv.{level + 1} và thua"
        return f"{text}; sắp thử Lv.{level + 1}"


class AutoLevel:
    """Quyet dinh cua mot luot danh quai; monster_task lo phan man hinh."""

    def __init__(self, ledger: Optional[MonsterLedger], fallback_level: int):
        self.ledger = ledger or MonsterLedger(None, "")
        self.powers = self.ledger.powers
        self.fallback = fallback_level
        self.fleets = 1
        self.level: Optional[int] = None     # cap cua chuyen dang chuan bi
        self.tried = False
        self.limit: Optional[int] = None
        self.round_read = False              # da doc ket qua vong dau cua luot nay
        self._forced: Optional[int] = None   # cap chon lai cho chuyen dang chuan bi
        self._cap: Optional[int] = None      # the quai hien "Tim nhanh": cap cao nhat dang mo
        self._power: Optional[int] = None
        self._ceiling: Optional[int] = None  # khong tim thay quai o cap cao hon
        self._missed = 0
        self._sent = 0                       # so chuyen da gui luot nay
        self._read_at = 7                    # so chuyen cho doc thi mo Thu giua luot

    def last_of_round(self, fleets: int) -> bool:
        return self._sent % max(1, fleets) == max(1, fleets) - 1

    @property
    def entry(self) -> Optional[Entry]:
        return self.ledger.entry(self.fleets)

    def plausible_limit(self, limit: Optional[int]) -> Optional[int]:
        """Cap da thang roi thi chac chan dang mo: so nho hon la doc sai."""
        return limit if limit is not None and max(1, self.ledger.won_level()) <= limit <= MAX_LEVEL else None

    def pick(self, limit: Optional[int], fleets: int, last_fleet: bool) -> int:
        """Cap can tim cho chuyen sap gui."""
        self.fleets = max(1, fleets)
        self.limit = self.plausible_limit(limit)
        won = self.ledger.won_level()
        if won:
            # Thang cap nao thi cap ke tiep mo: van biet duoc khi doc chu khong ra. Sai thi the quai hien "Tim nhanh".
            self.limit = min(MAX_LEVEL, max(self.limit or 0, won + 1))
        if self._cap is not None:
            self.limit = min(self._cap, self.limit or self._cap)
        self.tried = False
        entry = self.entry
        if self._forced is not None:
            level = self._forced
        elif entry is not None:
            # Chuyen thu truoc chua doc ket qua thi khong thu nua.
            last_fleet = last_fleet and not any(s.get("try") for s in self.ledger.pending())
            level, self.tried = plan_level(entry, self.limit, self.powers, last_fleet, self.ledger.day(),
                                           mid_round=self._sent % self.fleets != 0)
        elif self.limit is None:
            level = self.fallback
        else:
            level = self.ledger.last_level() or self.limit
        self.level = max(1, min(level, self.limit or MAX_LEVEL, self._ceiling or MAX_LEVEL))
        self.tried = self.tried and self.level == level
        print(f"[MonsterAuto] {self.fleets} xe, cap dang mo {self.limit}: danh Lv.{self.level}"
              f"{' (thu)' if self.tried else ''}.")
        return self.level

    def locked(self, open_level: int) -> int:
        """The quai chi co nut "Tim nhanh": chua mo cap nay."""
        self._cap = self.limit = self.level = max(1, open_level)
        self.tried = False
        return self.level

    @property
    def needs_estimate(self) -> bool:
        return self.entry is None and self._forced is None

    def decide(self, card_level: int, power: Optional[int], estimate: Optional[int],
               monster_power: Optional[int]) -> Optional[int]:
        """None = xuat quan danh con quai nay; so khac = tim lai o cap do.

        power: chien luc xe nay; estimate: chien luc uoc tinh cua xe cuoi (chi dung lan dau).
        """
        self._power = power
        self.tried = self.tried and card_level == self.level
        monster = float(monster_power or self.powers.power(card_level))
        entry = self.entry
        if entry is None:
            if self._forced is not None:        # khong doc duoc chien luc: danh theo cap cai dat
                return None
            if power is None or estimate is None:
                self._forced = max(1, min(self.fallback, self.limit or card_level))
                print(f"[MonsterAuto] Khong doc duoc chien luc doi: danh Lv.{self._forced} theo cai dat, khong ghi so.")
                return None if card_level <= self._forced else self._forced
            level = highest_level(estimate, self.limit or card_level, self.powers)
            if level == card_level and monster > estimate:
                level = max(1, level - 1)
            level = min(level, self._ceiling or MAX_LEVEL)
            self.ledger.put(self.fleets, {"level": level, "weak": estimate, "state": "new"})
            print(f"[MonsterAuto] Lan dau voi {self.fleets} xe: xe cuoi khoang {estimate} -> chon Lv.{level}.")
            return self._go_or(level, card_level)
        ratio = None if power is None else power / monster
        if self.tried:
            if ratio is not None and round(ratio, 3) >= round(needed_ratio(entry, card_level), 3):
                return None
            self.tried = False
            print(f"[MonsterAuto] Khong thu Lv.{card_level}: ty le {ratio}. Quay lai Lv.{entry['level']}.")
            return self._go_or(int(entry["level"]), card_level)
        if ratio is None or ratio >= floor_ratio(entry, card_level, self.powers) or card_level <= 1:
            if card_level > entry["level"] and (ratio is not None):
                self.ledger.put(self.fleets, {**entry, "level": card_level})    # cap vua mo, xe manh hon quai
            return None if ratio is not None or card_level <= entry["level"] else self._go_or(int(entry["level"]), card_level)
        level = highest_level(power, card_level - 1, self.powers)
        if card_level <= entry["level"]:
            self.ledger.put(self.fleets, {**entry, "level": level, "weak": power})
        print(f"[MonsterAuto] Xe nay chi co {power}, quai Lv.{card_level} {monster:.0f}: xuong Lv.{level}.")
        return self._go_or(level, card_level)

    def _go_or(self, level: int, card_level: int) -> Optional[int]:
        if level == card_level:
            return None
        self._forced = level
        return level

    def sent(self, level: int) -> None:
        """Xe da ra ban do."""
        self._sent += 1
        if self.entry is not None:
            self.ledger.add_sent(self.fleets, level, self._power, self.tried and level == self.level)
        self._forced = self._cap = self._power = self._ceiling = None
        self._missed = 0
        self.tried = False

    def not_found(self) -> bool:
        """Khong thay quai cap nay: True neu nen tim tiep cho xe nay.

        Mui ten chi con quai chi hien vai giay, may chup cham co the lo mat: tim lai cung cap mot lan roi moi ha.
        """
        self._missed += 1
        if self._missed == 1:
            return True
        level = int(self.level or 1)
        base = int(self.entry["level"]) if self.entry else level
        self._ceiling = lower = max(1, base if level > base else level - 1)
        self._forced = min(self._forced, lower) if self._forced else None
        return lower < level and self._missed <= 4

    def march_limit_found(self, count: int, fleets: int) -> None:
        """Thanh pho xuat duoc it xe hon cai dat: doc ket qua xe da di roi tinh lai theo so xe that.

        count: tong so xe ngoai ban do; fleets: phan danh cho danh quai (tru xe thu thap).
        """
        self.ledger.put_march_limit(count, fleets)
        self.fleets = fleets
        self.round_read = False
        self._sent = 0

    def _may_rise(self) -> bool:
        """Cac chuyen chua doc ket qua co the dua cap len khong."""
        entry, sent = self.entry, self.ledger.pending()
        if entry is None:
            return False
        level = int(entry["level"])
        powers = [s["power"] for s in sent[:self.fleets]]
        if not all(powers) or any(s["level"] != level for s in sent) or level >= min(self.limit or level, MAX_LEVEL):
            return False
        ratio = min(powers) / self.powers.power(level + 1)
        return ratio >= 1 or (entry.get("failed_day") != self.ledger.day() and can_try(
            {**entry, "weak": min(powers)}, level + 1, self.powers))

    def should_read(self) -> bool:
        """Truoc chuyen tiep theo: doc ket qua sau vong dau (de ha cap ngay neu thua), khi co the len cap,
        hoac khi danh sach sap day."""
        waiting = len(self.ledger.pending())
        tries = [k for k, s in enumerate(self.ledger.pending()) if s.get("try")]
        if tries and waiting - tries[0] >= self.fleets:
            return True         # chuyen thu da danh xong: nhieu nhat fleets - 1 xe con ngoai duong
        if self.round_read and waiting >= 2 * self.fleets - 1 and self._may_rise():
            return True         # it nhat mot vong da danh xong
        if waiting >= self._read_at:
            self._read_at = waiting + 3
            return True
        if not self.round_read and waiting >= self.fleets:
            self.round_read = True
            return True
        return False


def _load(storage, key: str) -> dict:
    raw = storage.load_raw_setting(key)
    if not raw:
        return {}
    try:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
