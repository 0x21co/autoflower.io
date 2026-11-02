"""Phasenüberwachung: ist gerade alles in Ordnung? (WP-089, Spec §12, §21, §23, §38).

**Die Antwort auf eine einzige Frage**, und zwar so, dass man sie ohne Vorwissen lesen
kann: *stimmt es gerade, gemessen an der Phase, in der die Pflanze steht?*

Das Dashboard (`/grows/{id}/dashboard`) zeigt Messwerte und daneben Zielbereiche. Das ist
richtig und bleibt. Diese Ansicht dreht die Blickrichtung um: sie geht von der **Phase**
aus und fragt für jede Grösse, die diese Phase vorschreibt, wie es darum steht — auch für
die, zu der es **keinen Sensor** gibt. Genau die fehlt in einer Liste, die von den
Messwerten ausgeht: was nicht gemessen wird, taucht dort nicht auf, und ein Zielbereich
ohne Sensor sieht dann aus wie einer, der eingehalten wird.

**Es wird nichts gesteuert.** Diese Ansicht ist für eine Anlage gedacht, die nur
beobachtet — der Normalfall nach Spec §77, wenn Licht und Lüfter einem
Hersteller-Controller gehören.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from core.logging import get_logger
from grow.models import Grow, PhaseTemplate
from grow.queries import active_targets
from sensors.metrics import (
    TARGETABLE_METRICS,
    UNITS,
    DerivedMetricsEngine,
    Metric,
    range_state,
    stability_percent_by_light,
)
from sensors.models import Measurement, Sensor, SensorType

log = get_logger(__name__)

router = APIRouter(prefix="/monitoring", tags=["monitoring"])

WINDOW = timedelta(hours=24)
"""Zeitraum für „wie oft war es im Zielbereich".

24 Stunden, weil eine Phase mit Lichtplan genau dann einmal Tag und einmal Nacht enthält.
Ein kürzeres Fenster zeigte je nach Uhrzeit nur eine Hälfte.
"""

LABELS: dict[str, str] = {
    "temperature": "Temperatur",
    "humidity": "Luftfeuchte",
    "vpd": "VPD",
    "co2": "CO₂",
    "ppfd": "Lichtstärke",
    "light": "Helligkeit",
    "ec": "Nährstoffe (EC)",
    "ph": "pH",
    "substrate_moisture": "Substratfeuchte",
    "leaf_temperature": "Blatttemperatur",
    "water_temperature": "Wassertemperatur",
}
"""Klartext statt Feldname. Die Liste ist ein Zusatz, kein Zwang — was fehlt, wird unter
seinem Schlüssel angezeigt."""
DERIVED_TARGETS = {metric.value for metric in TARGETABLE_METRICS}


class QuantityStatus(BaseModel):
    """Wie es um **eine** Grösse steht."""

    quantity: str
    label: str
    unit: str | None
    value: float | None
    measured_at: datetime | None
    target_min: float | None
    target: float | None
    target_max: float | None
    state: str
    """`ok`, `above`, `below`, `stale`, `no_sensor`, `no_input`, `measured`.

    `no_sensor` ist der Zustand, den eine Liste der Messwerte nicht kennt — und der
    wichtigste: ein Zielbereich, den niemand prüft, sieht sonst aus wie einer, der
    eingehalten wird.

    `measured` ist sein Gegenstück (WP-161): **gemessen, aber ohne Zielbereich.** Für
    diese Grösse gibt es keine Aussage „in Ordnung" oder „zu hoch" — nicht weil alles
    stimmt, sondern weil niemand gesagt hat, was stimmen soll. Ein solcher Wert gehört
    trotzdem in eine Liste, die „Alle Messwerte" heisst.
    """

    deviation: float | None
    """Wie weit ausserhalb, in der Einheit der Grösse. `None`, wenn drin."""

    position: float | None
    """Lage im Zielbereich, 0 = untere Grenze, 1 = obere. Für den Balken in der Anzeige.
    Ausserhalb wird auf 0 bzw. 1 begrenzt."""

    share_in_range: float | None
    """Anteil der letzten 24 h im Zielbereich, in Prozent — Tag und Nacht je gegen ihren
    eigenen Bereich gerechnet."""

    trend: float | None
    """Änderung je 10 Minuten, wenn die Plattform sie berechnet."""

    sensor_id: str | None
    """Der Sensor, der `value`/`measured_at` liefert. `None` bei `no_sensor` (WP-270) —
    das Frontend braucht ihn, um für diese Grösse den passenden Datenfluss
    (`GET /nodes/traffic/overview`) herauszusuchen, statt eine zweite Auskunft
    darüber aufzubauen."""

    node_id: str | None
    """Der Node des liefernden Sensors, aus demselben Grund wie `sensor_id` (WP-270)."""


class PhaseInfo(BaseModel):
    name: str | None
    day: int | None
    planned_days: int | None
    template_name: str | None
    cultivar_type: str | None
    medium: str | None


class LightInfo(BaseModel):
    lights_on: bool
    source: str
    description: str


class MonitoringOut(BaseModel):
    """Der ganze Überblick in einer Antwort.

    Eine Anfrage statt fünf: die Ampel oben und die Liste darunter müssen denselben
    Moment beschreiben, sonst zeigt sie „alles in Ordnung" über einer Zeile, die rot ist.
    """

    overall: str
    """`ok`, `warning`, `unknown` — die Ampel."""

    summary: str
    phase: PhaseInfo
    light: LightInfo
    quantities: list[QuantityStatus]
    out_of_range: list[str]
    without_sensor: list[str]
    at: datetime


@router.get("/{grow_id}", response_model=MonitoringOut, summary="Ist alles in Ordnung?")
async def monitoring(grow_id: str, session: SessionDep, context: ContextDep) -> MonitoringOut:
    """Der Zustand des Grows, gemessen an den Zielwerten seiner Phase."""
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"kein Grow '{grow_id}'")

    now = context.clock.now()
    active = await active_targets(session, grow_id, now, context.settings.zone)

    template: PhaseTemplate | None = None
    if grow.phase_template_id is not None:
        template = await session.get(PhaseTemplate, grow.phase_template_id)

    sensors = (
        await session.scalars(
            select(Sensor).where(Sensor.grow_id == grow_id, Sensor.enabled.is_(True))
        )
    ).all()
    latest: dict[str, Sensor] = {}
    for sensor in sensors:
        if sensor.last_seen_at is None or sensor.last_value is None:
            continue
        known = latest.get(sensor.sensor_type_id)
        if known is None or (known.last_seen_at or now) < sensor.last_seen_at:
            latest[sensor.sensor_type_id] = sensor

    units = {row.id: row.unit for row in (await session.scalars(select(SensorType))).all()}

    # VPD und die anderen zielsetzbaren Kennzahlen haben keinen eigenen Sensor.
    # Dieselbe frische, zonengebundene Rechnung wie GET /metrics/current verwenden.
    engine = DerivedMetricsEngine(
        session=session,
        clock=context.clock,
        stability_cache=context.stability_cache,
        tz=context.settings.zone,
    )
    derived = {
        value.metric.value: value
        for value in await engine.compute_climate_now(grow_id)
        if value.metric in TARGETABLE_METRICS
    }

    shares = await _shares(session, grow_id, active, now, context.settings.zone)
    trends = await _trends(session, grow_id, context)

    quantities: list[QuantityStatus] = []
    for quantity in sorted(active.ranges):
        band = active.ranges[quantity]
        gemessen = None if quantity in DERIVED_TARGETS else latest.get(quantity)
        berechnet = derived.get(quantity)
        value = (
            berechnet.value
            if berechnet is not None
            else (gemessen.last_value if gemessen is not None else None)
        )
        seen = gemessen.last_seen_at if gemessen is not None else None
        if berechnet is not None:
            eingangswerte = [
                sensor.last_seen_at
                for sensor in sensors
                if (sensor.zone_id or "") == berechnet.zone_id
                and sensor.sensor_type_id in berechnet.inputs
                and sensor.last_seen_at is not None
                and sensor.last_value == berechnet.inputs[sensor.sensor_type_id]
                and (now - sensor.last_seen_at).total_seconds() <= sensor.stale_after_s
            ]
            seen = min(eingangswerte) if eingangswerte else None
        stale = bool(
            gemessen is not None
            and seen is not None
            and (now - seen).total_seconds() > gemessen.stale_after_s
        )
        state, deviation, position = range_state(value, band, stale)
        if quantity in DERIVED_TARGETS and value is None:
            state = "no_input"
        quantities.append(
            QuantityStatus(
                quantity=quantity,
                label=LABELS.get(quantity, quantity),
                unit=(
                    berechnet.unit
                    if berechnet is not None
                    else UNITS[Metric(quantity)]
                    if quantity in DERIVED_TARGETS
                    else units.get(quantity)
                ),
                value=value,
                measured_at=seen,
                target_min=band.minimum,
                target=band.target,
                target_max=band.maximum,
                state=state,
                deviation=deviation,
                position=position,
                share_in_range=shares.get(quantity),
                trend=trends.get(quantity),
                sensor_id=gemessen.id if gemessen is not None else None,
                node_id=gemessen.node_id if gemessen is not None else None,
            )
        )

    # **Gemessene Grössen ohne Zielbereich** (WP-161). Vorher lief diese Schleife allein
    # über `active.ranges` — ein Sensor, der sauber liefert, war damit unsichtbar, solange
    # die Phase für seine Grösse keinen Zielbereich hatte. Für einen frisch angeschlossenen
    # Sensor ist das genau der Moment, in dem jemand nachsehen will, ob er funktioniert.
    #
    # Sie stehen in derselben Liste, aber mit eigenem Zustand: ein Wert mit Zielbereich
    # kann „zu hoch" sein, einer ohne kann das nicht. Beides gleich darzustellen hiesse,
    # ein Urteil zu behaupten, das niemand gefällt hat.
    for quantity in sorted(latest):
        if quantity in active.ranges:
            continue
        gemessen = latest[quantity]
        seen = gemessen.last_seen_at
        stale = bool(seen is not None and (now - seen).total_seconds() > gemessen.stale_after_s)
        quantities.append(
            QuantityStatus(
                quantity=quantity,
                label=LABELS.get(quantity, quantity),
                unit=units.get(quantity),
                value=gemessen.last_value,
                measured_at=seen,
                target_min=None,
                target=None,
                target_max=None,
                state="stale" if stale else "measured",
                deviation=None,
                position=None,
                share_in_range=None,
                trend=trends.get(quantity),
                sensor_id=gemessen.id,
                node_id=gemessen.node_id,
            )
        )

    out_of_range = [item.quantity for item in quantities if item.state in ("above", "below")]
    without_sensor = [item.quantity for item in quantities if item.state == "no_sensor"]
    without_input = [item.quantity for item in quantities if item.state == "no_input"]

    # **Dieser Satz ist die Antwort auf die Frage, wegen der jemand die Seite öffnet.**
    # Er steht seit WP-144 nicht mehr nur unter „Überwachung", sondern ganz oben auf dem
    # Dashboard — für die vielen Besuche, die eine halbe Minute dauern. Darum ist er ein
    # ganzer Satz in der Anrede des Produkts und keine Zählnotiz: wer ihn liest, soll
    # danach nichts mehr nachschlagen müssen.
    if active.phase is None:
        overall = "unknown"
        summary = (
            "Für diesen Grow läuft gerade keine Phase — es gibt noch keine Zielwerte zu prüfen."
        )
    elif out_of_range:
        overall = "warning"
        namen = ", ".join(item.label for item in quantities if item.quantity in out_of_range)
        verb = "liegt" if len(out_of_range) == 1 else "liegen"
        summary = f"{namen} {verb} außerhalb des Zielbereichs."
    elif not any(item.state == "ok" for item in quantities):
        overall = "unknown"
        summary = "Zu den Zielwerten dieser Phase liegen noch keine Messwerte vor."
        # Ein Sensor ohne Zielbereich liefert trotzdem — das gehoert dazugesagt, sonst
        # liest sich der Satz wie „es kommt nichts an" (WP-161).
        ohne_bereich = sum(1 for item in quantities if item.state == "measured")
        if ohne_bereich:
            summary += (
                " Eine Messgröße wird gemessen, hat aber keinen Zielbereich."
                if ohne_bereich == 1
                else f" {ohne_bereich} Messgrößen werden gemessen, haben aber keinen Zielbereich."
            )
    else:
        overall = "ok"
        # **WP-303: der Nenner zaehlte vorher auch Groessen mit, die gar nicht beurteilt
        # wurden** (`no_sensor`, `stale`) — „2 von 3 im Zielbereich" und gleich danach
        # „eine weitere ist ohne Sensor" nennt dieselbe fehlende Groesse zweimal, einmal
        # versteckt im Nenner, einmal ausdruecklich. Verwirrend, und niemand konnte den
        # Satz nachrechnen. In diesem Zweig (kein `out_of_range`, mindestens ein `ok`) ist
        # ohnehin jede tatsaechlich beurteilte Groesse `ok` — ein Verhaeltnis waere hier
        # immer „N von N", also entfaellt es zugunsten einer Aussage, die sich nicht
        # nachrechnen laesst, sondern einfach stimmt. Fehlendes wird in eigenen, klar
        # benannten Saetzen nachgereicht, jede Groesse genau einmal.
        im_bereich = [item.label for item in quantities if item.state == "ok"]
        if len(im_bereich) == 1:
            summary = f"{im_bereich[0]} liegt im Zielbereich."
        else:
            summary = f"Alle {len(im_bereich)} gemessenen Zielgrößen liegen im Zielbereich."

        if without_sensor:
            anzahl = len(without_sensor)
            summary += (
                " Für eine weitere Zielgröße fehlt noch ein Sensor."
                if anzahl == 1
                else f" Für {anzahl} weitere Zielgrößen fehlt noch ein Sensor."
            )
        if without_input:
            anzahl = len(without_input)
            summary += (
                " Für eine berechnete Zielgröße fehlen aktuelle Eingangswerte."
                if anzahl == 1
                else f" Für {anzahl} berechnete Zielgrößen fehlen aktuelle Eingangswerte."
            )
        veraltet = sum(1 for item in quantities if item.state == "stale")
        if veraltet:
            summary += (
                " Für eine Zielgröße liegt der letzte Messwert zu lange zurück."
                if veraltet == 1
                else f" Für {veraltet} Zielgrößen liegt der letzte Messwert zu lange zurück."
            )
        ohne_bereich = sum(1 for item in quantities if item.state == "measured")
        if ohne_bereich:
            summary += (
                " Eine Messgröße wird gemessen, hat aber keinen Zielbereich."
                if ohne_bereich == 1
                else f" {ohne_bereich} Messgrößen werden gemessen, haben aber keinen Zielbereich."
            )

    return MonitoringOut(
        overall=overall,
        summary=summary,
        phase=PhaseInfo(
            name=active.phase_name,
            day=(active.day + 1) if active.day is not None else None,
            planned_days=active.phase.planned_days if active.phase is not None else None,
            template_name=template.name if template is not None else None,
            cultivar_type=template.cultivar_type if template is not None else None,
            medium=template.medium if template is not None else None,
        ),
        light=LightInfo(
            lights_on=active.light.lights_on,
            source=active.light.source,
            description=active.light.describe(),
        ),
        quantities=quantities,
        out_of_range=out_of_range,
        without_sensor=without_sensor,
        at=now,
    )


async def _shares(
    session: SessionDep, grow_id: str, active: Any, now: datetime, zone: ZoneInfo
) -> dict[str, float]:
    """Anteil der letzten 24 h im Zielbereich, je Grösse.

    Tag und Nacht werden getrennt gerechnet und gewichtet zusammengefasst — dieselbe
    Rechnung wie beim Climate Stability Score, aus derselben Funktion.
    """
    if active.phase is None:
        return {}

    from sensors.metrics import _phase_light_schedule

    rows = (
        await session.execute(
            select(Measurement.sensor_type_id, Measurement.value, Measurement.time).where(
                Measurement.grow_id == grow_id,
                Measurement.time >= now - WINDOW,
                Measurement.time <= now,
                Measurement.quality > 0.0,
            )
        )
    ).all()

    schedule = _phase_light_schedule(active.phase)
    samples: dict[str, list[tuple[float, bool]]] = {}
    for sensor_type_id, value, moment in rows:
        lit = schedule is None or schedule.output_at(moment.astimezone(zone)) > 0.0
        samples.setdefault(sensor_type_id, []).append((value, lit))

    shares: dict[str, float] = {}
    for quantity, werte in samples.items():
        share = stability_percent_by_light(
            werte,
            day=active.day_ranges.get(quantity),
            night=active.night_ranges.get(quantity),
        )
        if share is not None:
            shares[quantity] = round(share, 1)
    return shares


async def _trends(session: SessionDep, grow_id: str, context: ContextDep) -> dict[str, float]:
    """Die Trends, die die Plattform ohnehin rechnet — hier nur zugeordnet."""
    from sensors.metrics import DerivedMetricsEngine

    engine = DerivedMetricsEngine(
        session=session,
        clock=context.clock,
        stability_cache=context.stability_cache,
        tz=context.settings.zone,
    )
    mapping = {
        Metric.TEMPERATURE_TREND: "temperature",
        Metric.HUMIDITY_TREND: "humidity",
        Metric.VPD_TREND: "vpd",
        Metric.CO2_TREND: "co2",
    }
    return {
        mapping[value.metric]: value.value
        for value in await engine.compute_now(grow_id)
        if value.metric in mapping
    }
