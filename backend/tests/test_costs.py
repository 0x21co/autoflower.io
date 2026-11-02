"""Kostenerfassung (Spec §40, §41, ADR-0011, WP-029b).

Drei Entscheidungen werden hier geprüft, und alle drei sind Aussagen und keine Technik:

* **Hardware gehört der Anlage, nicht dem Grow.** Zwei Summen, keine gemeinsame.
* **Strom wird nicht von Hand erfasst** — und die Ablehnung sagt, wo die Zahl herkommt.
* **Eine Mengenangabe nur, wenn sie vollständig ist.** Ein Teilbetrag, der wie die ganze
  Menge aussieht, ist schlechter als keine Angabe.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.costs import totals
from grow.models import CostCategory, CostEntry, Grow


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (
        await client.post(
            "/api/v1/grows",
            json={"name": "Kosten", "started_at": "2026-08-01", "electricity_price_per_kwh": 0.33},
        )
    ).json()
    return body


async def post(client: AsyncClient, **fields: Any) -> Any:
    payload = {"category": "consumable", "label": "Erde", "amount": 10.0, **fields}
    return await client.post("/api/v1/costs", json=payload)


# ── Erfassen ──────────────────────────────────────────────────────────────────


async def test_a_cost_can_be_recorded(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await post(
        client,
        category="water",
        label="Gießwasser",
        amount=4.2,
        quantity=81.2,
        unit="l",
        grow_id=grow["id"],
    )
    assert response.status_code == 201
    body = response.json()
    assert body["quantity"] == 81.2
    assert body["unit"] == "l"
    assert body["occurred_on"] == datetime.now(UTC).date().isoformat(), "fehlt es, gilt heute"


async def test_without_a_grow_it_belongs_to_the_installation(client: AsyncClient) -> None:
    """**Der Kern von ADR-0011.** Eine Lampe für 200 EUR läuft durch viele Grows."""
    body = (await post(client, category="hardware", label="LED 200 W", amount=209.0)).json()
    assert body["grow_id"] is None


async def test_electricity_is_refused_with_the_reason(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**Die Ablehnung ist richtig, die Begründung ist der Wert.**

    „Input should be 'water', 'consumable', …" wäre formal korrekt und nutzlos: wer Strom
    eintragen will, liest daraus nicht, dass Strom gerechnet wird.
    """
    response = await post(client, category="electricity", label="Strom", amount=31.25)
    assert response.status_code == 422
    text = str(response.json()["detail"])
    assert "gerechnet" in text
    assert "energy" in text, "die Meldung nennt, wo die Zahl herkommt"


async def test_a_german_or_english_word_for_electricity_is_caught_too(
    client: AsyncClient,
) -> None:
    for word in ("strom", "Strom", "power", "ELECTRICITY"):
        response = await post(client, category=word, label="x", amount=1.0)
        assert response.status_code == 422, word
        assert "gerechnet" in str(response.json()["detail"]), word


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await post(client, grow_id="gibt-es-nicht")).status_code == 404


async def test_a_negative_amount_is_refused(client: AsyncClient) -> None:
    assert (await post(client, amount=-5.0)).status_code == 422


# ── Auflisten, ändern, entfernen ─────────────────────────────────────────────


async def test_the_list_separates_grow_and_installation(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Zwei getrennte Fragen brauchen zwei getrennte Antworten — sonst mischt die
    Oberfläche sie versehentlich."""
    await post(client, grow_id=grow["id"], label="Erde")
    await post(client, category="hardware", label="Zelt", amount=129.0)

    of_grow = (await client.get(f"/api/v1/costs?grow_id={grow['id']}")).json()
    assert [entry["label"] for entry in of_grow] == ["Erde"]

    of_installation = (await client.get("/api/v1/costs?installation=true")).json()
    assert [entry["label"] for entry in of_installation] == ["Zelt"]

    everything = (await client.get("/api/v1/costs")).json()
    assert len(everything) == 2


async def test_an_amount_can_be_corrected(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Ein Tippfehler im Betrag ist der Normalfall."""
    entry = (await post(client, grow_id=grow["id"], amount=1890.0)).json()
    body = (await client.patch(f"/api/v1/costs/{entry['id']}", json={"amount": 18.9})).json()
    assert body["amount"] == 18.9


async def test_the_grow_cannot_be_changed_by_patch(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Einen Posten von der Anlage auf einen Grow zu verschieben ändert die Bedeutung
    jeder Auswertung, die ihn schon enthalten hat. Neu anlegen ist sichtbar."""
    entry = (await post(client, category="hardware", label="LED", amount=209.0)).json()
    response = await client.patch(f"/api/v1/costs/{entry['id']}", json={"grow_id": grow["id"]})
    assert response.status_code == 422


async def test_an_entry_can_be_removed(client: AsyncClient, grow: dict[str, Any]) -> None:
    entry = (await post(client, grow_id=grow["id"])).json()
    assert (await client.delete(f"/api/v1/costs/{entry['id']}")).status_code == 204
    assert (await client.delete(f"/api/v1/costs/{entry['id']}")).status_code == 404


# ── Summen ────────────────────────────────────────────────────────────────────


async def test_a_quantity_is_only_reported_when_it_is_complete(
    session: AsyncSession,
) -> None:
    """**Am laufenden Stack gefunden.** „consumable 43,40 EUR, 50 l" stand da, obwohl
    24,50 EUR davon Dünger ohne Mengenangabe waren — ein Teilbetrag, der wie die ganze
    Menge aussieht.
    """
    grow = Grow(number=640, name="Mengen", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    session.add_all(
        [
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.CONSUMABLE,
                label="Erde",
                amount=18.9,
                quantity=50.0,
                unit="l",
                occurred_on=date(2026, 8, 2),
            ),
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.CONSUMABLE,
                label="Dünger",
                amount=24.5,
                occurred_on=date(2026, 8, 3),
            ),
        ]
    )
    await session.flush()

    rows = await totals(session, grow_id=grow.id)
    assert rows[0].amount == Decimal("43.40"), "exakt, nicht ungefaehr (Review P2-2)"
    assert rows[0].quantity is None, "einer der beiden Posten hat keine Menge"
    assert rows[0].entries == 2


async def test_mixed_units_are_not_summed(session: AsyncSession) -> None:
    """40 l Wasser plus 2 kg Erde sind keine 42 von irgendwas."""
    grow = Grow(number=641, name="Einheiten", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    for quantity, unit in ((40.0, "l"), (2.0, "kg")):
        session.add(
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.CONSUMABLE,
                label=unit,
                amount=5.0,
                quantity=quantity,
                unit=unit,
                occurred_on=date(2026, 8, 2),
            )
        )
    await session.flush()

    rows = await totals(session, grow_id=grow.id)
    assert rows[0].quantity is None
    assert rows[0].unit is None


async def test_a_complete_quantity_is_reported(session: AsyncSession) -> None:
    """Spec §41 zeigt „Water 81.2 L" — ohne Mengen liesse sich der Report nicht bauen."""
    grow = Grow(number=642, name="Wasser", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    for quantity in (40.0, 41.2):
        session.add(
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.WATER,
                label="Gießen",
                amount=2.1,
                quantity=quantity,
                unit="l",
                occurred_on=date(2026, 8, 2),
            )
        )
    await session.flush()

    rows = await totals(session, grow_id=grow.id)
    assert rows[0].quantity == pytest.approx(81.2)
    assert rows[0].unit == "l"


# ── Die Auswertung ────────────────────────────────────────────────────────────


async def test_the_summary_keeps_grow_and_installation_apart(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**Die Entscheidung aus ADR-0011, als Test.**

    Es gibt keine gemeinsame Summe: der erste Grow trüg sonst die ganze Hardware und
    jeder folgende keine, und ein Vergleich zweier Grows (§42) zeigte vor allem, wann
    jemand eingekauft hat.
    """
    await post(client, grow_id=grow["id"], label="Erde", amount=18.9)
    await post(client, category="hardware", label="LED", amount=209.0)

    body = (await client.get(f"/api/v1/costs/summary?grow_id={grow['id']}")).json()
    assert body["grow_total"] == pytest.approx(18.9)
    assert body["installation_total"] == pytest.approx(209.0)
    assert "total" not in body or "grand_total" not in body
    assert "ADR-0011" in body["note"]
    assert body["currency"] == "EUR"


async def test_electricity_is_computed_into_the_grow_total(
    client: AsyncClient, committed_session: AsyncSession, grow: dict[str, Any]
) -> None:
    """Strom kommt gerechnet dazu (§39, WP-029a) und nicht als erfasster Posten."""
    from devices.models import Device, DeviceOutput

    device = Device(
        id="light-1",
        grow_id=grow["id"],
        name="Licht",
        type="light",
        driver_type="simulation",
        rated_power_w=200.0,
    )
    committed_session.add(device)
    await committed_session.flush()
    committed_session.add(
        DeviceOutput(
            time=datetime(2026, 8, 2, 12, tzinfo=UTC),
            device_id="light-1",
            grow_id=grow["id"],
            power=True,
            output=100.0,
            power_w=200.0,
            energy_wh=2000.0,
            energy_estimated=True,
            on_seconds=3600.0,
        )
    )
    await committed_session.commit()

    body = (await client.get(f"/api/v1/costs/summary?grow_id={grow['id']}")).json()
    assert body["electricity_kwh"] == pytest.approx(2.0)
    assert body["electricity_cost"] == pytest.approx(0.66)
    assert body["grow_total"] == pytest.approx(0.66), "nur Strom, keine erfassten Posten"
    assert body["electricity_devices"] == [
        {"device_id": "light-1", "name": "Licht", "type": "light", "kwh": 2.0, "cost": 0.66}
    ], "welche Dose welche Kosten verursacht (Benutzerauftrag)"


async def test_without_a_price_there_is_no_electricity_cost(client: AsyncClient) -> None:
    """Die Kilowattstunden stehen trotzdem da — die sind gemessen und nicht geraten."""
    grow = (await client.post("/api/v1/grows", json={"name": "Ohne Preis"})).json()
    body = (await client.get(f"/api/v1/costs/summary?grow_id={grow['id']}")).json()
    assert body["electricity_cost"] is None
    assert body["electricity_kwh"] == 0.0
    assert body["grow_total"] == 0.0
    assert body["electricity_devices"] == []


async def test_the_summary_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/costs/summary?grow_id=gibt-es-nicht")).status_code == 404


async def test_costs_of_another_grow_do_not_count(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    other = (await client.post("/api/v1/grows", json={"name": "Anderer"})).json()
    await post(client, grow_id=other["id"], amount=99.0)

    body = (await client.get(f"/api/v1/costs/summary?grow_id={grow['id']}")).json()
    assert body["grow_total"] == 0.0


async def test_deleting_a_grow_takes_its_cost_entries(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """`CASCADE`: ein Posten beschreibt einen Verbrauch **in** diesem Grow.

    Anders als Messwerte, die ihren Sensor überleben (WP-043) — die beschreiben die
    Wirklichkeit, nicht eine Zuordnung.
    """
    await post(client, grow_id=grow["id"])
    assert (await client.delete(f"/api/v1/grows/{grow['id']}?force=true")).status_code == 204
    assert (await client.get(f"/api/v1/costs?grow_id={grow['id']}")).json() == []


async def test_amounts_sum_exactly(session: AsyncSession) -> None:
    """**Die Summe der Posten ist die angezeigte Summe** (Review P2-2).

    Binaeres Gleitkomma kann 0,1 nicht darstellen. `0.1 + 0.2` ist dort
    `0.30000000000000004`, und ueber viele Posten summiert sich der Fehler. Er ist klein und
    verschwindet beim Runden auf zwei Stellen — aber diese Betraege stehen im Report (§41),
    im Export (§64) und im Vergleich zweier Grows (§42), und „die Summe der Posten ist nicht
    die angezeigte Summe" ist eine Frage, die niemand beantworten kann.

    Die Werte hier sind genau die, an denen `float` scheitert.
    """
    grow = Grow(number=641, name="Cent", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    session.add_all(
        [
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.CONSUMABLE,
                label=str(betrag),
                amount=Decimal(betrag),
                occurred_on=date(2026, 8, 2),
            )
            for betrag in ("2.38", "37.27", "20.79", "8.80")
        ]
    )
    await session.flush()

    rows = await totals(session, grow_id=grow.id)
    assert rows[0].amount == Decimal("69.24")

    als_float = 2.38 + 37.27 + 20.79 + 8.80
    assert als_float == 69.24000000000001, "genau der Fall, um den es geht"
    assert als_float != 69.24
