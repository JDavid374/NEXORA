"""Servicios de auto-actualizacion segura desde GitHub Releases (desktop-v*)."""

from __future__ import annotations

from nexora.infrastructure.updates.github_updater import (
    DEFAULT_GITHUB_REPO,
    DESKTOP_RELEASE_TAG_PREFIX,
    INSTALLER_ASSET_NAME,
    SHA256SUMS_ASSET_NAME,
    GitHubReleasesUpdater,
    ReleaseInfo,
    UpdateCheckResult,
    UpdateVerificationError,
    is_version_newer,
    parse_release_version,
    parse_sha256sums,
    verify_file_sha256,
)

__all__ = [
    "DEFAULT_GITHUB_REPO",
    "DESKTOP_RELEASE_TAG_PREFIX",
    "INSTALLER_ASSET_NAME",
    "SHA256SUMS_ASSET_NAME",
    "GitHubReleasesUpdater",
    "ReleaseInfo",
    "UpdateCheckResult",
    "UpdateVerificationError",
    "is_version_newer",
    "parse_release_version",
    "parse_sha256sums",
    "verify_file_sha256",
]
