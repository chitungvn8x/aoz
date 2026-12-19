"""
AOZ Desktop Enterprise Logging Infrastructure.
Provides:
- 7-day daily rolling file log handler (TimedRotatingFileHandler).
- Formatting with timestamp, level, tag, and thread info.
- Standalone zip archive exporter for diagnostic bundle distribution.
"""

from __future__ import annotations

import io
import os
import sys
import threading
import zipfile
import logging
from logging.handlers import TimedRotatingFileHandler
from datetime import datetime
from typing import Optional


LOGS_DIR_NAME = "logs"
DEFAULT_BACKUP_DAYS = 7


def setup_desktop_logging(
    base_dir: Optional[str] = None,
    backup_days: int = DEFAULT_BACKUP_DAYS,
    log_level: int = logging.INFO
) -> logging.Logger:
    """
    Initializes daily rolling file logger and standard console logger.
    Files are stored in <base_dir>/logs/aoz_desktop.log with daily rotation.
    """
    if base_dir is None:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

    logs_dir = os.path.join(base_dir, LOGS_DIR_NAME)
    os.makedirs(logs_dir, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Avoid duplicate handlers on re-initialization
    for handler in list(root_logger.handlers):
        if isinstance(handler, TimedRotatingFileHandler):
            return root_logger

    log_filepath = os.path.join(logs_dir, "aoz_desktop.log")

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Daily midnight rotation with 7-day retention
    file_handler = TimedRotatingFileHandler(
        filename=log_filepath,
        when="midnight",
        interval=1,
        backupCount=backup_days,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(log_level)
    # The main log stays readable: task print() output goes only to the
    # debug log below.
    file_handler.addFilter(_ExcludeLoggerFilter(TASK_STDOUT_LOGGER))
    root_logger.addHandler(file_handler)

    # Debug log = main log + every print() of tasks/adapters, interleaved in
    # time order and tagged with the phone (thread) that printed it.
    debug_handler = TimedRotatingFileHandler(
        filename=os.path.join(logs_dir, DEBUG_LOG_NAME),
        when="midnight",
        interval=1,
        backupCount=DEBUG_BACKUP_DAYS,
        encoding="utf-8"
    )
    debug_handler.setFormatter(logging.Formatter(
        fmt="%(asctime)s.%(msecs)03d [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    ))
    debug_handler.setLevel(log_level)
    root_logger.addHandler(debug_handler)

    install_stdout_capture()

    return root_logger


TASK_STDOUT_LOGGER = "aoz.print"
DEBUG_LOG_NAME = "aoz_debug.log"
DEBUG_BACKUP_DAYS = 3


class _ExcludeLoggerFilter(logging.Filter):
    def __init__(self, name: str):
        super().__init__()
        self._prefix = name

    def filter(self, record: logging.LogRecord) -> bool:
        return not record.name.startswith(self._prefix)


def _thread_tag() -> str:
    """Phone tag for the current thread (ProfileRunner-<profile_id>)."""
    name = threading.current_thread().name or ""
    if name.startswith("ProfileRunner-"):
        return name[len("ProfileRunner-"):]
    return name


class _StdStreamToLog(io.TextIOBase):
    """Tee for sys.stdout / sys.stderr: keeps writing to the original stream
    and logs each complete line to the ``aoz.print`` logger, buffered per
    thread so prints from different phones never mix inside one line."""

    def __init__(self, original, level: int):
        super().__init__()
        self._original = original
        self._level = level
        self._logger = logging.getLogger(TASK_STDOUT_LOGGER)
        self._local = threading.local()

    # --- stream API -----------------------------------------------------
    @property
    def encoding(self):
        return getattr(self._original, "encoding", None) or "utf-8"

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        try:
            return bool(self._original is not None and self._original.isatty())
        except Exception:
            return False

    def fileno(self):
        if self._original is None:
            raise io.UnsupportedOperation("fileno")
        return self._original.fileno()

    def flush(self) -> None:
        if self._original is not None:
            try:
                self._original.flush()
            except Exception:
                pass

    def write(self, text) -> int:
        if not isinstance(text, str):
            text = str(text)
        if self._original is not None:
            try:
                self._original.write(text)
            except Exception:
                pass
        if getattr(self._local, "busy", False):
            return len(text)
        self._local.busy = True
        try:
            buf = getattr(self._local, "buf", "") + text.replace("\r", "\n")
            *lines, rest = buf.split("\n")
            self._local.buf = rest[-4000:]
            tag = _thread_tag()
            for line in lines:
                if line.strip():
                    self._logger.log(self._level, "[%s] %s", tag, line.rstrip())
        except Exception:
            pass
        finally:
            self._local.busy = False
        return len(text)


def install_stdout_capture() -> None:
    """Route print() output (all threads) into the debug log. Idempotent."""
    if not isinstance(sys.stdout, _StdStreamToLog):
        sys.stdout = _StdStreamToLog(sys.stdout, logging.INFO)
    if not isinstance(sys.stderr, _StdStreamToLog):
        sys.stderr = _StdStreamToLog(sys.stderr, logging.WARNING)
    logging.getLogger(TASK_STDOUT_LOGGER).propagate = True


def export_logs_archive(output_zip_path: str, logs_dir: Optional[str] = None) -> int:
    """
    Packs all log files from logs_dir into a compressed ZIP archive.
    Returns the number of files archived.
    """
    if logs_dir is None:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        logs_dir = os.path.join(base_dir, LOGS_DIR_NAME)

    if not os.path.exists(logs_dir):
        os.makedirs(logs_dir, exist_ok=True)

    os.makedirs(os.path.dirname(os.path.abspath(output_zip_path)), exist_ok=True)

    file_count = 0
    with zipfile.ZipFile(output_zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for root, _, files in os.walk(logs_dir):
            for file in files:
                if file.endswith(".log") or file.endswith(".txt"):
                    full_path = os.path.join(root, file)
                    arcname = os.path.relpath(full_path, logs_dir)
                    archive.write(full_path, arcname=arcname)
                    file_count += 1

    return file_count
