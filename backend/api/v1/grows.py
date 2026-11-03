"""Grow-Endpunkte (Spec §11, §12, §22, §23, §44).

Der wichtigste Endpunkt hier ist `GET /grows/{id}/dashboard`: er stellt die Ansicht aus
Spec §23 in **einem** Aufruf zusammen. Eine Oberfläche, die dafür sechs Endpunkte
abfragen muss, zeigt einen Zustand, den es nie gab — die Teile kommen aus verschiedenen
Momenten.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Self

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from analytics.comparison import compare as compare_reports
from analytics.experiment import PRIMARY_METRICS
from analytics.experiment import build as build_experiment
from analytics.report import GrowReport
from analytics.report import build as build_report
from api.context import AppContext
from api.deps import ContextDep, SessionDep, refuse_agent, require_admin
from api.history_guard import count_rows, refuse_if_history
from automation import ai_mode
from automation.lighting import schedule_from
from automation.safety import SafetyPolicy
from grow.models import Grow, GrowEvent, GrowPhase, GrowStatus, Zone
from grow.phase_templates import target_problems
from grow.queries import active_targets
from sensors.metrics import DerivedMetricsEngine, Metric, range_state
from sensors.repository import MeasurementRepository

router = APIRouter(prefix="/grows", tags=["grows"])

DEFAULT_ZONE_KEY = "canopy"
"""Zone, die ein neuer Grow bekommt, wenn keine angegeben ist.

Ein Grow ohne Zone kann keine Sensoren sinnvoll zuordnen (Spec §22), und die Canopy ist
die Zone, die jeder Aufbau hat. Weitere Zonen legt der Benutzer an.
"""

ZONE_ORDER: tuple[str, ...] = (
    "canopy",
    "root_zone",
    "room",
    "intake",
    "exhaust",
    "water_tank",
)
"""Reihenfolge der Zonen in der Dashboard-Gruppierung (WP-164, Produktkonzept §8).

**Nicht alphabetisch, sondern von der Pflanze nach aussen.** Die Frage, mit der jemand
das Dashboard oeffnet, lautet „wie ist es im Bestand?" — die Canopy steht deshalb oben,
der Wurzelraum darunter, die Anlagentechnik dahinter. Eine Zone, die hier nicht
aufgezaehlt ist, folgt nach ihrem Namen; sie ist deshalb nicht weniger richtig.
"""

QUANTITY_ORDER: tuple[str, ...] = (
    "temperature",
    "humidity",
    "vpd",
    "substrate_moisture",
    "co2",
    "ppfd",
    "light",
    "leaf_temperature",
    "leaf_vpd",
    "water_temperature",
    "ec",
    "ph",
)
"""Reihenfolge der Messgroessen innerhalb einer Zone.

Dieselbe Ueberlegung wie bei den Zonen: Temperatur, Feuchte und das daraus gerechnete
VPD gehoeren zusammen und stehen vorn, weil sie zusammen gelesen werden. Was fehlt,
folgt nach seinem Schluessel.
"""

DASHBOARD_DERIVED: tuple[Metric, ...] = (Metric.VPD, Metric.LEAF_VPD)
"""Berechnete Kennzahlen, die in der Zonengruppierung wie ein Messwert erscheinen.

**Nur die, die eine eigene Groesse mit Zielbereich sind.** VPD hat in jeder Phasenvorlage
ein Band und wird beurteilt wie eine Messung; Taupunkt und absolute Feuchte sind
Hilfsgroessen zum Verstehen einer Abweichung und gehoeren nicht als vierte Kachel neben
die Temperatur. Beide tragen die Zone ihrer Eingangswerte — sie werden je Zone gerechnet
(`DerivedMetricsEngine._climate_metrics`), und genau das macht die Gruppierung erst
moeglich.
"""


# ── Schemas ─────────────────────────────────────────────────────────────────────


class ZoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    """Sprechender Schlüssel wie `canopy` oder `root_zone`. Er steht in MQTT-Topics
    (Spec §45) und soll dort nicht kodiert werden müssen."""

    name: str = Field(min_length=1, max_length=80)
    description: str | None = None


class ZoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str
    key: str
    name: str
    description: str | None


class PhaseIn(BaseModel):
    """Eine Wachstumsphase (Spec §12)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    ordinal: int = Field(ge=0)
    planned_days: int | None = Field(default=None, ge=1)
    targets: dict[str, dict[str, float]] = Field(default_factory=dict)
    """Zielbereiche je Messgröße: `{"temperature": {"min": 22, "target": 25, "max": 28}}`.
    Nie im Code — deshalb hier (Spec §12)."""

    light_schedule: dict[str, Any] = Field(default_factory=dict)
    """Lichtplan, z. B. `{"on": "06:00", "off": "00:00", "ramp_min": 15}`. Leer heisst
    kein Plan — die meisten Phasen haben keinen."""

    @model_validator(mode="after")
    def _light_schedule_is_readable(self) -> Self:
        """Prüft den Plan hier, nicht erst beim Schalten.

        Ohne das landet ein Tippfehler in der Datenbank und fällt erst auf, wenn das
        Licht ausbleibt — und dann sucht man an der Lampe.
        """
        if self.light_schedule:
            try:
                schedule_from(dict(self.light_schedule))
            except ValueError as error:
                raise ValueError(f"Lichtplan unlesbar: {error}") from error
        return self


class PhaseUpdate(BaseModel):
    """Änderung einer Phase (Spec §12).

    Zielbereiche, Lichtplan, Dauer, Name und Startzeitpunkt (WP-535). Der Name darf
    geändert werden, weil Vorlagen ihn nur als Standard vergeben (z. B. „flowering“ bei
    einer Automatiksorte); bereits geschriebene Timeline-Einträge behalten den alten
    Text. `ordinal` bleibt aussen vor — es ist die Position der Phase im Grow.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=60)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    """Start und Ende lassen sich korrigieren (WP-537). Ausdrücklich `null` für beide setzt
    die Phase zurück auf „geplant“."""
    planned_days: int | None = Field(default=None, ge=1)
    targets: dict[str, dict[str, float]] | None = None
    light_schedule: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _light_schedule_is_readable(self) -> Self:
        if self.light_schedule:
            try:
                schedule_from(dict(self.light_schedule))
            except ValueError as error:
                raise ValueError(f"Lichtplan unlesbar: {error}") from error
        return self

    @model_validator(mode="after")
    def _targets_are_satisfiable(self) -> Self:
        """Ein Zielbereich, dessen Grenzen sich widersprechen, ist unerfüllbar (WP-140).

        `min 60 / max 50` ist kein Zielbereich, sondern ein Dauerzustand „ausserhalb": der
        Alert steht sofort und geht nie weg. Dass jemand das beim Tippen erzeugt, ist
        wahrscheinlich — zwei Felder nebeneinander, eine Zahl vertauscht.

        **Dieselbe Prüfung wie beim Import einer Vorlage.** Sie kommt aus
        `grow.phase_templates`, damit es nicht zwei Fassungen derselben Regel gibt.
        """
        if self.targets is None:
            return self
        problems = target_problems("", self.targets)
        if problems:
            # Ohne Phasen-Etikett: hier geht es um genau eine Phase, und die steht im Pfad.
            raise ValueError("; ".join(problem.removeprefix("Phase , ") for problem in problems))
        return self


class PhaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str
    name: str
    ordinal: int
    started_at: datetime | None
    ended_at: datetime | None
    planned_days: int | None
    targets: dict[str, Any]
    light_schedule: dict[str, Any]


class GrowIn(BaseModel):
    """Anlage eines Grows (Spec §11)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    started_at: date | None = None
    """Fehlt es, gilt heute."""

    number: int | None = Field(default=None, ge=1)
    """Laufende Nummer. Fehlt sie, wird die nächste freie genommen — damit niemand
    beim Anlegen nachsehen muss, welche schon belegt ist."""

    plant_count: int = Field(default=1, ge=1)
    genetics: str | None = Field(default=None, max_length=160)
    medium: str | None = Field(default=None, max_length=80)
    container_size_l: float | None = Field(default=None, gt=0.0)
    notes: str | None = None
    electricity_price_per_kwh: float | None = Field(default=None, ge=0.0)

    autonomy_level: int = Field(default=0, ge=0, le=5)
    """Autonomie-Level (Spec §3). Vorgabe 0: ein neuer Grow steuert nichts, bis der
    Benutzer es ausdrücklich erlaubt."""

    is_experiment: bool = False
    experiment_question: str | None = None
    experiment_primary_metric: str | None = Field(default=None, max_length=120)
    baseline_grow_id: str | None = None

    zones: list[ZoneIn] = Field(default_factory=list)
    phases: list[PhaseIn] = Field(default_factory=list)


class GrowUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    status: GrowStatus | None = None
    ended_at: date | None = None
    plant_count: int | None = Field(default=None, ge=1)
    genetics: str | None = None
    medium: str | None = None
    container_size_l: float | None = Field(default=None, gt=0.0)
    notes: str | None = None
    electricity_price_per_kwh: float | None = Field(default=None, ge=0.0)
    autonomy_level: int | None = Field(default=None, ge=0, le=5)
    is_experiment: bool | None = None
    experiment_question: str | None = None
    experiment_primary_metric: str | None = None
    baseline_grow_id: str | None = None
    """Vergleichs-Grow des Experiments (Spec §43).

    Fehlte hier bis WP-030c und war nur beim Anlegen setzbar — man konnte ein Experiment
    also nicht nachträglich mit einer Baseline versehen, und das ist die Reihenfolge, in
    der es tatsächlich passiert: erst läuft ein Grow, dann fällt jemandem der Vergleich
    ein. `extra="forbid"` hat den Versuch mit 422 abgelehnt, was richtig war und die Lücke
    sichtbar gemacht hat.
    """


class GrowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    number: int
    name: str
    status: GrowStatus
    started_at: date
    ended_at: date | None
    plant_count: int
    genetics: str | None
    medium: str | None
    container_size_l: float | None
    notes: str | None
    autonomy_level: int
    electricity_price_per_kwh: float | None
    is_experiment: bool
    experiment_question: str | None
    experiment_primary_metric: str | None
    baseline_grow_id: str | None
    """Zugeordnetes Saatgutprofil (WP-256/257) — `None` ist der Normalzustand."""
    day: int
    """Laufender Tag, wie in Spec §23 ("DAY 47")."""


def _heute(context: AppContext) -> date:
    """Das heutige Datum **in der Zone der Anlage** (WP-125).

    Bis WP-125 stand an fuenf Stellen `context.clock.now().date()`, und das schneidet einen
    UTC-Zeitstempel in UTC ab. In Mitteleuropa hiess das: zwischen Mitternacht und 02:00
    gilt noch der Vortag. Auf dem Schirm sprang die Tagesnummer eines Grows damit nicht um
    Mitternacht, sondern um zwei Uhr morgens — und ein Grow, den jemand um halb eins
    anlegte, begann laut Datenbank am Vortag.

    **Ein Grow ist ein Ding der Ortszeit.** `Grow.started_at` ist ein reines Datum ohne
    Zone: der Tag, an dem der Gaertner angefangen hat. Was damit verrechnet wird, muss aus
    derselben Zone kommen.
    """
    return context.clock.now().astimezone(context.settings.zone).date()


def _to_grow_out(grow: Grow, today: date) -> GrowOut:
    return GrowOut(
        **{key: getattr(grow, key) for key in GrowOut.model_fields if key != "day"},
        day=(min(today, grow.ended_at or today) - grow.started_at).days + 1,
    )


# ── Grows ───────────────────────────────────────────────────────────────────────


@router.get("", response_model=list[GrowOut], summary="Grows auflisten")
async def list_grows(
    session: SessionDep,
    context: ContextDep,
    status_filter: GrowStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[GrowOut]:
    query = select(Grow).order_by(Grow.number.desc()).limit(limit)
    if status_filter is not None:
        query = query.where(Grow.status == status_filter)
    today = _heute(context)
    return [_to_grow_out(grow, today) for grow in (await session.scalars(query)).all()]


@router.post(
    "", response_model=GrowOut, status_code=status.HTTP_201_CREATED, summary="Grow anlegen"
)
async def create_grow(
    payload: GrowIn, request: Request, session: SessionDep, context: ContextDep
) -> GrowOut:
    """Legt einen Grow an — mit Zonen und Phasen in einem Aufruf.

    Ohne Zonen bekommt er eine Canopy-Zone: ein Grow ohne Zone kann keine Sensoren
    sinnvoll zuordnen (Spec §22).
    """
    if payload.autonomy_level != 0:
        refuse_agent(request, "einen Grow mit Autonomie-Level anlegen")
    number = payload.number
    if number is None:
        highest = await session.scalar(select(func.max(Grow.number)))
        number = (highest or 0) + 1
    elif await session.scalar(select(Grow).where(Grow.number == number)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Grow-Nummer {number} ist belegt",
        )

    today = _heute(context)
    grow = Grow(
        number=number,
        name=payload.name,
        status=GrowStatus.ACTIVE,
        started_at=payload.started_at or today,
        plant_count=payload.plant_count,
        genetics=payload.genetics,
        medium=payload.medium,
        container_size_l=payload.container_size_l,
        notes=payload.notes,
        electricity_price_per_kwh=payload.electricity_price_per_kwh,
        autonomy_level=payload.autonomy_level,
        is_experiment=payload.is_experiment,
        experiment_question=payload.experiment_question,
        experiment_primary_metric=payload.experiment_primary_metric,
        baseline_grow_id=payload.baseline_grow_id,
    )
    session.add(grow)
    await session.flush()

    zones = payload.zones or [ZoneIn(key=DEFAULT_ZONE_KEY, name="Canopy")]
    for zone in zones:
        session.add(Zone(grow_id=grow.id, **zone.model_dump()))

    for index, phase in enumerate(payload.phases):
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name=phase.name,
                ordinal=phase.ordinal,
                planned_days=phase.planned_days,
                targets=phase.targets,
                light_schedule=phase.light_schedule,
                # Nur die erste Phase läuft; die übrigen warten.
                started_at=context.clock.now() if index == 0 else None,
            )
        )

    await session.commit()
    return _to_grow_out(grow, today)


async def _require_grow(session: SessionDep, grow_id: str) -> Grow:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    return grow


class CompareRowOut(BaseModel):
    metric: str
    unit: str | None
    direction: str
    """Ob ein größerer Wert besser ist — oder ob es keine Richtung gibt.

    Bei manuellen Eingriffen gibt es **keine**: wenige können eine gut eingestellte
    Anlage bedeuten oder einen Grow, um den sich niemand gekümmert hat.
    """

    values: list[float | None]
    """Je Grow ein Wert. `null` heisst **nicht erfasst** und ausdrücklich nicht 0."""

    per_day: bool


class CompareOut(BaseModel):
    """Der Vergleich aus Spec §42."""

    grow_ids: list[str]
    columns: list[str]
    rows: list[CompareRowOut]
    caveats: list[str]
    """Was den Vergleich schief macht.

    Der wichtigste Teil der Antwort: ohne diese Liste liest jemand aus „83 kWh gegen
    94 kWh" eine Verbesserung, die nur eine kürzere Laufzeit ist.
    """


@router.get("/compare", response_model=CompareOut, summary="Grows vergleichen")
async def compare_grows(
    session: SessionDep,
    context: ContextDep,
    ids: str = Query(description="Grow-IDs, mit Komma getrennt (mindestens zwei)."),
) -> CompareOut:
    """Stellt mehrere Grows nebeneinander (Spec §42).

    **Es gibt keinen Sieger.** Zwei Grows unterscheiden sich in Dauer, Genetik, Jahreszeit
    und Aufmerksamkeit; aus einem Unterschied folgt keine Ursache. Die Antwort nennt darum
    Einschränkungen (`caveats`) und je Kennzahl eine Richtung nur dort, wo sie eindeutig
    ist. Die Frage aus §42 beantwortet das Experiment-Framework (§43, WP-030c).

    Jede Kennzahl steht **absolut und je Tag**, wo das sinnvoll ist: ein Grow, der 60 Tage
    lief, verbraucht weniger als einer mit 104 Tagen, ohne sparsamer zu sein.

    **Diese Route steht vor `/grows/{grow_id}`.** FastAPI prüft in Deklarationsreihenfolge;
    weiter unten fängt der Pfad-Parameter sie ab, und `/grows/compare` antwortet mit
    „Grow unbekannt" (live geprüft, so passiert).
    """
    wanted = [item.strip() for item in ids.split(",") if item.strip()]
    if len(wanted) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Für einen Vergleich braucht es mindestens zwei Grows (ids=a,b).",
        )
    if len(set(wanted)) != len(wanted):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Ein Grow kann nicht mit sich selbst verglichen werden.",
        )

    # Eine Abfrage statt einer je ID (Review P3). Die Reihenfolge kommt danach aus `wanted`
    # und nicht aus der Datenbank: der Aufrufer bestimmt, welcher Grow in welcher Spalte
    # steht, und `IN` gibt keine Reihenfolge zurück.
    gefunden = {
        grow.id: grow
        for grow in (await session.scalars(select(Grow).where(Grow.id.in_(wanted)))).all()
    }
    fehlend = [grow_id for grow_id in wanted if grow_id not in gefunden]
    if fehlend:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Grow '{fehlend[0]}' unbekannt",
        )
    grows = [gefunden[grow_id] for grow_id in wanted]

    result = await compare_reports(
        session, grows, now=context.clock.now(), zone=context.settings.zone
    )
    return CompareOut(
        grow_ids=wanted,
        columns=result.columns,
        rows=[
            CompareRowOut(
                metric=row.metric,
                unit=row.unit,
                direction=row.direction,
                values=[None if value is None else round(value, 2) for value in row.values],
                per_day=row.per_day,
            )
            for row in result.rows
        ],
        caveats=result.caveats,
    )


@router.get("/{grow_id}", response_model=GrowOut, summary="Einzelner Grow")
async def get_grow(grow_id: str, session: SessionDep, context: ContextDep) -> GrowOut:
    grow = await _require_grow(session, grow_id)
    return _to_grow_out(grow, _heute(context))


@router.patch("/{grow_id}", response_model=GrowOut, summary="Grow aendern")
async def update_grow(
    grow_id: str,
    payload: GrowUpdate,
    request: Request,
    session: SessionDep,
    context: ContextDep,
) -> GrowOut:
    grow = await _require_grow(session, grow_id)
    changes = payload.model_dump(exclude_unset=True)

    # **Den Autonomie-Level darf nur ein `admin` ändern** (§3, §57, WP-031b). Die Prüfung
    # steht hier und nicht in der Middleware, weil derselbe Pfad auch den Namen eines Grows
    # ändert: ein Pfad sagt nicht immer, was eine Anfrage tut. Wer Geräte bedienen darf,
    # soll nicht die Stufe hochsetzen können, auf der die Anlage selbst schaltet.
    if "autonomy_level" in changes:
        refuse_agent(request, "den Autonomie-Level ändern")
        require_admin(request, "den Autonomie-Level ändern")

    # Ein abgeschlossener Grow braucht ein Enddatum, sonst läuft der Tageszähler
    # weiter und der Report rechnet mit einer falschen Dauer (Spec §41).
    if changes.get("status") is GrowStatus.COMPLETED and grow.ended_at is None:
        changes.setdefault("ended_at", _heute(context))

    baseline_id = changes.get("baseline_grow_id")
    if baseline_id is not None:
        if baseline_id == grow_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Ein Grow kann nicht seine eigene Baseline sein — das vergleicht nichts.",
            )
        if await session.get(Grow, baseline_id) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unbekannter Baseline-Grow '{baseline_id}'",
            )

    previous_level = grow.autonomy_level
    for key, value in changes.items():
        setattr(grow, key, value)
    # **Ein Stufenwechsel über die Trockenlauf-Grenze gleicht die Regeln des AI-Modus an**
    # (WP-374b) — sonst widerspricht die abgeleitete Anzeige dem gespeicherten Zustand.
    if ai_mode.crosses_dry_run_boundary(previous_level, grow.autonomy_level):
        await session.flush()
        await ai_mode.sync_level(session, grow, context.clock.now())
    await session.commit()
    return _to_grow_out(grow, _heute(context))


@router.delete(
    "/{grow_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Leeren Grow ohne Historie verwerfen",
)
async def delete_grow(grow_id: str, session: SessionDep) -> Response:
    """Verwirft einen Grow, der noch keine Historie hat — der „falsch angelegt"-Fall.

    **Das ist nicht der kanonische Löschpfad (WP-379).** Wer einen Grow mit Historie
    dauerhaft löschen will, nutzt `POST /grows/{grow_id}/purge` (Grow zuerst
    abschliessen/abbrechen, Bestätigung mit dem Grow-Namen, Admin-Recht) — der Pfad, der
    dieselben Datenarten löscht, die `GET /grows/{grow_id}/deletion` vorher zeigt,
    Hardware entkoppelt statt löscht, Aggregate bereinigt und Bilddateien vom Storage
    entfernt. Dieser Endpunkt hier kann das alles nicht (kein Storage-Zugriff, keine
    Hardware-Entkopplung, keine Aggregat-Bereinigung) — er existiert ausschliesslich für
    den historienlosen Fall, in dem es nichts davon aufzuräumen gibt.

    Hat der Grow Historie, antwortet der Endpunkt mit **409** und nennt die Zahlen —
    ohne Möglichkeit, das zu erzwingen. Vor WP-379 gab es hier einen `force`-Parameter,
    der Historie trotzdem mitgelöscht hat, dabei aber Hardware zerstört (statt entkoppelt)
    und Bilddateien auf dem Storage zurückliess: ein zweiter, unvollständiger
    „dauerhaft löschen"-Weg neben `purge`, der demselben Benutzerwunsch widersprechend
    diente. Der Weg für Historie ist jetzt ausschliesslich `PATCH {"status": "completed"}`
    oder `"aborted"`, danach `purge`.
    """
    from devices.models import DeviceOutput
    from media.models import Image
    from sensors.models import Measurement, Sensor

    grow = await _require_grow(session, grow_id)
    await refuse_if_history(
        session,
        force=False,
        what="Grow",
        identifier=f"#{grow.number} {grow.name}",
        counts={
            "Messwerte": await count_rows(session, Measurement, grow_id=grow_id),
            "Sensoren": await count_rows(session, Sensor, grow_id=grow_id),
            # Ohne Fremdschlüssel bliebe die Geräte-Historie nach dem Löschen verwaist (WP-446).
            "Ausgangswerte": await count_rows(session, DeviceOutput, grow_id=grow_id),
            # Bilder sind Historie wie Messwerte (§41) und in Gigabyte gerechnet der
            # größte Teil davon. Sie hier nicht zu zählen hiesse, dass „Grow
            # löschen" still 90 Tage Aufnahmen mitnimmt (ADR-0009).
            "Bilder": await count_rows(session, Image, grow_id=grow_id),
        },
        instead=(
            "Ohne Datenverlust: den Grow abschliessen oder abbrechen, danach über "
            '"Grow endgültig löschen" vollständig entfernen — er bleibt bis dahin '
            "vollständig nachlesbar."
        ),
    )
    await session.delete(grow)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class GrowPurgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: str


@router.get("/{grow_id}/deletion", summary="Umfang der vollständigen Löschung")
async def deletion_preview(grow_id: str, session: SessionDep, request: Request) -> dict[str, Any]:
    from grow.deletion import inventory

    require_admin(request, "einen Grow vollständig zu löschen")
    grow = await _require_grow(session, grow_id)
    return {
        "counts": await inventory(session, grow_id),
        "allowed": grow.status in (GrowStatus.COMPLETED, GrowStatus.ABORTED),
    }


@router.post("/{grow_id}/purge", summary="Grow und sämtliche zugehörigen Daten löschen")
async def purge_grow(
    grow_id: str,
    payload: GrowPurgeIn,
    session: SessionDep,
    context: ContextDep,
    request: Request,
) -> dict[str, Any]:
    from grow.deletion import purge
    from media.storage import build_store

    require_admin(request, "einen Grow vollständig zu löschen")
    grow = await session.scalar(select(Grow).where(Grow.id == grow_id).with_for_update(of=Grow))
    if grow is None:
        raise HTTPException(404, "Grow unbekannt")
    if grow.status not in (GrowStatus.COMPLETED, GrowStatus.ABORTED):
        raise HTTPException(409, "Bitte den Grow zuerst abschließen oder abbrechen.")
    if payload.confirmation != grow.name:
        raise HTTPException(422, "Der eingegebene Name stimmt nicht mit dem Grow überein.")
    from devices.models import Device, DeviceState

    powered = await session.scalar(
        select(Device.id)
        .join(DeviceState)
        .where(
            Device.grow_id == grow_id,
            DeviceState.power.is_(True),
        )
        .limit(1)
    )
    if powered:
        raise HTTPException(
            409, "Bitte zugeordnete Geräte zuerst ausschalten, bevor der Grow gelöscht wird."
        )
    store, problem = build_store(context.settings, context.clock.now())
    if store is None:
        # Kein stilles Ausweichen (WP-515): die Bildablage liegt gerade auf einem Stick,
        # der nicht steckt — löschen ohne sie zu erreichen würde Bilder zurücklassen.
        raise HTTPException(503, f"Löschung konnte nicht vorbereitet werden: {problem}")
    try:
        device_ids, complete = await purge(session, grow, store)
    except OSError as error:
        raise HTTPException(
            503, "Löschung konnte nicht vorbereitet werden. Bitte erneut versuchen."
        ) from error
    for device_id in device_ids:
        await context.devices.forget(device_id)
    return {"deleted": True, "media_cleanup_pending": not complete}


# ── Zonen (Spec §22) ────────────────────────────────────────────────────────────


@router.get("/{grow_id}/zones", response_model=list[ZoneOut], summary="Zonen")
async def list_zones(grow_id: str, session: SessionDep) -> list[Zone]:
    await _require_grow(session, grow_id)
    return list(
        (
            await session.scalars(select(Zone).where(Zone.grow_id == grow_id).order_by(Zone.key))
        ).all()
    )


@router.post(
    "/{grow_id}/zones",
    response_model=ZoneOut,
    status_code=status.HTTP_201_CREATED,
    summary="Zone anlegen",
)
async def create_zone(grow_id: str, payload: ZoneIn, session: SessionDep) -> Zone:
    await _require_grow(session, grow_id)
    existing = await session.scalar(
        select(Zone).where(Zone.grow_id == grow_id, Zone.key == payload.key)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Zone '{payload.key}' existiert in diesem Grow bereits",
        )
    zone = Zone(grow_id=grow_id, **payload.model_dump())
    session.add(zone)
    await session.commit()
    return zone


@router.delete(
    "/{grow_id}/zones/{zone_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Zone entfernen",
)
async def delete_zone(grow_id: str, zone_id: str, session: SessionDep) -> Response:
    zone = await session.get(Zone, zone_id)
    if zone is None or zone.grow_id != grow_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Zone unbekannt")
    await session.delete(zone)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Sensoren und Geräte in ein neues Grow übernehmen ───────────────────────────


class AdoptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_grow_id: str
    """Das Grow, dessen Sensoren und Geräte übernommen werden (z. B. das abgeschlossene)."""


class AdoptOut(BaseModel):
    sensors: int
    devices: int
    zones_created: list[str]


@router.post(
    "/{grow_id}/adopt",
    response_model=AdoptOut,
    summary="Sensoren und Geräte aus einem früheren Grow übernehmen",
)
async def adopt_from_grow(grow_id: str, payload: AdoptIn, session: SessionDep) -> AdoptOut:
    """Hängt Sensoren und Geräte um, statt sie zu löschen und neu anzulegen.

    Typischer Fall: Grow abschliessen, im gleichen Zelt neu anfangen. Konfiguration,
    Kalibrierung und Node-Zuordnung bleiben erhalten. Die Zonen gehören zum Grow und
    werden unter gleichem Schlüssel im Ziel angelegt, falls sie dort fehlen. Bereits
    gespeicherte Messwerte tragen ihr Grow selbst und bleiben beim alten Grow.
    """
    from devices.models import Device
    from sensors.models import Sensor

    if payload.from_grow_id == grow_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Quelle und Ziel sind dasselbe Grow",
        )
    await _require_grow(session, grow_id)
    await _require_grow(session, payload.from_grow_id)

    zone_ids: dict[str, str] = {}
    created: list[str] = []

    async def target_zone(old_zone_id: str | None) -> str | None:
        if old_zone_id is None:
            return None
        if old_zone_id not in zone_ids:
            old = await session.get(Zone, old_zone_id)
            if old is None:
                return None
            existing = await session.scalar(
                select(Zone).where(Zone.grow_id == grow_id, Zone.key == old.key)
            )
            if existing is None:
                existing = Zone(
                    grow_id=grow_id, key=old.key, name=old.name, description=old.description
                )
                session.add(existing)
                await session.flush()
                created.append(old.key)
            zone_ids[old_zone_id] = existing.id
        return zone_ids[old_zone_id]

    sensors = list(
        (await session.scalars(select(Sensor).where(Sensor.grow_id == payload.from_grow_id))).all()
    )
    devices = list(
        (await session.scalars(select(Device).where(Device.grow_id == payload.from_grow_id))).all()
    )
    for item in (*sensors, *devices):
        item.zone_id = await target_zone(item.zone_id)
        item.grow_id = grow_id
    await session.commit()
    return AdoptOut(sensors=len(sensors), devices=len(devices), zones_created=created)


# ── Phasen (Spec §12) ───────────────────────────────────────────────────────────


@router.get("/{grow_id}/phases", response_model=list[PhaseOut], summary="Phasen")
async def list_phases(grow_id: str, session: SessionDep) -> list[GrowPhase]:
    await _require_grow(session, grow_id)
    return list(
        (
            await session.scalars(
                select(GrowPhase).where(GrowPhase.grow_id == grow_id).order_by(GrowPhase.ordinal)
            )
        ).all()
    )


@router.post(
    "/{grow_id}/phases",
    response_model=PhaseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Phase anlegen",
)
async def create_phase(grow_id: str, payload: PhaseIn, session: SessionDep) -> GrowPhase:
    await _require_grow(session, grow_id)
    clash = await session.scalar(
        select(GrowPhase).where(GrowPhase.grow_id == grow_id, GrowPhase.ordinal == payload.ordinal)
    )
    if clash is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Position {payload.ordinal} ist in diesem Grow belegt",
        )
    phase = GrowPhase(grow_id=grow_id, **payload.model_dump())
    session.add(phase)
    await session.commit()
    return phase


@router.patch(
    "/{grow_id}/phases/{phase_id}",
    response_model=PhaseOut,
    summary="Phase aendern",
)
async def update_phase(
    grow_id: str, phase_id: str, payload: PhaseUpdate, session: SessionDep
) -> GrowPhase:
    """Zielbereiche und Lichtplan einer Phase ändern.

    Auch für die **laufende** Phase erlaubt: ein Grow läuft Wochen, und ein Zielwert,
    den man erst unterwegs besser weiss, soll nicht bis zur nächsten Phase warten
    müssen. Die Änderung wirkt beim nächsten Regelzyklus.
    """
    phase = await session.get(GrowPhase, phase_id)
    if phase is None or phase.grow_id != grow_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Phase unbekannt")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(phase, key, value)
    if "started_at" in changes or "ended_at" in changes:
        if phase.ended_at is not None and phase.started_at is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Eine Phase ohne Start kann kein Ende haben",
            )
        if (
            phase.ended_at is not None
            and phase.started_at is not None
            and phase.ended_at < phase.started_at
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Das Ende liegt vor dem Start",
            )
        if phase.started_at is not None and phase.ended_at is None:
            other = await session.scalar(
                select(GrowPhase).where(
                    GrowPhase.grow_id == grow_id,
                    GrowPhase.id != phase.id,
                    GrowPhase.started_at.is_not(None),
                    GrowPhase.ended_at.is_(None),
                )
            )
            if other is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Phase „{other.name}“ läuft noch — wechsle die Phase, "
                    "statt zwei gleichzeitig laufen zu lassen",
                )
    await session.commit()
    return phase


class PhaseChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase_id: str
    note: str | None = None


@router.post(
    "/{grow_id}/phases/activate",
    response_model=PhaseOut,
    summary="Phase wechseln",
)
async def activate_phase(
    grow_id: str, payload: PhaseChange, session: SessionDep, context: ContextDep
) -> GrowPhase:
    """Beendet die laufende Phase und startet die angegebene (Spec §12, §25).

    Damit gelten sofort die Zielbereiche der neuen Phase — sie kommen aus der Phase,
    nie aus dem Code. Der Wechsel wird als Ereignis festgehalten, weil er in der
    Timeline stehen muss (§25) und weil eine Klimaauswertung ohne ihn nicht
    interpretierbar ist.
    """
    await _require_grow(session, grow_id)
    phase = await session.get(GrowPhase, payload.phase_id)
    if phase is None or phase.grow_id != grow_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Phase unbekannt")

    now = context.clock.now()
    running = (
        await session.scalars(
            select(GrowPhase).where(
                GrowPhase.grow_id == grow_id,
                GrowPhase.started_at.is_not(None),
                GrowPhase.ended_at.is_(None),
            )
        )
    ).all()
    previous = [item.name for item in running if item.id != phase.id]
    for item in running:
        if item.id != phase.id:
            item.ended_at = now

    phase.started_at = phase.started_at or now
    phase.ended_at = None

    session.add(
        GrowEvent(
            grow_id=grow_id,
            occurred_at=now,
            type="grow_phase_changed",
            title=f"Phase gewechselt zu {phase.name}",
            note=payload.note,
            payload={"to": phase.name, "from": previous},
        )
    )

    # **Der Regelsatz des AI-Modus gilt nur für seine Phase.** Er wird deshalb hier neu
    # gebaut — und dabei neu angelegt, nicht aktualisiert: der Reglerzustand muss weg,
    # sonst trägt der Integralanteil den Sollwert der alten Phase minutenlang mit.
    #
    # **Der Flush ist nicht kosmetisch.** Die Session läuft mit `autoflush=False`
    # (`core/database.py`), und `ai_mode.rebuild` fragt die laufende Phase über eine
    # Abfrage ab. Ohne den Flush sieht sie die *alte* Phase — der Modus baut dann
    # anstandslos den Regelsatz, den er schon hatte, und niemand merkt es, weil alles
    # nach Erfolg aussieht.
    await session.flush()

    grow = await session.get(Grow, grow_id)
    if grow is not None and grow.ai_mode_enabled:
        report = await ai_mode.rebuild(session, grow, now)
        if not report.ok:
            # Nicht abbrechen: der Phasenwechsel ist die Aussage des Benutzers und
            # gilt. Dass der Modus danach nicht mehr bauen kann, ist eine zweite
            # Nachricht — und sie steht in der Timeline, nicht in einem 400er.
            session.add(
                GrowEvent(
                    grow_id=grow_id,
                    occurred_at=now,
                    type="ai_mode_stalled",
                    title="AI-Modus konnte für die neue Phase keinen Regelsatz bauen",
                    payload={"phase": phase.name, "probleme": report.problems},
                )
            )
    await session.commit()
    return phase


# ── Dashboard (Spec §23) ────────────────────────────────────────────────────────


class DashboardReading(BaseModel):
    quantity: str
    value: float | None
    unit: str
    zone: str | None
    """Schlüssel der Zone (`canopy`), nicht ihr Name — er steht so in MQTT-Topics."""

    zone_name: str | None = None
    """Der Name, den der Benutzer der Zone gegeben hat (`Wurzelraum`).

    Der Schlüssel ist stabil und maschinenlesbar, der Name ist der, unter dem jemand
    seine Zone kennt. Eine Oberfläche, die den Schlüssel anzeigt, zeigt eine
    Verwaltungsangabe statt eines Ortes.
    """

    stale: bool
    target_min: float | None = None
    target: float | None = None
    target_max: float | None = None
    in_range: bool | None = None


class DashboardQuantity(BaseModel):
    """Eine Messgröße **an einem Ort** — der Baustein der Zonengruppierung (WP-164)."""

    quantity: str
    sensor_id: str | None = None
    value: float | None
    unit: str
    stale: bool
    derived: bool
    """Gerechnet statt gemessen (VPD). Eine Ansicht soll das sagen können; für die
    Beurteilung macht es keinen Unterschied, für die Fehlersuche jeden."""

    target_min: float | None = None
    target: float | None = None
    target_max: float | None = None
    state: str = "unknown"
    """`ok`, `above`, `below`, `stale`, `measured` — dasselbe Vokabular wie unter
    `/monitoring`, aus derselben Funktion (`sensors.metrics.range_state`)."""

    measured_at: datetime | None = None
    """Wann der zugrundeliegende Sensor sich zuletzt gemeldet hat. `None` bei einer
    gerechneten Grösse (`derived=True`, z. B. VPD) — die hat keinen eigenen Sensor,
    ihr „zuletzt gemeldet" wäre das jüngste ihrer Eingänge und würde eine Genauigkeit
    behaupten, die sie nicht hat."""


class DashboardZone(BaseModel):
    """Ein Ort und alles, was dort gemessen wird (Produktkonzept §8).

    **Die Zone ist der tragende Begriff, nicht die Messgröße.** 21,4 °C im Raum und
    25,2 °C im Bestand sind zur selben Zeit beide richtig; eine Liste, die beide
    Temperaturen nebeneinander stellt, behauptet einen Widerspruch. Die Frage, mit der
    jemand das Dashboard öffnet, lautet „wie ist es im Bestand?" — und die lässt sich
    nur beantworten, wenn die Werte nach Ort sortiert sind.
    """

    key: str | None
    """`None` für Sensoren ohne Zone. Die Gruppe muss existieren: ein automatisch
    angelegter Sensor hat noch keinen Ort, und ihn unsichtbar zu machen, hiesse den
    Wert zu verschweigen (WP-161)."""

    name: str | None
    quantities: list[DashboardQuantity]


class DashboardDevice(BaseModel):
    device_id: str
    name: str
    type: str
    output: float
    power: bool
    usable: bool
    health: str
    dimmable: bool


class DashboardAlert(BaseModel):
    severity: str
    code: str
    message: str
    duration_s: int | None


class DashboardLight(BaseModel):
    """Tag oder Nacht — dieselbe Herkunft wie `LightInfo` in `api/v1/monitoring.py`."""

    lights_on: bool
    source: str
    description: str


class Dashboard(BaseModel):
    """Die Ansicht aus Spec §23, in einem Aufruf.

    Eine Oberfläche, die dafür sechs Endpunkte abfragt, zeigt einen Zustand, den es
    nie gab: die Teile kämen aus verschiedenen Momenten.
    """

    grow: GrowOut
    phase: str | None
    phase_day: int | None
    readings: list[DashboardReading]
    zones: list[DashboardZone]
    """Dieselben Werte, nach Ort gruppiert und beurteilt (WP-164).

    `readings` bleibt daneben stehen: es ist die flache Liste der Sensorwerte, auf der
    Auswertungen, Export und die Safety-Prüfung arbeiten. `zones` ist die Ansicht für
    einen Menschen und enthält zusätzlich die gerechneten Größen.
    """

    metrics: dict[str, float]
    devices: list[DashboardDevice]
    alerts: list[DashboardAlert]
    climate_stability: float | None
    safety_configured: bool
    breach: str | None
    light: DashboardLight
    at: datetime


class OutcomeOut(BaseModel):
    metric_key: str
    metric_label: str
    direction: str
    unit: str | None
    baseline: float | None
    experiment: float | None
    difference: float | None
    percent: float | None
    verdict: str
    """Die Einordnung in einem Satz — nie mehr, als die Daten tragen.

    Der Satz kommt vom Server und nicht aus der Oberfläche, damit er überall gleich
    lautet: eine Aussage über ein Experiment darf nicht davon abhängen, wo man sie liest.
    """


class ExperimentOut(BaseModel):
    """Der Block aus Spec §43, plus Auswertung."""

    grow_id: str
    number: int
    experiment_name: str
    question: str | None
    primary_metric: str | None
    baseline_number: int | None
    baseline_name: str | None
    ready: bool
    outcome: OutcomeOut | None
    caveats: list[str]
    missing: list[str]
    available_metrics: list[dict[str, str]]
    """Welche Primary Metrics ausgewertet werden können.

    Steht in der Antwort, damit die Oberfläche keine eigene Liste führt — sonst kennt sie
    irgendwann eine Kennzahl, die es nicht gibt, oder umgekehrt.
    """


@router.get("/{grow_id}/experiment", response_model=ExperimentOut, summary="Experiment")
async def grow_experiment(grow_id: str, session: SessionDep, context: ContextDep) -> ExperimentOut:
    """Wertet ein Experiment aus (Spec §43).

    **Ein Lauf je Bedingung ist ein Hinweis, kein Beweis.** Zwei Grows unterscheiden sich in
    Genetik, Jahreszeit und Aufmerksamkeit; die Antwort sagt das im Urteilssatz und listet
    die Einschränkungen des Vergleichs (WP-030b). Ein Framework, das aus n=1 ein Resultat
    macht, wäre die gefährlichste Funktion dieses Projekts.

    Fehlt etwas — Frage, Baseline, Primary Metric —, ist das **kein Fehler**: `ready` ist
    dann falsch und `missing` sagt, was fehlt. Eine halb aufgeschriebene Frage ist ein
    normaler Zwischenstand.
    """
    grow = await _require_grow(session, grow_id)
    if not grow.is_experiment:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Der Grow '{grow.name}' ist nicht als Experiment markiert. In den "
                f"Einstellungen als Experiment kennzeichnen, dann Frage, Baseline und "
                f"Primary Metric angeben."
            ),
        )

    report = await build_experiment(
        session, grow, now=context.clock.now(), zone=context.settings.zone
    )
    return ExperimentOut(
        grow_id=report.grow_id,
        number=report.number,
        experiment_name=report.experiment_name,
        question=report.question,
        primary_metric=report.primary_metric,
        baseline_number=report.baseline_number,
        baseline_name=report.baseline_name,
        ready=report.ready,
        outcome=(
            None
            if report.outcome is None
            else OutcomeOut(
                metric_key=report.outcome.metric_key,
                metric_label=report.outcome.metric_label,
                direction=report.outcome.direction,
                unit=report.outcome.unit,
                baseline=_round(report.outcome.baseline),
                experiment=_round(report.outcome.experiment),
                difference=_round(report.outcome.difference),
                percent=_round(report.outcome.percent, 1),
                verdict=report.outcome.verdict,
            )
        ),
        caveats=report.caveats,
        missing=report.missing,
        available_metrics=[{"key": spec.key, "label": spec.label} for spec in PRIMARY_METRICS],
    )


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


class AverageOut(BaseModel):
    quantity: str
    unit: str
    value: float
    samples: int


class PhaseStabilityOut(BaseModel):
    phase: str
    percent: float
    samples: int
    days: float


class InterventionsOut(BaseModel):
    automation: int
    ai: int
    manual: int
    system: int
    total: int


class ReportOut(BaseModel):
    """Der Grow-Report aus Spec §41."""

    grow_id: str
    number: int
    name: str
    status: str
    started_at: date
    ended_at: date | None
    computed_at: datetime
    """Wann gerechnet wurde.

    Der Report wird bei jedem Aufruf neu gerechnet und **nicht eingefroren**: Rechnungen
    kommen verspätet, und ein Wasserposten von nächster Woche gehört noch in diesen
    Grow. Wer einen festen Stand braucht, exportiert ihn (WP-036).
    """

    duration_days: int

    energy_kwh: float
    energy_measured_kwh: float
    energy_estimated_kwh: float
    electricity_cost: float | None
    grow_cost_total: float | None
    currency: str
    water_litres: float | None

    averages: list[AverageOut]
    stability_percent: float | None
    stability_by_phase: list[PhaseStabilityOut]
    """Die Einzelwerte je Phase.

    Stehen dabei, weil die Gesamtzahl je Phase gegen **deren** Zielbereiche gerechnet wird
    und sonst nicht nachvollziehbar wäre. Eine Bewertungszahl, die man nicht
    aufschlüsseln kann, ist keine Bewertung.
    """

    interventions: InterventionsOut
    missing: list[str]
    """Was nicht gerechnet werden konnte, und warum.

    Ein Bericht mit „Water 0.0 L" behauptet, es sei nicht gegossen worden. „Nicht erfasst"
    sagt die Wahrheit.
    """

    summary: str
    """Die Darstellung aus §41, fertig formatiert."""


@router.get("/{grow_id}/report", response_model=ReportOut, summary="Grow-Report")
async def grow_report(grow_id: str, session: SessionDep, context: ContextDep) -> ReportOut:
    """Der Report aus Spec §41.

    Für einen laufenden Grow ist es ein Zwischenstand — dieselbe Rechnung, nur noch nicht
    zu Ende. „Automatisch nach Abschluss" heisst, dass er dann vollständig da ist, nicht
    dass er vorher fehlt.
    """
    grow = await _require_grow(session, grow_id)
    report = await build_report(session, grow, now=context.clock.now(), zone=context.settings.zone)
    return report_to_out(report, currency=context.settings.currency)


def report_to_out(report: GrowReport, *, currency: str) -> ReportOut:
    """Bildet den Report auf das API-Schema ab.

    Eigene Funktion, weil der Export (WP-036a) dieselbe Form braucht: zwei Umwandlungen
    desselben Reports wären zwei Wahrheiten, und die im Export würde als erste veralten.
    """
    return ReportOut(
        grow_id=report.grow_id,
        number=report.number,
        name=report.name,
        status=report.status,
        started_at=report.started_at,
        ended_at=report.ended_at,
        computed_at=report.computed_at,
        duration_days=report.duration_days,
        energy_kwh=round(report.energy.total_kwh, 3),
        energy_measured_kwh=round(report.energy.measured_kwh, 3),
        energy_estimated_kwh=round(report.energy.estimated_kwh, 3),
        electricity_cost=(
            None if report.electricity_cost is None else round(report.electricity_cost, 2)
        ),
        grow_cost_total=(
            None if report.grow_cost_total is None else round(report.grow_cost_total, 2)
        ),
        currency=currency,
        water_litres=report.water_litres,
        averages=[
            AverageOut(
                quantity=average.quantity,
                unit=average.unit,
                value=round(average.value, 2),
                samples=average.samples,
            )
            for average in report.averages
        ],
        stability_percent=(
            None if report.stability_percent is None else round(report.stability_percent, 1)
        ),
        stability_by_phase=[
            PhaseStabilityOut(
                phase=phase.phase,
                percent=round(phase.percent, 1),
                samples=phase.samples,
                days=round(phase.days, 1),
            )
            for phase in report.stability_by_phase
        ],
        interventions=InterventionsOut(
            automation=report.interventions.automation,
            ai=report.interventions.ai,
            manual=report.interventions.manual,
            system=report.interventions.system,
            total=report.interventions.total,
        ),
        missing=report.missing,
        summary=report.describe(),
    )


def _group_by_zone(
    werte: list[tuple[str | None, DashboardQuantity]],
    keys: dict[str, str],
    names: dict[str, str],
) -> list[DashboardZone]:
    """Sortiert Messgrössen nach Ort (WP-164, Produktkonzept §8).

    **Eine Zone ohne Messwert erscheint nicht.** Sie ist ein Ort, an dem niemand messen
    lässt — dafür eine leere Kachelreihe zu zeigen, hiesse einen fehlenden Sensor als
    fehlenden Wert auszugeben. Wer eine Zone angelegt hat und nichts sieht, sieht das
    unter „Messzonen", wo der Sensor auch zugeordnet wird.

    **Die Gruppe ohne Zone steht am Ende und heisst so.** Ein Sensor, den ein Node
    selbst angemeldet hat, hat noch keinen Ort; ihn in die Canopy zu raten wäre eine
    Behauptung über einen Aufbau, den nur der Gärtner kennt.
    """
    gruppen: dict[str | None, list[DashboardQuantity]] = {}
    for zone_id, quantity in werte:
        gruppen.setdefault(zone_id, []).append(quantity)

    def zone_rang(zone_id: str | None) -> tuple[int, str]:
        if zone_id is None:
            return (2, "")
        key = keys.get(zone_id, "")
        if key in ZONE_ORDER:
            return (0, f"{ZONE_ORDER.index(key):02d}")
        return (1, names.get(zone_id, key))

    def quantity_rang(quantity: DashboardQuantity) -> tuple[int, str]:
        if quantity.quantity in QUANTITY_ORDER:
            return (0, f"{QUANTITY_ORDER.index(quantity.quantity):02d}")
        return (1, quantity.quantity)

    return [
        DashboardZone(
            key=keys.get(zone_id or "") if zone_id is not None else None,
            name=names.get(zone_id or "") if zone_id is not None else None,
            quantities=sorted(gruppen[zone_id], key=quantity_rang),
        )
        for zone_id in sorted(gruppen, key=zone_rang)
    ]


@router.get("/{grow_id}/dashboard", response_model=Dashboard, summary="Dashboard")
async def dashboard(grow_id: str, session: SessionDep, context: ContextDep) -> Dashboard:
    from automation.models import Alert

    grow = await _require_grow(session, grow_id)
    now = context.clock.now()
    today = now.date()

    zone_rows = (await session.scalars(select(Zone).where(Zone.grow_id == grow_id))).all()
    zones = {zone.id: zone.key for zone in zone_rows}
    zone_names = {zone.id: zone.name for zone in zone_rows}
    active = await active_targets(session, grow_id, now, context.settings.zone)
    phase, targets = active.phase, active.ranges

    repository = MeasurementRepository(session=session, clock=context.clock)
    readings: list[DashboardReading] = []
    gemessen: list[tuple[str | None, DashboardQuantity]] = []
    for current in await repository.current_values(grow_id):
        target = targets.get(current.sensor_type_id)
        state, _, _ = range_state(current.value, target, current.stale)
        gemessen.append(
            (
                current.zone_id or None,
                DashboardQuantity(
                    quantity=current.sensor_type_id,
                    sensor_id=current.sensor_id,
                    value=current.value,
                    unit=current.unit,
                    stale=current.stale,
                    derived=False,
                    target_min=target.minimum if target else None,
                    target=target.target if target else None,
                    target_max=target.maximum if target else None,
                    state=state,
                    measured_at=current.measured_at,
                ),
            )
        )
        readings.append(
            DashboardReading(
                quantity=current.sensor_type_id,
                value=current.value,
                unit=current.unit,
                zone=zones.get(current.zone_id or ""),
                zone_name=zone_names.get(current.zone_id or ""),
                stale=current.stale,
                target_min=target.minimum if target else None,
                target=target.target if target else None,
                target_max=target.maximum if target else None,
                in_range=(
                    target.contains(current.value)
                    if target is not None and current.value is not None
                    else None
                ),
            )
        )

    engine = DerivedMetricsEngine(
        session=session,
        clock=context.clock,
        stability_cache=context.stability_cache,
        tz=context.settings.zone,
    )
    metric_values = await engine.compute_now(grow_id)
    metrics = {value.metric.value: value.value for value in metric_values}

    # **Die gerechneten Grössen tragen ihre Zone schon** — die Engine rechnet VPD je Zone
    # (`_climate_metrics`). Das flache `metrics` verliert sie: bei zwei Zonen mit
    # Klimasensoren überschreibt dort eine die andere, und das Dashboard zeigte ein VPD
    # ohne Ort. Für `zones` wird die Zone deshalb mitgenommen.
    for value in metric_values:
        if value.metric not in DASHBOARD_DERIVED:
            continue
        target = targets.get(value.metric.value)
        state, _, _ = range_state(value.value, target, False)
        gemessen.append(
            (
                value.zone_id or None,
                DashboardQuantity(
                    quantity=value.metric.value,
                    value=value.value,
                    unit=value.unit,
                    stale=False,
                    derived=True,
                    target_min=target.minimum if target else None,
                    target=target.target if target else None,
                    target_max=target.maximum if target else None,
                    state=state,
                ),
            )
        )

    zone_groups = _group_by_zone(gemessen, zones, zone_names)

    await context.devices.ensure_loaded()
    devices = [
        DashboardDevice(
            device_id=snapshot.device_id,
            name=snapshot.name,
            type=snapshot.type,
            output=snapshot.state.output,
            power=snapshot.state.power,
            usable=snapshot.usable,
            health=snapshot.health.status.value,
            dimmable=snapshot.capabilities.dimming,
        )
        for snapshot in context.devices.snapshots(grow_id)
    ]

    open_alerts = (
        await session.scalars(
            select(Alert)
            .where(Alert.grow_id == grow_id, Alert.resolved_at.is_(None))
            .order_by(Alert.raised_at.desc())
        )
    ).all()

    policy = SafetyPolicy.from_json(dict(grow.safety_limits))
    from automation.safety import SafetyContext

    breach = policy.environment_breach(
        SafetyContext(
            now=now,
            temperature=next((r.value for r in readings if r.quantity == "temperature"), None),
            humidity=next((r.value for r in readings if r.quantity == "humidity"), None),
        )
    )

    return Dashboard(
        grow=_to_grow_out(grow, today),
        phase=phase.name if phase is not None else None,
        phase_day=(
            (now - phase.started_at).days + 1
            if phase is not None and phase.started_at is not None
            else None
        ),
        readings=readings,
        zones=zone_groups,
        metrics=metrics,
        devices=devices,
        alerts=[
            DashboardAlert(
                severity=alert.severity.value,
                code=alert.code,
                message=alert.message,
                duration_s=alert.duration_s,
            )
            for alert in open_alerts
        ],
        climate_stability=metrics.get(Metric.STABILITY_OVERALL.value),
        safety_configured=bool(grow.safety_limits),
        breach=breach,
        light=DashboardLight(
            lights_on=active.light.lights_on,
            source=active.light.source,
            description=active.light.describe(),
        ),
        at=now,
    )
