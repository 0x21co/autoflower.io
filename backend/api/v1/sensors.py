"""Sensor-Endpunkte (Spec §44, §7)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import MeasurementsDep, SessionDep
from api.history_guard import count_rows, refuse_if_history
from api.references import require_grow_zone_node
from sensors.metrics import TARGETABLE_METRICS, UNITS
from sensors.models import Sensor, SensorType

router = APIRouter(prefix="/sensors", tags=["sensors"])


class SensorTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    unit: str
    category: str
    default_interval_s: int
    min_value: float | None
    max_value: float | None
    precision: int
    is_builtin: bool
    plugin: str | None


class SensorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    sensor_type_id: str
    grow_id: str | None
    zone_id: str | None
    node_id: str | None
    external_key: str | None
    enabled: bool
    interval_s: int | None
    stale_after_s: int
    offset: float
    scale: float
    last_value: float | None
    last_seen_at: datetime | None


@router.get(
    "/types",
    response_model=list[SensorTypeOut],
    summary="Bekannte Sensor-Typen",
)
async def list_types(session: SessionDep, category: str | None = None) -> list[SensorType]:
    """Alle Sensor-Typen.

    Die Liste ist Datenbankinhalt, keine feste Aufzählung im Code — neue Typen kommen
    per Plugin dazu (Spec §7, §60).
    """
    query = select(SensorType).order_by(SensorType.category, SensorType.id)
    if category is not None:
        query = query.where(SensorType.category == category)
    return list((await session.scalars(query)).all())


class QuantityOut(BaseModel):
    """Eine Grösse, für die sich ein Zielbereich setzen lässt (WP-201)."""

    id: str
    unit: str
    derived: bool
    """Ob die Grösse **berechnet** wird statt gemessen.

    Der Unterschied zählt in der Oberfläche: eine berechnete Grösse braucht keinen eigenen
    Sensor, sondern die Grössen, aus denen sie entsteht — VPD zum Beispiel Temperatur und
    Feuchte in derselben Zone.
    """


@router.get(
    "/quantities",
    response_model=list[QuantityOut],
    summary="Grössen, für die ein Zielbereich möglich ist",
)
async def list_quantities(session: SessionDep) -> list[QuantityOut]:
    """Sensor-Typen **und** berechnete Kennzahlen (WP-201).

    **Warum das nicht `/types` erweitert.** `/types` ist die Registry der Sensor-Typen —
    Datenbankinhalt, per Plugin erweiterbar (§7, §60), und mit `POST /types` beschreibbar.
    Berechnete Kennzahlen sind das Gegenteil: eine Aufzählung im Code, weil sie Rechnungen
    sind (`sensors.metrics.Metric`). Beides in eine Liste zu legen hiesse, zwei Dinge mit
    verschiedenen Lebensläufen gleich aussehen zu lassen — und die nächste Frage wäre,
    warum `POST /types` das eine anlegen kann und das andere nicht.

    **Warum es die Liste trotzdem gibt.** Für einen *Zielbereich* ist der Unterschied
    gleichgültig: ob eine Zahl gemessen oder gerechnet wurde, ändert nichts daran, dass
    man einen guten Bereich für sie angeben kann. Bis WP-201 kam die Auswahl in der
    Oberfläche aus `/types`, und VPD fehlte darum — **obwohl die Phasenvorlagen es seit
    jeher als Ziel setzen.**
    """
    typen = (await session.scalars(select(SensorType).order_by(SensorType.id))).all()
    gemessen = [QuantityOut(id=t.id, unit=t.unit, derived=False) for t in typen]
    berechnet = [
        QuantityOut(id=str(metric), unit=UNITS[metric], derived=True)
        for metric in TARGETABLE_METRICS
    ]
    return gemessen + berechnet


@router.get("", response_model=list[SensorOut], summary="Sensoren auflisten")
async def list_sensors(
    session: SessionDep,
    grow_id: str | None = None,
    zone_id: str | None = None,
    node_id: str | None = None,
    sensor_type_id: str | None = None,
    enabled: bool | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[Sensor]:
    query = select(Sensor).order_by(Sensor.name).limit(limit).offset(offset)
    if grow_id is not None:
        query = query.where(Sensor.grow_id == grow_id)
    if zone_id is not None:
        query = query.where(Sensor.zone_id == zone_id)
    if node_id is not None:
        query = query.where(Sensor.node_id == node_id)
    if sensor_type_id is not None:
        query = query.where(Sensor.sensor_type_id == sensor_type_id)
    if enabled is not None:
        query = query.where(Sensor.enabled.is_(enabled))
    return list((await session.scalars(query)).all())


@router.get(
    "/stale",
    response_model=list[SensorOut],
    summary="Sensoren ohne aktuelle Werte",
)
async def list_stale(repository: MeasurementsDep, grow_id: str | None = None) -> list[Sensor]:
    """Sensoren, die länger als ihr `stale_after_s` nichts geliefert haben (Spec §35)."""
    return await repository.stale_sensors(grow_id)


@router.get("/{sensor_id}", response_model=SensorOut, summary="Einzelner Sensor")
async def get_sensor(sensor_id: str, session: SessionDep) -> Sensor:
    sensor = await session.get(Sensor, sensor_id)
    if sensor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor unbekannt")
    return sensor


# ── Anlegen und Ändern ─────────────────────────────────────────────────────────


class SensorIn(BaseModel):
    """Ein Sensor (Spec §7).

    Sensoren werden **nicht** automatisch angelegt, wenn ein Node Werte schickt: der
    Messwert wird dann mit dem Grund `unknown_sensor` abgelehnt und gezählt. Das ist
    Absicht — ein Sensor braucht eine Zone, eine Kalibrierung und ein Intervall, und
    diese Angaben kann niemand erraten (Spec §10 verlangt dasselbe für Geräte).
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    sensor_type_id: str = Field(min_length=1, max_length=48)
    grow_id: str | None = None
    zone_id: str | None = None
    node_id: str | None = None

    external_key: str | None = Field(default=None, max_length=64)
    """Wie der Node diesen Wert nennt. Fehlt es, gilt `sensor_type_id` — das deckt den
    Normalfall aus `docs/MQTT.md` ab."""

    enabled: bool = True
    interval_s: int | None = Field(default=None, ge=1)
    stale_after_s: int = Field(default=120, ge=1)
    """Ab wann ein Wert als veraltet gilt (Spec §35). Er wird dann von Regelung und
    Kennzahlen ausgelassen, statt eine Behauptung zu stützen."""

    offset: float = 0.0
    scale: float = 1.0
    """Kalibrierung (Spec §54: „Sensor #3 reads approximately 1.2 °C higher")."""


class SensorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    grow_id: str | None = None
    zone_id: str | None = None
    node_id: str | None = None
    external_key: str | None = None
    enabled: bool | None = None
    interval_s: int | None = Field(default=None, ge=1)
    stale_after_s: int | None = Field(default=None, ge=1)
    offset: float | None = None
    scale: float | None = None


async def _check_references(
    session: AsyncSession,
    *,
    grow_id: str | None,
    zone_id: str | None,
    node_id: str | None,
    external_key: str | None = None,
    exclude_sensor_id: str | None = None,
) -> None:
    """Grow, Zone und Node prüfen — dazu die Eindeutigkeit am Node."""
    await require_grow_zone_node(session, grow_id=grow_id, zone_id=zone_id, node_id=node_id)

    # Ein Node meldet jeden Schlüssel genau einmal — sonst wäre beim Ingest nicht
    # entscheidbar, welcher Sensor gemeint ist. Die Datenbank erzwingt das über
    # `uq_sensor_node_key`; hier steht es, damit daraus keine 500 wird.
    if node_id is not None and external_key is not None:
        query = select(Sensor).where(Sensor.node_id == node_id, Sensor.external_key == external_key)
        if exclude_sensor_id is not None:
            query = query.where(Sensor.id != exclude_sensor_id)
        clash = await session.scalar(query)
        if clash is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Node '{node_id}' meldet '{external_key}' schon an Sensor "
                    f"'{clash.name}'. Ein Node kann jeden Schlüssel nur einmal "
                    f"belegen — für einen zweiten Sensor derselben Größe am selben "
                    f"Node braucht es einen anderen external_key."
                ),
            )


@router.post(
    "", response_model=SensorOut, status_code=status.HTTP_201_CREATED, summary="Sensor anlegen"
)
async def create_sensor(payload: SensorIn, session: SessionDep) -> Sensor:
    if await session.get(SensorType, payload.sensor_type_id) is None:
        available = list((await session.scalars(select(SensorType.id))).all())
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unbekannter Sensor-Typ '{payload.sensor_type_id}'. "
                f"Verfügbar: {', '.join(sorted(available))}"
            ),
        )
    if payload.scale == 0.0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="scale 0 würde jeden Messwert auf 0 setzen",
        )
    await _check_references(
        session,
        grow_id=payload.grow_id,
        zone_id=payload.zone_id,
        node_id=payload.node_id,
        external_key=payload.external_key or payload.sensor_type_id,
    )

    sensor = Sensor(**payload.model_dump())
    if sensor.external_key is None:
        sensor.external_key = payload.sensor_type_id
    session.add(sensor)
    await session.commit()
    return sensor


@router.patch("/{sensor_id}", response_model=SensorOut, summary="Sensor aendern")
async def update_sensor(sensor_id: str, payload: SensorUpdate, session: SessionDep) -> Sensor:
    sensor = await session.get(Sensor, sensor_id)
    if sensor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor unbekannt")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("scale") == 0.0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="scale 0 würde jeden Messwert auf 0 setzen",
        )
    if "grow_id" in changes and changes["grow_id"] != sensor.grow_id:
        # A zone belongs to the old grow and must never silently move with a sensor.
        changes.setdefault("zone_id", None)
    node_id = changes.get("node_id", sensor.node_id)
    await _check_references(
        session,
        grow_id=changes.get("grow_id", sensor.grow_id),
        zone_id=changes.get("zone_id", sensor.zone_id),
        node_id=node_id,
        external_key=changes.get("external_key", sensor.external_key),
        exclude_sensor_id=sensor.id,
    )
    if changes.get("zone_id", sensor.zone_id) is not None:
        from grow.models import Zone

        zone = await session.get(Zone, changes.get("zone_id", sensor.zone_id))
        if zone is not None and zone.grow_id != changes.get("grow_id", sensor.grow_id):
            raise HTTPException(422, "Die Zone gehört nicht zum ausgewählten Grow.")
    for key, value in changes.items():
        setattr(sensor, key, value)
    await session.commit()
    return sensor


@router.delete(
    "/{sensor_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Sensor entfernen",
)
async def delete_sensor(
    sensor_id: str, session: SessionDep, force: bool = Query(default=False)
) -> Response:
    """Entfernt einen Sensor — **mit** seinen Messwerten.

    `measurement.sensor_id` ist `ON DELETE CASCADE`: die Zeitreihe fällt mit. Bis
    WP-043 stand hier das Gegenteil („Messwerte bleiben stehen"), und das war falsch —
    empirisch geprüft.

    Darum: hat der Sensor Messwerte, antwortet der Endpunkt mit **409** und nennt die
    Zahl. Der normale Weg ist `PATCH {"enabled": false}` — dann liefert der Sensor
    nichts mehr, und die Historie bleibt. Mit `force=true` wird gelöscht.
    """
    from sensors.models import Measurement

    sensor = await session.get(Sensor, sensor_id)
    if sensor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sensor unbekannt")

    await refuse_if_history(
        session,
        force=force,
        what="Sensor",
        identifier=sensor.name,
        counts={"Messwerte": await count_rows(session, Measurement, sensor_id=sensor_id)},
        instead="Ohne Datenverlust: den Sensor stilllegen — er liefert dann nichts mehr.",
    )

    await session.delete(sensor)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class SensorTypeIn(BaseModel):
    """Ein neuer Sensor-Typ (Spec §7).

    Sensor-Typen sind Daten, keine feste Aufzählung im Code: neue Typen kommen über
    diesen Endpunkt oder über ein Plugin dazu (§60).
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9][a-z0-9_]*$")
    name: str = Field(min_length=1, max_length=80)
    unit: str = Field(min_length=1, max_length=24)
    category: str = Field(default="other", max_length=40)
    default_interval_s: int = Field(default=60, ge=1)
    min_value: float | None = None
    max_value: float | None = None
    """Physikalisch möglicher Bereich. Werte ausserhalb werden mit `quality = 0`
    gespeichert und als unplausibel gemeldet — nicht verworfen (Spec §29)."""

    precision: int = Field(default=2, ge=0, le=6)


@router.post(
    "/types",
    response_model=SensorTypeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Sensor-Typ anlegen",
)
async def create_sensor_type(payload: SensorTypeIn, session: SessionDep) -> SensorType:
    if await session.get(SensorType, payload.id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Sensor-Typ '{payload.id}' existiert bereits",
        )
    if (
        payload.min_value is not None
        and payload.max_value is not None
        and payload.min_value > payload.max_value
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="min_value darf nicht größer als max_value sein",
        )
    sensor_type = SensorType(**payload.model_dump(), is_builtin=False)
    session.add(sensor_type)
    await session.commit()
    return sensor_type
