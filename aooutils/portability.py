"""Portable runtime discovery for AOZ on Windows and virtual environments.

Call :func:`setup_portable_runtime` before importing PyQt6 WebEngine or
starting an emulator-backed task. The module can also be used as a bootstrap:

    python -m aooutils.portability
"""

from __future__ import annotations

import os
import shutil
import site
import sys
import sysconfig
from pathlib import Path
from typing import Iterable


_WINDOWS_ADB_CANDIDATES = (
    Path(r"C:\LDPlayer\LDPlayer9\adb.exe"),
    Path(r"D:\LDPlayer\LDPlayer9\adb.exe"),
    Path(r"C:\LDPlayer\LDPlayer4.0\adb.exe"),
    Path(r"D:\LDPlayer\LDPlayer4.0\adb.exe"),
    Path(r"C:\xiaowei_android\tools\adb.exe"),
    Path(r"D:\xiaowei_android\tools\adb.exe"),
    Path(r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe"),
    Path(r"C:\Program Files (x86)\Nox\bin\nox_adb.exe"),
)
_DLL_DIRECTORY_HANDLES: list[object] = []
_DLL_DIRECTORY_PATHS: set[str] = set()


def _executable_file(value: str | os.PathLike[str] | None) -> Path | None:
    if not value:
        return None
    candidate = Path(value).expanduser()
    if candidate.is_dir():
        candidate = candidate / ("adb.exe" if os.name == "nt" else "adb")
    return candidate.resolve() if candidate.is_file() else None


def discover_adb_path() -> Path | None:
    """Return an available ADB executable using portable discovery order.

    ``AOZ_ADB_PATH`` may name either the executable or its containing folder.
    The system ``PATH`` is checked next, followed by common Windows emulator
    installations. No candidate is returned unless it exists as a file.
    """

    configured = _executable_file(os.environ.get("AOZ_ADB_PATH"))
    if configured:
        return configured

    on_path = _executable_file(shutil.which("adb"))
    if on_path:
        return on_path

    for candidate in _WINDOWS_ADB_CANDIDATES:
        discovered = _executable_file(candidate)
        if discovered:
            return discovered
    return None


def _unique_existing_paths(paths: Iterable[str | os.PathLike[str] | None]) -> list[Path]:
    unique: list[Path] = []
    seen: set[str] = set()
    for value in paths:
        if not value:
            continue
        path = Path(value).expanduser()
        if not path.is_dir():
            continue
        resolved = path.resolve()
        key = os.path.normcase(str(resolved))
        if key not in seen:
            seen.add(key)
            unique.append(resolved)
    return unique


def _site_package_directories() -> list[Path]:
    """Find interpreter-owned package roots without assuming a username."""

    configured = sysconfig.get_paths()
    candidates: list[str | os.PathLike[str] | None] = [
        Path(sys.prefix) / "Lib" / "site-packages",
        configured.get("purelib"),
        configured.get("platlib"),
    ]
    try:
        candidates.extend(site.getsitepackages())
    except AttributeError:
        pass
    candidates.append(site.getusersitepackages())
    candidates.extend(entry for entry in sys.path if entry)
    return _unique_existing_paths(candidates)


def discover_qt_directories() -> list[Path]:
    """Return installed PyQt6 ``Qt6`` roots for the active interpreter."""

    return _unique_existing_paths(
        package_dir / "PyQt6" / "Qt6" for package_dir in _site_package_directories()
    )


def _prepend_path(directories: Iterable[Path]) -> None:
    current = [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    existing = {os.path.normcase(str(Path(entry))) for entry in current}
    additions: list[str] = []
    for directory in directories:
        value = str(directory)
        key = os.path.normcase(value)
        if directory.is_dir() and key not in existing:
            additions.append(value)
            existing.add(key)
    if additions:
        os.environ["PATH"] = os.pathsep.join(additions + current)


def _register_windows_dll_directories(directories: Iterable[Path]) -> None:
    """Add post-startup DLL search paths and retain their lifetime handles."""

    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is None:
        return
    for directory in directories:
        key = os.path.normcase(str(directory))
        if directory.is_dir() and key not in _DLL_DIRECTORY_PATHS:
            _DLL_DIRECTORY_HANDLES.append(add_dll_directory(str(directory)))
            _DLL_DIRECTORY_PATHS.add(key)


def setup_portable_runtime() -> dict[str, object]:
    """Configure ADB and Qt WebEngine paths for the current Python process.

    Returns the discovered paths so launchers and diagnostics can report the
    selected runtime. Environment changes affect this process and its children.
    """

    adb_path = discover_adb_path()
    qt_roots = discover_qt_directories()

    # Prefer the root that actually contains WebEngine; a split system/user
    # installation can otherwise select the core PyQt directory by accident.
    webengine_root = next(
        (root for root in qt_roots if (root / "bin" / "QtWebEngineProcess.exe").is_file()),
        None,
    )
    ordered_qt_roots = ([webengine_root] if webengine_root else []) + [
        root for root in qt_roots if root != webengine_root
    ]

    path_directories: list[Path] = []
    if adb_path:
        path_directories.append(adb_path.parent)
        os.environ["AOZ_ADB_PATH"] = str(adb_path)
    for root in ordered_qt_roots:
        path_directories.extend((root / "bin", root / "lib", root))
    _prepend_path(path_directories)
    _register_windows_dll_directories(root / "bin" for root in ordered_qt_roots)
    plugin_root = next((root for root in qt_roots if (root / "plugins").is_dir()), None)
    qml_root = next((root for root in qt_roots if (root / "qml").is_dir()), None)

    if plugin_root:
        os.environ.setdefault("QT_PLUGIN_PATH", str(plugin_root / "plugins"))
    if qml_root:
        os.environ.setdefault("QML2_IMPORT_PATH", str(qml_root / "qml"))
    if webengine_root:
        process = webengine_root / "bin" / "QtWebEngineProcess.exe"
        resources = webengine_root / "resources"
        locales = webengine_root / "translations" / "qtwebengine_locales"
        os.environ.setdefault("QTWEBENGINEPROCESS_PATH", str(process))
        if resources.is_dir():
            os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", str(resources))
        if locales.is_dir():
            os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", str(locales))

    return {
        "adb_path": adb_path,
        "qt_roots": tuple(qt_roots),
        "qt_webengine_root": webengine_root,
    }


def main() -> int:
    runtime = setup_portable_runtime()
    adb = runtime["adb_path"] or "not found (set AOZ_ADB_PATH or install ADB)"
    print(f"ADB: {adb}")
    roots = runtime["qt_roots"]
    print("Qt roots:")
    if roots:
        for root in roots:
            print(f"  {root}")
    else:
        print("  not found (install requirements_desktop.txt)")
    return 0 if roots else 1


if __name__ == "__main__":
    raise SystemExit(main())
