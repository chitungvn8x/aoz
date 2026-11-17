"""Windows bootstrap helpers for PyQt6 and Qt WebEngine.

PyQt6 and PyQt6-WebEngine can be installed into different Python package
locations on Windows.  This module discovers every relevant package location
before any Qt modules are imported and keeps registered DLL directories alive
for the lifetime of the process.
"""
from __future__ import annotations

import glob
import importlib
import importlib.metadata
import logging
import os
from pathlib import Path
import site
import sys
from typing import Iterable


logger = logging.getLogger(__name__)

_DLL_DIRECTORY_HANDLES: list[object] = []
_REGISTERED_DLL_DIRECTORIES: set[str] = set()


def _unique_existing_directories(paths: Iterable[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key not in seen and resolved.is_dir():
            seen.add(key)
            result.append(resolved)
    return result


def _site_package_directories() -> list[Path]:
    candidates: list[Path] = []
    for prefix in (sys.prefix, sys.base_prefix):
        prefix_path = Path(prefix)
        candidates.extend(
            (
                prefix_path / "Lib" / "site-packages",
                prefix_path / "lib" / "site-packages",
                prefix_path
                / "lib"
                / f"python{sys.version_info.major}.{sys.version_info.minor}"
                / "site-packages",
            )
        )

    try:
        candidates.extend(Path(path) for path in site.getsitepackages())
    except (AttributeError, OSError):
        pass

    try:
        user_sites = site.getusersitepackages()
        if isinstance(user_sites, str):
            candidates.append(Path(user_sites))
        else:
            candidates.extend(Path(path) for path in user_sites)
    except (AttributeError, OSError):
        pass

    roaming_pattern = Path.home() / "AppData" / "Roaming" / "Python" / "Python3*" / "site-packages"
    candidates.extend(Path(path) for path in glob.glob(str(roaming_pattern)))
    return _unique_existing_directories(candidates)


def _prefix_site_package_directories(prefix: str) -> list[Path]:
    prefix_path = Path(prefix)
    return _unique_existing_directories(
        (
            prefix_path / "Lib" / "site-packages",
            prefix_path / "lib" / "site-packages",
            prefix_path
            / "lib"
            / f"python{sys.version_info.major}.{sys.version_info.minor}"
            / "site-packages",
        )
    )


def _has_webengine_widgets(package_dir: Path) -> bool:
    return any(package_dir.glob("QtWebEngineWidgets.*"))


def _prioritize_sys_path(site_directories: Iterable[Path]) -> None:
    """Put selected package roots first while preserving their given order."""
    selected = [str(directory) for directory in site_directories]
    selected_normalized = {os.path.normcase(path) for path in selected}
    remainder = [
        path for path in sys.path if os.path.normcase(path) not in selected_normalized
    ]
    sys.path[:] = selected + remainder


def _log_qt_versions() -> None:
    try:
        qt_core = importlib.import_module("PyQt6.QtCore")
        package_version = importlib.metadata.version("PyQt6")
    except (ImportError, importlib.metadata.PackageNotFoundError) as exc:
        logger.debug("Could not verify PyQt6 and Qt runtime versions: %s", exc)
        return

    logger.info(
        "Qt dependency versions: PyQt6 package=%s, PyQt=%s, Qt runtime=%s",
        package_version,
        qt_core.PYQT_VERSION_STR,
        qt_core.QT_VERSION_STR,
    )


def _prepend_to_path(directory: Path) -> None:
    directory_text = str(directory)
    current_entries = os.environ.get("PATH", "").split(os.pathsep)
    normalized = {os.path.normcase(entry) for entry in current_entries if entry}
    if os.path.normcase(directory_text) not in normalized:
        os.environ["PATH"] = directory_text + os.path.pathsep + os.environ.get("PATH", "")


def configure_pyqt6(eager_webengine: bool = False) -> None:
    """Discover split PyQt6 installs and configure their Windows runtime paths."""
    if sys.platform == "win32":
        site_directories = _site_package_directories()
        venv_site_directories = _prefix_site_package_directories(sys.prefix)
        complete_venv_install = sys.prefix != sys.base_prefix and any(
            (directory / "PyQt6").is_dir()
            and _has_webengine_widgets(directory / "PyQt6")
            for directory in venv_site_directories
        )
        if complete_venv_install:
            # A complete virtual-environment install is authoritative. Mixing
            # binary Qt modules from roaming/system installs can crash at load.
            site_directories = venv_site_directories

        package_dirs = [
            directory / "PyQt6"
            for directory in site_directories
            if (directory / "PyQt6").is_dir()
        ]

        # Make at least one PyQt6 distribution importable, then merge package
        # paths so add-on modules such as QtWebEngineWidgets can be elsewhere.
        _prioritize_sys_path(package_dir.parent for package_dir in package_dirs)

        try:
            import PyQt6
        except ImportError:
            PyQt6 = None

        if PyQt6 is not None:
            if complete_venv_install:
                # configure_pyqt6 is normally called before any Qt import, but
                # keep repeated/embedded calls safe as well: never retain an
                # outer binary package path beside an authoritative venv.
                PyQt6.__path__[:] = [str(package_dir) for package_dir in package_dirs]
            else:
                existing_package_paths = {
                    os.path.normcase(str(Path(path).resolve()))
                    for path in PyQt6.__path__
                }
                for package_dir in package_dirs:
                    normalized = os.path.normcase(str(package_dir))
                    if normalized not in existing_package_paths:
                        PyQt6.__path__.append(str(package_dir))
                        existing_package_paths.add(normalized)

        for package_dir in package_dirs:
            qt_dir = package_dir / "Qt6"
            bin_dir = qt_dir / "bin"
            if bin_dir.is_dir():
                normalized_bin = os.path.normcase(str(bin_dir))
                if (
                    hasattr(os, "add_dll_directory")
                    and normalized_bin not in _REGISTERED_DLL_DIRECTORIES
                ):
                    try:
                        _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(str(bin_dir)))
                        _REGISTERED_DLL_DIRECTORIES.add(normalized_bin)
                    except OSError:
                        logger.debug("Could not register Qt DLL directory: %s", bin_dir)
                _prepend_to_path(bin_dir)

            process_path = bin_dir / "QtWebEngineProcess.exe"
            resources_path = qt_dir / "resources"
            locales_path = qt_dir / "translations" / "qtwebengine_locales"
            if process_path.is_file():
                if complete_venv_install:
                    os.environ["QTWEBENGINEPROCESS_PATH"] = str(process_path)
                else:
                    os.environ.setdefault("QTWEBENGINEPROCESS_PATH", str(process_path))
            if resources_path.is_dir():
                if complete_venv_install:
                    os.environ["QTWEBENGINE_RESOURCES_PATH"] = str(resources_path)
                else:
                    os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", str(resources_path))
            if locales_path.is_dir():
                if complete_venv_install:
                    os.environ["QTWEBENGINE_LOCALES_PATH"] = str(locales_path)
                else:
                    os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", str(locales_path))

    _log_qt_versions()

    if eager_webengine:
        try:
            importlib.import_module("PyQt6.QtWebEngineWidgets")
        except ImportError as exc:
            # Headless/core-only test environments intentionally use the
            # fallback classes in aoz_desktop.shell.webview.
            logger.debug("PyQt6 QtWebEngineWidgets is unavailable: %s", exc)
