"""
AOZ Automation Desktop Pro — Main Application Launcher.

Hosts the Approved V4.6 HTML/CSS/JS frontend via PyQt6/QWebEngineView + QWebChannel bridge.
Falls back to legacy QWidget UI if --legacy-ui flag is provided or if WebEngine is unavailable.
"""
from __future__ import annotations

import sys
import os
import logging

# Ensure root directory is in sys.path and set as current working directory
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
try:
    os.chdir(ROOT_DIR)
except Exception:
    pass

from aoz_desktop.core.logger import setup_desktop_logging


def _ensure_qt_dll_directories():
    """Ensure PyQt6 and QtWebEngine binaries and resources are registered on Windows."""
    if sys.platform != "win32":
        return

    user_pyqt6 = os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages\PyQt6\Qt6")
    sys_pyqt6 = r"C:\Program Files\Python313\Lib\site-packages\PyQt6\Qt6"
    # Set WebEngine process & resource paths
    for base in [user_pyqt6, sys_pyqt6]:
        proc = os.path.join(base, "bin", "QtWebEngineProcess.exe")
        res = os.path.join(base, "resources")
        loc = os.path.join(base, "translations", "qtwebengine_locales")
        if os.path.isfile(proc):
            os.environ.setdefault("QTWEBENGINEPROCESS_PATH", proc)
        if os.path.isdir(res):
            os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", res)
        if os.path.isdir(loc):
            os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", loc)

    bin_dirs = [
        os.path.join(user_pyqt6, "bin"),
        os.path.join(sys_pyqt6, "bin"),
    ]
    for d in bin_dirs:
        if os.path.isdir(d):
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
            os.environ["PATH"] = d + os.path.pathsep + os.environ.get("PATH", "")


def _get_or_create_qapplication():
    """Return the process QApplication, configuring DPI policy before creation."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        app = QApplication(sys.argv)
        app.setApplicationName("AOZ Automation Desktop Pro")
        app.setOrganizationName("AOZ Automation Team")
    return app


def _create_main_window(use_legacy: bool, logger: logging.Logger):
    """Create the selected window, falling back to the legacy UI when needed."""
    if not use_legacy:
        try:
            logger.info("Launching WebEngine presentation layer (approved V4.6 UI)...")
            from aoz_desktop.shell.main_window import AOZMainWindow

            return AOZMainWindow()
        except Exception as exc:
            logger.warning(
                "WebEngine presentation layer unavailable (%s). Falling back to legacy QWidget UI.",
                exc,
            )

    logger.info("Launching legacy QWidget UI...")
    from aoz_desktop.ui.main_window import MainWindow

    return MainWindow()


def main():
    _ensure_qt_dll_directories()
    setup_desktop_logging(ROOT_DIR)
    logger = logging.getLogger("aoz_desktop.launcher")

    # Enable high DPI scaling
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"

    app = _get_or_create_qapplication()
    use_legacy = "--legacy-ui" in sys.argv
    window = _create_main_window(use_legacy, logger)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
