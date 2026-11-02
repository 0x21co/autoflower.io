"""Prognose-Endpunkte (Produktkonzept PI-06, WP-243).

Dieselbe Zurückhaltung wie bei Empfehlungen: eine Prognose schaltet nichts. Sie sagt
etwas über die Zukunft voraus und wird später daran gemessen, ob sie stimmte.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from fastapi import status as http_status
from pydantic import BaseModel, ConfigDict

from ai.forecasts import (
    Forecast,
    ForecastKind,
    ForecastQuality,
    ForecastResolution,
    generate,
    quality,
)
from api.deps import ContextDep, SessionDep
from grow.models import Grow

router = APIRouter(prefix="/forecasts", tags=["forecasts"])


class ForecastOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str
    quantity: str
    kind: ForecastKind
    method_version: str

    basis_value: float
    basis_measured_at: datetime
    trend_per_10min: float
    sample_count: int

    horizon_minutes: int
    target_at: datetime

    predicted_value: float
    predicted_low: float
    predicted_high: float
    predicted_band_min: float | None
    predicted_band_max: float | None
    predicted_exit: bool

    resolution: ForecastResolution
    resolved_at: datetime | None
    resolution_reason: str | None
    actual_value: float | None
    actual_measured_at: datetime | None
    actual_exit: bool | None

    created_at: datetime


def to_out(row: Forecast) -> ForecastOut:
    return ForecastOut.model_validate(row)


class ForecastQualityOut(BaseModel):
    method_version: str
    quantity: str
    sample_count: int
    hits: int
    misses: int
    no_data: int
    hit_rate: float | None
    mean_absolute_error: float | None


def _quality_out(item: ForecastQuality) -> ForecastQualityOut:
    return ForecastQualityOut(
        method_version=item.method_version,
        quantity=item.quantity,
        sample_count=item.sample_count,
        hits=item.hits,
        misses=item.misses,
        no_data=item.no_data,
        hit_rate=item.hit_rate,
        mean_absolute_error=item.mean_absolute_error,
    )


@router.get("", response_model=list[ForecastOut], summary="Prognosen auflisten")
async def list_forecasts(
    session: SessionDep,
    grow_id: str = Query(),
    quantity: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[ForecastOut]:
    """Prognosen eines Grows, neueste zuerst — offene und bereits bewertete zusammen,

    denn eine falsch bewertete Prognose ist genauso eine Information wie eine offene.
    """
    from sqlalchemy import select

    query_stmt = (
        select(Forecast)
        .where(Forecast.grow_id == grow_id)
        .order_by(Forecast.created_at.desc())
        .limit(limit)
    )
    if quantity is not None:
        query_stmt = query_stmt.where(Forecast.quantity == quantity)
    rows = (await session.scalars(query_stmt)).all()
    return [to_out(row) for row in rows]


@router.post("/generate", response_model=list[ForecastOut], summary="Jetzt erzeugen")
async def generate_now(
    session: SessionDep, context: ContextDep, grow_id: str = Query()
) -> list[ForecastOut]:
    """Löst fällige Prognosen auf und legt für jede Messgrösse mit aktivem Zielband und

    ausreichend Trend eine neue an — sofern nicht schon eine unaufgelöste aus der
    letzten Stunde besteht.

    Eine **leere Antwort** ist der Normalfall: entweder gibt es keine laufende Phase,
    keine Messgrösse mit Zielband, zu wenige Messwerte für einen Trend, oder alle
    Grössen haben schon eine frische Prognose.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    rows = await generate(session, grow_id=grow_id, now=context.clock.now())
    await session.commit()
    return [to_out(row) for row in rows]


@router.get("/quality", response_model=list[ForecastQualityOut], summary="Prognosequalität")
async def forecast_quality(
    session: SessionDep, grow_id: str = Query(), quantity: str | None = Query(default=None)
) -> list[ForecastQualityOut]:
    """Trefferquote, Fehler und Stichprobengrösse — je Messgrösse und Methodenversion

    getrennt, damit eine bessere Methode sich nicht in der Statistik einer schlechteren
    versteckt (Produktkonzept PI-06).
    """
    items = await quality(session, grow_id=grow_id, quantity_filter=quantity)
    return [_quality_out(item) for item in items]
