"""Puerto Unit of Work para coordinar transacciones atomicas."""

from __future__ import annotations

from contextlib import AbstractContextManager
from types import TracebackType
from typing import Protocol, Self

from nexora.application.ports.repositories import (
    AcademicRepositoryPort,
    AssisGoRepositoryPort,
    CalendarRepositoryPort,
    IntelligenceRepositoryPort,
    ScheduleRepositoryPort,
    SyncRepositoryPort,
    TasksRepositoryPort,
)


class UnitOfWorkPort(Protocol):
    """Contrato base de transaccion sobre persistencia con acceso a puertos de repositorio."""

    @property
    def academic_repo(self) -> AcademicRepositoryPort: ...

    @property
    def schedule_repo(self) -> ScheduleRepositoryPort: ...

    @property
    def calendar_repo(self) -> CalendarRepositoryPort: ...

    @property
    def tasks_repo(self) -> TasksRepositoryPort: ...

    @property
    def intelligence_repo(self) -> IntelligenceRepositoryPort: ...

    @property
    def sync_repo(self) -> SyncRepositoryPort: ...

    @property
    def assisgo_repo(self) -> AssisGoRepositoryPort: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def shared_scope(self) -> AbstractContextManager[None]: ...
