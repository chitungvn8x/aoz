"""
AOZ WebEngine View: Hosts the approved HTML/CSS/JS frontend and bridges to Python.
"""
from __future__ import annotations

import os
import sys
import logging
from typing import Optional

# Ensure Qt6, PySide6, and QtWebEngine binaries and resources are registered on Windows
if sys.platform == "win32":
    _user_pyqt6 = os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages\PyQt6\Qt6")
    _sys_pyqt6 = r"C:\Program Files\Python313\Lib\site-packages\PyQt6\Qt6"
    for _base in [_user_pyqt6, _sys_pyqt6]:
        _proc = os.path.join(_base, "bin", "QtWebEngineProcess.exe")
        _res = os.path.join(_base, "resources")
        _loc = os.path.join(_base, "translations", "qtwebengine_locales")
        if os.path.isfile(_proc):
            os.environ.setdefault("QTWEBENGINEPROCESS_PATH", _proc)
        if os.path.isdir(_res):
            os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", _res)
        if os.path.isdir(_loc):
            os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", _loc)

    for _d in [
        os.path.join(_user_pyqt6, "bin"),
        os.path.join(_sys_pyqt6, "bin"),
        os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages\PySide6"),
        r"C:\Program Files\Python313\Lib\site-packages\PySide6",
    ]:
        if os.path.isdir(_d):
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(_d)
                except Exception:
                    pass
            os.environ["PATH"] = _d + os.path.pathsep + os.environ.get("PATH", "")

    _roaming_site = os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages")
    if os.path.isdir(_roaming_site) and _roaming_site not in sys.path:
        sys.path.insert(0, _roaming_site)

    try:
        import PyQt6
        _user_pyqt6_dir = os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages\PyQt6")
        if os.path.isdir(_user_pyqt6_dir) and _user_pyqt6_dir not in PyQt6.__path__:
            PyQt6.__path__.append(_user_pyqt6_dir)
    except ImportError:
        pass

try:
    from PySide6.QtCore import QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEngineProfile
    from PySide6.QtWebChannel import QWebChannel
except ImportError:
    try:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtWebEngineCore import QWebEngineSettings, QWebEngineProfile
        from PyQt6.QtWebChannel import QWebChannel
    except ImportError:
        # Fallback dummy class if QtWebEngine is not yet installed
        class QWebEngineView:
            def __init__(self, *args, **kwargs):
                pass
            def setPage(self, *args, **kwargs):
                pass
            def load(self, *args, **kwargs):
                pass
        class QWebChannel:
            def __init__(self, *args, **kwargs):
                pass
            def registerObject(self, *args, **kwargs):
                pass
        class QUrl:
            @staticmethod
            def fromLocalFile(path):
                return path

from aoz_desktop.bridge.aoz_bridge import (
    ProfileBridge,
    ScriptBridge,
    TaskBridge,
    ExecutionBridge,
    DeviceBridge,
    DashboardBridge,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ExecutionEngine
from aoz_desktop.runtime.scheduler import PriorityScheduler

logger = logging.getLogger(__name__)


class AOZWebEngineView(QWebEngineView):
    """Encapsulates WebEngine configuration, security settings, and QWebChannel bridge."""

    def __init__(
        self,
        storage: Optional[EncryptedLocalStorage] = None,
        parent=None
    ):
        super().__init__(parent)
        self.storage = storage or EncryptedLocalStorage()
        self.registry = TaskRegistry()
        self.profile_service = ProfileService(self.storage)
        self.script_service = ScriptService(self.storage, registry=self.registry)
        self.scheduler = PriorityScheduler()
        self.engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler
        )

        self._init_bridges()
        self._configure_settings()
        self._load_frontend()

    def _init_bridges(self):
        """Instantiate bridge objects and register with QWebChannel."""
        self.channel = QWebChannel(self)

        self.profile_bridge = ProfileBridge(self.profile_service, script_service=self.script_service, engine=self.engine)
        self.script_bridge = ScriptBridge(self.script_service)
        self.task_bridge = TaskBridge(self.registry)
        self.execution_bridge = ExecutionBridge(engine=self.engine)
        self.device_bridge = DeviceBridge(self.profile_service)
        self.dashboard_bridge = DashboardBridge(self.profile_service, script_service=self.script_service, engine=self.engine)

        if hasattr(self.channel, 'registerObject'):
            self.channel.registerObject("profile_bridge", self.profile_bridge)
            self.channel.registerObject("script_bridge", self.script_bridge)
            self.channel.registerObject("task_bridge", self.task_bridge)
            self.channel.registerObject("execution_bridge", self.execution_bridge)
            self.channel.registerObject("device_bridge", self.device_bridge)
            self.channel.registerObject("dashboard_bridge", self.dashboard_bridge)

        if hasattr(self, 'page') and self.page():
            self.page().setWebChannel(self.channel)

    def _configure_settings(self):
        """Enforce offline security settings on webengine."""
        if hasattr(self, 'settings') and self.settings():
            s = self.settings()
            try:
                # Enable JS, Local file access
                s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
                s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
                s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                s.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
            except Exception as e:
                logger.debug("Configuring settings attribute exception: %s", e)

    def _load_frontend(self):
        """Load bundled index.html directly from local file path."""
        web_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "web"))
        index_file = os.path.join(web_dir, "index.html")
        logger.info("Loading AOZ Desktop Frontend from: %s", index_file)
        if hasattr(self, 'load'):
            self.load(QUrl.fromLocalFile(index_file))
