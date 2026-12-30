"""
AOZ Automation Desktop Pro — Main Application Launcher.

Hosts the Approved V4.6 HTML/CSS/JS frontend via PySide6/QWebEngineView + QWebChannel bridge.
Falls back to legacy QWidget UI if --legacy-ui flag is provided or if WebEngine is unavailable.
"""
from __future__ import annotations

import sys
import os
import logging
import threading

# Ensure root directory is in sys.path and set as current working directory
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
try:
    os.chdir(ROOT_DIR)
except Exception:
    pass

from aoz_desktop.core import crash_guard, load_probe
from aoz_desktop.core.logger import setup_desktop_logging


def _ensure_qt_dll_directories():
    """Register Qt / QtWebEngine binaries of the running interpreter (see qt_runtime)."""
    from aoz_desktop.qt_runtime import ensure_qt_runtime
    ensure_qt_runtime()


# Let the window paint first: loading the OCR model is CPU heavy.
OCR_PREWARM_DELAY_S = 3.0


def _prewarm_ocr():
    """Load the shared OCR model so the first account check on each phone does
    not wait for its cold start. Never fatal: tasks load it on demand anyway."""
    try:
        from gather_scheduler import prewarm_easyocr_reader
        prewarm_easyocr_reader(async_init=False)
    except Exception as exc:
        logging.getLogger("aoz_desktop.launcher").warning("OCR prewarm skipped: %s", exc)


def _schedule_ocr_prewarm(delay_s: float = OCR_PREWARM_DELAY_S) -> threading.Timer:
    timer = threading.Timer(delay_s, _prewarm_ocr)
    timer.name = "ocr-prewarm"
    timer.daemon = True
    timer.start()
    return timer


def _tell_user(message: str) -> None:
    """The console closes at once, so a start that fails must say why in a window."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "AOZ Automation Desktop Pro", 0x10)


def main():
    _ensure_qt_dll_directories()
    setup_desktop_logging(ROOT_DIR)
    crash_guard.install(ROOT_DIR)
    load_probe.start(ROOT_DIR)
    logger = logging.getLogger("aoz_desktop.launcher")

    # Enable high DPI scaling
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"

    # Check for legacy UI flag
    use_legacy = "--legacy-ui" in sys.argv
    from aoz_desktop.core.storage import StorageKeyError

    if not use_legacy:
        try:
            logger.info("Launching WebEngine presentation layer (approved V4.6 UI)...")
            from aoz_desktop.shell.main_window import AOZMainWindow

            # Try PySide6 first, then PyQt6
            try:
                from PySide6.QtWidgets import QApplication
                from PySide6.QtCore import Qt
                from PySide6.QtWebEngineWidgets import QWebEngineView
            except ImportError:
                from PyQt6.QtWidgets import QApplication
                from PyQt6.QtCore import Qt
                from PyQt6.QtWebEngineWidgets import QWebEngineView

            crash_guard.log_qt_messages()
            QApplication.setHighDpiScaleFactorRoundingPolicy(
                Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
            )
            app = QApplication(sys.argv)
            app.setApplicationName("AOZ Automation Desktop Pro")
            app.setOrganizationName("AOZ Automation Team")

            window = AOZMainWindow()
            window.show()
            _schedule_ocr_prewarm()
            sys.exit(app.exec())
        except StorageKeyError as e:         # the legacy UI reads the same file
            logger.error("%s", e)
            _tell_user(str(e))
            sys.exit(1)
        except Exception as e:
            logger.warning(
                "WebEngine presentation layer unavailable (%r). Falling back to legacy QWidget UI.", e
            )
            use_legacy = True

    if use_legacy:
        logger.info("Launching legacy QWidget UI...")
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtCore import Qt
        from aoz_desktop.ui.main_window import MainWindow

        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        app = QApplication(sys.argv)
        app.setApplicationName("AOZ Automation Desktop Pro")
        app.setOrganizationName("AOZ Automation Team")

        window = MainWindow()
        window.show()
        _schedule_ocr_prewarm()
        sys.exit(app.exec())


if __name__ == "__main__":
    main()
