"""What the "wall of phones" screens need besides the farm data: look settings, small screens, version."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Optional

import cv2

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
NEWS_FILE = ROOT / "aoz_desktop" / "web" / "co_gi_moi.json"
CHOICES = {"theme": ("dark", "light"), "layout": ("goc", "gon", "dong")}      # the first one is the default
LOOK_KEYS = ("dv", "co")
THUMB_WIDTH = 230
THUMB_GAP_S = 10.0                  # between two small pictures of one phone
KEEP_GAP_S = 60.0                   # between two writes of the picture of one farm
MAP_GAP_S = 60.0                    # the scanned map is read again after this
_version: Optional[Dict[str, Any]] = None


class LookSettings:
    """Kept with the app data: the web page starts with an empty localStorage each time."""

    def __init__(self, storage: Any):
        self.storage = storage

    def _load(self) -> Dict[str, Any]:
        saved = self.storage.load_raw_setting("wall_ui", None)
        return dict(saved) if isinstance(saved, dict) else {}

    def read(self) -> Dict[str, Any]:
        saved = self._load()
        out = {key: saved.get(key) if saved.get(key) in values else values[0] for key, values in CHOICES.items()}
        looks = saved.get("looks")
        out["looks"] = looks if isinstance(looks, dict) else {}
        return out

    def choose(self, key: str, value: str) -> None:
        if value in CHOICES.get(key, ()) and value != self.read()[key]:
            self.storage.save_raw_setting("wall_ui", {**self._load(), key: value})

    def set_look(self, profile_id: str, look: Any) -> None:
        clean = {k: str(look[k])[:20] for k in LOOK_KEYS if look.get(k)} if isinstance(look, dict) else {}
        if profile_id and clean:
            looks = {**self.read()["looks"], profile_id: clean}
            self.storage.save_raw_setting("wall_ui", {**self._load(), "looks": looks})


class ScreenThumbs:
    """Small copies of the newest pictures the bot itself took. Never asks a phone for a picture.

    One per farm ("profile/account"), kept in `folder`, so every farm shows its own screen after a restart, too.
    """

    def __init__(self, get_runners, folder: Optional[Path] = None):
        self._get_runners = get_runners
        self._folder = Path(folder) if folder else None
        self._made: Dict[str, Any] = {}          # key -> (number, picture, id of the frame, time)
        self._kept: Dict[str, float] = {}        # key -> time of the last write
        self._number = 0
        for file in sorted(self._folder.glob("*@*.jpg")) if self._folder and self._folder.is_dir() else []:
            try:
                self._add(file.stem.replace("@", "/"), file.read_bytes(), None, 0.0)
            except OSError as exc:
                logger.info("thumb: kept picture not read (%s)", type(exc).__name__)

    def _add(self, key: str, jpg: bytes, frame: Any, now: float) -> None:
        self._number += 1
        self._made[key] = (self._number, "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii"), frame, now)

    def _keep(self, key: str, jpg: bytes, now: float) -> None:
        if not self._folder or not re.fullmatch(r"[\w-]+/[\w-]+", key) or now - self._kept.get(key, -KEEP_GAP_S) < KEEP_GAP_S:
            return
        self._kept[key] = now
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            part = self._folder / "new.tmp"
            part.write_bytes(jpg)
            os.replace(part, self._folder / (key.replace("/", "@") + ".jpg"))
        except OSError as exc:
            logger.info("thumb: picture not kept (%s)", type(exc).__name__)

    def _refresh(self) -> None:
        now = time.monotonic()
        for profile_id, runner in list((self._get_runners() or {}).items()):
            account_id = getattr(runner, "_current_account_id", None)
            key = f"{profile_id}/{account_id}" if account_id else profile_id
            old = self._made.get(key)
            if old and now - old[3] < THUMB_GAP_S:
                continue
            try:
                frame = getattr(getattr(runner, "_device_adapter", None), "_last_raw_screenshot", None)
                if not hasattr(frame, "shape") or (old and old[2] == id(frame)):
                    continue
                height, width = frame.shape[:2]
                small = cv2.resize(frame, (THUMB_WIDTH, round(height * THUMB_WIDTH / width)),
                                   interpolation=cv2.INTER_AREA)
                if small.std() < 8:              # black while the game starts: the older picture says more
                    continue
                ok, data = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
            except Exception as exc:             # the adapter refuses while the bot is stopping
                logger.debug("thumb: no picture (%s)", type(exc).__name__)
                continue
            if ok:
                self._add(key, data.tobytes(), id(frame), now)
                self._keep(key, data.tobytes(), now)

    def newer_than(self, number: int) -> Dict[str, Any]:
        self._refresh()
        return {"number": self._number,
                "screens": {pid: made[1] for pid, made in self._made.items() if made[0] > number}}


class CityMap:
    """Coordinates of the own cities from the map the city search has scanned (city_map.db, only read here)."""

    def __init__(self, path: Path):
        self._path = Path(path)
        self._cities: Dict[str, Any] = {}
        self._read_at = -MAP_GAP_S

    def _refresh(self) -> None:
        now = time.monotonic()
        if now - self._read_at < MAP_GAP_S:
            return
        self._read_at = now
        if not self._path.exists():
            return
        try:
            db = sqlite3.connect(f"{self._path.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
            try:
                rows = db.execute("SELECT name, x, y, last_seen FROM cities WHERE name IS NOT NULL").fetchall()
            finally:
                db.close()
        except sqlite3.Error as exc:
            logger.info("city map not read (%s)", type(exc).__name__)
            return
        cities: Dict[str, Any] = {}
        for name, x, y, seen in rows:            # two cities of the same name: nobody knows which one is ours
            key = str(name).strip().casefold()
            cities[key] = None if key in cities else (str(round(x)), str(round(y)), seen)
        self._cities = cities

    def fill(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Puts them into the dashboard rows, for accounts without coordinates typed in by the user."""
        self._refresh()
        for row in data.get("rows", []):
            for account in [*(row.get("accounts") or []), row.get("account") or {}]:
                if account.get("coord_x") and account.get("coord_y"):
                    continue
                found = self._cities.get(str(account.get("name") or "").strip().casefold())
                if found:
                    account["coord_x"] = account["x"] = found[0]
                    account["coord_y"] = account["y"] = found[1]
                    account["coord_seen_at"] = found[2]
        return data


def _git(*args: str) -> str:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8",
                          timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.stdout.strip() if done.returncode == 0 else ""


def app_version() -> Dict[str, Any]:
    """{"build": number of commits, "date": dd/mm/yyyy, "news": [{"date", "items"}]}; empty when git is missing."""
    global _version
    if _version is None:
        version: Dict[str, Any] = {"build": "", "date": "", "news": []}
        try:
            version["build"] = _git("rev-list", "--count", "HEAD")
            version["date"] = _git("log", "-1", "--format=%cd", "--date=format:%d/%m/%Y")
        except (OSError, subprocess.SubprocessError) as exc:
            logger.info("version: git not usable (%s)", type(exc).__name__)
        try:
            version["news"] = json.loads(NEWS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.info("version: no news file (%s)", type(exc).__name__)
        _version = version
    return _version
