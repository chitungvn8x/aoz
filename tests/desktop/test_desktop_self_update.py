"""
Comprehensive Unit, Safety, and Distribution Test Suite for AOZ Desktop Self-Update V1.
Covers functional checks, Ed25519 signature verification, version monotonicity,
network failure resilience, safety gate enforcement, storage protection,
and automatic rollback guarantees.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.update_service import UpdateService
from aoz_desktop.updater.models import (
    ReleaseManifest,
    UpdateCheckResult,
    UpdateProgress,
    UpdateStatus,
)
from aoz_desktop.updater.update_engine import UpdateEngine
from aoz_desktop.updater.update_verifier import (
    PINNED_RELEASE_PUBLIC_KEY,
    is_version_compatible,
    is_version_greater,
    parse_semver,
    sign_manifest,
    verify_manifest_signature,
)
from aoz_desktop.updater.local_delivery_server import LocalDeliveryServer
from aoz_desktop.updater.windows_updater_runner import (
    copy_tree_with_backup,
    rollback_files,
    run_health_check,
)


@pytest.fixture
def signing_keypair():
    """Generate ephemeral Ed25519 keypair for test manifests."""
    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_hex = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    ).hex()
    pub_hex = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    return priv_hex, pub_hex


@pytest.fixture
def sample_package(tmp_path):
    """Create a sample zip package with dummy application payload."""
    pkg_file = tmp_path / "aoz_desktop_v1.1.0.zip"
    with zipfile.ZipFile(pkg_file, "w") as z:
        z.writestr("app_desktop.py", "# Dummy v1.1.0 App\nprint('V1.1.0')\n")
        z.writestr("aoz_desktop/__init__.py", '__version__ = "1.1.0"\n')
    data = pkg_file.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest().lower()
    return pkg_file, len(data), sha256


# =====================================================================
# 1. FUNCTIONAL & CRYPTOGRAPHIC TESTS
# =====================================================================

def test_semver_parsing_and_monotonicity():
    """Verify semantic version parsing and downgrade protection."""
    assert is_version_greater("1.1.0", "1.0.0") is True
    assert is_version_greater("1.0.1", "1.0.0") is True
    assert is_version_greater("2.0.0", "1.9.9") is True
    assert is_version_greater("1.0.0", "1.0.0") is False
    assert is_version_greater("1.0.0", "1.1.0") is False
    assert is_version_greater("0.9.5", "1.0.0") is False

    assert is_version_compatible("1.0.0", "1.0.0") is True
    assert is_version_compatible("1.0.0", "1.2.0") is True
    assert is_version_compatible("1.2.0", "1.1.0") is False


def test_ed25519_signature_verification_success(signing_keypair):
    """Verify valid Ed25519 signed manifest passes verification."""
    priv_hex, pub_hex = signing_keypair
    manifest = ReleaseManifest(
        version="1.1.0",
        release_date=datetime.now(timezone.utc).isoformat(),
        channel="stable",
        min_supported_version="1.0.0",
        source_commit="b5a742e26ac55b82bfe747534ca06cdfed44ea3b",
        release_notes="AOZ Update V1.1.0 Official",
        package_filename="aoz_desktop_v1.1.0.zip",
        package_url="aoz_desktop_v1.1.0.zip",
        package_sha256="abcdef1234567890",
        package_size_bytes=1024,
    )
    sig = sign_manifest(manifest, priv_hex)
    assert len(sig) == 128  # 64 bytes in hex
    assert verify_manifest_signature(manifest, pub_hex) is True


def test_ed25519_tampered_manifest_fails_closed(signing_keypair):
    """Verify tampered manifest payload or signature is rejected."""
    priv_hex, pub_hex = signing_keypair
    manifest = ReleaseManifest(
        version="1.1.0",
        release_date=datetime.now(timezone.utc).isoformat(),
        channel="stable",
        min_supported_version="1.0.0",
        source_commit="b5a742e26ac55b82bfe747534ca06cdfed44ea3b",
        release_notes="Original Notes",
        package_filename="pkg.zip",
        package_url="pkg.zip",
        package_sha256="abc123",
        package_size_bytes=500,
    )
    sign_manifest(manifest, priv_hex)

    # Tamper with version
    manifest.version = "1.2.0"
    assert verify_manifest_signature(manifest, pub_hex) is False

    # Tamper with signature
    manifest.version = "1.1.0"
    manifest.signature = "0" * 128
    assert verify_manifest_signature(manifest, pub_hex) is False


def test_offline_network_timeout():
    """Verify client handles offline / unreachable server without crashing."""
    service = UpdateService(
        endpoint_url="http://127.0.0.1:54321/nonexistent",
        current_version="1.0.0",
        timeout_seconds=1,
    )
    res = service.check_for_updates()
    assert res.available is False
    assert "Không thể kết nối" in (res.error or "")


def test_end_to_end_local_delivery_server(signing_keypair, sample_package, tmp_path):
    """Verify full check and download cycle using LocalDeliveryServer."""
    priv_hex, pub_hex = signing_keypair
    pkg_file, pkg_size, pkg_sha256 = sample_package

    manifest = ReleaseManifest(
        version="1.1.0",
        release_date=datetime.now(timezone.utc).isoformat(),
        channel="stable",
        min_supported_version="1.0.0",
        source_commit="b5a742e26ac55b82bfe747534ca06cdfed44ea3b",
        release_notes="New features and fixes",
        package_filename="aoz_desktop_v1.1.0.zip",
        package_url=f"/download/{pkg_file.name}",
        package_sha256=pkg_sha256,
        package_size_bytes=pkg_size,
    )
    sign_manifest(manifest, priv_hex)

    server = LocalDeliveryServer(
        manifest=manifest,
        package_path=pkg_file,
    )
    endpoint = server.start()
    try:
        service = UpdateService(
            endpoint_url=endpoint,
            current_version="1.0.0",
            public_key_hex=pub_hex,
        )

        # Check for updates
        res = service.check_for_updates()
        assert res.available is True
        assert res.latest_version == "1.1.0"
        assert res.error is None
        assert res.manifest is not None

        # Download package
        download_target = tmp_path / "downloaded_pkg.zip"
        progress_events = []
        downloaded = service.download_package(
            res.manifest,
            download_target,
            progress_callback=lambda p: progress_events.append(p.percent),
        )
        assert downloaded.exists()
        assert downloaded.stat().st_size == pkg_size
        assert hashlib.sha256(downloaded.read_bytes()).hexdigest().lower() == pkg_sha256
        assert len(progress_events) > 0
        assert progress_events[-1] == 100
    finally:
        server.stop()


def test_partial_download_fails_closed(signing_keypair, sample_package, tmp_path):
    """Verify partial or severed download raises ValueError and removes partial file."""
    priv_hex, pub_hex = signing_keypair
    pkg_file, pkg_size, pkg_sha256 = sample_package

    manifest = ReleaseManifest(
        version="1.1.0",
        release_date=datetime.now(timezone.utc).isoformat(),
        channel="stable",
        min_supported_version="1.0.0",
        source_commit="b5a742e",
        release_notes="Notes",
        package_filename="pkg.zip",
        package_url="/download/pkg.zip",
        package_sha256=pkg_sha256,
        package_size_bytes=pkg_size,
    )
    sign_manifest(manifest, priv_hex)

    server = LocalDeliveryServer(
        manifest=manifest,
        package_path=pkg_file,
    )
    server.simulate_partial_download = True
    endpoint = server.start()
    try:
        service = UpdateService(
            endpoint_url=endpoint,
            current_version="1.0.0",
            public_key_hex=pub_hex,
        )
        target = tmp_path / "corrupt.zip"
        with pytest.raises(ValueError, match="Kích thước tải xuống không khớp"):
            service.download_package(manifest, target)

        assert not target.exists(), "Target file must be removed on failure"
    finally:
        server.stop()


# =====================================================================
# 2. SAFETY & STORAGE PROTECTION TESTS
# =====================================================================

def test_safety_gate_blocks_when_engine_running(tmp_path):
    """Verify UpdateEngine blocks update when execution engine is running."""
    mock_engine = MagicMock()
    mock_engine.is_running.return_value = True

    engine = UpdateEngine(app_root=tmp_path, execution_engine=mock_engine)
    safe, reason = engine.verify_safety_gates()

    assert safe is False
    assert "đang chạy" in reason


def test_storage_backup_and_readback(tmp_path):
    """Verify storage backup creates exact byte-for-byte copy and validates decryptability."""
    app_root = tmp_path / "app"
    data_dir = app_root / "data"
    data_dir.mkdir(parents=True)
    storage_file = data_dir / "desktop_storage.enc"

    # Create real storage with 1 profile
    storage = EncryptedLocalStorage(storage_path=str(storage_file), machine_id="test-machine-id")
    from aoz_desktop.core.models import Profile
    p = Profile(
        id="prof_1",
        name="Profile One",
        device_type="PHONE",
        device_id="serial_1",
        resolution=(540, 1110),
        dpi=160,
    )
    storage.save_profile(p)

    with patch("aoz_desktop.updater.update_engine.get_canonical_storage_path", return_value=storage_file):
        engine = UpdateEngine(app_root=app_root, storage=storage)
        backup_path = engine.create_storage_backup()

        assert backup_path.exists()
        assert backup_path.stat().st_size == storage_file.stat().st_size
        assert (
            hashlib.sha256(backup_path.read_bytes()).hexdigest()
            == hashlib.sha256(storage_file.read_bytes()).hexdigest()
        )

        # Verify decryptability of backup with same machine key
        bak_storage = EncryptedLocalStorage(storage_path=str(backup_path), machine_id="test-machine-id")
        profiles = bak_storage.list_profiles()
        assert len(profiles) == 1
        assert profiles[0].name == "Profile One"


def test_file_copy_and_automatic_rollback(tmp_path):
    """Verify external runner copy preserves files and rolls back cleanly on error."""
    app_dir = tmp_path / "live_app"
    staging_dir = tmp_path / "staging"
    backup_dir = tmp_path / "backup"

    app_dir.mkdir(parents=True)
    staging_dir.mkdir(parents=True)

    # Existing app files
    (app_dir / "file1.txt").write_text("v1.0 original", encoding="utf-8")
    (app_dir / "file2.txt").write_text("v1.0 untouched", encoding="utf-8")

    # Staged update files
    (staging_dir / "file1.txt").write_text("v1.1 updated", encoding="utf-8")
    (staging_dir / "file3.txt").write_text("v1.1 new file", encoding="utf-8")

    # Perform copy with backup
    copy_tree_with_backup(staging_dir, app_dir, backup_dir)

    assert (app_dir / "file1.txt").read_text(encoding="utf-8") == "v1.1 updated"
    assert (app_dir / "file3.txt").read_text(encoding="utf-8") == "v1.1 new file"
    assert (backup_dir / "file1.txt").read_text(encoding="utf-8") == "v1.0 original"

    # Simulate health check failure -> trigger rollback
    rollback_files(backup_dir, app_dir)

    assert (app_dir / "file1.txt").read_text(encoding="utf-8") == "v1.0 original"
    assert (app_dir / "file2.txt").read_text(encoding="utf-8") == "v1.0 untouched"


# =====================================================================
# 3. DISTRIBUTION & ZERO REPO TOKENS SECURITY TESTS
# =====================================================================

def test_zero_git_credentials_in_updater():
    """Verify no GitHub PATs, private keys, or long-lived shared secrets are in the updater."""
    updater_dir = Path(__file__).resolve().parents[2] / "aoz_desktop" / "updater"
    assert updater_dir.exists()

    forbidden_tokens = ["ghp_", "github_pat_", "BEGIN RSA PRIVATE KEY", "BEGIN OPENSSH PRIVATE KEY"]
    for root, _, files in os.walk(updater_dir):
        for f in files:
            if f.endswith(".py"):
                text = (Path(root) / f).read_text(encoding="utf-8")
                for tok in forbidden_tokens:
                    assert tok not in text, f"Found forbidden secret '{tok}' in {f}"


def test_build_release_package_end_to_end(signing_keypair, tmp_path):
    """Verify build_release_package creates valid zip and signed manifest from source."""
    from scripts.release.build_release_package import build_package
    priv_hex, pub_hex = signing_keypair

    # Create dummy clean source tree
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "app_desktop.py").write_text("# App v1.2.0\n", encoding="utf-8")
    (src_dir / "aoz_desktop").mkdir()
    (src_dir / "aoz_desktop" / "__init__.py").write_text('__version__ = "1.2.0"\n', encoding="utf-8")

    out_dir = tmp_path / "dist"
    pkg_path, manifest_path = build_package(
        version="1.2.0",
        source_dir=src_dir,
        output_dir=out_dir,
        private_key_hex=priv_hex,
        channel="stable",
        min_supported_version="1.0.0",
        release_notes="Automated build package test",
    )

    assert pkg_path.exists()
    assert manifest_path.exists()

    with open(manifest_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    manifest = ReleaseManifest.from_dict(data)
    assert manifest.version == "1.2.0"
    assert manifest.package_size_bytes == pkg_path.stat().st_size
    assert verify_manifest_signature(manifest, pub_hex) is True


def test_update_bridge_methods_and_signals():
    """Verify UpdateBridge slots, signals, and config serialization."""
    from aoz_desktop.bridge.aoz_bridge import UpdateBridge
    from aoz_desktop import __version__ as APP_VERSION

    mock_engine = MagicMock()
    mock_engine.status = UpdateStatus.IDLE
    mock_engine.update_service.channel = "stable"
    mock_engine.check_for_updates.return_value = UpdateCheckResult(
        available=True,
        current_version=APP_VERSION,
        latest_version="1.1.0",
        manifest=ReleaseManifest(
            version="1.1.0",
            release_date="2026-11-18",
            channel="stable",
            min_supported_version="1.0.0",
            source_commit="commit123",
            release_notes="Notes",
            package_filename="pkg.zip",
            package_url="pkg.zip",
            package_sha256="abc",
            package_size_bytes=100,
        ),
    )

    bridge = UpdateBridge(update_engine=mock_engine)
    assert bridge.getCurrentVersion() == APP_VERSION

    cfg_str = bridge.getUpdateConfig()
    cfg = json.loads(cfg_str)
    assert cfg["current_version"] == APP_VERSION
    assert cfg["channel"] == "stable"
    assert cfg["auto_check"] is True

    bridge.setAutoCheck(False)
    cfg2 = json.loads(bridge.getUpdateConfig())
    assert cfg2["auto_check"] is False


def test_settings_view_update_card_instantiation():
    """Verify SettingsView initializes update card and shows current version."""
    from PyQt6.QtWidgets import QApplication
    from aoz_desktop.ui.views.settings_view import SettingsView
    from aoz_desktop import __version__ as APP_VERSION

    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    mock_profile_svc = MagicMock()
    mock_profile_svc.list_profiles.return_value = []

    view = SettingsView(profile_service=mock_profile_svc)
    assert view.lbl_cur_ver is not None
    assert APP_VERSION in view.lbl_cur_ver.text()
    assert view.btn_check_upd is not None
    assert view.btn_apply_upd is not None
    assert view.btn_apply_upd.isEnabled() is False


