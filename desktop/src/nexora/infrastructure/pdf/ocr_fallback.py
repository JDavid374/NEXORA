"""Adaptador opcional de OCR de respaldo (pypdfium2 a 300 DPI + pytesseract si esta instalado)."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from nexora.application.ports.ocr_port import OcrExecutionError, OcrWordBox

logger = logging.getLogger(__name__)
_TESSERACT_ENV_LOCK = threading.Lock()


def _windows_no_window_subprocess_kwargs() -> dict[str, Any]:
    """Configura ejecucion silenciosa sin consola CMD visible para procesos auxiliares OCR en Windows."""
    if sys.platform != "win32":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
    startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        "startupinfo": startupinfo,
    }


@contextlib.contextmanager
def _silent_pytesseract_subprocess(pytesseract_mod: Any) -> Iterator[None]:
    """Inyecta CREATE_NO_WINDOW + SW_HIDE en `pytesseract.pytesseract.subprocess_args` en Windows."""
    if sys.platform != "win32":
        yield
        return
    inner = getattr(pytesseract_mod, "pytesseract", None)
    orig_fn = getattr(inner, "subprocess_args", None)
    if inner is None or not callable(orig_fn):
        yield
        return

    def _patched_subprocess_args(include_stdout: bool = True) -> dict[str, Any]:
        kwargs = dict(orig_fn(include_stdout=include_stdout))
        no_win = _windows_no_window_subprocess_kwargs()
        kwargs["creationflags"] = int(kwargs.get("creationflags", 0)) | int(
            no_win.get("creationflags", 0)
        )
        if kwargs.get("startupinfo") is None and "startupinfo" in no_win:
            kwargs["startupinfo"] = no_win["startupinfo"]
        return kwargs

    inner.subprocess_args = _patched_subprocess_args
    try:
        yield
    finally:
        inner.subprocess_args = orig_fn


@contextlib.contextmanager
def _tessdata_env(tessdata_dir: Path | None) -> Iterator[None]:
    """Configura TESSDATA_PREFIX de forma segura por hilo para rutas Windows con espacios."""
    with _TESSERACT_ENV_LOCK:
        if tessdata_dir is None:
            yield
            return
        previous = os.environ.get("TESSDATA_PREFIX")
        os.environ["TESSDATA_PREFIX"] = str(tessdata_dir)
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop("TESSDATA_PREFIX", None)
            else:
                os.environ["TESSDATA_PREFIX"] = previous


def _bundled_tesseract_candidates() -> tuple[Path, ...]:
    """Busca Tesseract OCR portable empaquetado junto a la aplicacion (Fase 8)."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "tesseract" / "tesseract.exe")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "tesseract" / "tesseract.exe")
    # En desarrollo, permitir ubicacion portable bajo desktop/packaging/tesseract/
    pkg_tesseract = Path(__file__).resolve().parents[4] / "packaging" / "tesseract" / "tesseract.exe"
    candidates.append(pkg_tesseract)
    return tuple(candidates)


def _default_windows_tesseract_candidates() -> tuple[Path, ...]:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    candidates: list[Path] = [
        *_bundled_tesseract_candidates(),
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Tesseract-OCR\tesseract.exe"),
    ]
    if local_app:
        candidates.append(Path(local_app) / "Programs" / "Tesseract-OCR" / "tesseract.exe")
        candidates.append(Path(local_app) / "Tesseract-OCR" / "tesseract.exe")
    return tuple(candidates)


def _default_tessdata_candidates(tesseract_exe: Path | None) -> tuple[Path, ...]:
    candidates: list[Path] = []
    if tesseract_exe is not None:
        # Priorizar tessdata contiguo al ejecutable cuando se usa el bundle portable
        candidates.append(tesseract_exe.parent / "tessdata")
    env_prefix = os.environ.get("TESSDATA_PREFIX", "").strip()
    if env_prefix:
        candidates.append(Path(env_prefix))
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        candidates.append(Path(local_app) / "Tesseract-OCR" / "tessdata")
        candidates.append(Path(local_app) / "Programs" / "Tesseract-OCR" / "tessdata")
    return tuple(candidates)


def _preprocess_for_ocr(pil_image: Any) -> Any:
    """Preprocesa la imagen rasterizada para preservar barras de color claro (p. ej. Academusoft)."""
    gray = pil_image.convert("L")
    hist = gray.histogram()
    total_px = sum(hist) or 1
    mean_lum = sum(idx * cnt for idx, cnt in enumerate(hist)) / total_px
    if mean_lum >= 115.0:
        # Fondos claros/amarillos Academusoft (lum ~208) -> blanco puro; texto negro (<145) -> negro
        return gray.point(lambda p: 255 if p > 155 else 0, mode="1")
    return gray


class PyTesseractOcrAdapter:
    """Implementa `OcrPort` con carga perezosa y autodeteccion segura de Tesseract en Windows."""

    def __init__(
        self,
        *,
        tesseract_cmd: str | Path | None = None,
        tessdata_dir: str | Path | None = None,
        preferred_languages: tuple[str, ...] = ("spa", "eng"),
    ) -> None:
        self._explicit_cmd = Path(tesseract_cmd) if tesseract_cmd is not None else None
        self._explicit_tessdata = Path(tessdata_dir) if tessdata_dir is not None else None
        self._preferred_languages = preferred_languages
        self._last_selected_language: str | None = None

    @property
    def last_selected_language(self) -> str | None:
        return self._last_selected_language

    def resolve_tesseract_executable(self) -> Path | None:
        """Localiza el ejecutable de Tesseract en override, variable de entorno, PATH o Windows."""
        candidates: list[Path] = []
        if self._explicit_cmd is not None:
            candidates.append(self._explicit_cmd)
        else:
            env_cmd = os.environ.get("TESSERACT_CMD", "").strip()
            if env_cmd:
                candidates.append(Path(env_cmd))
            which_cmd = shutil.which("tesseract")
            if which_cmd:
                candidates.append(Path(which_cmd))
            candidates.extend(_default_windows_tesseract_candidates())

        for cand in candidates:
            try:
                if cand.is_file() and os.access(cand, os.X_OK):
                    return cand
            except OSError:
                continue
        return None

    def resolve_tessdata_dir(self, tesseract_exe: Path | None = None) -> Path | None:
        """Determina el directorio tessdata priorizando override explicito y disponibilidad de idiomas."""
        if self._explicit_tessdata is not None:
            return self._explicit_tessdata if self._explicit_tessdata.is_dir() else None

        exe = tesseract_exe or self.resolve_tesseract_executable()
        best_dir: Path | None = None
        for cand in _default_tessdata_candidates(exe):
            if not cand.is_dir():
                continue
            trained = {p.stem for p in cand.glob("*.traineddata")}
            if not trained:
                continue
            if self._preferred_languages and self._preferred_languages[0] in trained:
                return cand
            if best_dir is None:
                best_dir = cand
        return best_dir

    def _configure_pytesseract(self) -> tuple[Any, Path, Path | None]:
        try:
            import pytesseract
        except ImportError as exc:
            raise OcrExecutionError(
                "El paquete opcional `pytesseract` no está instalado (`requirements-ocr.txt`).",
                code="OCR_UNAVAILABLE",
            ) from exc

        exe = self.resolve_tesseract_executable()
        if exe is None:
            raise OcrExecutionError(
                "No se encontró el ejecutable de Tesseract OCR en PATH ni en las rutas estándar de Windows.",
                code="OCR_UNAVAILABLE",
            )
        pytesseract.pytesseract.tesseract_cmd = str(exe)
        tessdata_dir = self.resolve_tessdata_dir(exe)
        return pytesseract, exe, tessdata_dir

    def is_available(self) -> bool:
        try:
            import pytesseract  # noqa: F401
        except ImportError:
            return False
        return self.resolve_tesseract_executable() is not None

    def get_available_languages(self) -> list[str]:
        """Retorna los idiomas disponibles en Tesseract sin abrir consola CMD en Windows."""
        _pytesseract, exe, tessdata_dir = self._configure_pytesseract()
        try:
            with _tessdata_env(tessdata_dir):
                proc = subprocess.run(
                    [str(exe), "--list-langs"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    check=False,
                    **_windows_no_window_subprocess_kwargs(),
                )
        except Exception as exc:
            raise OcrExecutionError(
                f"Error al consultar idiomas instalados en Tesseract: {exc}",
                code="OCR_EXECUTION_ERROR",
            ) from exc

        if proc.returncode not in (0, 1):
            raise OcrExecutionError(
                f"Error al consultar idiomas instalados en Tesseract (código {proc.returncode}).",
                code="OCR_EXECUTION_ERROR",
            )

        raw_out = (proc.stdout or b"").decode("utf-8", errors="replace")
        langs: list[str] = []
        for raw_line in raw_out.splitlines():
            line = raw_line.strip()
            if not line or line.lower().startswith("list of available languages"):
                continue
            if ":" in line or " " in line:
                continue
            langs.append(line)
        return sorted(set(langs))

    def select_language(self) -> str:
        """Selecciona el idioma preferido ('spa') con fallback controlado a 'eng' u otro idioma valido."""
        available = self.get_available_languages()
        usable = [lang for lang in available if lang.lower() != "osd"]
        if not usable:
            raise OcrExecutionError(
                "Tesseract está instalado pero no tiene archivos de idioma (*.traineddata) disponibles.",
                code="OCR_LANGUAGE_MISSING",
            )

        for idx, pref in enumerate(self._preferred_languages):
            if pref in usable:
                if idx > 0:
                    logger.warning(
                        "Idioma OCR preferido '%s' no disponible (instalados: %s); "
                        "usando fallback controlado '%s'.",
                        self._preferred_languages[0],
                        ", ".join(usable),
                        pref,
                    )
                self._last_selected_language = pref
                return pref

        fallback = usable[0]
        logger.warning(
            "Ninguno de los idiomas OCR preferidos (%s) está disponible (instalados: %s); "
            "usando fallback controlado '%s'.",
            ", ".join(self._preferred_languages),
            ", ".join(usable),
            fallback,
        )
        self._last_selected_language = fallback
        return fallback

    def extract_page_words(
        self,
        pdf_path: Path,
        page_index: int,
        *,
        dpi: int = 300,
    ) -> list[OcrWordBox]:
        if not self.is_available():
            logger.warning(
                "OCR de respaldo no disponible: instale `requirements-ocr.txt` y el binario Tesseract."
            )
            return []

        pytesseract, _exe, tessdata_dir = self._configure_pytesseract()
        lang = self.select_language()

        import pypdfium2 as pdfium

        scale = dpi / 72.0
        try:
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception as exc:
            raise OcrExecutionError(
                f"No se pudo abrir el PDF '{pdf_path.name}' para rasterizado OCR: {exc}",
                code="CORRUPT_PDF",
            ) from exc

        try:
            if page_index < 0 or page_index >= len(doc):
                raise OcrExecutionError(
                    f"Índice de página fuera de rango ({page_index}) en '{pdf_path.name}'.",
                    code="OCR_EXECUTION_ERROR",
                )
            page = doc[page_index]
            try:
                raw_image = page.render(scale=scale).to_pil()
            finally:
                page.close()
        except OcrExecutionError:
            raise
        except Exception as exc:
            raise OcrExecutionError(
                f"No se pudo rasterizar la página {page_index + 1} de '{pdf_path.name}': {exc}",
                code="OCR_EXECUTION_ERROR",
            ) from exc
        finally:
            doc.close()

        prepared_image = _preprocess_for_ocr(raw_image)
        try:
            with _tessdata_env(tessdata_dir), _silent_pytesseract_subprocess(pytesseract):
                data = pytesseract.image_to_data(
                    prepared_image,
                    lang=lang,
                    config="--psm 6",
                    output_type=pytesseract.Output.DICT,
                )
        except Exception as exc:
            raise OcrExecutionError(
                f"Error de Tesseract al procesar la página {page_index + 1} (lang='{lang}'): {exc}",
                code="OCR_EXECUTION_ERROR",
            ) from exc

        words: list[OcrWordBox] = []
        total = len(data.get("text", []))
        for idx in range(total):
            text = str(data["text"][idx]).strip()
            if not text:
                continue
            left = float(data["left"][idx]) / scale
            top = float(data["top"][idx]) / scale
            width = float(data["width"][idx]) / scale
            height = float(data["height"][idx]) / scale
            try:
                conf = float(data["conf"][idx])
            except (ValueError, TypeError):
                conf = 0.0
            words.append(
                OcrWordBox(
                    text=text,
                    x0=left,
                    top=top,
                    x1=left + width,
                    bottom=top + height,
                    confidence=conf,
                )
            )
        return words

    def extract_pdf_page_text(
        self,
        pdf_path: Path,
        page_index: int,
        *,
        dpi: int = 300,
    ) -> str:
        """Extrae texto plano de una pagina PDF rasterizada mediante Tesseract OCR offline."""
        if not self.is_available():
            logger.warning(
                "OCR no disponible para PDF '%s': instale `requirements-ocr.txt` y Tesseract.",
                pdf_path.name,
            )
            return ""

        pytesseract, _exe, tessdata_dir = self._configure_pytesseract()
        lang = self.select_language()

        import pypdfium2 as pdfium

        scale = dpi / 72.0
        try:
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception as exc:
            raise OcrExecutionError(
                f"No se pudo abrir el PDF '{pdf_path.name}' para extracción OCR: {exc}",
                code="CORRUPT_PDF",
            ) from exc

        try:
            if page_index < 0 or page_index >= len(doc):
                return ""
            page = doc[page_index]
            try:
                raw_image = page.render(scale=scale).to_pil()
            finally:
                page.close()
        except Exception as exc:
            raise OcrExecutionError(
                f"Error al rasterizar página {page_index + 1} de '{pdf_path.name}': {exc}",
                code="OCR_EXECUTION_ERROR",
            ) from exc
        finally:
            doc.close()

        prepared_image = _preprocess_for_ocr(raw_image)
        try:
            with _tessdata_env(tessdata_dir), _silent_pytesseract_subprocess(pytesseract):
                return str(
                    pytesseract.image_to_string(prepared_image, lang=lang, config="--psm 6")
                ).strip()
        except Exception as exc:
            raise OcrExecutionError(
                f"Error de Tesseract al extraer texto de '{pdf_path.name}' (pág. {page_index + 1}): {exc}",
                code="OCR_EXECUTION_ERROR",
            ) from exc

    def extract_image_text(self, image_path: Path) -> str:
        """Extrae texto plano desde una imagen local usando Tesseract OCR offline (A3-11)."""
        if not self.is_available():
            logger.warning(
                "OCR no disponible para imagen '%s': instale `requirements-ocr.txt` y Tesseract.",
                image_path.name,
            )
            return ""

        pytesseract, _exe, tessdata_dir = self._configure_pytesseract()
        lang = self.select_language()

        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(image_path) as img:
                prepared = _preprocess_for_ocr(img)
                with _tessdata_env(tessdata_dir), _silent_pytesseract_subprocess(pytesseract):
                    return str(
                        pytesseract.image_to_string(prepared, lang=lang, config="--psm 6")
                    ).strip()
        except (UnidentifiedImageError, OSError) as exc:
            raise OcrExecutionError(
                f"La imagen '{image_path.name}' no es reconocible o está corrupta: {exc}",
                code="UNREADABLE_IMAGE",
            ) from exc
        except Exception as exc:
            raise OcrExecutionError(
                f"Error de Tesseract al procesar la imagen '{image_path.name}': {exc}",
                code="OCR_EXECUTION_ERROR",
            ) from exc
