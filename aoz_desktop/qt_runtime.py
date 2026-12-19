"""Register Qt / QtWebEngine DLLs and resources on Windows (shared by launcher and shell).

If the running interpreter (e.g. the project .venv) has its own PyQt6 with Qt
binaries, only that copy is used. Mixing its bindings with Qt DLLs or modules
from another Python install makes QtWebEngineWidgets fail with "The specified
procedure could not be found" and drops the app to the legacy QWidget UI.

Without an own PyQt6, the legacy global-Python locations are registered, which
is how the app has been run with the system Python 3.13 so far.
"""
from __future__ import annotations

import importlib.util
import os
import sys

_done = False

_LEGACY_ROAMING_SITE = os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages")
_LEGACY_SYS_SITE = r"C:\Program Files\Python313\Lib\site-packages"


def _own_pyqt6_qt_dir():
    spec = importlib.util.find_spec("PyQt6")
    if not spec or not spec.submodule_search_locations:
        return None
    # Only a self-contained install counts: core Qt and QtWebEngine side by side.
    # The system Python splits PyQt6 across Program Files and the user site,
    # which needs the legacy registration below.
    for location in spec.submodule_search_locations:
        qt_dir = os.path.join(location, "Qt6")
        has_core = os.path.isfile(os.path.join(qt_dir, "bin", "Qt6Core.dll"))
        has_webengine = os.path.isfile(os.path.join(qt_dir, "bin", "Qt6WebEngineCore.dll")) and any(
            name.startswith("QtWebEngineWidgets") for name in os.listdir(location))
        if has_core and has_webengine:
            return qt_dir
    return None


def _register(qt_bases, dll_dirs):
    for base in qt_bases:
        proc = os.path.join(base, "bin", "QtWebEngineProcess.exe")
        res = os.path.join(base, "resources")
        loc = os.path.join(base, "translations", "qtwebengine_locales")
        if os.path.isfile(proc):
            os.environ.setdefault("QTWEBENGINEPROCESS_PATH", proc)
        if os.path.isdir(res):
            os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", res)
        if os.path.isdir(loc):
            os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", loc)
    for d in dll_dirs:
        if os.path.isdir(d):
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
            os.environ["PATH"] = d + os.path.pathsep + os.environ.get("PATH", "")


def ensure_qt_runtime():
    """Idempotent; safe to call from every module that imports Qt."""
    global _done
    if _done or sys.platform != "win32":
        return
    _done = True

    own = _own_pyqt6_qt_dir()
    if own:
        _register([own], [os.path.join(own, "bin")])
        return

    user_pyqt6 = os.path.join(_LEGACY_ROAMING_SITE, "PyQt6", "Qt6")
    sys_pyqt6 = os.path.join(_LEGACY_SYS_SITE, "PyQt6", "Qt6")
    _register(
        [user_pyqt6, sys_pyqt6],
        [
            os.path.join(user_pyqt6, "bin"),
            os.path.join(sys_pyqt6, "bin"),
            os.path.join(_LEGACY_ROAMING_SITE, "PySide6"),
            os.path.join(_LEGACY_SYS_SITE, "PySide6"),
        ],
    )
    if os.path.isdir(_LEGACY_ROAMING_SITE) and _LEGACY_ROAMING_SITE not in sys.path:
        sys.path.insert(0, _LEGACY_ROAMING_SITE)
    try:
        import PyQt6
        user_pyqt6_pkg = os.path.join(_LEGACY_ROAMING_SITE, "PyQt6")
        if os.path.isdir(user_pyqt6_pkg) and user_pyqt6_pkg not in PyQt6.__path__:
            PyQt6.__path__.append(user_pyqt6_pkg)
    except ImportError:
        pass
