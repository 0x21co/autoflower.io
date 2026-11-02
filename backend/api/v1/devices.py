"""Geräte-Endpunkte (Spec §10, §44).

Seit WP-012 gibt es genau **einen** Schalt-Endpunkt: `POST /devices/{id}/actuate`. Er
geht durch das Actuation Gateway und damit durch die Safety Policy Engine (ADR-0004).

Bewusst kein `PUT /devices/{id}/state`: ein Setter auf dem Zustand liest sich wie ein
Direktpfad zur Hardware und würde als solcher benutzt. `actuate` macht sichtbar, dass
ein Wunsch geprüft wird — und es verlangt eine Begründung, ohne die kein
Audit-Eintrag entstehen kann (§56).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.deps import ContextDep, DriversDep, SessionDep
from api.history_guard import count_rows
from api.references import require_grow_zone_node
from devices.config_check import check_driver_config
from devices.models import DEFAULT_MIN_SWITCH_INTERVAL_S, ControlMode, Device, DeviceRole
from devices.models import DeviceState as DeviceStateRow
from devices.registry_io import export_devices, import_devices
from devices.roles import report_for
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState

router = APIRouter(prefix="/devices", tags=["devices"])


# ── Treiber ─────────────────────────────────────────────────────────────────────


class DriverOut(BaseModel):
    driver_type: str
    version: str
    description: str
    config_schema: dict[str, Any]


class DriverLoadErrorOut(BaseModel):
    source: str
    error: str


class DriversResponse(BaseModel):
    """Verfügbare Treiber und die, die sich nicht laden liessen.

    Fehler werden mitgeliefert, nicht verschwiegen: wer einen Treiber installiert hat
    und ihn nicht findet, soll den Grund sehen, ohne ins Log zu steigen (Spec §60).
    """

    drivers: list[DriverOut]
    errors: list[DriverLoadErrorOut]


@router.get("/drivers", response_model=DriversResponse, summary="Verfuegbare Treiber")
async def list_drivers(registry: DriversDep) -> DriversResponse:
    return DriversResponse(
        drivers=[
            DriverOut(
                driver_type=plugin.driver_type,
                version=plugin.version,
                description=plugin.description,
                config_schema=plugin.config_schema,
            )
            for plugin in registry.plugins()
        ],
        errors=[
            DriverLoadErrorOut(source=failure.source, error=failure.error)
            for failure in registry.errors()
        ],
    )


# ── Geräte ─────────────────────────────────────────────────────────────────────


class DeviceIn(BaseModel):
    """Anlage oder Änderung eines Geräts (Spec §10)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    """Sprechender Schlüssel wie `exhaust-main` (Spec §10). Kleinbuchstaben,
    Zahlen und Bindestriche — die ID steht in MQTT-Topics und soll dort nicht
    kodiert werden müssen."""

    name: str = Field(min_length=1, max_length=120)
    type: str = Field(min_length=1, max_length=48)
    role: DeviceRole | None = None
    excluded_from_automation: bool = False
    """Ausdrücklich „nicht für Klima-Automatik verwenden" (WP-376a). Schliesst sich mit
    `role` aus — siehe `devices/models.py`, `Device.excluded_from_automation`."""
    grow_id: str | None = None
    zone_id: str | None = None
    node_id: str | None = None
    enabled: bool = True

    driver_type: str
    driver_config: dict[str, Any] = Field(default_factory=dict)
    control_mode: ControlMode = ControlMode.ON_OFF

    min_output: float = Field(default=0.0, ge=0.0, le=100.0)
    max_output: float = Field(default=100.0, ge=0.0, le=100.0)
    min_switch_interval_s: int | None = Field(default=None, ge=0)
    """Nicht angegeben: Vorgabe der Rolle für Ein/Aus-Geräte (`DEFAULT_MIN_SWITCH_INTERVAL_S`),
    sonst 0. Ausdrücklich `0` schaltet die Sperre ab."""
    max_runtime_s: int | None = Field(default=None, ge=0)
    rated_power_w: float | None = Field(default=None, ge=0.0)
    description: str | None = None


class DeviceUpdate(BaseModel):
    """Teiländerung. Nicht gesetzte Felder bleiben unverändert."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    type: str | None = None
    role: DeviceRole | None = None
    excluded_from_automation: bool | None = None
    zone_id: str | None = None
    node_id: str | None = None
    enabled: bool | None = None
    driver_type: str | None = None
    driver_config: dict[str, Any] | None = None
    control_mode: ControlMode | None = None
    min_output: float | None = Field(default=None, ge=0.0, le=100.0)
    max_output: float | None = Field(default=None, ge=0.0, le=100.0)
    min_switch_interval_s: int | None = Field(default=None, ge=0)
    max_runtime_s: int | None = Field(default=None, ge=0)
    rated_power_w: float | None = Field(default=None, ge=0.0)
    description: str | None = None


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    type: str
    role: DeviceRole | None
    excluded_from_automation: bool
    grow_id: str | None
    zone_id: str | None
    node_id: str | None
    enabled: bool
    driver_type: str
    driver_config: dict[str, Any]
    control_mode: ControlMode
    min_output: float
    max_output: float
    min_switch_interval_s: int
    max_runtime_s: int | None
    rated_power_w: float | None
    description: str | None


class DeviceStatusOut(BaseModel):
    """Zustand, Fähigkeiten und Gesundheit aus dem Cache des Managers."""

    device_id: str
    name: str
    type: str
    role: DeviceRole | None
    driver_type: str
    zone_id: str | None
    enabled: bool
    usable: bool
    state: DeviceState
    capabilities: DeviceCapabilities

    min_output: float
    max_output: float
    """Die **konfigurierten** Grenzen des Geräts (Spec §10) — das, was sich ändern
    lässt.

    Bis WP-041a fehlten sie hier, und die Oberfläche füllte ihr Bearbeitungsformular
    aus `capabilities` (den Fähigkeiten des **Treibers**, §9). Bei einem Gerät mit
    `max_output = 80` an einem Treiber, der 100 kann, hiess das: das Formular zeigte 100,
    und Speichern hob die Grenze still auf 100. Ein angezeigter Wert, der nicht der
    bearbeitete ist, ist schlimmer als ein fehlender.
    """

    health: DeviceHealth
    effective_min_output: float
    effective_max_output: float
    """Der Schnitt aus konfigurierten Grenzen und Treiber-Fähigkeiten. **Ohne** die
    Sicherheitsgrenzen des Grows — die legt die Safety Policy erst beim Schalten darauf
    (§34), und sie stehen unter `GET /safety/{grow}`."""
    changed_at: datetime | None
    driver_error: str | None


def _reject_role_and_exclusion_together(role: DeviceRole | None, excluded: bool) -> None:
    """Verweigert die Kombination `role` gesetzt **und** `excluded_from_automation=True`.

    Absichtlich ein Fehler, kein stiller Vorrang (siehe `devices/models.py`,
    `Device.excluded_from_automation`) — beide Angaben ändern Steuerungsverhalten, und
    welche gilt, darf nicht erraten werden.
    """
    if role is not None and excluded:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "role und excluded_from_automation widersprechen sich — ein Gerät mit "
                "zugewiesener Rolle kann nicht gleichzeitig als 'nicht verwenden' "
                "markiert sein. Erst die Rolle entfernen (role: null), dann "
                "ausschliessen."
            ),
        )


def _validate_driver_config(
    registry: DriversDep, driver_type: str, config: dict[str, Any]
) -> dict[str, Any]:
    """Prüft die Treiberkonfiguration und ergänzt Vorgabewerte."""
    plugin = registry.get(driver_type)
    if plugin is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unbekannter Treiber '{driver_type}'. Verfügbar: "
            + ", ".join(registry.available()),
        )
    check = check_driver_config(config, plugin.config_schema)
    if not check.ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"driver_config ungültig — {check.message()}",
        )
    return {**config, **check.defaults}


@router.get("", response_model=list[DeviceOut], summary="Geraete auflisten")
async def list_devices(
    session: SessionDep,
    grow_id: str | None = None,
    zone_id: str | None = None,
    node_id: str | None = None,
    device_type: str | None = Query(default=None, alias="type"),
    enabled: bool | None = None,
    needs_role_decision: bool | None = Query(
        default=None,
        description=(
            "true: nur Geräte ohne Rolle, die auch nicht ausdrücklich 'nicht verwenden' "
            "sind — 'noch nicht entschieden' (WP-376a, Konzept Abschnitt 6). false: das "
            "Gegenteil, also entweder zugeordnet oder bewusst ausgeschlossen."
        ),
    ),
    excluded_from_automation: bool | None = Query(
        default=None,
        description="Filtert auf ausdrücklich als 'nicht verwenden' markierte Geräte.",
    ),
) -> list[Device]:
    query = select(Device).order_by(Device.id)
    if grow_id is not None:
        query = query.where(Device.grow_id == grow_id)
    if zone_id is not None:
        query = query.where(Device.zone_id == zone_id)
    if node_id is not None:
        query = query.where(Device.node_id == node_id)
    if device_type is not None:
        query = query.where(Device.type == device_type)
    if enabled is not None:
        query = query.where(Device.enabled.is_(enabled))
    if needs_role_decision is not None:
        undecided = (Device.role.is_(None)) & (Device.excluded_from_automation.is_(False))
        query = query.where(undecided if needs_role_decision else ~undecided)
    if excluded_from_automation is not None:
        query = query.where(Device.excluded_from_automation.is_(excluded_from_automation))
    return list((await session.scalars(query)).all())


@router.post(
    "",
    response_model=DeviceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Geraet registrieren",
)
async def create_device(
    payload: DeviceIn, session: SessionDep, registry: DriversDep, context: ContextDep
) -> Device:
    if await session.get(Device, payload.id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"'{payload.id}' existiert bereits"
        )
    if payload.min_output > payload.max_output:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="min_output darf nicht größer als max_output sein",
        )
    _reject_role_and_exclusion_together(payload.role, payload.excluded_from_automation)
    await require_grow_zone_node(
        session, grow_id=payload.grow_id, zone_id=payload.zone_id, node_id=payload.node_id
    )

    config = _validate_driver_config(registry, payload.driver_type, payload.driver_config)
    interval = payload.min_switch_interval_s
    if interval is None:
        # Jeder Luftbefeuchter bekommt die Vorgabe, auch ein in Stufen regelbarer: ein
        # AC-Infinity-Befeuchter im Prozent-Modus flatterte im Minutentakt zwischen 0 und
        # Stufe 1 (WP-539) — ein aus↔an-Wechsel ist für die Sperre ein Schaltvorgang, egal
        # in welchem Modus er entsteht. Andere Rollen nur im Ein/Aus-Modus.
        gestuft_aber_befeuchter = payload.role is DeviceRole.HUMIDIFIER
        interval = (
            DEFAULT_MIN_SWITCH_INTERVAL_S.get(payload.role, 0)
            if payload.role is not None
            and (payload.control_mode is ControlMode.ON_OFF or gestuft_aber_befeuchter)
            else 0
        )
    device = Device(
        **{**payload.model_dump(), "driver_config": config, "min_switch_interval_s": interval}
    )
    session.add(device)
    await session.flush()
    session.add(DeviceStateRow(device_id=device.id))
    await session.commit()

    # Der Manager baut den Treiber jetzt auf; ein Fehler steht danach im Status.
    await context.devices.reload(device.id)
    return device


@router.get("/status", response_model=list[DeviceStatusOut], summary="Zustand aller Geraete")
async def device_status(context: ContextDep, grow_id: str | None = None) -> list[DeviceStatusOut]:
    """Zustand, Fähigkeiten und Gesundheit — aus dem Cache, ohne die Geräte zu fragen.

    Grundlage des Dashboards (Spec §23). Mit `grow_id` nur die Geräte eines Grows:
    eine Anlage kann mehrere Grows haben, und eine Ansicht, die fremde Geräte zeigt,
    ist irreführend.
    """
    await context.devices.ensure_loaded()
    result = []
    for snapshot in context.devices.snapshots(grow_id):
        low, high = snapshot.effective_limits()
        result.append(
            DeviceStatusOut(
                device_id=snapshot.device_id,
                name=snapshot.name,
                type=snapshot.type,
                role=snapshot.role,
                driver_type=snapshot.driver_type,
                zone_id=snapshot.zone_id,
                enabled=snapshot.enabled,
                usable=snapshot.usable,
                state=snapshot.state,
                capabilities=snapshot.capabilities,
                min_output=snapshot.min_output,
                max_output=snapshot.max_output,
                health=snapshot.health,
                effective_min_output=low,
                effective_max_output=high,
                changed_at=snapshot.changed_at,
                driver_error=snapshot.driver_error,
            )
        )
    return result


class RoleReportOut(BaseModel):
    """Welche Rolle in einem Grow besetzt ist — und welche nicht.

    Die unbesetzten stehen mit drin: „es fehlt nichts" und „ich habe nicht nachgesehen"
    sind zwei verschiedene Aussagen.
    """

    ok: bool
    summary: str
    assigned: dict[str, list[str]]
    missing_required: list[str]
    missing_optional: list[str]
    unassigned_devices: list[str]


@router.get("/roles/{grow_id}", response_model=RoleReportOut, summary="Rollenlage eines Grows")
async def role_report(grow_id: str, session: SessionDep) -> RoleReportOut:
    """Grundlage für die Prüfung beim Einschalten des AI-Modus (WP-085).

    Abgeschaltete Geräte zählen **nicht** als besetzte Rolle: sie können nichts regeln.
    """
    report = await report_for(session, grow_id)
    return RoleReportOut(
        ok=report.ok,
        summary=report.describe(),
        assigned={role.value: ids for role, ids in report.assigned.items()},
        missing_required=[role.value for role in report.missing_required],
        missing_optional=[role.value for role in report.missing_optional],
        unassigned_devices=report.unassigned_devices,
    )


@router.get("/export", response_class=Response, summary="Registry als YAML exportieren")
async def export_registry(session: SessionDep, grow_id: str | None = None) -> Response:
    """Exportiert die Registry im Format aus Spec §10."""
    document = await export_devices(session, grow_id)
    return Response(
        content=document,
        media_type="application/yaml",
        headers={"Content-Disposition": 'attachment; filename="devices.yaml"'},
    )


class ImportResult(BaseModel):
    created: list[str]
    updated: list[str]
    skipped: list[tuple[str, str]]
    warnings: list[str]


@router.post("/import", response_model=ImportResult, summary="Registry aus YAML einlesen")
async def import_registry(
    session: SessionDep,
    registry: DriversDep,
    context: ContextDep,
    document: Annotated[str, Body(media_type="application/yaml")],
    grow_id: str | None = None,
    replace: bool = False,
) -> ImportResult:
    """Liest Geräte aus YAML ein.

    Antwortet immer mit 200 und einem Bericht — auch wenn Geräte übersprungen wurden.
    Ein Import, der stillschweigend Geräte auslässt, wäre schlimmer als einer, der
    jede Auslassung mit Grund nennt.
    """
    report = await import_devices(session, document, registry, grow_id, replace)
    await session.commit()
    for device_id in [*report.created, *report.updated]:
        await context.devices.reload(device_id)
    return ImportResult(
        created=report.created,
        updated=report.updated,
        skipped=report.skipped,
        warnings=report.warnings,
    )


@router.get("/{device_id}", response_model=DeviceOut, summary="Einzelnes Geraet")
async def get_device(device_id: str, session: SessionDep) -> Device:
    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gerät unbekannt")
    return device


@router.get("/{device_id}/status", response_model=DeviceStatusOut, summary="Zustand eines Geraets")
async def get_device_status(device_id: str, context: ContextDep) -> DeviceStatusOut:
    from core.errors import NotFoundError

    try:
        snapshot = context.devices.snapshot(device_id)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error.message) from error
    low, high = snapshot.effective_limits()
    return DeviceStatusOut(
        device_id=snapshot.device_id,
        name=snapshot.name,
        type=snapshot.type,
        role=snapshot.role,
        driver_type=snapshot.driver_type,
        zone_id=snapshot.zone_id,
        enabled=snapshot.enabled,
        usable=snapshot.usable,
        state=snapshot.state,
        capabilities=snapshot.capabilities,
        min_output=snapshot.min_output,
        max_output=snapshot.max_output,
        health=snapshot.health,
        effective_min_output=low,
        effective_max_output=high,
        changed_at=snapshot.changed_at,
        driver_error=snapshot.driver_error,
    )


@router.post("/{device_id}/health", response_model=DeviceHealth, summary="Geraet jetzt pruefen")
async def check_device_health(device_id: str, context: ContextDep) -> DeviceHealth:
    """Löst eine Prüfung aus, statt den zwischengespeicherten Befund zu liefern."""
    from core.errors import NotFoundError

    try:
        return await context.devices.check_health(device_id)
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error.message) from error


@router.patch("/{device_id}", response_model=DeviceOut, summary="Geraet aendern")
async def update_device(
    device_id: str,
    payload: DeviceUpdate,
    session: SessionDep,
    registry: DriversDep,
    context: ContextDep,
) -> Device:
    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gerät unbekannt")

    changes = payload.model_dump(exclude_unset=True)
    driver_type = changes.get("driver_type", device.driver_type)
    if "driver_config" in changes or "driver_type" in changes:
        config = changes.get("driver_config", device.driver_config)
        changes["driver_config"] = _validate_driver_config(registry, driver_type, config)

    low = changes.get("min_output", device.min_output)
    high = changes.get("max_output", device.max_output)
    if low > high:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="min_output darf nicht größer als max_output sein",
        )

    _reject_role_and_exclusion_together(
        changes.get("role", device.role),
        changes.get("excluded_from_automation", device.excluded_from_automation),
    )

    await require_grow_zone_node(
        session, zone_id=changes.get("zone_id"), node_id=changes.get("node_id")
    )

    for key, value in changes.items():
        setattr(device, key, value)
    await session.commit()

    # Ohne Neuaufbau arbeitete der Hub mit der alten Konfiguration weiter.
    await context.devices.reload(device_id)
    return device


@router.delete(
    "/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Geraet entfernen",
)
async def delete_device(
    device_id: str,
    session: SessionDep,
    context: ContextDep,
    force: bool = Query(default=False),
) -> Response:
    """Entfernt ein Gerät. **Seine Historie bleibt** (WP-446).

    Bis WP-446 war `device_output.device_id` `ON DELETE CASCADE`, und Löschen nahm die
    Energie- und Laufzeit-Historie mit: die Stromkosten sanken. Jetzt bleiben die Zeilen
    und zählen in der Energieauswertung unter der alten ID weiter („gelöscht"); das
    Löschen entfernt das Gerät und seine Einstellungen, nicht den Verlauf.

    Hat das Gerät Historie, antwortet der Endpunkt trotzdem mit **409** und nennt die Zahl
    — Löschen ist selten das, was gemeint ist. Der normale Weg ist `PATCH
    {"enabled": false}` (schaltet nichts mehr) oder das Ändern der Einstellungen im
    Reiter „Verwalten". Der Audit-Eintrag überlebt in jedem Fall (§56).
    """
    from devices.models import DeviceOutput

    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gerät unbekannt")

    history = await count_rows(session, DeviceOutput, device_id=device_id)
    if history > 0 and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Gerät '{device_id}' hat {history} Ausgangswerte. Der Verlauf bleibt für die "
                "Energieauswertung erhalten, das Gerät und seine Einstellungen werden entfernt. "
                "Meist besser: das Gerät stilllegen — oder unter „Verwalten“ bearbeiten, "
                "statt es neu anzulegen."
            ),
        )

    await session.delete(device)
    await session.commit()
    await context.devices.forget(device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Schalten: der einzige Weg zur Hardware ──────────────────────────────────────


class ActuateRequest(BaseModel):
    """Ein Schaltwunsch eines Benutzers."""

    model_config = ConfigDict(extra="forbid")

    output: float = Field(ge=0.0, le=100.0)
    reason: str = Field(min_length=3, max_length=500)
    """Pflichtfeld. Eine Änderung ohne Grund ist nicht erklärbar und damit nicht
    erlaubt (Spec §2, §56) — auch dann nicht, wenn ein Mensch sie auslöst."""

    duration_s: int | None = Field(default=None, ge=1)
    actor_id: str | None = None


class ActuateResult(BaseModel):
    """Ergebnis eines Schaltwunsches.

    Antwortet auch bei einer Blockade mit 200: eine blockierte Aktion ist ein
    **Ergebnis**, kein Fehler des Aufrufers. Spec §34 verlangt "Action blocked" als
    sichtbares Ergebnis — ein 4xx würde es zu einem Client-Fehler machen und die
    Begründung im Fehlertext begraben.
    """

    device_id: str
    requested: float
    applied: float | None
    verdict: str
    constraint: str | None
    detail: str | None
    unchecked: list[str]
    audit_id: str | None
    error: str | None
    line: str


@router.post("/{device_id}/actuate", response_model=ActuateResult, summary="Geraet schalten")
async def actuate(device_id: str, payload: ActuateRequest, context: ContextDep) -> ActuateResult:
    """Schaltet ein Gerät — durch die Safety Policy Engine.

    Der einzige Weg zur Hardware (ADR-0004). Was hier hineingeht, wird geprüft,
    gegebenenfalls begrenzt oder blockiert, und in jedem Fall protokolliert.
    """
    from automation.safety import Actor, ActuationRequest
    from core.errors import NotFoundError

    try:
        result = await context.gateway.apply(
            ActuationRequest(
                device_id=device_id,
                output=payload.output,
                actor=Actor.USER,
                actor_id=payload.actor_id,
                reason=payload.reason,
                duration_s=payload.duration_s,
            )
        )
    except NotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error.message) from error

    return ActuateResult(
        device_id=result.device_id,
        requested=result.requested,
        applied=result.applied,
        verdict=result.decision.verdict.value,
        constraint=result.decision.constraint,
        detail=result.decision.detail,
        unchecked=list(result.decision.unchecked),
        audit_id=result.audit_id,
        error=result.error,
        line=result.describe(),
    )
