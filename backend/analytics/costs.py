"""Kostenerfassung (Spec §40, §41, WP-029b).

Vier der fünf Posten aus §40 werden in einem Grow verbraucht und gehören zu ihm: Wasser,
Verbrauchsmaterial, Sonstiges — und Strom, der aber **gerechnet** wird (§39, WP-029a) und
darum hier nicht von Hand erfasst werden darf.

**Hardware gehört der Anlage, nicht dem Grow** (ADR-0011). Eine Lampe für 200 EUR läuft
durch viele Grows; sie dem Grow zuzuschlagen, in dem sie gekauft wurde, macht den ersten
Grow teuer und alle folgenden billig — und ein Vergleich zweier Grows (§42) zeigt dann vor
allem, wann jemand eingekauft hat.

Darum gibt es hier **zwei Summen und keine gemeinsame**: was der Grow verbraucht hat, und
was die Anlage gekostet hat. Eine addierte Zahl wäre genau die, die niemand deuten kann.

Das **Modell** steht in `grow/models.py` und nicht hier: ein Kostenposten ist Domänendaten
des Grows, und `analytics` arbeitet nach `docs/ARCHITECTURE.md` ausschliesslich lesend.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import CostEntry


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category: str
    amount: Decimal
    """Summe der Beträge, exakt (Review P2-2). `Decimal`, weil die Spalte `Numeric` ist —
    und weil eine Summe von Geldbeträgen die eine Stelle ist, an der sich ein
    Gleitkommafehler ansammelt."""

    quantity: float | None
    """Menge, weiterhin `float`: 81,2 l Wasser sind eine Messung, kein Betrag."""

    unit: str | None
    entries: int


async def totals(
    session: AsyncSession, *, grow_id: str | None, installation: bool = False
) -> list[CategoryTotal]:
    """Summen je Kategorie.

    `installation=True` liefert die Posten **ohne** Grow (`grow_id IS NULL`) — die Anlage.
    Sonst die eines Grows.

    Eine Menge kommt nur heraus, wenn **jeder** Posten der Kategorie eine hat und alle
    dieselbe Einheit haben. Zwei Gründe:

    * 40 l Wasser plus 2 kg Erde sind keine 42 von irgendwas, und eine Zahl ohne Einheit
      ist keine Angabe.
    * Hätte nur ein Teil der Posten eine Menge, wäre die Summe ein Teilbetrag, der wie
      die ganze Menge aussieht — „consumable 43,40 EUR, 50 l", wenn davon 24,50 EUR
      Dünger ohne Mengenangabe sind. Beim Prüfen am laufenden Stack stand genau das da.
    """
    query = (
        select(
            CostEntry.category,
            func.sum(CostEntry.amount),
            func.sum(CostEntry.quantity),
            func.min(CostEntry.unit),
            func.count(func.distinct(CostEntry.unit)),
            func.count(CostEntry.quantity),
            func.count(),
        )
        .group_by(CostEntry.category)
        .order_by(func.sum(CostEntry.amount).desc())
    )
    query = (
        query.where(CostEntry.grow_id.is_(None))
        if installation
        else query.where(CostEntry.grow_id == grow_id)
    )

    result = []
    for row in (await session.execute(query)).all():
        category, amount, quantity, unit, units, with_quantity, count = row
        complete = units == 1 and with_quantity == count and quantity is not None
        result.append(
            CategoryTotal(
                category=category.value,
                amount=amount or Decimal("0.00"),
                quantity=float(quantity) if complete else None,
                unit=unit if complete else None,
                entries=int(count),
            )
        )
    return result


def as_money(value: float | None) -> Decimal:
    """Ein **gerechneter** Wert als Betrag — auf Cent gerundet (Review P2-2).

    Der einzige Ort, an dem in diesem Projekt ein `float` zu Geld wird, und er steht hier,
    damit es nur einen gibt.

    **Warum die Stromkosten `float` bleiben durften:** sie sind `kWh × Preis`, und die kWh
    sind gemessen. Ihnen kaufmännische Genauigkeit zu geben, wäre eine Behauptung über den
    Zähler. Erfasste Posten sind das Gegenteil — „Ersatzfilter 12,00 EUR" ist exakt, was
    jemand bezahlt hat.

    Beide zu addieren geht trotzdem, und dann gilt: **die Schätzung wird auf Cent
    festgelegt, bevor sie in die Summe geht.** So ist die Summe exakt die Summe der
    Zahlen, die daneben stehen — und nicht eine, die um einen halben Cent daneben liegt,
    den niemand erklären kann.

    `str(...)` und nicht `Decimal(float)`: `Decimal(0.1)` ist
    `0.1000000000000000055511151231257827`, und damit wäre der Fehler nur verschoben.
    """
    if value is None:
        return Decimal("0.00")
    return Decimal(str(round(value, 2)))
