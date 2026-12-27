"""Gestor del sidecar local llama.cpp (`llama-server.exe` + Qwen 2.5 GGUF).

Garantias del Plan Maestro (Seccion 4.12.3):
- Deteccion automatica de RAM via GlobalMemoryStatusEx (eco 0.5B si <12GB, standard 1.5B si >=12GB).
- Descarga on-demand resumible (Range + archivo .part) con verificacion SHA-256 antes de activar.
- Ejecucion bajo demanda en loopback efimero `127.0.0.1:<puerto>` con `--ctx-size 4096 --parallel 1 --jinja`.
- Auto-apagado por inactividad (`local_idle_shutdown_seconds`, por defecto 180 s) -> 0 MB RAM en reposo.
- Apagado inmediato al cambiar de modo o cerrar la aplicacion.
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from nexora.domain.enums.domain_enums import LocalRamProfile
from nexora.domain.exceptions.errors import NexoraError as DomainError
from nexora.infrastructure.logging.logger_config import redact_secrets

logger = logging.getLogger("nexora.ai.local_sidecar")


@dataclass(frozen=True, slots=True)
class LocalModelSpec:
    profile: LocalRamProfile
    display_name: str
    filename: str
    model_id: str
    approx_size_mb: int
    download_url: str
    sha256: str | None = None  # Si es None, se verifica tamano minimo + cabecera magica GGUF


# Catalogo oficial Qwen 2.5 Instruct cuantizado Q4_K_M (CPU x64, huella minima de RAM/disco)
# Digests SHA-256 verificados desde el API oficial LFS de Hugging Face (AUD4-R01).
LOCAL_MODEL_CATALOG: dict[LocalRamProfile, LocalModelSpec] = {
    LocalRamProfile.ECO: LocalModelSpec(
        profile=LocalRamProfile.ECO,
        display_name="Qwen 2.5 0.5B Instruct (Q4_K_M · Eco ~469 MB)",
        filename="qwen2.5-0.5b-instruct-q4_k_m.gguf",
        model_id="qwen2.5-0.5b-instruct",
        approx_size_mb=469,
        download_url=(
            "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/"
            "qwen2.5-0.5b-instruct-q4_k_m.gguf"
        ),
        sha256="74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",
    ),
    LocalRamProfile.STANDARD: LocalModelSpec(
        profile=LocalRamProfile.STANDARD,
        display_name="Qwen 2.5 1.5B Instruct (Q4_K_M · Estandar ~1.07 GB)",
        filename="qwen2.5-1.5b-instruct-q4_k_m.gguf",
        model_id="qwen2.5-1.5b-instruct",
        approx_size_mb=1066,
        download_url=(
            "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
            "qwen2.5-1.5b-instruct-q4_k_m.gguf"
        ),
        sha256="6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
    ),
}

# Releases oficiales CPU Windows x64 MIT de ggml-org/llama.cpp
# Nota: usamos /releases?per_page=15 porque /releases/latest puede apuntar a un tag auxiliar sin binarios Windows.
LLAMA_CPP_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def detect_system_ram_gb() -> float:
    """Detecta la RAM fisica total del equipo en GiB usando GlobalMemoryStatusEx en Windows."""
    if sys.platform == "win32":
        try:
            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return round(status.ullTotalPhys / (1024**3), 2)
        except Exception:
            pass
    return 8.0


def resolve_effective_ram_profile(
    requested: LocalRamProfile,
    *,
    ram_gb: float | None = None,
) -> LocalRamProfile:
    if requested == LocalRamProfile.ECO:
        return LocalRamProfile.ECO
    if requested == LocalRamProfile.STANDARD:
        return LocalRamProfile.STANDARD
    detected = detect_system_ram_gb() if ram_gb is None else ram_gb
    return LocalRamProfile.STANDARD if detected >= 12.0 else LocalRamProfile.ECO


def _find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class LocalSidecarStatus:
    ram_gb: float
    requested_profile: LocalRamProfile
    effective_profile: LocalRamProfile
    model_spec: LocalModelSpec
    binary_installed: bool
    model_installed: bool
    installed_model_size_mb: float
    is_running: bool
    port: int | None
    models_dir: Path


class LocalLlamaSidecarManager:
    """Administra descarga, ciclo de vida on-demand y auto-apagado de llama-server.exe."""

    def __init__(
        self,
        ai_models_dir: Path,
        *,
        ram_detector: Callable[[], float] = detect_system_ram_gb,
        process_launcher: Callable[..., subprocess.Popen[bytes]] | None = None,
        health_checker: Callable[[str], bool] | None = None,
    ) -> None:
        self._models_root = ai_models_dir
        self._bin_dir = ai_models_dir / "bin"
        self._gguf_dir = ai_models_dir / "models"
        self._ram_detector = ram_detector
        self._process_launcher = process_launcher or subprocess.Popen
        self._health_checker = health_checker or self._default_health_check

        self._lock = threading.RLock()
        self._process: subprocess.Popen[bytes] | None = None
        self._port: int | None = None
        self._active_profile: LocalRamProfile | None = None
        self._idle_timer: threading.Timer | None = None
        self._idle_timeout_seconds: int = 180
        self._active_requests: int = 0

    @property
    def models_root(self) -> Path:
        return self._models_root

    def binary_path(self) -> Path:
        exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
        return self._bin_dir / exe_name

    def model_path(self, profile: LocalRamProfile) -> Path:
        effective = resolve_effective_ram_profile(profile, ram_gb=self._ram_detector())
        return self._gguf_dir / LOCAL_MODEL_CATALOG[effective].filename

    def get_status(self, requested_profile: LocalRamProfile = LocalRamProfile.AUTO) -> LocalSidecarStatus:
        with self._lock:
            ram_gb = self._ram_detector()
            effective = resolve_effective_ram_profile(requested_profile, ram_gb=ram_gb)
            spec = LOCAL_MODEL_CATALOG[effective]
            bin_path = self.binary_path()
            gguf_path = self._gguf_dir / spec.filename
            size_mb = round(gguf_path.stat().st_size / (1024 * 1024), 1) if gguf_path.exists() else 0.0
            running = self._is_process_alive_unlocked()
            return LocalSidecarStatus(
                ram_gb=ram_gb,
                requested_profile=requested_profile,
                effective_profile=effective,
                model_spec=spec,
                binary_installed=bin_path.exists(),
                model_installed=gguf_path.exists(),
                installed_model_size_mb=size_mb,
                is_running=running,
                port=self._port if running else None,
                models_dir=self._models_root,
            )

    def _is_process_alive_unlocked(self) -> bool:
        if self._process is None:
            return False
        return self._process.poll() is None

    def _cancel_idle_timer_unlocked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def touch_activity(self, idle_shutdown_seconds: int | None = None) -> None:
        """Reinicia el temporizador de auto-apagado por inactividad."""
        with self._lock:
            if idle_shutdown_seconds is not None:
                self._idle_timeout_seconds = max(30, int(idle_shutdown_seconds))
            self._cancel_idle_timer_unlocked()
            if self._active_requests > 0 or not self._is_process_alive_unlocked():
                return
            timer = threading.Timer(float(self._idle_timeout_seconds), self._on_idle_timeout)
            timer.daemon = True
            timer.start()
            self._idle_timer = timer

    @contextmanager
    def active_request(self, idle_shutdown_seconds: int | None = None) -> Iterator[None]:
        """Pausa el auto-apagado por inactividad mientras exista una inferencia activa."""
        with self._lock:
            if idle_shutdown_seconds is not None:
                self._idle_timeout_seconds = max(30, int(idle_shutdown_seconds))
            self._active_requests += 1
            self._cancel_idle_timer_unlocked()
        try:
            yield
        finally:
            with self._lock:
                self._active_requests = max(0, self._active_requests - 1)
                if self._active_requests == 0 and self._is_process_alive_unlocked():
                    self.touch_activity()

    def _on_idle_timeout(self) -> None:
        with self._lock:
            if self._active_requests > 0:
                return
        logger.info("Auto-apagado por inactividad de llama-server local (0 MB RAM en reposo).")
        self.stop()

    def stop(self) -> bool:
        """Detiene inmediatamente llama-server.exe si estaba activo (garantiza 0 procesos huerfanos)."""
        with self._lock:
            self._cancel_idle_timer_unlocked()
            proc = self._process
            self._process = None
            self._port = None
            self._active_profile = None
            if proc is None:
                return False
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
                return True
            except Exception as exc:
                logger.warning("Error menor al detener sidecar local: %s", redact_secrets(str(exc)))
                return False

    def ensure_running(
        self,
        *,
        requested_profile: LocalRamProfile = LocalRamProfile.AUTO,
        idle_shutdown_seconds: int = 180,
        startup_timeout_seconds: float = 25.0,
    ) -> tuple[str, str]:
        """Asegura que llama-server este activo en 127.0.0.1 y devuelve (base_url, model_id)."""
        with self._lock:
            ram_gb = self._ram_detector()
            effective = resolve_effective_ram_profile(requested_profile, ram_gb=ram_gb)
            spec = LOCAL_MODEL_CATALOG[effective]
            bin_path = self.binary_path()
            gguf_path = self._gguf_dir / spec.filename

            if not bin_path.exists() or not gguf_path.exists():
                raise DomainError(
                    "El motor de IA local aun no esta instalado. "
                    "Descargalo en 1 clic desde Configuracion > Inteligencia Artificial > IA Local."
                )

            if (
                self._is_process_alive_unlocked()
                and self._port is not None
                and self._active_profile == effective
            ):
                self.touch_activity(idle_shutdown_seconds)
                return f"http://127.0.0.1:{self._port}/v1", spec.model_id

            # Si cambio el perfil o estaba muerto, reiniciamos limpio
            self.stop()

            port = _find_free_loopback_port()
            threads = max(2, (os.cpu_count() or 4) // 2)
            cmd = [
                str(bin_path),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--model",
                str(gguf_path),
                "--ctx-size",
                "4096",
                "--parallel",
                "1",
                "--jinja",
                "--threads",
                str(threads),
            ]
            creationflags = 0
            if sys.platform == "win32":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

            logger.info("Iniciando sidecar local llama-server en 127.0.0.1:%d (%s)", port, spec.model_id)
            self._models_root.mkdir(parents=True, exist_ok=True)
            log_path = self._models_root / "llama-server.log"
            stderr_handle = None
            try:
                stderr_handle = log_path.open("wb")
                proc = self._process_launcher(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=stderr_handle,
                    creationflags=creationflags,
                )
            finally:
                if stderr_handle is not None:
                    stderr_handle.close()
            self._process = proc
            self._port = port
            self._active_profile = effective
            self._idle_timeout_seconds = max(30, int(idle_shutdown_seconds))

        # Esperar healthcheck fuera del lock
        health_url = f"http://127.0.0.1:{port}/health"
        deadline = time.monotonic() + startup_timeout_seconds
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                exit_code = proc.poll()
                err_tail = self._read_last_stderr_line(log_path)
                self.stop()
                detail = f" ({err_tail})" if err_tail else ""
                logger.error("llama-server fallo al iniciar (exit=%s)%s", exit_code, detail)
                raise DomainError(
                    f"El proceso local llama-server termino inesperadamente al iniciar{detail}."
                )
            if self._health_checker(health_url):
                self.touch_activity(idle_shutdown_seconds)
                return f"http://127.0.0.1:{port}/v1", spec.model_id
            time.sleep(0.25)

        self.stop()
        raise DomainError("Tiempo de espera agotado esperando la inicializacion del motor IA local.")

    @staticmethod
    def _read_last_stderr_line(log_path: Path) -> str:
        try:
            if not log_path.exists():
                return ""
            raw = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            non_empty = [ln.strip() for ln in raw if ln.strip()]
            return non_empty[-1][:240] if non_empty else ""
        except Exception:
            return ""

    @staticmethod
    def _default_health_check(url: str) -> bool:
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.get(url)
                return resp.status_code == 200
        except Exception:
            return False

    def download_resumable_file(
        self,
        url: str,
        destination: Path,
        *,
        expected_sha256: str | None = None,
        verify_gguf_magic: bool = False,
        progress_callback: Callable[[int, int], None] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> Path:
        """Descarga un archivo de forma resumible (.part + Range) y verifica integridad SHA-256."""
        if not url.strip().lower().startswith("https://"):
            raise DomainError(
                "La descarga de componentes de IA local solo se permite sobre HTTPS."
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        part_path = destination.with_suffix(destination.suffix + ".part")
        existing_size = part_path.stat().st_size if part_path.exists() else 0

        headers: dict[str, str] = {"User-Agent": "NEXORA/1.2"}
        if existing_size > 0:
            headers["Range"] = f"bytes={existing_size}-"

        client_kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(60.0, connect=15.0),
            "follow_redirects": True,
        }
        if transport is not None:
            client_kwargs["transport"] = transport

        with httpx.Client(**client_kwargs) as client, client.stream("GET", url, headers=headers) as resp:
            if resp.status_code == 416:
                if not part_path.exists() or existing_size == 0:
                    raise DomainError("Error HTTP 416 sin archivo parcial previo al descargar IA local.")
                # Archivo .part ya estaba completo
            elif resp.status_code in (200, 206):
                mode = "ab" if resp.status_code == 206 and existing_size > 0 else "wb"
                downloaded = existing_size if mode == "ab" else 0
                content_length = int(resp.headers.get("Content-Length") or 0)
                total = downloaded + content_length if content_length > 0 else 0
                with part_path.open(mode) as handle:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback is not None:
                            progress_callback(downloaded, total)
            else:
                raise DomainError(f"Error HTTP {resp.status_code} al descargar componente de IA local.")

        if expected_sha256:
            actual_hash = compute_file_sha256(part_path)
            if actual_hash.lower() != expected_sha256.lower():
                part_path.unlink(missing_ok=True)
                raise DomainError(
                    "La verificacion SHA-256 del archivo descargado fallo. Se elimino el archivo corrupto."
                )

        if verify_gguf_magic:
            with part_path.open("rb") as handle:
                magic = handle.read(4)
            if magic != b"GGUF":
                part_path.unlink(missing_ok=True)
                raise DomainError("El archivo descargado no tiene cabecera GGUF valida.")

        part_path.replace(destination)
        return destination

    def download_and_install(
        self,
        requested_profile: LocalRamProfile = LocalRamProfile.AUTO,
        *,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> LocalSidecarStatus:
        """Descarga llama-server.exe (CPU Windows x64 oficial) y el modelo GGUF correspondiente."""
        effective = resolve_effective_ram_profile(requested_profile, ram_gb=self._ram_detector())
        spec = LOCAL_MODEL_CATALOG[effective]
        self._bin_dir.mkdir(parents=True, exist_ok=True)
        self._gguf_dir.mkdir(parents=True, exist_ok=True)

        # 1. Binario oficial llama-server.exe si no existe
        bin_path = self.binary_path()
        if not bin_path.exists():
            if progress_callback:
                progress_callback("Buscando binario oficial llama.cpp...", 0, 100)
            asset_url = self._resolve_official_windows_llama_zip_url()
            zip_dest = self._bin_dir / "llama-cpp-win-cpu-x64.zip"
            self.download_resumable_file(
                asset_url,
                zip_dest,
                progress_callback=(
                    (lambda done, total: progress_callback("Descargando motor llama-server...", done, total))
                    if progress_callback
                    else None
                ),
            )
            self._extract_llama_server_zip(zip_dest)
            zip_dest.unlink(missing_ok=True)

        # 2. Modelo GGUF cuantizado
        gguf_dest = self._gguf_dir / spec.filename
        if not gguf_dest.exists():
            self.download_resumable_file(
                spec.download_url,
                gguf_dest,
                expected_sha256=spec.sha256,
                verify_gguf_magic=True,
                progress_callback=(
                    (lambda done, total: progress_callback(f"Descargando {spec.display_name}...", done, total))
                    if progress_callback
                    else None
                ),
            )
        return self.get_status(requested_profile)

    def _resolve_official_windows_llama_zip_url(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> str:
        """Busca el release publicado mas reciente de ggml-org/llama.cpp con binario Windows CPU x64."""
        client_kwargs: dict[str, Any] = {"timeout": 15.0, "follow_redirects": True}
        if transport is not None:
            client_kwargs["transport"] = transport
        try:
            with httpx.Client(**client_kwargs) as client:
                resp = client.get(
                    LLAMA_CPP_RELEASES_API,
                    headers={"Accept": "application/vnd.github+json", "User-Agent": "NEXORA/1.1"},
                )
            if resp.status_code >= 400:
                raise DomainError(f"GitHub API respondio HTTP {resp.status_code} buscando llama.cpp.")
            payload = resp.json()
            releases = payload if isinstance(payload, list) else [payload]

            preferred_patterns = (
                "win-cpu-x64",
                "win-avx2-x64",
                "win-avx-x64",
                "win-noavx-x64",
            )
            excluded_tokens = ("cudart", "cuda", "hip", "sycl", "vulkan", "opencl", "arm64")

            for release in releases:
                if not isinstance(release, dict) or release.get("draft"):
                    continue
                assets = release.get("assets") or []
                for pattern in preferred_patterns:
                    for asset in assets:
                        name = str(asset.get("name", "")).lower()
                        if (
                            name.endswith(".zip")
                            and pattern in name
                            and not any(bad in name for bad in excluded_tokens)
                        ):
                            url = str(asset.get("browser_download_url", "")).strip()
                            if url:
                                return url
        except DomainError:
            raise
        except Exception as exc:
            raise DomainError(
                f"No se pudo consultar el binario oficial llama.cpp: {redact_secrets(str(exc))}"
            ) from exc
        raise DomainError("No se encontro un paquete Windows CPU x64 en los releases recientes de llama.cpp.")

    def _extract_llama_server_zip(self, zip_path: Path) -> None:
        extracted_server = False
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                base = Path(member.filename).name
                if base.lower() == "llama-server.exe" or base.lower().endswith(".dll"):
                    target = self._bin_dir / base
                    with zf.open(member) as src, target.open("wb") as dst:
                        dst.write(src.read())
                    if base.lower() == "llama-server.exe":
                        extracted_server = True
        if not extracted_server:
            raise DomainError("El paquete descargado de llama.cpp no contenia llama-server.exe.")

    def delete_local_model(self, requested_profile: LocalRamProfile = LocalRamProfile.AUTO) -> bool:
        """Detiene el sidecar y elimina los archivos GGUF descargados liberando espacio en disco."""
        self.stop()
        removed = False
        effective = resolve_effective_ram_profile(requested_profile, ram_gb=self._ram_detector())
        target = self._gguf_dir / LOCAL_MODEL_CATALOG[effective].filename
        for candidate in (target, target.with_suffix(target.suffix + ".part")):
            if candidate.exists():
                candidate.unlink()
                removed = True
        return removed
