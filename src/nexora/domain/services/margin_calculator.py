"""Calculadora determinista de margenes de seguridad y fecha meta (Seccion 4.10.2)."""

from __future__ import annotations

from datetime import date, timedelta

from nexora.domain.entities.tasks import MarginCalculationResult, MarginPolicyTable


class MarginCalculator:
    """Separa estrictamente `fecha_entrega`, `margen_seguridad_dias` y `fecha_meta_planificacion`.

    Invariante: `fecha_entrega` NUNCA se altera; solo se ajusta `margen_seguridad_dias`
    y por tanto `fecha_meta_planificacion` interna.
    """

    def __init__(self, table: MarginPolicyTable | None = None) -> None:
        self._table = table or MarginPolicyTable()

    def calculate(
        self,
        *,
        fecha_entrega: date,
        today: date,
        override_margin_days: int | None = None,
    ) -> MarginCalculationResult:
        days_remaining = (fecha_entrega - today).days

        if days_remaining <= 0:
            return MarginCalculationResult(
                fecha_entrega=fecha_entrega,
                dias_restantes=days_remaining,
                margen_seguridad_dias=0,
                fecha_meta_planificacion=max(today, fecha_entrega),
                banda_aplicada="same_day",
                es_urgente=True,
                advertencia=(
                    "La entrega es hoy o ya venció; se planificará desarrollo inmediato viable."
                ),
            )

        if override_margin_days is not None:
            clamped = max(0, min(days_remaining, int(override_margin_days)))
            target = max(today, fecha_entrega - timedelta(days=clamped))
            return MarginCalculationResult(
                fecha_entrega=fecha_entrega,
                dias_restantes=days_remaining,
                margen_seguridad_dias=clamped,
                fecha_meta_planificacion=target,
                banda_aplicada="manual_override",
                es_urgente=days_remaining <= 2,
                advertencia=None,
            )

        if days_remaining > 21:
            band = self._table.over_21_days
            band_name = "over_21_days"
            suggested = (band.min_days + band.max_days) // 2
            urgent = False
            warn = None
        elif days_remaining >= 8:
            band = self._table.days_8_to_21
            band_name = "days_8_to_21"
            suggested = (band.min_days + band.max_days) // 2
            urgent = False
            warn = None
        elif days_remaining >= 3:
            band = self._table.days_3_to_7
            band_name = "days_3_to_7"
            suggested = max(band.min_days, min(band.max_days, days_remaining - 2))
            urgent = False
            warn = None
        else:
            band = self._table.days_1_to_2
            band_name = "days_1_to_2"
            suggested = min(band.min_days, days_remaining - 1) if days_remaining > 1 else 0
            urgent = True
            warn = "Entrega muy próxima (1–2 días): se priorizan huecos inmediatos."

        suggested = max(0, min(days_remaining, suggested))
        target_date = max(today, fecha_entrega - timedelta(days=suggested))
        return MarginCalculationResult(
            fecha_entrega=fecha_entrega,
            dias_restantes=days_remaining,
            margen_seguridad_dias=suggested,
            fecha_meta_planificacion=target_date,
            banda_aplicada=band_name,
            es_urgente=urgent,
            advertencia=warn,
        )

    def relax_margin_toward_deadline(
        self,
        current: MarginCalculationResult,
        *,
        today: date,
    ) -> MarginCalculationResult | None:
        """Reduce progresivamente `margen_seguridad_dias` acercando solo `fecha_meta_planificacion`."""
        if current.margen_seguridad_dias <= 0:
            return None
        next_margin = current.margen_seguridad_dias // 2
        if next_margin == current.margen_seguridad_dias:
            next_margin = current.margen_seguridad_dias - 1
        next_target = max(today, current.fecha_entrega - timedelta(days=next_margin))
        return MarginCalculationResult(
            fecha_entrega=current.fecha_entrega,
            dias_restantes=current.dias_restantes,
            margen_seguridad_dias=next_margin,
            fecha_meta_planificacion=next_target,
            banda_aplicada=f"{current.banda_aplicada}_relaxed",
            es_urgente=next_margin <= 1,
            advertencia=(
                f"Se redujo el margen de seguridad de {current.margen_seguridad_dias} a "
                f"{next_margin} día(s) para encontrar disponibilidad antes de la entrega real "
                f"({current.fecha_entrega.isoformat()})."
            ),
        )
