"""Pruebas unitarias de Fase 7 (NEXORA AssisGo): ToolRegistry, ContextBuilder, Eco JSON y adjuntos."""

from __future__ import annotations

import ast
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from nexora.application.dto.calendar_dto import DailyLoadSettingsSnapshot
from nexora.application.services.assisgo_context_builder import AssisGoContextBuilder
from nexora.application.services.assisgo_tool_registry import AssisGoToolRegistry
from nexora.application.use_cases.assisgo.execute_assisgo_turn import parse_eco_json_tool_call
from nexora.application.use_cases.assisgo.manage_conversations import (
    ManageAssisGoConversationsUseCase,
)
from nexora.bootstrap import build_app_container
from nexora.domain.entities.assisgo import (
    AssisGoContextRef,
    Conversacion,
    MensajeConversacion,
)
from nexora.domain.enums.domain_enums import AssisGoMessageRole, AssisGoToolPermission
from nexora.domain.exceptions.errors import DomainValidationError


def test_assisgo_tool_registry_has_all_23_spec_tools_and_zero_sql_imports(
    tmp_path: Path,
) -> None:
    """Verifica el catalogo completo (12 lectura + 11 escritura) y aislamiento de BD."""
    registry_file = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "nexora"
        / "application"
        / "services"
        / "assisgo_tool_registry.py"
    )
    tree = ast.parse(registry_file.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(("sqlalchemy", "sqlite3", "nexora.infrastructure")), (
                f"AssisGoToolRegistry no puede importar {node.module}"
            )

    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        registry: AssisGoToolRegistry = container.execute_assisgo_turn_uc._tool_registry
        names = set(registry.list_tool_names())
        expected_read = {
            "get_current_datetime",
            "search_calendar_events",
            "list_activities",
            "get_activity_details",
            "get_development_plan",
            "get_pending_activities",
            "get_upcoming_deadlines",
            "get_schedule_summary",
            "get_free_slots",
            "get_daily_load_status",
            "get_sync_status",
            "explain_recommendation",
        }
        expected_write = {
            "prepare_create_activity",
            "prepare_edit_activity",
            "prepare_complete_activity",
            "prepare_create_reminder_event",
            "prepare_edit_event",
            "prepare_delete_event",
            "prepare_development_plan",
            "prepare_plan_reorganization",
            "prepare_schedule_simulation",
            "prepare_calendar_sync",
            "prepare_session_reschedule",
        }
        assert expected_read.issubset(names)
        assert expected_write.issubset(names)
        assert len(names) == 23

        for rname in expected_read:
            defn = registry.get_definition(rname)
            assert defn is not None and defn.permission == AssisGoToolPermission.READ
        for wname in expected_write:
            defn = registry.get_definition(wname)
            assert defn is not None and defn.permission == AssisGoToolPermission.WRITE

        schemas = registry.get_openai_tools_schema()
        assert len(schemas) == 23
        assert all(s["type"] == "function" and "name" in s["function"] for s in schemas)

        # Resolucion temporal determinista
        ref_dt = datetime(2026, 12, 21, 15, 30, tzinfo=ZoneInfo("America/Bogota"))
        dt_res = registry.execute_read_tool(
            "get_current_datetime",
            {},
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            reference_now=ref_dt,
        )
        assert dt_res["fecha_iso"] == "2026-12-21"
        assert dt_res["hora_local"] == "15:30"
        assert dt_res["dia_semana"] == "lunes"
        assert len(dt_res["proximos_7_dias"]) == 7
    finally:
        container.shutdown()


def test_parse_eco_json_tool_call_validates_strict_pydantic_envelope() -> None:
    """Fallback JSON estructurado para perfil Eco 0.5B acepta formato valido y rechaza ruido."""
    valid_raw = '```json\n{"tool_call": {"name": "get_current_datetime", "arguments": {}}}\n```'
    parsed = parse_eco_json_tool_call(valid_raw)
    assert parsed is not None
    assert parsed.name == "get_current_datetime"
    assert parsed.arguments_json == "{}"

    plain_text = "Hola, hoy tienes 2 actividades pendientes."
    assert parse_eco_json_tool_call(plain_text) is None

    invalid_args = '{"tool_call": {"name": "a", "arguments": "no_es_dict"}}'
    assert parse_eco_json_tool_call(invalid_args) is None


def test_context_builder_injects_implicit_context_ref_and_compresses_old_turns(
    tmp_path: Path,
) -> None:
    """Verifica que context_ref solo entra en el system prompt y los turnos viejos se comprimen."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        from nexora.application.dto.tasks_dto import CreateActivityCommand

        act = container.manage_activities_uc.create_activity(
            CreateActivityCommand(
                nombre="Taller de Probabilidad",
                fecha_entrega=date(2026, 12, 26),
                objetivos="Resolver ejercicios de Bayes",
            )
        )
        assert act.id is not None

        builder: AssisGoContextBuilder = container.execute_assisgo_turn_uc._context_builder
        conv = Conversacion(id=1, usuario_id=1, titulo="Consulta")
        ctx_ref = AssisGoContextRef(
            entidad_tipo="actividad",
            entidad_id=act.id,
            titulo=act.nombre,
            horario_o_entrega="2026-12-26",
        )
        msgs = builder.build_messages(
            base_system_prompt="Prompt base de prueba",
            conversation=conv,
            recent_messages=[],
            user_message="¿Qué objetivos tiene?",
            context_module="tasks",
            daily_load=DailyLoadSettingsSnapshot(),
            timezone_name="America/Bogota",
            context_ref=ctx_ref,
            eco_json_fallback=True,
            reference_now=datetime(2026, 12, 21, 10, 0, tzinfo=ZoneInfo("America/Bogota")),
        )
        assert msgs[0]["role"] == "system"
        assert "<implicit_notification_context>" in msgs[0]["content"]
        assert "Taller de Probabilidad" in msgs[0]["content"]
        assert "Resolver ejercicios de Bayes" in msgs[0]["content"]
        assert "tool_call" in msgs[0]["content"]
        # El mensaje del usuario permanece limpio
        assert msgs[-1] == {"role": "user", "content": "¿Qué objetivos tiene?"}

        # Compresion determinista de historial largo (>12 mensajes)
        many_msgs = [
            MensajeConversacion(
                id=i,
                conversacion_id=1,
                rol=AssisGoMessageRole.USER if i % 2 == 0 else AssisGoMessageRole.ASSISTANT,
                contenido=f"Turno histórico número {i} sobre planificación académica.",
            )
            for i in range(1, 18)
        ]
        summary = builder.compress_older_messages("", many_msgs)
        assert "Turno histórico número 1" in summary
        assert len(summary) <= 1200
    finally:
        container.shutdown()


def test_attachment_extractor_accepts_documents_and_rejects_video_in_v13(
    tmp_path: Path,
) -> None:
    """Documentos/transcripciones se condensan; video queda explicitamente rechazado en v1.3."""
    container = build_app_container(
        config_dir_override=tmp_path / "cfg",
        data_dir_override=tmp_path / "data",
    )
    try:
        uc: ManageAssisGoConversationsUseCase = container.manage_assisgo_convs_uc

        txt_file = tmp_path / "guia_taller.txt"
        txt_file.write_text("Objetivo: Diseñar un modelo ER normalizado.", encoding="utf-8")
        att = uc.extract_attachment_context(txt_file)
        assert att.kind == "document"
        assert "modelo ER" in att.extracted_text

        srt_file = tmp_path / "clase.srt"
        srt_file.write_text("1\n00:00:01,000 --> 00:00:05,000\nRepaso de redes neuronales.", encoding="utf-8")
        att_srt = uc.extract_attachment_context(srt_file)
        assert att_srt.kind == "audio_transcript"
        assert "redes neuronales" in att_srt.extracted_text

        video_file = tmp_path / "grabacion.mp4"
        video_file.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        with pytest.raises(DomainValidationError, match="video"):
            uc.extract_attachment_context(video_file)
    finally:
        container.shutdown()
