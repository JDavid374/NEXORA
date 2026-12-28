"""Esquema Pydantic v2 de `nexora_config.json` (sin credenciales sensibles)."""

from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nexora.domain.enums.domain_enums import (
    AIMode,
    CloudAIProvider,
    GroupZone,
    LocalRamProfile,
    ModuleId,
    TaskCategory,
    TaskPriority,
    ThemeMode,
    UiDensity,
)

CURRENT_SCHEMA_VERSION = 1

_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_VALID_DAYS = frozenset(
    {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
)


def _validate_hhmm(value: str, *, min_hour: int = 0, max_hour: int = 23) -> str:
    match = _HHMM_RE.match(value)
    if not match:
        raise ValueError(f"Formato de hora invalido (esperado HH:MM): {value!r}")
    hour = int(match.group(1))
    if not (min_hour <= hour <= max_hour):
        raise ValueError(
            f"Hora fuera de rango permitido ({min_hour:02d}:00-{max_hour:02d}:59): {value!r}"
        )
    return value


class _StrictSection(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class TimeWindowConfig(_StrictSection):
    start: str = "08:00"
    end: str = "12:00"

    @field_validator("start", "end")
    @classmethod
    def validate_time(cls, v: str) -> str:
        return _validate_hhmm(v, min_hour=5, max_hour=23)

    @model_validator(mode="after")
    def validate_order(self) -> TimeWindowConfig:
        if self.start >= self.end:
            raise ValueError("La hora de inicio debe ser menor a la hora de fin")
        return self


class MarginRangeConfig(_StrictSection):
    min: int = Field(ge=0, le=60)
    max: int = Field(ge=0, le=60)

    @model_validator(mode="after")
    def validate_bounds(self) -> MarginRangeConfig:
        if self.min > self.max:
            raise ValueError("El margen minimo no puede superar al maximo")
        return self


class SafetyMarginsConfig(_StrictSection):
    over_21_days: MarginRangeConfig = Field(
        default_factory=lambda: MarginRangeConfig(min=7, max=14)
    )
    days_8_to_21: MarginRangeConfig = Field(
        default_factory=lambda: MarginRangeConfig(min=3, max=7)
    )
    days_3_to_7: MarginRangeConfig = Field(
        default_factory=lambda: MarginRangeConfig(min=1, max=2)
    )
    days_1_to_2: MarginRangeConfig = Field(
        default_factory=lambda: MarginRangeConfig(min=0, max=1)
    )
    same_day: MarginRangeConfig = Field(default_factory=lambda: MarginRangeConfig(min=0, max=0))


class AppearanceConfig(_StrictSection):
    theme: ThemeMode = ThemeMode.SYSTEM
    reduced_motion: bool = False
    ui_density: UiDensity = UiDensity.COMFORTABLE
    accent_override: str | None = None

    @field_validator("accent_override")
    @classmethod
    def validate_accent(cls, v: str | None) -> str | None:
        if v is not None and not _HEX_COLOR_RE.match(v):
            raise ValueError(f"Color hexadecimal invalido: {v!r}")
        return v


class WindowConfig(_StrictSection):
    width: int = Field(default=1440, ge=960, le=7680)
    height: int = Field(default=900, ge=600, le=4320)
    x: int | None = None
    y: int | None = None
    maximized: bool = True
    sidebar_collapsed: bool = False
    assisgo_drawer_open: bool = False
    last_module: ModuleId = ModuleId.DASHBOARD


class LocaleConfig(_StrictSection):
    language: str = "es-CO"
    date_format: str = "DD/MM/YYYY"
    time_format: str = "24h"
    first_day_of_week: str = "sunday"
    timezone: str = "America/Bogota"

    @field_validator("time_format")
    @classmethod
    def validate_time_format(cls, v: str) -> str:
        if v not in {"24h", "12h"}:
            raise ValueError("time_format debe ser '24h' o '12h'")
        return v

    @field_validator("first_day_of_week")
    @classmethod
    def validate_first_day(cls, v: str) -> str:
        if v not in _VALID_DAYS:
            raise ValueError(f"Dia invalido: {v!r}")
        return v

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Zona horaria IANA invalida: {v!r}") from exc
        return v


class PlannerConfig(_StrictSection):
    preferred_start: str = "06:00"
    preferred_end: str = "20:00"
    allowed_days: list[str] = Field(
        default_factory=lambda: [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
        ]
    )
    allow_saturdays: bool = True
    avoid_saturdays_weight: int = Field(default=60, ge=0, le=100)
    rest_days: list[str] = Field(default_factory=lambda: ["sunday"])
    min_gap_between_classes_minutes: int = Field(default=0, ge=0, le=180)
    campus_transition_buffer_minutes: int = Field(default=30, ge=0, le=180)
    prefer_compact_schedule: bool = True
    preferred_attendance_days: int = Field(default=5, ge=1, le=7)
    exclude_regional_groups_by_default: bool = True
    exclude_admin_groups_by_default: bool = True
    default_campus_zone: GroupZone = GroupZone.CAMPUS

    @model_validator(mode="before")
    @classmethod
    def strip_deprecated_fields(cls, data: object) -> object:
        if isinstance(data, dict) and "group_upc08_upc09_same_day" in data:
            cleaned = dict(data)
            cleaned.pop("group_upc08_upc09_same_day", None)
            return cleaned
        return data

    @field_validator("preferred_start", "preferred_end")
    @classmethod
    def validate_hours(cls, v: str) -> str:
        return _validate_hhmm(v, min_hour=5, max_hour=23)

    @field_validator("allowed_days", "rest_days")
    @classmethod
    def validate_days(cls, v: list[str]) -> list[str]:
        for day in v:
            if day not in _VALID_DAYS:
                raise ValueError(f"Dia de semana invalido: {day!r}")
        return v

    @model_validator(mode="after")
    def validate_range(self) -> PlannerConfig:
        if self.preferred_start >= self.preferred_end:
            raise ValueError("preferred_start debe ser anterior a preferred_end")
        return self


class DailyLoadConfig(_StrictSection):
    max_daily_work_hours: float = Field(default=4.0, gt=0.0, le=16.0)
    max_daily_sessions: int = Field(default=4, ge=1, le=12)
    min_session_minutes: int = Field(default=30, ge=15, le=240)
    max_session_minutes: int = Field(default=120, ge=30, le=360)
    break_between_sessions_minutes: int = Field(default=15, ge=0, le=120)
    max_consecutive_sessions: int = Field(default=2, ge=1, le=6)
    reserved_free_buffer_minutes: int = Field(default=60, ge=0, le=360)
    preferred_study_windows: list[TimeWindowConfig] = Field(
        default_factory=lambda: [
            TimeWindowConfig(start="08:00", end="12:00"),
            TimeWindowConfig(start="14:00", end="18:00"),
        ]
    )

    @model_validator(mode="after")
    def validate_durations(self) -> DailyLoadConfig:
        if self.min_session_minutes > self.max_session_minutes:
            raise ValueError("min_session_minutes no puede superar max_session_minutes")
        return self


class TasksConfig(_StrictSection):
    default_priority: TaskPriority = TaskPriority.NORMAL
    default_category: TaskCategory = TaskCategory.TALLER
    default_session_duration_minutes: int = Field(default=90, ge=15, le=360)
    auto_start_on_first_session: bool = True
    default_view: str = "list"
    safety_margins_days: SafetyMarginsConfig = Field(default_factory=SafetyMarginsConfig)
    pdf_export_default_dir: str | None = None

    @field_validator("default_view")
    @classmethod
    def validate_view(cls, v: str) -> str:
        if v not in {"list", "kanban"}:
            raise ValueError("default_view debe ser 'list' o 'kanban'")
        return v


class NotificationsConfig(_StrictSection):
    enabled: bool = True
    default_reminder_minutes: int = Field(default=5, ge=0, le=1440)
    session_reminders_enabled: bool = True
    deadline_reminders_enabled: bool = True
    deadline_advance_hours: int = Field(default=24, ge=1, le=168)
    desktop_sound_enabled: bool = True
    minimize_to_tray_on_close: bool = True
    start_with_windows: bool = False
    desktop_reminders_enabled: bool = True
    reminder_lead_minutes: int = Field(default=15, ge=1, le=120)
    notifications_paused: bool = False


class SyncConfig(_StrictSection):
    auto_sync_enabled: bool = True
    auto_sync_interval_minutes: int = Field(default=30, ge=5, le=1440)
    sync_classes: bool = True
    sync_work_sessions: bool = True
    sync_deadlines: bool = True

    @model_validator(mode="before")
    @classmethod
    def strip_deprecated_oauth_fields(cls, data: object) -> object:
        """Descarta claves heredadas del enfoque OAuth antiguo sin romper `nexora_config.json`."""
        if not isinstance(data, dict):
            return data
        deprecated = (
            "google_calendar_enabled",
            "google_calendar_id",
            "auth_mode",
            "selected_target_calendar_id",
            "read_external_calendar_ids",
            "conflict_policy",
        )
        if any(k in data for k in deprecated):
            cleaned = dict(data)
            for k in deprecated:
                cleaned.pop(k, None)
            return cleaned
        return data


class IntelligenceConfig(_StrictSection):
    """Configuracion consolidada de Intelligence e IA (3 modos mutuamente excluyentes)."""

    mode: AIMode = AIMode.DISABLED
    usage_notice_acknowledged: bool = False
    local_ram_profile: LocalRamProfile = LocalRamProfile.AUTO
    local_idle_shutdown_seconds: int = Field(default=180, ge=30, le=3600)
    cloud_provider: CloudAIProvider = CloudAIProvider.GEMINI
    cloud_connection_name: str = ""
    cloud_model: str = "gemini-2.5-flash"
    cloud_custom_base_url: str | None = None
    custom_system_prompt: str = Field(default="", max_length=4000)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    monthly_token_limit: int = Field(default=500_000, ge=1_000, le=50_000_000)
    proactive_recommendations_enabled: bool = True
    assisgo_require_write_confirmation: bool = True

    @property
    def ai_enabled(self) -> bool:
        return self.mode != AIMode.DISABLED

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_intelligence_fields(cls, data: object) -> object:
        """Migra de forma transparente claves heredadas de Fase 0 (ai_enabled/provider/model/base_url)."""
        if not isinstance(data, dict):
            return data
        cleaned = dict(data)
        legacy_enabled = cleaned.pop("ai_enabled", None)
        legacy_provider = cleaned.pop("provider", None)
        legacy_model = cleaned.pop("model", None)
        legacy_base_url = cleaned.pop("base_url", None)

        if "mode" not in cleaned and legacy_enabled is not None:
            cleaned["mode"] = AIMode.CLOUD.value if bool(legacy_enabled) else AIMode.DISABLED.value
        if "cloud_provider" not in cleaned and legacy_provider is not None:
            lp = str(legacy_provider).strip().lower()
            if lp == "gemini":
                cleaned["cloud_provider"] = CloudAIProvider.GEMINI.value
            elif lp in {"openai", "groq", "openrouter", "custom"}:
                cleaned["cloud_provider"] = lp
            else:
                cleaned["cloud_provider"] = CloudAIProvider.CUSTOM.value if legacy_base_url else CloudAIProvider.OPENAI.value
        if "cloud_model" not in cleaned and isinstance(legacy_model, str) and legacy_model.strip():
            cleaned["cloud_model"] = legacy_model.strip()
        if "cloud_custom_base_url" not in cleaned and legacy_base_url is not None:
            cleaned["cloud_custom_base_url"] = legacy_base_url
        return cleaned

    @field_validator("cloud_custom_base_url")
    @classmethod
    def validate_custom_base_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        clean = v.strip().rstrip("/")
        if not clean:
            return None
        low = clean.lower()
        is_local = low.startswith("http://127.0.0.1") or low.startswith("http://localhost")
        if not (low.startswith("https://") or is_local):
            raise ValueError(
                "La URL personalizada debe usar https:// (http:// solo está permitido para 127.0.0.1/localhost)."
            )
        if "?" in clean:
            raise ValueError(
                "La URL base de IA no debe incluir parámetros query (?key= prohibido por seguridad)."
            )
        return clean


class TutorialsConfig(_StrictSection):
    """Estado de tutoriales y sub-tutoriales interactivos (false = pendiente, true = completado)."""

    dashboard: bool = False
    planner: bool = False
    planner_historical: bool = False
    planner_builder: bool = False
    planner_results: bool = False
    tasks: bool = False
    tasks_plan: bool = False
    sync: bool = False
    intelligence: bool = False
    settings: bool = False
    assisgo: bool = False


class UpdatesConfig(_StrictSection):
    """Preferencias de actualizacion desde GitHub Releases (desktop-v*)."""

    auto_check_enabled: bool = True
    check_interval_days: int = Field(default=7, ge=1, le=90)
    last_check_utc: str | None = None
    skipped_version: str | None = None


class NexoraConfig(_StrictSection):
    """Modelo raiz de `nexora_config.json`."""

    schema_version: int = Field(default=CURRENT_SCHEMA_VERSION, ge=1)
    appearance: AppearanceConfig = Field(default_factory=AppearanceConfig)
    window: WindowConfig = Field(default_factory=WindowConfig)
    locale: LocaleConfig = Field(default_factory=LocaleConfig)
    planner: PlannerConfig = Field(default_factory=PlannerConfig)
    daily_load: DailyLoadConfig = Field(default_factory=DailyLoadConfig)
    tasks: TasksConfig = Field(default_factory=TasksConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    sync: SyncConfig = Field(default_factory=SyncConfig)
    intelligence: IntelligenceConfig = Field(default_factory=IntelligenceConfig)
    tutorials: TutorialsConfig = Field(default_factory=TutorialsConfig)
    updates: UpdatesConfig = Field(default_factory=UpdatesConfig)
