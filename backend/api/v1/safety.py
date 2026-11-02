"""Endpunkte für Sicherheitsgrenzen (Spec §34, §35, §36).

Die Grenzen gehören zum Grow, nicht in den Code. Hier werden sie gesetzt, gelesen und
geprüft — und der Zustand „keine Grenzen gesetzt" wird ausdrücklich gemeldet, statt
als unbedenklich durchzugehen.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from api.deps import ContextDep, SessionDep
from automation.safety import SafetyContext, SafetyLimits, SafetyPolicy, fail_safe_outputs
from grow.models import Grow
from sensors.models import Measurement

router = APIRouter(prefix="/safety", tags=["safety"])


class SafetyStatus(BaseModel):
    """Grenzen und ihr aktueller Zustand."""

    model_config = ConfigDict(extra="forbid")

    grow_id: str
    autonomy_level: int
    limits: SafetyLimits
    configured: bool
    """Ob überhaupt Grenzen gesetzt sind. `false` ist eine Warnung, kein Normalzustand:
    ein Grow ohne Grenzen läuft ungeschützt."""

    breach: str | None
    """Beschreibung einer überschrittenen Umgebungsgrenze, oder `null`."""

    temperature: float | None
    humidity: float | None
    newest_measurement_at: datetime | None
    fail_safe_outputs: dict[str, float]
    """Zustand, in den die erreichbaren Geräte beim Ausfall gehen (§36)."""


async def _status(grow: Grow, session: SessionDep, context: ContextDep) -> SafetyStatus:
    policy = SafetyPolicy.from_json(dict(grow.safety_limits))

    async def latest(sensor_type_id: str) -> float | None:
        value = await session.scalar(
            select(Measurement.value)
            .where(
                Measurement.grow_id == grow.id,
                Measurement.sensor_type_id == sensor_type_id,
                Measurement.quality > 0.0,
            )
            .order_by(Measurement.time.desc())
            .limit(1)
        )
        return float(value) if value is not None else None

    temperature = await latest("temperature")
    humidity = await latest("humidity")
    newest = await session.scalar(
        select(func.max(Measurement.time)).where(
            Measurement.grow_id == grow.id, Measurement.quality > 0.0
        )
    )

    breach = policy.environment_breach(
        SafetyContext(
            now=context.clock.now(),
            autonomy_level=grow.autonomy_level,
            temperature=temperature,
            humidity=humidity,
            newest_measurement_at=newest,
        )
    )
    return SafetyStatus(
        grow_id=grow.id,
        autonomy_level=grow.autonomy_level,
        limits=policy.limits,
        configured=bool(grow.safety_limits),
        breach=breach,
        temperature=temperature,
        humidity=humidity,
        newest_measurement_at=newest,
        fail_safe_outputs=fail_safe_outputs(policy.limits),
    )


@router.get("/{grow_id}", response_model=SafetyStatus, summary="Grenzen und Zustand")
async def get_safety(grow_id: str, session: SessionDep, context: ContextDep) -> SafetyStatus:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    return await _status(grow, session, context)


@router.put("/{grow_id}", response_model=SafetyStatus, summary="Grenzen setzen")
async def set_safety(
    grow_id: str, limits: SafetyLimits, session: SessionDep, context: ContextDep
) -> SafetyStatus:
    """Setzt die Grenzen eines Grows.

    Vollständig ersetzend, nicht teilweise: bei Sicherheitsgrenzen soll sichtbar sein,
    was gilt. Ein Teil-Update würde eine Grenze stehen lassen, die niemand mehr im Blick
    hat.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    grow.safety_limits = limits.model_dump(mode="json", exclude_defaults=True)
    await session.commit()
    return await _status(grow, session, context)


class FailSafeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = "manuell ausgeloest"


class FailSafeResult(BaseModel):
    grow_id: str
    applied: dict[str, float | None]
    lines: list[str]
    note: str


@router.post("/{grow_id}/fail-safe", response_model=FailSafeResult, summary="Fail-Safe auslösen")
async def trigger_fail_safe(
    grow_id: str, payload: FailSafeRequest, context: ContextDep
) -> FailSafeResult:
    """Bringt die erreichbaren Geräte in den definierten sicheren Zustand (§36).

    Zum Prüfen der Konfiguration — und als Notbremse.
    """
    from core.errors import NotFoundError

    try:
        results = await context.gateway.enter_fail_safe(grow_id, payload.reason)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error.message) from error

    return FailSafeResult(
        grow_id=grow_id,
        applied={result.device_id: result.applied for result in results},
        lines=[result.describe() for result in results],
        note=(
            "Wirkt nur auf Geraete, die der Hub erreicht. Faellt der Hub selbst aus, "
            "greift das lokale Fallback-Profil des Nodes (Spec §37)."
        ),
    )
