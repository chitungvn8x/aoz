"""Đo tải máy farm trong 1 phút lúc bot đang chạy. Chỉ đo, không đổi gì. Kết quả: logs/do_may_<giờ>.txt

Không ghi tên tài khoản, mật khẩu hay dòng lệnh của chương trình khác.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"
NOT_ASKED = "App không trả lời: app chưa mở, hoặc đang chạy bản cũ (hãy đóng và mở lại app)."
SCRIPT = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$o=Get-CimInstance Win32_OperatingSystem
$c=@(Get-CimInstance Win32_Processor)[0]
$p=Get-CimInstance Win32_Process | ForEach-Object { [pscustomobject]@{i=$_.ProcessId;n=$_.Name;t=[double]$_.KernelModeTime+[double]$_.UserModeTime;m=[double]$_.WorkingSetSize;v=[double]$_.PrivatePageCount;
 g=[int]($_.CommandLine -match 'disable-gpu-compositing');a=[int]($_.CommandLine -match 'app_desktop\.py')} }
@{cpu=$c.Name;cores=$c.NumberOfCores;logical=$c.NumberOfLogicalProcessors;ram=[double]$o.TotalVisibleMemorySize;free=[double]$o.FreePhysicalMemory;vt=[double]$o.TotalVirtualMemorySize;vf=[double]$o.FreeVirtualMemory;p=@($p)} | ConvertTo-Json -Depth 4 -Compress
"""


def snapshot() -> dict:
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", SCRIPT],
                         capture_output=True, timeout=60)
    got = json.loads(out.stdout.decode("utf-8", "replace"))
    got["at"] = time.monotonic()
    return got


def report(first: dict, last: dict, inside: dict | None, why: str = NOT_ASKED) -> str:
    wall = last["at"] - first["at"]
    logical = last["logical"]
    old = {(p["i"], p["n"]): p["t"] for p in first["p"]}
    cpu, ram, count = defaultdict(float), defaultdict(float), defaultdict(int)
    app = next((p for p in last["p"] if p["a"] and p["n"].lower().startswith("python")
                and p["v"] == max(q["v"] for q in last["p"] if q["a"])), None)
    for p in last["p"]:
        if p["i"] == 0:
            continue
        name = "AOZ (app và bot)" if app and p["i"] == app["i"] else p["n"]
        cpu[name] += max(0.0, p["t"] - old.get((p["i"], p["n"]), 0 if p["i"] else p["t"])) / 1e7 / wall
        ram[name] += p["v"] / 2**20
        count[name] += 1
    busy = sum(cpu.values())
    web = [p for p in last["p"] if p["n"].lower().startswith("qtwebengineprocess")]
    lines = [f"ĐO TẢI MÁY  {time.strftime('%d/%m/%Y %H:%M:%S')}  ({wall:.0f} giây)", "",
             f"CPU: {last['cpu'].strip()}, {last['cores']} nhân, {logical} luồng",
             f"CPU đang dùng: {min(100, busy * 100 / logical):.0f}% cả máy",
             f"RAM: còn trống {last['free'] / 2**20:.1f} / {last['ram'] / 2**20:.1f} GB",
             f"Bộ nhớ đã cấp phát: {(last['vt'] - last['vf']) / 2**20:.1f} / {last['vt'] / 2**20:.1f} GB",
             "Giao diện vẽ bằng: " + ("không thấy app đang mở" if not web else
                                      "CPU (card không được dùng)" if any(p["g"] for p in web) else "card đồ họa"),
             "", "CHƯƠNG TRÌNH TỐN CPU NHẤT (100% = trọn một luồng CPU)"]
    lines += [f"  {cpu[n] * 100:6.0f}%  {ram[n]:7.0f} MB  {n}" + (f" x{count[n]}" if count[n] > 1 else "")
              for n in sorted(cpu, key=cpu.get, reverse=True)[:12]]
    lines += ["", "CHƯƠNG TRÌNH TỐN RAM NHẤT"]
    lines += [f"  {ram[n]:7.0f} MB  {n}" + (f" x{count[n]}" if count[n] > 1 else "")
              for n in sorted(ram, key=ram.get, reverse=True)[:10]]
    lines += ["", "BÊN TRONG APP AOZ"]
    if inside and "error" in inside:
        lines.append("  Đo bên trong app bị lỗi: " + inside["error"])
    elif inside:
        total = sum(inside["kinds"].values()) or 1
        lines += [f"  {v * 100 / total:5.1f}%  {v:6.1f} giây CPU  {k}"
                  for k, v in sorted(inside["kinds"].items(), key=lambda x: -x[1])]
        lines += [f"  Số luồng Python: {inside['threads']}", "", "  Chỗ tốn nhất trong code:"]
        lines += [f"  {v:6.1f} giây CPU  {k}" for k, v in inside["places"].items()]
    else:
        lines.append("  " + why)
    return "\n".join(lines) + "\n"


def main(seconds: float = 60) -> Path:
    LOGS.mkdir(exist_ok=True)
    ask, answer = LOGS / "do_may.hoi", LOGS / "do_may.tra_loi"
    answer.unlink(missing_ok=True)
    print(f"Đang đo {seconds:.0f} giây, bạn cứ để bot chạy bình thường...", flush=True)
    first = snapshot()
    ask.write_text(str(seconds), encoding="utf-8")
    time.sleep(seconds)
    last = snapshot()
    taken = not ask.exists()
    end = time.monotonic() + (60 if taken else 0)
    while not answer.exists() and time.monotonic() < end:
        time.sleep(.5)
    ask.unlink(missing_ok=True)
    waited = "App đã nhận yêu cầu nhưng quá bận, chưa kịp trả lời." if taken else NOT_ASKED
    inside = json.loads(answer.read_text(encoding="utf-8")) if answer.exists() else None
    answer.unlink(missing_ok=True)
    path = LOGS / f"do_may_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    text = report(first, last, inside, waited)
    path.write_text(text, encoding="utf-8-sig")
    print(text + f"\nĐã lưu: {path}")
    return path


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    saved = main(float(sys.argv[1]) if len(sys.argv) > 1 else 60)
    if "--khong-mo" not in sys.argv:
        os.startfile(saved)
