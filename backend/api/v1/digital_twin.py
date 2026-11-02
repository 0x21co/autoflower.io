"""Digital Twin eines Grows (Spec §50–§52, §54)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from ai.digital_twin import CandidateGroup, DigitalTwinEffect, candidate_groups, learn_with_outcome
from api.deps import ContextDep, SessionDep
from devices.models import Device
from grow.models import Grow
from sensors.models import Sensor

router = APIRouter(prefix="/digital-twin", tags=["digital-twin"])

QUANTITY_LABELS = {"temperature": "Temperatur", "humidity": "Luftfeuchte", "vpd": "VPD"}
"""Verständliche Messgrößen-Namen fürs Frontend — spiegelt `SUPPORTED_QUANTITIES`."""


def _quantity_label(quantity: str) -> str:
    return QUANTITY_LABELS.get(quantity, quantity)


class EnvironmentOut(BaseModel):
    sensor_id: str
    name: str
    quantity: str
    value: float
    measured_at: datetime | None


class DeviceStateOut(BaseModel):
    device_id: str
    name: str
    type: str
    output: float | None
    power: bool | None
    changed_at: datetime | None


class EffectModelOut(BaseModel):
    id: str
    device_id: str
    device_name: str
    quantity: str
    quantity_label: str
    effect_per_output: float
    effect_per_10_output: float
    dispersion_per_output: float
    uncertainty_per_output: float
    uncertainty_per_10_output: float
    samples: int
    confidence: float
    window_from: datetime
    window_to: datetime
    computed_at: datetime
    method: str


class CandidateOut(BaseModel):
    """Gerät/Messgrößen-Paar mit Aktionen, aber noch unter der Mindestzahl.

    Grundlage für die Lernfortschrittsanzeige "3 von mindestens 4 Aktionen"
    (`ERFAHRUNG_UX_KONZEPT.md`, Abschnitt 4) statt einer pauschalen Mindestzahl ohne
    sichtbaren Fortschritt.
    """

    device_id: str
    device_name: str
    quantity: str
    quantity_label: str
    samples: int
    needed: int


class DigitalTwinOut(BaseModel):
    grow_id: str
    current_environment: list[EnvironmentOut]
    device_states: list[DeviceStateOut]
    models: list[EffectModelOut]
    candidates: list[CandidateOut]
    minimum_samples: int


def _model_out(model: DigitalTwinEffect, device_names: dict[str, str]) -> EffectModelOut:
    return EffectModelOut(
        id=model.id,
        device_id=model.device_id,
        device_name=device_names.get(model.device_id, model.device_id),
        quantity=model.quantity,
        quantity_label=_quantity_label(model.quantity),
        effect_per_output=round(model.effect_per_output, 6),
        effect_per_10_output=round(model.expected_delta(10.0), 4),
        dispersion_per_output=round(model.dispersion, 6),
        uncertainty_per_output=round(model.uncertainty, 6),
        uncertainty_per_10_output=round(model.expected_uncertainty(10.0), 4),
        samples=model.samples,
        confidence=model.confidence,
        window_from=model.window_from,
        window_to=model.window_to,
        computed_at=model.computed_at,
        method=model.method,
    )


def _candidate_out(group: CandidateGroup, device_names: dict[str, str]) -> CandidateOut:
    return CandidateOut(
        device_id=group.device_id,
        device_name=device_names.get(group.device_id, group.device_id),
        quantity=group.quantity,
        quantity_label=_quantity_label(group.quantity),
        samples=group.samples,
        needed=group.needed,
    )


async def _grow_or_404(session: SessionDep, grow_id: str) -> Grow:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    return grow


async def _snapshot(session: SessionDep, grow_id: str) -> DigitalTwinOut:
    from ai.digital_twin import MIN_MODEL_SAMPLES

    sensors = (
        await session.scalars(
            select(Sensor)
            .where(
                Sensor.grow_id == grow_id,
                Sensor.enabled.is_(True),
                Sensor.last_value.is_not(None),
            )
            .order_by(Sensor.name)
        )
    ).all()
    devices = (
        (
            await session.scalars(
                select(Device).where(Device.grow_id == grow_id).order_by(Device.name)
            )
        )
        .unique()
        .all()
    )
    models = (
        await session.scalars(
            select(DigitalTwinEffect)
            .where(DigitalTwinEffect.grow_id == grow_id)
            .order_by(DigitalTwinEffect.device_id, DigitalTwinEffect.quantity)
        )
    ).all()
    device_names = {device.id: device.name for device in devices}
    candidates = await candidate_groups(session, grow_id)
    return DigitalTwinOut(
        grow_id=grow_id,
        current_environment=[
            EnvironmentOut(
                sensor_id=sensor.id,
                name=sensor.name,
                quantity=sensor.sensor_type_id,
                value=float(sensor.last_value),
                measured_at=sensor.last_seen_at,
            )
            for sensor in sensors
            if sensor.last_value is not None
        ],
        device_states=[
            DeviceStateOut(
                device_id=device.id,
                name=device.name,
                type=device.type,
                output=device.state.output if device.state is not None else None,
                power=device.state.power if device.state is not None else None,
                changed_at=device.state.changed_at if device.state is not None else None,
            )
            for device in devices
        ],
        models=[_model_out(model, device_names) for model in models],
        candidates=[_candidate_out(group, device_names) for group in candidates],
        minimum_samples=MIN_MODEL_SAMPLES,
    )


@router.get("/{grow_id}", response_model=DigitalTwinOut, summary="Digital Twin")
async def get_digital_twin(session: SessionDep, grow_id: str) -> DigitalTwinOut:
    """Aktueller Zustand und gelernte historische Geräteantworten dieses Grows.

    Jede Erwartung nennt Stichproben, Unsicherheit, Zeitraum und Methode. Eine leere
    Modellliste bedeutet: noch keine vier vergleichbaren, bewerteten Aktionen.
    """
    await _grow_or_404(session, grow_id)
    return await _snapshot(session, grow_id)


class LearnResultOut(BaseModel):
    """Vorher-/Nachher-Ergebnis eines Lernlaufs statt nur des neuen Schnappschusses.

    Ohne diese Gegenüberstellung kann die Oberfläche nach "Jetzt neu lernen" nicht ehrlich
    sagen, ob sich überhaupt etwas verändert hat (`ERFAHRUNG_UX_KONZEPT.md`, Abschnitt 6).
    """

    twin: DigitalTwinOut
    new: list[str]
    changed: list[str]
    unchanged: list[str]
    removed: list[str]


def _outcome_labels(keys: list[tuple[str, str]], device_names: dict[str, str]) -> list[str]:
    return [
        f"{device_names.get(device_id, device_id)} – {_quantity_label(quantity)}"
        for device_id, quantity in keys
    ]


@router.post("/{grow_id}/learn", response_model=LearnResultOut, summary="Wirkung neu lernen")
async def learn_digital_twin(
    session: SessionDep, context: ContextDep, grow_id: str
) -> LearnResultOut:
    """Rechnet die strukturierte Grow-Memory aus dem bestehenden Audit Log neu.

    Liefert zusätzlich zum neuen Zustand, welche Modelle neu entstanden, sich verändert
    haben, unverändert blieben oder entfallen sind — normalerweise braucht es diesen Knopf
    nicht, weil derselbe Lauf automatisch nach jeder neu bewerteten Aktion geschieht.
    """
    await _grow_or_404(session, grow_id)
    outcome = await learn_with_outcome(session, grow_id=grow_id, now=context.clock.now())
    devices = (
        (await session.scalars(select(Device).where(Device.grow_id == grow_id))).unique().all()
    )
    device_names = {device.id: device.name for device in devices}
    twin = await _snapshot(session, grow_id)
    return LearnResultOut(
        twin=twin,
        new=_outcome_labels(outcome.new, device_names),
        changed=_outcome_labels(outcome.changed, device_names),
        unchanged=_outcome_labels(outcome.unchanged, device_names),
        removed=_outcome_labels(outcome.removed, device_names),
    )
