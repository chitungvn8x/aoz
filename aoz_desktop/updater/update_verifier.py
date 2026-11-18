"""
Cryptographic signature verification and version monotonicity for AOZ Desktop Updater.
Uses Ed25519 asymmetric signatures to ensure client only accepts authorized releases.
"""
from __future__ import annotations

import logging
import re
from typing import Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519

from .models import ReleaseManifest

logger = logging.getLogger(__name__)

# Authoritative AOZ Official Release Pinned Ed25519 Public Key (32 bytes raw hex)
PINNED_RELEASE_PUBLIC_KEY = (
    "813f99d4849c139323dd18bb7a1e7244b0302b1cc931c7e77e9daa0c6243c68a"
)


def parse_semver(version_str: str) -> Tuple[int, int, int, str]:
    """
    Parse a semantic version string (e.g. '1.2.3' or '1.2.3-beta.1').
    Returns (major, minor, patch, prerelease).
    """
    clean = version_str.strip().lstrip("vV")
    pattern = r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$"
    m = re.match(pattern, clean)
    if not m:
        # Fallback for non-strict versioning
        nums = [int(p) for p in re.findall(r"\d+", clean)]
        while len(nums) < 3:
            nums.append(0)
        return (nums[0], nums[1], nums[2], "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or "")


def is_version_greater(candidate: str, current: str) -> bool:
    """Return True if candidate version is strictly greater than current version."""
    c_maj, c_min, c_pat, c_pre = parse_semver(candidate)
    k_maj, k_min, k_pat, k_pre = parse_semver(current)

    if (c_maj, c_min, c_pat) != (k_maj, k_min, k_pat):
        return (c_maj, c_min, c_pat) > (k_maj, k_min, k_pat)

    # If numeric parts are equal, stable release (empty prerelease) is greater than prerelease
    if not c_pre and k_pre:
        return True
    if c_pre and not k_pre:
        return False
    return c_pre > k_pre


def is_version_compatible(min_supported: str, current: str) -> bool:
    """Return True if current version meets or exceeds min_supported version."""
    if not min_supported:
        return True
    c_maj, c_min, c_pat, _ = parse_semver(current)
    m_maj, m_min, m_pat, _ = parse_semver(min_supported)
    return (c_maj, c_min, c_pat) >= (m_maj, m_min, m_pat)


def verify_manifest_signature(
    manifest: ReleaseManifest,
    public_key_hex: Optional[str] = None,
) -> bool:
    """
    Verify the Ed25519 signature of the release manifest using the pinned public key
    (or custom public key if provided).
    """
    if not manifest.signature:
        logger.warning("[UpdateVerifier] Release manifest has no signature.")
        return False

    pub_hex = public_key_hex or PINNED_RELEASE_PUBLIC_KEY
    try:
        pub_bytes = bytes.fromhex(pub_hex)
        sig_bytes = bytes.fromhex(manifest.signature)
        public_key = ed25519.Ed25519PublicKey.from_public_bytes(pub_bytes)
        canonical = manifest.canonical_bytes()
        public_key.verify(sig_bytes, canonical)
        logger.info("[UpdateVerifier] Release manifest signature verified successfully.")
        return True
    except (ValueError, InvalidSignature) as exc:
        logger.error("[UpdateVerifier] Signature verification failed: %s", exc)
        return False
    except Exception as exc:
        logger.error("[UpdateVerifier] Unexpected error during verification: %s", exc)
        return False


def sign_manifest(manifest: ReleaseManifest, private_key_hex: str) -> str:
    """
    Sign a release manifest using the Ed25519 private key (for release packaging).
    Sets and returns manifest.signature.
    """
    priv_bytes = bytes.fromhex(private_key_hex)
    private_key = ed25519.Ed25519PrivateKey.from_private_bytes(priv_bytes)
    canonical = manifest.canonical_bytes()
    sig_bytes = private_key.sign(canonical)
    manifest.signature = sig_bytes.hex()
    return manifest.signature
