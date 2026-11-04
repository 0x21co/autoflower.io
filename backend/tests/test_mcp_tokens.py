"""API-Tokens und der MCP-Endpunkt (ADR-0037, WP-551 bis WP-554).

**Geprüft wird gegen eine App mit Anmeldepflicht**, durch die ganze Middleware: die Sperren für
Agenten liegen im Zusammenspiel von Token, Pfad und Handler, und eine Prüfung an nur einem
davon zeigte den Fehler nicht (dieselbe Lehre wie in `test_auth_guard.py`).
"""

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


@pytest.fixture
async def app(settings: Settings, clean_database: Database) -> AsyncIterator[Any]:
    streng = settings.model_copy(update={"require_auth": True})
    application = create_app(streng, database=Database(streng, engine=clean_database.engine))
    async with application.router.lifespan_context(application):
        yield application


async def _mensch(app: Any, clean_database: Database, name: str, role: Role) -> AsyncClient:
    async with clean_database.session_factory() as session:
        await create_user(session, name=name, password=GUT, role=role, now=NOW)
        await session.commit()
    http = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    antwort = await http.post("/api/v1/auth/login", json={"name": name, "password": GUT})
    assert antwort.status_code == 200, antwort.text
    return http


async def _token(mensch: AsyncClient, scope: str = "read", name: str = "test") -> str:
    antwort = await mensch.post("/api/v1/auth/tokens", json={"name": name, "scope": scope})
    assert antwort.status_code == 201, antwort.text
    return str(antwort.json()["token"])


def _agent(app: Any, token: str) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )


async def _rpc(agent: AsyncClient, method: str, params: dict[str, Any] | None = None) -> Any:
    antwort = await agent.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    )
    assert antwort.status_code == 200, antwort.text
    return antwort.json()


async def _tool(agent: AsyncClient, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    antwort = await _rpc(agent, "tools/call", {"name": name, "arguments": arguments})
    return antwort["result"]  # type: ignore[no-any-return]


# ── Tokens ────────────────────────────────────────────────────────────────────


async def test_ein_token_wird_nur_einmal_im_klartext_gezeigt(
    app: Any, clean_database: Database
) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    klartext = await _token(mensch)
    assert klartext.startswith("afl_")
    liste = (await mensch.get("/api/v1/auth/tokens")).json()
    assert len(liste) == 1
    assert "token" not in liste[0]
    assert klartext not in str(liste)


async def test_ein_token_ersetzt_das_cookie_und_erbt_die_rolle(
    app: Any, clean_database: Database
) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.VIEWER)
    async with _agent(app, await _token(mensch)) as agent:
        assert (await agent.get("/api/v1/auth/me")).json()["name"] == "thomas"
        assert (await agent.get("/api/v1/grows")).status_code == 200


async def test_ein_falscher_token_ist_401(app: Any, clean_database: Database) -> None:
    await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, "afl_falsch") as agent:
        assert (await agent.get("/api/v1/grows")).status_code == 401


async def test_ein_widerrufener_token_gilt_sofort_nicht_mehr(
    app: Any, clean_database: Database
) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    klartext = await _token(mensch)
    token_id = (await mensch.get("/api/v1/auth/tokens")).json()[0]["id"]
    async with _agent(app, klartext) as agent:
        assert (await agent.get("/api/v1/grows")).status_code == 200
        assert (await mensch.delete(f"/api/v1/auth/tokens/{token_id}")).status_code == 204
        assert (await agent.get("/api/v1/grows")).status_code == 401


async def test_ein_abgeschalteter_besitzer_verliert_seine_tokens(
    app: Any, clean_database: Database
) -> None:
    from auth.models import User

    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    klartext = await _token(mensch)
    async with clean_database.session_factory() as session:
        user = await session.scalar(select(User))
        assert user is not None
        user.enabled = False
        await session.commit()
    async with _agent(app, klartext) as agent:
        assert (await agent.get("/api/v1/grows")).status_code == 401


async def test_fremde_tokens_lassen_sich_nicht_widerrufen(
    app: Any, clean_database: Database
) -> None:
    eins = await _mensch(app, clean_database, "eins", Role.OWNER)
    zwei = await _mensch(app, clean_database, "zwei", Role.OWNER)
    await _token(eins)
    fremde_id = (await eins.get("/api/v1/auth/tokens")).json()[0]["id"]
    assert (await zwei.delete(f"/api/v1/auth/tokens/{fremde_id}")).status_code == 404


async def test_ein_token_kann_keine_tokens_verwalten(app: Any, clean_database: Database) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, await _token(mensch, "write")) as agent:
        assert (await agent.get("/api/v1/auth/tokens")).status_code == 403
        antwort = await agent.post("/api/v1/auth/tokens", json={"name": "mehr"})
        assert antwort.status_code == 403
        assert (await agent.get("/api/v1/auth/users")).status_code == 403


# ── Scope und Sperren ─────────────────────────────────────────────────────────


async def test_ein_lesetoken_schreibt_nicht(app: Any, clean_database: Database) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, await _token(mensch, "read")) as agent:
        antwort = await agent.post("/api/v1/grows", json={"name": "Neu"})
        assert antwort.status_code == 403
        assert "nur lesen" in antwort.json()["details"]["hinweis"]


async def test_ein_schreibtoken_darf_einen_grow_anlegen_aber_nicht_die_rolle_uebersteigen(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    async with _agent(app, await _token(owner, "write")) as agent:
        assert (await agent.post("/api/v1/grows", json={"name": "Neu"})).status_code == 201

    betrachter = await _mensch(app, clean_database, "gast", Role.VIEWER)
    async with _agent(app, await _token(betrachter, "write")) as agent:
        assert (await agent.post("/api/v1/grows", json={"name": "Nein"})).status_code == 403


async def test_sicherheitsgrenzen_sind_auch_fuer_einen_owner_token_gesperrt(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = (await owner.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    async with _agent(app, await _token(owner, "write")) as agent:
        for method, path in (
            ("PUT", f"/api/v1/safety/{grow}"),
            ("PUT", f"/api/v1/ai-mode/{grow}"),
            ("PUT", "/api/v1/settings/betriebsart"),
            ("POST", "/api/v1/settings/backup/restore"),
            ("POST", "/api/v1/firmware/releases"),
            ("POST", "/api/v1/provisioning/boards/x/flash"),
        ):
            antwort = await agent.request(method, path, json={})
            assert antwort.status_code == 403, (method, path, antwort.text)
            assert "gesperrt" in antwort.json()["message"], (method, path)
        # Lesen bleibt erlaubt: wer die Grenzen nicht sieht, kann nicht beurteilen, warum
        # eine Aktion blockiert wurde.
        assert (await agent.get(f"/api/v1/safety/{grow}")).status_code == 200


async def test_die_pfadsperre_ist_kein_praefix(app: Any, clean_database: Database) -> None:
    """Nicht `startswith`: `/safetyx` und ein Pfad mit `..` sind keine Sicherheitsgrenzen —
    aber `/safety/{id}/` mit Schrägstrich am Ende ist eine (ADR-0022 P0-2)."""
    from api.auth_guard import agent_refusal

    assert agent_refusal("PUT", "/api/v1/safety/abc/") is not None
    assert agent_refusal("PUT", "/api/v1/safety/abc") is not None
    assert agent_refusal("POST", "/api/v1/safety/abc/fail-safe") is None
    assert agent_refusal("GET", "/api/v1/safety/abc") is None
    assert agent_refusal("PUT", "/api/v1/safetyx/abc") is None
    assert agent_refusal("GET", "/api/v1/auth/me") is None
    assert agent_refusal("POST", "/api/v1/auth/password") is not None
    assert agent_refusal("GET", "/api/v1/auth/tokens") is not None


async def test_den_autonomie_level_aendert_ein_agent_nicht_den_namen_schon(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = (await owner.post("/api/v1/grows", json={"name": "Alt"})).json()["id"]
    async with _agent(app, await _token(owner, "write")) as agent:
        sperre = await agent.patch(f"/api/v1/grows/{grow}", json={"autonomy_level": 3})
        assert sperre.status_code == 403
        assert "Autonomie" in str(sperre.json())
        anlegen = await agent.post("/api/v1/grows", json={"name": "X", "autonomy_level": 2})
        assert anlegen.status_code == 403
        name = await agent.patch(f"/api/v1/grows/{grow}", json={"name": "Neu"})
        assert name.status_code == 200
        assert name.json()["name"] == "Neu"
    # Der Mensch darf es weiterhin.
    mensch = await owner.patch(f"/api/v1/grows/{grow}", json={"autonomy_level": 1})
    assert mensch.status_code == 200


async def test_die_agentenmarke_schraenkt_nur_ein(app: Any, clean_database: Database) -> None:
    """`X-Motherplant-Agent` von aussen öffnet nichts — sie schaltet nur die Sperren zu."""
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = (await owner.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    gesperrt = await owner.patch(
        f"/api/v1/grows/{grow}",
        json={"autonomy_level": 1},
        headers={"X-Motherplant-Agent": "mcp"},
    )
    assert gesperrt.status_code == 403
    # Ohne Token und ohne Anmeldung öffnet die Marke nichts.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonym:
        offen = await anonym.get("/api/v1/grows", headers={"X-Motherplant-Agent": "mcp"})
        assert offen.status_code == 401


# ── MCP ───────────────────────────────────────────────────────────────────────


async def test_mcp_verlangt_einen_token(app: Any, clean_database: Database) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    ohne = await mensch.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert ohne.status_code == 401
    assert ohne.headers["www-authenticate"].startswith("Bearer")


async def test_mcp_ohne_anmeldepflicht_verlangt_trotzdem_einen_token(
    settings: Settings, clean_database: Database
) -> None:
    offen = create_app(settings, database=Database(settings, engine=clean_database.engine))
    async with (
        AsyncClient(transport=ASGITransport(app=offen), base_url="http://test") as http,
        offen.router.lifespan_context(offen),
    ):
        antwort = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert antwort.status_code == 401


async def test_mcp_handshake_und_werkzeugliste(app: Any, clean_database: Database) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, await _token(mensch)) as agent:
        init = await _rpc(agent, "initialize", {"protocolVersion": "2025-06-18"})
        assert init["result"]["protocolVersion"] == "2025-06-18"
        assert init["result"]["serverInfo"]["name"] == "autoflower"
        tools = (await _rpc(agent, "tools/list"))["result"]["tools"]
        namen = [t["name"] for t in tools]
        assert namen[:4] == ["api_search", "api_describe", "api_read", "api_write"]
        assert "grow_status" in namen and "playbook_get" in namen
        hints = {t["name"]: t["annotations"] for t in tools}
        assert hints["api_read"]["readOnlyHint"] is True
        assert hints["api_write"]["destructiveHint"] is True
        # Eine Benachrichtigung (ohne id) bekommt kein JSON, nur 202.
        stille = await agent.post(
            "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        assert stille.status_code == 202


async def test_mcp_get_ist_405_und_kaputtes_json_ein_parse_error(
    app: Any, clean_database: Database
) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, await _token(mensch)) as agent:
        assert (await agent.get("/mcp")).status_code == 405
        kaputt = await agent.post("/mcp", content=b"{nicht json")
        assert kaputt.json()["error"]["code"] == -32700


async def test_mcp_suche_zeigt_keine_gesperrten_endpunkte(
    app: Any, clean_database: Database
) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, await _token(mensch, "read")) as agent:
        gefunden = (await _tool(agent, "api_search", {"query": "grows"}))["content"][0]["text"]
        assert "GET /api/v1/grows" in gefunden
        assert "POST /api/v1/grows" not in gefunden  # Lesetoken: keine Schreib-Endpunkte
        passwort = (await _tool(agent, "api_search", {"query": "password auth users"}))["content"][
            0
        ]
        assert "/api/v1/auth" not in passwort["text"]
    async with _agent(app, await _token(mensch, "write", "schreiber")) as agent:
        gefunden = (await _tool(agent, "api_search", {"query": "grows"}))["content"][0]["text"]
        assert "POST /api/v1/grows" in gefunden
        grenzen = await _tool(agent, "api_search", {"query": "safety grenzen setzen"})
        assert "PUT /api/v1/safety" not in grenzen["content"][0]["text"]


async def test_mcp_lesen_und_beschreiben(app: Any, clean_database: Database) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    await owner.post("/api/v1/grows", json={"name": "Zelt Eins"})
    async with _agent(app, await _token(owner, "write")) as agent:
        gelesen = await _tool(agent, "api_read", {"path": "/api/v1/grows"})
        assert gelesen["isError"] is False
        assert "Zelt Eins" in gelesen["content"][0]["text"]
        beschrieben = await _tool(
            agent, "api_describe", {"method": "POST", "path": "/api/v1/grows"}
        )
        assert "requestBody" in beschrieben["content"][0]["text"]


async def test_mcp_ruft_nur_pfade_aus_dem_schema_auf(app: Any, clean_database: Database) -> None:
    mensch = await _mensch(app, clean_database, "thomas", Role.OWNER)
    async with _agent(app, await _token(mensch, "write")) as agent:
        for pfad in ("/api/v1/gibt-es-nicht", "/api/v1/grows/../auth/users", "/health"):
            antwort = await _tool(agent, "api_read", {"path": pfad})
            assert antwort["isError"] is True, pfad
        direkt = await _tool(agent, "api_read", {"path": "/api/v1/auth/users"})
        assert direkt["isError"] is True


async def test_mcp_schreiben_verlangt_grund_und_landet_im_audit_log(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    async with _agent(app, await _token(owner, "write", "Claude Laptop")) as agent:
        ohne = await _tool(
            agent, "api_write", {"method": "POST", "path": "/api/v1/grows", "body": {"name": "A"}}
        )
        assert ohne["isError"] is True and "reason" in ohne["content"][0]["text"]

        mit = await _tool(
            agent,
            "api_write",
            {
                "method": "POST",
                "path": "/api/v1/grows",
                "body": {"name": "Agent-Grow", "notes": "passwort: geheim"},
                "reason": "Der Nutzer wollte einen neuen Grow.",
            },
        )
        assert mit["isError"] is False, mit
        assert '"status": 201' in mit["content"][0]["text"]

    async with clean_database.session_factory() as session:
        eintrag = await session.scalar(
            select(AuditEntry).where(AuditEntry.actor_type == ActorType.AGENT)
        )
    assert eintrag is not None
    assert eintrag.actor_id == "mcp:Claude Laptop"
    assert "neuen Grow" in eintrag.reason
    assert eintrag.value_after["body"]["name"] == "Agent-Grow"


async def test_mcp_schreiben_nimmt_den_body_auch_als_json_text(
    app: Any, clean_database: Database
) -> None:
    """Sprachclients reichen `body` als JSON-Text durch, nicht als Objekt."""
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    async with _agent(app, await _token(owner, "write", "Sprachbot")) as agent:
        antwort = await _tool(
            agent,
            "api_write",
            {
                "method": "POST",
                "path": "/api/v1/grows",
                "body": '{"name": "Per-Sprache"}',
                "reason": "Der Nutzer hat es per Sprache verlangt.",
            },
        )
    assert antwort["isError"] is False, antwort
    assert '"status": 201' in antwort["content"][0]["text"]


async def test_mcp_schreiben_hilft_nicht_an_den_sperren_vorbei(
    app: Any, clean_database: Database
) -> None:
    owner = await _mensch(app, clean_database, "chef", Role.OWNER)
    grow = (await owner.post("/api/v1/grows", json={"name": "G"})).json()["id"]
    async with _agent(app, await _token(owner, "write")) as agent:
        gesperrt = await _tool(
            agent,
            "api_write",
            {
                "method": "PUT",
                "path": f"/api/v1/safety/{grow}",
                "body": {},
                "reason": "Grenzen verschieben",
            },
        )
        assert gesperrt["isError"] is True
        level = await _tool(
            agent,
            "api_write",
            {
                "method": "PATCH",
                "path": f"/api/v1/grows/{grow}",
                "body": {"autonomy_level": 4},
                "reason": "mehr Autonomie",
            },
        )
        assert level["isError"] is True
        assert '"status": 403' in level["content"][0]["text"]
    grow_jetzt = (await owner.get(f"/api/v1/grows/{grow}")).json()
    assert grow_jetzt["autonomy_level"] == 0
