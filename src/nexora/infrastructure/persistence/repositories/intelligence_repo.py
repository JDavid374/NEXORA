"""Repositorio SQLAlchemy para Fase 5 (Intelligence: recomendaciones y uso de tokens IA)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexora.domain.entities.intelligence import Recomendacion
from nexora.domain.enums.domain_enums import (
    RecommendationCategory,
    RecommendationPriority,
    RecommendationStatus,
)
from nexora.domain.exceptions.errors import NexoraError as DomainError
from nexora.infrastructure.persistence.database.orm_models import (
    RecomendacionORM,
    UsoTokensIAORM,
    UsuarioORM,
)

_PRIORITY_RANK: dict[RecommendationPriority, int] = {
    RecommendationPriority.CRITICA: 0,
    RecommendationPriority.ALTA: 1,
    RecommendationPriority.MEDIA: 2,
    RecommendationPriority.BAJA: 3,
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _safe_json_loads(raw: str | None) -> dict[str, object]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _to_domain(row: RecomendacionORM) -> Recomendacion:
    try:
        categoria = RecommendationCategory(row.categoria)
    except ValueError:
        categoria = RecommendationCategory.REORGANIZAR_PLAN
    try:
        prioridad = RecommendationPriority(row.prioridad)
    except ValueError:
        prioridad = RecommendationPriority.MEDIA
    try:
        estado = RecommendationStatus(row.estado)
    except ValueError:
        estado = RecommendationStatus.ACTIVA
    return Recomendacion(
        id=row.id,
        clave_dedup=row.clave_dedup,
        categoria=categoria,
        prioridad=prioridad,
        titulo=row.titulo,
        explicacion=row.explicacion,
        motivo_estructurado=_safe_json_loads(row.motivo_estructurado_json),
        accion_sugerida=row.accion_sugerida,
        accion_tipo=row.accion_tipo,
        accion_payload=_safe_json_loads(row.accion_payload_json),
        estado=estado,
        enriquecida_con_ia=bool(row.enriquecida_con_ia),
        creada_en=row.creada_en,
        actualizada_en=row.actualizada_en,
    )


class IntelligenceRepository:
    """Gestiona recomendaciones proactivas y auditoria de consumo de tokens IA en SQLite."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_default_user_id(self) -> int:
        user = self._session.scalars(select(UsuarioORM).order_by(UsuarioORM.id.asc())).first()
        if user is not None:
            return user.id
        user = UsuarioORM(nombre="Estudiante NEXORA", zona_horaria="America/Bogota")
        self._session.add(user)
        self._session.flush()
        return user.id

    def list_recommendations(
        self,
        *,
        usuario_id: int | None = None,
        include_inactive: bool = False,
    ) -> list[Recomendacion]:
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        stmt = select(RecomendacionORM).where(RecomendacionORM.usuario_id == uid)
        if not include_inactive:
            stmt = stmt.where(RecomendacionORM.estado == RecommendationStatus.ACTIVA.value)
        rows = list(self._session.scalars(stmt).all())
        items = [_to_domain(row) for row in rows]
        items.sort(
            key=lambda rec: (
                0 if rec.estado == RecommendationStatus.ACTIVA else 1,
                _PRIORITY_RANK.get(rec.prioridad, 99),
                -(rec.id or 0),
            )
        )
        return items

    def get_recommendation(self, recommendation_id: int) -> Recomendacion | None:
        row = self._session.get(RecomendacionORM, recommendation_id)
        if row is None:
            return None
        return _to_domain(row)

    def sync_active_recommendations(
        self,
        candidates: Sequence[Recomendacion],
        *,
        usuario_id: int | None = None,
    ) -> list[Recomendacion]:
        """Sincroniza recomendaciones detectadas preservando descartadas/aplicadas y expirando resueltas."""
        uid = usuario_id if usuario_id is not None else self.get_default_user_id()
        existing_rows = list(
            self._session.scalars(
                select(RecomendacionORM).where(RecomendacionORM.usuario_id == uid)
            ).all()
        )
        by_key = {row.clave_dedup: row for row in existing_rows}
        seen_keys: set[str] = set()
        now = _utcnow()

        for cand in candidates:
            key = cand.clave_dedup.strip()[:160]
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            existing = by_key.get(key)
            motivo_json = json.dumps(cand.motivo_estructurado, ensure_ascii=False, sort_keys=True)
            payload_json = json.dumps(cand.accion_payload, ensure_ascii=False, sort_keys=True)

            if existing is None:
                row = RecomendacionORM(
                    usuario_id=uid,
                    clave_dedup=key,
                    categoria=cand.categoria.value,
                    prioridad=cand.prioridad.value,
                    titulo=cand.titulo[:220],
                    explicacion=cand.explicacion,
                    motivo_estructurado_json=motivo_json,
                    accion_sugerida=cand.accion_sugerida[:200],
                    accion_tipo=cand.accion_tipo[:48],
                    accion_payload_json=payload_json,
                    estado=RecommendationStatus.ACTIVA.value,
                    enriquecida_con_ia=bool(cand.enriquecida_con_ia),
                    creada_en=now,
                    actualizada_en=now,
                )
                self._session.add(row)
                by_key[key] = row
                continue

            # Si ya fue descartada o aplicada por el usuario, respetamos su decision.
            if existing.estado in (
                RecommendationStatus.DESCARTADA.value,
                RecommendationStatus.APLICADA.value,
            ):
                continue

            # Si estaba expirada y volvio a aparecer, la reactivamos.
            existing.categoria = cand.categoria.value
            existing.prioridad = cand.prioridad.value
            existing.titulo = cand.titulo[:220]
            existing.explicacion = cand.explicacion
            existing.motivo_estructurado_json = motivo_json
            existing.accion_sugerida = cand.accion_sugerida[:200]
            existing.accion_tipo = cand.accion_tipo[:48]
            existing.accion_payload_json = payload_json
            existing.estado = RecommendationStatus.ACTIVA.value
            if cand.enriquecida_con_ia:
                existing.enriquecida_con_ia = True
            existing.actualizada_en = now

        # Expirar recomendaciones activas cuya condicion ya se resolvio.
        for key, row in by_key.items():
            if key not in seen_keys and row.estado == RecommendationStatus.ACTIVA.value:
                row.estado = RecommendationStatus.EXPIRADA.value
                row.actualizada_en = now

        self._session.flush()
        return self.list_recommendations(usuario_id=uid, include_inactive=False)

    def set_recommendation_status(
        self,
        recommendation_id: int,
        status: RecommendationStatus,
    ) -> Recomendacion:
        row = self._session.get(RecomendacionORM, recommendation_id)
        if row is None:
            raise DomainError(f"No existe la recomendacion #{recommendation_id}.")
        row.estado = status.value
        row.actualizada_en = _utcnow()
        self._session.flush()
        return _to_domain(row)

    def record_token_usage(
        self,
        *,
        anio_mes: str,
        modo: str,
        proveedor: str,
        modelo: str,
        operacion: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> int:
        row = UsoTokensIAORM(
            anio_mes=anio_mes[:7],
            modo=modo[:24],
            proveedor=proveedor[:48],
            modelo=modelo[:120],
            operacion=operacion[:64],
            prompt_tokens=max(0, int(prompt_tokens)),
            completion_tokens=max(0, int(completion_tokens)),
            total_tokens=max(0, int(total_tokens)),
            registrado_at=_utcnow(),
        )
        self._session.add(row)
        self._session.flush()
        return row.id

    def get_monthly_token_usage(
        self,
        anio_mes: str,
        *,
        modo: str | None = None,
    ) -> tuple[int, int]:
        stmt = select(
            func.coalesce(func.sum(UsoTokensIAORM.total_tokens), 0),
            func.count(UsoTokensIAORM.id),
        ).where(UsoTokensIAORM.anio_mes == anio_mes[:7])
        if modo is not None:
            stmt = stmt.where(UsoTokensIAORM.modo == modo[:24])
        row = self._session.execute(stmt).one()
        return int(row[0] or 0), int(row[1] or 0)
