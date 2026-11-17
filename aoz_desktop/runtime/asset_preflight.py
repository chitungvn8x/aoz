"""Fail-closed validation for the AOZ runtime asset manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple


MANIFEST_FILENAME = "AOZ_RUNTIME_ASSET_MANIFEST.json"
EXPECTED_MANIFEST_VERSION = "1.0.0"


@dataclass(frozen=True)
class AssetValidationIssue:
    status: str
    path: str
    detail: str


class AssetPreflightError(RuntimeError):
    """Raised on the first manifest or asset defect so startup fails closed."""

    def __init__(self, issue: AssetValidationIssue):
        self.issue = issue
        super().__init__(f"{issue.status}: {issue.path}: {issue.detail}")


@dataclass(frozen=True)
class AssetPreflightReport:
    status: str
    manifest_path: Path
    total_assets: int
    required_assets_checked: int


def _fail(status: str, path: object, detail: str) -> None:
    raise AssetPreflightError(AssetValidationIssue(status, str(path), detail))


def _load_manifest(manifest_path: Path) -> Dict[str, Any]:
    try:
        with manifest_path.open("r", encoding="utf-8") as stream:
            manifest = json.load(stream)
    except FileNotFoundError:
        _fail("ASSET_MANIFEST_MISSING", manifest_path, "manifest does not exist")
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail("ASSET_MANIFEST_INVALID", manifest_path, str(exc))

    if not isinstance(manifest, dict):
        _fail("ASSET_MANIFEST_INVALID", manifest_path, "root must be a JSON object")
    if manifest.get("manifest_version") != EXPECTED_MANIFEST_VERSION:
        _fail(
            "ASSET_MANIFEST_INVALID",
            manifest_path,
            f"manifest_version must be {EXPECTED_MANIFEST_VERSION!r}",
        )
    if not isinstance(manifest.get("components"), dict):
        _fail("ASSET_MANIFEST_INVALID", manifest_path, "components must be an object")
    if not isinstance(manifest.get("assets"), list):
        _fail("ASSET_MANIFEST_INVALID", manifest_path, "assets must be an array")
    if manifest.get("total_assets") != len(manifest["assets"]):
        _fail(
            "ASSET_MANIFEST_INVALID",
            manifest_path,
            "total_assets does not match the assets array length",
        )
    return manifest


def _validate_asset_record(
    record: object,
    index: int,
    components: Mapping[str, object],
    seen_paths: set[str],
) -> Mapping[str, Any]:
    label = f"assets[{index}]"
    if not isinstance(record, dict):
        _fail("ASSET_MANIFEST_INVALID", label, "asset record must be an object")

    required_fields = ("path", "component", "type", "required", "sha256", "size_bytes")
    missing = [field for field in required_fields if field not in record]
    if missing:
        _fail("ASSET_MANIFEST_INVALID", label, f"missing fields: {', '.join(missing)}")

    relative_path = record["path"]
    if not isinstance(relative_path, str) or not relative_path:
        _fail("ASSET_MANIFEST_INVALID", label, "path must be a non-empty string")
    if "\\" in relative_path or Path(relative_path).is_absolute():
        _fail("ASSET_MANIFEST_INVALID", relative_path, "path must be relative POSIX form")
    if relative_path in seen_paths:
        _fail("ASSET_MANIFEST_INVALID", relative_path, "duplicate asset path")
    seen_paths.add(relative_path)

    if record["component"] not in components:
        _fail("ASSET_MANIFEST_INVALID", relative_path, "component is not declared")
    if not isinstance(record["required"], bool):
        _fail("ASSET_MANIFEST_INVALID", relative_path, "required must be boolean")
    digest = record["sha256"]
    if not isinstance(digest, str) or len(digest) != 64:
        _fail("ASSET_MANIFEST_INVALID", relative_path, "sha256 must be 64 hex characters")
    try:
        int(digest, 16)
    except ValueError:
        _fail("ASSET_MANIFEST_INVALID", relative_path, "sha256 contains non-hex characters")
    if not isinstance(record["size_bytes"], int) or isinstance(record["size_bytes"], bool):
        _fail("ASSET_MANIFEST_INVALID", relative_path, "size_bytes must be an integer")
    if record["size_bytes"] <= 0:
        _fail("ASSET_MANIFEST_INVALID", relative_path, "size_bytes must be positive")
    return record


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_runtime_assets(
    manifest_path: Optional[Path] = None,
    project_root: Optional[Path] = None,
) -> AssetPreflightReport:
    """Validate manifest structure and every required asset, raising on any defect."""

    root = (project_root or Path(__file__).resolve().parents[2]).resolve()
    manifest_file = (manifest_path or root / MANIFEST_FILENAME).resolve()
    manifest = _load_manifest(manifest_file)
    components = manifest["components"]
    seen_paths: set[str] = set()
    checked = 0

    for index, raw_record in enumerate(manifest["assets"]):
        record = _validate_asset_record(raw_record, index, components, seen_paths)
        if not record["required"]:
            continue

        relative_path = record["path"]
        asset_path = (root / relative_path).resolve()
        try:
            asset_path.relative_to(root)
        except ValueError:
            _fail("ASSET_MANIFEST_INVALID", relative_path, "path escapes project root")

        if not asset_path.is_file():
            _fail("ASSET_MISSING", relative_path, "required asset does not exist")
        size = asset_path.stat().st_size
        if size <= 0:
            _fail("ASSET_EMPTY", relative_path, "required asset is empty")
        if size != record["size_bytes"]:
            _fail(
                "ASSET_SIZE_MISMATCH",
                relative_path,
                f"expected {record['size_bytes']} bytes, found {size}",
            )
        actual_digest = _sha256(asset_path)
        if actual_digest.lower() != record["sha256"].lower():
            _fail(
                "ASSET_HASH_MISMATCH",
                relative_path,
                f"expected {record['sha256']}, found {actual_digest}",
            )
        checked += 1

    return AssetPreflightReport(
        status="OK",
        manifest_path=manifest_file,
        total_assets=manifest["total_assets"],
        required_assets_checked=checked,
    )


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--project-root", type=Path, default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        report = validate_runtime_assets(args.manifest, args.project_root)
    except AssetPreflightError as exc:
        print(exc)
        return 1
    print(
        f"{report.status}: validated {report.required_assets_checked} required assets "
        f"from {report.manifest_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
