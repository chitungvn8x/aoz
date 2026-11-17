"""Regression tests for the desktop Qt bootstrap and binding selection."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import types

import pytest


ROOT_DIR = Path(__file__).resolve().parents[2]


def _run_python(code: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_qapplication_bootstrap_order():
    result = _run_python(
        """
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt6 import QtWidgets
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication as RealApplication
import app_desktop

events = []
original_policy = RealApplication.setHighDpiScaleFactorRoundingPolicy

class RecordingApplication:
    @staticmethod
    def instance():
        return RealApplication.instance()

    @staticmethod
    def setHighDpiScaleFactorRoundingPolicy(policy):
        events.append("policy")
        original_policy(policy)

    def __new__(cls, argv):
        events.append("create")
        return RealApplication(argv)

QtWidgets.QApplication = RecordingApplication
app = app_desktop._get_or_create_qapplication()
assert events == ["policy", "create"], events
assert app is RealApplication.instance()
assert isinstance(app, RealApplication)
"""
    )
    assert result.returncode == 0, result.stderr


def test_qapplication_reuse_no_duplicate_rounding_policy(qapp, monkeypatch):
    import app_desktop
    from PyQt6.QtWidgets import QApplication

    def unexpected_policy_call(*args, **kwargs):
        pytest.fail("rounding policy must not be reset for an existing QApplication")

    monkeypatch.setattr(
        QApplication,
        "setHighDpiScaleFactorRoundingPolicy",
        unexpected_policy_call,
    )
    assert app_desktop._get_or_create_qapplication() is qapp


def test_webengine_to_legacy_fallback_reuses_app(qapp, monkeypatch):
    import app_desktop
    from PyQt6.QtWidgets import QApplication, QWidget

    webengine_module = types.ModuleType("aoz_desktop.shell.main_window")

    class BrokenWebEngineWindow:
        def __init__(self):
            raise RuntimeError("simulated WebEngine initialization failure")

    webengine_module.AOZMainWindow = BrokenWebEngineWindow

    legacy_module = types.ModuleType("aoz_desktop.ui.main_window")

    class LegacyMainWindow(QWidget):
        def __init__(self):
            assert QApplication.instance() is qapp
            super().__init__()

    legacy_module.MainWindow = LegacyMainWindow
    monkeypatch.setitem(sys.modules, "aoz_desktop.shell.main_window", webengine_module)
    monkeypatch.setitem(sys.modules, "aoz_desktop.ui.main_window", legacy_module)

    window = app_desktop._create_main_window(False, app_desktop.logging.getLogger(__name__))
    assert isinstance(window, LegacyMainWindow)
    assert QApplication.instance() is qapp
    window.close()


def test_qt_bindings_unification():
    result = _run_python(
        """
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import aoz_desktop.shell.main_window as main_window
import aoz_desktop.shell.webview as webview
import aoz_desktop.bridge.aoz_bridge as aoz_bridge
import aoz_desktop.runtime.engine as engine
import sys

assert main_window.QMainWindow.__module__.startswith("PyQt6")
assert webview.QWebEngineView.__module__.startswith("PyQt6")
assert aoz_bridge.QObject.__module__.startswith("PyQt6")
assert engine.QObject.__module__.startswith("PyQt6")
assert not any(name == "PySide6" or name.startswith("PySide6.") for name in sys.modules)
"""
    )
    assert result.returncode == 0, result.stderr


def test_app_desktop_smoke_no_warning_in_stderr():
    result = _run_python(
        """
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import app_desktop

app_desktop._ensure_qt_dll_directories()
app = app_desktop._get_or_create_qapplication()
assert app is not None
"""
    )
    assert result.returncode == 0, result.stderr
    assert "setHighDpiScaleFactorRoundingPolicy" not in result.stderr
    assert "Must construct a QApplication" not in result.stderr
