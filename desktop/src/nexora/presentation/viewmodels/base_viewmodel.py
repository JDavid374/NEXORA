"""BaseViewModel y WorkerPool con ciclo de vida controlado y cierre seguro."""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal

logger = logging.getLogger(__name__)


class WorkerSignals(QObject):
    """Senales seguras entre hilos para tareas ejecutadas en QThreadPool."""

    finished = Signal(object)
    error = Signal(str)
    progress = Signal(int, str)


class FunctionWorker(QRunnable):
    """Ejecuta una funcion Python en segundo plano con rastreo garantizado de finalizacion."""

    def __init__(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_done_internal: Callable[[FunctionWorker], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._on_done_internal = on_done_internal
        self.signals = WorkerSignals()

    def run(self) -> None:
        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception as exc:
            logger.exception("Error en tarea asincrona de WorkerPool")
            self.signals.error.emit(str(exc))
        else:
            self.signals.finished.emit(result)
        finally:
            if self._on_done_internal is not None:
                self._on_done_internal(self)


class WorkerPool:
    """Gestor de trabajadores asincronos con seguimiento activo, cancelacion cooperativa y cierre seguro."""

    def __init__(self, thread_pool: QThreadPool | None = None) -> None:
        self._pool = thread_pool or QThreadPool.globalInstance()
        self._lock = threading.Lock()
        self._all_idle = threading.Condition(self._lock)
        self._active_workers: set[FunctionWorker] = set()
        self._shutting_down = False
        self._cancel_event = threading.Event()

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active_workers)

    @property
    def is_shutting_down(self) -> bool:
        with self._lock:
            return self._shutting_down

    @property
    def cancel_event(self) -> threading.Event:
        """Evento cooperativo que tareas largas pueden consultar durante el cierre."""
        return self._cancel_event

    def submit(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> FunctionWorker:
        with self._lock:
            if self._shutting_down:
                raise RuntimeError(
                    "WorkerPool esta en proceso de cierre y no acepta nuevas tareas."
                )
            worker = FunctionWorker(
                fn,
                *args,
                on_done_internal=self._on_worker_completed,
                **kwargs,
            )

            def _cleanup_signals() -> None:
                with contextlib.suppress(RuntimeError, TypeError):
                    worker.signals.finished.disconnect()
                with contextlib.suppress(RuntimeError, TypeError):
                    worker.signals.error.disconnect()
                worker.signals.deleteLater()

            def _handle_finished(result: Any) -> None:
                try:
                    if on_success is not None:
                        on_success(result)
                finally:
                    _cleanup_signals()

            def _handle_error(err: str) -> None:
                try:
                    if on_error is not None:
                        on_error(err)
                finally:
                    _cleanup_signals()

            worker.signals.finished.connect(_handle_finished)
            worker.signals.error.connect(_handle_error)
            self._active_workers.add(worker)

        self._pool.start(worker)
        return worker

    def _on_worker_completed(self, worker: FunctionWorker) -> None:
        with self._all_idle:
            self._active_workers.discard(worker)
            if not self._active_workers:
                self._all_idle.notify_all()

    def wait_for_done(self, msecs: int = 3000) -> bool:
        """Espera a que finalicen todos los trabajadores registrados en este pool."""
        deadline = time.monotonic() + max(0, msecs) / 1000.0
        with self._all_idle:
            while self._active_workers:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._all_idle.wait(timeout=remaining)
            return True

    def shutdown(self, timeout_ms: int = 5000, grace_ms: int = 3000) -> bool:
        """Detiene admision de nuevas tareas y espera cierre ordenado con periodo de gracia.

        Retorna `True` solo cuando todos los trabajadores activos finalizaron limpiamente.
        """
        with self._lock:
            self._shutting_down = True
            self._cancel_event.set()

        # Permite que las tareas ya iniciadas terminen sin perder trabajo
        if self.wait_for_done(timeout_ms):
            return True

        remaining = self.active_count
        logger.warning(
            "WorkerPool aun tiene %d trabajador(es) activo(s) tras %d ms; "
            "otorgando periodo de gracia adicional de %d ms.",
            remaining,
            timeout_ms,
            grace_ms,
        )
        if grace_ms > 0 and self.wait_for_done(grace_ms):
            logger.info("Trabajadores pendientes finalizaron dentro del periodo de gracia.")
            return True

        logger.error(
            "WorkerPool excedio el tiempo maximo de cierre (%d ms) con %d trabajador(es) activo(s).",
            timeout_ms + grace_ms,
            self.active_count,
        )
        return False


class BaseViewModel(QObject):
    """Clase base para ViewModels MVVM con estados comunes `busy` y `errorMessage`."""

    busyChanged = Signal()
    errorMessageChanged = Signal()

    def __init__(
        self,
        worker_pool: WorkerPool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._worker_pool = worker_pool or WorkerPool()
        self._busy = False
        self._error_message = ""

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    def _set_busy(self, value: bool) -> None:
        if self._busy != value:
            self._busy = value
            self.busyChanged.emit()

    @Property(str, notify=errorMessageChanged)
    def errorMessage(self) -> str:
        return self._error_message

    def _set_error(self, message: str) -> None:
        if self._error_message != message:
            self._error_message = message
            self.errorMessageChanged.emit()
