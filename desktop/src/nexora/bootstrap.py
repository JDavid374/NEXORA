"""Composition Root (DI), secuencia de arranque determinista y cierre seguro de NEXORA."""

from __future__ import annotations

import contextlib
import logging
import shutil
import tempfile
import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from nexora import __version__
from nexora.application.ports.pdf_exporter_port import (
    PlanPdfExportRequest,
    SchedulePdfExportRequest,
)
from nexora.application.ports.unit_of_work import UnitOfWorkPort
from nexora.application.services.assisgo_context_builder import AssisGoContextBuilder
from nexora.application.services.assisgo_tool_registry import AssisGoToolRegistry
from nexora.application.services.event_bus import EventBus
from nexora.application.services.historical_matcher_service import HistoricalMatcherService
from nexora.application.use_cases.assisgo.confirm_assistant_op import (
    ConfirmAssistantOpUseCase,
)
from nexora.application.use_cases.assisgo.execute_assisgo_turn import (
    ExecuteAssisGoTurnUseCase,
)
from nexora.application.use_cases.assisgo.manage_conversations import (
    ManageAssisGoConversationsUseCase,
)
from nexora.application.use_cases.calendar.import_ics_calendar import ImportIcsCalendarUseCase
from nexora.application.use_cases.calendar.manage_calendar_events import (
    ManageCalendarEventsUseCase,
)
from nexora.application.use_cases.calendar.manage_daily_capacity import ManageDailyCapacityUseCase
from nexora.application.use_cases.calendar.query_calendar_availability import (
    QueryCalendarAvailabilityUseCase,
)
from nexora.application.use_cases.intelligence.compute_productivity_analytics import (
    ComputeProductivityAnalyticsUseCase,
)
from nexora.application.use_cases.intelligence.evaluate_recommendations import (
    EvaluateRecommendationsUseCase,
)
from nexora.application.use_cases.intelligence.simulate_what_if import SimulationService
from nexora.application.use_cases.planner.delete_academic_period import (
    DeleteAcademicPeriodUseCase,
)
from nexora.application.use_cases.planner.edit_schedule import EditScheduleUseCase
from nexora.application.use_cases.planner.export_schedule_pdf import ExportSchedulePdfUseCase
from nexora.application.use_cases.planner.generate_schedules import GenerateSchedulesUseCase
from nexora.application.use_cases.planner.import_academic_offer import ImportAcademicOfferUseCase
from nexora.application.use_cases.planner.import_schedule_from_pdf import (
    ImportScheduleFromPdfUseCase,
)
from nexora.application.use_cases.planner.resolve_reconciliation_ambiguity import (
    ResolveReconciliationAmbiguityUseCase,
)
from nexora.application.use_cases.planner.run_historical_matching import (
    RunHistoricalMatchingUseCase,
)
from nexora.application.use_cases.planner.save_schedule_version import SaveScheduleVersionUseCase
from nexora.application.use_cases.planner.validate_historical_match import (
    ValidateHistoricalMatchUseCase,
)
from nexora.application.use_cases.settings.storage_management import (
    ClearSafeCacheUseCase,
    GetStorageSummaryUseCase,
)
from nexora.application.use_cases.sync.export_ics_calendar import ExportIcsCalendarUseCase
from nexora.application.use_cases.sync.manage_ics_subscriptions import (
    ManageIcsSubscriptionsUseCase,
)
from nexora.application.use_cases.sync.sync_ics_subscriptions import SyncIcsSubscriptionsUseCase
from nexora.application.use_cases.tasks.export_plan_pdf import ExportPlanPdfUseCase
from nexora.application.use_cases.tasks.generate_development_plan import (
    GenerateDevelopmentPlanUseCase,
)
from nexora.application.use_cases.tasks.manage_activities import ManageActivitiesUseCase
from nexora.application.use_cases.tasks.reorganize_development_plan import (
    ReorganizeDevelopmentPlanUseCase,
)
from nexora.domain.enums.domain_enums import NotificationLevel
from nexora.domain.exceptions.errors import ConfigurationError
from nexora.infrastructure.ai.ai_orchestrator import IntelligenceAIService
from nexora.infrastructure.ai.local_sidecar_manager import LocalLlamaSidecarManager
from nexora.infrastructure.ai.openai_compatible_provider import OpenAICompatibleAIProvider
from nexora.infrastructure.ai.token_budget_guard import TokenBudgetGuard
from nexora.infrastructure.calendar.ics_exporter import ICalendarOfflineExporter
from nexora.infrastructure.calendar.ics_importer import ICalendarOfflineParser
from nexora.infrastructure.configuration.manager import ConfigManager
from nexora.infrastructure.configuration.paths import (
    AppPaths,
    resolve_app_paths,
    resolve_shared_ai_models_dir,
)
from nexora.infrastructure.configuration.schema import IntelligenceConfig, NexoraConfig
from nexora.infrastructure.logging.logger_config import (
    close_logging_handlers,
    configure_logging,
)
from nexora.infrastructure.notifications.in_app_notifier import InAppNotifier
from nexora.infrastructure.notifications.reminder_scheduler import LocalReminderScheduler
from nexora.infrastructure.optimization.highs_schedule_solver import HiGHSScheduleSolver
from nexora.infrastructure.pdf.academusoft_parser import AcademusoftParser
from nexora.infrastructure.pdf.ocr_fallback import PyTesseractOcrAdapter
from nexora.infrastructure.pdf.schedule_pdf_importer import SchedulePdfImporter
from nexora.infrastructure.persistence.database.backup_archive import (
    restore_integral_backup_zip,
    verify_backup_archive,
)
from nexora.infrastructure.persistence.database.engine import (
    backup_sqlite_database,
    checkpoint_and_dispose,
    create_session_factory,
    create_sqlite_engine,
    run_safe_migrations,
)
from nexora.infrastructure.persistence.database.orm_models import AppMetadataORM, UsuarioORM
from nexora.infrastructure.persistence.repositories.uow import (
    SqlAlchemyUnitOfWork,
    open_unit_of_work,
)
from nexora.infrastructure.security.keyring_store import (
    HybridEphemeralCredentialStore,
    InMemoryCredentialStore,
    KeyringCredentialStore,
)
from nexora.infrastructure.sync.ics_feed_fetcher import HttpxIcsFeedFetcher
from nexora.infrastructure.system.storage_inspector import LocalStorageInspector
from nexora.infrastructure.tasks.activity_document_extractor import (
    OfflineActivityDocumentExtractor,
)
from nexora.infrastructure.tasks.attachment_store import LocalAttachmentStore
from nexora.infrastructure.tasks.document_condenser import LayeredDocumentCondenser
from nexora.presentation.navigation.router import AppRouter
from nexora.presentation.qt_event_bridge import QtEventBusBridge
from nexora.presentation.theme_controller import ThemeController
from nexora.presentation.viewmodels.app_shell_vm import AppShellViewModel
from nexora.presentation.viewmodels.assisgo_vm import AssisGoViewModel
from nexora.presentation.viewmodels.base_viewmodel import WorkerPool
from nexora.presentation.viewmodels.calendar_vm import CalendarViewModel
from nexora.presentation.viewmodels.dashboard_vm import DashboardViewModel
from nexora.presentation.viewmodels.intelligence_vm import IntelligenceViewModel
from nexora.presentation.viewmodels.my_schedule_vm import MyScheduleViewModel
from nexora.presentation.viewmodels.planner_builder_vm import PlannerBuilderViewModel
from nexora.presentation.viewmodels.planner_import_vm import PlannerImportViewModel
from nexora.presentation.viewmodels.settings_vm import SettingsViewModel
from nexora.presentation.viewmodels.sync_vm import SyncViewModel
from nexora.presentation.viewmodels.tasks_vm import TasksViewModel

logger = logging.getLogger(__name__)

REQUIRED_FONT_FAMILIES: tuple[str, ...] = (
    "Space Grotesk",
    "Inter",
    "JetBrains Mono",
)


@dataclass
class AppContainer:
    """Contenedor de dependencias principales ensamblado en el arranque."""

    paths: AppPaths
    config_manager: ConfigManager
    config: NexoraConfig
    engine: Engine
    session_factory: sessionmaker[Session]
    event_bus: EventBus
    qt_event_bridge: QtEventBusBridge
    notifier: InAppNotifier
    credential_store: (
        KeyringCredentialStore | InMemoryCredentialStore | HybridEphemeralCredentialStore
    )
    local_sidecar: LocalLlamaSidecarManager
    ai_service: IntelligenceAIService
    reminder_scheduler: LocalReminderScheduler
    worker_pool: WorkerPool
    theme_controller: ThemeController
    router: AppRouter
    shell_vm: AppShellViewModel
    dashboard_vm: DashboardViewModel
    settings_vm: SettingsViewModel
    planner_import_vm: PlannerImportViewModel
    planner_builder_vm: PlannerBuilderViewModel
    my_schedule_vm: MyScheduleViewModel
    calendar_vm: CalendarViewModel
    tasks_vm: TasksViewModel
    intelligence_vm: IntelligenceViewModel
    sync_vm: SyncViewModel
    assisgo_vm: AssisGoViewModel
    import_offer_uc: ImportAcademicOfferUseCase
    historical_match_uc: RunHistoricalMatchingUseCase
    validate_match_uc: ValidateHistoricalMatchUseCase
    resolve_ambiguity_uc: ResolveReconciliationAmbiguityUseCase
    generate_schedules_uc: GenerateSchedulesUseCase
    save_schedule_uc: SaveScheduleVersionUseCase
    edit_schedule_uc: EditScheduleUseCase
    export_schedule_pdf_uc: ExportSchedulePdfUseCase
    import_schedule_pdf_uc: ImportScheduleFromPdfUseCase
    manage_calendar_events_uc: ManageCalendarEventsUseCase
    import_ics_uc: ImportIcsCalendarUseCase
    manage_daily_capacity_uc: ManageDailyCapacityUseCase
    query_calendar_uc: QueryCalendarAvailabilityUseCase
    manage_activities_uc: ManageActivitiesUseCase
    generate_plan_uc: GenerateDevelopmentPlanUseCase
    reorganize_plan_uc: ReorganizeDevelopmentPlanUseCase
    export_plan_pdf_uc: ExportPlanPdfUseCase
    evaluate_recommendations_uc: EvaluateRecommendationsUseCase
    productivity_analytics_uc: ComputeProductivityAnalyticsUseCase
    simulation_service: SimulationService
    manage_ics_subscriptions_uc: ManageIcsSubscriptionsUseCase
    sync_ics_subscriptions_uc: SyncIcsSubscriptionsUseCase
    export_ics_uc: ExportIcsCalendarUseCase
    execute_assisgo_turn_uc: ExecuteAssisGoTurnUseCase
    confirm_assisgo_op_uc: ConfirmAssistantOpUseCase
    manage_assisgo_convs_uc: ManageAssisGoConversationsUseCase
    ephemeral_root: Path | None = None
    _closed: bool = False
    _shutdown_clean: bool = False
    _shutdown_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _cleanup_hooks: list[Callable[[], None]] = field(default_factory=list, repr=False)

    @property
    def is_ephemeral(self) -> bool:
        return self.ephemeral_root is not None

    @property
    def shutdown_clean(self) -> bool:
        return self._shutdown_clean

    def create_uow(self) -> Any:
        return open_unit_of_work(self.session_factory)

    def shutdown(
        self,
        *,
        worker_timeout_ms: int = 5000,
        worker_grace_ms: int = 3000,
    ) -> bool:
        """Cierre seguro e idempotente: drena WorkerPool antes de cerrar SQLite WAL.

        No trunca ni cierra el motor SQLite mientras existan trabajadores activos; si los
        trabajadores exceden tanto `worker_timeout_ms` como `worker_grace_ms`, registra el
        error de forma explicita, guarda `nexora_config.json` y evita corromper conexiones activas.
        """
        with self._shutdown_lock:
            if self._closed:
                return self._shutdown_clean
            self._closed = True

        logger.info("Iniciando cierre ordenado de NEXORA...")
        self.sync_vm.stop_background_tasks()
        self.settings_vm.stop_background_tasks()
        self.reminder_scheduler.stop()
        self.local_sidecar.stop()
        self.qt_event_bridge.close()
        workers_drained = self.worker_pool.shutdown(
            timeout_ms=worker_timeout_ms,
            grace_ms=worker_grace_ms,
        )
        qt_app = QCoreApplication.instance()
        if qt_app is not None:
            qt_app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        config_saved = True
        try:
            self.config_manager.save(self.config)
        except Exception:
            config_saved = False
            logger.exception("Error al guardar nexora_config.json durante el cierre")

        if workers_drained:
            checkpoint_ok = checkpoint_and_dispose(self.engine)
            self._shutdown_clean = bool(config_saved and checkpoint_ok)
            if self._shutdown_clean:
                logger.info("Cierre de NEXORA completado limpiamente.")
            else:
                logger.error(
                    "Cierre de NEXORA incompleto (config_saved=%s, checkpoint_ok=%s).",
                    config_saved,
                    checkpoint_ok,
                )
            if self.ephemeral_root is not None:
                logger.info(
                    "Eliminando entorno efimero de desarrollo: %s",
                    self.ephemeral_root,
                )
                close_logging_handlers()
                shutil.rmtree(self.ephemeral_root, ignore_errors=True)
            else:
                close_logging_handlers()
        else:
            self._shutdown_clean = False
            logger.error(
                "No se ejecuto wal_checkpoint/dispose inmediato porque persisten %d "
                "trabajador(es) activo(s) tras agotar el tiempo de espera.",
                self.worker_pool.active_count,
            )

        hooks = list(self._cleanup_hooks)
        self._cleanup_hooks.clear()
        for hook in hooks:
            try:
                hook()
            except Exception as exc:
                logger.debug("Error menor ejecutando hook de limpieza de AppContainer: %s", exc)

        return self._shutdown_clean


def _ensure_initial_records(session_factory: sessionmaker[Session], config: NexoraConfig) -> None:
    """Garantiza un usuario local inicial y metadata de version en SQLite."""
    with SqlAlchemyUnitOfWork(session_factory) as uow:
        existing_user = uow.session.scalar(select(UsuarioORM).limit(1))
        if existing_user is None:
            uow.session.add(
                UsuarioORM(
                    nombre="Estudiante NEXORA",
                    zona_horaria=config.locale.timezone,
                )
            )
        ver_meta = uow.session.get(AppMetadataORM, "app_version")
        if ver_meta is None:
            uow.session.add(AppMetadataORM(clave="app_version", valor=__version__))
        else:
            ver_meta.valor = __version__
        uow.commit()


def load_embedded_fonts(fonts_dir: Path, *, strict: bool = True) -> list[str]:
    """Registra fuentes TTF embebidas en resources/fonts/ y verifica familias obligatorias."""
    loaded_set: set[str] = set()
    if fonts_dir.exists():
        for ttf_path in sorted(fonts_dir.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(ttf_path))
            if font_id >= 0:
                loaded_set.update(QFontDatabase.applicationFontFamilies(font_id))
            else:
                logger.warning("No se pudo registrar fuente embebida: %s", ttf_path)
    else:
        logger.error("Directorio de fuentes no encontrado: %s", fonts_dir)

    missing = [family for family in REQUIRED_FONT_FAMILIES if family not in loaded_set]
    if missing:
        msg = f"Faltan familias tipograficas obligatorias en {fonts_dir}: {missing}"
        logger.error(msg)
        if strict:
            raise ConfigurationError(msg, code="MISSING_FONTS")

    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication) and "Inter" in loaded_set:
        app.setFont(QFont("Inter"))

    return sorted(loaded_set)


def _seed_ephemeral_snapshot(source_paths: AppPaths, target_paths: AppPaths) -> None:
    """Clona en solo lectura configuracion y BD reales hacia el entorno efimero temporal."""
    if source_paths.config_file.exists():
        target_paths.config_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_paths.config_file, target_paths.config_file)
    if source_paths.db_file.exists() and source_paths.db_file.stat().st_size > 0:
        backup_sqlite_database(source_paths.db_file, target_paths.db_file)


class _LazyReportLabExporter:
    """Proxy ligero que difiere el import de ReportLab hasta la primera exportacion PDF."""

    def __init__(self, *, fonts_dir: Path, branding_dir: Path) -> None:
        self._fonts_dir = fonts_dir
        self._branding_dir = branding_dir
        self._inner: object | None = None

    def export_schedule_matrix_pdf(self, request: SchedulePdfExportRequest) -> Path:
        from nexora.infrastructure.pdf.reportlab_exporter import ReportLabExporter

        if self._inner is None:
            self._inner = ReportLabExporter(
                fonts_dir=self._fonts_dir,
                branding_dir=self._branding_dir,
            )
        assert isinstance(self._inner, ReportLabExporter)
        return self._inner.export_schedule_matrix_pdf(request)

    def export_plan_pdf(self, request: PlanPdfExportRequest) -> Path:
        from nexora.infrastructure.pdf.reportlab_exporter import ReportLabExporter

        if self._inner is None:
            self._inner = ReportLabExporter(
                fonts_dir=self._fonts_dir,
                branding_dir=self._branding_dir,
            )
        assert isinstance(self._inner, ReportLabExporter)
        return self._inner.export_plan_pdf(request)


def build_app_container(
    *,
    config_dir_override: Path | None = None,
    data_dir_override: Path | None = None,
    ephemeral: bool = False,
    ephemeral_copy_existing: bool = False,
    on_progress: Callable[[str, int], None] | None = None,
) -> AppContainer:
    """Ensambla el contenedor respetando el orden: rutas -> log -> config -> BD -> ViewModels.

    Cuando `ephemeral=True`, crea un directorio temporal aislado para configuracion,
    base de datos, respaldos, adjuntos y logs, y utiliza almacenamiento de credenciales
    en memoria, garantizando que no se modifique la persistencia real del usuario.
    """
    def _report(msg: str, pct: int) -> None:
        if on_progress is not None:
            on_progress(msg, pct)

    _report(
        "Preparando entorno temporal aislado..."
        if ephemeral
        else "Cargando configuración...",
        35,
    )
    ephemeral_root: Path | None = None
    real_config_manager: ConfigManager | None = None
    if ephemeral:
        real_paths = resolve_app_paths(
            config_dir_override=config_dir_override,
            data_dir_override=data_dir_override,
        )
        source_paths = real_paths if ephemeral_copy_existing else None
        ephemeral_root = Path(tempfile.mkdtemp(prefix="nexora_dev_ephemeral_"))
        shared_ai_models = (
            real_paths.ai_models_dir
            if data_dir_override is not None
            else resolve_shared_ai_models_dir()
        )
        paths = resolve_app_paths(
            config_dir_override=ephemeral_root / "config",
            data_dir_override=ephemeral_root / "data",
            ai_models_dir_override=shared_ai_models,
        )
        paths.ensure_runtime_dirs()
        if source_paths is not None:
            _seed_ephemeral_snapshot(source_paths, paths)
        real_config_manager = ConfigManager(real_paths.config_file)
    else:
        paths = resolve_app_paths(
            config_dir_override=config_dir_override,
            data_dir_override=data_dir_override,
        )
        paths.ensure_runtime_dirs()

    configure_logging(paths.logs_dir)
    if ephemeral_root is not None:
        logger.warning(
            "MODO DESARROLLADOR EFIMERO ACTIVO (sin persistencia real). Sandbox temporal: %s",
            ephemeral_root,
        )

    config_manager = ConfigManager(paths.config_file)
    config = config_manager.load()
    if ephemeral and real_config_manager is not None and real_config_manager.config_path.exists():
        # Heredar unicamente el bloque `intelligence` real en modo efimero (Plan Maestro 4.12.6)
        try:
            real_cfg = real_config_manager.load()
            config.intelligence = real_cfg.intelligence.model_copy(deep=True)
            config_manager.save(config)
        except Exception as exc:
            logger.warning("No se pudo heredar config.intelligence real en modo efimero: %s", exc)

    _report("Verificando base de datos y migraciones...", 50)
    run_safe_migrations(paths.db_file, paths.backups_dir)
    engine = create_sqlite_engine(paths.db_file)
    session_factory = create_session_factory(engine)
    _ensure_initial_records(session_factory, config)

    _report("Inicializando módulos y servicios...", 68)
    event_bus = EventBus()
    qt_event_bridge = QtEventBusBridge(event_bus)
    notifier = InAppNotifier()
    credential_store: (
        KeyringCredentialStore | InMemoryCredentialStore | HybridEphemeralCredentialStore
    ) = HybridEphemeralCredentialStore() if ephemeral else KeyringCredentialStore()
    worker_pool = WorkerPool()

    theme_controller = ThemeController(
        config=config,
        config_manager=config_manager,
        notifier=notifier,
    )
    router = AppRouter(config=config, config_manager=config_manager)

    container_ref: list[weakref.ReferenceType[AppContainer]] = []

    def _resolve_container() -> AppContainer | None:
        if not container_ref:
            return None
        return container_ref[0]()

    def _on_shutdown() -> None:
        c = _resolve_container()
        if c is not None:
            c.shutdown()

    shell_vm = AppShellViewModel(
        config=config,
        config_manager=config_manager,
        paths=paths,
        notifier=notifier,
        worker_pool=worker_pool,
        shutdown_callback=_on_shutdown,
        dev_ephemeral=ephemeral,
    )
    def _uow_factory() -> UnitOfWorkPort:
        return open_unit_of_work(session_factory)

    def _get_live_config() -> NexoraConfig:
        c = _resolve_container()
        if c is not None:
            return c.config
        return config

    def _sync_ephemeral_intelligence(updated_intel: IntelligenceConfig) -> None:
        if not ephemeral or real_config_manager is None:
            return
        real_cfg = real_config_manager.load()
        real_cfg.intelligence = updated_intel.model_copy(deep=True)
        real_config_manager.save(real_cfg)

    local_sidecar = LocalLlamaSidecarManager(paths.ai_models_dir)
    ai_provider = OpenAICompatibleAIProvider()
    token_budget_guard = TokenBudgetGuard(_uow_factory)
    ai_service = IntelligenceAIService(
        config_manager=config_manager,
        config_getter=_get_live_config,
        credential_store=credential_store,
        provider=ai_provider,
        local_sidecar=local_sidecar,
        budget_guard=token_budget_guard,
        on_intelligence_saved=_sync_ephemeral_intelligence if ephemeral else None,
    )

    ics_parser = ICalendarOfflineParser()
    manage_calendar_events_uc = ManageCalendarEventsUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    import_ics_uc = ImportIcsCalendarUseCase(
        ics_parser=ics_parser,
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    manage_daily_capacity_uc = ManageDailyCapacityUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    query_calendar_uc = QueryCalendarAvailabilityUseCase(uow_factory=_uow_factory)

    attachment_store = LocalAttachmentStore(paths.attachments_dir)
    doc_extractor = OfflineActivityDocumentExtractor()
    doc_condenser = LayeredDocumentCondenser()

    def _resolve_attachment_for_ai(att: Any) -> Path | None:
        try:
            return attachment_store.resolve_attachment_path(
                modo=att.modo_almacenamiento,
                ruta_relativa=att.ruta_relativa,
            )
        except Exception:
            return None

    manage_activities_uc = ManageActivitiesUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
        attachment_store=attachment_store,
        doc_extractor=doc_extractor,
    )
    generate_plan_uc = GenerateDevelopmentPlanUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
        ai_service=ai_service,
        document_condenser=doc_condenser,
        attachment_resolver=_resolve_attachment_for_ai,
    )
    reorganize_plan_uc = ReorganizeDevelopmentPlanUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
        ai_service=ai_service,
    )

    dashboard_vm = DashboardViewModel(
        config=config,
        worker_pool=worker_pool,
        query_calendar_uc=query_calendar_uc,
        manage_activities_uc=manage_activities_uc,
        event_bus=qt_event_bridge,
    )

    def _on_config_reset(fresh_config: NexoraConfig) -> None:
        local_sidecar.stop()
        c = _resolve_container()
        if c is not None:
            c.config = fresh_config
            c.calendar_vm.reload_from_config(fresh_config)
            c.tasks_vm.reload_from_config(fresh_config)
            c.intelligence_vm.refreshAll()
            c.sync_vm.refreshAll()
            c.assisgo_vm.refreshAll()
        theme_controller.reload_from_config(fresh_config)
        router.reload_from_config(fresh_config)
        shell_vm.reload_from_config(fresh_config)
        dashboard_vm.reload_from_config(fresh_config)

    def _on_restore_backup(zip_path: Path) -> dict[str, Any]:
        # Verificar el respaldo antes de tocar las conexiones activas de SQLite (A4-09)
        verify_backup_archive(zip_path)
        engine.dispose()
        manifest = restore_integral_backup_zip(
            zip_path=zip_path,
            target_db_path=paths.db_file,
            target_attachments_dir=paths.attachments_dir,
            target_config_path=paths.config_file,
        )
        c = _resolve_container()
        if c is not None:
            c.dashboard_vm.refresh()
            c.calendar_vm.refresh()
            c.tasks_vm.refresh()
            c.planner_import_vm.refreshAll()
            c.planner_builder_vm.refreshCatalog()
            c.my_schedule_vm.refreshAll()
            c.intelligence_vm.refreshAll()
            c.sync_vm.refreshAll()
            c.assisgo_vm.refreshAll()
        return manifest

    storage_inspector = LocalStorageInspector(paths)
    get_storage_summary_uc = GetStorageSummaryUseCase(storage_inspector)
    clear_safe_cache_uc = ClearSafeCacheUseCase(storage_inspector)

    settings_vm = SettingsViewModel(
        config=config,
        config_manager=config_manager,
        paths=paths,
        notifier=notifier,
        worker_pool=worker_pool,
        event_bus=event_bus,
        on_reset_callback=_on_config_reset,
        on_restore_backup_callback=_on_restore_backup,
        get_storage_summary_uc=get_storage_summary_uc,
        clear_safe_cache_uc=clear_safe_cache_uc,
    )

    ocr_adapter = PyTesseractOcrAdapter()
    pdf_parser = AcademusoftParser(ocr_adapter=ocr_adapter)
    historical_matcher = HistoricalMatcherService()
    import_offer_uc = ImportAcademicOfferUseCase(
        pdf_extractor=pdf_parser,
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    historical_match_uc = RunHistoricalMatchingUseCase(
        matcher=historical_matcher,
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    validate_match_uc = ValidateHistoricalMatchUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    resolve_ambiguity_uc = ResolveReconciliationAmbiguityUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    delete_period_uc = DeleteAcademicPeriodUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    planner_import_vm = PlannerImportViewModel(
        import_uc=import_offer_uc,
        match_uc=historical_match_uc,
        validate_uc=validate_match_uc,
        resolve_ambiguity_uc=resolve_ambiguity_uc,
        delete_period_uc=delete_period_uc,
        uow_factory=_uow_factory,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )

    _report("Preparando vistas de Planner...", 80)
    schedule_solver = HiGHSScheduleSolver()
    pdf_exporter = _LazyReportLabExporter(
        fonts_dir=paths.fonts_dir,
        branding_dir=paths.branding_dir,
    )
    generate_schedules_uc = GenerateSchedulesUseCase(
        solver=schedule_solver,
        uow_factory=_uow_factory,
    )
    save_schedule_uc = SaveScheduleVersionUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    edit_schedule_uc = EditScheduleUseCase(
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    export_schedule_pdf_uc = ExportSchedulePdfUseCase(
        pdf_exporter=pdf_exporter,
        uow_factory=_uow_factory,
    )
    import_schedule_pdf_uc = ImportScheduleFromPdfUseCase(
        pdf_importer=SchedulePdfImporter(),
        uow_factory=_uow_factory,
        event_bus=event_bus,
    )
    export_plan_pdf_uc = ExportPlanPdfUseCase(
        pdf_exporter=pdf_exporter,
        uow_factory=_uow_factory,
    )
    planner_builder_vm = PlannerBuilderViewModel(
        generate_uc=generate_schedules_uc,
        save_uc=save_schedule_uc,
        uow_factory=_uow_factory,
        config=config,
        event_bus=qt_event_bridge,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )
    my_schedule_vm = MyScheduleViewModel(
        edit_uc=edit_schedule_uc,
        export_pdf_uc=export_schedule_pdf_uc,
        import_pdf_uc=import_schedule_pdf_uc,
        builder_vm=planner_builder_vm,
        uow_factory=_uow_factory,
        config=config,
        event_bus=qt_event_bridge,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )
    calendar_vm = CalendarViewModel(
        query_uc=query_calendar_uc,
        manage_events_uc=manage_calendar_events_uc,
        import_ics_uc=import_ics_uc,
        manage_capacity_uc=manage_daily_capacity_uc,
        config=config,
        event_bus=qt_event_bridge,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )
    tasks_vm = TasksViewModel(
        manage_uc=manage_activities_uc,
        generate_plan_uc=generate_plan_uc,
        reorganize_plan_uc=reorganize_plan_uc,
        export_pdf_uc=export_plan_pdf_uc,
        calendar_vm=calendar_vm,
        router=router,
        config=config,
        event_bus=qt_event_bridge,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
        ai_service=ai_service,
        document_condenser=doc_condenser,
    )

    evaluate_recommendations_uc = EvaluateRecommendationsUseCase(
        uow_factory=_uow_factory,
        query_calendar_uc=query_calendar_uc,
        ai_service=ai_service,
    )
    productivity_analytics_uc = ComputeProductivityAnalyticsUseCase(
        uow_factory=_uow_factory,
        query_calendar_uc=query_calendar_uc,
    )
    simulation_service = SimulationService(
        uow_factory=_uow_factory,
        query_calendar_uc=query_calendar_uc,
        edit_schedule_uc=edit_schedule_uc,
        manage_activities_uc=manage_activities_uc,
        generate_plan_uc=generate_plan_uc,
        reorganize_plan_uc=reorganize_plan_uc,
    )
    intelligence_vm = IntelligenceViewModel(
        uow_factory=_uow_factory,
        evaluate_recs_uc=evaluate_recommendations_uc,
        analytics_uc=productivity_analytics_uc,
        simulation_service=simulation_service,
        ai_service=ai_service,
        router=router,
        config_getter=_get_live_config,
        event_bus=qt_event_bridge,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )

    def _on_rec_action(accion_tipo: str, entity_id: int, extra: str) -> None:
        if accion_tipo in ("open_activity", "generate_plan", "reorganize_plan") and entity_id >= 0:
            tasks_vm.selectActivity(entity_id)
        elif accion_tipo == "open_calendar" and extra:
            calendar_vm.selectDate(extra)

    intelligence_vm.recommendationActionRequested.connect(_on_rec_action)

    # --- Fase 6: Modulo Sync (Suscripciones iCalendar HTTPS sin OAuth + Centro ICS) ---
    ics_feed_fetcher = HttpxIcsFeedFetcher()
    ics_exporter = ICalendarOfflineExporter()
    manage_ics_subscriptions_uc = ManageIcsSubscriptionsUseCase(
        uow_factory=_uow_factory,
        credential_store=credential_store,
        event_bus=event_bus,
    )
    sync_ics_subscriptions_uc = SyncIcsSubscriptionsUseCase(
        uow_factory=_uow_factory,
        subscription_uc=manage_ics_subscriptions_uc,
        feed_fetcher=ics_feed_fetcher,
        ics_parser=ics_parser,
        event_bus=event_bus,
    )
    try:
        recovered_runs = sync_ics_subscriptions_uc.recover_abandoned_runs(startup=True)
        if recovered_runs:
            logger.warning(
                "Recuperadas %d sincronización(es) abandonadas en estado 'running' tras cierre previo.",
                len(recovered_runs),
            )
    except Exception as exc:
        logger.warning("No se pudo ejecutar la recuperación inicial de corridas Sync: %s", exc)
    export_ics_uc = ExportIcsCalendarUseCase(
        uow_factory=_uow_factory,
        ics_exporter=ics_exporter,
    )
    sync_vm = SyncViewModel(
        uow_factory=_uow_factory,
        subscription_uc=manage_ics_subscriptions_uc,
        sync_uc=sync_ics_subscriptions_uc,
        import_ics_uc=import_ics_uc,
        export_ics_uc=export_ics_uc,
        config_manager=config_manager,
        config_getter=_get_live_config,
        paths=paths,
        event_bus=qt_event_bridge,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )

    # --- Fase 7: NEXORA AssisGo (Asistente conversacional transversal) ---
    assisgo_context_builder = AssisGoContextBuilder(
        manage_activities_uc=manage_activities_uc,
        query_calendar_uc=query_calendar_uc,
        manage_calendar_events_uc=manage_calendar_events_uc,
        evaluate_recommendations_uc=evaluate_recommendations_uc,
        manage_ics_subscriptions_uc=manage_ics_subscriptions_uc,
    )
    assisgo_tool_registry = AssisGoToolRegistry(
        uow_factory=_uow_factory,
        manage_activities_uc=manage_activities_uc,
        generate_plan_uc=generate_plan_uc,
        reorganize_plan_uc=reorganize_plan_uc,
        manage_calendar_events_uc=manage_calendar_events_uc,
        query_calendar_uc=query_calendar_uc,
        evaluate_recommendations_uc=evaluate_recommendations_uc,
        simulation_service=simulation_service,
        manage_ics_subscriptions_uc=manage_ics_subscriptions_uc,
        sync_ics_subscriptions_uc=sync_ics_subscriptions_uc,
    )
    execute_assisgo_turn_uc = ExecuteAssisGoTurnUseCase(
        uow_factory=_uow_factory,
        ai_service=ai_service,
        context_builder=assisgo_context_builder,
        tool_registry=assisgo_tool_registry,
        event_bus=event_bus,
    )
    confirm_assisgo_op_uc = ConfirmAssistantOpUseCase(
        uow_factory=_uow_factory,
        tool_registry=assisgo_tool_registry,
        event_bus=event_bus,
    )
    try:
        from nexora.infrastructure.configuration.snapshots import (
            build_daily_load_settings_snapshot,
        )

        recovered_ops = confirm_assisgo_op_uc.recover_interrupted_operations(
            daily_load=build_daily_load_settings_snapshot(config),
            timezone_name=config.locale.timezone,
            startup=True,
        )
        if recovered_ops:
            logger.warning(
                "Recuperadas %d operación(es) AssisGo interrumpidas en estado 'executing' tras cierre previo.",
                len(recovered_ops),
            )
    except Exception as exc:
        logger.warning("No se pudo ejecutar la recuperación inicial de operaciones AssisGo: %s", exc)
    manage_assisgo_convs_uc = ManageAssisGoConversationsUseCase(
        uow_factory=_uow_factory,
        document_condenser=doc_condenser,
        ocr_adapter=ocr_adapter,
        attachments_root=paths.attachments_dir / "assisgo",
    )
    assisgo_vm = AssisGoViewModel(
        execute_turn_uc=execute_assisgo_turn_uc,
        confirm_op_uc=confirm_assisgo_op_uc,
        manage_convs_uc=manage_assisgo_convs_uc,
        ai_service=ai_service,
        config_getter=_get_live_config,
        router=router,
        shell_vm=shell_vm,
        notifier=notifier,
        worker_pool=worker_pool,
    )
    intelligence_vm.aiConfigChanged.connect(assisgo_vm.refreshAiState)

    reminder_scheduler = LocalReminderScheduler(
        config_getter=_get_live_config,
        query_calendar_uc=query_calendar_uc,
        manage_activities_uc=manage_activities_uc,
    )

    def _on_reminder_notify(
        title: str,
        msg: str,
        _etype: str,
        _eid: int,
        _key: str,
    ) -> None:
        notifier.notify(title, msg, NotificationLevel.INFO)

    reminder_scheduler.reminderTriggered.connect(_on_reminder_notify)
    reminder_scheduler.reminderTriggered.connect(assisgo_vm.register_incoming_reminder)
    reminder_scheduler.start()

    def _on_notifications_updated(_evt: Any) -> None:
        shell_vm.notify_tray_settings_changed()

    event_bus.subscribe("settings.notifications_updated", _on_notifications_updated)

    container = AppContainer(
        paths=paths,
        config_manager=config_manager,
        config=config,
        engine=engine,
        session_factory=session_factory,
        event_bus=event_bus,
        qt_event_bridge=qt_event_bridge,
        notifier=notifier,
        credential_store=credential_store,
        local_sidecar=local_sidecar,
        ai_service=ai_service,
        reminder_scheduler=reminder_scheduler,
        worker_pool=worker_pool,
        theme_controller=theme_controller,
        router=router,
        shell_vm=shell_vm,
        dashboard_vm=dashboard_vm,
        settings_vm=settings_vm,
        planner_import_vm=planner_import_vm,
        planner_builder_vm=planner_builder_vm,
        my_schedule_vm=my_schedule_vm,
        calendar_vm=calendar_vm,
        tasks_vm=tasks_vm,
        intelligence_vm=intelligence_vm,
        sync_vm=sync_vm,
        assisgo_vm=assisgo_vm,
        import_offer_uc=import_offer_uc,
        historical_match_uc=historical_match_uc,
        validate_match_uc=validate_match_uc,
        resolve_ambiguity_uc=resolve_ambiguity_uc,
        generate_schedules_uc=generate_schedules_uc,
        save_schedule_uc=save_schedule_uc,
        edit_schedule_uc=edit_schedule_uc,
        export_schedule_pdf_uc=export_schedule_pdf_uc,
        import_schedule_pdf_uc=import_schedule_pdf_uc,
        manage_calendar_events_uc=manage_calendar_events_uc,
        import_ics_uc=import_ics_uc,
        manage_daily_capacity_uc=manage_daily_capacity_uc,
        query_calendar_uc=query_calendar_uc,
        manage_activities_uc=manage_activities_uc,
        generate_plan_uc=generate_plan_uc,
        reorganize_plan_uc=reorganize_plan_uc,
        export_plan_pdf_uc=export_plan_pdf_uc,
        evaluate_recommendations_uc=evaluate_recommendations_uc,
        productivity_analytics_uc=productivity_analytics_uc,
        simulation_service=simulation_service,
        manage_ics_subscriptions_uc=manage_ics_subscriptions_uc,
        sync_ics_subscriptions_uc=sync_ics_subscriptions_uc,
        export_ics_uc=export_ics_uc,
        execute_assisgo_turn_uc=execute_assisgo_turn_uc,
        confirm_assisgo_op_uc=confirm_assisgo_op_uc,
        manage_assisgo_convs_uc=manage_assisgo_convs_uc,
        ephemeral_root=ephemeral_root,
    )
    container_ref.append(weakref.ref(container))

    def _release_wiring() -> None:
        container_ref.clear()
        event_bus.unsubscribe("settings.notifications_updated", _on_notifications_updated)
        if shiboken6.isValid(intelligence_vm):
            with contextlib.suppress(RuntimeError, TypeError):
                intelligence_vm.recommendationActionRequested.disconnect(_on_rec_action)
            with contextlib.suppress(RuntimeError, TypeError):
                intelligence_vm.aiConfigChanged.disconnect(assisgo_vm.refreshAiState)
        if shiboken6.isValid(reminder_scheduler):
            with contextlib.suppress(RuntimeError, TypeError):
                reminder_scheduler.reminderTriggered.disconnect(_on_reminder_notify)
            with contextlib.suppress(RuntimeError, TypeError):
                reminder_scheduler.reminderTriggered.disconnect(
                    assisgo_vm.register_incoming_reminder
                )
        app_inst = QGuiApplication.instance()
        if isinstance(app_inst, QGuiApplication) and shiboken6.isValid(theme_controller):
            style_hints = app_inst.styleHints()
            if style_hints is not None:
                with contextlib.suppress(RuntimeError, TypeError):
                    style_hints.colorSchemeChanged.disconnect(
                        theme_controller._on_system_scheme_changed
                    )

    container._cleanup_hooks.append(_release_wiring)
    return container


def wire_qml_engine(engine: QQmlApplicationEngine, container: AppContainer) -> None:
    """Registra fuentes embebidas (estricto), rutas QML, inyecta ViewModels y carga Main.qml."""
    app_inst = QGuiApplication.instance()
    if isinstance(app_inst, QGuiApplication):
        app_inst.styleHints().setWheelScrollLines(8)
    load_embedded_fonts(container.paths.fonts_dir, strict=True)

    qml_dir = container.paths.qml_dir
    engine.addImportPath(str(qml_dir))
    ctx = engine.rootContext()
    ctx.setContextProperty("themeController", container.theme_controller)
    ctx.setContextProperty("appRouter", container.router)
    ctx.setContextProperty("appShell", container.shell_vm)
    ctx.setContextProperty("dashboardVm", container.dashboard_vm)
    ctx.setContextProperty("settingsVm", container.settings_vm)
    ctx.setContextProperty("plannerImportVm", container.planner_import_vm)
    ctx.setContextProperty("plannerBuilderVm", container.planner_builder_vm)
    ctx.setContextProperty("myScheduleVm", container.my_schedule_vm)
    ctx.setContextProperty("calendarVm", container.calendar_vm)
    ctx.setContextProperty("tasksVm", container.tasks_vm)
    ctx.setContextProperty("intelligenceVm", container.intelligence_vm)
    ctx.setContextProperty("syncVm", container.sync_vm)
    ctx.setContextProperty("assisgoVm", container.assisgo_vm)

    main_qml = qml_dir / "Main.qml"
    engine.load(str(main_qml))

    if container.config_manager.recovery_warning:
        container.notifier.notify(
            "Configuración recuperada",
            container.config_manager.recovery_warning,
            NotificationLevel.WARNING,
        )
    if container.is_ephemeral:
        container.notifier.notify(
            "Modo desarrollador (sin persistencia)",
            "Sesión efímera aislada: los cambios se descartarán al cerrar NEXORA.",
            NotificationLevel.INFO,
        )


def teardown_qml_engine(engine: QQmlApplicationEngine | None) -> None:
    """Destruye de forma determinista e idempotente el arbol QML y `QQmlApplicationEngine`.

    Oculta y destruye las ventanas raiz sin invocar `close()` (evitando interceptaciones de
    `onClosing` o alteraciones de geometria), limpia el cache de componentes, encola
    `deleteLater()` y despacha explicitamente `QEvent.Type.DeferredDelete` para garantizar
    que el motor QML quede liberado en C++ antes de apagar o recolectar el `AppContainer`.
    """
    if engine is None or not shiboken6.isValid(engine):
        return

    for obj in list(engine.rootObjects()):
        if shiboken6.isValid(obj):
            if isinstance(obj, QWindow):
                obj.hide()
            obj.deleteLater()

    engine.clearComponentCache()
    engine.deleteLater()

    app_inst = QCoreApplication.instance()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if app_inst is not None:
        app_inst.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
