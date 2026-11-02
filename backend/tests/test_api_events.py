"""Ereignis- und Timeline-Endpunkte (Spec §16, §25)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import create_app
from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType
from core.config import Settings
from core.database import Database
from devices.models import Device
from grow.models import EventSource, GrowEvent


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/grows", json={"name": "Ereignisse", "started_at": "2026-08-01"}
    )
    body: dict[str, Any] = response.json()
    return body


async def test_the_example_from_the_specification(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Spec §16: `{"type": "irrigation", "amount_ml": 2200, "source": "manual"}`."""
    response = await client.post(
        "/api/v1/events",
        json={
            "grow_id": grow["id"],
            "type": "irrigation",
            "title": "Gegossen",
            "payload": {"amount_ml": 2200},
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["type"] == "irrigation"
    assert body["source"] == "manual"
    assert body["payload"]["amount_ml"] == 2200


async def test_the_source_is_always_manual_over_this_endpoint(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Sonst wäre die Zählung "Manual interventions 19" aus Spec §41 wertlos."""
    body = (
        await client.post(
            "/api/v1/events", json={"grow_id": grow["id"], "type": "note", "note": "x"}
        )
    ).json()
    assert body["source"] == "manual"


async def test_manual_event_keeps_its_measurement_place_in_timeline(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    zone = (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()[0]
    created = await client.post(
        "/api/v1/events",
        json={"grow_id": grow["id"], "type": "irrigation", "zone_id": zone["id"]},
    )
    assert created.status_code == 201
    timeline = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    entry = next(item for item in timeline if item["id"] == created.json()["id"])
    assert entry["zone_id"] == zone["id"]

    another = (
        await client.post("/api/v1/grows", json={"name": "Anders", "started_at": "2026-08-01"})
    ).json()
    foreign_zone = (await client.get(f"/api/v1/grows/{another['id']}/zones")).json()[0]
    rejected = await client.patch(
        f"/api/v1/events/{created.json()['id']}", json={"zone_id": foreign_zone["id"]}
    )
    assert rejected.status_code == 422


async def test_device_reference_stays_with_event_grow_on_partial_update(
    client: AsyncClient, committed_session: Any, grow: dict[str, Any]
) -> None:
    other = (
        await client.post("/api/v1/grows", json={"name": "Anders", "started_at": "2026-08-01"})
    ).json()
    foreign_device = Device(
        id="foreign-irrigation-pump",
        grow_id=other["id"],
        name="Pumpe",
        type="pump",
        driver_type="simulation",
    )
    committed_session.add(foreign_device)
    await committed_session.commit()
    event = (
        await client.post("/api/v1/events", json={"grow_id": grow["id"], "type": "irrigation"})
    ).json()
    changed_type = await client.patch(
        f"/api/v1/events/{event['id']}",
        json={"subject_type": "device", "subject_id": foreign_device.id},
    )
    assert changed_type.status_code == 422

    local_device = Device(
        id="local-irrigation-pump",
        grow_id=grow["id"],
        name="Pumpe im Grow",
        type="pump",
        driver_type="simulation",
    )
    committed_session.add(local_device)
    await committed_session.commit()
    assigned = await client.patch(
        f"/api/v1/events/{event['id']}",
        json={"subject_type": "device", "subject_id": local_device.id},
    )
    assert assigned.status_code == 200, assigned.text
    changed_id_only = await client.patch(
        f"/api/v1/events/{event['id']}", json={"subject_id": foreign_device.id}
    )
    assert changed_id_only.status_code == 422


async def test_an_event_type_may_be_anything(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Die Liste in Spec §16 ist eine Aufzählung von Beispielen, keine Abgrenzung."""
    response = await client.post(
        "/api/v1/events",
        json={"grow_id": grow["id"], "type": "defoliation", "title": "Entlaubt"},
    )
    assert response.status_code == 201


async def test_an_event_can_be_backdated(client: AsyncClient, grow: dict[str, Any]) -> None:
    earlier = datetime(2026, 8, 4, 9, 30, tzinfo=UTC)
    body = (
        await client.post(
            "/api/v1/events",
            json={
                "grow_id": grow["id"],
                "type": "irrigation",
                "occurred_at": earlier.isoformat(),
            },
        )
    ).json()
    assert body["occurred_at"].startswith("2026-08-04")


async def test_an_event_for_an_unknown_grow_is_404(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/events", json={"grow_id": "gibt-es-nicht", "type": "note"}
    )
    assert response.status_code == 404


async def test_events_are_newest_first(client: AsyncClient, grow: dict[str, Any]) -> None:
    base = datetime(2026, 8, 4, tzinfo=UTC)
    for index in range(3):
        await client.post(
            "/api/v1/events",
            json={
                "grow_id": grow["id"],
                "type": "note",
                "title": f"Nummer {index}",
                "occurred_at": (base + timedelta(days=index)).isoformat(),
            },
        )
    body = (await client.get("/api/v1/events", params={"grow_id": grow["id"]})).json()
    assert [item["title"] for item in body] == ["Nummer 2", "Nummer 1", "Nummer 0"]


async def test_events_can_be_filtered(client: AsyncClient, grow: dict[str, Any]) -> None:
    await client.post("/api/v1/events", json={"grow_id": grow["id"], "type": "irrigation"})
    await client.post("/api/v1/events", json={"grow_id": grow["id"], "type": "note"})

    irrigation = (
        await client.get("/api/v1/events", params={"grow_id": grow["id"], "type": "irrigation"})
    ).json()
    assert [item["type"] for item in irrigation] == ["irrigation"]


async def test_events_can_be_filtered_by_time(client: AsyncClient, grow: dict[str, Any]) -> None:
    old = datetime(2026, 8, 2, tzinfo=UTC)
    new = datetime(2026, 8, 20, tzinfo=UTC)
    for moment in (old, new):
        await client.post(
            "/api/v1/events",
            json={
                "grow_id": grow["id"],
                "type": "note",
                "occurred_at": moment.isoformat(),
            },
        )
    body = (
        await client.get(
            "/api/v1/events",
            params={"grow_id": grow["id"], "since": datetime(2026, 8, 10, tzinfo=UTC).isoformat()},
        )
    ).json()
    assert len(body) == 1


async def test_an_event_can_be_deleted(client: AsyncClient, grow: dict[str, Any]) -> None:
    event = (
        await client.post("/api/v1/events", json={"grow_id": grow["id"], "type": "note"})
    ).json()
    assert (await client.delete(f"/api/v1/events/{event['id']}")).status_code == 204
    assert (await client.get("/api/v1/events", params={"grow_id": grow["id"]})).json() == []


async def test_deleting_an_unknown_event_is_404(client: AsyncClient) -> None:
    assert (await client.delete("/api/v1/events/gibt-es-nicht")).status_code == 404


# ── Timeline (Spec §25) ─────────────────────────────────────────────────────────


async def test_the_timeline_numbers_the_days(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Spec §25: „DAY 4 — First irrigation"."""
    await client.post(
        "/api/v1/events",
        json={
            "grow_id": grow["id"],
            "type": "irrigation",
            "title": "First irrigation",
            "occurred_at": datetime(2026, 8, 4, 9, 0, tzinfo=UTC).isoformat(),
        },
    )
    body = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    assert body[0]["day"] == 4
    assert body[0]["title"] == "First irrigation"


async def test_the_timeline_draws_the_day_boundary_in_local_time(
    settings: Settings, clean_database: Database, grow: dict[str, Any]
) -> None:
    """**Der Tageswechsel liegt um Mitternacht Ortszeit, nicht um Mitternacht UTC** (WP-125).

    Der Fall aus dem Bericht des Benutzers: ein Ereignis, das die Oberfläche mit
    „03.09., 00:02" anzeigt, trug die Tagesnummer des Vortags. Es liegt 22:02 UTC — und
    `occurred_at.date()` schneidet in UTC ab, während daneben die Ortszeit steht. In
    Mitteleuropa gehörten damit die ersten zwei Stunden jedes Tages noch zum vorherigen.

    Eigene App statt der Fixture: die Zeitzone ist eine Einstellung, und `conftest` legt
    sie bewusst auf UTC fest — sonst hinge die ganze Testreihe an der Zone des Rechners
    (WP-113). Hier ist sie der Gegenstand der Prüfung und gehört darum ausdrücklich gesetzt.
    """
    application = create_app(settings.model_copy(update={"timezone": "Europe/Berlin"}))
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as client,
        application.router.lifespan_context(application),
    ):
        # 22:02 UTC am 2. — in Berlin ist es da bereits 00:02 des 3., also der zweite Tag
        # eines Grows, der am 1. begonnen hat.
        await client.post(
            "/api/v1/events",
            json={
                "grow_id": grow["id"],
                "type": "note",
                "title": "kurz nach Mitternacht",
                "occurred_at": datetime(2026, 8, 2, 22, 2, tzinfo=UTC).isoformat(),
            },
        )
        body = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()

    assert body[0]["day"] == 3, "00:02 Ortszeit gehoert zum neuen Tag, nicht zum alten"


async def test_the_timeline_is_chronological(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Anders als die Liste: eine Timeline liest man von vorn."""
    for day in (18, 4, 31):
        await client.post(
            "/api/v1/events",
            json={
                "grow_id": grow["id"],
                "type": "note",
                "occurred_at": datetime(2026, 8, day, tzinfo=UTC).isoformat(),
            },
        )
    body = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    assert [entry["day"] for entry in body] == [4, 18, 31]


async def test_the_timeline_shows_only_actual_device_switches(
    client: AsyncClient, committed_session: Any, grow: dict[str, Any]
) -> None:
    """Eine Timeline sagt, was passiert ist. Abgelehnte Versuche und eine erneute
    Anforderung desselben Ausgangs sind keine Schaltung und bleiben im Audit-Log.
    """
    device = Device(
        id="shelly1",
        grow_id=grow["id"],
        name="Shelly-Heizung",
        type="heater",
        driver_type="simulation",
    )
    committed_session.add(device)
    await committed_session.flush()

    entries = [
        AuditEntry(
            occurred_at=datetime(2026, 8, 4, 9, 0, tzinfo=UTC),
            actor_type=ActorType.AUTOMATION,
            actor_id="heat-rule",
            subject_type=SubjectType.DEVICE,
            subject_id=device.id,
            action="set_output",
            grow_id=grow["id"],
            value_before={"output": 0},
            value_after={"output": 100},
            outcome=ActionOutcome.APPLIED,
            reason="Temperatur 19,4 °C liegt unter 20 °C.",
            automation_name="Heizung",
        ),
        AuditEntry(
            occurred_at=datetime(2026, 8, 5, 9, 0, tzinfo=UTC),
            actor_type=ActorType.AUTOMATION,
            actor_id="heat-rule",
            subject_type=SubjectType.DEVICE,
            subject_id=device.id,
            action="set_output",
            grow_id=grow["id"],
            value_before={"output": 100},
            value_after={"output": 100},
            outcome=ActionOutcome.APPLIED,
            reason="Ausgang war bereits an.",
            automation_name="Heizung",
        ),
        AuditEntry(
            occurred_at=datetime(2026, 8, 6, 9, 0, tzinfo=UTC),
            actor_type=ActorType.AUTOMATION,
            actor_id="heat-rule",
            subject_type=SubjectType.DEVICE,
            subject_id=device.id,
            action="set_output",
            grow_id=grow["id"],
            value_before={"output": 100},
            value_after={},
            outcome=ActionOutcome.BLOCKED,
            reason="Temperatur zu niedrig.",
            automation_name="Heizung",
            blocked_reason="Mindestpause aktiv.",
        ),
        AuditEntry(
            occurred_at=datetime(2026, 8, 7, 9, 0, tzinfo=UTC),
            actor_type=ActorType.AUTOMATION,
            actor_id="heat-rule",
            subject_type=SubjectType.DEVICE,
            subject_id=device.id,
            action="set_output",
            grow_id=grow["id"],
            value_before={"output": 100},
            value_after={"output": 0},
            outcome=ActionOutcome.CLAMPED,
            reason="Temperatur 24,3 °C liegt über 24 °C.",
            automation_name="Heizung",
        ),
    ]
    committed_session.add_all(entries)
    await committed_session.commit()

    body = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()

    assert [entry["title"] for entry in body] == [
        "Shelly-Heizung eingeschaltet (100 %)",
        "Shelly-Heizung ausgeschaltet (0 %)",
    ]
    assert [entry["day"] for entry in body] == [4, 7]
    assert all(entry["type"] == "device_output" for entry in body)
    assert all(entry["source"] == "automation" for entry in body)
    assert body[0]["note"] == ("Automation: Heizung · Temperatur 19,4 °C liegt unter 20 °C.")
    assert all(entry["id"].startswith("device-action:") for entry in body)


async def test_an_event_without_a_title_still_reads_sensibly(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Ein Eintrag ohne Text ist schlechter als einer mit technischem Text."""
    await client.post(
        "/api/v1/events",
        json={"grow_id": grow["id"], "type": "irrigation", "payload": {"amount_ml": 2200}},
    )
    body = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    assert body[0]["title"] == "Irrigation (amount_ml=2200)"


async def test_the_timeline_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/events/timeline/gibt-es-nicht")).status_code == 404


# ── Ändern (WP-041c) ──────────────────────────────────────────────────────────


async def test_a_note_can_be_corrected_afterwards(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Eine Notiz nachträglich zu ergänzen ist der Normalfall: man schreibt „Blätter
    hängen" und weiss zwei Stunden später, woran es lag."""
    event = (
        await client.post(
            "/api/v1/events",
            json={"grow_id": grow["id"], "type": "note", "title": "Blätter hängen"},
        )
    ).json()

    response = await client.patch(
        f"/api/v1/events/{event['id']}",
        json={"note": "Nach dem Gießen wieder normal."},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["note"] == "Nach dem Gießen wieder normal."
    assert body["title"] == "Blätter hängen", "nicht mitgesendet heisst unverändert"


async def test_an_automatic_event_cannot_be_edited(
    client: AsyncClient, committed_session: Any, grow: dict[str, Any]
) -> None:
    """**Der Kern des Pakets.** Ein automatisches Ereignis ist der Beleg dafür, was das
    System getan hat. Wäre es änderbar, wäre jede Auswertung eines Grows wertlos —
    man könnte „Licht aus wegen Übertemperatur" in „Licht aus wie geplant" verwandeln,
    und niemand sähe es.
    """
    event = GrowEvent(
        grow_id=grow["id"],
        type="safety_shutdown",
        title="Licht aus wegen Übertemperatur",
        source=EventSource.SYSTEM,
        occurred_at=datetime.now(UTC),
    )
    committed_session.add(event)
    await committed_session.commit()

    response = await client.patch(f"/api/v1/events/{event.id}", json={"title": "wie geplant"})
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "system" in detail
    assert "Beleg" in detail, "die Meldung sagt warum, nicht nur dass"

    # Löschen bleibt möglich (§64) — es ist sichtbar, Ändern wäre es nicht.
    assert (await client.delete(f"/api/v1/events/{event.id}")).status_code == 204


async def test_editing_an_unknown_event_is_404(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/events/gibt-es-nicht", json={"note": "x"})
    assert response.status_code == 404


async def test_the_time_and_type_of_a_manual_event_can_be_corrected(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**WP-513, direkter Benutzerauftrag.** Vorher waren `occurred_at` und `type` als
    „Identität des Ereignisses" gesperrt — ein nachgetragener Eintrag hat aber oft das
    falsche Datum, weil er erst später eingetippt wurde, und die Art passt nicht immer
    beim ersten Mal. Gilt nur für manuelle Ereignisse; ein automatisches bleibt über
    `test_an_automatic_event_cannot_be_edited` gesperrt."""
    event = (
        await client.post("/api/v1/events", json={"grow_id": grow["id"], "type": "note"})
    ).json()
    response = await client.patch(
        f"/api/v1/events/{event['id']}",
        json={"occurred_at": "2020-01-01T00:00:00Z", "type": "irrigation"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["occurred_at"].startswith("2020-01-01")
    assert body["type"] == "irrigation"


async def test_the_timeline_carries_the_id_to_act_from(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Ohne ID war die Timeline eine Ansicht, aus der heraus man nichts tun konnte."""
    event = (
        await client.post(
            "/api/v1/events", json={"grow_id": grow["id"], "type": "note", "note": "x"}
        )
    ).json()
    timeline = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    assert [entry["id"] for entry in timeline] == [event["id"]]
