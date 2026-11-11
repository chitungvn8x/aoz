"""Verify an AOZ checkout after installing its clean requirements.

Use ``--offline`` (or ``AOZ_OFFLINE=1``) when ADB is intentionally absent.
Offline mode verifies the ADB override/discovery path with a temporary mock.
"""

from __future__ import annotations

import argparse
import importlib
import os
import pickle
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aooutils.portability import discover_adb_path, setup_portable_runtime


IMPORTS = {
    "PyQt6": "PyQt6",
    "PyQt6 WebEngine": "PyQt6.QtWebEngineWidgets",
    "cryptography": "cryptography",
    "pydantic": "pydantic",
    "OpenCV": "cv2",
    "EasyOCR": "easyocr",
    "NumPy": "numpy",
    "Pillow": "PIL.Image",
    "PyYAML": "yaml",
    "Requests": "requests",
    "PyTorch": "torch",
    "TorchVision": "torchvision",
}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}
PICKLE_SUFFIXES = {".pickle", ".pkl"}
OFFLINE_VALUES = {"1", "true", "yes", "on"}


def check_imports() -> list[str]:
    failures: list[str] = []
    for label, module_name in IMPORTS.items():
        try:
            importlib.import_module(module_name)
            print(f"[PASS] import {label}")
        except Exception as exc:  # DLL/import errors are the diagnostic payload.
            failures.append(f"import {label}: {type(exc).__name__}: {exc}")
    return failures


def check_adb(offline: bool) -> list[str]:
    adb = discover_adb_path()
    if adb:
        print(f"[PASS] ADB discovered: {adb}")
        return []
    if not offline:
        return ["ADB was not found; set AOZ_ADB_PATH or rerun with --offline"]

    old_value = os.environ.get("AOZ_ADB_PATH")
    try:
        with tempfile.TemporaryDirectory(prefix="aoz-offline-adb-") as temp_dir:
            mock_adb = Path(temp_dir) / ("adb.exe" if os.name == "nt" else "adb")
            mock_adb.touch()
            os.environ["AOZ_ADB_PATH"] = str(mock_adb)
            if discover_adb_path() != mock_adb.resolve():
                return ["offline ADB mock was not discovered through AOZ_ADB_PATH"]
    finally:
        if old_value is None:
            os.environ.pop("AOZ_ADB_PATH", None)
        else:
            os.environ["AOZ_ADB_PATH"] = old_value
    print("[PASS] offline ADB discovery mock")
    return []


def check_assets() -> list[str]:
    import cv2

    pattern_root = REPO_ROOT / "patterns"
    if not pattern_root.is_dir():
        return [f"required pattern directory is missing: {pattern_root}"]

    images = sorted(path for path in pattern_root.rglob("*") if path.suffix.lower() in IMAGE_SUFFIXES)
    pickles = sorted(path for path in pattern_root.rglob("*") if path.suffix.lower() in PICKLE_SUFFIXES)
    failures: list[str] = []
    if not images:
        failures.append("no required image patterns were found")
    if not pickles:
        failures.append("no required pattern pickle files were found")

    for path in images:
        if cv2.imread(str(path), cv2.IMREAD_UNCHANGED) is None:
            failures.append(f"image cannot be loaded: {path.relative_to(REPO_ROOT)}")
    for path in pickles:
        try:
            with path.open("rb") as stream:
                pickle.load(stream)
        except Exception as exc:
            failures.append(
                f"pickle cannot be loaded: {path.relative_to(REPO_ROOT)} "
                f"({type(exc).__name__}: {exc})"
            )

    if not failures:
        print(f"[PASS] loaded {len(images)} image patterns and {len(pickles)} pickle files")
    return failures


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def check_storage_paths() -> list[str]:
    repo = REPO_ROOT.resolve()
    home = Path.home().resolve()
    configured_root = Path(os.environ.get("AOZ_STORAGE_ROOT", repo / "data")).expanduser().resolve()
    allowed = (repo, home)
    failures: list[str] = []
    for label, path in (
        ("repository", repo),
        ("user home", home),
        ("storage", configured_root),
        ("config", (repo / "config").resolve()),
        ("reports", (repo / "reports").resolve()),
    ):
        if not path.is_absolute() or not any(_is_relative_to(path, root) for root in allowed):
            failures.append(f"{label} path is outside the local repo/user home: {path}")
        else:
            print(f"[PASS] {label} path: {path}")
    return failures


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="validate ADB with a temporary mock")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    offline = args.offline or os.environ.get("AOZ_OFFLINE", "").lower() in OFFLINE_VALUES
    runtime = setup_portable_runtime()
    print(f"Python: {sys.executable}")
    print(f"Repository: {REPO_ROOT}")
    print(f"Qt roots discovered: {len(runtime['qt_roots'])}")

    failures: list[str] = []
    failures.extend(check_imports())
    failures.extend(check_adb(offline))
    failures.extend(check_assets())
    failures.extend(check_storage_paths())

    if failures:
        print("\nClean-install verification FAILED:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("\nClean-install verification PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
