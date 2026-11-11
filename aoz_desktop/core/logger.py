"""
AOZ Desktop Enterprise Logging Infrastructure.
Provides:
- 7-day daily rolling file log handler (TimedRotatingFileHandler).
- Formatting with timestamp, level, tag, and thread info.
- Standalone zip archive exporter for diagnostic bundle distribution.
"""

from __future__ import annotations

import os
import zipfile
import logging
from logging.handlers import TimedRotatingFileHandler
from datetime import datetime
from typing import Optional


LOGS_DIR_NAME = "logs"
DEFAULT_BACKUP_DAYS = 7


def setup_desktop_logging(
    base_dir: Optional[str] = None,
    backup_days: int = DEFAULT_BACKUP_DAYS,
    log_level: int = logging.INFO
) -> logging.Logger:
    """
    Initializes daily rolling file logger and standard console logger.
    Files are stored in <base_dir>/logs/aoz_desktop.log with daily rotation.
    """
    if base_dir is None:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

    logs_dir = os.path.join(base_dir, LOGS_DIR_NAME)
    os.makedirs(logs_dir, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Avoid duplicate handlers on re-initialization
    for handler in list(root_logger.handlers):
        if isinstance(handler, TimedRotatingFileHandler):
            return root_logger

    log_filepath = os.path.join(logs_dir, "aoz_desktop.log")

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Daily midnight rotation with 7-day retention
    file_handler = TimedRotatingFileHandler(
        filename=log_filepath,
        when="midnight",
        interval=1,
        backupCount=backup_days,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(log_level)
    root_logger.addHandler(file_handler)

    return root_logger


def export_logs_archive(output_zip_path: str, logs_dir: Optional[str] = None) -> int:
    """
    Packs all log files from logs_dir into a compressed ZIP archive.
    Returns the number of files archived.
    """
    if logs_dir is None:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        logs_dir = os.path.join(base_dir, LOGS_DIR_NAME)

    if not os.path.exists(logs_dir):
        os.makedirs(logs_dir, exist_ok=True)

    os.makedirs(os.path.dirname(os.path.abspath(output_zip_path)), exist_ok=True)

    file_count = 0
    with zipfile.ZipFile(output_zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for root, _, files in os.walk(logs_dir):
            for file in files:
                if file.endswith(".log") or file.endswith(".txt"):
                    full_path = os.path.join(root, file)
                    arcname = os.path.relpath(full_path, logs_dir)
                    archive.write(full_path, arcname=arcname)
                    file_count += 1

    return file_count
