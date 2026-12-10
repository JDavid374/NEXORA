"""Puerto de notificaciones dentro de la aplicacion."""

from __future__ import annotations

from typing import Protocol

from nexora.domain.enums.domain_enums import NotificationLevel


class NotificationPort(Protocol):
    """Despacha avisos visuales no bloqueantes (toast en app)."""

    def notify(
        self,
        title: str,
        message: str = "",
        level: NotificationLevel = NotificationLevel.INFO,
    ) -> None: ...
