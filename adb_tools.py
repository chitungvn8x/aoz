"""The app's own adb: <app folder>/platform-tools/adb.exe, so no other program has to stay installed.

setup_windows.bat, update_aoz.bat and run_desktop.bat run this file; it does nothing once adb is there.
Only the standard library: it must also work before the requirements are installed.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from typing import List, Optional

ROOT = os.path.dirname(os.path.abspath(__file__))
OWN_DIR = os.path.join(ROOT, "platform-tools")
OWN_ADB = os.path.join(OWN_DIR, "adb.exe")
# A fixed version, not "latest": same server protocol (1.0.41) as the adb of Xiaowei and LDPlayer, so the
# programs can share a running server instead of killing each other's.
URL = "https://dl.google.com/android/repository/platform-tools_r35.0.2-win.zip"
FILES = ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "libwinpthread-1.dll", "NOTICE.txt")
NEEDED = FILES[:3]


def _known_places() -> List[str]:
    return [os.path.join(drive, sub, "adb.exe") for sub in (
        r"xiaowei_android\tools", r"Android\platform-tools", r"LDPlayer\LDPlayer9") for drive in ("D:\\", "C:\\")]


def find_adb() -> Optional[str]:
    """AOZ_ADB_PATH, the app's own copy, then whatever adb this PC has. None: no adb at all."""
    configured = os.environ.get("AOZ_ADB_PATH", "")
    if os.path.isdir(configured):
        configured = os.path.join(configured, "adb.exe")
    known = _known_places()
    for path in (configured, OWN_ADB, *known[:4], shutil.which("adb"), *known[4:]):
        if path and os.path.isfile(path):
            return path
    return None


def _runs(adb: str) -> bool:
    try:
        return subprocess.run([adb, "version"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def install(url: str = URL) -> str:
    """Download adb from Google and put it into the app folder. An existing copy is kept."""
    if os.path.isfile(OWN_ADB):
        return OWN_ADB
    with urllib.request.urlopen(url, timeout=30) as response:
        packed = io.BytesIO(response.read())
    work = tempfile.mkdtemp(prefix="platform-tools-", dir=ROOT)
    try:
        with zipfile.ZipFile(packed) as archive:
            names = set(archive.namelist())
            for name in FILES:
                if f"platform-tools/{name}" in names:
                    with open(os.path.join(work, name), "wb") as out:
                        out.write(archive.read(f"platform-tools/{name}"))
        missing = [name for name in NEEDED if not os.path.isfile(os.path.join(work, name))]
        if missing or not _runs(os.path.join(work, "adb.exe")):
            raise RuntimeError(f"adb vừa tải không dùng được (thiếu: {missing})")
        os.makedirs(OWN_DIR, exist_ok=True)
        for name in sorted(os.listdir(work), key=lambda n: n == "adb.exe"):   # adb.exe last = complete
            os.replace(os.path.join(work, name), os.path.join(OWN_DIR, name))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return OWN_ADB


def main() -> int:
    if os.path.isfile(OWN_ADB):
        return 0
    if hasattr(sys.stdout, "reconfigure"):   # the console may not know Vietnamese letters
        sys.stdout.reconfigure(errors="replace")
    print(f"[AOZ] Dang tai adb tu Google: {URL}")
    try:
        print(f"[AOZ] Da cai adb: {install()}")
        return 0
    except Exception as exc:
        other = find_adb()
        print(f"[WARNING] Chua cai duoc adb rieng: {exc!r}")
        print(f"[AOZ] Tam dung adb co san: {other}" if other else
              "[ERROR] May khong co adb nao. Kiem tra mang roi chay lai setup_windows.bat.")
        return 0 if other else 1


if __name__ == "__main__":
    sys.exit(main())
