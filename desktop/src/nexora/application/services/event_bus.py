"""Bus interno de eventos de dominio desacoplado entre modulos."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DomainEvent:
    """Evento interno emitido por casos de uso para coordinacion entre modulos."""

    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))


EventHandler = Callable[[DomainEvent], None]


class EventBus:
    """Publicador/suscriptor sincrono y thread-safe para eventos de dominio."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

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

    def publish(self, event: DomainEvent) -> None:
        with self._lock:
            handlers = list(self._subscribers.get(event.name, ()))
            wildcard_handlers = list(self._subscribers.get("*", ()))

        for handler in (*handlers, *wildcard_handlers):
            try:
                handler(event)
            except Exception:
                logger.exception(
                    "Error al ejecutar suscriptor para el evento '%s'",
                    event.name,
                )
