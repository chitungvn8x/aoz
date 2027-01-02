"""Tao tai khoan moi: dang ky -> dang nhap -> cac tran mo dau -> Ke hoach Titan -> doi ten mien phi.

Ke thua city_expansion_task vi tu luc vao thanh pho tro di vong lap nang cap / chiem dat la mot.

Quy tac an toan (khong co tuy chon tat):
  - Nhan vat dang mo "Nguy hiem" / hop "Canh bao!": chi di tiep khi leave_unlinked=True (nguoi dung da quyet dinh)
    VA trang Tai khoan hien ten dang nhap cua no, tuc la con dang nhap lai duoc. Khong thi DUNG.
  - "Nhan vat duoc tao moi qua nhieu lan": DUNG, khong thu lai trong luot nay.
  - "Bat dau tro choi moi" va "Dang ky" moi nut chi duoc bam mot lan moi luot.
  - Doi ten chi bam khi bang khong hien gia vang.
  - Khong dien form ho ten / dien thoai / OTP.
  - Khong bao gio ghi username / mat khau ra log. Khong co mat khau trong cau hinh thi cho nguoi dung tu nhap.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Optional, Tuple

import cv2
import numpy as np

import city_expansion_task as ce
from city_expansion_task import CityExpansionConfig, CityExpansionTask, CityExpansionTaskResult, Screen
from roi_adapter import ReferenceFrame
from screen_text import ScreenText, fold, read_text

# Trang thai luu tren tai khoan (FarmAccount.creation_state); "" = da xong / tai khoan binh thuong.
PENDING, OPENING, READY = "PENDING", "OPENING", ""


class NewScreen(str, Enum):
    PLAYER_INFO = "PLAYER_INFO"
    ACCOUNT_PAGE = "ACCOUNT_PAGE"
    CHOOSE_WORLD = "CHOOSE_WORLD"
    CONFIRM_NEW = "CONFIRM_NEW"
    WARN_LOSS = "WARN_LOSS"
    LIMIT = "LIMIT"
    REGISTER = "REGISTER"
    PERSONAL_FORM = "PERSONAL_FORM"
    LOGIN = "LOGIN"
    TITLE = "TITLE"
    OFFICER = "OFFICER"
    TITAN_WAKE = "TITAN_WAKE"
    TITAN_WAKING = "TITAN_WAKING"
    OPENING_MAP = "OPENING_MAP"
    TUTORIAL_CITY = "TUTORIAL_CITY"
    RENAME = "RENAME"


def name_taken(img: Optional[np.ndarray]) -> bool:
    """Dong bao "Rat tiec la da co nguoi su dung ten nay roi!" hien ngay tren bang Doi ten."""
    return img is not None and any(
        read_text(img, (.05, .20, .95, .32), scale).find("da co nguoi su dung ten nay roi", threshold=.68)
        for scale in (3, 2))


class CreationResult(str, Enum):
    CREATED = "CREATED"                      # vao duoc thanh pho va da doi ten
    ALREADY_CREATED = "ALREADY_CREATED"
    IN_PROGRESS = "IN_PROGRESS"              # da dang ky, phan mo dau con dang do -> chay tiep luot sau
    UNLINKED_CHARACTER = "UNLINKED_CHARACTER"
    CREATION_LIMIT = "CREATION_LIMIT"
    REGISTER_FAILED = "REGISTER_FAILED"
    LOGIN_FAILED = "LOGIN_FAILED"
    WAIT_USER_TIMEOUT = "WAIT_USER_TIMEOUT"
    RENAME_NOT_FREE = "RENAME_NOT_FREE"
    NAME_TAKEN = "NAME_TAKEN"                # game bao ten thanh pho da co nguoi dung
    CREDENTIAL_ERROR = "CREDENTIAL_ERROR"


_OK = {CreationResult.CREATED, CreationResult.ALREADY_CREATED, CreationResult.IN_PROGRESS}
LIMIT_RETRY_S = 12 * 3600


@dataclass
class AccountCreationConfig(CityExpansionConfig):
    username: str = field(default="", repr=False)
    password: str = field(default="", repr=False)
    city_name: str = ""
    resume: bool = False                     # da dang ky xong o luot truoc: khong bao gio tao them nhan vat
    leave_unlinked: bool = False             # chap nhan canh bao "vinh vien mat tien do hien tai"
    wait_user_s: float = 600.0               # cho nguoi dung tu nhap khi khong co mat khau


# ---------------------------------------------------------------------------
# Nhan dien
# ---------------------------------------------------------------------------
def classify_new(text: ScreenText) -> Optional[NewScreen]:
    f = text.find
    if f("duoc tao moi qua nhieu lan", (0, .15, 1, .60), .7):
        return NewScreen.LIMIT
    if f("canh bao", (.2, .30, .8, .45), .75) and f("vinh vien mat", (0, .35, 1, .60), .6):
        return NewScreen.WARN_LOSS
    if f("ban muon tao nhan vat moi bay gio", (0, .42, 1, .56), .7):
        return NewScreen.CONFIRM_NEW
    if f("chon the gioi", (.2, .30, .8, .42), .7):
        return NewScreen.CHOOSE_WORLD
    if f("dang ky tai khoan", (.2, .20, .8, .31), .66):
        if f("dieu khoan", (.2, .64, .85, .76), .75):
            return NewScreen.REGISTER
        if f("dien thoai", (0, .43, .6, .52), .75) or f("dia chi mail", (0, .58, .6, .66), .75):
            return NewScreen.PERSONAL_FORM
    if f("dang nhap", (.3, .70, .7, .82), .7):
        return NewScreen.LOGIN
    if f("doi ten", (.3, .33, .7, .43), .7) and f("ten moi", (0, .42, .5, .52), .66):
        return NewScreen.RENAME
    if f("thong tin nhan vat", (.2, 0, .8, .10), .7):
        return NewScreen.PLAYER_INFO
    if f("bat dau tro choi moi", (.2, .60, .8, .75), .66) and f("tai khoan", (.3, 0, .7, .10), .7):
        return NewScreen.ACCOUNT_PAGE
    if f("chieu mo thanh cong", (0, .84, 1, .94), .66) and f("xac nhan", (.3, .90, .7, 1), .7):
        return NewScreen.OFFICER
    if f("dang danh thuc titan", (.1, .80, .9, .92), .66):
        return NewScreen.TITAN_WAKING
    if f("bat dau danh thuc", (.2, .90, .8, 1), .6):
        return NewScreen.TITAN_WAKE
    if any(re.match(r"(App|Res)\W?wd", t) for t, _ in text.line_texts()):
        return NewScreen.TITLE
    return None


def find_battle_ring(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Vong sang do quanh cum quai cua cac tran mo dau (truoc khi co thanh pho)."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    mask = (((hue < 14) | (hue > 172)) & (sat > 170) & (val > 200)).astype(np.uint8)
    mask[:int(.10 * h)] = 0
    mask[int(.86 * h):] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    rings = [s for s in stats[1:count] if s[4] >= 1200 and s[2] >= .19 * w and s[0] > 2 and s[0] + s[2] < w - 2]
    if not rings:
        return None
    x, y, rw, rh, _ = max(rings, key=lambda s: s[4])
    return int(x + rw // 2), int(y + rh // 2)


def find_repair_icon(img: np.ndarray) -> Optional[Tuple[int, int]]:
    import city_development_task as cd
    hits = cd._peaks(img, "icon_repair", .57, (1.0, .9))
    hits = [p for p in hits if .15 * img.shape[0] < p[1] < .80 * img.shape[0]]
    return tuple(max(hits, key=lambda p: p[2])[:2]) if hits else None


def _resource_bar_only(text: ScreenText) -> bool:
    """Phan mo dau chi co hai tai nguyen '156.0K' o mep tren, chua co HUD thanh pho."""
    return any(re.search(r"\d+[.,]\dK", t) and b[3] < .08 * text.height for t, b in text.line_texts())


def _in_battle(top: ScreenText) -> bool:
    """Dang trong tran: thanh quang duong '105m' o giua mep tren."""
    return any(re.search(r"\d+\s*m$", t) for t, b in top.line_texts() if .3 < b[0] / top.width < .7)


def _norm_user(value: str) -> str:
    return fold(value).replace(" ", "").replace("o", "0").replace("l", "1").replace("i", "1")


def shows_username(text: ScreenText, username: str, region) -> bool:
    """So khop CHINH XAC: tester22 va tester23 chi khac mot chu so nen khong duoc so gan dung."""
    x0, y0, x1, y1 = region
    want = _norm_user(username)
    return bool(want) and any(
        want == _norm_user(re.sub(r"^\W+", "", t)) for t, b in text.line_texts()
        if x0 <= (b[0] + b[2]) / 2 / text.width <= x1 and y0 <= (b[1] + b[3]) / 2 / text.height <= y1)


def shows_city_name(img: np.ndarray, city_name: str) -> bool:
    """Dong ten o Thong tin nhan vat. Mot co phong co luc doc ra rong du ten ro rang, nen thu nhieu co."""
    want = re.sub(r"\s+", "", fold(city_name))
    return bool(want) and any(
        re.sub(r"\s+", "", fold(re.sub(r"^\s*\(\w{2,5}\)", "", t))) == want     # "(ABC) Ten": the lien minh
        for s in (3, 2, 4, 5) for t, _ in read_text(img, (.30, .115, .80, .17), s).line_texts())


def shows_typed_name(img: np.ndarray, name: str) -> bool:
    """O nhap cua bang Doi ten hien dung ten vua go.

    OCR cua Windows hay bo qua mot tu ngan dung le ('Fig', 'Lime': farm 27/12 khoa ca phone vi the), nhung doc dung
    khi tu do lap lai thanh nhieu hang. Van so khop chinh xac: da so cac ban sao phai doc ra dung ten.
    """
    want = _norm_user(name)
    if not want:
        return False
    if any(_norm_user(t) == want for s in (3, 2, 4) for t, _ in read_text(img, (.36, .45, .86, .50), s).line_texts()):
        return True
    h, w = img.shape[:2]
    field = img[round(.461 * h):round(.487 * h), round(.40 * w):round(.84 * w)]
    grey = cv2.cvtColor(field, cv2.COLOR_BGR2GRAY).astype(np.int16)
    ys, xs = np.where(np.abs(grey - np.median(grey)) > 50)
    if len(xs) < 5 or re.search(r"\s", name.strip()):
        return False
    ink = field[max(0, ys.min() - 2):ys.max() + 3, max(0, xs.min() - 3):xs.max() + 4]
    paper = tuple(int(v) for v in np.median(field.reshape(-1, 3), axis=0))
    for zoom in (3, 2):
        one = cv2.resize(ink, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        gap = int(.225 * one.shape[0])
        one = cv2.copyMakeBorder(one, gap, gap, gap, gap, cv2.BORDER_CONSTANT, value=paper)
        sheet = cv2.copyMakeBorder(np.tile(one, (3, 5, 1)), 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=paper)
        words = [_norm_user(x) for t, _ in read_text(sheet, None, 1).line_texts() for x in t.split()]
        if words.count(want) >= 4 and 2 * words.count(want) > len(words):
            return True
    return False


def character_is_safe(img: np.ndarray) -> bool:
    """Chi True khi 'Muc rui ro tai khoan' ghi ro 'An toan' va khong co chu do (OCR khong doc duoc 'Nguy hiem')."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img[int(.19 * h):int(.225 * h), int(.30 * w):int(.50 * w)], cv2.COLOR_BGR2HSV)
    red = (((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 170) & (hsv[..., 2] > 120)).mean()
    return red < .02 and any(
        read_text(img, (.30, .19, .50, .225), s).find("an toan", threshold=.8) for s in (4, 2, 3, 6))


def shown_login(img: np.ndarray) -> str:
    """Ten dang nhap cua nhan vat dang mo (nut do thu ba tren trang Tai khoan); '' neu khong co."""
    for scale in (3, 4, 2):
        for t, _ in read_text(img, (.40, .44, .68, .49), scale).line_texts():
            name = t.strip()
            if re.fullmatch(r"[A-Za-z0-9._@-]{4,}", name) and "lien" not in fold(name):
                return name
    return ""


def shows_limit(img: np.ndarray) -> bool:
    """Dong chu do 'Nhan vat duoc tao moi qua nhieu lan': de tren trang khac nen doc ca anh hay sot."""
    return any(read_text(img, (0, .15, 1, .60), s).find("duoc tao moi qua nhieu lan", threshold=.7) for s in (2, 3, 4))


def rename_is_free(img: np.ndarray) -> Optional[bool]:
    """True: bang ghi the 'Doi ten nhan vat'. False: hien gia vang. None: khong ro -> cung khong bam."""
    h, w = img.shape[:2]
    y0, y1, x0, x1 = int(.51 * h), int(.59 * h), int(.36 * w), int(.66 * w)
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    gold = ((hsv[..., 0] > 14) & (hsv[..., 0] < 32) & (hsv[..., 1] > 130) & (hsv[..., 2] > 150)).mean()
    numbers = [int(n) for s in (3, 4, 5)
               for t, _ in read_text(img, (.36, .51, .66, .59), s).line_texts() for n in re.findall(r"\d+", t)]
    if gold > .03 or any(n >= 10 for n in numbers):
        return False
    card = any(read_text(img, (.36, .505, .85, .57), s).find("doi ten nhan vat", threshold=.75) for s in (3, 4, 2))
    return True if card else None


def has_bottom_menu(img: np.ndarray, text: ScreenText) -> bool:
    """Thanh menu duoi (Nhiem vu ... Lien minh) chi co khi da choi xong phan mo dau."""
    return bool(text.find("lien minh", (.6, .95, .9, 1), .7) or
                read_text(img, (.1, .95, .9, 1), 3).find("lien minh", threshold=.7))


def is_tutorial_city(img: np.ndarray, text: ScreenText) -> bool:
    """Thanh pho choi do phan mo dau (farm 30/12, Longan): da co thanh pho nhung chua co thanh menu duoi.

    Thieu menu thoi chua du, thanh pho da choi cung co luc bi che: phai thay them Ke hoach Titan hoac
    dong muc tieu 'Thang cap Chu thanh len Lv.x'.
    """
    if has_bottom_menu(img, text):
        return False
    if ce.find_titan_icon(img) or text.find("ke hoach titan", (.2, .03, .8, .12), .85):
        return True
    return any(read_text(img, (.08, .74, .65, .90), s).find("chu thanh len lv", threshold=.7) for s in (3, 2, 4))


OPENING_SCREENS = {NewScreen.OPENING_MAP, NewScreen.OFFICER, NewScreen.TITAN_WAKE, NewScreen.TITAN_WAKING,
                   Screen.BATTLE_WON, Screen.BATTLE_LOST}


def is_opening(img: np.ndarray, dialog_counts: bool = False) -> bool:
    """Anh (khung chuan) la phan mo dau cua tai khoan moi: chua co thanh pho nen khong mo duoc menu."""
    text = read_text(img)
    screen = classify_new(text)
    if screen is None:
        text, screen = ce.recognise(img)
    if screen == Screen.BATTLE_WON:            # hop thuong "Hoan thanh nhom nhiem vu" trong thanh cung doc ra man nay
        return text.find("xac nhan", (.3, .74, .7, .84), .7) is None
    if screen in (Screen.CITY, Screen.RESCUE_PLAN):
        return is_tutorial_city(img, text)
    if screen != Screen.UNKNOWN:
        return screen in OPENING_SCREENS or (dialog_counts and screen == Screen.DIALOG)
    top = read_text(img, (0, .04, 1, .13), 3)
    return bool(_in_battle(top) or _resource_bar_only(top) or ce.find_titan_icon(img) or find_battle_ring(img))


def opening_on_screen(adapter: Any, dialog_counts: bool = False, tries: int = 2, pause_s: float = 1.5,
                      wait: Callable[[float], Any] = time.sleep) -> bool:
    """Tai khoan tu dang ky roi moi dua vao app: dang nhap xong roi vao tran mo dau. Can hai anh lien tiep."""
    view, seen = ReferenceFrame(adapter), 0
    for left in range(tries - 1, -1, -1):
        img = view.capture()
        seen = seen + 1 if getattr(img, "size", 0) and is_opening(img, dialog_counts) else 0
        if seen >= 2:
            return True
        if left + seen < 2:                    # khong con du luot de thay hai lan
            return False
        wait(pause_s)
    return False


# ---------------------------------------------------------------------------
class _End(Exception):
    def __init__(self, result: CreationResult, summary: str, wake: Optional[float] = None):
        super().__init__(summary)
        self.result, self.summary, self.wake = result, summary, wake


class AccountCreationTask(CityExpansionTask):
    """on_state(state) duoc goi ngay khi trang thai tai khoan doi, de app khoa co 'Chua tao'."""

    config: AccountCreationConfig
    KEEP_UPGRADING = False               # tan thu: ban tay huong dan quyet dinh buoc ke tiep

    def __init__(self, adapter=None, config: Optional[AccountCreationConfig] = None,
                 on_state: Optional[Callable[[str], None]] = None, **kwargs):
        super().__init__(adapter, config or AccountCreationConfig(), **kwargs)
        self.on_state = on_state

    def _reset_flow(self) -> None:
        super()._reset_flow()
        self._state = OPENING if getattr(self.config, "resume", False) else PENDING
        self._new_tapped = False
        self._may_leave = False
        self._confirmed: set = set()
        self._registered = False
        self._logins = 0
        self._waiting_since: Optional[float] = None
        self._renaming = False
        self._renamed = False
        self._rename_sent = False              # da bam nut doi ten mien phi trong luot nay
        self._name_waits = 0
        self._no_target = 0
        self._opening_taps = 0
        self._ticks = 0                        # luot cho hop le, khong tinh la bi ket
        self._fortress = 0

    def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            if self.on_state:
                self.on_state(state)

    # -- ket qua ------------------------------------------------------------
    def run(self) -> CreationResult:
        self._reset_flow()
        self._cancelled, self._running, self._started = False, True, time.time()
        wake = None
        try:
            if not self.config.username or not self.config.city_name:
                raise _End(CreationResult.CREDENTIAL_ERROR, "Thieu ten dang nhap hoac ten thanh pho")
            self._loop()
            raise _End(CreationResult.IN_PROGRESS, "Vong lap ket thuc bat thuong")
        except _End as end:
            result, summary, wake = end.result, end.summary, end.wake
        except ce._Stop as stop:
            result, summary = stop.result, stop.summary
            if self._state == OPENING and stop.result in ce._OK_RESULTS - {ce.CityExpansionResult.NO_RESCUE_PLAN}:
                # Dang do nhung binh thuong (het tang toc, het gio): luot sau chay tiep tu cho nay.
                result, wake = CreationResult.IN_PROGRESS, self._wake_at or time.time() + 1800
        except Exception as exc:
            ce.logger.exception("account_creation failed")
            result, summary = ce.CityExpansionResult.TECHNICAL_FAILURE, type(exc).__name__
        finally:
            self._running = False
        ok = result in _OK
        self._last_result = CityExpansionTaskResult(
            ok, result.value, summary, {**self.stats, "creation_state": self._state},
            None if ok else f"ERR-AC-{result.value}", wake)
        self._log("DONE", f"{result.value}: {summary}")
        return result

    # -- nhan dien ----------------------------------------------------------
    def _recognise(self, img):
        text, screen = self._read_screen(img)
        if screen not in (Screen.UNKNOWN, NewScreen.REGISTER, NewScreen.LOGIN):
            self._waiting_since = None         # nguoi dung da lam xong phan cua minh
        return text, screen

    def _read_screen(self, img):
        text = read_text(img)
        screen = classify_new(text)
        if screen is not None:
            return text, screen
        text, screen = ce.recognise(img)
        if screen == Screen.UNKNOWN:           # recognise co the da doc lai o do phong khac
            screen = classify_new(text) or screen
            if screen != Screen.UNKNOWN:
                return text, screen
        if screen == Screen.UNKNOWN and self._state == OPENING:
            for scale in (3, 5):               # nut Bo qua nho o goc hay bi doc sai
                corner = read_text(img, (.70, .04, 1, .20), scale)
                if ce.classify(img, corner) == Screen.DIALOG:
                    return corner, Screen.DIALOG
            top = read_text(img, (0, .04, 1, .13), 3)
            if _in_battle(top):
                return text, Screen.UNKNOWN
            if ce.find_titan_icon(img):
                return text, NewScreen.TUTORIAL_CITY
            if find_battle_ring(img):
                return text, NewScreen.OPENING_MAP
            if _resource_bar_only(top):
                return text, NewScreen.TUTORIAL_CITY
        return text, screen

    def _signature(self, screen):
        return (*super()._signature(screen), self._state, self._fortress, self._registered, self._logins, self._no_target, self._opening_taps, self._ticks, self._name_waits)

    def _handlers(self) -> Dict[Any, Callable]:
        S = NewScreen
        return {
            **super()._handlers(),
            S.PLAYER_INFO: self._on_player_info, S.ACCOUNT_PAGE: self._on_account_page,
            S.CHOOSE_WORLD: self._on_choose_world, S.CONFIRM_NEW: self._on_confirm_new,
            S.WARN_LOSS: self._on_warn_loss, S.LIMIT: self._on_limit, S.REGISTER: self._on_register,
            S.LOGIN: self._on_login, S.PERSONAL_FORM: self._on_personal_form,
            S.TITLE: self._on_title, S.OFFICER: self._on_officer,
            S.TITAN_WAKE: lambda i, t: self._tap(t.find("bat dau danh thuc", (.2, .90, .8, 1), .6).center, "Danh thuc Titan"),
            S.TITAN_WAKING: self._on_titan_waking,
            S.OPENING_MAP: self._on_opening_map, S.TUTORIAL_CITY: self._on_tutorial_city, S.RENAME: self._on_rename,
        }

    # -- tao nhan vat -------------------------------------------------------
    def _open_player_info(self, img, text) -> bool:
        """Thanh menu duoi chi co khi thanh pho da mo kha day du."""
        h, w = img.shape[:2]
        if not has_bottom_menu(img, text):
            return False
        self._tap((.925 * w, .955 * h), "Thong tin nhan vat")
        return True

    def _on_city(self, img, text) -> None:
        if self._state == PENDING:
            if not self._open_player_info(img, text):
                raise _End(CreationResult.UNLINKED_CHARACTER,
                           "Nhan vat dang mo con o phan huong dan, khong mo duoc trang Tai khoan de tao moi")
            return
        if self._renamed:
            self._set_state(READY)
            raise _End(CreationResult.CREATED, "Da tao tai khoan va doi ten thanh pho")
        if self._open_player_info(img, text):
            self._renaming = True
            return
        if self._titan_reward and self._fortress < 3:
            self._fortress += 1                # nhan thuong Titan xong, camera dung o phao dai
            self._tap((.34 * text.width, .52 * text.height), "Phao dai Titan")
            return
        super()._on_city(img, text)            # chua co menu: di tiep Ke hoach Titan

    def _on_player_info(self, img, text) -> None:
        if self._renamed:
            self._esc("dong Thong tin nhan vat")
            return
        if self._renaming and shows_city_name(img, self.config.city_name):
            self._renamed = True
            self._esc("ten da dung")
            return
        if self._rename_sent and self._name_waits < 10:
            self._name_waits += 1              # thong bao he thong co the dang che dong ten
            self._wait(2)
            return
        if self._renaming and self._registered:
            button = text.find("doi ten", (.75, .10, 1, .17), .7)
            self._tap(button.center if button else (.89 * text.width, .134 * text.height), "Doi ten")
            return
        self._tap((.87 * text.width, .955 * text.height), "Tai khoan")

    def _on_account_page(self, img, text) -> None:
        region = (.2, .34, .8, .56)
        if shows_username(text, self.config.username, region) or \
                shows_username(read_text(img, region, 3), self.config.username, region):
            self._registered = True            # dung tai khoan can tao: khong bao gio tao them
            self._renaming = True
            self._set_state(OPENING)
            self._esc("dang o dung tai khoan can tao")
            return
        if self.config.resume or self._registered:
            swap = text.find("doi tai khoan", (.2, .58, .8, .68), .7)
            self._tap(swap.center if swap else (.5 * text.width, .628 * text.height), "Doi tai khoan")
            return
        if self._new_tapped:                   # bam roi ma van ve day: bi chan, khong thu lai
            raise _End(CreationResult.CREATION_LIMIT, "Game khong mo form dang ky sau khi bam tao moi",
                       time.time() + LIMIT_RETRY_S)
        self._may_leave = character_is_safe(img) or (self.config.leave_unlinked and bool(shown_login(img)))
        if not self._may_leave:                # khong doc duoc cung la khong an toan
            raise _End(CreationResult.UNLINKED_CHARACTER,
                       "Nhan vat dang mo chua lien ket; tao moi se mat no vinh vien. Hay lien ket no hoac "
                       "doi sang tai khoan da lien ket roi chay lai")
        self._tap(text.find("bat dau tro choi moi", (.2, .60, .8, .75), .66).center, "Bat dau tro choi moi")

    def _on_choose_world(self, img, text) -> None:
        recent = text.find("lan dang nhap gan day", (0, .38, 1, .48), .66)
        y = recent.center[1] if recent else .43 * text.height
        self._tap((.30 * text.width, y + .05 * text.height), "The gioi dang nhap gan day")

    def _on_confirm_new(self, img, text) -> None:
        ok = text.find("xac nhan", (.1, .50, .5, .60), .7)
        self._confirm_once(NewScreen.CONFIRM_NEW, ok.center if ok else (.31 * text.width, .55 * text.height))

    def _confirm_once(self, screen: NewScreen, point: Tuple[float, float]) -> None:
        """Moi hop xac nhan chi duoc bam dung mot lan trong mot luot."""
        if screen in self._confirmed:
            raise _End(CreationResult.CREATION_LIMIT, "Hop xac nhan tao moi hien lai", time.time() + LIMIT_RETRY_S)
        self._confirmed.add(screen)
        self._new_tapped = True
        x, y = point
        self._log("TAP", "Xac nhan tao nhan vat moi")
        if not self.config.dry_run:
            self.adapter.click(round(x), round(y))
        for _ in range(6):                     # thong bao bi chan chi hien vai giay
            self._wait(.4)
            shot = self.adapter.capture()
            if shot is not None and shows_limit(shot):
                self._on_limit(shot, None)

    def _on_warn_loss(self, img, text) -> None:
        if self.config.leave_unlinked and self._may_leave:
            ok = text.find("xac nhan", (.1, .58, .5, .72), .7)
            self._confirm_once(NewScreen.WARN_LOSS, ok.center if ok else (.29 * text.width, .65 * text.height))
            return
        no = text.find("huy", (.5, .55, .95, .75), .7)
        self._tap(no.center if no else (.67 * text.width, .65 * text.height), "Huy (se mat nhan vat hien tai)")
        raise _End(CreationResult.UNLINKED_CHARACTER, "Game canh bao mat vinh vien nhan vat chua lien ket")

    def _on_limit(self, img, text) -> None:
        raise _End(CreationResult.CREATION_LIMIT, "Game bao tao nhan vat qua nhieu lan, hay thu lai sau",
                   time.time() + LIMIT_RETRY_S)

    def _on_unknown(self, img, text) -> None:
        """Nguoi dung dang go: ban phim che form nen khong doc duoc man hinh. Chi cho, khong ESC."""
        if self._waiting_since is not None:
            self._wait_for_user("dang go tren dien thoai")
            return
        super()._on_unknown(img, text)

    # -- form ---------------------------------------------------------------
    def _wait_for_user(self, what: str) -> None:
        now = time.time()
        if self._waiting_since is None:
            self._waiting_since = now
            self._log("WAIT_USER", what)
        if now - self._waiting_since > self.config.wait_user_s:
            raise _End(CreationResult.WAIT_USER_TIMEOUT, f"Het gio cho nguoi dung: {what}")
        self._ticks += 1
        self._wait(self.config.poll_s * 2)

    def _on_title(self, img, text) -> None:
        self._ticks += 1
        if self._ticks > 400:
            raise ce._Stop(ce.CityExpansionResult.STUCK, "Man hinh tai game qua lau")
        self._wait(self.config.poll_s * 2)

    def _type_into(self, x: float, y: float, value: str, clear: bool) -> None:
        self.adapter.click(round(x), round(y))
        self._wait(.8)
        if clear:
            self.adapter.clear_field()
        self.adapter.android_input_text(value)
        self.adapter.confirm_ime()             # Enter = nut OK tren ban phim cua game
        self._wait(.8)

    def _on_register(self, img, text) -> None:
        self._new_tapped = True
        if not self.config.password:
            self._wait_for_user("dien form Dang ky roi bam Dang ky")
            return
        if self._registered:
            raise _End(CreationResult.REGISTER_FAILED, "Game khong nhan form dang ky (ten co the da co nguoi dung)")
        self._log("FORM", "Dien form dang ky")
        w, h = text.width, text.height
        for y, value in ((.43, self.config.username), (.48, self.config.password), (.53, self.config.password)):
            self._type_into(.45 * w, y * h, value, clear=True)
        self.adapter.click(round(.21 * w), round(.705 * h))
        self._wait(.8)
        shot = self.adapter.capture()
        button = (round(.5 * w), round(.77 * h))
        if not shows_username(read_text(shot), self.config.username, (.2, .40, .8, .46)):
            raise _End(CreationResult.REGISTER_FAILED, "Ten dang nhap hien tren form khong dung, chua bam Dang ky")
        if not ce._button_enabled(shot, button):
            raise _End(CreationResult.REGISTER_FAILED, "Nut Dang ky chua bat, form chua hop le")
        self._registered = True
        self._set_state(OPENING)
        self._tap(button, "Dang ky")
        self._wait(3)

    def _on_login(self, img, text) -> None:
        if self._state == PENDING and not self._new_tapped:
            raise _End(CreationResult.LOGIN_FAILED,
                       "Dang o man hinh dang nhap; hay vao mot tai khoan da lien ket roi chay lai")
        self._registered = True                # form dang ky da qua: tai khoan da ton tai
        self._set_state(OPENING)
        if not self.config.password:
            self._wait_for_user("dang nhap bang tai khoan moi")
            return
        self._logins += 1
        if self._logins > 2:
            raise _End(CreationResult.LOGIN_FAILED, "Dang nhap khong thanh cong sau 2 lan")
        w, h = text.width, text.height
        self._type_into(.45 * w, .66 * h, self.config.username, clear=True)
        self._type_into(.45 * w, .71 * h, self.config.password, clear=True)
        self._tap((.5 * w, .76 * h), "Dang nhap")
        self._wait(4)

    def _on_personal_form(self, img, text) -> None:
        self._registered = True
        self._set_state(OPENING)
        skip = text.find("bo qua", (.6, .24, .95, .34), .66)
        self._tap(skip.center if skip else (.77 * text.width, .30 * text.height), "Bo qua form thong tin ca nhan")

    # -- mo dau -------------------------------------------------------------
    def _on_officer(self, img, text) -> None:
        self._tap(text.find("xac nhan", (.3, .90, .7, 1), .7).center, "Nhan si quan")

    def _on_titan_waking(self, img, text) -> None:
        self._titan_reward = False
        self._esc("Titan dang duoc danh thuc")

    def _on_opening_map(self, img, text) -> None:
        ring = find_battle_ring(img)
        if ring:
            self._opening_taps += 1
            if self._opening_taps > 40:
                raise ce._Stop(ce.CityExpansionResult.STUCK, "Bam tran mo dau nhieu lan ma khong qua")
            self._tap(ring, "Tran mo dau")
            self._wait(self.config.settle_s)

    def _on_tutorial_city(self, img, text) -> None:
        h, w = img.shape[:2]
        titan = read_text(img, (.05, .14, .45, .22), 3).find("ke hoach titan", threshold=.6)
        if titan:
            if self._expect == "PLOT" and self._target_try < 3:
                self._target_try += 1
                self._tap(ce.find_lock_label(img) or ce.find_plot_center(img) or (.47 * w, .53 * h), "O dat ke tiep")
            else:
                self._expect = None
                self._tap((.08 * w, titan.center[1]), "Ke hoach Titan")
            return
        icon = find_repair_icon(img)
        if icon:
            self._no_target = 0
            self._tap(icon, "Sua cong trinh")
            return
        self._no_target += 1
        if self._no_target > 12:
            raise ce._Stop(ce.CityExpansionResult.STUCK, "Khong thay muc tieu trong phan huong dan")
        if self._no_target % 3 == 0:           # quai giua quang truong
            self._tap((.53 * w, .47 * h), "Quai giua quang truong")
        else:
            self._wait(self.config.poll_s)

    # -- doi ten ------------------------------------------------------------
    def _on_rename(self, img, text) -> None:
        if rename_is_free(img) is not True:
            self._esc("doi ten khong mien phi")
            if self._rename_sent and rename_is_free(img) is False:
                self._renamed = True           # the mien phi da dung cho lan bam truoc: ten da doi
                return
            raise _End(CreationResult.RENAME_NOT_FREE, "Doi ten dang ton vang hoac khong doc duoc gia, khong bam")
        if shows_username(text, self.config.city_name, (.3, .40, .8, .46)):
            self._renamed = True
            self._esc("ten da dung")
            return
        for tries in range(3):                     # go lai truoc khi bo cuoc: ket qua nay khoa ca phone
            self._type_into(.60 * text.width, .473 * text.height, self.config.city_name, clear=True)
            shot = self.adapter.capture()
            if shows_typed_name(shot, self.config.city_name) and rename_is_free(shot) is True:
                break
            self._log("RENAME", f"Chua doc duoc ten vua go tren bang (lan {tries + 1}/3)")
            self._wait(self.config.poll_s)
        else:
            from aoz_desktop.core.debug_frames import save_debug_frame
            save_debug_frame(shot, "", "account_creation", "rename_unread")
            raise _End(CreationResult.RENAME_NOT_FREE, "Ten moi hien tren bang khong dung sau 3 lan go, chua bam Doi ten")
        self._tap((.5 * text.width, .646 * text.height), "Doi ten (mien phi)")
        for _ in range(2):                         # dong bao chi hien khoang 4 giay
            if name_taken(self.adapter.capture()):
                raise _End(CreationResult.NAME_TAKEN,
                           f"Ten '{self.config.city_name}' da co nguoi su dung trong game, can dat ten khac")
        self._rename_sent = True
        self._name_waits = 0
