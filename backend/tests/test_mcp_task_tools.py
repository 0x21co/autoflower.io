"""Aufgaben-Werkzeuge, Playbooks, Prompts und Resources des MCP-Servers (ADR-0038)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from api import mcp_playbook_store as store
from api.main import create_app
from auth.models import Role
from auth.service import create_user
from core.config import Settings
from core.database import Database

GUT = "ein-langes-passwort"
NOW = datetime(2026, 11, 3, 12, tzinfo=UTC)


@pytest.fixture
async def app(settings: Settings, clean_database: Database) -> AsyncIterator[Any]:
    streng = settings.model_copy(update={"require_auth": True})
    application = create_app(streng, database=Database(streng, engine=clean_database.engine))
    async with application.router.lifespan_context(application):
        yield application


async def _clients(app: Any, db: Database, scope: str = "write") -> tuple[AsyncClient, AsyncClient]:
    async with db.session_factory() as session:
        await create_user(session, name="chef", password=GUT, role=Role.OWNER, now=NOW)
        await session.commit()
    mensch = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await mensch.post("/api/v1/auth/login", json={"name": "chef", "password": GUT})
    token = (
        await mensch.post("/api/v1/auth/tokens", json={"name": "Agent", "scope": scope})
    ).json()["token"]
    agent = AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )
    return mensch, agent


async def _rpc(agent: AsyncClient, method: str, params: dict[str, Any] | None = None) -> Any:
    antwort = await agent.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    )
    assert antwort.status_code == 200, antwort.text
    return antwort.json()


async def _tool(agent: AsyncClient, name: str, arguments: dict[str, Any]) -> Any:
    result = (await _rpc(agent, "tools/call", {"name": name, "arguments": arguments}))["result"]
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"])


async def test_alle_karten_gibt_es_in_beiden_sprachen() -> None:
    assert list(store.cards("de")) == list(store.cards("en"))
    assert len(store.cards("de")) >= 15
    for lang in store.LANGUAGES:
        for number in store.cards(lang):
            assert store.read_card(number, lang)
    assert store.read_card("99.9") is None


async def test_alle_playbooks_gibt_es_auf_deutsch_und_englisch() -> None:
    for key in store.PLAYBOOKS:
        for lang in store.LANGUAGES:
            text = store.read(key, lang)
            assert text and text.startswith("#"), (key, lang)
    assert store.read("gibt-es-nicht") is None
    # Keine Zahlen für Zielwerte in den Playbooks (CLAUDE.md §6): Temperaturen und Prozentwerte.
    import re

    for key in store.PLAYBOOKS:
        for lang in store.LANGUAGES:
            assert not re.search(r"\b\d+\s?(°C|%)", store.read(key, lang) or ""), (key, lang)


async def test_playbook_werkzeug_prompts_und_resources(app: Any, clean_database: Database) -> None:
    _, agent = await _clients(app, clean_database, "read")
    init = (await _rpc(agent, "initialize", {"protocolVersion": "2025-06-18"}))["result"]
    assert {"tools", "prompts", "resources"} <= set(init["capabilities"])
    assert "playbook_get" in init["instructions"]

    tools = [t["name"] for t in (await _rpc(agent, "tools/list"))["result"]["tools"]]
    for name in (
        "playbook_get",
        "grow_status",
        "grow_report",
        "grow_history",
        "grow_diagnose",
        "setup_checklist",
        "propose_change",
    ):
        assert name in tools

    antwort = (
        await _rpc(
            agent,
            "tools/call",
            {"name": "playbook_get", "arguments": {"name": "rules", "language": "en"}},
        )
    )["result"]
    assert "Do not invent numbers" in antwort["content"][0]["text"]
    deutsch = (
        await _rpc(agent, "tools/call", {"name": "playbook_get", "arguments": {"name": "setup"}})
    )["result"]
    assert "Bestandsaufnahme" in deutsch["content"][0]["text"]

    prompts = (await _rpc(agent, "prompts/list"))["result"]["prompts"]
    namen = {p["name"] for p in prompts}
    assert set(store.PLAYBOOKS) <= namen
    assert {n for n in namen if n.startswith("karte-")} == {
        f"karte-{k.replace('.', '-')}" for k in store.cards()
    }
    karte = (await _rpc(agent, "prompts/get", {"name": "karte-4-2", "arguments": {"language": "en"}}))[
        "result"
    ]
    assert "Prepare the phase change" in karte["messages"][0]["content"]["text"]
    assert "Rules for agents" in karte["messages"][0]["content"]["text"] or "Direkt" in karte["messages"][0]["content"]["text"] or "Execute directly" in karte["messages"][0]["content"]["text"]
    einzeln = (
        await _rpc(agent, "tools/call", {"name": "playbook_get", "arguments": {"name": "karten", "card": "6.1"}})
    )["result"]["content"][0]["text"]
    assert "Something is wrong" in einzeln or "stimmt nicht" in einzeln
    assert "### 1.1" not in einzeln
    prompt = (
        await _rpc(
            agent,
            "prompts/get",
            {"name": "diagnose", "arguments": {"language": "en", "grow": "Zelt 1"}},
        )
    )["result"]
    text = prompt["messages"][0]["content"]["text"]
    assert "rules for agents" in text and "Finding errors" in text and "Grow: Zelt 1" in text

    resources = (await _rpc(agent, "resources/list"))["result"]["resources"]
    assert len(resources) == len(store.PLAYBOOKS) * 2
    gelesen = (await _rpc(agent, "resources/read", {"uri": "autoflower://playbooks/status.de"}))[
        "result"
    ]
    assert gelesen["contents"][0]["text"].startswith("# Status")
    assert "error" in await _rpc(agent, "resources/read", {"uri": "autoflower://playbooks/x.de"})
    assert "error" in await _rpc(agent, "prompts/get", {"name": "gibt-es-nicht"})


async def test_status_und_report_buendeln_die_endpunkte(app: Any, clean_database: Database) -> None:
    mensch, agent = await _clients(app, clean_database, "read")
    grow = (await mensch.post("/api/v1/grows", json={"name": "Zelt Eins"})).json()["id"]
    status = await _tool(agent, "grow_status", {})
    eintrag = status["grows"][0]
    assert eintrag["grow"]["id"] == grow
    for abschnitt in ("monitoring", "current", "devices", "open_alerts", "stale_sensors"):
        assert abschnitt in eintrag
    gezielt = await _tool(agent, "grow_status", {"grow_ids": [grow, "gibt-es-nicht"]})
    assert gezielt["grows"][1]["error"] == 404  # ein Teilfehler bricht nicht ab
    report = (await _tool(agent, "grow_report", {"grow_ids": [grow]}))["reports"][0]
    for abschnitt in ("phases", "zones", "safety", "automations", "pending_proposals", "pdf"):
        assert abschnitt in report


async def test_historie_gruppiert_nach_akteur(app: Any, clean_database: Database) -> None:
    mensch, agent = await _clients(app, clean_database, "write")
    grow = (await mensch.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    await _tool(
        agent,
        "propose_change",
        {
            "grow_id": grow,
            "kind": "autonomy_level",
            "payload": {"autonomy_level": 1},
            "reason": "Vorschlag für die Historie.",
        },
    )
    await agent.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "api_write",
                "arguments": {
                    "method": "PATCH",
                    "path": f"/api/v1/grows/{grow}",
                    "body": {"name": "Neu"},
                    "reason": "Umbenannt zum Test.",
                },
            },
        },
    )
    verlauf = await _tool(agent, "grow_history", {"grow_id": grow})
    assert {"actions_by_actor", "counts", "since"} <= set(verlauf)
    fehlt = (await _rpc(agent, "tools/call", {"name": "grow_history", "arguments": {}}))["result"]
    assert "grow_id" in fehlt["content"][0]["text"]


async def test_diagnose_nennt_fehlende_sicherheitsgrenzen_als_vorschlag(
    app: Any, clean_database: Database
) -> None:
    mensch, agent = await _clients(app, clean_database, "read")
    grow = (await mensch.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    diagnose = await _tool(agent, "grow_diagnose", {"grow_id": grow})
    schluessel = {f["key"]: f for f in diagnose["findings"]}
    assert schluessel["safety_not_configured"]["who"] == "proposal"
    assert schluessel["safety_not_configured"]["severity"] == "high"
    assert "raw" in diagnose and "consistency" in diagnose["raw"]


async def test_checkliste_ohne_und_mit_grow_und_vorschlag(
    app: Any, clean_database: Database
) -> None:
    mensch, agent = await _clients(app, clean_database, "write")
    leer = await _tool(agent, "setup_checklist", {})
    assert leer["complete"] is False and leer["next"] == ["grow"]

    grow = (await mensch.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    liste = await _tool(agent, "setup_checklist", {"grow_id": grow})
    items = {i["key"]: i for i in liste["items"]}
    assert items["safety_limits"]["who"] == "proposal" and items["safety_limits"]["ok"] is False
    assert items["autonomy_level"]["who"] == "proposal"
    assert liste["complete"] is False

    vorschlag = await _tool(
        agent,
        "propose_change",
        {
            "grow_id": grow,
            "kind": "safety_limits",
            "payload": {"max_temperature": 30.0},
            "reason": "Autoflower im Zelt, Hitzegrenze vorschlagen.",
        },
    )
    assert vorschlag["proposed"] is True
    nachher = await _tool(agent, "setup_checklist", {"grow_id": grow})
    sicher = {i["key"]: i for i in nachher["items"]}["safety_limits"]
    assert "wartet auf Freigabe" in sicher["detail"]
    assert len(nachher["pending_proposals"]) == 1


async def test_ein_lesetoken_kann_nicht_vorschlagen(app: Any, clean_database: Database) -> None:
    mensch, agent = await _clients(app, clean_database, "read")
    grow = (await mensch.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    ergebnis = await _tool(
        agent,
        "propose_change",
        {
            "grow_id": grow,
            "kind": "autonomy_level",
            "payload": {"autonomy_level": 2},
            "reason": "Ein Lesetoken darf das nicht.",
        },
    )
    assert ergebnis["proposed"] is False and ergebnis["status"] == 403


async def test_markdown_bericht_und_strukturierte_ergebnisse(
    app: Any, clean_database: Database
) -> None:
    mensch, agent = await _clients(app, clean_database, "read")
    await mensch.post("/api/v1/grows", json={"name": "Zelt Eins"})
    roh = (await _rpc(agent, "tools/call", {"name": "grow_status", "arguments": {}}))["result"]
    assert roh["structuredContent"]["grows"][0]["grow"]["name"] == "Zelt Eins"
    assert json.loads(roh["content"][0]["text"]) == roh["structuredContent"]

    md = (
        await _rpc(
            agent, "tools/call", {"name": "grow_status", "arguments": {"format": "markdown"}}
        )
    )["result"]
    text = md["content"][0]["text"]
    assert text.startswith("## Zelt Eins") and "### Geräte" in text and "### Offene Alarme" in text
    assert md["structuredContent"]["grows"], "strukturierte Daten bleiben auch bei Markdown"

    report = (
        await _rpc(
            agent, "tools/call", {"name": "grow_report", "arguments": {"format": "markdown"}}
        )
    )["result"]["content"][0]["text"]
    assert "Sicherheitsgrenzen:** NICHT gesetzt" in report and "PDF-Report:" in report


async def test_mcp_laesst_sich_abschalten(settings: Settings, clean_database: Database) -> None:
    aus = settings.model_copy(update={"mcp_enabled": False})
    application = create_app(aus, database=Database(aus, engine=clean_database.engine))
    async with (
        AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http,
        application.router.lifespan_context(application),
    ):
        assert (await http.post("/mcp", json={})).status_code == 404
        assert (await http.get("/.well-known/oauth-authorization-server")).status_code == 404
        assert (await http.post("/oauth/register", json={})).status_code == 404


async def test_lokal_ohne_anmeldepflicht_token_per_login_und_mcp(
    settings: Settings, clean_database: Database
) -> None:
    """Ein Hub ohne `require_auth` braucht für MCP trotzdem einen Benutzer und einen Token."""
    application = create_app(settings, database=Database(settings, engine=clean_database.engine))
    async with (
        AsyncClient(transport=ASGITransport(app=application), base_url="http://hub.lan") as http,
        application.router.lifespan_context(application),
    ):
        async with clean_database.session_factory() as session:
            await create_user(session, name="chef", password=GUT, role=Role.OWNER, now=NOW)
            await session.commit()
        assert (
            await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        ).status_code == 401
        assert (
            await http.post("/api/v1/auth/login", json={"name": "chef", "password": GUT})
        ).status_code == 200
        token = (
            await http.post("/api/v1/auth/tokens", json={"name": "lokal", "scope": "read"})
        ).json()["token"]
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://hub.lan",
            headers={"Authorization": f"Bearer {token}"},
        ) as agent:
            assert (await _rpc(agent, "ping"))["result"] == {}
            # Auch ohne Anmeldepflicht gilt der Umfang des Tokens.
            assert (await agent.post("/api/v1/grows", json={"name": "x"})).status_code == 403
