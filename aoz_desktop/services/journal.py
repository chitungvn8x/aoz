"""The log screen: turns the log file of the app into one row per step a person cares about.

The file keeps everything for debugging. Here a task is one row from its start to its end, with the reason of a
failure in words and the picture the bot took at that moment. Reading the file (instead of listening) means the
rows survive a restart of the app.
"""
from __future__ import annotations

import base64
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from aoz_desktop.core import debug_frames
from aoz_desktop.services import journal_text as words

LOG_DIR = Path(debug_frames._BASE_DIR).parent
MAX_ROWS = 1500
MAX_READ = 6_000_000            # bytes read of a file at the first look, about two busy days
MAX_RAW = 25                    # log lines kept with a row, for "Chi tiết kỹ thuật"
PICTURE_WIDTH = 900
_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:[.,]\d+)? \[(\w+)\] \[[^\]]*\] \[([^\]]+)\]\[([A-Z]+)\] (.*)$")
_PICTURE = re.compile(r"^(\d\d)(\d\d)(\d\d)\d{3}_(.+)\.png$")
_ORDER = ("blocked", "fail2", "fail1", "startup", "exit", "entry")      # the most telling picture first


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text))[:60]             # like debug_frames


class Journal:
    def __init__(self, log_dir: Path, account_name: Callable[[str], str], task_name: Callable[[str], str]):
        self.log_file = Path(log_dir) / "aoz_desktop.log"
        self.pictures = Path(log_dir) / "debug_frames"
        self._account_name, self._task_name = account_name, task_name
        self.rows: List[Dict[str, Any]] = []
        self._rev = self._made = self._offset = 0
        self._head = b""
        self._task: Dict[str, Dict[str, Any]] = {}
        self._login: Dict[str, Dict[str, Any]] = {}
        self._stop: Dict[str, Dict[str, Any]] = {}
        self._turn: Dict[str, Dict[str, Any]] = {}
        self._city: Dict[str, str] = {}
        self._files: Dict[str, Tuple[float, List[Tuple[float, str, str]]]] = {}

    # -- reading ------------------------------------------------------------------------------------
    def update(self) -> None:
        """Take in what was written since the last call; the first time also the day before."""
        if not self._made and not self._offset:
            older = sorted(self.log_file.parent.glob(self.log_file.name + ".*"))[-1:]
            for path in older:
                self._take(path.read_bytes()[-MAX_READ:])
        try:
            with self.log_file.open("rb") as file:
                head = file.read(64)
                if head[:len(self._head)] != self._head or file.seek(0, 2) < self._offset:
                    self._offset = 0                    # a new day began
                self._head = head
                self._offset = max(self._offset, file.tell() - MAX_READ)
                file.seek(self._offset)
                data = file.read()
        except OSError:
            return
        whole = data.rfind(b"\n") + 1                   # the last line may still be growing
        self._offset += whole
        self._take(data[:whole])

    def _take(self, data: bytes) -> None:
        for line in data.decode("utf-8", "replace").splitlines():
            match = _LINE.match(line) if "][" in line else None
            if match:
                at = time.mktime(time.strptime(match.group(1), "%Y-%m-%d %H:%M:%S"))
                self.feed(at, match.group(2), match.group(3), match.group(4), match.group(5))
        if len(self.rows) > MAX_ROWS:
            self.rows = self.rows[-MAX_ROWS:]

    def since(self, rev: int) -> Dict[str, Any]:
        self.update()
        rows = [self._public(r) for r in self.rows if r["rev"] > rev]
        return {"rev": self._rev, "first": self.rows[0]["id"] if self.rows else 0, "rows": rows}

    def _public(self, row: Dict[str, Any]) -> Dict[str, Any]:
        out = {k: v for k, v in row.items() if k not in ("raw", "note_ok")}
        out["image"] = bool(self.images(row)) if row["kind"] in ("warn", "error", "block") else False
        return out

    def detail(self, row_id: int) -> Dict[str, Any]:
        row = next((r for r in self.rows if r["id"] == row_id), None)
        return {"raw": row["raw"], "images": self.images(row)} if row else {"raw": [], "images": []}

    # -- rows ---------------------------------------------------------------------------------------
    def _touch(self, row: Dict[str, Any], line: str, **changes: Any) -> Dict[str, Any]:
        self._rev += 1
        row.update(changes, rev=self._rev)
        if line and len(row["raw"]) < MAX_RAW:
            row["raw"].append(line)
        return row

    def _add(self, at: float, profile: str, line: str, kind: str, title: str, note: str = "", **more: Any) -> Dict[str, Any]:
        self._made += 1
        row = {"id": self._made, "rev": 0, "at": at, "end": None, "profile": profile, "city": self._city.get(profile, ""),
               "kind": kind, "title": title, "note": note, "step": "", "task": "", "code": "", "raw": [], **more}
        self.rows.append(row)
        return self._touch(row, line)

    def _close_task(self, profile: str, at: float) -> None:
        row = self._task.pop(profile, None)
        if row:
            kind = {"run": "ok"}.get(row["kind"], row["kind"])
            self._touch(row, "", end=at, kind=kind)

    def _city_of(self, account_id: str, profile: str) -> None:
        name = self._account_name(account_id)
        if name:
            self._city[profile] = name

    def _block(self, at: float, profile: str, line: str, reason: str) -> None:
        """Several lines tell about one stop; the last one ("BLOCKED") carries the whole reason."""
        code, note = words.reason_text(reason)
        if code == "MANUAL_LOCK":
            self._add(at, profile, line, "info", "Bạn đã khóa máy này", "Bot bỏ qua máy cho tới khi bạn mở khóa")
            return
        row = self._stop.get(profile)
        if row and at - row["at"] < 60:
            known = row["code"] or row["note"] != words.reason_text("")[1]
            better = code or not known
            self._touch(row, line, **({"note": note, "code": code or row["code"]} if better else {}))
        else:
            self._stop[profile] = self._add(at, profile, line, "block", "Máy dừng, cần xử lý", note, code=code)

    def feed(self, at: float, level: str, profile: str, tag: str, message: str) -> None:
        line = f"{time.strftime('%H:%M:%S', time.localtime(at))} [{level}] [{tag}] {message}"
        handler = getattr(self, "_on_" + tag.lower(), None)
        if handler:
            handler(at, level, profile, message, line)

    # -- one method for each tag of the engine -------------------------------------------------------
    def _on_runner(self, at, level, profile, message, line):
        if "worker started" in message:
            self._add(at, profile, line, "info", "Bắt đầu chạy máy")
        elif "worker stopped" in message:
            self._close_task(profile, at)
            self._add(at, profile, line, "info", "Đã dừng chạy")

    def _on_device(self, at, level, profile, message, line):
        match = re.search(r"attempt (\d+)/(\d+) failed", message)
        if match:
            self._add(at, profile, line, "warn", "Chưa kết nối được với máy", f"Thử lần {match.group(1)} trên {match.group(2)}")
        elif "permanently lost" in message:
            self._block(at, profile, line, "[ERR_DEVICE_CONNECT_RETRY_EXHAUSTED]")

    def _on_startup(self, at, level, profile, message, line):
        if level == "ERROR":
            code = "ERR_STARTUP_ACCOUNT_MISMATCH" if "mismatch" in message else ""
            self._block(at, profile, line, f"[{code}]" if code else message)

    def _on_account(self, at, level, profile, message, line):
        row = self._login.get(profile)
        match = re.match(r"Switching account on .* to '([^']*)'", message)
        if match:
            self._city_of(match.group(1), profile)
            self._login[profile] = self._add(at, profile, line, "run", "Đăng nhập tài khoản")
        elif row is None:
            if level in ("WARNING", "ERROR") and words._ACCENT.search(message):
                self._add(at, profile, line, "warn" if level == "WARNING" else "error", "Đăng nhập tài khoản", message)
        elif message.startswith("Successfully switched"):
            self._touch(self._login.pop(profile), line, end=at, kind="ok", note="")
        elif " FAILED: " in message:
            code = re.search(r"\((ERR[-_][A-Z0-9_-]+)\)", message)
            code = code.group(1) if code else ""
            self._touch(row, line, end=at, kind="error", code=code, note=words.code_text(code) or "Không đổi được tài khoản")
        elif "identity verification failed" in message:
            self._touch(row, line, end=at, kind="error", note=message.split("). ", 1)[-1])
        elif re.match(r"Chưa vào được|Đổi tài khoản chưa được", message):
            self._touch(row, line, note=". ".join(filter(None, (row["note"].rstrip("."), message))))
        else:
            self._touch(row, line)

    def _on_game(self, at, level, profile, message, line):
        self._add(at, profile, line, {"ERROR": "error", "WARNING": "warn"}.get(level, "ok"), "Game",
                  re.sub(r" \(đang hiện [^)]*\)", "", re.sub(r" \([A-Z_:. ]+\)", "", message)))

    def _on_create(self, at, level, profile, message, line):
        if level != "INFO" or re.match(r"'.*' chưa chơi phần mở đầu", message):
            self._add(at, profile, line, "warn" if level != "INFO" else "info", "Tạo tài khoản", words.with_accents(message))

    def _on_milestone(self, at, level, profile, message, line):
        bad = "không tìm được" in message
        self._add(at, profile, line, "warn" if bad else "ok", "Cột mốc", words.with_accents(message))

    def _on_script(self, at, level, profile, message, line):
        match = re.match(r"Starting script '(.*)' for account '([^']*)'", message)
        if match:
            self._close_task(profile, at)
            self._city_of(match.group(2), profile)
            self._add(at, profile, line, "head", match.group(1))
            return
        match = re.match(r"Script '(.*)': (COMPLETED\w*); errors=(.*)", message)
        if match:
            self._close_task(profile, at)
            bad = [name for name, result in re.findall(r"'task_name': '([^']*)'.*?'result_type': '([^']*)'", match.group(3))
                   if result not in words.SKIP]
            self._add(at, profile, line, "warn" if bad else "ok", f"Xong kịch bản {match.group(1)}",
                      f"{len(bad)} việc không làm được: {', '.join(dict.fromkeys(bad))}" if bad else "")
        elif "stopped by user" in message or "halted by user" in message:
            self._close_task(profile, at)
            self._add(at, profile, line, "info", "Bạn đã bấm dừng kịch bản")
        elif "due to account switch failure" in message:
            self._block(at, profile, line, "[ERR_ACCOUNT_SWITCH_FAILED]")

    def _on_scheduler(self, at, level, profile, message, line):
        if not re.match(r"Lượt kế tiếp|Đã triệu hồi", message):
            return
        self._close_task(profile, at)
        head, _, note = message.partition(". " if ". " in message else ", ")
        match = re.match(r"Lượt kế tiếp: '(.*)' lúc (\d\d:\d\d):\d\d", message)
        if match:
            row = self._turn.get(profile)
            title = f"Chờ đến lượt {match.group(1)} lúc {match.group(2)}"
            note = note[:1].upper() + note[1:].rstrip(".")
            if row and row["title"] == title and at - row["at"] < 900:
                self._touch(row, line, note=note)
            else:
                self._turn[profile] = self._add(at, profile, line, "wait", title, note, city=match.group(1))
        else:
            self._add(at, profile, line, "info", "Thu thập", message)

    def _on_task(self, at, level, profile, message, line):
        match = re.match(r"Running '([^']*)' \((.*)\)\.\.\.", message)
        if match:
            self._close_task(profile, at)
            key, step = match.groups()
            number = re.match(r"Task (\d+/\d+)", step)
            extra = re.search(r"\(([^()]*)\)$", step if number else f"({step})")
            self._task[profile] = self._add(at, profile, line, "run", self._task_name(key), task=key,
                                            step=number.group(1) if number else "", extra=extra.group(1) if extra else "")
            return
        row = self._task.get(profile)
        match = re.match(r"Task '([^']*)' skipped: (.*)", message)
        if match:
            code, note = words.split_summary(re.sub(r"^Bỏ qua: ", "", match.group(2)))
            note = note[:1].upper() + note[1:]
            if row and row["task"] == match.group(1):
                self._touch(row, line, kind="skip", note=note or row["note"])
            else:
                self._close_task(profile, at)
                self._task[profile] = self._add(at, profile, line, "skip", self._task_name(match.group(1)), note, task=match.group(1))
            return
        if not row:
            return
        match = re.match(r"Task '[^']*' failed on attempt 1 \((\w*); error_code=(\S+); summary=(.*)\)\. Checking", message)
        if match:
            self._touch(row, line, kind="warn", code=match.group(1), tried=True,
                        note=words.failure_text(*match.groups()) + ", đang thử lại")
            return
        match = re.search(r"reached terminal result (\w+)", message)
        if match and match.group(1) in words.SKIP:
            self._touch(row, line, kind="skip", note=words.SKIP[match.group(1)])
        else:
            self._touch(row, line)

    def _on_event(self, at, level, profile, message, line):
        row = self._task.get(profile)
        if not row or not message.startswith("COMPLETED: "):
            return
        if message.startswith("COMPLETED: Monster attack") and row["task"] != "monster_task":
            # The other tasks fill the time while its marches are out: the result comes under one of them.
            row = next((r for r in reversed(self.rows) if r["profile"] == profile and r["task"] == "monster_task"), row)
        code, note = words.split_summary(message[11:])
        if code in words.FAIL:
            self._touch(row, line, code=code)            # the engine says next what it makes of it
        elif code in words.SKIP:
            self._touch(row, line, kind="skip", note=note)
        elif code or note:
            again = "Lần thử lại đã được" if row.get("tried") else ""
            self._touch(row, line, kind="ok", note=". ".join(filter(None, (again, note))))
        else:
            self._touch(row, line)

    def _on_recovery(self, at, level, profile, message, line):
        row = self._task.get(profile)
        match = re.match(r"Task '([^']*)' failed \((\w*); error_code=(\S+); summary=(.*)\)\. Executing", message)
        if match and row:
            key, result, code, summary = match.groups()
            if result in words.SKIP:
                self._touch(row, line, kind="skip", note=words.SKIP[result])
            else:
                self._touch(row, line, kind="error", code=result,
                            note=words.failure_text(result, code, summary) + ". Đã bỏ qua việc này")
        elif "Marking profile BLOCKED: " in message:
            self._block(at, profile, line, message.split("BLOCKED: ", 1)[1])
        elif row:
            self._touch(row, line)

    def _on_boundary(self, at, level, profile, message, line):
        row = self._task.get(profile)
        if row:
            self._touch(row, line)
        if level == "ERROR":
            if row:
                self._touch(row, "", kind="error", note=words.reason_text(message)[1].rstrip("."))
            self._block(at, profile, line, message)

    def _on_blocked(self, at, level, profile, message, line):
        self._block(at, profile, line, message)

    # -- pictures -----------------------------------------------------------------------------------
    def _taken(self, day: str) -> List[Tuple[float, str, str]]:
        """[(time, what the name says, path)] of one day; the folder is read again when it changed."""
        folder = self.pictures / day
        try:
            stamp = folder.stat().st_mtime
        except OSError:
            return []
        known = self._files.get(day)
        if not known or known[0] != stamp:
            start = time.mktime(time.strptime(day, "%Y%m%d"))
            found = []
            for path in folder.iterdir():
                match = _PICTURE.match(path.name)
                if match:
                    h, m, s = (int(x) for x in match.groups()[:3])
                    found.append((start + h * 3600 + m * 60 + s, match.group(4), f"{day}/{path.name}"))
            known = self._files[day] = (stamp, sorted(found))
        return known[1]

    def images(self, row: Dict[str, Any]) -> List[Dict[str, str]]:
        """What the bot photographed while this row was going on, the most telling one first."""
        begin, end = row["at"] - 1, (row["end"] or row["at"] + 1800) + 5
        if row["kind"] == "block" or not row["task"]:
            begin, end = row["at"] - 90, max(row["end"] or 0, row["at"]) + 15
        owner = _safe(row["profile"]) + "_"
        got = []
        for day in dict.fromkeys(time.strftime("%Y%m%d", time.localtime(t)) for t in (begin, end)):
            for at, name, path in self._taken(day):
                if begin <= at <= end and name.startswith(owner) and _safe(row["task"]) in name:
                    rank = next((i for i, word in enumerate(_ORDER) if f"_{word}" in name[len(owner) - 1:]), len(_ORDER))
                    got.append((rank, -at, path))
        return [{"path": path, "at": time.strftime("%H:%M:%S", time.localtime(-at))} for _, at, path in sorted(got)[:8]]

    def picture(self, name: str) -> Optional[str]:
        """The picture as a data URI; only files of the picture folder."""
        if not re.fullmatch(r"\d{8}/[A-Za-z0-9_.-]+\.png", name or "") or ".." in name:
            return None
        import cv2
        import numpy as np

        try:
            image = cv2.imdecode(np.fromfile(str(self.pictures / name), np.uint8), cv2.IMREAD_COLOR)
        except OSError:
            return None                                 # cleaned up: only the newest 400 are kept
        if image is None:
            return None
        if image.shape[1] > PICTURE_WIDTH:
            image = cv2.resize(image, (PICTURE_WIDTH, round(image.shape[0] * PICTURE_WIDTH / image.shape[1])), interpolation=cv2.INTER_AREA)
        ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return "data:image/jpeg;base64," + base64.b64encode(data.tobytes()).decode("ascii") if ok else None
