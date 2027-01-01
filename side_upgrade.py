"""side_upgrade.py - Viec phu cho doi xay khi cong trinh chinh (thuong la Chu thanh) thieu tai nguyen.

Nhom nao duoc nang la do nguoi dung chon (filler_buildings), theo thu tu: cac mo (tu Lv.5 tro len, toi khi game doi nang
Chu thanh) -> Doanh trai, Xuong co gioi (toi Lv.10) -> Xuong xe -> Khu dan cu.
Trong mot loai luon nang ban cap THAP nhat; moi lan chay chi mot cong trinh; khong dung ruong, tang toc hay vang.
Dieu kien nguoi dung duyet 2026-12-26:
  * loai tai nguyen cong trinh chinh dang DU  -> tru xong van phai du cho cong trinh chinh;
  * loai dang THIEU                            -> chi ton toi da 10% luong cong trinh chinh can;
  * thoi gian xay toi da 2 gio.
Doc bang khong chac thi bo qua cong trinh do.
"""
from __future__ import annotations

import logging
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

from build_clock import parse_clock
from screen_text import fold, read_text

logger = logging.getLogger(__name__)

RESOURCES = {"food": "lương thực", "oil": "dầu mỏ", "iron": "sắt", "rare": "đất hiếm"}
KINDS = (*RESOURCES, "hall")
_HERE = os.path.dirname(os.path.abspath(__file__))
_ICONS: Dict[str, np.ndarray] = {}


@dataclass(frozen=True)
class Row:
    """Mot dong dieu kien tren bang nang cap."""
    kind: str                    # food / oil / iron / rare, "hall", "other" (cong trinh khac), "?" (khong doc ro)
    met: bool                    # dau tich xanh; False: co nut Nhieu hon / Chuyen tiep
    have: Optional[int] = None
    need: Optional[int] = None


def _markers(img: np.ndarray) -> List[Tuple[int, Optional[bool]]]:
    """(y, dat) cua tung dong, tim theo ten dong o cot trai. dat = dau tich xanh la (True) / nut xanh duong (False);
    None khi khong thay ca hai, de noi goi biet la doc khong chac thay vi bo sot dong do."""
    h, w = img.shape[:2]
    top, bottom = h - 312, h - 111                       # bang neo theo day man hinh; duoi nua la quang cao the thang
    ink = (img[top:bottom, int(.10 * w):int(.24 * w)].max(axis=2) > 110).sum(axis=1) > 2
    ys = np.nonzero(ink)[0]
    if not len(ys):
        return []
    rows = []
    for part in np.split(ys, np.nonzero(np.diff(ys) > 12)[0] + 1):
        if len(part) < 5:                                # hat nhieu, khong phai chu
            continue
        y = top + int(round((part[0] + part[-1]) / 2))
        if y > bottom - 5:
            continue
        hsv = cv2.cvtColor(img[y - 13:y + 13], cv2.COLOR_BGR2HSV)
        tick = np.count_nonzero(cv2.inRange(hsv[:, int(.88 * w):int(.98 * w)], (35, 90, 90), (80, 255, 255)))
        blue = np.count_nonzero(cv2.inRange(hsv[:, int(.81 * w):int(.97 * w)], (95, 60, 60), (115, 255, 255)))
        button = blue > .35 * hsv.shape[0] * .16 * w
        rows.append((y, None if button == (tick >= 25) else tick >= 25))
    return rows


def _number(text: str) -> Optional[int]:
    """'1,098,097' -> 1098097. Dau phay doc sai cho thi bo: mot chu so roi mat van trong nhu so that."""
    text = re.sub(r"\s", "", text).replace(".", ",")
    return int(text.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})*", text) else None


def _icon(name: str) -> np.ndarray:
    if name not in _ICONS:
        image = cv2.imread(os.path.join(_HERE, "patterns", "SideUpgrade", f"{name}.png"))
        if image is None:
            raise FileNotFoundError(f"patterns/SideUpgrade/{name}.png")
        _ICONS[name] = image
    return _ICONS[name]


def _row_kind(img: np.ndarray, y: int) -> Tuple[str, float]:
    """Loai cua dong, nhin icon o mep trai (icon khong doi mau khi chu chuyen do)."""
    area = img[max(0, y - 17):y + 18, 6:46]
    scores = {name: float(cv2.matchTemplate(area, _icon(name), cv2.TM_CCOEFF_NORMED).max()) for name in KINDS}
    best = max(scores, key=scores.get)
    return (best, scores[best]) if scores[best] >= .75 else ("other", scores[best])


def _read_row(img: np.ndarray, y: int, met: Optional[bool]) -> Row:
    if met is None:
        return Row("?", False)
    kind = _row_kind(img, y)[0]
    if kind not in RESOURCES:
        if met and kind == "other":                      # vat pham (Huy chuong lanh tu...) cung nam o day: khong tieu cua nguoi dung
            text = " ".join(t for t, _ in read_text(img, (.40, (y - 14) / img.shape[0], .80, (y + 14) / img.shape[0]), 4).line_texts())
            return Row("other" if re.search(r"[Ll][vVyY]", text) else "?", met)
        return Row(kind, met)
    # Chu do tren nen toi: chi lay kenh do, keo gian tuong phan. Chu trang doc duoc cung cach.
    ink = img[y - 13:y + 13, 148:320, 2].astype(np.float32)
    strips = [cv2.merge([cv2.copyMakeBorder(np.clip((ink - low) * gain, 0, 255).astype(np.uint8), 8, 8, 12, 12, cv2.BORDER_REPLICATE)] * 3)
              for low, gain in ((60, 1.7), (90, 2.2))]
    sides = Counter(), Counter()                         # OCR hay rot mot nua cua dong, nen dem rieng tung ben dau /
    for scale in (4, 3, 5, 3.5, 6, 4.5, 7):
        for strip in strips:
            parts = " ".join(t for t, _ in read_text(strip, None, scale).line_texts()).split("/")
            if len(parts) != 2:
                continue
            for votes, value in zip(sides, map(_number, parts)):
                if value is not None and (votes is sides[0] or value % 10 == 0):      # gia trong game luon chan chuc
                    votes[value] += 1
            have, need = (_winner(votes) for votes in sides)
            if have is not None and need is not None and (have >= need) == met:       # phai khop voi dau tich / nut
                return Row(kind, met, have, need)
    need = _winner(sides[1])
    return Row("?", met) if need is None else Row(kind, met, None, need)


def _winner(votes: Counter) -> Optional[int]:
    top = votes.most_common(2)
    return top[0][0] if top and top[0][1] >= 2 and (len(top) == 1 or top[0][1] > top[1][1]) else None


def read_rows(img: np.ndarray) -> List[Row]:
    return [_read_row(img, y, met) for y, met in _markers(img)]
MINES = {"building_farm": "food", "building_oil_refinery": "oil", "building_steel_mill": "iron", "building_mineral_mine": "rare"}
MILITARY = ("building_camp", "building_workshop")
MILITARY_TARGET = 10                 # len Lv.10 la mo linh cap 4
# Nhom cong trinh nguoi dung chon trong cai dat (filler_buildings), theo thu tu uu tien.
GROUPS = {"mines": tuple(MINES), "troops": MILITARY, "garage": ("building_garage",), "houses": ("building_house",)}
DEFAULT_GROUPS = ("mines", "troops")
MINE_FLOOR = 5                       # mo da duoc nang mien phi toi Lv.5: khong the con ban nao thap hon
MAX_BUILD_S = 2 * 3600
MISSING_SHARE = .10
BUDGET_S = 600.0                     # tong thoi gian di tim
MAX_PICKS = 3                        # khong tim lai duoc ban thap nhat thi thu ban hop ke tiep, toi da chung nay lan
SKIP_KIND_S = 6 * 3600               # ca loai deu vuong dieu kien khong tu het duoc: bay lau moi mo ra xem lai
_LASTING = ("da Lv.", "can nang Chu thanh truoc", "xay ")      # ly do khong doi khi tai nguyen tang len


def main_need(img: np.ndarray) -> Optional[Tuple[Dict[str, int], List[str]]]:
    """(luong tai nguyen cong trinh tren bang can, cac loai dang thieu); None neu co dong doc khong chac."""
    marks = _markers(img)
    if all(met for _, met in marks):
        return {}, []
    rows = read_rows(img)
    if len(rows) >= 6 or any(r.kind == "?" for r in rows):     # du 6 dong thi co the con dong khuat ben duoi
        return None
    costs = [r for r in rows if r.kind in RESOURCES]
    return {r.kind: r.need for r in costs}, [r.kind for r in costs if not r.met]


def read_clock(img: np.ndarray) -> Optional[int]:
    """Thoi gian xay (giay) phia tren nut Nang cap. Rot mot nhom so thi gio chi ngan di, nen trong cac cach doc
    duoc xac nhan hai lan phai lay cach dai nhat."""
    from build_clock import _texts
    h, w = img.shape[:2]
    votes: Counter = Counter()

    def sure() -> Optional[int]:
        return max((v for v, n in votes.items() if n >= 2), default=None)

    def count(texts) -> None:
        votes.update(v for v in map(parse_clock, texts) if v is not None)

    u = w / 400
    for x0, x1, top, low in ((266, 360, 70, 50), (240, 380, 72, 48), (268, 356, 72, 46)):
        box = (x0 * u / w, 1 - top * u / h, x1 * u / w, 1 - low * u / h)
        count(" ".join(t for t, _ in read_text(img, box, scale).line_texts()) for scale in (4, 3, 5, 6))
    if sure() is None:                                   # cham hon nhung doc duoc chu Windows OCR bo qua
        for x0, x1, top, low in ((267, 361, 70, 48), (272, 352, 72, 46)):
            count(_texts(img, (x0 * u, h - top * u, x1 * u, h - low * u), None))
            if sure() is not None:
                break
    return sure()


def reject_reason(kind: str, level: Optional[int], rows: List[Row], seconds: Optional[int],
                  need: Dict[str, int]) -> Optional[str]:
    """None neu cong trinh nay duoc nang lam viec phu; nguoc lai la ly do."""
    if level is None:
        return "khong doc duoc cap"
    if kind in MILITARY and level >= MILITARY_TARGET:
        return f"da Lv.{level}"
    if not any(r.kind in RESOURCES for r in rows) or any(r.kind == "?" for r in rows):
        return "khong doc ro dieu kien"
    if any(r.kind == "hall" and not r.met for r in rows):
        return "can nang Chu thanh truoc"
    if any(r.kind == "other" and not r.met for r in rows):
        return "can cong trinh khac truoc"
    for r in rows:
        if r.kind not in RESOURCES:
            continue
        name = RESOURCES[r.kind]
        if not r.met:
            return f"chinh no thieu {name}"
        keep = need.get(r.kind)
        if keep is None:
            continue
        if r.have is None:
            return f"khong doc ro {name} dang co"
        if r.have >= keep:
            if r.have - r.need < keep:
                return f"ton {r.need} {name}, khong con du cho cong trinh chinh"
        elif r.need > MISSING_SHARE * keep:
            return f"ton {r.need} {name} dang thieu, qua 10%"
    if seconds is None:
        return "khong doc duoc thoi gian xay"
    if seconds > MAX_BUILD_S:
        return f"xay {seconds // 60} phut, qua 2 gio"
    return None


def title_is(title: str, kind: str) -> bool:
    """Ten tren bang dung la loai nay: giong no hon han moi loai khac. OCR doc 'Xuong co gioi' thanh 'Xtrdng co gidi'."""
    from building_upgrade_task import PANEL_TITLES
    text = re.sub(r"[^a-z]", "", fold(title))
    like = {key: SequenceMatcher(None, text, name.replace(" ", "")).ratio() for key, name in PANEL_TITLES.items()}
    return like[kind] >= .62 and like[kind] - max(v for k, v in like.items() if k != kind) >= .12


def wanted_groups(value: Any) -> Tuple[str, ...]:
    """Cac nhom duoc chon, theo thu tu uu tien. None (chua tung cai dat) = mac dinh; danh sach rong = khong nang thay gi."""
    if not isinstance(value, (list, tuple)):
        return DEFAULT_GROUPS
    return tuple(g for g in GROUPS if g in value)


def kinds_for(short: List[str], groups: Any = DEFAULT_GROUPS) -> List[str]:
    """Mo ra loai dang thieu truoc, roi cac mo khac, trai linh va xuong co gioi, Xuong xe, Khu dan cu."""
    kinds = [kind for group in GROUPS if group in groups for kind in GROUPS[group]]
    return sorted(kinds, key=lambda k: MINES.get(k) not in short)


@dataclass
class SideResult:
    building: Optional[str] = None
    level: Optional[int] = None
    done_at: Optional[float] = None
    searched: bool = False           # da xem het cac loai ma khong co cai nao hop


class _Copy(NamedTuple):
    level: int
    zone: str
    x: float
    y: float


def _task_class():
    from building_upgrade_task import BuildingUpgradeResult, BuildingUpgradeTask, read_panel_building
    from city_expansion_task import read_upgrade, read_upgrade_level

    class SideTask(BuildingUpgradeTask):
        """Task Xay dung, nhung moi bang mo ra deu phai qua reject_reason roi moi duoc nang.

        Lan dau (pick=None): xem het cac ban cung loai, chi nang ngay khi khong the co ban thap hon.
        Lan hai: di thang toi ban thap nhat da thay.
        """

        need: Dict[str, int] = {}
        pick: Optional[_Copy] = None
        floor = MINE_FLOOR                               # khong con ban nao thap hon cap nay: gap la nang ngay
        deadline = float("inf")
        note: Callable[[str], None] = staticmethod(lambda text: None)

        def prepare(self):
            self.fit: List[_Copy] = []
            self.refused: List[str] = []
            self.here: Tuple[str, float, float] = ("", 0.0, 0.0)
            self.chosen_level: Optional[int] = None
            if self.pick is not None:
                pick, scan = self.pick, self.scanner.scan_current_view
                self.navigator.get_zones_for_building = lambda key: [pick.zone]
                self.scanner.scan_current_view = lambda *a, **kw: sorted(
                    scan(*a, **kw), key=lambda c: np.hypot(c.norm_x - pick.x, c.norm_y - pick.y))
            return self

        def _check_cancellation(self, cancel_token=None):
            if self.chosen_level is None and time.time() > self.deadline and not self._cancelled:
                self.note("het thoi gian danh cho viec phu")
                self.cancel()
            return super()._check_cancellation(cancel_token)

        def _evaluate_candidate(self, cand, zone_id=None, cancel_token=None):
            self.here = (zone_id or "", cand.norm_x, cand.norm_y)
            return super()._evaluate_candidate(cand, zone_id=zone_id, cancel_token=cancel_token)

        def _resolve_dependencies(self, cancel_token=None, target_key=None):
            kind = self.config.target_building
            why, level = "khong doc duoc bang", None
            for attempt in range(3):                     # hieu ung sang co the che so trong giay lat
                if attempt:
                    self.sleep_fn(1.0)
                img = self._capture_screen()
                if img is None:
                    continue
                if not title_is(read_panel_building(img)[2], kind):
                    why = "ten tren bang khong dung loai"
                    continue
                level = read_upgrade_level(img)
                rows = read_rows(img)
                why = reject_reason(kind, level, rows, 0, self.need)
                if why is None and read_upgrade(img).upgrade is None:
                    why = "nut Nang cap bi khoa"
                if why is None:                          # doc gio cham, nen de sau cung
                    why = reject_reason(kind, level, rows, self._clock(img), self.need)
                if why is None or not why.startswith("khong doc"):
                    break
            label = f"{kind[9:]} Lv.{level if level is not None else '?'}"
            if why is not None:
                self.note(f"{label}: bo qua, {why}")
                self.refused.append(why)
                return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL        # nhanh nay dong bang ma khong bam gi
            copy = _Copy(level, *self.here)
            lowest = level <= self.floor if self.pick is None else level <= self.pick.level
            if not lowest:
                self.note(f"{label}: duoc, xem con ban nao thap hon khong")
                self.fit.append(copy)
                return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
            self.note(f"{label}: nang")
            self.chosen_level = level
            return BuildingUpgradeResult.SUCCESS

        def _clock(self, img):
            self._upgrade_clock_s = read_clock(img)
            return self._upgrade_clock_s


    return SideTask, BuildingUpgradeResult


def run_side_job(make_config: Callable[[], Any], adapter: Any, recovery: Any, sleep_fn: Callable[[float], None],
                 need: Dict[str, int], short: List[str], note: Callable[[str], None],
                 budget_s: float = BUDGET_S, stopped: Callable[[], None] = lambda: None,
                 memory: Optional[Dict[str, Dict[str, float]]] = None, groups: Any = DEFAULT_GROUPS,
                 quick: bool = False) -> SideResult:
    """Tim va nang MOT cong trinh phu. ``stopped`` duoc goi giua cac buoc, nem loi khi nguoi dung bam dung.

    ``quick`` (luot ghe ngan): nang ngay cong trinh dau tien dat dieu kien, khong di tim ban thap nhat.

    ``memory`` (rieng tung tai khoan, ham nay tu cap nhat) de lan sau khoi mo lai tung nha:
      floors  loai -> cap cua ban thap nhat nang duoc lan truoc. Cap chi tang, nen gap ban cap do la nang ngay.
      skip    loai -> gio moi xem lai, vi moi ban deu can Chu thanh cao hon / da du cap / xay qua 2 gio.
    """
    memory = {} if memory is None else memory
    floors, skip = memory.setdefault("floors", {}), memory.setdefault("skip", {})
    SideTask, Result = _task_class()
    deadline = time.time() + budget_s

    def attempt(kind: str, pick: Optional[_Copy]):
        config = make_config()
        config.target_building = kind
        config.use_resources = False                     # khong bao gio mo ruong cho viec phu
        config.search_other_zones = False
        config.lowest_first = False                      # SideTask tu tim ban thap nhat
        config.max_scan_passes = 0                       # tai khoan chua co loai do thi thoi, khong keo ban do di tim
        task = SideTask(adapter, config, entry_recovery=recovery, sleep_fn=sleep_fn)
        task.need, task.pick, task.deadline, task.note = need, pick, deadline, note
        lowest = 1 if kind in GROUPS["garage"] + GROUPS["houses"] else MINE_FLOOR      # hai loai nay khong duoc nang mien phi
        task.floor = float("inf") if quick else max(lowest, int(floors.get(kind) or 0))
        result = task.prepare().run()
        stopped()
        return task, result

    for kind in kinds_for(short, groups):
        if time.time() > deadline:
            return SideResult()
        if time.time() < float(skip.get(kind) or 0):
            note(f"{kind[9:]}: lan truoc moi ban deu chua nang duoc, chua xem lai")
            continue
        skip.pop(kind, None)
        task, result = attempt(kind, None)
        stop_here = (Result.QUEUE_BUSY, Result.ENTRY_STATE_INVALID, Result.NAVIGATION_REFERENCE_LOST,
                     Result.RESET_TO_MAIN_ZONE_FAILED)
        if task.chosen_level is None and task.fit:
            floors[kind] = min(task.fit).level
            for pick in sorted(task.fit)[:MAX_PICKS]:
                if time.time() > deadline or task.chosen_level is not None or result in stop_here:
                    break
                if task.pick is not None:
                    note(f"{kind[9:]}: khong tim lai duoc ban Lv.{task.pick.level}, thu ban Lv.{pick.level}")
                task, result = attempt(kind, pick)
        elif task.chosen_level is None and task.refused and result not in (*stop_here, Result.CANCELLED) \
                and all(why.startswith(_LASTING) for why in task.refused):
            skip[kind] = time.time() + SKIP_KIND_S
        if task.chosen_level is not None:                # da quyet dinh nang: du ket qua the nao cung khong bam cai thu hai
            if result in (Result.INSUFFICIENT_RESOURCES, Result.CANCELLED):          # chua bam gi
                return SideResult()
            if result != Result.SUCCESS:                 # co the da bam: van ghi gio de lan sau khong tang toc cho no
                note(f"{kind[9:]}: bam nang cap nhung chua xac nhan duoc ({result.value})")
            done_at = task.last_result().next_wake_at or time.time() + (task._upgrade_clock_s or 0) + 60
            return SideResult(kind, task.chosen_level, done_at)
        if result in stop_here:
            note(f"dung viec phu: {result.value}")
            return SideResult()
    return SideResult(searched=time.time() < deadline)
