"""Address of a phone in the network: IP, port adb uses, proxy. Read-only; read in the background, never on the UI thread."""
from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from typing import Any, Dict, Optional, Tuple

import wifi_devices

logger = logging.getLogger(__name__)

EVERY_S = 120.0
QUESTION = ("ip -4 -o addr show; echo '#proxy'; settings get global http_proxy; "
            "dumpsys connectivity | grep -m1 -o 'HttpProxy: [^}]*'")
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def parse(text: str) -> Tuple[str, str]:
    """(ip, proxy "host:port") from the answer to QUESTION; empty when there is none."""
    addresses, _, proxy = text.partition("#proxy")
    found = dict(re.findall(r"^\d+:\s*(\S+)\s+inet (\d+\.\d+\.\d+\.\d+)", addresses, re.M))
    found.pop("lo", None)
    ip = next((found[name] for name in sorted(found, key=lambda n: (not n.startswith("wlan"), n))), "")
    for host, port in re.findall(r"^(?:HttpProxy: )?\[?([\w.-]+)\]?[: ](\d+)\b", proxy, re.M):     # "host:8080", "[host] 8080"
        if int(port):
            return ip, f"{host}:{port}"
    return ip, ""


class PhoneNetwork:
    def __init__(self, discovery: Any):
        self._discovery = discovery
        self._known: Dict[str, Dict[str, Any]] = {}
        self._asked: Dict[str, float] = {}
        self._busy: set = set()

    def get(self, serial: str) -> Dict[str, Any]:
        """What is known now. Starts a new reading when that is old; "reading" tells the page to ask again."""
        if serial and serial not in self._busy and time.monotonic() - self._asked.get(serial, -EVERY_S) >= EVERY_S:
            self._busy.add(serial)
            self._asked[serial] = time.monotonic()
            threading.Thread(target=self._work, args=(serial,), name="phone-network", daemon=True).start()
        return {**self._known.get(serial, {}), "reading": serial in self._busy}

    def _work(self, serial: str) -> None:
        try:
            self._known[serial] = self.read(serial)
        except Exception as exc:
            logger.info("network of a phone not read (%s)", type(exc).__name__)
        finally:
            self._busy.discard(serial)

    def _transport(self, serial: str) -> Tuple[Optional[int], str]:
        for port in wifi_devices.PORTS:
            states, names = wifi_devices.canonical(self._discovery._raw_adb_states(port, False))
            if states.get(serial) == "device":
                return port, names[serial]
        return None, ""

    def read(self, serial: str) -> Dict[str, Any]:
        adb = self._discovery._get_adb()
        saved = (wifi_devices.saved().get(serial) or {}).get("address", "")
        server, name = self._transport(serial) if adb else (None, "")
        if server is None:                      # switched off: only the address it had last time
            ip, _, port = saved.partition(":")
            return {"ip": ip, "port": port, "link": "", "proxy": None}
        done = subprocess.run([adb, "-P", str(server), "-s", name, "shell", QUESTION], capture_output=True, timeout=8,
                              creationflags=_FLAGS)
        ip, proxy = parse(done.stdout.decode("utf-8", "ignore"))
        if not wifi_devices.is_wifi(name):
            return {"ip": ip, "port": "", "link": "usb", "proxy": proxy}
        address = name if ":" in name else saved                   # an mDNS name has no port in it
        host, _, port = address.partition(":")
        return {"ip": ip or host, "port": port, "link": "wifi", "proxy": proxy}
