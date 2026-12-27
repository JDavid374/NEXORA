"""Puente centralizado Qt para EventBus que garantiza afinidad de hilo GUI en ViewModels."""

from __future__ import annotations

import logging
from collections import defaultdict
from threading import RLock

from PySide6.QtCore import QObject, Qt, Signal, Slot

from nexora.application.services.event_bus import DomainEvent, EventBus, EventHandler

logger = logging.getLogger(__name__)


class QtEventBusBridge(QObject):
    """Enruta eventos publicados en EventBus (incluso desde QThreadPool) al hilo principal Qt.

    - Si `EventBus.publish()` ocurre en el hilo principal Qt, `Qt.AutoConnection` entrega el
      evento de manera directa e inmediata.
    - Si ocurre desde un hilo secundario (`QThreadPool` / `threading.Thread`), Qt encola la
      entrega de forma asincrona y segura en el hilo GUI propietario de este puente.
    """

    _event_forwarded = Signal(object)

    def __init__(self, event_bus: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._event_bus = event_bus
        self._lock = RLock()
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._closed = False

        self._event_forwarded.connect(
            self._dispatch_on_ui_thread,
            Qt.ConnectionType.AutoConnection,
        )
        self._event_bus.subscribe("*", self._on_bus_event)

    def publish(self, event: DomainEvent) -> None:
        self._event_bus.publish(event)

    def subscribe(self, event_name: str, handler: EventHandler) -> None:
        with self._lock:
            handlers = self._subscribers[event_name]
            if handler not in handlers:
                handlers.append(handler)

    def unsubscribe(self, event_name: str, handler: EventHandler) -> None:
        with self._lock:
            handlers = self._subscribers.get(event_name)
            if handlers and handler in handlers:
                handlers.remove(handler)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._subscribers.clear()
        self._event_bus.unsubscribe("*", self._on_bus_event)

    def _on_bus_event(self, event: DomainEvent) -> None:
        with self._lock:
            if self._closed:
                return
            has_listeners = bool(self._subscribers.get(event.name) or self._subscribers.get("*"))
        if has_listeners:
            self._event_forwarded.emit(event)

    @Slot(object)
    def _dispatch_on_ui_thread(self, event_obj: object) -> None:
        if not isinstance(event_obj, DomainEvent):
            return
        with self._lock:
            if self._closed:
                return
            handlers = list(self._subscribers.get(event_obj.name, ()))
            wildcard = list(self._subscribers.get("*", ()))

        for handler in (*handlers, *wildcard):
            try:
                handler(event_obj)
            except Exception:
                logger.exception(
                    "Error al ejecutar suscriptor Qt para el evento '%s'",
                    event_obj.name,
                )
