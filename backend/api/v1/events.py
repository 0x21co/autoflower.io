"""Ereignis-Endpunkte (Spec §16, §25, §44).

Ereignisse sind das Gegenstück zu Messwerten: nicht „wie war es", sondern „was ist
passiert". Ohne sie ist eine Klimakurve nicht interpretierbar — ein Feuchtesprung um
14 Uhr sieht anders aus, wenn um 13:55 gegossen wurde.

Manuelle und automatische Ereignisse liegen in derselben Tabelle und werden gemeinsam
ausgeliefert. Spec §25 verlangt genau das: eine Timeline, in der beides steht.
"""

from __future__ import annotations

from datetime import date, datetime, tzinfo
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from automation.models import (
    ActionOutcome,
    ActorType,
    AuditEntry,
    SimulatedAction,
    SubjectType,
)
from devices.models import Device
from grow.models import EventSource, Grow, GrowEvent, Zone
from media.models import Image

router = APIRouter(prefix="/events", tags=["events"])


class EventIn(BaseModel):
    """Ein Ereignis, das ein Benutzer festhält (Spec §16).

    `type` ist frei: die Liste in Spec §16 ist eine Aufzählung von Beispielen, keine
    Abgrenzung. Wer ein Ereignis festhalten will, das dort nicht steht, soll das können
    — sonst wird es gar nicht festgehalten.
    """

    model_config = ConfigDict(extra="forbid")

    grow_id: str | None = None
    type: str = Field(min_length=1, max_length=64)
    occurred_at: datetime | None = None
    """Fehlt es, gilt jetzt. Für nachgetragene Ereignisse angeben."""

    title: str | None = Field(default=None, max_length=200)
    note: str | None = None
    zone_id: str | None = None
    subject_type: str | None = Field(default=None, max_length=40)
    subject_id: str | None = Field(default=None, max_length=120)
    payload: dict[str, Any] = Field(default_factory=dict)
    """Ereignisspezifische Angaben, etwa `{"amount_ml": 2200}` (Spec §16)."""


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str | None
    occurred_at: datetime
    type: str
    source: EventSource
    title: str | None
    note: str | None
    zone_id: str | None
    subject_type: str | None
    subject_id: str | None
    payload: dict[str, Any]


@router.get("", response_model=list[EventOut], summary="Ereignisse auflisten")
async def list_events(
    session: SessionDep,
    grow_id: str | None = None,
    event_type: str | None = Query(default=None, alias="type"),
    source: EventSource | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> list[GrowEvent]:
    """Ereignisse, neueste zürst.

    Manuelle und automatische gemeinsam — das ist die Timeline aus Spec §25.
    """
    query = select(GrowEvent).order_by(GrowEvent.occurred_at.desc()).limit(limit).offset(offset)
    if grow_id is not None:
        query = query.where(GrowEvent.grow_id == grow_id)
    if event_type is not None:
        query = query.where(GrowEvent.type == event_type)
    if source is not None:
        query = query.where(GrowEvent.source == source)
    if since is not None:
        query = query.where(GrowEvent.occurred_at >= since)
    if until is not None:
        query = query.where(GrowEvent.occurred_at <= until)
    return list((await session.scalars(query)).all())


@router.post(
    "", response_model=EventOut, status_code=status.HTTP_201_CREATED, summary="Ereignis anlegen"
)
async def create_event(payload: EventIn, session: SessionDep, context: ContextDep) -> GrowEvent:
    """Hält ein Ereignis fest.

    Die Quelle ist immer `manual` — ein Ereignis, das über diesen Endpunkt kommt, hat
    ein Mensch eingetragen. Automatische Ereignisse schreiben die Module selbst; sie
    liessen sich sonst nicht mehr unterscheiden, und die Zählung in Spec §41
    („Manual interventions 19") wäre wertlos.
    """
    if payload.grow_id is not None and await session.get(Grow, payload.grow_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    if payload.zone_id is not None:
        zone = await session.get(Zone, payload.zone_id)
        if zone is None or zone.grow_id != payload.grow_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Messort gehört nicht zu diesem Grow",
            )
    if payload.subject_type == "device" and payload.subject_id is not None:
        device = await session.get(Device, payload.subject_id)
        if device is None or device.grow_id != payload.grow_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Gerät gehört nicht zu diesem Grow",
            )

    event = GrowEvent(
        **payload.model_dump(exclude={"occurred_at"}),
        occurred_at=payload.occurred_at or context.clock.now(),
        source=EventSource.MANUAL,
    )
    session.add(event)
    await session.commit()
    return event


class EventUpdate(BaseModel):
    """Änderung an einem **manuellen** Ereignis (Spec §11, §16).

    **`type` und `occurred_at` sind seit WP-513 änderbar** — direkter Benutzerauftrag,
    der die frühere Begründung ausdrücklich aufhebt ("ein nachträglich verschobener
    Zeitpunkt macht die Timeline zu einer Erzählung"): ein nachgetragener Eintrag hat
    oft das falsche Datum, weil er erst später eingetippt wurde, und die Art passt nicht
    immer beim ersten Mal. `grow_id` bleibt aussen vor — ein Ereignis einem anderen Grow
    zuzuordnen ist keine Korrektur, sondern würde Tagesnummern und Zuordnung beider Grows
    verändern.
    """

    model_config = ConfigDict(extra="forbid")

    type: str | None = Field(default=None, min_length=1, max_length=64)
    occurred_at: datetime | None = None
    title: str | None = Field(default=None, max_length=200)
    note: str | None = None
    zone_id: str | None = None
    subject_type: str | None = Field(default=None, max_length=40)
    subject_id: str | None = Field(default=None, max_length=120)
    payload: dict[str, Any] | None = None
    show_on_timeline: bool | None = None


@router.patch("/{event_id}", response_model=EventOut, summary="Ereignis aendern")
async def update_event(event_id: str, payload: EventUpdate, session: SessionDep) -> GrowEvent:
    """Ändert ein manuelles Ereignis — eine Notiz nachträglich zu ergänzen ist der
    Normalfall, nicht die Ausnahme.

    **Automatische Ereignisse sind nicht änderbar.** Sie sind der Beleg dafür, was das
    System getan hat; sie zu bearbeiten hiesse, den Beleg zu bearbeiten. Löschen ist
    möglich (die Daten gehören dem Benutzer, §64) und wird als solches sichtbar —
    Ändern wäre unsichtbar, und das ist der Unterschied.
    """
    event = await session.get(GrowEvent, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ereignis unbekannt")
    if event.source is not EventSource.MANUAL:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Dieses Ereignis kam von '{event.source.value}', nicht von einem "
                f"Menschen. Automatische Ereignisse sind der Beleg dafür, was das System "
                f"getan hat — sie zu ändern hiesse, den Beleg zu ändern. Löschen ist "
                f"möglich und bleibt sichtbar."
            ),
        )

    if payload.zone_id is not None:
        zone = await session.get(Zone, payload.zone_id)
        if zone is None or zone.grow_id != event.grow_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Messort gehört nicht zu diesem Grow",
            )
    subject_type = (
        payload.subject_type if "subject_type" in payload.model_fields_set else event.subject_type
    )
    subject_id = (
        payload.subject_id if "subject_id" in payload.model_fields_set else event.subject_id
    )
    if subject_type == "device" and subject_id is not None:
        device = await session.get(Device, subject_id)
        if device is None or device.grow_id != event.grow_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Gerät gehört nicht zu diesem Grow",
            )

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(event, key, value)
    await session.commit()
    return event


@router.delete(
    "/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Ereignis entfernen",
)
async def delete_event(event_id: str, session: SessionDep) -> Response:
    """Entfernt ein Ereignis.

    Nur für Tippfehler gedacht. Automatische Ereignisse zu löschen macht die
    Auswertung eines Grows unbrauchbar — möglich ist es trotzdem, denn die Daten
    gehören dem Benutzer (Spec §64).
    """
    event = await session.get(GrowEvent, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ereignis unbekannt")
    await session.delete(event)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class TimelineEntry(BaseModel):
    """Ein Eintrag der Grow-Timeline (Spec §25)."""

    id: str
    """Die Ereignis-ID.

    Bis WP-041c fehlte sie, und damit war die Timeline eine Ansicht, aus der heraus man
    nichts tun konnte: eine Notiz, die man dort liest, liess sich nicht von dort
    korrigieren. Für eine Liste, die auch manuelle Einträge zeigt, ist das die
    falsche Beschränkung.
    """

    day: int
    occurred_at: datetime
    type: str
    source: EventSource
    title: str
    note: str | None
    zone_id: str | None = None
    subject_type: str | None = None
    subject_id: str | None = None

    image_ids: list[str] = []
    """Bilder zu diesem Ereignis (Spec §26, WP-028a).

    Nur IDs, keine Bilddaten und keine Pfade: die Timeline ist eine Liste, und eine
    Liste, die Bilder mitschickt, ist auf einer Box in Raspberry-Pi-Klasse (ADR-0001)
    unbenutzbar. Die Datei kommt einzeln über `/images/{id}/file`.
    """


@router.get("/timeline/{grow_id}", response_model=list[TimelineEntry], summary="Grow-Timeline")
async def timeline(grow_id: str, session: SessionDep, context: ContextDep) -> list[TimelineEntry]:
    """Die Timeline aus Spec §25: „DAY 4 — First irrigation".

    Der Tag wird gegen das Startdatum des Grows gerechnet, nicht gegen heute — eine
    Timeline muss auch nach dem Ende des Grows dieselben Tagesnummern zeigen.

    **Der Tageswechsel liegt in der Zone der Anlage, nicht in UTC** (WP-125). Bis dahin
    stand hier `event.occurred_at.date()`, und das schneidet einen UTC-Zeitstempel in UTC
    ab — während die Oberfläche daneben die Ortszeit anzeigt. In Mitteleuropa trug damit
    alles zwischen Mitternacht und 02:00 noch die Nummer des Vortags: ein Ereignis, das mit
    „03.09., 00:02" dasteht, hiess „Day 1", während das Ereignis um 19:55 des Vortags
    ebenfalls „Day 1" hiess. Dieselbe Klasse Fehler wie WP-122, und wieder einer, den man
    nur an der Anzeige sieht und nie am Code.

    `started_at` ist ein reines Datum ohne Zone — es ist der Tag, an dem der Gärtner
    angefangen hat, und der ist immer ein Datum der Ortszeit. Genau deshalb muss der
    Zeitstempel dorthin umgerechnet werden, bevor sein Datum genommen wird.
    """
    zone = context.settings.zone
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    events = (
        await session.scalars(
            select(GrowEvent).where(GrowEvent.grow_id == grow_id).order_by(GrowEvent.occurred_at)
        )
    ).all()

    # Das Audit-Log ist der verbindliche Beleg fuer eine Geraeteaktion (Spec §56).
    # Nur Aktionen, bei denen sich der bestaetigte Ausgang wirklich geaendert hat,
    # sind eine Schaltung. Blockierte Versuche, Treiberfehler und wiederholte
    # Anforderungen desselben Ausgangs bleiben im Audit-Log, erscheinen hier aber
    # nicht als etwas, das tatsaechlich passiert ist.
    audited_actions = (
        await session.scalars(
            select(AuditEntry).where(
                AuditEntry.grow_id == grow_id,
                AuditEntry.subject_type == SubjectType.DEVICE,
                AuditEntry.action == "set_output",
                AuditEntry.outcome.in_((ActionOutcome.APPLIED, ActionOutcome.CLAMPED)),
            )
        )
    ).all()
    device_actions = [entry for entry in audited_actions if _changed_output(entry) is not None]

    device_names: dict[str, str] = {}
    subject_ids = {entry.subject_id for entry in device_actions}
    if subject_ids:
        for device_id, name in await session.execute(
            select(Device.id, Device.name).where(Device.id.in_(subject_ids))
        ):
            device_names[str(device_id)] = str(name)

    # Eine Abfrage für alle Bilder des Grows, nicht eine je Ereignis: die Timeline eines
    # langen Grows hat hunderte Einträge, und N+1 Abfragen sind hier der Unterschied
    # zwischen einer Ansicht und einer Wartezeit.
    images: dict[str, list[str]] = {}
    for image_id, event_id in await session.execute(
        select(Image.id, Image.event_id).where(
            Image.grow_id == grow_id, Image.event_id.is_not(None)
        )
    ):
        images.setdefault(str(event_id), []).append(str(image_id))

    entries = [
        TimelineEntry(
            id=event.id,
            day=(event.occurred_at.astimezone(zone).date() - grow.started_at).days + 1,
            occurred_at=event.occurred_at,
            type=event.type,
            source=event.source,
            title=event.title or _fallback_title(event),
            note=event.note,
            zone_id=event.zone_id,
            subject_type=event.subject_type,
            subject_id=event.subject_id,
            image_ids=images.get(event.id, []),
        )
        for event in events
    ]
    entries.extend(
        _device_timeline_entry(
            entry,
            device_name=device_names.get(entry.subject_id, entry.subject_id),
            grow_started_at=grow.started_at,
            zone=zone,
        )
        for entry in device_actions
    )

    # **Der Simulationsmodus (WP-474b) kommt aus einer eigenen Tabelle**, nicht aus dem
    # Audit-Log — und genau deshalb steht er hier als zweite Quelle statt als weiterer
    # `ActorType`. Die Begründung (und was sie kostet) steht bei
    # `automation/models.py::SimulatedAction`: die Leser des Audit-Logs rechnen dort mit
    # tatsächlichen Vorgängen; eine Hypothese dazwischen müsste jeder von ihnen
    # ausschliessen. Hier ist es eine Abfrage, sichtbar und mit Test.
    simulated = (
        await session.scalars(select(SimulatedAction).where(SimulatedAction.grow_id == grow_id))
    ).all()
    entries.extend(
        _simulated_timeline_entry(action, grow_started_at=grow.started_at, zone=zone)
        for action in simulated
    )
    return sorted(entries, key=lambda entry: entry.occurred_at)


def _changed_output(entry: AuditEntry) -> tuple[float, float] | None:
    """Gibt den bestaetigten Ausgangswechsel zurueck, sonst ``None``."""
    before = entry.value_before.get("output")
    after = entry.value_after.get("output")
    if isinstance(before, bool) or isinstance(after, bool):
        return None
    if not isinstance(before, int | float) or not isinstance(after, int | float):
        return None
    if float(before) == float(after):
        return None
    return float(before), float(after)


def _device_timeline_entry(
    entry: AuditEntry, *, device_name: str, grow_started_at: date, zone: tzinfo
) -> TimelineEntry:
    changed = _changed_output(entry)
    assert changed is not None
    before, after = changed

    if after <= 0:
        title = f"{device_name} ausgeschaltet ({_percent(after)} %)"
    elif before <= 0:
        title = f"{device_name} eingeschaltet ({_percent(after)} %)"
    else:
        title = f"{device_name} auf {_percent(after)} % gestellt"
    note_parts = []
    if entry.automation_name:
        note_parts.append(f"Automation: {entry.automation_name}")
    note_parts.append(entry.reason)
    if entry.blocked_reason:
        note_parts.append(f"Sicherheitsgrenze: {entry.blocked_reason}")

    return TimelineEntry(
        id=f"device-action:{entry.id}",
        day=(entry.occurred_at.astimezone(zone).date() - grow_started_at).days + 1,
        occurred_at=entry.occurred_at,
        type="device_output",
        source=_device_action_source(entry.actor_type),
        title=title,
        note=" · ".join(note_parts),
        image_ids=[],
    )


def _simulated_timeline_entry(
    action: SimulatedAction, *, grow_started_at: date, zone: tzinfo
) -> TimelineEntry:
    """Eine Zeile des Simulationsmodus — im **Konjunktiv**, und das ist keine Kosmetik.

    Daneben steht in derselben Liste, was tatsächlich geschaltet wurde. Stünde hier
    „Abluft auf 50 % gestellt", wäre die Timeline an dieser Stelle schlicht falsch: es
    wurde nichts gestellt. Die Unterscheidung hängt sonst allein an einer Farbe oder
    einem kleinen Etikett — und wer die Liste überfliegt, liest den Titel.
    """
    if action.output <= 0:
        was = f"hätte {action.device_name} ausgeschaltet"
    elif action.from_output <= 0:
        was = f"hätte {action.device_name} eingeschaltet ({_percent(action.output)} %)"
    else:
        was = f"hätte {action.device_name} auf {_percent(action.output)} % gestellt"

    return TimelineEntry(
        id=f"simulated-action:{action.id}",
        day=(action.occurred_at.astimezone(zone).date() - grow_started_at).days + 1,
        occurred_at=action.occurred_at,
        type="device_output_simulated",
        source=EventSource.SIMULATION,
        title=f"Simulation: {was}",
        note=" · ".join([f"Automation: {action.automation_name}", action.reason]),
        image_ids=[],
    )


def _device_action_source(actor: ActorType) -> EventSource:
    return {
        ActorType.AUTOMATION: EventSource.AUTOMATION,
        ActorType.AI: EventSource.AI,
        ActorType.SYSTEM: EventSource.SYSTEM,
        ActorType.USER: EventSource.DEVICE,
    }[actor]


def _percent(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def _fallback_title(event: GrowEvent) -> str:
    """Titel aus Typ und Nutzlast, wenn keiner gesetzt ist.

    Damit ein Ereignis in der Timeline nie leer erscheint — ein Eintrag ohne Text ist
    schlechter als einer mit einem technischen Text.
    """
    readable = event.type.replace("_", " ").capitalize()
    if not event.payload:
        return readable
    details = ", ".join(f"{key}={value}" for key, value in sorted(event.payload.items()))
    return f"{readable} ({details})"
