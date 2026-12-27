"""Notificador en aplicacion conectado al sistema de tarjetas flotantes (Toast)."""

from __future__ import annotations

from collections.abc import Callable

from nexora.domain.enums.domain_enums import NotificationLevel

ToastCallback = Callable[[str, str, NotificationLevel], None]


class InAppNotifier:
    """Implementa `NotificationPort` enviando toasts al shell visual (sin segundo plano)."""

    def __init__(self) -> None:
        self._listeners: list[ToastCallback] = []

    def register_listener(self, callback: ToastCallback) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def notify(
        self,
        title: str,
        message: str = "",
        level: NotificationLevel = NotificationLevel.INFO,
    ) -> None:
        for listener in list(self._listeners):
            listener(title, message, level)
