"""Kosten-Endpunkte (Spec §40, §41, §44, WP-029b).

Die Rechnung steht in `analytics/costs.py`, das Modell in `grow/models.py`.

**Zwei Entscheidungen prägen diese Endpunkte, beide aus ADR-0011:**

1. **Es gibt keine gemeinsame Summe.** `GET /costs/summary` antwortet mit `grow_total`
   (was in diesem Grow verbraucht wurde, inklusive gerechnetem Strom) und daneben mit
   `installation_total` (was die Anlage gekostet hat). Eine addierte Zahl wäre genau die,
   die niemand deuten kann: der erste Grow trüg die ganze Hardware, jeder folgende keine.
2. **Strom wird nicht von Hand erfasst.** `category = electricity` gibt es nicht, und der
   Versuch bekommt eine Meldung, die sagt, wo die Zahl herkommt.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from sqlalchemy import select

from analytics.costs import as_money, totals
from analytics.energy import energy_between
from api.deps import ContextDep, SessionDep
from grow.models import CostCategory, CostEntry, Grow

router = APIRouter(prefix="/costs", tags=["costs"])

ELECTRICITY_REFUSED = (
    "Strom wird nicht von Hand erfasst — er wird aus der Geräte-Zeitreihe gerechnet "
    "(die Energieberechnung `analytics/energy.py`). Ein eingetragener Posten daneben wären "
    "zwei Wahrheiten "
    "über dieselbe Sache. Der Strompreis gehört an den Grow "
    "(electricity_price_per_kwh)."
)


def _reject_electricity(value: Any) -> Any:
    """Fängt `electricity` ab, **bevor** Pydantic es generisch ablehnt.

    Ohne diesen Umweg lautete die Antwort „Input should be 'water', 'consumable', …" — und
    wer Strom eintragen will, liest daraus nicht, dass Strom gerechnet wird. Die Ablehnung
    ist richtig, die Begründung ist der Wert.
    """
    if isinstance(value, str) and value.lower() in {"electricity", "strom", "power"}:
        raise ValueError(ELECTRICITY_REFUSED)
    return value


class CostIn(BaseModel):
    """Ein Kostenposten (Spec §40)."""

    model_config = ConfigDict(extra="forbid")

    category: Annotated[CostCategory, BeforeValidator(_reject_electricity)]
    label: str = Field(min_length=1, max_length=120)
    amount: float = Field(ge=0.0)
    occurred_on: date | None = None
    """Fehlt es, gilt heute."""

    grow_id: str | None = None
    """`null` heisst: gehört der **Anlage**, nicht einem Grow (ADR-0011)."""

    quantity: float | None = Field(default=None, ge=0.0)
    unit: str | None = Field(default=None, max_length=16)
    note: str | None = None


class CostUpdate(BaseModel):
    """Änderung. Nicht mitgesendet heisst unverändert."""

    model_config = ConfigDict(extra="forbid")

    category: Annotated[CostCategory, BeforeValidator(_reject_electricity)] | None = None
    label: str | None = Field(default=None, min_length=1, max_length=120)
    amount: float | None = Field(default=None, ge=0.0)
    occurred_on: date | None = None
    quantity: float | None = Field(default=None, ge=0.0)
    unit: str | None = Field(default=None, max_length=16)
    note: str | None = None


class CostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str | None
    category: CostCategory
    label: str
    amount: float
    occurred_on: date
    quantity: float | None
    unit: str | None
    note: str | None
    created_at: datetime


class CategoryOut(BaseModel):
    category: str
    amount: float
    quantity: float | None
    unit: str | None
    entries: int


class DeviceCostOut(BaseModel):
    device_id: str
    name: str
    type: str
    kwh: float
    cost: float | None


class SummaryOut(BaseModel):
    """Die Auswertung (Spec §40, §41).

    **Zwei Summen, keine gemeinsame** (ADR-0011).
    """

    grow_id: str
    currency: str

    electricity_kwh: float
    electricity_cost: float | None
    """Gerechnet, nicht erfasst (§39, WP-029a). `null`, wenn kein Strompreis gesetzt ist."""

    electricity_devices: list[DeviceCostOut]
    """Je Gerät (Steckdose): wie viel kWh es verbraucht hat und was das kostet —
    „welche Dose welche Kosten verursacht" (Benutzerauftrag). Nur Geräte mit Verbrauch
    `> 0`, in derselben Reihenfolge wie `analytics.energy.energy_between` (absteigend
    nach kWh). `cost` ist `null`, solange am Grow kein Strompreis gesetzt ist — dieselbe
    Regel wie bei `electricity_cost`."""

    grow_categories: list[CategoryOut]
    grow_total: float
    """Was in diesem Grow verbraucht wurde — inklusive Strom."""

    installation_categories: list[CategoryOut]
    installation_total: float
    """Was die Anlage gekostet hat. Gehört **nicht** zum Grow.

    Steht daneben und nicht darin: eine Lampe für 200 EUR läuft durch viele Grows, und
    ein Vergleich zweier Grows (§42) soll nicht zeigen, wann jemand eingekauft hat.
    """

    note: str
    """Ein Satz, der die zwei Summen erklärt.

    Er steht in der Antwort und nicht nur in der Oberfläche: wer die API benutzt, soll
    nicht raten müssen, warum es keine Gesamtsumme gibt.
    """


@router.get("", response_model=list[CostOut], summary="Kostenposten auflisten")
async def list_costs(
    session: SessionDep,
    grow_id: str | None = Query(default=None),
    installation: bool = Query(default=False, description="Nur Posten der Anlage (ohne Grow)."),
    category: CostCategory | None = Query(default=None),
) -> list[CostEntry]:
    """Posten, neueste zürst.

    Ohne Angabe kommen **alle** — auch die der Anlage. `installation=true` liefert nur
    die ohne Grow; `grow_id` nur die eines Grows. Zwei getrennte Fragen brauchen zwei
    getrennte Antworten, sonst mischt die Oberfläche sie versehentlich.
    """
    query = select(CostEntry).order_by(CostEntry.occurred_on.desc(), CostEntry.id)
    if installation:
        query = query.where(CostEntry.grow_id.is_(None))
    elif grow_id is not None:
        query = query.where(CostEntry.grow_id == grow_id)
    if category is not None:
        query = query.where(CostEntry.category == category)
    return list((await session.scalars(query)).all())


@router.post(
    "", response_model=CostOut, status_code=status.HTTP_201_CREATED, summary="Kosten erfassen"
)
async def create_cost(payload: CostIn, session: SessionDep, context: ContextDep) -> CostEntry:
    """Legt einen Posten an.

    Ohne `grow_id` gehört er der **Anlage** — für Hardware der Normalfall (ADR-0011).
    Wer Hardware doch einem Grow zuordnen will (etwa Zubehör nur für dieses Experiment),
    kann `grow_id` setzen; der Weg ist offen, aber nicht der Standard.
    """
    if payload.grow_id is not None and await session.get(Grow, payload.grow_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    entry = CostEntry(
        **payload.model_dump(exclude={"occurred_on"}),
        occurred_on=payload.occurred_on
        or context.clock.now().astimezone(context.settings.zone).date(),
    )
    session.add(entry)
    await session.commit()
    return entry


@router.patch("/{entry_id}", response_model=CostOut, summary="Kostenposten aendern")
async def update_cost(entry_id: str, payload: CostUpdate, session: SessionDep) -> CostEntry:
    """Ändert einen Posten. Ein Tippfehler im Betrag ist der Normalfall.

    `grow_id` bleibt aussen vor: einen Posten von der Anlage auf einen Grow zu verschieben
    ändert die Bedeutung jeder Auswertung, die ihn schon enthalten hat. Dafür neu anlegen
    und den alten entfernen — das ist sichtbar.
    """
    entry = await _require_entry(session, entry_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(entry, key, value)
    await session.commit()
    return entry


@router.delete(
    "/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Kostenposten entfernen",
)
async def delete_cost(entry_id: str, session: SessionDep) -> Response:
    """Entfernt einen Posten — ohne Rückfrage.

    Ein Kostenposten ist eine Eingabe, keine Messung: es hängt keine Historie daran, und
    die Prüfung aus WP-043 wäre hier eine Hürde ohne Schutz.
    """
    entry = await _require_entry(session, entry_id)
    await session.delete(entry)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/summary", response_model=SummaryOut, summary="Kostenauswertung")
async def summary(session: SessionDep, context: ContextDep, grow_id: str = Query()) -> SummaryOut:
    """Was der Grow gekostet hat — und daneben, was die Anlage gekostet hat.

    Strom kommt **gerechnet** dazu (§39, WP-029a) und nicht als erfasster Posten. Ohne
    Strompreis am Grow gibt es keine Stromkosten; die Kilowattstunden stehen trotzdem da,
    denn die sind gemessen und nicht geraten.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    zone = context.settings.zone
    from analytics.energy import day_bounds

    since, _ = day_bounds(grow.started_at, zone)
    until = day_bounds(grow.ended_at, zone)[1] if grow.ended_at is not None else context.clock.now()
    energy = await energy_between(session, grow_id=grow_id, since=since, until=until)
    electricity_cost = energy.cost(grow.electricity_price_per_kwh)

    grow_rows = await totals(session, grow_id=grow_id)
    install_rows = await totals(session, grow_id=None, installation=True)

    # `Decimal` durchgehend: die erfassten Posten sind exakt, die Stromkosten werden vor
    # der Addition auf Cent festgelegt (`as_money`, Review P2-2).
    grow_total = sum((row.amount for row in grow_rows), Decimal("0.00")) + as_money(
        electricity_cost
    )
    install_total = sum((row.amount for row in install_rows), Decimal("0.00"))

    return SummaryOut(
        grow_id=grow_id,
        currency=context.settings.currency,
        electricity_kwh=round(energy.total_kwh, 3),
        electricity_cost=None if electricity_cost is None else round(electricity_cost, 2),
        electricity_devices=[
            DeviceCostOut(
                device_id=device.device_id,
                name=device.name,
                type=device.type,
                kwh=round(device.kwh, 3),
                cost=(
                    None
                    if grow.electricity_price_per_kwh is None
                    else round(device.kwh * grow.electricity_price_per_kwh, 2)
                ),
            )
            for device in energy.devices
            if device.kwh > 0
        ],
        grow_categories=[_category_out(row) for row in grow_rows],
        grow_total=grow_total,
        installation_categories=[_category_out(row) for row in install_rows],
        installation_total=install_total,
        note=(
            "Zwei Summen, keine gemeinsame: was dieser Grow verbraucht hat, und was die "
            "Anlage gekostet hat. Hardware läuft durch viele Grows — sie einem "
            "zuzuschlagen würde jeden Vergleich zwischen Grows verzerren (ADR-0011)."
        ),
    )


async def _require_entry(session: SessionDep, entry_id: str) -> CostEntry:
    entry = await session.get(CostEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kostenposten unbekannt")
    return entry


def _category_out(row: Any) -> CategoryOut:
    return CategoryOut(
        category=row.category,
        amount=row.amount,
        quantity=row.quantity,
        unit=row.unit,
        entries=row.entries,
    )
