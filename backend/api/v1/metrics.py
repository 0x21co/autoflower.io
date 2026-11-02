"""Endpunkte für abgeleitete Kennzahlen (Spec §21, §22, §44)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from api.deps import ContextDep, SessionDep
from grow.models import Grow
from sensors.metrics import DerivedMetricsEngine, Metric
from sensors.models import DerivedMetric
from sensors.repository import (
    MeasurementRepository,
    pick_bucket_seconds,
    pick_derived_source,
)
from sensors.schemas import TimeRange

router = APIRouter(prefix="/metrics", tags=["metrics"])


def get_metrics_engine(session: SessionDep, context: ContextDep) -> DerivedMetricsEngine:
    return DerivedMetricsEngine(
        session=session,
        clock=context.clock,
        stability_cache=context.stability_cache,
        tz=context.settings.zone,
    )


MetricsDep = Annotated[DerivedMetricsEngine, Depends(get_metrics_engine)]


class MetricOut(BaseModel):
    """Eine Kennzahl mit ihren Eingangswerten.

    `inputs` nennt die Messwerte, aus denen die Zahl entstand. Ohne das kann eine
    Automation später nicht begründen, warum sie gehandelt hat (Spec §2).
    """

    metric: Metric
    value: float
    unit: str
    zone_id: str
    zone_key: str | None = None
    inputs: dict[str, Any]


class MetricPoint(BaseModel):
    time: datetime
    value: float


class MetricSeries(BaseModel):
    metric: Metric
    unit: str
    zone_id: str
    points: list[MetricPoint]


@router.get("/current", response_model=list[MetricOut], summary="Aktuelle Kennzahlen")
async def current_metrics(grow_id: str, engine: MetricsDep) -> list[MetricOut]:
    """Berechnet die Kennzahlen aus dem aktuellen Zustand.

    Rechnet, statt zu lesen: das Dashboard soll den Stand von jetzt zeigen, nicht den
    des letzten gespeicherten Punkts. Veraltete Sensorwerte werden ausgelassen — eine
    Kennzahl aus einem zehn Minuten alten Feuchtewert wäre eine Behauptung (§35).
    """
    values = await engine.compute_now(grow_id)
    zones = await engine.zone_names(grow_id)
    return [
        MetricOut(
            metric=value.metric,
            value=value.value,
            unit=value.unit,
            zone_id=value.zone_id,
            zone_key=zones.get(value.zone_id),
            inputs=dict(value.inputs),
        )
        for value in values
    ]


@router.get("/series", response_model=MetricSeries, summary="Verlauf einer Kennzahl")
async def metric_series(
    grow_id: str,
    metric: Metric,
    session: SessionDep,
    engine: MetricsDep,
    zone_id: str | None = Query(default=None),
    time_range: TimeRange = Query(default=TimeRange.DAY, alias="range"),
    start: datetime | None = None,
    end: datetime | None = None,
) -> MetricSeries:
    """Gespeicherte Kennzahlen über einen Zeitraum.

    **`zone_id` kennt drei Fälle, und die Unterscheidung ist der Kern (WP-114):**

    * **weggelassen** — die Zone wird gesucht. Kennzahlen zerfallen in zwei Sorten:
      zonengebundene wie VPD und Taupunkt tragen eine echte Zonen-ID, grow-weite wie der
      Zonengradient tragen `""`, weil sie keiner einzelnen Zone gehören können. Der
      frühere Vorgabewert `""` war für die zweite Sorte richtig und griff bei der ersten
      **still daneben**: die Abfrage war syntaktisch einwandfrei und konnte nichts
      treffen. Genau daran war der VPD im Verlauf unsichtbar.
    * **`""`** — ausdrücklich die grow-weiten Kennzahlen.
    * **eine ID** — genau diese Zone.

    Welche Zone es geworden ist, steht in der Antwort. Bei mehreren kommt die mit den
    meisten Punkten; eine Auswahl in der Oberfläche wäre der nächste Schritt, aber
    schweigend die erstbeste zu nehmen wäre schlechter, als es zu benennen.

    Die Verdichtungsstufe wählt der Server aus dem Zeitraum — dieselben Stufen wie bei
    den Messwerten, damit die Kurven im Diagramm deckungsgleich liegen.
    """
    # **Dasselbe Fenster wie bei den Messwerten**, aus derselben Funktion. Vorher stand
    # hier eine eigene Rechnung, und bei `entire` lief sie auseinander: sie nahm stur ein
    # Jahr, während `/measurements/series` den Grow nach seinem Startdatum fragt. Aus
    # einem Jahr wird ein Bucket von zwölf Stunden — und fünf Stunden Messdaten ergaben
    # **einen** Punkt. Aus einem Punkt zeichnet kein Diagramm eine Linie: die Kurve war
    # unsichtbar, während die Zeitachse sich über ein Jahr spannte und die übrigen Kurven
    # zusammenschob. Genau so hat der Benutzer es gemeldet.
    #
    # Zwei Fensterrechnungen für dasselbe Diagramm sind ausserdem der direkte Widerspruch
    # zu dem, wofür die Verdichtungsstufen dieselben Fenster bekommen haben (WP-114):
    # damit die Kurven deckungsgleich liegen.
    grow_started_at: datetime | None = None
    if time_range is TimeRange.ENTIRE_GROW:
        grow = await session.get(Grow, grow_id)
        if grow is not None:
            grow_started_at = datetime.combine(grow.started_at, datetime.min.time())

    repository = MeasurementRepository(session=session, clock=engine.clock)
    window_start, window_end = repository.resolve_window(time_range, grow_started_at, end)
    if start is not None:
        window_start = start
    if end is not None:
        window_end = end

    gewaehlt = zone_id
    if gewaehlt is None:
        gewaehlt = await _busiest_zone(session, grow_id, metric, window_start, window_end)

    bucket = pick_bucket_seconds(window_end - window_start, time_range)
    source = pick_derived_source(bucket)

    if source.is_raw:
        statement = text(
            """
            SELECT time_bucket(make_interval(secs => :bucket), time) AS bucket,
                   avg(value) AS value,
                   min(unit)  AS unit
              FROM derived_metric
             WHERE grow_id = :grow_id AND metric = :metric AND zone_id = :zone_id
               AND time >= :start AND time < :end
             GROUP BY 1
             ORDER BY 1
            """
        )
    else:
        # Gewichtetes Mittel ueber `samples`: ein einfacher Durchschnitt der
        # Bucket-Mittelwerte waere falsch gewichtet, sobald ein Bucket weniger
        # Messungen enthaelt als seine Nachbarn (Sensorausfall, Nachtruhe).
        statement = text(
            f"""
            SELECT time_bucket(make_interval(secs => :bucket), bucket) AS bucket,
                   sum(avg_value * samples) / sum(samples) AS value,
                   min(unit) AS unit
              FROM {source.name}
             WHERE grow_id = :grow_id AND metric = :metric AND zone_id = :zone_id
               AND bucket >= :start AND bucket < :end
             GROUP BY 1
             ORDER BY 1
            """
        )

    rows = (
        await session.execute(
            statement,
            {
                "bucket": bucket,
                "grow_id": grow_id,
                "metric": metric.value,
                "zone_id": gewaehlt,
                "start": window_start,
                "end": window_end,
            },
        )
    ).all()

    unit = str(rows[0][2] or "") if rows else ""
    return MetricSeries(
        metric=metric,
        unit=unit,
        zone_id=gewaehlt,
        points=[MetricPoint(time=moment, value=float(value)) for moment, value, _ in rows],
    )


async def _busiest_zone(
    session: SessionDep,
    grow_id: str,
    metric: Metric,
    start: datetime,
    end: datetime,
) -> str:
    """Die Zone, in der diese Kennzahl im Zeitraum die meisten Punkte hat.

    Fällt auf `""` zurück, wenn es gar nichts gibt — dann ist die Antwort eine leere
    Reihe für die grow-weite Sicht, und das ist ehrlicher als eine erfundene Zone.
    """
    zone = await session.scalar(
        select(DerivedMetric.zone_id)
        .where(
            DerivedMetric.grow_id == grow_id,
            DerivedMetric.metric == metric.value,
            DerivedMetric.time >= start,
            DerivedMetric.time <= end,
        )
        .group_by(DerivedMetric.zone_id)
        .order_by(func.count().desc())
        .limit(1)
    )
    return str(zone) if zone is not None else ""


class RecomputeRequest(BaseModel):
    grow_id: str
    start: datetime
    end: datetime
    step_minutes: int = Field(default=5, ge=1, le=1440)


class RecomputeResult(BaseModel):
    written: int


@router.post("/recompute", response_model=RecomputeResult, summary="Kennzahlen nachrechnen")
async def recompute(
    payload: RecomputeRequest, engine: MetricsDep, session: SessionDep
) -> RecomputeResult:
    """Rechnet die Kennzahlen eines vergangenen Zeitraums neu.

    Für einen Grow, der schon Daten hat, oder nach einer Korrektur an einer Formel.
    Abgeleitete Werte dürfen neu berechnet werden — ein Rohmesswert nie.
    """
    if payload.end <= payload.start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end muss nach start liegen",
        )
    written = await engine.recompute_history(
        payload.grow_id,
        payload.start,
        payload.end,
        timedelta(minutes=payload.step_minutes),
    )
    await session.commit()
    # Ohne das bleibt das Nachgerechnete unsichtbar: es faellt links vom Wasserzeichen
    # der Verdichtungsstufen in einen bereits materialisierten Bereich, und den rechnet
    # Timescale nicht von selbst neu (WP-114, Migration 0010).
    if written:
        await engine.refresh_aggregates(payload.start, payload.end)
    return RecomputeResult(written=written)
