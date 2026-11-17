from __future__ import annotations

import io
import json
import pickle
from pathlib import Path

import cv2
import pytest

from aoz_desktop.runtime import asset_preflight
from aoz_desktop.runtime.asset_preflight import AssetPreflightError, validate_runtime_assets
from switch_account_task import LandmarkPattern


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = PROJECT_ROOT / "AOZ_RUNTIME_ASSET_MANIFEST.json"
SWITCH_ACCOUNT_NAMES = (
    "btn_open_player_info",
    "tab_account",
    "btn_switch_account",
    "input_username",
    "input_password",
    "btn_login",
)


def _manifest() -> dict:
    with MANIFEST_PATH.open("r", encoding="utf-8") as stream:
        return json.load(stream)


class _DataOnlyUnpickler(pickle.Unpickler):
    """Reject GLOBAL/STACK_GLOBAL payloads; landmark metadata is plain data only."""

    def find_class(self, module: str, name: str) -> object:
        raise pickle.UnpicklingError(f"global {module}.{name} is forbidden")


def _safe_pickle_load(path: Path) -> object:
    return _DataOnlyUnpickler(io.BytesIO(path.read_bytes())).load()


def test_manifest_integrity_and_existence() -> None:
    manifest = _manifest()
    assert manifest["manifest_version"] == "1.0.0"
    assert manifest["total_assets"] == len(manifest["assets"])
    assert manifest["total_assets"] > 0

    required_assets = [asset for asset in manifest["assets"] if asset["required"]]
    assert required_assets
    report = validate_runtime_assets(MANIFEST_PATH, PROJECT_ROOT)
    assert report.status == "OK"
    assert report.required_assets_checked == len(required_assets)


def test_png_assets_valid_opencv() -> None:
    png_assets = [asset for asset in _manifest()["assets"] if asset["type"] == "IMAGE_PNG"]
    assert png_assets
    for asset in png_assets:
        path = PROJECT_ROOT / asset["path"]
        image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        assert image is not None, f"OpenCV could not decode {asset['path']}"
        assert image.shape[0] > 0 and image.shape[1] > 0, asset["path"]


def test_pickle_assets_safe_and_structured() -> None:
    pickle_assets = [
        asset for asset in _manifest()["assets"] if asset["type"] == "LANDMARK_PICKLE"
    ]
    assert pickle_assets
    for asset in pickle_assets:
        path = PROJECT_ROOT / asset["path"]
        metadata = _safe_pickle_load(path)
        assert isinstance(metadata, dict), asset["path"]
        expected_keys = {"ref_box", "rectangles", path.stem}
        assert expected_keys.intersection(metadata), (
            f"{asset['path']} lacks ref_box, rectangles, or its landmark-name key"
        )


def test_switch_account_landmarks_loaded() -> None:
    pattern_dir = PROJECT_ROOT / "patterns" / "Switch_account"
    for name in SWITCH_ACCOUNT_NAMES:
        landmark = LandmarkPattern(name, base_dir=str(pattern_dir))
        assert landmark.is_loaded() is True, name
        assert landmark.ref_box is not None, name


def test_fail_closed_on_missing_asset(monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = _manifest()
    required_asset = next(asset for asset in manifest["assets"] if asset["required"])
    required_asset["path"] = "patterns/__deliberately_missing_runtime_asset__.png"
    monkeypatch.setattr(asset_preflight, "_load_manifest", lambda _path: manifest)

    with pytest.raises(AssetPreflightError) as raised:
        validate_runtime_assets(MANIFEST_PATH, PROJECT_ROOT)

    assert raised.value.issue.status == "ASSET_MISSING"
