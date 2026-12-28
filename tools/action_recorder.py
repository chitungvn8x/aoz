"""Ghi lai thao tac nguoi choi tren dien thoai that de soan kich ban automation.

Tool nay CHI DOC (passive): khong gui click / ESC / swipe / input nao vao game.
No chay song song:
  * luong video H.264 tu `screenrecord` -> ffmpeg giai ma tren PC -> ring buffer
    khung hinh (~30 fps; screencap PNG qua USB mat ~2 s/anh nen khong dung duoc)
  * luong doc cam ung (getevent -lt) -> gom thanh cu chi tap / long_press / swipe / multi_touch
    (chi bat duoc khi cham TRUC TIEP len dien thoai; Note10+ khong cho doc -> choi bang chuot qua ATS)
  * doc log JSONL cua Android Touch Sync (~/.android_touch_sync/input_events.jsonl) ->
    click chuot tren PC (ATS gui `input tap/swipe/keyevent` nen getevent khong thay)
  * keyframes/: tu luu anh moi khi man hinh doi ro ret roi dung yen
  * stdin: go ghi chu (Enter) de gan vao thao tac ke tiep; go q de dung

Moi cu chi luu:
  NNNN_before.png  khung cuoi cung den PC truoc luc cham + --lag giay
                   (bu do tre ma hoa; game chua kip phan ung trong khoang nay)
  NNNN_after.png   khung den PC sau khi nhac tay >= --after-delay giay
  NNNN_mark.jpg    anh before co danh dau diem cham / duong vuot (de review)
Va actions.json gom toa do man hinh (px), toa do trong anh luu (img), toa do chuan
hoa (rong 400), thoi gian, khoang cho giua cac buoc, ghi chu, insets vien den.

Anh lay tu video nen bi nen nhe: dung de review va crop nhap. Template chinh thuc
se duoc chup lai bang screencap lossless khi validate live.

Vi du:
  .venv\\Scripts\\python.exe tools\\action_recorder.py --name gather_test
"""
from __future__ import annotations

import argparse
import collections
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Deque, List, Optional, Tuple

import cv2
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

try:
    from roi_adapter import detect_viewport_insets
except Exception:  # pragma: no cover - tool van chay duoc khi thieu repo
    detect_viewport_insets = None

NORM_WIDTH = 400
TAP_MAX_MOVE_PX = 30        # pixel man hinh; di chuyen it hon -> tap/long_press
LONG_PRESS_MIN_S = 0.6
STREAM_STALL_S = 6.0        # khong co khung moi lau hon muc nay -> coi nhu treo, mo lai luong
USB_BIT_RATE = "16000000"
# Do tren Note10+ 2026-12-24: 16 Mbps qua wifi chi con ~1.5 khung/giay va tre nhieu giay; 1.5 Mbps duoc ~20 khung/giay
WIFI_BIT_RATE = "1500000"
SLOW_BIT_RATE = 300000      # thap hon nua thi chu khong con doc duoc
FIRST_SHOT_S = 20.0         # cho anh chup dau tien bao lau; wifi yeu can 30 s+ cho mot anh PNG 1.5 MB
WIFI_DECODE = ["-threads", "1", "-probesize", "32768", "-analyzeduration", "0"]   # khong gom khung truoc khi giai ma
STREAM_LIMIT_S = 180        # screenrecord tu dung sau 180 s -> tu khoi dong lai

# "[  123.456] EV_ABS ABS_MT_POSITION_X 0000021c" (co the co tien to "/dev/input/eventN:")
EVENT_RE = re.compile(r"^\[\s*([\d.]+)\]\s+(?:/dev/\S+:\s+)?(\S+)\s+(\S+)\s+(\S+)")


# ---------------------------------------------------------------------------
# ADB helpers
# ---------------------------------------------------------------------------
class Adb:
    def __init__(self, adb_path: str, port: int, serial: str):
        self.base = [adb_path, "-P", str(port), "-s", serial]
        self.serial = serial

    def run(self, *args: str, timeout: float = 15) -> subprocess.CompletedProcess:
        return subprocess.run(self.base + list(args), capture_output=True, timeout=timeout)

    def screencap(self, limit_s: float) -> Tuple[Optional[bytes], float]:
        """(anh PNG hoac None khi qua gio, toc do nhan bit/giay)."""
        proc = self.popen("exec-out", "screencap", "-p")
        chunks: List[Tuple[float, bytes]] = []

        def read() -> None:
            try:
                while True:
                    data = proc.stdout.read(1 << 16)
                    if not data:
                        return
                    chunks.append((time.time(), data))
            except (OSError, ValueError):
                pass

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        reader.join(limit_s)
        done, now = not reader.is_alive(), time.time()
        if not done:
            proc.kill()
        got = list(chunks)
        size = sum(len(data) for _, data in got)
        span = (got[-1][0] if done else now) - got[0][0] if got else 0.0
        rate = 8 * size / max(span, 0.05) if got else 0.0
        return (b"".join(data for _, data in got) if done else None), rate

    def shell_text(self, cmd: str, timeout: float = 15) -> str:
        res = self.run("shell", cmd, timeout=timeout)
        return res.stdout.decode("utf-8", errors="ignore")

    def popen(self, *args: str) -> subprocess.Popen:
        return subprocess.Popen(self.base + list(args), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, bufsize=0)


def parse_wm_size(text: str) -> Optional[Tuple[int, int]]:
    """'Override size' (neu co) dung truoc 'Physical size'."""
    sizes = dict(re.findall(r"(Physical|Override) size:\s*(\d+x\d+)", text))
    size = sizes.get("Override") or sizes.get("Physical")
    return tuple(int(v) for v in size.split("x")) if size else None


def stream_bit_rate(link_bps: float, wifi: bool) -> int:
    """Luong video chi dung ~60% duong truyen do duoc, neu khong hinh se tre dan (USB dang chieu man hinh chi con ~10 Mbps)."""
    low, high = (SLOW_BIT_RATE, int(WIFI_BIT_RATE)) if wifi else (2000000, int(USB_BIT_RATE))
    return int(min(high, max(low, .6 * link_bps)))


def discover_port(adb_path: str, serial: str, ports=(5037, 5038)) -> int:
    for port in ports:
        try:
            out = subprocess.run([adb_path, "-P", str(port), "devices"],
                                 capture_output=True, timeout=10).stdout.decode(errors="ignore")
        except subprocess.TimeoutExpired:
            continue
        if re.search(rf"^{re.escape(serial)}\s+device\b", out, re.M):
            return port
    raise SystemExit(f"Khong tim thay {serial} o trang thai 'device' tren cong {ports}")


def list_phones(adb_path: str, ports=(5037, 5038)) -> List[Tuple[int, str, str]]:
    """[(cong adb, serial, model)] cua moi dien thoai dang ket noi (bo may ao)."""
    found = {}
    for port in ports:
        try:
            out = subprocess.run([adb_path, "-P", str(port), "devices", "-l"],
                                 capture_output=True, timeout=10).stdout.decode(errors="ignore")
        except subprocess.TimeoutExpired:
            continue
        for serial, rest in re.findall(r"^(\S+)\s+device\b(.*)$", out, re.M):
            model = re.search(r"model:(\S+)", rest)
            if not serial.startswith(("emulator-", "127.0.0.1:")):
                found.setdefault(serial, (port, serial, model.group(1) if model else "?"))
    return list(found.values())


def phone_names(adb_path: str, phones: List[Tuple[int, str, str]]) -> dict:
    """{serial adb: ten goi} theo recordings/phones.json ({so serial that: ten}); IP doi thi ten van dung."""
    try:
        with open(os.path.join(REPO_ROOT, "recordings", "phones.json"), encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        return {}
    names = {}
    for port, serial, _ in phones:
        hardware = serial
        if ":" in serial:
            try:
                hardware = Adb(adb_path, port, serial).shell_text("getprop ro.serialno", timeout=8).strip()
            except subprocess.TimeoutExpired:
                pass
        if hardware in known:
            names[serial] = known[hardware]
    return names


def choose_phone(phones: List[Tuple[int, str, str]], ask=input, names: Optional[dict] = None) -> Tuple[int, str]:
    if not phones:
        raise SystemExit("Khong thay dien thoai nao. Cam cap / bat wifi adb roi chay lai.")
    if len(phones) == 1:
        return phones[0][:2]
    print("Dang co nhieu dien thoai:")
    names = names or {}
    phones = sorted(phones, key=lambda p: names.get(p[1], "~"))
    for i, (_, serial, model) in enumerate(phones, 1):
        print(f"  {i}. {names.get(serial, '?'):8} {model}  {serial}")
    while True:
        answer = ask("Ghi tren may so may? ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(phones):
            return phones[int(answer) - 1][:2]


def find_touch_device(adb: Adb) -> Optional[Tuple[str, int, int]]:
    """(/dev/input/eventN, max_x, max_y) cua man hinh cam ung; None neu may giau no (Note10+)."""
    text = adb.shell_text("getevent -pl")
    found = []
    cur_dev, max_x, max_y = None, None, None
    for line in text.splitlines() + ["add device 0: <end>"]:
        m = re.match(r"add device \d+:\s+(\S+)", line)
        if m:
            if cur_dev and max_x and max_y:
                found.append((cur_dev, max_x, max_y))
            cur_dev, max_x, max_y = m.group(1), None, None
            continue
        mx = re.search(r"ABS_MT_POSITION_X\s*:.*max (\d+)", line)
        if mx:
            max_x = int(mx.group(1))
        my = re.search(r"ABS_MT_POSITION_Y\s*:.*max (\d+)", line)
        if my:
            max_y = int(my.group(1))
    return found[0] if found else None


# ---------------------------------------------------------------------------
# Frame source: screenrecord H.264 -> ffmpeg -> BGR frames
# ---------------------------------------------------------------------------
@dataclass
class Frame:
    t: float                # host time luc khung giai ma xong
    img: np.ndarray


class StreamGrabber(threading.Thread):
    def __init__(self, adb: Adb, ffmpeg: str, screen_w: int, screen_h: int, img_w: int,
                 keep_s: float = 4.0, h264_dir: Optional[str] = None, bit_rate: int = int(WIFI_BIT_RATE)):
        super().__init__(daemon=True)
        self.adb, self.ffmpeg = adb, ffmpeg
        self.screen_w, self.screen_h = screen_w, screen_h
        self.img_w = img_w
        self.img_h = round(screen_h * img_w / screen_w / 2) * 2
        self.keep_s = keep_s
        self.h264_dir = h264_dir
        self.buf: Deque[Frame] = collections.deque()
        self.cond = threading.Condition()
        self.stop_evt = threading.Event()
        self.frames_total = 0
        self.restarts = 0
        self.stalls: List[float] = []       # thoi diem phat hien luong bi treo
        self.bit_rate = bit_rate
        self.stall_s = STREAM_STALL_S if bit_rate >= int(WIFI_BIT_RATE) else 2.5 * STREAM_STALL_S
        self._alive_t = time.time()
        self._procs: List[subprocess.Popen] = []

    def _pump(self, src, dst, tee) -> None:
        try:
            while True:
                chunk = src.read1(1 << 16)
                if not chunk:
                    break
                dst.write(chunk)
                if tee:
                    tee.write(chunk)
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            for f in (dst, tee):
                try:
                    f and f.close()
                except OSError:
                    pass

    def _watchdog(self) -> None:
        """screenrecord/adb co the treo ma khong dong pipe -> read() cho mai mai.

        Giet tien trinh de vong lap chinh mo luong moi. Man hinh dung yen cung bi mo
        lai, nhung vo hai: luong moi luon gui ngay mot khung hien tai.
        """
        while not self.stop_evt.wait(0.5):
            if time.time() - self._alive_t <= self.stall_s:
                continue
            self.stalls.append(time.time())
            self._alive_t = time.time()
            for p in list(self._procs):
                try:
                    p.kill()
                except OSError:
                    pass

    def run(self) -> None:
        threading.Thread(target=self._watchdog, daemon=True).start()
        seg = 0
        size = self.img_w * self.img_h * 3
        wifi = ":" in self.adb.serial
        while not self.stop_evt.is_set():
            seg += 1
            sr = subprocess.Popen(
                self.adb.base + ["exec-out", "screenrecord", "--output-format=h264",
                                 "--bit-rate", str(self.bit_rate), "--time-limit", str(STREAM_LIMIT_S), "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            ff = subprocess.Popen(
                [self.ffmpeg, "-hide_banner", "-loglevel", "error", *(WIFI_DECODE if wifi else []), "-f", "h264", "-i", "pipe:0",
                 "-fps_mode", "passthrough", "-vf", f"scale={self.img_w}:{self.img_h}",
                 "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self._procs = [sr, ff]
            self._alive_t = time.time()
            tee = open(os.path.join(self.h264_dir, f"stream_{seg:03d}.h264"), "wb") if self.h264_dir else None
            threading.Thread(target=self._pump, args=(sr.stdout, ff.stdin, tee), daemon=True).start()
            while True:
                data = ff.stdout.read(size)
                if len(data) < size:
                    break
                img = np.frombuffer(data, np.uint8).reshape(self.img_h, self.img_w, 3)
                now = self._alive_t = time.time()
                with self.cond:
                    self.buf.append(Frame(now, img))
                    # giu lai it nhat 1 khung cu (man hinh dung yen thi khong co khung moi)
                    while len(self.buf) > 2 and now - self.buf[1].t > self.keep_s:
                        self.buf.popleft()
                    self.frames_total += 1
                    self.cond.notify_all()
            for p in (sr, ff):
                p.kill()
            if not self.stop_evt.is_set():
                self.restarts += 1

    def stop(self) -> None:
        self.stop_evt.set()
        for p in self._procs:
            try:
                p.kill()
            except OSError:
                pass

    def frame_before(self, t: float) -> Optional[Frame]:
        with self.cond:
            cands = [f for f in self.buf if f.t <= t]
            return cands[-1] if cands else (self.buf[0] if self.buf else None)

    def wait_frame_after(self, t: float, timeout: float = 6.0) -> Optional[Frame]:
        """Khung dau tien den sau t; man hinh dung yen thi lay khung moi nhat."""
        deadline = max(t, time.time()) + timeout
        with self.cond:
            while True:
                for f in self.buf:
                    if f.t >= t:
                        return f
                left = deadline - time.time()
                if left <= 0 or self.stop_evt.is_set():
                    return self.buf[-1] if self.buf else None
                # man hinh tinh: sau t ma khong co khung moi -> khung cuoi van dung
                if time.time() >= t + 0.5 and self.buf:
                    return self.buf[-1]
                self.cond.wait(min(left, 0.1))


# ---------------------------------------------------------------------------
# Touch reader
# ---------------------------------------------------------------------------
@dataclass
class Gesture:
    t_down: float
    t_up: float = 0.0
    points: List[Tuple[float, int, int]] = field(default_factory=list)  # (host_t, touch_x, touch_y)
    max_fingers: int = 1


class TouchReader(threading.Thread):
    """Gom su kien multi-touch protocol B thanh tung cu chi (tu luc 1 ngon cham den khi het ngon)."""

    def __init__(self, adb: Adb, device: str, on_gesture):
        super().__init__(daemon=True)
        self.adb = adb
        self.device = device
        self.on_gesture = on_gesture
        self.proc: Optional[subprocess.Popen] = None
        self.stop_evt = threading.Event()

    def run(self) -> None:
        # Dung "shell" (co pty) de getevent xa dong ngay, khong bi buffer theo khoi.
        self.proc = self.adb.popen("shell", "getevent", "-lt", self.device)
        slots = {}            # slot -> [tracking_id, x, y]
        cur_slot = 0
        gesture: Optional[Gesture] = None
        for raw in iter(self.proc.stdout.readline, b""):
            if self.stop_evt.is_set():
                break
            now = time.time()
            m = EVENT_RE.match(raw.decode("ascii", errors="ignore").strip())
            if not m:
                continue
            _, etype, code, value = m.groups()
            if etype == "EV_ABS":
                val = int(value, 16) if value != "ffffffff" else -1
                if code == "ABS_MT_SLOT":
                    cur_slot = val
                elif code == "ABS_MT_TRACKING_ID":
                    if val == -1:
                        slots.pop(cur_slot, None)
                    else:
                        prev = slots.get(cur_slot)
                        slots[cur_slot] = [val, prev[1] if prev else None, prev[2] if prev else None]
                elif code in ("ABS_MT_POSITION_X", "ABS_MT_POSITION_Y"):
                    s = slots.setdefault(cur_slot, [0, None, None])
                    s[1 if code.endswith("X") else 2] = val
            elif etype == "EV_SYN" and code == "SYN_REPORT":
                active = {k: v for k, v in slots.items() if v[1] is not None and v[2] is not None}
                if active and gesture is None:
                    gesture = Gesture(t_down=now)
                if gesture is not None:
                    if active:
                        gesture.max_fingers = max(gesture.max_fingers, len(active))
                        first = active[min(active)]
                        gesture.points.append((now, first[1], first[2]))
                    if not slots:
                        gesture.t_up = now
                        g, gesture = gesture, None
                        if g.points:
                            self.on_gesture(g)

    def stop(self) -> None:
        self.stop_evt.set()
        if self.proc:
            self.proc.kill()


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Android Touch Sync input log (click chuot tren PC -> `input tap/swipe` qua adb)
# ---------------------------------------------------------------------------
KEYCODE_NAMES = {3: "HOME", 4: "BACK", 66: "ENTER", 67: "DEL", 111: "ESCAPE", 187: "APP_SWITCH",
                 223: "SLEEP", 224: "WAKEUP"}


def default_ats_log() -> str:
    return os.environ.get("ATS_INPUT_LOG") or os.path.join(
        os.path.expanduser("~"), ".android_touch_sync", "input_events.jsonl")


class AtsLogReader(threading.Thread):
    """Doc duoi file JSONL cua Android Touch Sync, chi lay lenh gui toi serial cua minh.

    Goi on_action(kind, pts_screen, t_down, t_up, extra) voi toa do pixel man hinh.
    """

    def __init__(self, path: str, serials, screen_w: int, screen_h: int, on_action):
        super().__init__(daemon=True)
        self.path, self.serials = path, set(serials)     # cung mot may: dia chi wifi va so may USB
        self.screen_w, self.screen_h = screen_w, screen_h
        self.on_action = on_action
        self.stop_evt = threading.Event()
        self.lines_seen = 0
        self._motion: Optional[dict] = None

    def _scale(self, x: int, y: int, w: int, h: int) -> Tuple[int, int]:
        if w and h and (w, h) != (self.screen_w, self.screen_h):
            return round(x * self.screen_w / w), round(y * self.screen_h / h)
        return x, y

    def handle(self, rec: dict) -> None:
        if rec.get("serial") not in self.serials:
            return
        self.lines_seen += 1
        t = float(rec["t"])
        w, h = int(rec.get("w") or 0), int(rec.get("h") or 0)
        parts = str(rec.get("cmd", "")).split()
        if len(parts) < 2 or parts[0] != "input":
            return
        op, a = parts[1], parts[2:]
        try:
            if op == "tap" and len(a) >= 2:
                p = self._scale(int(a[0]), int(a[1]), w, h)
                self.on_action("tap", [p], t, t, {})
            elif op == "swipe" and len(a) >= 4:
                p0 = self._scale(int(a[0]), int(a[1]), w, h)
                p1 = self._scale(int(a[2]), int(a[3]), w, h)
                dur = int(a[4]) / 1000.0 if len(a) >= 5 else 0.3
                kind = "long_press" if p0 == p1 else "swipe"
                self.on_action(kind, [p0, p1], t, t + dur, {})
            elif op == "motionevent" and len(a) >= 3:
                action = a[0].upper()
                p = self._scale(int(a[1]), int(a[2]), w, h)
                if action == "DOWN":
                    self._motion = {"t0": t, "pts": [p]}
                elif self._motion is not None:
                    self._motion["pts"].append(p)
                    if action in ("UP", "CANCEL"):
                        m, self._motion = self._motion, None
                        pts = m["pts"]
                        move = max(np.hypot(px - pts[0][0], py - pts[0][1]) for px, py in pts)
                        dur = t - m["t0"]
                        kind = "swipe" if move > TAP_MAX_MOVE_PX else (
                            "long_press" if dur >= LONG_PRESS_MIN_S else "tap")
                        self.on_action(kind, pts, m["t0"], t, {})
            elif op == "keyevent" and a:
                code = int(a[0])
                self.on_action("key", [], t, t, {"keycode": code, "key": KEYCODE_NAMES.get(code, str(code))})
            elif op == "keycombination" and len(a) >= 2:
                self.on_action("key", [], t, t, {"keycode": [int(a[0]), int(a[1])], "key": "COMBO"})
            elif op == "text":
                self.on_action("text", [], t, t, {"text": " ".join(a)})
        except (ValueError, IndexError):
            pass

    def run(self) -> None:
        f = None
        pos = None
        while not self.stop_evt.is_set():
            if f is None:
                if not os.path.exists(self.path):
                    time.sleep(0.5)
                    continue
                f = open(self.path, "r", encoding="utf-8", errors="ignore")
                # lan dau: bo qua log cu; file moi sau khi xoay vong: doc tu dau
                f.seek(0, os.SEEK_END if pos is None else os.SEEK_SET)
                pos = f.tell()
            line = f.readline()
            if not line:
                try:
                    if os.path.getsize(self.path) < pos:   # file bi xoay vong
                        f.close()
                        f = None
                        continue
                except OSError:
                    pass
                time.sleep(0.05)
                continue
            if not line.endswith("\n"):
                f.seek(pos)        # dong chua ghi xong
                time.sleep(0.05)
                continue
            pos = f.tell()
            try:
                self.handle(json.loads(line))
            except (json.JSONDecodeError, KeyError, TypeError):
                pass
        if f:
            f.close()


# ---------------------------------------------------------------------------
# Keyframes: luu anh moi khi man hinh doi ro ret roi dung yen (bat ke co input hay khong)
# ---------------------------------------------------------------------------
class KeyframeSaver(threading.Thread):
    def __init__(self, grabber: "StreamGrabber", out_dir: str, t0: float,
                 change_thr: float = 8.0, stable_thr: float = 2.0, interval: float = 0.25):
        super().__init__(daemon=True)
        self.grabber, self.out_dir, self.t0 = grabber, out_dir, t0
        self.change_thr, self.stable_thr, self.interval = change_thr, stable_thr, interval
        self.stop_evt = threading.Event()
        self.items: List[dict] = []
        os.makedirs(out_dir, exist_ok=True)

    @staticmethod
    def _sig(img: np.ndarray) -> np.ndarray:
        return cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (54, 114), interpolation=cv2.INTER_AREA).astype(np.int16)

    def _save(self, fr: "Frame") -> None:
        idx = len(self.items) + 1
        name = f"K{idx:04d}.png"
        cv2.imwrite(os.path.join(self.out_dir, name), fr.img)
        self.items.append({"index": idx, "t": round(fr.t - self.t0, 3), "file": f"keyframes/{name}"})

    def run(self) -> None:
        last_saved = None
        prev = None
        while not self.stop_evt.is_set():
            time.sleep(self.interval)
            with self.grabber.cond:
                fr = self.grabber.buf[-1] if self.grabber.buf else None
            if fr is None:
                continue
            sig = self._sig(fr.img)
            if last_saved is None:
                self._save(fr)
                last_saved = prev = sig
                continue
            stable = float(np.abs(sig - prev).mean()) <= self.stable_thr
            changed = float(np.abs(sig - last_saved).mean()) >= self.change_thr
            prev = sig
            if stable and changed:
                self._save(fr)
                last_saved = sig


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------
class Session:
    def __init__(self, args):
        self.args = args
        if args.serial:
            port = args.port or discover_port(args.adb, args.serial)
        else:
            phones = list_phones(args.adb, (args.port,) if args.port else (5037, 5038))
            port, args.serial = choose_phone(phones, names=phone_names(args.adb, phones) if len(phones) > 1 else None)
        self.adb = Adb(args.adb, port, args.serial)
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"{stamp}_{args.name}" if args.name else stamp
        self.out_dir = os.path.join(args.out, name)
        self.frames_dir = os.path.join(self.out_dir, "frames")
        os.makedirs(self.frames_dir, exist_ok=True)
        self.actions: List[dict] = []
        self.pending_note: Optional[str] = None
        self.notes: List[dict] = []
        self.lock = threading.Lock()
        self.save_threads: List[threading.Thread] = []
        self.keyframes: Optional[KeyframeSaver] = None
        self.ats: Optional[AtsLogReader] = None
        self.touch: Optional[TouchReader] = None
        self.t0 = time.time()

    # ---- setup ----
    def probe(self) -> dict:
        model = self.adb.shell_text("getprop ro.product.model").strip()
        wm = self.adb.shell_text("wm size").strip()
        self.hw_serial = self.adb.shell_text("getprop ro.serialno").strip()
        touch = find_touch_device(self.adb)
        if touch is None and self.args.no_ats:
            raise SystemExit("May nay khong cho doc cam ung, can click qua Android Touch Sync (bo --no-ats)")
        dev, mx, my = touch or (None, 0, 0)
        self.touch_dev, self.touch_max = dev, (mx, my)
        print("[recorder] Dang chup anh dau tien...", flush=True)
        png, link = self.adb.screencap(FIRST_SHOT_S)
        wifi = ":" in self.args.serial
        self.bit_rate = stream_bit_rate(link, wifi)
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
        insets = None
        if img is not None:
            self.screen_h, self.screen_w = img.shape[:2]
            cv2.imwrite(os.path.join(self.out_dir, "start.png"), img)   # lossless, dung lam tham chieu
            insets = detect_viewport_insets(img) if detect_viewport_insets else None
        elif png is None and parse_wm_size(wm):         # wifi qua cham: lay khung dau cua luong video thay cho anh chup
            self.screen_w, self.screen_h = parse_wm_size(wm)
        else:
            raise SystemExit("Khong chup duoc man hinh (screencap)")
        self.start_from_video = img is None
        if wifi and self.bit_rate < int(WIFI_BIT_RATE):
            print(f"[recorder] CANH BAO: wifi cua may nay rat cham ({link / 1e6:.1f} Mbps), hinh ghi se mo va tre. Nen cam cap USB, "
                  "hoac tat chieu man hinh cac may khac roi ghi lai.", flush=True)
        self.img_scale = self.args.img_width / self.screen_w
        self.meta = {
            "serial": self.args.serial, "model": model, "wm_size": wm, "adb_port": self.adb.base[2],
            "touch_device": dev, "touch_max": [mx, my],
            "screen_size": [self.screen_w, self.screen_h],
            "image_width": self.args.img_width,
            "norm_size": [NORM_WIDTH, round(self.screen_h * NORM_WIDTH / self.screen_w)],
            "insets_screen_px": list(insets) if insets else None,
            "insets_norm_px": [round(v * NORM_WIDTH / self.screen_w) for v in insets] if insets else None,
            "link_mbps": round(link / 1e6, 2), "start_from_video": self.start_from_video,
            "lag_s": self.args.lag, "after_delay_s": self.args.after_delay,
            "ats_log": None if self.args.no_ats else self.args.ats_log,
            "started_at": _dt.datetime.fromtimestamp(self.t0).isoformat(timespec="seconds"),
        }
        return self.meta

    def _start_from(self, img: np.ndarray) -> None:
        """Khung video dau tien thay cho anh chup lossless; vien den bi nen nen nguong cao hon."""
        cv2.imwrite(os.path.join(self.out_dir, "start.png"), img)
        insets = detect_viewport_insets(img, black_level=20) if detect_viewport_insets else None
        if insets:
            self.meta["insets_screen_px"] = [round(v * self.screen_w / img.shape[1]) for v in insets]
            self.meta["insets_norm_px"] = [round(v * NORM_WIDTH / img.shape[1]) for v in insets]

    def touch_to_screen(self, tx: int, ty: int) -> Tuple[int, int]:
        mx, my = self.touch_max
        return (round(tx * self.screen_w / (mx + 1)), round(ty * self.screen_h / (my + 1)))

    @staticmethod
    def scaled(x: int, y: int, s: float) -> List[int]:
        return [round(x * s), round(y * s)]

    # ---- input sources ----
    def on_touch_gesture(self, g: Gesture) -> None:
        pts = [self.touch_to_screen(x, y) for _, x, y in g.points]
        (x0, y0) = pts[0]
        move = max(np.hypot(px - x0, py - y0) for px, py in pts)
        dur = g.t_up - g.t_down
        if g.max_fingers > 1:
            kind = "multi_touch"
        elif move <= TAP_MAX_MOVE_PX:
            kind = "long_press" if dur >= LONG_PRESS_MIN_S else "tap"
        else:
            kind = "swipe"
        self.record(kind, pts, g.t_down, g.t_up, {"source": "touch", "fingers": g.max_fingers})

    def on_ats_action(self, kind, pts, t_down, t_up, extra) -> None:
        extra = dict(extra, source="ats")
        self.record(kind, pts, t_down, t_up, extra)

    def record(self, kind, pts, t_down, t_up, extra) -> None:
        t = threading.Thread(target=self._save_action, args=(kind, pts, t_down, t_up, extra), daemon=True)
        self.save_threads.append(t)
        t.start()

    # ---- saving ----
    def _save_action(self, kind, pts, t_down, t_up, extra) -> None:
        # `input tap` qua adb mat ~0.3-0.8 s moi co hieu luc -> anh after cho lau hon
        after_delay = self.args.after_delay + (0.5 if extra.get("source") == "ats" else 0.0)
        time.sleep(max(0.0, t_down + self.args.lag - time.time()))
        before = self.grabber.frame_before(t_down + self.args.lag)
        after = self.grabber.wait_frame_after(t_up + after_delay)
        norm_s = NORM_WIDTH / self.screen_w

        with self.lock:
            idx = len(self.actions) + 1
            prev_up = self.actions[-1]["t_up"] if self.actions else None
            note, self.pending_note = self.pending_note, None
            act = {
                "index": idx, "type": kind, **extra,
                "t_down": round(t_down - self.t0, 3), "t_up": round(t_up - self.t0, 3),
                "duration_s": round(t_up - t_down, 3),
                "wait_since_prev_s": round(t_down - self.t0 - prev_up, 3) if prev_up is not None else None,
                "before_frame_age_s": round(t_down - before.t, 3) if before else None,
                "before": None, "after": None, "mark": None,
                "note": note,
            }
            if pts:
                (x0, y0), (x1, y1) = pts[0], pts[-1]
                act.update({
                    "start_px": [x0, y0], "end_px": [x1, y1],
                    "start_img": self.scaled(x0, y0, self.img_scale), "end_img": self.scaled(x1, y1, self.img_scale),
                    "start_norm": self.scaled(x0, y0, norm_s), "end_norm": self.scaled(x1, y1, norm_s),
                })
                if kind in ("swipe", "multi_touch"):
                    step = max(1, len(pts) // 20)
                    act["path_norm"] = [self.scaled(px, py, norm_s) for px, py in pts[::step]] + [act["end_norm"]]
            self.actions.append(act)

        base = os.path.join(self.frames_dir, f"{idx:04d}")
        if before is not None:
            cv2.imwrite(base + "_before.png", before.img)
            act["before"] = f"frames/{idx:04d}_before.png"
            img = before.img.copy()
            s = self.img_scale
            if pts:
                p0 = (round(pts[0][0] * s), round(pts[0][1] * s))
                if kind in ("tap", "long_press"):
                    cv2.circle(img, p0, 22, (0, 0, 255), 3)
                    cv2.circle(img, p0, 3, (0, 0, 255), -1)
                else:
                    cv2.polylines(img, [np.array([(round(px * s), round(py * s)) for px, py in pts], np.int32)],
                                  False, (0, 0, 255), 3)
                    cv2.circle(img, p0, 8, (0, 255, 0), -1)
                    cv2.circle(img, (round(pts[-1][0] * s), round(pts[-1][1] * s)), 8, (0, 0, 255), -1)
            label = f"#{idx} {kind}" + (f" {extra.get('key')}" if kind == "key" else "")
            cv2.putText(img, label, (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 3)
            cv2.imwrite(base + "_mark.jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            act["mark"] = f"frames/{idx:04d}_mark.jpg"
        if after is not None:
            cv2.imwrite(base + "_after.png", after.img)
            act["after"] = f"frames/{idx:04d}_after.png"
        age = act["before_frame_age_s"]
        if age is None or age > 15:
            print(f"  [CANH BAO] anh cua #{idx} da cu {age} s - video co the dang bi treo", flush=True)
        where = f"norm=({act['start_norm'][0]},{act['start_norm'][1]})" if pts else str(extra.get("key", ""))
        print(f"  #{idx:<3} {kind:<11} {where} {t_up - t_down:.2f}s [{extra.get('source')}]"
              f"{'  note=' + note if note else ''}", flush=True)
        self.flush()

    # ---- persistence ----
    def flush(self) -> None:
        with self.lock:
            data = {"meta": self.meta, "actions": self.actions, "notes": self.notes,
                    "keyframes": self.keyframes.items if self.keyframes else []}
            tmp = os.path.join(self.out_dir, "actions.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, os.path.join(self.out_dir, "actions.json"))

    # ---- main loop ----
    def run(self) -> None:
        ffmpeg = self.args.ffmpeg or shutil.which("ffmpeg")
        if not ffmpeg:
            raise SystemExit("Khong tim thay ffmpeg (cai bang: winget install Gyan.FFmpeg)")
        meta = self.probe()
        print(f"[recorder] {meta['model']} {meta['serial']} screen={meta['screen_size']} "
              f"touch={meta['touch_device']} insets(norm)={meta['insets_norm_px']}")
        print(f"[recorder] Luu vao: {self.out_dir}")
        h264_dir = self.out_dir if self.args.video else None
        self.grabber = StreamGrabber(self.adb, ffmpeg, self.screen_w, self.screen_h,
                                     self.args.img_width, h264_dir=h264_dir, bit_rate=self.bit_rate)
        self.grabber.start()
        wait_s = 40                                    # du cho 2-3 lan mo lai luong khi adb nghen
        started = time.time()
        told = False
        while self.grabber.frames_total == 0 and time.time() < started + wait_s:
            time.sleep(0.1)
            if not told and time.time() > started + 8:
                told = True
                print("[recorder] Chua co hinh, dang thu lai...", flush=True)
        if self.grabber.frames_total == 0:
            self.grabber.stop()
            try:
                awake = "Awake" in self.adb.shell_text("dumpsys power | grep mWakefulness=")
            except subprocess.TimeoutExpired:
                awake = None
            why = {True: "Man hinh van sang nen do duong truyen adb bi nghen: tam tat chieu man hinh may nay hoac rut cam lai cap",
                   False: "Man hinh dien thoai dang tat: hay mo man hinh",
                   None: "Dien thoai khong tra loi: rut cam lai cap"}[awake]
            raise SystemExit(f"Khong nhan duoc khung hinh nao sau {wait_s} s. {why}, roi chay lai.")
        if self.start_from_video:
            self._start_from(self.grabber.wait_frame_after(0).img)
        self.keyframes = KeyframeSaver(self.grabber, os.path.join(self.out_dir, "keyframes"), self.t0)
        self.keyframes.start()
        if self.touch_dev:
            self.touch = TouchReader(self.adb, self.touch_dev, self.on_touch_gesture)
            self.touch.start()
        if not self.args.no_ats:
            self.ats = AtsLogReader(self.args.ats_log, {self.args.serial, self.hw_serial} - {""}, self.screen_w, self.screen_h,
                                    self.on_ats_action)
            self.ats.start()
            state = "co" if os.path.exists(self.args.ats_log) else "CHUA CO (cho ATS ghi)"
            print(f"[recorder] Doc click Android Touch Sync: {self.args.ats_log} [{state}]")
        if not self.touch_dev:
            print("[recorder] MAY NAY KHONG DOC DUOC CAM UNG: hay choi bang CHUOT qua Android Touch Sync, "
                  "cham tay len may se KHONG duoc ghi.")
        print("[recorder] DANG GHI. Go ghi chu + Enter de gan cho thao tac KE TIEP; go q + Enter de dung.",
              flush=True)
        try:
            for line in sys.stdin:
                text = line.strip()
                if text.lower() in ("q", "quit", "exit"):
                    break
                if text:
                    with self.lock:
                        self.pending_note = text
                        self.notes.append({"t": round(time.time() - self.t0, 3), "text": text,
                                           "before_action": len(self.actions) + 1})
                    print(f"  [note] -> thao tac #{len(self.actions) + 1}: {text}", flush=True)
        except KeyboardInterrupt:
            pass
        self.shutdown()

    def shutdown(self) -> None:
        print("[recorder] Dang dung...", flush=True)
        if self.touch:
            self.touch.stop()
        if self.ats:
            time.sleep(0.3)
            self.ats.stop_evt.set()
        for t in list(self.save_threads):
            t.join(timeout=10)
        self.keyframes.stop_evt.set()
        self.grabber.stop()
        elapsed = time.time() - self.t0
        self.meta["stopped_at"] = _dt.datetime.now().isoformat(timespec="seconds")
        self.meta["frames_total"] = self.grabber.frames_total
        self.meta["stream_restarts"] = self.grabber.restarts
        self.meta["stream_stalls_t"] = [round(t - self.t0, 1) for t in self.grabber.stalls]
        self.meta["avg_fps"] = round(self.grabber.frames_total / max(elapsed, 1e-6), 1)
        self.meta["ats_lines_for_serial"] = self.ats.lines_seen if self.ats else None
        self.flush()
        print(f"[recorder] Xong: {len(self.actions)} thao tac, {len(self.keyframes.items)} keyframe, "
              f"{self.grabber.frames_total} khung -> {self.out_dir}", flush=True)
        if self.ats and self.ats.lines_seen == 0 and not any(a.get("source") == "touch" for a in self.actions):
            print("[recorder] CANH BAO: khong thay click nao. ATS da chay ban moi (co log input) chua?", flush=True)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Ghi thao tac nguoi choi AOZ (passive, khong gui input).")
    p.add_argument("--serial", default="", help="serial adb (bo trong: tu nhan, hoac hoi khi co nhieu may)")
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from adb_tools import find_adb
    p.add_argument("--adb", default=find_adb() or "adb")
    p.add_argument("--port", type=int, default=0, help="cong adb server (0 = tu do 5037/5038)")
    p.add_argument("--ffmpeg", default="", help="duong dan ffmpeg (mac dinh tim trong PATH)")
    p.add_argument("--name", default="", help="ten session, vd gather_test")
    p.add_argument("--out", default=os.path.join(REPO_ROOT, "recordings"))
    p.add_argument("--img-width", type=int, default=540, help="chieu rong anh luu (px)")
    p.add_argument("--lag", type=float, default=0.15,
                   help="bu do tre video: lay khung den truoc t_down + lag (giay)")
    p.add_argument("--after-delay", type=float, default=1.0, help="giay sau khi nhac tay moi lay anh after")
    p.add_argument("--ats-log", default=default_ats_log(), help="file JSONL input log cua Android Touch Sync")
    p.add_argument("--no-ats", action="store_true", help="khong doc log Android Touch Sync")
    p.add_argument("--video", action="store_true", help="luu them luong video .h264 (xem bang ffplay/VLC)")
    try:
        Session(p.parse_args(argv)).run()
    except subprocess.TimeoutExpired:
        raise SystemExit("Dien thoai khong tra loi kip (wifi yeu hoac mat ket noi). Cam cap USB, hoac tat chieu man hinh "
                         "cac may khac, roi chay lai.")


if __name__ == "__main__":
    main()
