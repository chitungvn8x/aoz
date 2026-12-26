"""
DeviceDiscoveryService: Real device enumeration for LDPlayer and Phone Farm.
Allowed: ldconsole list2, adb devices, adb shell getprop (read-only, no game interaction).
NOT allowed: tap, swipe, keyevent, game interaction, hardcoded device IDs.
"""
from __future__ import annotations

import sys
import os
import re
import subprocess
import shutil
import logging
import threading
from typing import List, Optional, Tuple

import wifi_devices
from adb_tools import OWN_ADB
from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind, ConnectionState

logger = logging.getLogger(__name__)

_SUBPROCESS_FLAGS = 0x08000000 if sys.platform == "win32" else 0


def _find_ldconsole() -> Optional[str]:
    env_path = os.environ.get("LDPLAYER_CONSOLE")
    if env_path and os.path.isfile(env_path):
        return env_path
    candidates = [
        r"D:\LDPlayer\LDPlayer9\ldconsole.exe",
        r"C:\LDPlayer\LDPlayer9\ldconsole.exe",
        r"D:\leidian\LDPlayer9\ldconsole.exe",
        r"C:\leidian\LDPlayer9\ldconsole.exe",
        r"E:\LDPlayer\LDPlayer9\ldconsole.exe",
        r"E:\leidian\LDPlayer9\ldconsole.exe",
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    for name in ("ldconsole.exe", "dnconsole.exe"):
        found = shutil.which(name)
        if found:
            return found
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for sub in (
                r"Software\XuanZhi\LDPlayer9",
                r"Software\leidian\LDPlayer9",
                r"SOFTWARE\WOW6432Node\XuanZhi\LDPlayer9",
            ):
                try:
                    with winreg.OpenKey(root, sub) as key:
                        install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
                        c = os.path.join(install_dir, "ldconsole.exe")
                        if os.path.isfile(c):
                            return c
                except Exception:
                    pass
    except Exception:
        pass
    return None


def _find_adb() -> Optional[str]:
    env_path = os.environ.get("ADB_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path
    ldconsole = _find_ldconsole()
    if ldconsole:
        ld_adb = os.path.join(os.path.dirname(ldconsole), "adb.exe")
        if os.path.isfile(ld_adb):
            return ld_adb
    candidates = [
        OWN_ADB,
        r"D:\LDPlayer\LDPlayer9\adb.exe",
        r"C:\LDPlayer\LDPlayer9\adb.exe",
        r"D:\xiaowei_android\tools\adb.exe",
        r"C:\xiaowei_android\tools\adb.exe",
        r"D:\Android\platform-tools\adb.exe",
        r"C:\Android\platform-tools\adb.exe",
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    found = shutil.which("adb")
    if found:
        return found
    return None


class DeviceDiscoveryService:
    """Real device enumeration — no mocks, no hardcoded IDs."""

    def __init__(self):
        self._adb_path: Optional[str] = None
        self._ldconsole_path: Optional[str] = None
        self._phone_info_cache: dict = {}
        self._transports: dict = {}          # (port, hardware serial) -> name adb uses (USB serial or ip:port)

    def _get_ldconsole(self) -> Optional[str]:
        if self._ldconsole_path is None:
            self._ldconsole_path = _find_ldconsole()
        return self._ldconsole_path

    def _get_adb(self) -> Optional[str]:
        if self._adb_path is None:
            self._adb_path = _find_adb()
        return self._adb_path

    def discover_ldplayer_instances(self) -> List[DeviceDescriptor]:
        """
        Enumerate LDPlayer instances via `ldconsole list2`.
        list2 CSV schema: index,title,top_hwnd,bind_hwnd,running(1/0),pid,vbox_pid,[width,height,dpi,...]
        """
        ldconsole = self._get_ldconsole()
        if not ldconsole:
            logger.warning("ldconsole.exe not found — LDPlayer discovery skipped.")
            return []
        try:
            result = subprocess.run(
                [ldconsole, "list2"],
                capture_output=True, text=True, timeout=15, shell=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
        except Exception as e:
            logger.error("ldconsole list2 failed: %s", e)
            return []
        if result.returncode != 0:
            logger.warning("ldconsole list2 rc=%d: %s", result.returncode, result.stderr.strip())
            return []

        adb_states = self._get_all_adb_states(port=5037)
        descriptors = []
        for line in result.stdout.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(",")
            if len(parts) < 5:
                continue
            try:
                idx = int(parts[0].strip())
            except ValueError:
                continue
            instance_name = parts[1].strip() if len(parts) > 1 else f"Instance-{idx}"
            is_running = parts[4].strip() == "1" if len(parts) > 4 else False
            resolution = None
            dpi = None
            if len(parts) > 8:
                try:
                    w = int(parts[7].strip())
                    h = int(parts[8].strip())
                    if w > 0 and h > 0:
                        if w > h:
                            w, h = h, w  # normalize to portrait
                        resolution = f"{w}x{h}"
                except (ValueError, IndexError):
                    pass
            if len(parts) > 9:
                try:
                    dpi = int(parts[9].strip())
                except (ValueError, IndexError):
                    pass
            # ADB serial convention for LDPlayer: emulator-5554, 5556, ...
            serial = f"emulator-{5554 + idx * 2}"
            adb_state = adb_states.get(serial)

            # Fallback resolution/dpi query via ADB only if running and list2 didn't provide it
            if is_running and (not resolution or resolution == "0x0") and adb_state == "device":
                adb_bin = self._get_adb()
                if adb_bin:
                    _, q_res, q_dpi = self._get_phone_info(adb_bin, 5037, serial)
                    if q_res:
                        resolution = q_res
                    if q_dpi:
                        dpi = q_dpi

            conn_state = ConnectionState.DISCOVERED
            if adb_state == "device":
                conn_state = ConnectionState.CONNECTED
            elif adb_state == "offline":
                conn_state = ConnectionState.OFFLINE
            elif adb_state == "unauthorized":
                conn_state = ConnectionState.UNAUTHORIZED

            desc = DeviceDescriptor(
                device_id=instance_name if instance_name else serial,
                device_kind=DeviceKind.LDPLAYER,
                display_name=instance_name or f"LDPlayer {idx}",
                serial=serial,
                instance_index=idx,
                instance_name=instance_name,
                connection_state=conn_state,
                resolution=resolution,
                dpi=dpi,
                is_running=is_running,
                adb_state=adb_state,
                metadata={"ldconsole_path": ldconsole},
            )
            descriptors.append(desc)
            logger.info("Found LDPlayer '%s' idx=%d running=%s serial=%s res=%s dpi=%s",
                        instance_name, idx, is_running, serial, resolution, dpi)
        return descriptors

    def _parse_adb_devices_output(self, stdout: str) -> dict:
        """Parse adb devices output robustly, ignoring daemon logs and non-device lines."""
        states = {}
        in_devices_list = False
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("*"):
                continue
            if "list of devices attached" in line.lower():
                in_devices_list = True
                continue
            if in_devices_list:
                parts = line.split()
                if len(parts) >= 2 and not parts[0].startswith("*"):
                    serial, state = parts[0].strip(), parts[1].strip()
                    # Filter out any non-serial / non-status text
                    if state.lower() in ("device", "offline", "unauthorized", "recovery", "sideload", "bootloader", "authorizing"):
                        states[serial] = state
        return states

    def _ensure_adb_server(self, port: int) -> bool:
        """Safely ensure ADB server is running on target port."""
        adb = self._get_adb()
        if not adb:
            return False
        try:
            r = subprocess.run(
                [adb, "-P", str(port), "start-server"],
                capture_output=True, text=True, timeout=3, shell=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
            return r.returncode == 0
        except Exception as e:
            logger.warning("Failed to start ADB server on port %d: %s", port, e)
            return False

    def _get_all_adb_states(self, port: int = 5037, allow_retry: bool = True) -> dict:
        """States by hardware serial: a phone connected over wifi keeps the serial its profile knows."""
        states, names = wifi_devices.canonical(self._raw_adb_states(port, allow_retry))
        self._transports = {k: v for k, v in self._transports.items() if k[0] != port}
        self._transports.update({(port, serial): name for serial, name in names.items()})
        return states

    def _raw_adb_states(self, port: int = 5037, allow_retry: bool = True) -> dict:
        """Fetch all ADB devices and their states for a port in one call with auto-server start."""
        adb = self._get_adb()
        if not adb:
            return {}
        try:
            result = subprocess.run(
                [adb, "-P", str(port), "devices"],
                capture_output=True, text=True, timeout=3, shell=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
            if result.returncode == 0:
                return self._parse_adb_devices_output(result.stdout)

            # If returncode != 0, verify/start server and retry once
            if allow_retry:
                logger.info("Attempting to verify/start ADB server on port %d...", port)
                self._ensure_adb_server(port)
                retry_res = subprocess.run(
                    [adb, "-P", str(port), "devices"],
                    capture_output=True, text=True, timeout=3, shell=False,
                    creationflags=_SUBPROCESS_FLAGS,
                )
                if retry_res.returncode == 0:
                    return self._parse_adb_devices_output(retry_res.stdout)
            return {}
        except Exception as e:
            logger.warning("ADB states query port %d failed: %s", port, e)
            if allow_retry:
                try:
                    self._ensure_adb_server(port)
                    retry_res = subprocess.run(
                        [adb, "-P", str(port), "devices"],
                        capture_output=True, text=True, timeout=3, shell=False,
                        creationflags=_SUBPROCESS_FLAGS,
                    )
                    if retry_res.returncode == 0:
                        return self._parse_adb_devices_output(retry_res.stdout)
                except Exception as retry_e:
                    logger.warning("ADB retry port %d failed: %s", port, retry_e)
            return {}

    def discover_phone_devices(self) -> List[DeviceDescriptor]:
        """Enumerate connected Android phones via ADB (ports 5037 and 5038)."""
        adb = self._get_adb()
        if not adb:
            logger.warning("adb not found — Phone discovery skipped.")
            return []
        self._bring_back_wifi_phones(adb)
        found: dict = {}
        for port in [5037, 5038]:
            try:
                states = self._get_all_adb_states(port=port)
                if self._learn_wifi_phones(adb, port, states):
                    states = self._get_all_adb_states(port=port)
                for serial, state in states.items():
                    if serial.startswith("emulator-"):
                        continue  # LDPlayer emulators handled separately
                    if serial in found:
                        continue

                    conn_state = {
                        "device": ConnectionState.CONNECTED,
                        "offline": ConnectionState.OFFLINE,
                        "unauthorized": ConnectionState.UNAUTHORIZED,
                    }.get(state, ConnectionState.ERROR)

                    resolution, dpi, model = None, None, None
                    if state == "device":
                        model, resolution, dpi = self._get_phone_info(adb, port, serial)

                    desc = DeviceDescriptor(
                        device_id=serial,
                        device_kind=DeviceKind.PHONE,
                        display_name=model or serial,
                        serial=serial,
                        connection_state=conn_state,
                        resolution=resolution,
                        dpi=dpi,
                        adb_state=state,
                        metadata={"adb_port": port, "adb_path": adb, "model": model,
                                  "wifi": wifi_devices.is_wifi(self._transports.get((port, serial), serial))},
                    )
                    found[serial] = desc
                    logger.info("Found phone '%s' model=%s state=%s port=%d res=%s dpi=%s",
                                serial, model, state, port, resolution, dpi)
            except Exception as e:
                logger.warning("ADB scan port %d failed: %s", port, e)
        return list(found.values())

    def _bring_back_wifi_phones(self, adb: str, wait_s: float = 2) -> None:
        """Another program (Xiaowei when it starts) may drop our wifi links. The scan runs on the UI thread:
        wait briefly, a slower phone shows up in the next scan."""
        if not wifi_devices.saved():
            return

        def work():
            try:
                back = wifi_devices.reconnect_missing(adb, every_s=20)
                if back:
                    logger.info("Wifi phones reconnected: %s", back)
            except Exception as e:
                logger.warning("Wifi reconnect failed: %s", e)
        thread = threading.Thread(target=work, name="wifi-reconnect", daemon=True)
        thread.start()
        thread.join(wait_s)

    def _learn_wifi_phones(self, adb: str, port: int, states: dict) -> bool:
        """A phone connected by hand ("adb connect") shows up as ip:port: ask it who it is, once."""
        learned = False
        for name, state in states.items():
            if state == "device" and ":" in name and wifi_devices.is_wifi(name):
                serial = wifi_devices.read_serial(adb, port, name)
                if serial:
                    wifi_devices.remember(serial, name)
                    learned = True
        return learned

    def _check_adb_state(self, serial: str, port: Optional[int] = None) -> Optional[str]:
        if port is not None:
            return self._get_all_adb_states(port=port).get(serial)
        if serial.startswith("emulator-"):
            return self._get_all_adb_states(port=5037).get(serial)
        for p in [5037, 5038]:
            st = self._get_all_adb_states(port=p).get(serial)
            if st:
                return st
        adb = self._get_adb()
        if adb and wifi_devices.reconnect(adb, serial):
            return self._get_all_adb_states(port=wifi_devices.PORTS[0]).get(serial)
        return None

    def _get_phone_info(self, adb: str, port: int, serial: str) -> Tuple[Optional[str], Optional[str], Optional[int]]:
        """
        Read model, resolution, DPI in a SINGLE fast adb shell call.
        Returns (model, resolution_str, dpi_int).
        Strictly read-only, no game interaction. Results are cached per serial.
        """
        if serial in self._phone_info_cache:
            c_model, c_res, c_dpi = self._phone_info_cache[serial]
            if c_model and c_res and c_dpi:
                return c_model, c_res, c_dpi

        model = resolution = dpi = None
        hardware_serial, serial = serial, self._transports.get((port, serial), serial)
        try:
            r = subprocess.run(
                [adb, "-P", str(port), "-s", serial, "shell", "getprop ro.product.model; wm size; wm density"],
                capture_output=True, text=True, timeout=3, shell=False,
                creationflags=_SUBPROCESS_FLAGS,
            )
            if r.returncode == 0:
                lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
                for l in lines:
                    l_lower = l.lower()
                    if "override size:" in l_lower:
                        m = re.search(r'(\d+)x(\d+)', l)
                        if m:
                            w, h = int(m.group(1)), int(m.group(2))
                            resolution = f"{min(w, h)}x{max(w, h)}"
                    elif "physical size:" in l_lower and not resolution:
                        m = re.search(r'(\d+)x(\d+)', l)
                        if m:
                            w, h = int(m.group(1)), int(m.group(2))
                            resolution = f"{min(w, h)}x{max(w, h)}"
                    elif "override density:" in l_lower:
                        m = re.search(r'(\d+)', l)
                        if m:
                            dpi = int(m.group(1))
                    elif "physical density:" in l_lower and not dpi:
                        m = re.search(r'(\d+)', l)
                        if m:
                            dpi = int(m.group(1))
                    elif not model and not any(l_lower.startswith(x) for x in ['physical', 'override', 'size', 'density', '*', 'error', 'failed', 'cannot', 'warning']):
                        model = l
        except Exception as e:
            logger.warning("Failed fast phone info scan for %s: %s", serial, e)

        # Fallback to individual calls if fast combined call didn't capture needed values
        if not model:
            try:
                r = subprocess.run(
                    [adb, "-P", str(port), "-s", serial, "shell", "getprop", "ro.product.model"],
                    capture_output=True, text=True, timeout=2, shell=False,
                    creationflags=_SUBPROCESS_FLAGS,
                )
                if r.returncode == 0 and r.stdout.strip() and not r.stdout.strip().startswith("*"):
                    model = r.stdout.strip()
            except Exception:
                pass

        if not resolution:
            try:
                r = subprocess.run(
                    [adb, "-P", str(port), "-s", serial, "shell", "wm", "size"],
                    capture_output=True, text=True, timeout=2, shell=False,
                    creationflags=_SUBPROCESS_FLAGS,
                )
                if r.returncode == 0:
                    for l in r.stdout.splitlines():
                        if "size:" in l.lower():
                            m = re.search(r'(\d+)x(\d+)', l)
                            if m:
                                w, h = int(m.group(1)), int(m.group(2))
                                resolution = f"{min(w, h)}x{max(w, h)}"
            except Exception:
                pass

        if not dpi:
            try:
                r = subprocess.run(
                    [adb, "-P", str(port), "-s", serial, "shell", "wm", "density"],
                    capture_output=True, text=True, timeout=2, shell=False,
                    creationflags=_SUBPROCESS_FLAGS,
                )
                if r.returncode == 0:
                    for l in r.stdout.splitlines():
                        if "density:" in l.lower():
                            m = re.search(r'(\d+)', l)
                            if m:
                                dpi = int(m.group(1))
            except Exception:
                pass

        # Standard defaults for Note10+ Phone Farm
        model = model or "SM-N975F"
        resolution = resolution or "540x1110"
        dpi = dpi or 160

        self._phone_info_cache[hardware_serial] = (model, resolution, dpi)
        return model, resolution, dpi

    def discover_all(self) -> List[DeviceDescriptor]:
        """Enumerate all devices: LDPlayer instances + connected phones."""
        return self.discover_ldplayer_instances() + self.discover_phone_devices()

