"""Implementacion SQLAlchemy del patron Unit of Work con soporte de transaccion compartida."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from nexora.infrastructure.persistence.repositories.academic_repo import AcademicRepository
from nexora.infrastructure.persistence.repositories.assisgo_repo import AssisGoRepository
from nexora.infrastructure.persistence.repositories.calendar_repo import CalendarRepository
from nexora.infrastructure.persistence.repositories.intelligence_repo import IntelligenceRepository
from nexora.infrastructure.persistence.repositories.schedule_repo import ScheduleRepository
from nexora.infrastructure.persistence.repositories.sync_repo import SyncRepository
from nexora.infrastructure.persistence.repositories.tasks_repo import TasksRepository

_ACTIVE_SHARED_UOW: ContextVar[SqlAlchemyUnitOfWork | None] = ContextVar(
    "_nexora_active_shared_uow",
    default=None,
)


class _SharedUnitOfWorkProxy:
    """Participa en una transaccion SQLite ya abierta mediante SAVEPOINT sin liberar el lock WAL."""

    def __init__(self, outer: SqlAlchemyUnitOfWork) -> None:
        self._outer = outer
        self._savepoint: SessionTransaction | None = None

    @property
    def session(self) -> Session:
        return self._outer.session

    @property
    def academic_repo(self) -> AcademicRepository:
        return self._outer.academic_repo

    @property
    def schedule_repo(self) -> ScheduleRepository:
        return self._outer.schedule_repo

    @property
    def calendar_repo(self) -> CalendarRepository:
        return self._outer.calendar_repo

    @property
    def tasks_repo(self) -> TasksRepository:
        return self._outer.tasks_repo

    @property
    def intelligence_repo(self) -> IntelligenceRepository:
        return self._outer.intelligence_repo

    @property
    def sync_repo(self) -> SyncRepository:
        return self._outer.sync_repo

    @property
    def assisgo_repo(self) -> AssisGoRepository:
        return self._outer.assisgo_repo

    def __enter__(self) -> Self:
        self._savepoint = self._outer.session.begin_nested()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._savepoint is not None and self._savepoint.is_active:
            if exc_type is not None:
                self._savepoint.rollback()
            else:
                self._savepoint.rollback()
        self._savepoint = None

    def commit(self) -> None:
        self._outer.session.flush()
        if self._savepoint is not None and self._savepoint.is_active:
            self._savepoint.commit()

    def rollback(self) -> None:
        if self._savepoint is not None and self._savepoint.is_active:
            self._savepoint.rollback()

    def shared_scope(self) -> AbstractContextManager[None]:
        @contextmanager
        def _noop() -> Iterator[None]:
            yield

        return _noop()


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
    def session_factory(self) -> sessionmaker[Session]:
        return self._session_factory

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

    def shared_scope(self) -> AbstractContextManager[None]:
        """Vincula esta transaccion activa para que los casos de uso invocados compartan el lock SQLite."""

        @contextmanager
        def _scope() -> Iterator[None]:
            token = _ACTIVE_SHARED_UOW.set(self)
            try:
                yield
            finally:
                _ACTIVE_SHARED_UOW.reset(token)

        return _scope()


def open_unit_of_work(
    session_factory: sessionmaker[Session],
) -> SqlAlchemyUnitOfWork | _SharedUnitOfWorkProxy:
    """Devuelve un proxy sobre la transaccion activa del hilo (si existe para el mismo engine) o un UoW nuevo."""
    active = _ACTIVE_SHARED_UOW.get()
    if active is not None and active.session_factory is session_factory and active._session is not None:
        return _SharedUnitOfWorkProxy(active)
    return SqlAlchemyUnitOfWork(session_factory)
