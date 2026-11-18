"""
Update Service: Client abstraction for Layer B update delivery.
Queries update service for approved release manifests, verifies cryptographic signatures,
and downloads release packages with integrity verification.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from aoz_desktop import __version__ as APP_VERSION
from aoz_desktop.updater.models import (
    ReleaseManifest,
    UpdateCheckResult,
    UpdateProgress,
    UpdateStatus,
)
from aoz_desktop.updater.update_verifier import (
    PINNED_RELEASE_PUBLIC_KEY,
    is_version_compatible,
    is_version_greater,
    verify_manifest_signature,
)

logger = logging.getLogger(__name__)

DEFAULT_UPDATE_ENDPOINT = os.getenv(
    "AOZ_UPDATE_ENDPOINT", "https://update.aoz-automation.internal/api/v1/update"
)


class UpdateService:
    """
    Client service for checking and downloading signed AOZ software updates.
    Ensures zero GitHub credentials or repo tokens are present on the client.
    """

    def __init__(
        self,
        endpoint_url: Optional[str] = None,
        current_version: Optional[str] = None,
        channel: str = "stable",
        public_key_hex: Optional[str] = None,
        timeout_seconds: int = 10,
    ):
        self.endpoint_url = (endpoint_url or DEFAULT_UPDATE_ENDPOINT).rstrip("/")
        self.current_version = current_version or APP_VERSION
        self.channel = channel
        self.public_key_hex = public_key_hex or PINNED_RELEASE_PUBLIC_KEY
        self.timeout_seconds = timeout_seconds

    def check_for_updates(
        self,
        channel: Optional[str] = None,
        auth_token: Optional[str] = None,
    ) -> UpdateCheckResult:
        """
        Check for available updates on the specified channel.
        Returns UpdateCheckResult with availability, latest manifest, or descriptive error.
        """
        target_channel = channel or self.channel
        url = f"{self.endpoint_url}/check?channel={urllib.parse.quote(target_channel)}&current_version={urllib.parse.quote(self.current_version)}"

        req = urllib.request.Request(url)
        req.add_header("User-Agent", f"AOZ-Desktop-Pro/{self.current_version}")
        req.add_header("Accept", "application/json")
        if auth_token:
            req.add_header("Authorization", f"Bearer {auth_token}")

        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                status_code = resp.status
                if status_code != 200:
                    return UpdateCheckResult(
                        available=False,
                        current_version=self.current_version,
                        latest_version=self.current_version,
                        error=f"Máy chủ trả về mã trạng thái: {status_code}",
                    )
                raw_data = resp.read().decode("utf-8")
                data = json.loads(raw_data)
        except urllib.error.HTTPError as exc:
            logger.warning("[UpdateService] HTTP error during check: %s", exc)
            return UpdateCheckResult(
                available=False,
                current_version=self.current_version,
                latest_version=self.current_version,
                error=f"Lỗi kết nối máy chủ cập nhật (HTTP {exc.code})",
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("[UpdateService] Connection error: %s", exc)
            return UpdateCheckResult(
                available=False,
                current_version=self.current_version,
                latest_version=self.current_version,
                error="Không thể kết nối đến máy chủ cập nhật. Vui lòng kiểm tra mạng.",
            )
        except json.JSONDecodeError:
            return UpdateCheckResult(
                available=False,
                current_version=self.current_version,
                latest_version=self.current_version,
                error="Dữ liệu phản hồi từ máy chủ cập nhật không hợp lệ.",
            )

        # Parse manifest from response
        manifest_data = data.get("manifest") if "manifest" in data else data
        if not manifest_data or not isinstance(manifest_data, dict):
            return UpdateCheckResult(
                available=False,
                current_version=self.current_version,
                latest_version=self.current_version,
                error="Máy chủ không cung cấp bản phát hành hợp lệ.",
            )

        manifest = ReleaseManifest.from_dict(manifest_data)

        # Verify signature
        if not verify_manifest_signature(manifest, self.public_key_hex):
            logger.error("[UpdateService] Signature verification failed for version %s", manifest.version)
            return UpdateCheckResult(
                available=False,
                current_version=self.current_version,
                latest_version=manifest.version,
                error="Chữ ký số của bản cập nhật không hợp lệ hoặc đã bị chỉnh sửa.",
            )

        # Check compatibility
        if not is_version_compatible(manifest.min_supported_version, self.current_version):
            logger.warning(
                "[UpdateService] Incompatible update: requires min %s, current is %s",
                manifest.min_supported_version,
                self.current_version,
            )
            return UpdateCheckResult(
                available=False,
                current_version=self.current_version,
                latest_version=manifest.version,
                manifest=manifest,
                error=f"Bản cập nhật yêu cầu phiên bản tối thiểu {manifest.min_supported_version}. Vui lòng liên hệ hỗ trợ.",
            )

        # Check monotonicity
        is_newer = is_version_greater(manifest.version, self.current_version)
        return UpdateCheckResult(
            available=is_newer,
            current_version=self.current_version,
            latest_version=manifest.version,
            manifest=manifest,
        )

    def download_package(
        self,
        manifest: ReleaseManifest,
        target_path: Path,
        progress_callback: Optional[Callable[[UpdateProgress], None]] = None,
        auth_token: Optional[str] = None,
    ) -> Path:
        """
        Download the update package payload, streaming to disk while computing SHA-256.
        Validates hash and size strictly before confirming completion.
        """
        target_path.parent.mkdir(parents=True, exist_ok=True)
        pkg_url = manifest.package_url
        if not (pkg_url.startswith("http://") or pkg_url.startswith("https://")):
            # Relative URL against endpoint
            pkg_url = f"{self.endpoint_url}/{pkg_url.lstrip('/')}"

        req = urllib.request.Request(pkg_url)
        req.add_header("User-Agent", f"AOZ-Desktop-Pro/{self.current_version}")
        if auth_token:
            req.add_header("Authorization", f"Bearer {auth_token}")

        hasher = hashlib.sha256()
        total_size = manifest.package_size_bytes or 0
        downloaded = 0
        chunk_size = 64 * 1024

        temp_target = target_path.with_suffix(f"{target_path.suffix}.tmp")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds * 3) as resp, open(
                temp_target, "wb"
            ) as out_f:
                content_length = resp.headers.get("Content-Length")
                if content_length:
                    total_size = int(content_length)

                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)

                    if progress_callback:
                        pct = int((downloaded / total_size) * 100) if total_size > 0 else 0
                        progress_callback(
                            UpdateProgress(
                                percent=min(100, pct),
                                bytes_downloaded=downloaded,
                                total_bytes=total_size,
                                status_text=f"Đang tải xuống ({downloaded // 1024} KB / {total_size // 1024} KB)...",
                            )
                        )

            # Validate byte size
            if total_size > 0 and downloaded != total_size:
                raise ValueError(
                    f"Kích thước tải xuống không khớp: nhận được {downloaded} bytes, yêu cầu {total_size} bytes."
                )

            # Validate SHA-256 digest
            computed_hash = hasher.hexdigest().lower()
            if computed_hash != manifest.package_sha256.lower():
                raise ValueError(
                    f"Sai lệch mã băm SHA-256: tính được {computed_hash}, yêu cầu {manifest.package_sha256.lower()}."
                )

            # Atomically rename to final target path
            if target_path.exists():
                target_path.unlink()
            temp_target.rename(target_path)
            logger.info("[UpdateService] Package downloaded and verified: %s", target_path)
            return target_path

        except Exception as exc:
            if temp_target.exists():
                try:
                    temp_target.unlink()
                except Exception:
                    pass
            logger.error("[UpdateService] Download failed: %s", exc)
            raise
