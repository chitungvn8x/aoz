"""An error in the interface goes to the log; without this PyQt ends the whole app on it."""
from __future__ import annotations

import faulthandler
import logging
import os
import sys
import threading

logger = logging.getLogger("aoz_desktop.crash_guard")
MAX_CRASH_LOG = 1_000_000
_crash_log = None               # stays open: written by the interpreter while it dies


def _on_error(kind, error, trace) -> None:
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, error, trace)
        return
    logger.error("Unhandled error, the app goes on", exc_info=(kind, error, trace))


def _on_thread_error(args) -> None:
    if args.exc_type is not SystemExit:
        logger.error("Unhandled error in thread %s", getattr(args.thread, "name", "?"),
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def install(root: str) -> None:
    """Call once at start, after the log is set up."""
    global _crash_log
    sys.excepthook = _on_error
    threading.excepthook = _on_thread_error
    try:                        # a crash inside Qt or another library: which Python lines were running
        path = os.path.join(root, "logs", "crash.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        big = os.path.exists(path) and os.path.getsize(path) > MAX_CRASH_LOG
        _crash_log = open(path, "w" if big else "a", encoding="utf-8")
        faulthandler.enable(_crash_log)
    except (OSError, RuntimeError) as exc:
        logger.warning("crash log not available: %s", exc)


def log_qt_messages() -> None:
    """Qt says why it ends the app only on the console, which closes with it."""
    from PyQt6.QtCore import QtMsgType, qInstallMessageHandler
    levels = {QtMsgType.QtFatalMsg: logging.CRITICAL, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtWarningMsg: logging.WARNING}
    qt = logging.getLogger("aoz_desktop.qt")
    qInstallMessageHandler(lambda kind, _context, text: qt.log(levels.get(kind, logging.DEBUG), "%s", text))
