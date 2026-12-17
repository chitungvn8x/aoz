"""
Lightweight timing instrumentation for the automation runtime.

Measurement only: nothing here changes control flow. Every line is written to
the normal application log (logs/aoz_desktop.log) with the prefix ``TIMING`` so
it can be filtered with e.g. ``Select-String TIMING logs\\aoz_desktop.log``.

Two kinds of data:
- Phases (``timed(...)`` context manager): one log line per phase with its
  duration (startup, identity check, account switch, entry/exit boundary,
  task body, whole script cycle).
- Low-level counters (``record(...)``): screenshot capture and ADB command
  durations are accumulated per worker thread and summarised once per task,
  so the log is not flooded with one line per click.

Tasks run synchronously inside the ProfileRunner thread, so thread-local
counters attribute every capture/ADB call to the phone (runner) that made it.
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Dict, Iterator, List

logger = logging.getLogger("aoz.timing")

_local = threading.local()


def _counters() -> Dict[str, List[float]]:
    counters = getattr(_local, "counters", None)
    if counters is None:
        counters = {}
        _local.counters = counters
    return counters


def record(name: str, seconds: float) -> None:
    """Accumulate one low-level measurement (count, total, max) for this thread."""
    try:
        entry = _counters().setdefault(name, [0, 0.0, 0.0])
        entry[0] += 1
        entry[1] += seconds
        if seconds > entry[2]:
            entry[2] = seconds
    except Exception:
        pass


def snapshot() -> Dict[str, List[float]]:
    """Copy of this thread's counters: {name: [count, total_s, max_s]}."""
    return {k: list(v) for k, v in _counters().items()}


def diff(before: Dict[str, List[float]], after: Dict[str, List[float]]) -> Dict[str, List[float]]:
    """Counters accumulated between two snapshots (max is the overall max so far)."""
    out = {}
    for name, (cnt, total, mx) in after.items():
        b_cnt, b_total, _ = before.get(name, [0, 0.0, 0.0])
        if cnt - b_cnt > 0:
            out[name] = [cnt - b_cnt, total - b_total, mx]
    return out


def format_counters(counters: Dict[str, List[float]]) -> str:
    parts = []
    for name in sorted(counters):
        cnt, total, mx = counters[name]
        avg = total / cnt if cnt else 0.0
        parts.append(f"{name}={int(cnt)}x/{total:.2f}s(avg={avg:.3f}s,max={mx:.2f}s)")
    return " ".join(parts)


def _fmt_fields(fields: Dict[str, object]) -> str:
    return " ".join(f"{k}={v}" for k, v in fields.items() if v is not None)


@contextmanager
def timed(phase: str, **fields) -> Iterator[Dict[str, object]]:
    """Log ``TIMING phase=<phase> dur=<s> ...`` when the block exits.

    Yields a dict the caller may fill with extra fields (e.g. result=...).
    Low-level counters accumulated inside the block are appended.
    Exceptions propagate unchanged; the line is still written (result=EXC).
    """
    extra: Dict[str, object] = {}
    before = snapshot()
    start = time.perf_counter()
    try:
        yield extra
    except BaseException:
        extra.setdefault("result", "EXC")
        raise
    finally:
        try:
            dur = time.perf_counter() - start
            counters = diff(before, snapshot())
            line = f"TIMING phase={phase} dur={dur:.2f}s {_fmt_fields({**fields, **extra})}"
            if counters:
                line += " " + format_counters(counters)
            logger.info(line.strip())
        except Exception:
            pass


def log_event(phase: str, seconds: float, **fields) -> None:
    """Write a TIMING line for a duration measured elsewhere."""
    try:
        logger.info(f"TIMING phase={phase} dur={seconds:.2f}s {_fmt_fields(fields)}".strip())
    except Exception:
        pass

