"""Dien thoai noi qua wifi: nhan ra may bang so may that (ro.serialno), khong bang dia chi IP.

Profile luu so may that. `adb devices` lai liet ke may wifi bang "ip:port" (hoac ten mDNS), nen file nay
doi qua lai giua hai cach goi. IP do router cap co the chuyen sang may khac: truoc khi dieu khien phai hoi
lai so may (`matches`), neu khong bot co the choi nham tai khoan tren nham may.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

STORE = os.path.join(os.path.expanduser("~"), "data", "wifi_devices.json")
PORTS = (5037, 5038)
DEFAULT_PORT = 5555
_FLAGS = 0x08000000 if sys.platform == "win32" else 0
_LOCK = threading.RLock()
_MDNS = re.compile(r"^adb-(.+)-[A-Za-z0-9]{6}\._adb-tls-connect\._tcp\.?$")
_LAST_TRY: Dict[str, float] = {}


# -- dia chi da luu ----------------------------------------------------------
def saved() -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        try:
            with open(STORE, encoding="utf-8") as f:
                data = json.load(f)
            return {str(k): v for k, v in data.items() if isinstance(v, dict) and v.get("address")}
        except (OSError, ValueError, AttributeError):
            return {}


def _write(data: Dict[str, Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STORE)


def remember(serial: str, address: str, model: str = "") -> None:
    with _LOCK:
        data = {k: v for k, v in saved().items() if v["address"] != address}   # mot dia chi chi thuoc mot may
        data[serial] = {"address": address, "model": model, "last_ok": time.time()}
        _write(data)


def forget(serial: str) -> Optional[str]:
    with _LOCK:
        data = saved()
        gone = data.pop(serial, None)
        if gone:
            _write(data)
        return gone["address"] if gone else None


def parse_address(value: str, default_port: Optional[int] = DEFAULT_PORT) -> str:
    """Chi nhan IPv4 trong mang noi bo. Loi -> ValueError voi thong bao cho nguoi dung."""
    host, _, port = str(value or "").strip().partition(":")
    try:
        ip = ipaddress.IPv4Address(host)
        number = int(port) if port else default_port
    except ValueError:
        raise ValueError("Địa chỉ không đúng, ví dụ đúng: 192.168.1.12:5555") from None
    if number is None:
        raise ValueError("Thiếu cổng, ví dụ: 192.168.1.12:37123")
    if not ip.is_private or ip.is_loopback or ip.is_unspecified or not 0 < number < 65536:
        raise ValueError("Chỉ kết nối được địa chỉ trong mạng nội bộ (192.168.x.x, 10.x.x.x...)")
    return f"{ip}:{number}"


def is_wifi(transport: str) -> bool:
    return bool(_MDNS.match(transport) or re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", transport))


# -- doi ten -----------------------------------------------------------------
def canonical(states: Dict[str, str]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """({so may that: trang thai}, {so may that: ten adb dung de goi}). Cap USB duoc uu tien hon wifi."""
    by_address = {v["address"]: k for k, v in saved().items()}
    out, transports = {}, {}
    for name in sorted(states, key=is_wifi):                    # USB truoc
        mdns = _MDNS.match(name)
        serial = mdns.group(1) if mdns else by_address.get(name, name)
        if out.get(serial) == "device" or (serial in out and states[name] != "device"):
            continue
        out[serial], transports[serial] = states[name], name
    return out, transports


# -- goi adb -----------------------------------------------------------------
def _adb(adb: str, port: int, *args: str, timeout: float = 6) -> str:
    try:
        r = subprocess.run([adb, "-P", str(port), *args], capture_output=True, timeout=timeout,
                           creationflags=_FLAGS)
        return (r.stdout + r.stderr).decode("utf-8", "ignore").strip()
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError as exc:
        return f"error: {exc}"


def read_serial(adb: str, port: int, transport: str) -> str:
    out = _adb(adb, port, "-s", transport, "shell", "getprop", "ro.serialno", timeout=5)
    last = out.splitlines()[-1].strip() if out else ""
    return last if re.fullmatch(r"[A-Za-z0-9]{6,32}", last) and last != "timeout" else ""


def matches(adb: str, port: int, transport: str, serial: str) -> bool:
    """Dung may can dieu khien khong. May cap USB thi ten da la so may."""
    return not is_wifi(transport) or read_serial(adb, port, transport) == serial


class WifiError(Exception):
    """Thong bao tieng Viet hien thang cho nguoi dung."""


def connect(adb: str, address: str, expect: str = "", port: int = PORTS[0]) -> Dict[str, str]:
    """Noi toi mot dia chi va luu lai. expect: so may phai dung, khac thi ngat ngay."""
    address = parse_address(address)
    host, tcp = address.split(":")
    if not _is_open(host, int(tcp), 1.5):          # may tat: bao ngay, khong de adb cho hang chuc giay
        raise WifiError(f"{address} không trả lời. Kiểm tra điện thoại đang bật, cùng mạng wifi, "
                        "và gỡ lỗi không dây còn bật (cổng có thể đã đổi).")
    out = _adb(adb, port, "connect", address, timeout=8).lower()
    if "failed to connect" in out:                 # ngay sau khi bi ngat, lan dau hay bi tu choi
        time.sleep(1)
        out = _adb(adb, port, "connect", address, timeout=8).lower()
    if "connected to" not in out:
        if "authenticate" in out or "unauthorized" in out:
            raise WifiError("Điện thoại chưa cho phép máy tính này. Mở khóa điện thoại, bấm Cho phép gỡ lỗi rồi thử lại.")
        raise WifiError(f"Không nối được {address}. Kiểm tra điện thoại đang bật, cùng mạng wifi, "
                        "và gỡ lỗi không dây còn bật (cổng có thể đã đổi).")
    serial = ""
    for _ in range(4):
        serial = read_serial(adb, port, address)
        if serial:
            break
        time.sleep(.7)
    if not serial:
        _adb(adb, port, "disconnect", address)
        raise WifiError("Đã thấy điện thoại nhưng chưa được phép điều khiển. Mở khóa điện thoại, bấm Cho phép gỡ lỗi "
                        "rồi thử lại.")
    if expect and serial != expect:
        _adb(adb, port, "disconnect", address)
        raise WifiError(f"Địa chỉ {address} giờ là của máy khác ({serial}), không phải {expect}. Đã ngắt.")
    model = _adb(adb, port, "-s", address, "shell", "getprop", "ro.product.model").splitlines()
    remember(serial, address, model[-1].strip() if model else "")
    return {"serial": serial, "address": address, "model": model[-1].strip() if model else ""}


def pair(adb: str, address: str, code: str, port: int = PORTS[0]) -> None:
    address = parse_address(address, None)
    if not re.fullmatch(r"\d{6}", str(code or "").strip()):
        raise WifiError("Mã ghép nối gồm 6 chữ số.")
    if "successfully paired" not in _adb(adb, port, "pair", address, code.strip(), timeout=15).lower():
        raise WifiError("Ghép nối không thành công. Mã và cổng ghép nối đổi mỗi lần mở bảng trên điện thoại, hãy lấy mã mới.")


def enable_from_usb(adb: str, serial: str) -> Dict[str, str]:
    """May dang cam cap: bat adb qua wifi (giu den khi dien thoai khoi dong lai) roi noi thu."""
    port = next((p for p in PORTS if _states(adb, p).get(serial) == "device"), None)
    if port is None:
        raise WifiError("Không thấy điện thoại này qua cáp USB.")
    out = _adb(adb, port, "-s", serial, "shell", "ip", "-f", "inet", "addr", "show", "wlan0")
    ip = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
    if not ip:
        raise WifiError("Điện thoại chưa vào wifi. Hãy nối điện thoại vào cùng mạng wifi với máy tính.")
    if "restarting" not in _adb(adb, port, "-s", serial, "tcpip", str(DEFAULT_PORT)).lower():
        raise WifiError("Điện thoại không bật được chế độ wifi.")
    last: Optional[Exception] = None
    for _ in range(4):
        time.sleep(1.5)
        try:
            return connect(adb, f"{ip.group(1)}:{DEFAULT_PORT}", expect=serial, port=port)
        except WifiError as exc:
            last = exc
    raise last or WifiError("Không nối được qua wifi.")


def _states(adb: str, port: int) -> Dict[str, str]:
    rows = [line.split() for line in _adb(adb, port, "devices", timeout=4).splitlines()]
    return {r[0]: r[1] for r in rows if len(r) == 2 and r[1] in ("device", "offline", "unauthorized")}


def reconnect(adb: str, serial: str, every_s: float = 20) -> bool:
    """Noi lai may da luu; khong thu lien tuc de khong lam cham vong cho cua bot."""
    entry = saved().get(serial)
    if not entry or time.time() - _LAST_TRY.get(serial, 0) < every_s:
        return False
    _LAST_TRY[serial] = time.time()
    try:
        connect(adb, entry["address"], expect=serial)
        return True
    except (WifiError, ValueError):
        return False


def reconnect_missing(adb: str, only: Optional[set] = None, every_s: float = 0) -> List[str]:
    """Noi lai cac may da luu hien khong thay o cong adb nao (chuong trinh khac co the da ngat chung)."""
    online = set()
    for p in PORTS:
        online |= {s for s, state in canonical(_states(adb, p))[0].items() if state == "device"}
    missing = [s for s in saved() if s not in online and (only is None or s in only)]
    if not missing:
        return []
    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(lambda s: reconnect(adb, s, every_s), missing))
    return [s for s, ok in zip(missing, done) if ok]


# -- tim trong mang ----------------------------------------------------------
def _local_ips() -> List[str]:
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        ips = set()
    return [ip for ip in ips if ip.startswith(("192.168.", "10.", "172.")) and ipaddress.ip_address(ip).is_private]


def _is_open(host: str, port: int = DEFAULT_PORT, timeout: float = .5) -> bool:
    try:
        with socket.create_connection((host, port), timeout):
            return True
    except OSError:
        return False


def find_in_network(adb: str, is_open: Callable[[str], bool] = _is_open) -> List[Dict[str, str]]:
    """May bat go loi khong day (mDNS) va may mo cong 5555 trong cung mang. Chi liet ke, khong tu noi."""
    found: Dict[str, Dict[str, str]] = {}
    for p in PORTS:
        for line in _adb(adb, p, "mdns", "services", timeout=5).splitlines():
            m = re.match(r"^adb-(\S+?)(?:-[A-Za-z0-9]{6})?\s+_adb(?:-tls-connect)?\._tcp\.?\s+(\d+\.\d+\.\d+\.\d+:\d+)", line)
            if m:
                found[m.group(2)] = {"address": m.group(2), "serial": m.group(1)}
    own = _local_ips()
    hosts = [str(h) for ip in own for h in ipaddress.ip_network(f"{ip}/24", strict=False).hosts() if str(h) not in own]
    with ThreadPoolExecutor(64) as pool:
        for host, hit in zip(hosts, pool.map(is_open, hosts)):
            if hit:
                found.setdefault(f"{host}:{DEFAULT_PORT}", {"address": f"{host}:{DEFAULT_PORT}", "serial": ""})
    by_address = {v["address"]: k for k, v in saved().items()}
    for row in found.values():
        row["serial"] = row["serial"] or by_address.get(row["address"], "")
    return sorted(found.values(), key=lambda r: r["address"])


def overview(adb: str) -> Dict[str, List[Dict[str, Any]]]:
    """Cho giao dien: may dang cam cap va may wifi da luu."""
    usb, linked = {}, {}
    for p in PORTS:
        states = _states(adb, p)
        linked.update({s: t for s, t in canonical(states)[1].items() if states[t] == "device" and is_wifi(t)})
        usb.update({s: state for s, state in states.items() if not is_wifi(s) and not s.startswith("emulator-")})
    return {"usb": [{"serial": s, "state": state} for s, state in sorted(usb.items())],
            "wifi": [{"serial": s, "address": v["address"], "model": v.get("model", ""),
                      "online": s in linked, "on_usb": usb.get(s) == "device"} for s, v in sorted(saved().items())]}
