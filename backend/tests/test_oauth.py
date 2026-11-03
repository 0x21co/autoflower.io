"""OAuth 2.1 mit PKCE für MCP-Clients (ADR-0038, WP-563).

Geprüft wird der ganze Weg durch die Middleware einer App mit Anmeldepflicht: registrieren,
anmelden, freigeben, Code gegen Token tauschen, mit dem Token `/mcp` und die API aufrufen.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import create_app
from auth.models import Role
from auth.service import create_user
from core.config import Settings
from core.database import Database

GUT = "ein-langes-passwort"
NOW = datetime(2026, 11, 3, 12, tzinfo=UTC)
REDIRECT = "https://chatgpt.com/connector/oauth/abc"
VERIFIER = "v" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)


@pytest.fixture
async def app(settings: Settings, clean_database: Database) -> AsyncIterator[Any]:
    streng = settings.model_copy(update={"require_auth": True})
    application = create_app(streng, database=Database(streng, engine=clean_database.engine))
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def http(app: Any, clean_database: Database) -> AsyncIterator[AsyncClient]:
    async with clean_database.session_factory() as session:
        await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
        await session.commit()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://seed.test"
    ) as client:
        yield client


async def _register(http: AsyncClient, redirect: str = REDIRECT) -> str:
    antwort = await http.post(
        "/oauth/register", json={"client_name": "ChatGPT", "redirect_uris": [redirect]}
    )
    assert antwort.status_code == 201, antwort.text
    return str(antwort.json()["client_id"])


def _params(client_id: str, **extra: str) -> dict[str, str]:
    return {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT,
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "state": "zustand-1",
        "scope": "read",
    } | extra


def _request_id(page: str) -> str:
    found = re.search(r'name="request_id" value="([^"]+)"', page)
    assert found, page
    return found.group(1)


async def _code(http: AsyncClient, client_id: str, scope: str = "read") -> str:
    seite = await http.get("/oauth/authorize", params=_params(client_id))
    assert seite.status_code == 200
    rid = _request_id(seite.text)
    freigabe = await http.post(
        "/oauth/authorize",
        data={"request_id": rid, "action": "login", "name": "thomas", "password": GUT},
    )
    assert freigabe.status_code == 200 and "scope" in freigabe.text
    weiter = await http.post(
        "/oauth/authorize", data={"request_id": rid, "action": "allow", "scope": scope}
    )
    assert weiter.status_code == 302, weiter.text
    ziel = urlsplit(weiter.headers["location"])
    query = parse_qs(ziel.query)
    assert f"{ziel.scheme}://{ziel.netloc}{ziel.path}" == REDIRECT
    assert query["state"] == ["zustand-1"]
    return query["code"][0]


async def _exchange(http: AsyncClient, client_id: str, code: str, verifier: str = VERIFIER) -> Any:
    return await http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
        },
    )


async def test_die_metadaten_nennen_die_endpunkte_dieser_instanz(http: AsyncClient) -> None:
    geschuetzt = (await http.get("/.well-known/oauth-protected-resource")).json()
    assert geschuetzt["resource"] == "https://seed.test/mcp"
    assert geschuetzt["authorization_servers"] == ["https://seed.test"]
    server = (await http.get("/.well-known/oauth-authorization-server")).json()
    assert server["token_endpoint"] == "https://seed.test/oauth/token"
    assert server["code_challenge_methods_supported"] == ["S256"]
    # Das Suffix-Muster aus RFC 9728 (Ressourcenpfad hinten angehängt).
    assert (await http.get("/.well-known/oauth-protected-resource/mcp")).status_code == 200


async def test_mcp_ohne_token_verweist_auf_die_metadaten(http: AsyncClient) -> None:
    antwort = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert antwort.status_code == 401
    kopf = antwort.headers["www-authenticate"]
    assert 'resource_metadata="https://seed.test/.well-known/oauth-protected-resource"' in kopf


async def test_voller_ablauf_vom_code_bis_zum_mcp_aufruf(http: AsyncClient, app: Any) -> None:
    client_id = await _register(http)
    antwort = await _exchange(http, client_id, await _code(http, client_id))
    assert antwort.status_code == 200, antwort.text
    daten = antwort.json()
    assert daten["token_type"] == "Bearer" and daten["scope"] == "read"
    assert daten["access_token"].startswith("afl_") and daten["refresh_token"].startswith("afr_")
    assert antwort.headers["cache-control"] == "no-store"

    # Ein frischer Client ohne Cookie: nur der Bearer-Token zählt.
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://seed.test",
        headers={"Authorization": f"Bearer {daten['access_token']}"},
    ) as agent:
        ping = await agent.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert ping.json()["result"] == {}
        assert (await agent.get("/api/v1/auth/me")).json()["name"] == "thomas"
        # Der Umfang gilt: `read` schreibt nicht.
        assert (await agent.post("/api/v1/grows", json={"name": "x"})).status_code == 403


async def test_schreibumfang_und_sperren_gelten_auch_fuer_oauth_tokens(
    http: AsyncClient, app: Any
) -> None:
    client_id = await _register(http)
    daten = (await _exchange(http, client_id, await _code(http, client_id, "write"))).json()
    assert daten["scope"] == "write"
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://seed.test",
        headers={"Authorization": f"Bearer {daten['access_token']}"},
    ) as agent:
        assert (await agent.post("/api/v1/grows", json={"name": "x"})).status_code == 201
        assert (await agent.get("/api/v1/auth/users")).status_code == 403


async def test_ein_code_gilt_nur_einmal(http: AsyncClient) -> None:
    client_id = await _register(http)
    code = await _code(http, client_id)
    assert (await _exchange(http, client_id, code)).status_code == 200
    zweiter = await _exchange(http, client_id, code)
    assert zweiter.status_code == 400 and zweiter.json()["error"] == "invalid_grant"


async def test_ein_falscher_pkce_beleg_wird_abgewiesen(http: AsyncClient) -> None:
    client_id = await _register(http)
    antwort = await _exchange(http, client_id, await _code(http, client_id), verifier="x" * 64)
    assert antwort.status_code == 400 and antwort.json()["error"] == "invalid_grant"


async def test_eine_fremde_redirect_uri_leitet_nie_um(http: AsyncClient) -> None:
    client_id = await _register(http)
    antwort = await http.get(
        "/oauth/authorize", params=_params(client_id, redirect_uri="https://boese.example/cb")
    )
    assert antwort.status_code == 400
    assert "location" not in antwort.headers
    unbekannt = await http.get("/oauth/authorize", params=_params("afc_gibtsnicht"))
    assert unbekannt.status_code == 400


async def test_ohne_pkce_wird_zurueckgemeldet_statt_freigegeben(http: AsyncClient) -> None:
    client_id = await _register(http)
    params = _params(client_id)
    del params["code_challenge"]
    antwort = await http.get("/oauth/authorize", params=params)
    assert antwort.status_code == 302
    assert "error=invalid_request" in antwort.headers["location"]


async def test_registrierung_verlangt_https_oder_loopback(http: AsyncClient) -> None:
    schlecht = await http.post(
        "/oauth/register", json={"redirect_uris": ["http://boese.example/cb"]}
    )
    assert schlecht.status_code == 400
    lokal = await http.post(
        "/oauth/register", json={"redirect_uris": ["http://localhost:17749/oauth/callback"]}
    )
    assert lokal.status_code == 201


async def test_falsches_passwort_und_ablehnen(http: AsyncClient) -> None:
    client_id = await _register(http)
    rid = _request_id((await http.get("/oauth/authorize", params=_params(client_id))).text)
    falsch = await http.post(
        "/oauth/authorize",
        data={"request_id": rid, "action": "login", "name": "thomas", "password": "falsch-falsch"},
    )
    assert falsch.status_code == 200 and 'name="password"' in falsch.text
    ok = await http.post(
        "/oauth/authorize",
        data={"request_id": rid, "action": "login", "name": "thomas", "password": GUT},
    )
    assert ok.status_code == 200
    nein = await http.post("/oauth/authorize", data={"request_id": rid, "action": "deny"})
    assert nein.status_code == 302 and "error=access_denied" in nein.headers["location"]
    # Die Anfrage ist verbraucht.
    nochmal = await http.post("/oauth/authorize", data={"request_id": rid, "action": "allow"})
    assert nochmal.status_code == 400


async def test_die_freigabe_ohne_anmeldung_verlangt_die_anmeldung(http: AsyncClient) -> None:
    client_id = await _register(http)
    rid = _request_id((await http.get("/oauth/authorize", params=_params(client_id))).text)
    antwort = await http.post("/oauth/authorize", data={"request_id": rid, "action": "allow"})
    assert antwort.status_code == 200 and 'name="password"' in antwort.text  # Maske, kein Code


async def test_refresh_erneuert_beide_tokens_und_der_alte_gilt_nicht_mehr(
    http: AsyncClient, app: Any
) -> None:
    client_id = await _register(http)
    erst = (await _exchange(http, client_id, await _code(http, client_id))).json()
    neu = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": erst["refresh_token"],
        },
    )
    assert neu.status_code == 200, neu.text
    zweit = neu.json()
    assert zweit["access_token"] != erst["access_token"]
    assert zweit["refresh_token"] != erst["refresh_token"]
    alt = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": erst["refresh_token"],
        },
    )
    assert alt.status_code == 400
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://seed.test",
        headers={"Authorization": f"Bearer {erst['access_token']}"},
    ) as vorher:
        assert (await vorher.get("/api/v1/auth/me")).status_code == 401


async def test_ein_widerrufener_oauth_token_kann_nicht_erneuert_werden(
    http: AsyncClient, clean_database: Database
) -> None:
    from sqlalchemy import update

    from auth.models import ApiToken

    client_id = await _register(http)
    daten = (await _exchange(http, client_id, await _code(http, client_id))).json()
    async with clean_database.session_factory() as session:
        await session.execute(update(ApiToken).values(revoked_at=NOW))
        await session.commit()
    antwort = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": daten["refresh_token"],
        },
    )
    assert antwort.status_code == 400


async def test_eine_neue_freigabe_ersetzt_die_alte(http: AsyncClient, app: Any) -> None:
    client_id = await _register(http)
    eins = (await _exchange(http, client_id, await _code(http, client_id))).json()
    zwei = (await _exchange(http, client_id, await _code(http, client_id))).json()
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://seed.test",
        headers={"Authorization": f"Bearer {eins['access_token']}"},
    ) as alt:
        assert (await alt.get("/api/v1/auth/me")).status_code == 401
    assert zwei["access_token"] != eins["access_token"]
