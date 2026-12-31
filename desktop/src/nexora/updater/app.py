"""Lanzador grafico compartido para Instalador (`NEXORA-Setup.exe`), Updater (`NEXORA-Updater.exe`) y Desinstalador."""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Property, QCoreApplication, QEvent, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QFontDatabase, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtWidgets import QApplication

from nexora import __app_name__
from nexora.infrastructure.configuration.paths import resolve_app_paths
from nexora.infrastructure.updates.github_updater import verify_file_sha256
from nexora.updater.theme_detect import detect_effective_theme_is_dark
from nexora.updater.uninstall_inspector import (
    inspect_uninstall_inventory,
    remove_selected_uninstall_items,
)

logger = logging.getLogger("nexora.updater")

PAYLOAD_EXE_NAME = "NEXORA-Payload.exe"


def _load_updater_fonts(fonts_dir: Path) -> None:
    """Registra fuentes TTF embebidas directamente via Qt sin importar `nexora.bootstrap` ni SQLAlchemy."""
    if not fonts_dir.is_dir():
        return
    for font_file in sorted(fonts_dir.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(font_file))


def _resolve_bundled_payload() -> Path | None:
    """Localiza `NEXORA-Payload.exe` empaquetado junto al instalador bootstrapper o en desarrollo."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "payload" / PAYLOAD_EXE_NAME)
        candidates.append(Path(meipass) / PAYLOAD_EXE_NAME)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "payload" / PAYLOAD_EXE_NAME)
        candidates.append(exe_dir / PAYLOAD_EXE_NAME)
    dev_packaging = Path(__file__).resolve().parents[3] / "packaging"
    candidates.append(dev_packaging / "dist_payload" / PAYLOAD_EXE_NAME)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _default_user_install_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "Programs" / "NEXORA"
    return Path.home() / "AppData" / "Local" / "Programs" / "NEXORA"


class InstallerBridge(QObject):
    """Puente Python <-> QML para la UI compartida de Instalador / Updater / Desinstalador."""

    stateChanged = Signal()
    finished = Signal(bool, str)
    _workerState = Signal(int, str, bool, bool, str, str)

    def __init__(
        self,
        *,
        mode: str,
        target_version: str,
        installer_path: Path | None,
        expected_sha256: str,
        is_dark: bool,
        install_dir: Path | None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mode = mode
        self._target_version = target_version
        self._installer_path = installer_path or (
            _resolve_bundled_payload() if mode in ("install", "update") else None
        )
        self._expected_sha256 = expected_sha256
        self._is_dark = is_dark
        self._install_dir = install_dir or (
            _default_user_install_dir() if mode == "install" else None
        )

        self._paths = resolve_app_paths()
        self._inventory = inspect_uninstall_inventory(self._paths)
        self._progress = 0
        self._status = self._initial_status()
        self._stage_key = "preparing" if mode == "update" else "idle"
        self._busy = False
        self._done = False
        self._error = ""
        self._pending_cleanup_dir: Path | None = None
        self._cleanup_launched = False
        self._relaunch_lock = threading.Lock()
        self._nexora_launched = False
        self._close_finalized = False
        self._managed_by_main = False

        # Seleccion de activos visuales por tema (light/ vs dark/)
        self._assets_dir = self._resolve_assets_dir()
        self._workerState.connect(self._apply_worker_state)

    def _resolve_assets_dir(self) -> Path:
        theme_folder = "dark" if self._is_dark else "light"
        if getattr(sys, "frozen", False):
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                cand_mei = Path(meipass) / "ui_assets" / theme_folder
                if cand_mei.is_dir():
                    return cand_mei
            cand = Path(sys.executable).resolve().parent / "ui_assets" / theme_folder
            if cand.is_dir():
                return cand
        return Path(__file__).resolve().parents[3] / "packaging" / "ui_assets" / theme_folder

    def _initial_status(self) -> str:
        if self._mode == "uninstall":
            return "Elige qué elementos adicionales deseas eliminar junto con la aplicación."
        if self._mode == "update":
            return f"Preparando actualización a la versión {self._target_version or 'más reciente'}..."
        return "Elige los accesos directos que deseas crear y pulsa Instalar para comenzar."

    @Slot(int, str, bool, bool, str, str)
    def _apply_worker_state(
        self,
        pct: int,
        status: str,
        busy: bool,
        done: bool,
        error: str,
        stage_key: str,
    ) -> None:
        self._progress = max(0, min(100, int(pct)))
        self._status = status
        self._busy = bool(busy)
        self._done = bool(done)
        self._error = error
        if stage_key:
            self._stage_key = stage_key
        elif error:
            self._stage_key = "error"
        elif done:
            self._stage_key = "done"
        self.stateChanged.emit()
        if done:
            self.finished.emit(True, "")
        elif error:
            self.finished.emit(False, error)

    @Property(str, constant=True)
    def mode(self) -> str:
        return self._mode

    @Property(bool, constant=True)
    def isDark(self) -> bool:
        return self._is_dark

    @Property(str, constant=True)
    def logoUrl(self) -> str:
        logo = self._paths.branding_dir / "Logotipo NEXORA.png"
        return QUrl.fromLocalFile(str(logo)).toString() if logo.exists() else ""

    @Property(int, notify=stateChanged)
    def progress(self) -> int:
        return self._progress

    @Property(str, notify=stateChanged)
    def statusText(self) -> str:
        return self._status

    @Property(bool, notify=stateChanged)
    def busy(self) -> bool:
        return self._busy

    @Property(bool, notify=stateChanged)
    def done(self) -> bool:
        return self._done

    @Property(str, notify=stateChanged)
    def errorText(self) -> str:
        return self._error

    @Property(str, notify=stateChanged)
    def stageKey(self) -> str:
        return self._stage_key

    @Property(bool, constant=True)
    def hasAiModels(self) -> bool:
        return self._inventory.ai_models_exists and self._inventory.ai_models_files > 0

    @Property(str, constant=True)
    def aiModelsSizeLabel(self) -> str:
        return self._inventory.total_ai_label

    @Property(bool, constant=True)
    def hasUserData(self) -> bool:
        return self._inventory.db_exists or self._inventory.attachments_files > 0

    @Property(str, constant=True)
    def userDataSizeLabel(self) -> str:
        return self._inventory.total_user_data_label

    @Property(bool, constant=True)
    def hasConfig(self) -> bool:
        return self._inventory.config_exists

    @Property(list, constant=True)
    def slides(self) -> list[dict[str, str]]:
        definitions = [
            (
                "horario.png",
                "Tu horario sin cruces",
                "Importa la oferta académica y genera combinaciones óptimas listas para matricular.",
            ),
            (
                "calendario.png",
                "Todo tu calendario en un lugar",
                "Organiza clases, eventos personales y calendarios externos con avisos a tiempo.",
            ),
            (
                "tasks.png",
                "Planes paso a paso",
                "Divide cada entrega en jornadas claras para avanzar sin estrés ni trasnochos.",
            ),
            (
                "intelligence.png",
                "Recomendaciones inteligentes",
                "Analiza tu carga semanal, simula cambios y conversa con tu asistente AssisGo.",
            ),
        ]
        result: list[dict[str, str]] = []
        for img_name, title, desc in definitions:
            img_path = self._assets_dir / img_name
            result.append(
                {
                    "imageUrl": QUrl.fromLocalFile(str(img_path)).toString() if img_path.is_file() else "",
                    "title": title,
                    "description": desc,
                }
            )
        return result

    def _emit_progress(
        self,
        pct: int,
        status: str,
        *,
        busy: bool = True,
        done: bool = False,
        error: str = "",
        stage_key: str = "",
    ) -> None:
        self._workerState.emit(pct, status, busy, done, error, stage_key)

    def _is_nexora_running(self) -> bool:
        if sys.platform != "win32":
            return False
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq NEXORA.exe", "/NH"],
            capture_output=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return b"NEXORA.exe" in (res.stdout or b"")

    def _close_running_nexora(self, timeout_s: float = 6.0) -> None:
        """Cierra limpiamente `NEXORA.exe` sin disparar el dialogo de confirmacion de salida."""
        if sys.platform != "win32" or not self._is_nexora_running():
            return
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        sentinel = self._paths.data_dir / ".external_shutdown"
        try:
            self._paths.data_dir.mkdir(parents=True, exist_ok=True)
            sentinel.write_text(self._mode, encoding="utf-8")
        except OSError:
            pass
        try:
            # 1) Cierre limpio via WM_CLOSE (NEXORA detecta .external_shutdown y sale sin exitDialog)
            subprocess.run(
                ["taskkill", "/IM", "NEXORA.exe"],
                capture_output=True,
                check=False,
                creationflags=flags,
            )
            grace_deadline = time.monotonic() + min(3.0, timeout_s)
            while time.monotonic() < grace_deadline:
                if not self._is_nexora_running():
                    return
                time.sleep(0.25)

            # 2) Si permanece abierto (p. ej. minimizado en bandeja), cierre definitivo del proceso
            if self._is_nexora_running():
                subprocess.run(
                    ["taskkill", "/F", "/IM", "NEXORA.exe"],
                    capture_output=True,
                    check=False,
                    creationflags=flags,
                )
                hard_deadline = time.monotonic() + max(2.0, timeout_s - 3.0)
                while time.monotonic() < hard_deadline:
                    if not self._is_nexora_running():
                        return
                    time.sleep(0.25)
        finally:
            with contextlib.suppress(OSError):
                sentinel.unlink(missing_ok=True)

    def _launch_nexora_exe(self) -> None:
        target_dir = self._install_dir or _default_user_install_dir()
        exe = target_dir / "NEXORA.exe"
        if exe.is_file():
            subprocess.Popen([str(exe)], cwd=str(target_dir))

    def should_relaunch_on_close(self) -> bool:
        """Indica si debe iniciarse NEXORA al cerrar (solo tras actualizacion completada sin error)."""
        return self._mode == "update" and self._done and not self._error

    def launch_nexora_once(self) -> bool:
        """Garantiza que NEXORA.exe se inicie como maximo una sola vez (idempotente y thread-safe)."""
        with self._relaunch_lock:
            if self._nexora_launched:
                return False
            self._nexora_launched = True
        self._launch_nexora_exe()
        return True

    def finalize_close_and_relaunch(self) -> None:
        """Finaliza la limpieza pendiente y, si aplica, reinicia NEXORA exactamente una vez."""
        with self._relaunch_lock:
            if self._close_finalized:
                return
            self._close_finalized = True
        self.launch_pending_dir_cleanup()
        if self.should_relaunch_on_close():
            self.launch_nexora_once()

    def _run_payload_with_progress(
        self,
        cmd: list[str],
        *,
        start_pct: int,
        end_pct: int,
        label: str,
    ) -> int:
        proc = subprocess.Popen(
            cmd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        cur_pct = start_pct
        self._emit_progress(cur_pct, label)
        while proc.poll() is None:
            time.sleep(0.45)
            if cur_pct < end_pct:
                cur_pct = min(end_pct, cur_pct + 2)
                self._emit_progress(cur_pct, label)
        return int(proc.returncode or 0)

    def _execute_install_or_update(
        self,
        *,
        create_desktop_icon: bool = True,
        create_startmenu_icon: bool = True,
        enable_autostart: bool = False,
        auto_launch: bool = False,
    ) -> None:
        try:
            if self._installer_path is None or not self._installer_path.is_file():
                raise FileNotFoundError("No se encontró el paquete de instalación de NEXORA.")

            if self._expected_sha256:
                self._emit_progress(
                    15,
                    "Verificando integridad de seguridad (SHA-256)...",
                    stage_key="verifying",
                )
                verify_file_sha256(self._installer_path, self._expected_sha256)

            if self._is_nexora_running():
                self._emit_progress(25, "Cerrando NEXORA de forma segura...", stage_key="closing")
                self._close_running_nexora()

            cmd = [str(self._installer_path), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"]
            if self._install_dir is not None:
                cmd.append(f"/DIR={self._install_dir}")
            if self._mode == "install":
                tasks = [
                    "desktopicon" if create_desktop_icon else "!desktopicon",
                    "startmenuicon" if create_startmenu_icon else "!startmenuicon",
                    "autostart" if enable_autostart else "!autostart",
                ]
                cmd.append(f"/TASKS={','.join(tasks)}")

            label = (
                "Aplicando actualización de NEXORA..."
                if self._mode == "update"
                else "Instalando NEXORA y sus componentes..."
            )
            self._emit_progress(35, label, stage_key="installing")
            rc = self._run_payload_with_progress(cmd, start_pct=35, end_pct=90, label=label)
            if rc != 0:
                raise RuntimeError(f"El instalador finalizó con código {rc}.")

            self._emit_progress(
                95,
                "Finalizando configuración y conservando tus datos...",
                stage_key="finalizing",
            )

            done_msg = (
                "¡Actualización completada! Pulsa Cerrar para reiniciar NEXORA."
                if self._mode == "update"
                else "¡NEXORA se ha instalado correctamente!"
            )
            self._emit_progress(100, done_msg, busy=False, done=True, stage_key="done")
        except Exception as exc:
            logger.exception("Error en NEXORA-Updater (%s)", self._mode)
            self._emit_progress(
                0,
                "No se pudo completar el proceso.",
                busy=False,
                done=False,
                error=str(exc),
                stage_key="error",
            )

    @Slot(bool, bool, bool)
    def runInstall(
        self,
        create_desktop_icon: bool,
        create_startmenu_icon: bool,
        enable_autostart: bool = False,
    ) -> None:
        if self._busy or self._done or self._mode != "install":
            return
        self._busy = True
        self._error = ""
        self._progress = 5
        self._status = "Preparando la instalación de NEXORA..."
        self.stateChanged.emit()
        threading.Thread(
            target=self._execute_install_or_update,
            kwargs={
                "create_desktop_icon": bool(create_desktop_icon),
                "create_startmenu_icon": bool(create_startmenu_icon),
                "enable_autostart": bool(enable_autostart),
                "auto_launch": False,
            },
            daemon=True,
        ).start()

    @Slot()
    def startInstallOrUpdate(self) -> None:
        if self._busy or self._done or self._mode == "uninstall":
            return
        self._busy = True
        self._error = ""
        self._progress = 5
        self.stateChanged.emit()
        threading.Thread(
            target=self._execute_install_or_update,
            kwargs={
                "create_desktop_icon": True,
                "create_startmenu_icon": True,
                "auto_launch": (self._mode == "update"),
            },
            daemon=True,
        ).start()

    @Slot()
    def launchInstalledApp(self) -> None:
        self.launch_nexora_once()
        self.closeApp()

    def _execute_uninstall(
        self,
        remove_ai_models: bool,
        remove_user_data: bool,
        remove_config: bool,
    ) -> None:
        try:
            if self._is_nexora_running():
                self._emit_progress(20, "Cerrando NEXORA...")
                self._close_running_nexora(timeout_s=6.0)

            self._emit_progress(50, "Eliminando componentes seleccionados...")
            remove_selected_uninstall_items(
                self._inventory,
                remove_ai_models=remove_ai_models,
                remove_user_data=remove_user_data,
                remove_config=remove_config,
                remove_logs=True,
            )

            # Ejecutar el desinstalador nativo de Inno Setup (unins000.exe) y verificar resultado real.
            # Si se espera una instalacion (`install_dir` explicito o binario empaquetado), la ausencia
            # de `unins000.exe` es un error fatal y JAMAS debe reportarse como desinstalacion exitosa.
            target_install_dir = self._install_dir or (
                Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None
            )
            if target_install_dir is not None:
                inno_unins = target_install_dir / "unins000.exe"
                if not inno_unins.is_file():
                    raise FileNotFoundError(
                        f"No se encontró el desinstalador nativo ({inno_unins}). "
                        "No se pudo completar la desinstalación del programa."
                    )
                self._emit_progress(70, "Desinstalando archivos y accesos directos de NEXORA...")
                rc = self._run_payload_with_progress(
                    [str(inno_unins), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                    start_pct=70,
                    end_pct=95,
                    label="Desinstalando archivos y accesos directos de NEXORA...",
                )
                if rc != 0:
                    raise RuntimeError(
                        f"El desinstalador del sistema finalizó con código {rc}."
                    )
                # Verificacion posterior: NEXORA.exe no debe permanecer tras unins000.exe
                remaining_exe = target_install_dir / "NEXORA.exe"
                if remaining_exe.exists():
                    raise RuntimeError(
                        f"La desinstalación no pudo eliminar {remaining_exe}. "
                        "Cierra cualquier instancia en uso e inténtalo nuevamente."
                    )
                # Programar limpieza final de la carpeta (para borrar NEXORA-Updater.exe y DLLs en uso al cerrar)
                self._pending_cleanup_dir = target_install_dir

            self._emit_progress(100, "NEXORA se ha desinstalado correctamente.", busy=False, done=True)
        except Exception as exc:
            logger.exception("Error durante la desinstalación")
            self._emit_progress(
                0,
                "No se pudo completar la desinstalación.",
                busy=False,
                done=False,
                error=str(exc),
            )

    def launch_pending_dir_cleanup(self) -> None:
        """Lanza un script .cmd temporal auto-eliminable en %TEMP% para limpiar remanentes de `{app}` al salir."""
        if self._cleanup_launched or self._pending_cleanup_dir is None:
            return
        target_dir = self._pending_cleanup_dir
        self._cleanup_launched = True
        if sys.platform != "win32" or not target_dir.exists():
            return
        try:
            tmp_dir = Path(tempfile.gettempdir())
            bat_path = tmp_dir / f"nexora_cleanup_{os.getpid()}.cmd"
            bat_content = (
                "@echo off\r\n"
                "for /L %%i in (1,1,5) do (\r\n"
                f'  if exist "{target_dir}" (\r\n'
                "    ping 127.0.0.1 -n 2 >nul\r\n"
                f'    rmdir /S /Q "{target_dir}" >nul 2>&1\r\n'
                "  )\r\n"
                ")\r\n"
                'del "%~f0" >nul 2>&1\r\n'
            )
            bat_path.write_text(bat_content, encoding="utf-8")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
            startupinfo.wShowWindow = 0  # SW_HIDE
            subprocess.Popen(
                ["cmd.exe", "/C", str(bat_path)],
                cwd=str(tmp_dir),
                creationflags=flags,
                startupinfo=startupinfo,
                close_fds=True,
            )
        except OSError:
            logger.exception("No se pudo programar limpieza final de %s", target_dir)

    @Slot(bool, bool, bool)
    def runUninstall(self, remove_ai_models: bool, remove_user_data: bool, remove_config: bool) -> None:
        if self._busy or self._done:
            return
        self._busy = True
        self._error = ""
        self._progress = 5
        self._status = "Iniciando desinstalación..."
        self.stateChanged.emit()
        threading.Thread(
            target=self._execute_uninstall,
            args=(bool(remove_ai_models), bool(remove_user_data), bool(remove_config)),
            daemon=True,
        ).start()

    @Slot()
    def closeApp(self) -> None:
        """Cierre controlado invocado por el boton Cerrar/Cancelar (compartido con el boton X)."""
        app = QCoreApplication.instance()
        if app is not None:
            app.quit()
        if not self._managed_by_main:
            self.finalize_close_and_relaunch()

    @Slot()
    def onWindowClosing(self) -> None:
        """Cierre controlado invocado al pulsar el boton X de Windows (misma ruta que Cerrar)."""
        app = QCoreApplication.instance()
        if app is not None:
            app.quit()
        if not self._managed_by_main:
            self.finalize_close_and_relaunch()


def _maybe_forward_silent_inno_args(raw_argv: Sequence[str]) -> int | None:
    """Si `NEXORA-Setup.exe` se invoca con `/VERYSILENT` o `/SILENT` (p. ej. desde el auto-updater),
    delega directamente al payload silencioso embebido sin abrir una segunda ventana QML.
    """
    upper_args = {a.upper() for a in raw_argv}
    if "/VERYSILENT" not in upper_args and "/SILENT" not in upper_args:
        return None
    payload = _resolve_bundled_payload()
    if payload is None:
        return 1
    proc = subprocess.run(
        [str(payload), *raw_argv],
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return int(proc.returncode)


def parse_updater_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="NEXORA-Updater")
    parser.add_argument("--mode", choices=("install", "update", "uninstall"), default="install")
    parser.add_argument("--installer", type=Path, default=None)
    parser.add_argument("--expected-sha256", type=str, default="")
    parser.add_argument("--version", dest="target_version", type=str, default="")
    parser.add_argument("--install-dir", type=Path, default=None)
    args, _unknown = parser.parse_known_args(list(argv) if argv is not None else None)
    return args


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    silent_rc = _maybe_forward_silent_inno_args(raw_argv)
    if silent_rc is not None:
        return silent_rc

    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    args = parse_updater_args(raw_argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(__app_name__)

    paths = resolve_app_paths()
    ico = paths.branding_dir / "nexora.ico"
    if ico.is_file():
        app.setWindowIcon(QIcon(str(ico)))
    _load_updater_fonts(paths.fonts_dir)

    is_dark = detect_effective_theme_is_dark(paths.config_file)
    default_install_dir = args.install_dir or (
        Path(sys.executable).resolve().parent
        if (getattr(sys, "frozen", False) and args.mode != "install")
        else None
    )

    bridge = InstallerBridge(
        mode=args.mode,
        target_version=args.target_version,
        installer_path=args.installer,
        expected_sha256=args.expected_sha256,
        is_dark=is_dark,
        install_dir=default_install_dir,
    )
    bridge._managed_by_main = True

    engine = QQmlApplicationEngine()
    engine.addImportPath(str(paths.qml_dir))
    engine.rootContext().setContextProperty("installerBridge", bridge)
    qml_path = paths.qml_dir / "components" / "NexoraInstallerWindow.qml"
    engine.load(str(qml_path))
    if not engine.rootObjects():
        return 1

    root = engine.rootObjects()[0]
    if isinstance(root, QWindow) and ico.is_file():
        root.setIcon(QIcon(str(ico)))

    # En modo actualizacion arranca automaticamente; en instalacion y desinstalacion espera confirmacion
    if args.mode == "update":
        QTimer.singleShot(250, bridge.startInstallOrUpdate)

    try:
        rc = int(app.exec())
    finally:
        engine.clearComponentCache()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        bridge.finalize_close_and_relaunch()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
