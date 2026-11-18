"""
Standalone External Windows Updater Runner.
Executed in a separate, detached process while the main AOZ application closes.
Performs file replacement, health verification, automatic rollback on defect,
and application relaunch without loss of user configuration or storage.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [WindowsUpdater] %(message)s",
)
logger = logging.getLogger("WindowsUpdater")


def wait_for_process_exit(pid: int, timeout_seconds: int = 20) -> bool:
    """Wait for the target process to terminate cleanly."""
    if pid <= 0:
        return True

    logger.info("Waiting for parent AOZ process (PID %d) to exit...", pid)
    start_time = time.time()
    while time.time() - start_time < timeout_seconds:
        try:
            if sys.platform == "win32":
                import ctypes
                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                SYNCHRONIZE = 0x00100000
                handle = ctypes.windll.kernel32.OpenProcess(
                    PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid
                )
                if not handle:
                    # Process no longer exists
                    logger.info("Process %d has exited.", pid)
                    return True
                exit_code = ctypes.c_ulong()
                ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                ctypes.windll.kernel32.CloseHandle(handle)
                if exit_code.value != 259:  # STILL_ACTIVE = 259
                    logger.info("Process %d terminated with code %d.", pid, exit_code.value)
                    return True
            else:
                os.kill(pid, 0)
        except OSError:
            logger.info("Process %d has exited.", pid)
            return True
        time.sleep(0.5)

    logger.warning("Process %d did not terminate within %ds timeout.", pid, timeout_seconds)
    return False


def copy_tree_with_backup(staging_dir: Path, app_dir: Path, backup_dir: Path) -> List[Path]:
    """
    Copy files from staging_dir to app_dir, backing up any existing target file to backup_dir.
    Returns list of modified/added files.
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    modified_files: List[Path] = []

    for root, _, files in os.walk(staging_dir):
        rel_root = Path(root).relative_to(staging_dir)
        target_root = app_dir / rel_root
        backup_root = backup_dir / rel_root

        for f in files:
            src_file = Path(root) / f
            tgt_file = target_root / f
            bak_file = backup_root / f

            # Do not touch user data directory
            if "data" in rel_root.parts:
                continue

            if tgt_file.exists():
                bak_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(tgt_file, bak_file)

            tgt_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, tgt_file)
            modified_files.append(tgt_file)

    return modified_files


def rollback_files(backup_dir: Path, app_dir: Path):
    """Restore previous application files from backup directory."""
    logger.warning("Initiating rollback from %s to %s...", backup_dir, app_dir)
    if not backup_dir.exists():
        logger.error("Backup directory %s does not exist; cannot rollback.", backup_dir)
        return

    for root, _, files in os.walk(backup_dir):
        rel_root = Path(root).relative_to(backup_dir)
        target_root = app_dir / rel_root

        for f in files:
            bak_file = Path(root) / f
            tgt_file = target_root / f
            tgt_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(bak_file, tgt_file)
            except Exception as exc:
                logger.error("Failed to restore file %s: %s", tgt_file, exc)


def run_health_check(app_dir: Path) -> Tuple[bool, str]:
    """Run basic post-update health validation."""
    # 1. Check Python syntax / import of core desktop module
    check_cmd = [
        sys.executable,
        "-c",
        "import aoz_desktop; from aoz_desktop.core.storage import get_canonical_storage_path; print('HEALTH_OK')",
    ]
    try:
        res = subprocess.run(
            check_cmd,
            cwd=str(app_dir),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0 or "HEALTH_OK" not in res.stdout:
            return False, f"Lỗi khởi động module lõi: {res.stderr.strip() or res.stdout.strip()}"
    except Exception as exc:
        return False, f"Lỗi kiểm tra tính toàn vẹn: {exc}"

    return True, "Health check passed."


def record_result(app_dir: Path, status: str, message: str, version: Optional[str] = None):
    """Write update_result.json in data directory for main app to consume on relaunch."""
    data_dir = app_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    res_path = data_dir / "update_result.json"

    data = {
        "status": status,
        "message": message,
        "version": version or "",
        "timestamp": time.time(),
    }
    with open(res_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def relaunch_app(relaunch_cmd: str, app_dir: Path):
    """Relaunch the AOZ desktop application."""
    logger.info("Relaunching application with command: %s", relaunch_cmd)
    try:
        creationflags = 0
        if sys.platform == "win32":
            creationflags = (
                getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            )

        if relaunch_cmd.endswith(".bat") or relaunch_cmd.endswith(".cmd"):
            subprocess.Popen(
                ["cmd.exe", "/c", relaunch_cmd],
                creationflags=creationflags,
                close_fds=(sys.platform != "win32"),
                cwd=str(app_dir),
            )
        else:
            subprocess.Popen(
                relaunch_cmd,
                shell=True,
                creationflags=creationflags,
                close_fds=(sys.platform != "win32"),
                cwd=str(app_dir),
            )
    except Exception as exc:
        logger.error("Failed to relaunch application: %s", exc)


def main():
    parser = argparse.ArgumentParser(description="AOZ Desktop External Windows Updater")
    parser.add_argument("--app-dir", type=Path, required=True, help="Target application root directory")
    parser.add_argument("--staging-dir", type=Path, required=True, help="Extracted update package directory")
    parser.add_argument("--backup-dir", type=Path, required=True, help="Directory to store file backups for rollback")
    parser.add_argument("--storage-backup", type=Path, default=None, help="Verified pre-update storage backup path")
    parser.add_argument("--pid", type=int, default=0, help="Parent AOZ process PID to wait for exit")
    parser.add_argument("--relaunch", type=str, default="", help="Command to relaunch AOZ after update")
    args = parser.parse_args()

    app_dir = args.app_dir.resolve()
    staging_dir = args.staging_dir.resolve()
    backup_dir = args.backup_dir.resolve()

    logger.info("Starting external update: app_dir=%s, staging_dir=%s", app_dir, staging_dir)

    # 1. Wait for parent AOZ process to exit
    if args.pid > 0:
        exited = wait_for_process_exit(args.pid, timeout_seconds=20)
        if not exited:
            logger.error("Parent process did not exit. Aborting update safely.")
            record_result(app_dir, "ERROR", "Ứng dụng chưa đóng hoàn toàn. Bản cập nhật đã bị hủy an toàn.")
            return 1

    # 2. Perform file copy with backup snapshot
    try:
        copy_tree_with_backup(staging_dir, app_dir, backup_dir)
        logger.info("File replacement completed successfully.")
    except Exception as exc:
        logger.error("File replacement failed: %s. Rolling back...", exc)
        rollback_files(backup_dir, app_dir)
        record_result(app_dir, "ROLLED_BACK", f"Lỗi trong quá trình sao chép tệp: {exc}. Đã hoàn nguyên an toàn.")
        if args.relaunch:
            relaunch_app(args.relaunch, app_dir)
        return 1

    # 3. Post-update health check
    health_ok, reason = run_health_check(app_dir)
    if not health_ok:
        logger.error("Health check failed: %s. Rolling back...", reason)
        rollback_files(backup_dir, app_dir)
        record_result(app_dir, "ROLLED_BACK", f"Kiểm tra sau cập nhật không đạt: {reason}. Đã hoàn nguyên an toàn.")
        if args.relaunch:
            relaunch_app(args.relaunch, app_dir)
        return 1

    # 4. Clean up staging directory
    try:
        shutil.rmtree(staging_dir, ignore_errors=True)
    except Exception:
        pass

    logger.info("Update SUCCESS! Application verified cleanly.")
    record_result(app_dir, "SUCCESS", "Cập nhật phần mềm thành công!")

    # 5. Relaunch application
    if args.relaunch:
        relaunch_app(args.relaunch, app_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
