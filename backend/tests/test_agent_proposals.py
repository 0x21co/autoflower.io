"""Vorschlags-Warteschlange (ADR-0038, WP-561): ein Agent schlägt vor, ein Mensch entscheidet."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from api.main import create_app
from auth.models import Role
from auth.service import create_user
from automation.models import ActorType, AuditEntry
from core.config import Settings
from core.database import Database

GUT = "ein-langes-passwort"
NOW = datetime(2026, 11, 3, 12, tzinfo=UTC)
LIMITS = {"max_temperature": 32.0, "min_temperature": 15.0}


@pytest.fixture
async def app(settings: Settings, clean_database: Database) -> AsyncIterator[Any]:
    streng = settings.model_copy(update={"require_auth": True})
    application = create_app(streng, database=Database(streng, engine=clean_database.engine))
    async with application.router.lifespan_context(application):
        yield application


async def _mensch(app: Any, db: Database, name: str, role: Role) -> AsyncClient:
    async with db.session_factory() as session:
        await create_user(session, name=name, password=GUT, role=role, now=NOW)
        await session.commit()
    http = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    assert (
        await http.post("/api/v1/auth/login", json={"name": name, "password": GUT})
    ).status_code == 200
    return http


async def _agent(app: Any, mensch: AsyncClient, scope: str = "write") -> AsyncClient:
    token = (
        await mensch.post("/api/v1/auth/tokens", json={"name": "Agent", "scope": scope})
    ).json()["token"]
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )


async def _grow(mensch: AsyncClient) -> str:
    return str((await mensch.post("/api/v1/grows", json={"name": "G"})).json()["id"])


async def test_ein_vorschlag_aendert_nichts_und_die_freigabe_schreibt(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = await _grow(owner)
    async with await _agent(app, owner) as agent:
        antwort = await agent.post(
            "/api/v1/agent-proposals",
            json={
                "grow_id": grow,
                "kind": "safety_limits",
                "payload": LIMITS,
                "reason": "Autoflower, Kunststoffzelt: Hitze ab 32 Grad vermeiden.",
            },
        )
        assert antwort.status_code == 201, antwort.text
        vorschlag = antwort.json()
        assert vorschlag["proposed_by"] == "mcp:Agent"
        assert vorschlag["status"] == "pending"
    # Noch nichts geschrieben.
    assert (await owner.get(f"/api/v1/safety/{grow}")).json()["configured"] is False

    freigabe = await owner.post(f"/api/v1/agent-proposals/{vorschlag['id']}/approve")
    assert freigabe.status_code == 200, freigabe.text
    assert freigabe.json()["status"] == "approved" and freigabe.json()["decided_by"] == "chef"
    limits = (await owner.get(f"/api/v1/safety/{grow}")).json()
    assert limits["configured"] is True and limits["limits"]["max_temperature"] == 32.0

    async with clean_database.session_factory() as session:
        eintrag = await session.scalar(
            select(AuditEntry).where(AuditEntry.action == "approve_proposal")
        )
    assert eintrag is not None and eintrag.actor_type is ActorType.USER
    assert "mcp:Agent" in eintrag.reason


async def test_ein_agent_gibt_sich_nicht_selbst_frei(app: Any, clean_database: Database) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = await _grow(owner)
    async with await _agent(app, owner) as agent:
        vorschlag = (
            await agent.post(
                "/api/v1/agent-proposals",
                json={
                    "grow_id": grow,
                    "kind": "autonomy_level",
                    "payload": {"autonomy_level": 3},
                    "reason": "Die Anlage läuft stabil, Stufe 3 wäre sinnvoll.",
                },
            )
        ).json()
        for aktion in ("approve", "reject"):
            antwort = await agent.post(f"/api/v1/agent-proposals/{vorschlag['id']}/{aktion}")
            assert antwort.status_code == 403, aktion
    assert (await owner.get(f"/api/v1/grows/{grow}")).json()["autonomy_level"] == 0


async def test_autonomie_vorschlag_wird_erst_mit_freigabe_wirksam(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = await _grow(owner)
    async with await _agent(app, owner) as agent:
        vorschlag = (
            await agent.post(
                "/api/v1/agent-proposals",
                json={
                    "grow_id": grow,
                    "kind": "autonomy_level",
                    "payload": {"autonomy_level": 2},
                    "reason": "Empfehlungen sollen vorerst nur beschrieben werden.",
                },
            )
        ).json()
    assert (await owner.get(f"/api/v1/grows/{grow}")).json()["autonomy_level"] == 0
    assert (
        await owner.post(f"/api/v1/agent-proposals/{vorschlag['id']}/approve")
    ).status_code == 200
    assert (await owner.get(f"/api/v1/grows/{grow}")).json()["autonomy_level"] == 2
    # Entschieden ist entschieden.
    zweite = await owner.post(f"/api/v1/agent-proposals/{vorschlag['id']}/approve")
    assert zweite.status_code == 409


async def test_nur_ein_admin_entscheidet_und_ablehnen_aendert_nichts(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    bediener = await _mensch(app, clean_database, "bedien", Role.OPERATOR)
    grow = await _grow(owner)
    vorschlag = (
        await bediener.post(
            "/api/v1/agent-proposals",
            json={
                "grow_id": grow,
                "kind": "safety_limits",
                "payload": LIMITS,
                "reason": "Vorschlag eines Bedieners, zur Prüfung.",
            },
        )
    ).json()
    assert (
        await bediener.post(f"/api/v1/agent-proposals/{vorschlag['id']}/approve")
    ).status_code == 403
    abgelehnt = await owner.post(f"/api/v1/agent-proposals/{vorschlag['id']}/reject")
    assert abgelehnt.status_code == 200 and abgelehnt.json()["status"] == "rejected"
    assert (await owner.get(f"/api/v1/safety/{grow}")).json()["configured"] is False


async def test_unlesbare_nutzlast_und_neuer_vorschlag_ersetzt_den_alten(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = await _grow(owner)
    schlecht = await owner.post(
        "/api/v1/agent-proposals",
        json={
            "grow_id": grow,
            "kind": "autonomy_level",
            "payload": {"autonomy_level": 9},
            "reason": "Zu hoher Wert zum Ausprobieren.",
        },
    )
    assert schlecht.status_code == 422
    unbekannt = await owner.post(
        "/api/v1/agent-proposals",
        json={
            "grow_id": "gibt-es-nicht",
            "kind": "autonomy_level",
            "payload": {"autonomy_level": 1},
            "reason": "Dieser Grow existiert nicht.",
        },
    )
    assert unbekannt.status_code == 404
    for wert in (1, 2):
        await owner.post(
            "/api/v1/agent-proposals",
            json={
                "grow_id": grow,
                "kind": "autonomy_level",
                "payload": {"autonomy_level": wert},
                "reason": f"Vorschlag Nummer {wert} für die Stufe.",
            },
        )
    offen = (await owner.get("/api/v1/agent-proposals", params={"status": "pending"})).json()
    assert len(offen) == 1 and offen[0]["payload"] == {"autonomy_level": 2}
