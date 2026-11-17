"""
AOZ Automation Desktop Pro — Main Application Launcher.

Hosts the Approved V4.6 HTML/CSS/JS frontend via PyQt6/QWebEngineView + QWebChannel bridge.
Falls back to legacy QWidget UI if --legacy-ui flag is provided or if WebEngine is unavailable.
"""
from __future__ import annotations

import sys
import os
import logging

from aoz_desktop.qt_bootstrap import configure_pyqt6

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
    configure_pyqt6(eager_webengine=True)


def _get_or_create_qapplication():
    """Return the process QApplication, configuring DPI policy before creation."""
    from PyQt6.QtCore import QCoreApplication, Qt
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        if hasattr(Qt.ApplicationAttribute, "AA_ShareOpenGLContexts"):
            QCoreApplication.setAttribute(
                Qt.ApplicationAttribute.AA_ShareOpenGLContexts,
                True,
            )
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
                exc_info=True,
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
