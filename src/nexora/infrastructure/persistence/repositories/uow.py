"""Implementacion SQLAlchemy del patron Unit of Work."""

from __future__ import annotations

from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session, sessionmaker

from nexora.infrastructure.persistence.repositories.academic_repo import AcademicRepository
from nexora.infrastructure.persistence.repositories.assisgo_repo import AssisGoRepository
from nexora.infrastructure.persistence.repositories.calendar_repo import CalendarRepository
from nexora.infrastructure.persistence.repositories.intelligence_repo import IntelligenceRepository
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository
from nexora.infrastructure.persistence.repositories.sync_repo import SyncRepository
from nexora.infrastructure.persistence.repositories.tasks_repo import TasksRepository


class SqlAlchemyUnitOfWork:
    """Coordina sesiones, transacciones atomicas y repositorios sobre SQLite."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._session: Session | None = None
        self._academic_repo: AcademicRepository | None = None
        self._schedule_repo: ScheduleRepository | None = None
        self._calendar_repo: CalendarRepository | None = None
        self._tasks_repo: TasksRepository | None = None
        self._intelligence_repo: IntelligenceRepository | None = None
        self._sync_repo: SyncRepository | None = None
        self._assisgo_repo: AssisGoRepository | None = None

    @property
    def session(self) -> Session:
        if self._session is None:
            raise RuntimeError("UnitOfWork debe usarse dentro de un bloque 'with'.")
        return self._session

    @property
    def academic_repo(self) -> AcademicRepository:
        if self._academic_repo is None:
            self._academic_repo = AcademicRepository(self.session)
        return self._academic_repo

    @property
    def schedule_repo(self) -> ScheduleRepository:
        if self._schedule_repo is None:
            self._schedule_repo = ScheduleRepository(self.session)
        return self._schedule_repo

    @property
    def calendar_repo(self) -> CalendarRepository:
        if self._calendar_repo is None:
            self._calendar_repo = CalendarRepository(self.session)
        return self._calendar_repo

    @property
    def tasks_repo(self) -> TasksRepository:
        if self._tasks_repo is None:
            self._tasks_repo = TasksRepository(self.session)
        return self._tasks_repo

    @property
    def intelligence_repo(self) -> IntelligenceRepository:
        if self._intelligence_repo is None:
            self._intelligence_repo = IntelligenceRepository(self.session)
        return self._intelligence_repo

    @property
    def sync_repo(self) -> SyncRepository:
        if self._sync_repo is None:
            self._sync_repo = SyncRepository(self.session)
        return self._sync_repo

    @property
    def assisgo_repo(self) -> AssisGoRepository:
        if self._assisgo_repo is None:
            self._assisgo_repo = AssisGoRepository(self.session)
        return self._assisgo_repo

    def __enter__(self) -> Self:
        self._session = self._session_factory()
        self._academic_repo = None
        self._schedule_repo = None
        self._calendar_repo = None
        self._tasks_repo = None
        self._intelligence_repo = None
        self._sync_repo = None
        self._assisgo_repo = None
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is not None:
                self.rollback()
        finally:
            self._academic_repo = None
            self._schedule_repo = None
            self._calendar_repo = None
            self._tasks_repo = None
            self._intelligence_repo = None
            self._sync_repo = None
            self._assisgo_repo = None
            if self._session is not None:
                self._session.close()
                self._session = None

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        if self._session is not None:
            self._session.rollback()
