"""Windows bootstrap helpers for PyQt6 and Qt WebEngine.

PyQt6 and PyQt6-WebEngine can be installed into different Python package
locations on Windows.  This module discovers every relevant package location
before any Qt modules are imported and keeps registered DLL directories alive
for the lifetime of the process.
"""
from __future__ import annotations

import glob
import importlib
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


def _prepend_to_path(directory: Path) -> None:
    directory_text = str(directory)
    current_entries = os.environ.get("PATH", "").split(os.pathsep)
    normalized = {os.path.normcase(entry) for entry in current_entries if entry}
    if os.path.normcase(directory_text) not in normalized:
        os.environ["PATH"] = directory_text + os.path.pathsep + os.environ.get("PATH", "")


def configure_pyqt6(eager_webengine: bool = False) -> None:
    """Discover split PyQt6 installs and configure their Windows runtime paths."""
    if sys.platform == "win32":
        package_dirs = [
            directory / "PyQt6"
            for directory in _site_package_directories()
            if (directory / "PyQt6").is_dir()
        ]

        # Make at least one PyQt6 distribution importable, then merge package
        # paths so add-on modules such as QtWebEngineWidgets can be elsewhere.
        for package_dir in package_dirs:
            site_dir = str(package_dir.parent)
            if site_dir not in sys.path:
                sys.path.append(site_dir)

        try:
            import PyQt6
        except ImportError:
            PyQt6 = None

        if PyQt6 is not None:
            existing_package_paths = {
                os.path.normcase(str(Path(path).resolve())) for path in PyQt6.__path__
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
                os.environ.setdefault("QTWEBENGINEPROCESS_PATH", str(process_path))
            if resources_path.is_dir():
                os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", str(resources_path))
            if locales_path.is_dir():
                os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", str(locales_path))

    if eager_webengine:
        try:
            importlib.import_module("PyQt6.QtWebEngineWidgets")
        except ImportError as exc:
            # Headless/core-only test environments intentionally use the
            # fallback classes in aoz_desktop.shell.webview.
            logger.debug("PyQt6 QtWebEngineWidgets is unavailable: %s", exc)
