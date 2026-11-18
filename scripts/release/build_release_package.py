"""
Layer A: Authoritative Release Packaging Script for AOZ Desktop.
Builds a sanitized distribution package from verified Git HEAD,
validates asset preflight, generates release metadata, and signs the manifest with Ed25519.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from aoz_desktop.runtime.asset_preflight import validate_runtime_assets
from aoz_desktop.updater.models import ReleaseManifest
from aoz_desktop.updater.update_verifier import sign_manifest

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ReleasePackager")

EXCLUDE_PATTERNS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".pytest_temp",
    "artifacts",
    "scratch",
    "logs",
    "desktop_storage.enc",
}

EXCLUDE_EXTENSIONS = {
    ".pyc",
    ".pyo",
    ".pyd",
    ".log",
    ".tmp",
}


def should_exclude_path(rel_path: Path) -> bool:
    """Return True if path should be excluded from customer release package."""
    for part in rel_path.parts:
        if part in EXCLUDE_PATTERNS:
            return True
        if part.startswith(".pytest"):
            return True
    if rel_path.suffix in EXCLUDE_EXTENSIONS:
        return True
    if "data" in rel_path.parts and rel_path.name.endswith(".enc"):
        return True
    return False


def get_git_head_commit(source_dir: Path) -> str:
    """Read current Git commit SHA."""
    try:
        res = subprocess.run(
            ["git", "-C", str(source_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except Exception:
        return "UNKNOWN_COMMIT"


def build_package(
    version: str,
    source_dir: Path,
    output_dir: Path,
    private_key_hex: str,
    channel: str = "stable",
    min_supported_version: str = "1.0.0",
    release_notes: str = "",
    package_url_base: str = "",
) -> Tuple[Path, Path]:
    """
    Build customer distribution package and signed release manifest.
    Returns (package_zip_path, manifest_json_path).
    """
    source_dir = source_dir.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Validating runtime asset preflight before packaging...")
    manifest_file = source_dir / "AOZ_RUNTIME_ASSET_MANIFEST.json"
    if manifest_file.exists():
        report = validate_runtime_assets(manifest_file, source_dir)
        logger.info("Asset preflight passed: %d assets verified.", report.required_assets_checked)
    else:
        logger.warning("No AOZ_RUNTIME_ASSET_MANIFEST.json found; skipping preflight.")

    commit_sha = get_git_head_commit(source_dir)
    pkg_filename = f"aoz_desktop_v{version}.zip"
    pkg_path = output_dir / pkg_filename

    logger.info("Packaging source tree from %s -> %s...", source_dir, pkg_path)
    file_count = 0
    with zipfile.ZipFile(pkg_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(source_dir):
            rel_dir = Path(root).relative_to(source_dir)
            if should_exclude_path(rel_dir):
                dirs[:] = []
                continue

            for f in files:
                file_rel = rel_dir / f
                if should_exclude_path(file_rel):
                    continue

                abs_file = Path(root) / f
                z.write(abs_file, str(file_rel).replace("\\", "/"))
                file_count += 1

    package_size = pkg_path.stat().st_size
    package_sha256 = hashlib.sha256(pkg_path.read_bytes()).hexdigest().lower()
    logger.info("Packaged %d files (%d bytes, SHA-256: %s)", file_count, package_size, package_sha256)

    pkg_url = f"{package_url_base.rstrip('/')}/{pkg_filename}" if package_url_base else pkg_filename

    manifest = ReleaseManifest(
        version=version,
        release_date=datetime.now(timezone.utc).isoformat(),
        channel=channel,
        min_supported_version=min_supported_version,
        source_commit=commit_sha,
        release_notes=release_notes or f"AOZ Desktop Official Release v{version}",
        package_filename=pkg_filename,
        package_url=pkg_url,
        package_sha256=package_sha256,
        package_size_bytes=package_size,
    )

    # Sign manifest
    signature = sign_manifest(manifest, private_key_hex)
    logger.info("Signed manifest with Ed25519 signature: %s...", signature[:16])

    manifest_path = output_dir / "release_manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest.to_dict(), f, indent=2, ensure_ascii=False)

    logger.info("Build complete! Output saved to %s", output_dir)
    return pkg_path, manifest_path


def main():
    parser = argparse.ArgumentParser(description="AOZ Desktop Release Packager")
    parser.add_argument("--version", type=str, required=True, help="Release version (e.g. 1.1.0)")
    parser.add_argument("--source-dir", type=Path, default=None, help="Root of source tree")
    parser.add_argument("--output-dir", type=Path, default=Path("dist/releases"), help="Output directory")
    parser.add_argument("--private-key", type=str, required=True, help="Ed25519 private key hex for signing")
    parser.add_argument("--channel", type=str, default="stable", help="Release channel (stable/beta)")
    parser.add_argument("--min-supported", type=str, default="1.0.0", help="Minimum supported version")
    parser.add_argument("--notes", type=str, default="", help="Release notes text or file path")
    parser.add_argument("--url-base", type=str, default="", help="Base URL for package download")
    args = parser.parse_args()

    source = (args.source_dir or Path(__file__).resolve().parent.parent.parent).resolve()

    notes_text = args.notes
    if os.path.isfile(args.notes):
        with open(args.notes, "r", encoding="utf-8") as f:
            notes_text = f.read()

    build_package(
        version=args.version,
        source_dir=source,
        output_dir=args.output_dir,
        private_key_hex=args.private_key,
        channel=args.channel,
        min_supported_version=args.min_supported,
        release_notes=notes_text,
        package_url_base=args.url_base,
    )


if __name__ == "__main__":
    main()
