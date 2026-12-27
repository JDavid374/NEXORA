"""Helpers y fixtures centralizados de ciclo de vida Qt/QML para la suite de NEXORA."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest
from PySide6.QtQml import QQmlApplicationEngine

from nexora.bootstrap import teardown_qml_engine

if TYPE_CHECKING:
    from nexora.bootstrap import AppContainer


def teardown_qml_session(
    engine: QQmlApplicationEngine | None,
    container: AppContainer | None = None,
) -> None:
    """Destruye primero el motor QML en C++ y solo despues apaga el AppContainer.

    Garantiza que las ventanas raiz y bindings QML se liberen completamente antes de
    apagar o recolectar los ViewModels registrados en `rootContext()`.
    """
    try:
        teardown_qml_engine(engine)
    finally:
        if container is not None:
            container.shutdown()


@pytest.fixture
def qml_teardown() -> Callable[[QQmlApplicationEngine | None, AppContainer | None], None]:
    """Provee el helper centralizado de teardown ordenado QML -> AppContainer."""
    return teardown_qml_session
