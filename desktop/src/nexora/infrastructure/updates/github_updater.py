"""Auto-actualizacion desde GitHub Releases filtrada por `desktop-v*` con verificacion SHA-256."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from nexora.domain.exceptions.errors import NexoraError
from nexora.infrastructure.configuration.schema import UpdatesConfig

logger = logging.getLogger(__name__)

DEFAULT_GITHUB_REPO = "JDavid374/NEXORA"
DESKTOP_RELEASE_TAG_PREFIX = "desktop-v"
INSTALLER_ASSET_NAME = "NEXORA-Setup.exe"
SHA256SUMS_ASSET_NAME = "SHA256SUMS.txt"

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class UpdateVerificationError(NexoraError):
    """Error al verificar la integridad SHA-256 o autenticidad de un paquete de actualizacion."""


@dataclass(frozen=True, slots=True)
class ReleaseInfo:
    """Metadatos relevantes de un release publico `desktop-vX.Y.Z`."""

    tag_name: str
    version: str
    release_notes: str
    published_at: str
    installer_url: str | None
    checksums_url: str | None
    html_url: str = ""


@dataclass(frozen=True, slots=True)
class UpdateCheckResult:
    """Resultado de una comprobacion de actualizaciones (sin lanzar en modo offline)."""

    checked: bool
    update_available: bool
    current_version: str
    latest_release: ReleaseInfo | None = None
    skipped: bool = False
    error_message: str = ""


def parse_release_version(tag_or_version: str) -> tuple[int, int, int] | None:
    """Extrae una tupla semver `(major, minor, patch)` desde `desktop-vX.Y.Z` o `X.Y.Z`."""
    raw = tag_or_version.strip()
    if raw.startswith(DESKTOP_RELEASE_TAG_PREFIX):
        raw = raw[len(DESKTOP_RELEASE_TAG_PREFIX) :]
    elif raw.startswith("v"):
        raw = raw[1:]
    match = _SEMVER_RE.match(raw)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def is_version_newer(candidate: str, current: str) -> bool:
    """Devuelve True solo si `candidate` representa una version semver estrictamente mayor."""
    cand_tuple = parse_release_version(candidate)
    curr_tuple = parse_release_version(current)
    if cand_tuple is None or curr_tuple is None:
        return False
    return cand_tuple > curr_tuple


def parse_sha256sums(content: str) -> dict[str, str]:
    """Interpreta un archivo `SHA256SUMS.txt` devolviendo `{nombre_archivo: hash_lower}`."""
    checksums: dict[str, str] = {}
    for line in content.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        parts = clean.split(maxsplit=1)
        if len(parts) != 2:
            continue
        digest, raw_name = parts
        digest = digest.strip().lower()
        name = raw_name.strip().lstrip("*").strip()
        if len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest) and name:
            checksums[name] = digest
            checksums[Path(name).name] = digest
    return checksums


def verify_file_sha256(file_path: Path, expected_sha256: str) -> str:
    """Verifica el hash SHA-256 de `file_path` contra `expected_sha256`."""
    expected = expected_sha256.strip().lower()
    if len(expected) != 64:
        raise UpdateVerificationError("El hash SHA-256 esperado no tiene formato válido.")
    if not file_path.is_file():
        raise UpdateVerificationError(f"No se encontró el archivo a verificar: {file_path.name}")

    hasher = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)
    actual = hasher.hexdigest().lower()
    if actual != expected:
        raise UpdateVerificationError(
            f"La verificación de seguridad falló para «{file_path.name}». "
            "El archivo descargado no coincide con la firma esperada."
        )
    return actual


class GitHubReleasesUpdater:
    """Consulta, descarga y valida actualizaciones de NEXORA Desktop desde GitHub Releases."""

    def __init__(
        self,
        *,
        repo: str = DEFAULT_GITHUB_REPO,
        tag_prefix: str = DESKTOP_RELEASE_TAG_PREFIX,
        timeout_seconds: float = 3.0,
        client_factory: Callable[[float], httpx.Client] | None = None,
    ) -> None:
        self._repo = repo.strip()
        self._tag_prefix = tag_prefix
        self._timeout = max(0.5, float(timeout_seconds))
        self._client_factory = client_factory or self._default_client

    @staticmethod
    def _default_client(timeout_s: float) -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(timeout_s, connect=timeout_s),
            follow_redirects=True,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "NEXORA-Desktop-Updater",
            },
        )

    @property
    def releases_api_url(self) -> str:
        return f"https://api.github.com/repos/{self._repo}/releases"

    def should_check_automatically(
        self,
        updates_cfg: UpdatesConfig,
        *,
        now_utc: datetime | None = None,
    ) -> bool:
        """Determina si corresponde comprobar actualizaciones segun `auto_check_enabled` e intervalo."""
        if not updates_cfg.auto_check_enabled:
            return False
        if not updates_cfg.last_check_utc:
            return True
        now = now_utc or datetime.now(UTC)
        try:
            last = datetime.fromisoformat(updates_cfg.last_check_utc)
            if last.tzinfo is None:
                last = last.replace(tzinfo=UTC)
        except ValueError:
            return True
        return (now - last) >= timedelta(days=int(updates_cfg.check_interval_days))

    def _select_latest_desktop_release(self, payload: Any) -> ReleaseInfo | None:
        if not isinstance(payload, list):
            return None
        best: tuple[tuple[int, int, int], ReleaseInfo] | None = None
        for item in payload:
            if not isinstance(item, dict):
                continue
            if item.get("draft") or item.get("prerelease"):
                continue
            tag = str(item.get("tag_name") or "").strip()
            if not tag.startswith(self._tag_prefix):
                continue
            ver_tuple = parse_release_version(tag)
            if ver_tuple is None:
                continue
            installer_url: str | None = None
            checksums_url: str | None = None
            raw_assets = item.get("assets")
            if isinstance(raw_assets, list):
                for asset in raw_assets:
                    if not isinstance(asset, dict):
                        continue
                    name = str(asset.get("name") or "").strip()
                    dl_url = str(asset.get("browser_download_url") or "").strip()
                    if not dl_url.startswith("https://"):
                        continue
                    if name == INSTALLER_ASSET_NAME:
                        installer_url = dl_url
                    elif name == SHA256SUMS_ASSET_NAME:
                        checksums_url = dl_url

            info = ReleaseInfo(
                tag_name=tag,
                version=f"{ver_tuple[0]}.{ver_tuple[1]}.{ver_tuple[2]}",
                release_notes=str(item.get("body") or "").strip(),
                published_at=str(item.get("published_at") or "").strip(),
                installer_url=installer_url,
                checksums_url=checksums_url,
                html_url=str(item.get("html_url") or "").strip(),
            )
            if best is None or ver_tuple > best[0]:
                best = (ver_tuple, info)
        return best[1] if best is not None else None

    def check_for_updates(
        self,
        *,
        current_version: str,
        skipped_version: str | None = None,
        ignore_skipped: bool = False,
        timeout_seconds: float | None = None,
    ) -> UpdateCheckResult:
        """Consulta GitHub Releases y compara contra `current_version` sin bloquear offline."""
        eff_timeout = self._timeout if timeout_seconds is None else max(0.5, float(timeout_seconds))
        try:
            with self._client_factory(eff_timeout) as client:
                resp = client.get(self.releases_api_url, params={"per_page": 20})
                resp.raise_for_status()
                latest = self._select_latest_desktop_release(resp.json())
        except (httpx.HTTPError, ValueError) as exc:
            logger.debug("No se pudo comprobar actualizaciones en GitHub: %s", exc)
            return UpdateCheckResult(
                checked=False,
                update_available=False,
                current_version=current_version,
                error_message="No fue posible comprobar actualizaciones en este momento.",
            )

        if latest is None:
            return UpdateCheckResult(
                checked=True,
                update_available=False,
                current_version=current_version,
            )

        if not is_version_newer(latest.version, current_version):
            return UpdateCheckResult(
                checked=True,
                update_available=False,
                current_version=current_version,
                latest_release=latest,
            )

        is_skipped = bool(
            not ignore_skipped
            and skipped_version
            and parse_release_version(skipped_version) == parse_release_version(latest.version)
        )
        return UpdateCheckResult(
            checked=True,
            update_available=not is_skipped,
            current_version=current_version,
            latest_release=latest,
            skipped=is_skipped,
        )

    def fetch_expected_sha256(
        self,
        release: ReleaseInfo,
        *,
        asset_name: str = INSTALLER_ASSET_NAME,
    ) -> str:
        """Descarga `SHA256SUMS.txt` y extrae el hash esperado para `asset_name`."""
        if not release.checksums_url or not release.checksums_url.startswith("https://"):
            raise UpdateVerificationError(
                "Esta versión no incluye el archivo de verificación de seguridad (SHA256SUMS.txt)."
            )
        try:
            with self._client_factory(max(10.0, self._timeout)) as client:
                resp = client.get(release.checksums_url)
                resp.raise_for_status()
                sums = parse_sha256sums(resp.text)
        except httpx.HTTPError as exc:
            raise UpdateVerificationError(
                "No se pudo descargar el archivo de verificación de seguridad."
            ) from exc

        expected = sums.get(asset_name)
        if not expected:
            raise UpdateVerificationError(
                f"No se encontró la firma SHA-256 para «{asset_name}»."
            )
        return expected

    def download_and_verify_installer(
        self,
        release: ReleaseInfo,
        target_dir: Path,
        *,
        progress_callback: Callable[[int], None] | None = None,
    ) -> Path:
        """Descarga `NEXORA-Setup.exe` y valida su SHA-256; elimina el archivo si falla."""
        if not release.installer_url or not release.installer_url.startswith("https://"):
            raise UpdateVerificationError(
                "Esta versión no incluye un instalador descargable para Windows."
            )

        expected_sha = self.fetch_expected_sha256(release, asset_name=INSTALLER_ASSET_NAME)
        target_dir.mkdir(parents=True, exist_ok=True)
        final_path = target_dir / f"NEXORA-Setup-{release.version}.exe"
        part_path = final_path.with_suffix(".exe.part")

        try:
            with (
                self._client_factory(max(30.0, self._timeout)) as client,
                client.stream("GET", release.installer_url) as resp,
            ):
                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                downloaded = 0
                with part_path.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback is not None and total > 0:
                            pct = min(99, int((downloaded * 100) / total))
                            progress_callback(pct)
            verify_file_sha256(part_path, expected_sha)
            part_path.replace(final_path)
            if progress_callback is not None:
                progress_callback(100)
            return final_path
        except Exception:
            part_path.unlink(missing_ok=True)
            raise
