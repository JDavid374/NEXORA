"""Pruebas unitarias e integracion de Auditoria 3: RRULE (A3-07), ICS (A3-06), Backup ZIP (A3-08) y OCR (A3-11)."""

from __future__ import annotations

import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from nexora.application.dto.calendar_dto import ImportIcsCommand
from nexora.application.dto.tasks_dto import AddAttachmentCommand, CreateActivityCommand
from nexora.bootstrap import build_app_container
from nexora.domain.entities.calendar import EventoCalendario
from nexora.domain.enums.domain_enums import (
    AttachmentStorageMode,
    CalendarEventType,
    TaskCategory,
    TaskPriority,
)
from nexora.domain.exceptions.errors import DomainValidationError, PersistenceError
from nexora.domain.services.rrule_expander import expand_calendar_events, validate_rrule
from nexora.infrastructure.persistence.database.backup_archive import (
    create_integral_backup_zip,
    restore_integral_backup_zip,
    verify_backup_archive,
)
from nexora.infrastructure.tasks.activity_document_extractor import OfflineActivityDocumentExtractor

BOGOTA = ZoneInfo("America/Bogota")


def _utc(y: int, m: int, d: int, hh: int, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=BOGOTA).astimezone(UTC)


# --- A3-07: Semantica estricta de RRULE ---


def test_rrule_monthly_day_31_omits_shorter_months_and_bymonthday_minus_1_hits_month_end() -> None:
    ev_31 = EventoCalendario(
        id=1,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Cierre día 31",
        inicio_utc=_utc(2026, 1, 31, 9, 0),
        fin_utc=_utc(2026, 1, 31, 10, 0),
        recurrencia_rrule="FREQ=MONTHLY;COUNT=5",
    )
    occs_31 = expand_calendar_events([ev_31], date(2026, 1, 1), date(2026, 12, 31))
    assert [o.instance_date for o in occs_31] == [
        date(2026, 1, 31),
        date(2026, 3, 31),
        date(2026, 5, 31),
        date(2026, 7, 31),
        date(2026, 8, 31),
    ]

    ev_last = EventoCalendario(
        id=2,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Último día del mes",
        inicio_utc=_utc(2026, 1, 31, 9, 0),
        fin_utc=_utc(2026, 1, 31, 10, 0),
        recurrencia_rrule="FREQ=MONTHLY;BYMONTHDAY=-1;COUNT=4",
    )
    occs_last = expand_calendar_events([ev_last], date(2026, 1, 1), date(2026, 6, 30))
    assert [o.instance_date for o in occs_last] == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
        date(2026, 4, 30),
    ]


def test_rrule_monthly_byday_ordinals_interval_until_and_daily_long_horizon() -> None:
    # Segundo lunes y ultimo viernes de cada 2 meses
    ev_ord = EventoCalendario(
        id=3,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Comité mensual",
        inicio_utc=_utc(2026, 1, 1, 10, 0),
        fin_utc=_utc(2026, 1, 1, 11, 0),
        recurrencia_rrule="FREQ=MONTHLY;INTERVAL=2;BYDAY=2MO,-1FR;UNTIL=20260531",
    )
    occs = expand_calendar_events([ev_ord], date(2026, 1, 1), date(2026, 12, 31))
    assert [o.instance_date for o in occs] == [
        date(2026, 1, 12),  # 2do lunes ene
        date(2026, 1, 30),  # ultimo viernes ene
        date(2026, 3, 9),   # 2do lunes mar
        date(2026, 3, 27),  # ultimo viernes mar
        date(2026, 5, 11),  # 2do lunes may
        date(2026, 5, 29),  # ultimo viernes may
    ]

    # Horizonte largo (>2000 dias) sin truncamiento silencioso
    ev_long = EventoCalendario(
        id=4,
        usuario_id=1,
        tipo_evento=CalendarEventType.PERSONAL,
        titulo="Hábito diario",
        inicio_utc=_utc(2020, 1, 1, 7, 0),
        fin_utc=_utc(2020, 1, 1, 7, 30),
        recurrencia_rrule="FREQ=DAILY;INTERVAL=1",
    )
    occs_far = expand_calendar_events([ev_long], date(2028, 1, 1), date(2028, 1, 3))
    assert [o.instance_date for o in occs_far] == [
        date(2028, 1, 1),
        date(2028, 1, 2),
        date(2028, 1, 3),
    ]


@pytest.mark.parametrize(
    "bad_rrule",
    [
        "",
        "FREQ=HOURLY;COUNT=3",
        "FREQ=MONTHLY;BYSETPOS=1;BYDAY=MO",
        "FREQ=WEEKLY;COUNT=2;UNTIL=20261231",
        "FREQ=WEEKLY;BYDAY=2MO",
        "FREQ=DAILY;INTERVAL=0",
        "FREQ=DAILY;COUNT=-1",
        "FREQ=MONTHLY;BYMONTHDAY=0",
        "FREQ=MONTHLY;UNTIL=INVALID",
        "SIN_IGUAL",
    ],
)
def test_rrule_rejects_unsupported_or_invalid_rules_explicitly(bad_rrule: str) -> None:
    with pytest.raises(DomainValidationError):
        validate_rrule(bad_rrule)


# --- A3-06: Importacion ICS con RECURRENCE-ID y STATUS:CANCELLED ---


def test_ics_import_handles_recurrence_id_cancellations_and_idempotency(tmp_path: Path) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        ics_v1 = tmp_path / "serie_con_excepcion.ics"
        ics_v1.write_text(
            "\r\n".join(
                [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:-//NEXORA Audit3//ES",
                    "BEGIN:VEVENT",
                    "UID:audit3-series-1@nexora.local",
                    "SUMMARY:Seminario Semanal",
                    "DTSTART;TZID=America/Bogota:20261207T090000",
                    "DTEND;TZID=America/Bogota:20261207T100000",
                    "RRULE:FREQ=WEEKLY;COUNT=3",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:audit3-series-1@nexora.local",
                    "RECURRENCE-ID;TZID=America/Bogota:20261214T090000",
                    "SUMMARY:Seminario Semanal (Movido al Martes)",
                    "DTSTART;TZID=America/Bogota:20261215T150000",
                    "DTEND;TZID=America/Bogota:20261215T160000",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:audit3-single-cancel@nexora.local",
                    "SUMMARY:Charla que sera cancelada",
                    "DTSTART;TZID=America/Bogota:20261210T110000",
                    "DTEND;TZID=America/Bogota:20261210T120000",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                ]
            ),
            encoding="utf-8",
            newline="",
        )

        r1 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_v1))
        assert r1.created_count == 3

        # Re-importacion repetida debe ser 100% idempotente (0 creados nuevos, 0 duplicados)
        r2 = container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_v1))
        assert r2.created_count == 0
        assert r2.updated_count == 3

        with container.create_uow() as uow:
            evs = uow.calendar_repo.list_events()
        occs = expand_calendar_events(evs, date(2026, 12, 1), date(2026, 12, 31))
        sem_occs = [o for o in occs if "Seminario Semanal" in o.titulo]
        assert len(sem_occs) == 3
        # Lunes 7 (normal), Martes 15 (reprogramada desde lun 14), Lunes 21 (normal) — NO lunes 14
        assert sorted(o.inicio_local.date() for o in sem_occs) == [
            date(2026, 12, 7),
            date(2026, 12, 15),
            date(2026, 12, 21),
        ]

        # Ahora importar archivo con cancelacion de la instancia del 21 dic y cancelacion del evento unico
        ics_v2 = tmp_path / "cancelaciones.ics"
        ics_v2.write_text(
            "\r\n".join(
                [
                    "BEGIN:VCALENDAR",
                    "VERSION:2.0",
                    "PRODID:-//NEXORA Audit3//ES",
                    "BEGIN:VEVENT",
                    "UID:audit3-series-1@nexora.local",
                    "RECURRENCE-ID;TZID=America/Bogota:20261221T090000",
                    "STATUS:CANCELLED",
                    "SUMMARY:Seminario Semanal",
                    "DTSTART;TZID=America/Bogota:20261221T090000",
                    "DTEND;TZID=America/Bogota:20261221T100000",
                    "END:VEVENT",
                    "BEGIN:VEVENT",
                    "UID:audit3-single-cancel@nexora.local",
                    "STATUS:CANCELLED",
                    "SUMMARY:Charla que sera cancelada",
                    "DTSTART;TZID=America/Bogota:20261210T110000",
                    "DTEND;TZID=America/Bogota:20261210T120000",
                    "END:VEVENT",
                    "END:VCALENDAR",
                    "",
                ]
            ),
            encoding="utf-8",
            newline="",
        )
        container.import_ics_uc.execute(ImportIcsCommand(ics_path=ics_v2))

        with container.create_uow() as uow:
            evs_after = uow.calendar_repo.list_events()
        occs_after = expand_calendar_events(evs_after, date(2026, 12, 1), date(2026, 12, 31))
        assert not any("Charla que sera cancelada" in o.titulo for o in occs_after)
        sem_after = [o for o in occs_after if "Seminario Semanal" in o.titulo]
        assert sorted(o.inicio_local.date() for o in sem_after) == [
            date(2026, 12, 7),
            date(2026, 12, 15),
        ]
    finally:
        container.shutdown()


# --- A3-08: Respaldo integral ZIP (BD + adjuntos gestionados + SHA-256 + restauracion) ---


def test_integral_backup_zip_includes_managed_attachments_excludes_external_and_restores(
    tmp_path: Path,
) -> None:
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        managed_src = tmp_path / "guia_gestionada.txt"
        managed_src.write_text("Contenido crítico del enunciado gestionado.", encoding="utf-8")
        ext_src = tmp_path / "enlace_externo.txt"
        ext_src.write_text("Archivo enlazado externamente.", encoding="utf-8")

        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Actividad con Adjuntos Backup",
                objetivos="Probar respaldo y restauración",
                categoria=TaskCategory.PROYECTO,
                prioridad=TaskPriority.HIGH,
                fecha_entrega=date(2026, 12, 20),
                adjunto_inicial_path=managed_src,
                adjunto_inicial_modo=AttachmentStorageMode.COPIA_GESTIONADA,
            )
        )
        assert act.id is not None
        container.manage_activities_uc.add_attachment(
            AddAttachmentCommand(
                actividad_id=act.id,
                source_path=ext_src,
                modo=AttachmentStorageMode.ENLACE_EXTERNO,
            )
        )

        zip_path = container.paths.backups_dir / "integral_test.zip"
        res = create_integral_backup_zip(
            db_path=container.paths.db_file,
            attachments_dir=container.paths.attachments_dir,
            target_zip=zip_path,
            config_path=container.paths.config_file,
        )
        assert zip_path.exists()
        assert res.managed_attachments_count == 1
        assert res.external_links_not_copied_count == 1
        assert res.manifest["external_links_not_copied"][0]["respaldado"] is False

        verified = verify_backup_archive(zip_path)
        assert verified["database"]["sha256"] == res.db_sha256

        # Corrupcion de un adjunto en copia del ZIP debe ser detectada por verify_backup_archive
        tampered_zip = tmp_path / "tampered.zip"
        with zipfile.ZipFile(zip_path, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.startswith("attachments/"):
                    data = b"DATOS ALTERADOS"
                zout.writestr(item, data)
        with pytest.raises(PersistenceError, match="SHA-256"):
            verify_backup_archive(tampered_zip)

        # Restaurar en una ubicacion limpia y comprobar BD + archivo adjunto intactos
        restore_db = tmp_path / "restored" / "nexora.db"
        restore_att = tmp_path / "restored" / "attachments"
        restore_cfg = tmp_path / "restored" / "nexora_config.json"
        restore_integral_backup_zip(
            zip_path=zip_path,
            target_db_path=restore_db,
            target_attachments_dir=restore_att,
            target_config_path=restore_cfg,
        )
        assert restore_db.exists()
        assert restore_cfg.exists()
        restored_files = list(restore_att.rglob("*.txt"))
        assert len(restored_files) == 1
        assert restored_files[0].read_text(encoding="utf-8") == "Contenido crítico del enunciado gestionado."
    finally:
        container.shutdown()


# --- A3-11: Extraccion OCR opcional de imagenes ---


def test_activity_extractor_image_ocr_unavailable_vs_available_without_inventing_fields(
    tmp_path: Path,
) -> None:
    img_file = tmp_path / "captura_enunciado.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\nfakepng")

    class _NoOcr:
        def is_available(self) -> bool:
            return False

        def extract_image_text(self, _path: Path) -> str:
            return ""

    ext_no_ocr = OfflineActivityDocumentExtractor(ocr_adapter=_NoOcr())
    draft_no = ext_no_ocr.extract_from_file(img_file)
    assert draft_no.nombre == ""
    assert draft_no.objetivos == ""
    assert draft_no.categoria is None
    assert draft_no.fecha_entrega is None
    assert "OCR no disponible" in draft_no.notas_extraccion

    class _MockOcr:
        def is_available(self) -> bool:
            return True

        def extract_image_text(self, _path: Path) -> str:
            return (
                "Taller de Probabilidad Aplicada\n"
                "Resolver 10 ejercicios de Bayes\n"
                "Fecha entrega: 2026-12-19 Hora: 16:30\n"
                "Duración estimada: 2 horas\n"
            )

    ext_ok = OfflineActivityDocumentExtractor(ocr_adapter=_MockOcr())
    draft_ok = ext_ok.extract_from_file(img_file)
    assert draft_ok.nombre == "Taller de Probabilidad Aplicada"
    assert draft_ok.categoria == TaskCategory.TALLER
    assert draft_ok.fecha_entrega == date(2026, 12, 19)
    assert draft_ok.hora_entrega is not None and draft_ok.hora_entrega.strftime("%H:%M") == "16:30"
    assert draft_ok.tiempo_estimado_min == 120
