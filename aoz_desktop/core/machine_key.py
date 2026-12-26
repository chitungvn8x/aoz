"""Finds the key of data saved before 2026-12-26, when it depended on a network card.

The old key was made of MachineGuid + uuid.getnode() + PC name + architecture. The node changes when a
network card appears or goes away, often at a restart (farm PC, 2026-12-26). Windows puts the same node
into the ids of recent shortcuts and mounted drives, so the previous value can still be looked up there.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import uuid
from collections import Counter
from typing import Iterator, List

logger = logging.getLogger(__name__)

MAX_NODES = 250                              # about 0.05 s each
_TRACKER = re.compile(rb"\x60\x00\x00\x00\x03\x00\x00\xa0")   # shortcut block that holds the ids
_TIME_GUID = re.compile(r"(?i)[0-9a-f]{8}-[0-9a-f]{4}-1[0-9a-f]{3}-[89ab][0-9a-f]{3}-([0-9a-f]{12})")
_MAC = re.compile(r"(?i)\b(?:[0-9a-f]{2}-){5}[0-9a-f]{2}\b")


def nodes_in_shortcut(data: bytes) -> Iterator[int]:
    for match in _TRACKER.finditer(data):
        for offset in (48, 80):
            guid = data[match.start() + offset:match.start() + offset + 16]
            if len(guid) == 16 and guid[7] >> 4 == 1 and guid[8] >> 6 == 2:
                yield int.from_bytes(guid[10:], "big")


def _shortcut_nodes() -> List[int]:
    found: Counter = Counter()
    appdata, home = os.environ.get("APPDATA", ""), os.path.expanduser("~")
    for root in (os.path.join(appdata, "Microsoft", "Windows", "Recent") if appdata else "",
                 os.path.join(home, "Desktop")):
        for folder, dirs, files in os.walk(root) if root else ():
            if folder.count(os.sep) - root.count(os.sep) >= 2:
                dirs[:] = []
            for name in files:
                if name.lower().endswith((".lnk", "destinations-ms")):
                    try:
                        with open(os.path.join(folder, name), "rb") as f:
                            found.update(nodes_in_shortcut(f.read(20_000_000)))
                    except OSError:
                        continue
    return [node for node, _count in found.most_common()]


def _command_text(command: str) -> str:
    try:
        return subprocess.run(command, shell=True, capture_output=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("latin1")
    except Exception as exc:
        logger.debug("%s failed: %s", command, exc)
        return ""


def possible_old_nodes() -> List[int]:
    """Network-card numbers this PC may have used for the key, the likely ones first."""
    nodes = [uuid.getnode()]
    if sys.platform == "win32":
        adapters = _command_text("getmac /fo csv /nh & ipconfig /all")
        nodes += [int(mac.replace("-", ""), 16) for mac in _MAC.findall(adapters)]
        drives = "".join(_command_text(c) for c in (
            r"reg query HKLM\SYSTEM\MountedDevices",
            r"reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2", "mountvol"))
        nodes += [int(node, 16) for node in _TIME_GUID.findall(drives)]
        nodes += _shortcut_nodes()
    return list(dict.fromkeys(nodes))[:MAX_NODES]
