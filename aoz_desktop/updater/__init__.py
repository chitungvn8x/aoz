"""
AOZ Desktop Self-Update V1 Architecture and Utilities.
"""
from .models import ReleaseManifest, UpdateCheckResult, UpdateProgress, UpdateStatus
from .update_verifier import (
    PINNED_RELEASE_PUBLIC_KEY,
    is_version_compatible,
    is_version_greater,
    parse_semver,
    sign_manifest,
    verify_manifest_signature,
)
from .update_engine import UpdateEngine
from .local_delivery_server import LocalDeliveryServer

__all__ = [
    "ReleaseManifest",
    "UpdateCheckResult",
    "UpdateProgress",
    "UpdateStatus",
    "UpdateEngine",
    "LocalDeliveryServer",
    "PINNED_RELEASE_PUBLIC_KEY",
    "parse_semver",
    "is_version_greater",
    "is_version_compatible",
    "verify_manifest_signature",
    "sign_manifest",
]
