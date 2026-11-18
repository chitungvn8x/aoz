"""
Update Engine: Orchestrates safe software updates, pre-update safety gates,
storage snapshot verification, staging extraction, and external updater coordination.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple, TYPE_CHECKING

from aoz_desktop.core.storage import EncryptedLocalStorage, get_canonical_storage_path
from aoz_desktop.updater.models import (
    ReleaseManifest,
    UpdateCheckResult,
    UpdateProgress,
    UpdateStatus,
)

if TYPE_CHECKING:
    from aoz_desktop.services.update_service import UpdateService

logger = logging.getLogger(__name__)


class UpdateEngine:
    """
    Coordinates safe application self-update lifecycle on Windows.
    Enforces strict safety preconditions, storage immutability, and rollback guarantees.
    """

    def __init__(
        self,
        app_root: Optional[Path] = None,
        update_service: Optional[UpdateService] = None,
        storage: Optional[EncryptedLocalStorage] = None,
        execution_engine: Optional[Any] = None,
    ):
        self.app_root = (
            app_root
            or Path(__file__).resolve().parent.parent.parent
        ).resolve()
        if update_service is None:
            from aoz_desktop.services.update_service import UpdateService
            self.update_service = UpdateService()
        else:
            self.update_service = update_service
        self.storage = storage
        self.execution_engine = execution_engine

        self.data_dir = self.app_root / "data"
        self.backups_dir = self.data_dir / "backups"
        self.staging_dir = self.data_dir / "staging"
        self.status = UpdateStatus.IDLE
        self.last_error: Optional[str] = None
        self.active_manifest: Optional[ReleaseManifest] = None

    def check_for_updates(self, channel: Optional[str] = None) -> UpdateCheckResult:
        """Check for updates and update internal state."""
        self.status = UpdateStatus.CHECKING
        self.last_error = None
        res = self.update_service.check_for_updates(channel=channel)
        if res.error:
            self.status = UpdateStatus.ERROR
            self.last_error = res.error
        elif res.available:
            self.status = UpdateStatus.UPDATE_AVAILABLE
            self.active_manifest = res.manifest
        else:
            self.status = UpdateStatus.NO_UPDATE
            self.active_manifest = res.manifest
        return res

    def verify_safety_gates(self) -> Tuple[bool, str]:
        """
        Verify that no automation tasks, schedulers, or device operations are currently active.
        Updates cannot proceed while scripts are executing on physical or emulator devices.
        """
        if self.execution_engine is not None:
            # Check is_running property or running runners
            is_running = getattr(self.execution_engine, "is_running", None)
            if callable(is_running) and is_running():
                return False, "Không thể cập nhật khi tác vụ hoặc thiết bị đang chạy. Vui lòng dừng mọi tác vụ trước."
            elif isinstance(is_running, bool) and is_running:
                return False, "Không thể cập nhật khi tác vụ hoặc thiết bị đang chạy. Vui lòng dừng mọi tác vụ trước."

            runners = getattr(self.execution_engine, "runners", None)
            if isinstance(runners, dict):
                for pid, r in runners.items():
                    if getattr(r, "is_alive", lambda: False)():
                        return False, f"Thiết bị '{pid}' đang chạy tác vụ. Vui lòng dừng trước khi cập nhật."

        return True, "Hệ thống sẵn sàng cập nhật."

    def create_storage_backup(self) -> Path:
        """
        Create a timestamped, hashed backup of desktop_storage.enc.
        Verifies readback integrity before returning.
        """
        if self.storage and hasattr(self.storage, "storage_path") and Path(self.storage.storage_path).exists():
            storage_path = Path(self.storage.storage_path).resolve()
        else:
            storage_path = get_canonical_storage_path()

        if not storage_path.exists():
            logger.info("[UpdateEngine] No existing desktop_storage.enc found to backup.")
            return storage_path

        self.backups_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = self.backups_dir / f"desktop_storage_backup_pre_update_{timestamp}.enc"

        shutil.copy2(storage_path, backup_path)

        # Verify hash
        src_sha = hashlib.sha256(storage_path.read_bytes()).hexdigest()
        bak_sha = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        if src_sha != bak_sha:
            backup_path.unlink(missing_ok=True)
            raise RuntimeError("Lỗi tạo bản sao lưu dữ liệu: SHA-256 không khớp.")

        # Readback decryption check
        try:
            custom_key = getattr(self.storage, "_key", None) if self.storage else None
            test_storage = EncryptedLocalStorage(
                storage_path=str(backup_path), custom_key=custom_key, auto_save=False
            )
            profiles = test_storage.list_profiles()
            logger.info(
                "[UpdateEngine] Storage backup verified: %s (%d profiles, SHA: %s)",
                backup_path.name,
                len(profiles),
                bak_sha[:8],
            )
        except Exception as exc:
            backup_path.unlink(missing_ok=True)
            raise RuntimeError(f"Bản sao lưu không thể giải mã an toàn: {exc}")

        return backup_path

    def prepare_update_package(
        self,
        manifest: ReleaseManifest,
        progress_callback: Optional[Callable[[UpdateProgress], None]] = None,
    ) -> Path:
        """
        Download and extract update package into staging directory.
        """
        safe_to_update, reason = self.verify_safety_gates()
        if not safe_to_update:
            self.status = UpdateStatus.BLOCKED_BUSY
            self.last_error = reason
            raise RuntimeError(reason)

        self.status = UpdateStatus.DOWNLOADING
        pkg_filename = manifest.package_filename or f"aoz_update_{manifest.version}.zip"
        pkg_path = self.staging_dir / pkg_filename

        # Download with verification
        self.update_service.download_package(
            manifest=manifest,
            target_path=pkg_path,
            progress_callback=progress_callback,
        )

        # Extract to staging directory
        self.status = UpdateStatus.READY_TO_INSTALL
        extracted_dir = self.staging_dir / f"extracted_{manifest.version}"
        if extracted_dir.exists():
            shutil.rmtree(extracted_dir, ignore_errors=True)
        extracted_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(pkg_path, "r") as z:
            z.extractall(extracted_dir)

        # Basic payload sanity check: ensure app_desktop.py or relevant core files exist
        has_app = (extracted_dir / "app_desktop.py").exists() or (extracted_dir / "aoz_desktop").exists()
        if not has_app:
            shutil.rmtree(extracted_dir, ignore_errors=True)
            raise RuntimeError("Gói cập nhật không chứa cấu trúc tệp hợp lệ của AOZ Desktop.")

        logger.info("[UpdateEngine] Staged update package successfully in %s", extracted_dir)
        return extracted_dir

    def launch_external_updater(
        self,
        staged_dir: Path,
        storage_backup: Path,
        relaunch_target: Optional[str] = None,
    ) -> subprocess.Popen:
        """
        Spawn the detached external Windows updater process and prepare for application shutdown.
        """
        updater_script = self.app_root / "aoz_desktop" / "updater" / "windows_updater_runner.py"
        if not updater_script.exists():
            raise FileNotFoundError(f"Không tìm thấy trình cài đặt Windows: {updater_script}")

        app_backup_dir = self.backups_dir / f"app_files_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        relaunch = relaunch_target
        if not relaunch:
            bat_launcher = self.app_root / "run_desktop.bat"
            if bat_launcher.exists():
                relaunch = str(bat_launcher)
            else:
                relaunch = f'"{sys.executable}" "{self.app_root / "app_desktop.py"}"'

        cmd = [
            sys.executable,
            str(updater_script),
            "--app-dir",
            str(self.app_root),
            "--staging-dir",
            str(staged_dir),
            "--backup-dir",
            str(app_backup_dir),
            "--storage-backup",
            str(storage_backup),
            "--pid",
            str(os.getpid()),
            "--relaunch",
            relaunch,
        ]

        logger.info("[UpdateEngine] Launching external updater process: %s", " ".join(cmd))

        creationflags = 0
        if sys.platform == "win32":
            creationflags = (
                getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            )

        proc = subprocess.Popen(
            cmd,
            creationflags=creationflags,
            close_fds=(sys.platform != "win32"),
            cwd=str(self.app_root),
        )
        self.status = UpdateStatus.INSTALLING
        return proc

    def check_post_update_result(self) -> Optional[Dict[str, Any]]:
        """
        Check if an update or rollback was performed on previous run.
        Cleans up marker and returns status report.
        """
        result_file = self.data_dir / "update_result.json"
        if not result_file.exists():
            return None

        try:
            with open(result_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            result_file.unlink(missing_ok=True)
            return data
        except Exception as exc:
            logger.warning("[UpdateEngine] Could not read update_result.json: %s", exc)
            return None
