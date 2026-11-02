"""Node-Tokens am Ingest-Pfad (Spec §58, ADR-0008).

Die Entscheidung, die hier geprüft wird: **die Prüfung läuft immer, die Pflicht ist
einstellbar.** Ein mitgeschicktes Token wird auch dann geprüft, wenn keines verlangt ist
— ein falsches Geheimnis ist ein Fehler, nie ein „dann eben ohne". Damit ist es derselbe
Codepfad im Simulationsbetrieb und im Ernstfall; genau das unterscheidet die gewählte
Variante von „Prüfung im Simulationsmodus abgeschaltet".
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import create_app
from core.config import Settings
from core.database import Database
from devices.models import Node
from grow.models import Grow, GrowStatus
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def node_and_sensor(committed_session: AsyncSession) -> dict[str, str]:
    await ensure_sensor_types(committed_session)
    grow = Grow(number=770, name="Token", status=GrowStatus.ACTIVE, started_at=date(2026, 8, 1))
    committed_session.add(grow)
    committed_session.add(Node(id="node-token", name="Node mit Token"))
    committed_session.add(Node(id="node-offen", name="Node ohne Token"))
    await committed_session.flush()
    sensor = Sensor(
        grow_id=grow.id,
        sensor_type_id="temperature",
        name="Canopy",
        node_id="node-token",
    )
    committed_session.add(sensor)
    await committed_session.flush()
    ids = {"sensor_id": sensor.id, "grow_id": grow.id}
    await committed_session.commit()
    return ids


def _batch(sensor_id: str, value: float = 24.0) -> dict[str, Any]:
    return {
        "measurements": [
            {
                "sensor_id": sensor_id,
                "value": value,
                "unit": "celsius",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ]
    }


# ── Token erzeugen ────────────────────────────────────────────────────────────


async def test_a_token_is_returned_once_and_only_hashed(
    client: AsyncClient, node_and_sensor: dict[str, str], committed_session: AsyncSession
) -> None:
    response = await client.post("/api/v1/nodes/node-token/token")
    assert response.status_code == 201
    token = response.json()["token"]
    assert len(token) > 20

    node = await committed_session.get(Node, "node-token")
    assert node is not None
    await committed_session.refresh(node)
    assert node.token_hash is not None
    assert token not in node.token_hash, "der Klartext darf nicht in der Datenbank stehen"


async def test_the_node_list_says_whether_a_token_exists_but_never_which(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    await client.post("/api/v1/nodes/node-token/token")
    body = (await client.get("/api/v1/nodes/node-token")).json()
    assert body["has_token"] is True
    assert "token" not in body
    assert "token_hash" not in body, "auch der Hash gehört nicht in die API"


async def test_a_second_token_replaces_the_first(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """Zwei gültige Tokens für einen Node heissen, dass man nicht mehr weiss, wer
    schreibt."""
    first = (await client.post("/api/v1/nodes/node-token/token")).json()["token"]
    await client.post("/api/v1/nodes/node-token/token")

    response = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": first},
    )
    assert response.status_code == 401


async def test_a_token_can_be_removed(client: AsyncClient, node_and_sensor: dict[str, str]) -> None:
    await client.post("/api/v1/nodes/node-token/token")
    assert (await client.delete("/api/v1/nodes/node-token/token")).status_code == 204
    assert (await client.get("/api/v1/nodes/node-token")).json()["has_token"] is False


async def test_a_token_for_an_unknown_node_is_404(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/nodes/gibt-es-nicht/token")).status_code == 404


# ── Ingest ohne Pflicht ───────────────────────────────────────────────────────


async def test_without_a_token_ingest_works_when_none_is_required(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """Spec §49: ein frischer Clone und jedes Szenario müssen ohne Token laufen."""
    response = await client.post("/api/v1/measurements", json=_batch(node_and_sensor["sensor_id"]))
    assert response.status_code == 202
    assert response.json()["accepted"] == 1


async def test_a_wrong_token_is_refused_even_when_none_is_required(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """**Die zentrale Zusicherung von ADR-0008.** Ein falsches Geheimnis ist ein Fehler,
    nie ein „dann eben ohne" — sonst könnte man die Prüfung umgehen, indem man Unsinn
    schickt.
    """
    response = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": "falsch"},
    )
    assert response.status_code == 401


async def test_a_correct_token_works(client: AsyncClient, node_and_sensor: dict[str, str]) -> None:
    token = (await client.post("/api/v1/nodes/node-token/token")).json()["token"]
    response = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": token},
    )
    assert response.status_code == 202


async def test_the_node_id_header_is_only_a_shortcut(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """`X-Node-Id` beschleunigt die Suche, es berechtigt nicht."""
    token = (await client.post("/api/v1/nodes/node-token/token")).json()["token"]

    with_id = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": token, "X-Node-Id": "node-token"},
    )
    assert with_id.status_code == 202

    wrong = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": "falsch", "X-Node-Id": "node-token"},
    )
    assert wrong.status_code == 401


async def test_a_token_of_another_node_does_not_pass_as_this_one(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """Sonst wäre `X-Node-Id` eine Behauptung, die niemand prüft."""
    token = (await client.post("/api/v1/nodes/node-token/token")).json()["token"]
    response = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": token, "X-Node-Id": "node-offen"},
    )
    assert response.status_code == 401


# ── Ingest mit Pflicht ────────────────────────────────────────────────────────


@pytest.fixture
async def strict_client(settings: Settings, clean_database: Database) -> AsyncIterator[AsyncClient]:
    """Eine App mit `require_node_token=true`.

    Eigene Fixture, weil `Settings` unveränderlich ist (`frozen=True`) — die Einstellung
    lässt sich nicht nachträglich umschalten, und das ist gewollt.
    """
    strict = settings.model_copy(update={"require_node_token": True})
    application = create_app(strict)
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http_client,
        application.router.lifespan_context(application),
    ):
        yield http_client


async def test_without_a_token_ingest_is_refused_when_required(
    strict_client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    response = await strict_client.post(
        "/api/v1/measurements", json=_batch(node_and_sensor["sensor_id"])
    )
    assert response.status_code == 401
    detail = response.json()["detail"]
    assert "X-Node-Token" in detail, "die Meldung muss sagen, was fehlt"
    assert "/token" in detail, "und wie man eines bekommt"


async def test_with_a_token_ingest_works_when_required(
    strict_client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    token = (await strict_client.post("/api/v1/nodes/node-token/token")).json()["token"]
    response = await strict_client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": token},
    )
    assert response.status_code == 202


async def test_health_says_whether_tokens_are_required(
    strict_client: AsyncClient, client: AsyncClient
) -> None:
    """Der gefährlichste Fall ist nicht eine offene Anlage, sondern eine, die man für
    geschlossen hält."""
    assert (await strict_client.get("/api/v1/health")).json()["require_node_token"] is True
    assert (await client.get("/api/v1/health")).json()["require_node_token"] is False


# ── Ingest bei eingeschalteter Anmeldepflicht (WP-078) ────────────────────────


@pytest.fixture
async def locked_client(settings: Settings, clean_database: Database) -> AsyncIterator[AsyncClient]:
    """Eine App mit **beidem**: `require_auth=true` und `require_node_token=true`.

    Das ist die Anlage im Ernstfall — und der Fall, den bis zum Code-Review niemand
    gefahren hat. Es gab einen Test dafür, aber er prüfte einen Pfad, den die App nie
    ausgeliefert hat (`/api/v1/nodes/{id}/measurements`).
    """
    streng = settings.model_copy(update={"require_auth": True, "require_node_token": True})
    application = create_app(streng)
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http_client,
        application.router.lifespan_context(application),
    ):
        yield http_client


async def test_a_node_still_ingests_when_a_login_is_required(
    locked_client: AsyncClient,
    committed_session: AsyncSession,
    node_and_sensor: dict[str, str],
) -> None:
    """**Ein Node hat kein Cookie.** Würde die Sitzungspflicht auch für ihn gelten, könnte
    kein Node mehr einspeisen, sobald jemand die Anmeldung einschaltet — die Anlage wäre
    blind, und blind schaltet sie nicht mehr (§35).

    Das Token wird hier direkt in die Datenbank gesetzt: `POST /nodes/{id}/token` verlangt
    seit WP-078 die Rolle `admin`, und darum geht es in diesem Test nicht.
    """
    from core.secrets import hash_token, new_token

    token = new_token()
    node = await committed_session.get(Node, "node-token")
    assert node is not None
    node.token_hash = hash_token(token)
    await committed_session.commit()

    response = await locked_client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": token},
    )
    assert response.status_code == 202, response.text
    assert response.json()["accepted"] == 1


async def test_reading_measurements_still_needs_a_login(locked_client: AsyncClient) -> None:
    """**Derselbe Präfix, zwei verschiedene Fragen.** Schreiben ist der Ingest-Pfad eines
    Nodes, Lesen sind die Messdaten der Anlage — die Ausnahme gilt nur für die Methode,
    für die sie gedacht ist."""
    response = await locked_client.get("/api/v1/measurements/series?range=day")
    assert response.status_code == 401


async def test_minting_a_node_token_needs_a_login(locked_client: AsyncClient) -> None:
    """**Ein Node-Token ist der Zugang zum Ingest-Pfad.** Bis zum Code-Review war dieser
    Endpunkt ohne jede Anmeldung erreichbar: `OPEN_PREFIXES` öffnete `/api/v1/nodes/` und
    damit die Verwaltung statt des Ingest."""
    assert (await locked_client.post("/api/v1/nodes/node-token/token")).status_code == 401
    assert (await locked_client.delete("/api/v1/nodes/node-token/token")).status_code == 401


# ── Lebenszeichen ueber den HTTPS-Weg (WP-186a, ADR-0026) ────────────────────────────────


async def test_a_node_that_delivers_is_marked_online(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """**Wer liefert, ist online.**

    Ueber MQTT schreibt der `status`-Pfad den Zeitstempel fort; der HTTPS-Weg hat kein
    solches Topic. Ohne diese Stelle stand ein Node auf OFFLINE, waehrend er alle zehn
    Sekunden Werte schickte — am 2026-09-06 an echter Hardware genau so beobachtet. Eine
    Ueberwachung, die das meldet, ist wertlos: danach faellt auch ein echter Ausfall nicht
    mehr auf.
    """
    vorher = (await client.get("/api/v1/nodes/node-token")).json()
    assert vorher["last_seen_at"] is None

    token = (await client.post("/api/v1/nodes/node-token/token")).json()["token"]
    antwort = await client.post(
        "/api/v1/measurements",
        json=_batch(node_and_sensor["sensor_id"]),
        headers={"X-Node-Token": token},
    )
    assert antwort.status_code == 202

    nachher = (await client.get("/api/v1/nodes/node-token")).json()
    assert nachher["last_seen_at"] is not None
    assert nachher["status"] == "online"


async def test_without_a_token_nobody_is_marked_online(
    client: AsyncClient, node_and_sensor: dict[str, str]
) -> None:
    """Ohne Token ist nicht bekannt, **wer** geliefert hat.

    Den Node aus dem Inhalt der Werte zu erraten waere eine zweite, schwaechere Identitaet
    neben ADR-0008 — und sie liesse sich von jedem setzen, der die Sensor-ID kennt.
    """
    antwort = await client.post("/api/v1/measurements", json=_batch(node_and_sensor["sensor_id"]))
    assert antwort.status_code == 202

    nachher = (await client.get("/api/v1/nodes/node-token")).json()
    assert nachher["last_seen_at"] is None, "ohne Token kein Lebenszeichen"
