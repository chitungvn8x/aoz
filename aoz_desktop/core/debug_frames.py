"""
Bounded screenshot dump for diagnosing runs on the phone farm.

Frames are written to <root>/logs/debug_frames/<YYYYMMDD>/ and the folder is
pruned to the newest MAX_FRAMES files, so disk use stays bounded. The file
name is logged so every frame can be matched with its log line.
Measurement / diagnostics only: never alters task behaviour.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Dict, Optional

logger = logging.getLogger("aoz.debug_frames")

MAX_FRAMES = 400
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_BASE_DIR = os.path.join(_ROOT, "logs", "debug_frames")
_lock = threading.Lock()
_saved_since_prune = 0


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text))[:60]


def _prune() -> None:
    files = []
    for root, _, names in os.walk(_BASE_DIR):
        for name in names:
            if name.endswith(".png"):
                path = os.path.join(root, name)
                try:
                    files.append((os.path.getmtime(path), path))
                except OSError:
                    pass
    files.sort()
    for _, path in files[:-MAX_FRAMES] if len(files) > MAX_FRAMES else []:
        try:
            os.remove(path)
        except OSError:
            pass


JOB_PICTURE_DAYS = 7
_JOB_PICTURE = re.compile(r"(\d{8}_\d{6}_.+|dependency_.+_\d{13})\.png")
_folder_cleaned: Dict[str, float] = {}


def prune_job_pictures(folder: str, days: int = JOB_PICTURE_DAYS) -> int:
    """Delete the pictures a job saved in its own log folder more than ``days`` ago. Looks at most every 6 hours.

    Only files named the way the jobs name them are touched, and no sub-folders.
    """
    now = time.time()
    with _lock:
        if now - _folder_cleaned.get(folder, float("-inf")) < 6 * 3600:
            return 0
        _folder_cleaned[folder] = now
    gone = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if _JOB_PICTURE.fullmatch(entry.name) and entry.is_file() and now - entry.stat().st_mtime > days * 86400:
                        os.remove(entry.path)
                        gone += 1
                except OSError:
                    pass
    except OSError as exc:
        logger.debug("prune_job_pictures failed: %s", exc)
    if gone:
        logger.info("Deleted %d pictures older than %d days in %s.", gone, days, os.path.basename(folder))
    return gone


def save_debug_frame(screenshot, profile_id: str, task_key: str, tag: str) -> Optional[str]:
    """Save ``screenshot`` (BGR ndarray) and return its path, or None."""
    global _saved_since_prune
    if screenshot is None:
        return None
    if not profile_id:
        profile_id = (threading.current_thread().name or "").replace("ProfileRunner-", "")
    try:
        import cv2

        day_dir = os.path.join(_BASE_DIR, time.strftime("%Y%m%d"))
        os.makedirs(day_dir, exist_ok=True)
        stamp = time.strftime("%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"
        name = f"{stamp}_{_safe(profile_id)}_{_safe(task_key)}_{_safe(tag)}.png"
        path = os.path.join(day_dir, name)
        if not cv2.imwrite(path, screenshot):
            return None
        logger.info("[%s] DEBUG_FRAME %s/%s (%s, %s)", profile_id,
                    os.path.basename(day_dir), name, task_key, tag)
        with _lock:
            _saved_since_prune += 1
            if _saved_since_prune >= 20:
                _saved_since_prune = 0
                _prune()
        return path
    except Exception as exc:  # pragma: no cover - diagnostics must never raise
        logger.debug("save_debug_frame failed: %s", exc)
        return None
