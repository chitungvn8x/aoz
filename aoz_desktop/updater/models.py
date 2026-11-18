"""
Data models and state definitions for AOZ Desktop Self-Update V1.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Dict, Optional


class UpdateStatus(str, Enum):
    IDLE = "IDLE"
    CHECKING = "CHECKING"
    UPDATE_AVAILABLE = "UPDATE_AVAILABLE"
    NO_UPDATE = "NO_UPDATE"
    DOWNLOADING = "DOWNLOADING"
    READY_TO_INSTALL = "READY_TO_INSTALL"
    INSTALLING = "INSTALLING"
    BLOCKED_BUSY = "BLOCKED_BUSY"
    ERROR = "ERROR"
    ROLLED_BACK = "ROLLED_BACK"


@dataclass
class ReleaseManifest:
    version: str
    release_date: str
    channel: str
    min_supported_version: str
    source_commit: str
    release_notes: str
    package_filename: str
    package_url: str
    package_sha256: str
    package_size_bytes: int
    signature: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ReleaseManifest:
        return cls(
            version=str(data.get("version", "")),
            release_date=str(data.get("release_date", "")),
            channel=str(data.get("channel", "stable")),
            min_supported_version=str(data.get("min_supported_version", "1.0.0")),
            source_commit=str(data.get("source_commit", "")),
            release_notes=str(data.get("release_notes", "")),
            package_filename=str(data.get("package_filename", "")),
            package_url=str(data.get("package_url", "")),
            package_sha256=str(data.get("package_sha256", "")).lower(),
            package_size_bytes=int(data.get("package_size_bytes", 0)),
            signature=str(data.get("signature", "")),
        )

    def canonical_bytes(self) -> bytes:
        """
        Return deterministic canonical JSON bytes (excluding signature)
        for Ed25519 cryptographic signing and verification.
        """
        payload = {
            "version": self.version,
            "release_date": self.release_date,
            "channel": self.channel,
            "min_supported_version": self.min_supported_version,
            "source_commit": self.source_commit,
            "release_notes": self.release_notes,
            "package_filename": self.package_filename,
            "package_url": self.package_url,
            "package_sha256": self.package_sha256.lower(),
            "package_size_bytes": self.package_size_bytes,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass
class UpdateCheckResult:
    available: bool
    current_version: str
    latest_version: str
    manifest: Optional[ReleaseManifest] = None
    error: Optional[str] = None


@dataclass
class UpdateProgress:
    percent: int
    bytes_downloaded: int
    total_bytes: int
    status_text: str
