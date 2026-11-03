"""OAuth 2.1 mit PKCE für MCP-Clients wie ChatGPT und den Connector-Dialog (ADR-0038).

**Die Instanz ist ihr eigener Autorisierungsserver** — ein Server je Instanz, wie bei MCP
(ADR-0037). Es gibt keine zweite Benutzerverwaltung: die Anmeldung ist die der Oberfläche
(`auth.service.login`, dieselbe Drosselung), und das Ergebnis ist ein gewöhnlicher API-Token
(`afl_…`), der danach durch denselben Bearer-Pfad läuft wie jeder andere — gleiche
Rollenprüfung, gleiche Sperren für Agenten, derselbe Widerruf.

Umfang: Metadaten (RFC 8414, RFC 9728), dynamische Registrierung (RFC 7591), Code-Fluss mit
**PKCE S256 als Pflicht**, öffentliche Clients (kein Geheimnis), Refresh-Token mit Erneuerung
bei jeder Nutzung. Alle Werte, die ein Angreifer erraten könnte (Anfrage-Id, Code, Token,
Refresh-Token), sind 256 Bit Zufall und stehen nur als Hash in der Datenbank.
"""

# ruff: noqa: E501 — die HTML- und Textvorlagen unten bestehen aus langen Zeilen

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import secrets
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import ContextDep, SessionDep
from auth.models import ApiToken, OAuthClient, OAuthFlow, TokenScope, User
from auth.service import API_TOKEN_PREFIX, COOKIE_NAME, SESSION_LIFETIME, login, resolve
from core.errors import ValidationError
from core.logging import get_logger
from core.secrets import lookup_hash, new_token

log = get_logger(__name__)

router = APIRouter(include_in_schema=False)

ACCESS_LIFETIME = timedelta(hours=1)
REFRESH_LIFETIME = timedelta(days=30)
FLOW_LIFETIME = timedelta(minutes=10)
MAX_CLIENTS = 500
LOOPBACK = {"localhost", "127.0.0.1", "[::1]"}
CORS = {"Access-Control-Allow-Origin": "*"}
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}

PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}


def public_base(request: Request) -> str:
    """Die öffentliche Adresse dieser Instanz, wie der Client sie sieht (hinter nginx)."""
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    if proto not in ("http", "https"):
        proto = "https"
    host = (
        request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    )
    return f"{proto}://{host.split(',')[0].strip()}"


def metadata_url(request: Request) -> str:
    return f"{public_base(request)}/.well-known/oauth-protected-resource"


# ── Metadaten ─────────────────────────────────────────────────────────────────


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource(request: Request) -> JSONResponse:
    base = public_base(request)
    return JSONResponse(
        {
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["read", "write"],
        },
        headers=CORS,
    )


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/mcp")
async def authorization_server(request: Request) -> JSONResponse:
    base = public_base(request)
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": ["read", "write"],
        },
        headers=CORS,
    )


# ── Registrierung (RFC 7591) ──────────────────────────────────────────────────


def _valid_redirect(uri: Any) -> bool:
    if not isinstance(uri, str) or len(uri) > 500:
        return False
    parts = urlsplit(uri)
    if parts.fragment or not parts.hostname:
        return False
    host = parts.hostname if not parts.hostname.startswith("[") else f"[{parts.hostname}]"
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and host in LOOPBACK


def _oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=status,
        headers={**CORS, **NO_STORE},
    )


@router.options("/oauth/register")
@router.options("/oauth/token")
async def preflight() -> Response:
    return Response(
        status_code=204,
        headers={
            **CORS,
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization",
        },
    )


@router.post("/oauth/register")
async def register(request: Request, session: SessionDep, context: ContextDep) -> JSONResponse:
    try:
        body = await request.json()
    except ValueError:
        return _oauth_error("invalid_client_metadata", "Body must be JSON.")
    uris = body.get("redirect_uris") if isinstance(body, dict) else None
    if not isinstance(uris, list) or not 1 <= len(uris) <= 5 or not all(map(_valid_redirect, uris)):
        return _oauth_error(
            "invalid_redirect_uri",
            "redirect_uris: 1 to 5 entries, https or http on localhost, no fragment.",
        )
    count = await session.scalar(select(func.count()).select_from(OAuthClient))
    if (count or 0) >= MAX_CLIENTS:
        return _oauth_error("invalid_client_metadata", "Too many registered clients.", 429)
    name = str(body.get("client_name") or "MCP client").strip()[:120] or "MCP client"
    client_id = "afc_" + secrets.token_urlsafe(16)
    session.add(OAuthClient(client_id=client_id, client_name=name, redirect_uris=list(uris)))
    await session.commit()
    return JSONResponse(
        {
            "client_id": client_id,
            "client_name": name,
            "redirect_uris": uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "client_id_issued_at": int(context.clock.now().timestamp()),
        },
        status_code=201,
        headers={**CORS, **NO_STORE},
    )


# ── Anmeldung und Freigabe (HTML) ─────────────────────────────────────────────

TEXT = {
    "de": {
        "login": "Anmelden",
        "login_intro": "{client} möchte auf AutoFlower zugreifen. Melde dich mit deinem AutoFlower-Zugang an.",
        "name": "Name",
        "password": "Passwort",
        "consent": "Zugriff erlauben?",
        "consent_intro": "{client} möchte als <strong>{user}</strong> auf diese AutoFlower-Anlage zugreifen.",
        "read": "Nur lesen (empfohlen)",
        "write": "Lesen und schreiben",
        "limits": "Sicherheitsgrenzen, Autonomie-Level, Benutzer, Wiederherstellung und Firmware "
        "kann ein Agent nie ändern. Jede Änderung steht im Protokoll.",
        "allow": "Erlauben",
        "deny": "Ablehnen",
        "bad": "Anmeldename oder Passwort falsch.",
        "must_change": "Bitte vergib zuerst in der Oberfläche ein eigenes Passwort.",
        "expired": "Diese Anfrage ist abgelaufen oder wurde schon benutzt. Bitte im Client neu starten.",
        "invalid": "Ungültige Anfrage.",
    },
    "en": {
        "login": "Sign in",
        "login_intro": "{client} wants to access AutoFlower. Sign in with your AutoFlower account.",
        "name": "Name",
        "password": "Password",
        "consent": "Allow access?",
        "consent_intro": "{client} wants to access this AutoFlower installation as <strong>{user}</strong>.",
        "read": "Read only (recommended)",
        "write": "Read and write",
        "limits": "An agent can never change safety limits, autonomy levels, users, restore or "
        "firmware. Every change is logged.",
        "allow": "Allow",
        "deny": "Deny",
        "bad": "Name or password is wrong.",
        "must_change": "Please set your own password in the web interface first.",
        "expired": "This request has expired or was already used. Please start again in the client.",
        "invalid": "Invalid request.",
    },
}


def _lang(request: Request) -> str:
    return "de" if request.headers.get("accept-language", "").lower().startswith("de") else "en"


def _page(request: Request, title: str, body: str, status: int = 200) -> HTMLResponse:
    lang = _lang(request)
    document = f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · AutoFlower</title>
<style>
:root {{ color-scheme: light dark; --bg:#f6f7f4; --card:#fff; --fg:#1b2a1f; --muted:#5b6b5f; --accent:#2f7d4a; --line:#d8ddd6; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#101612; --card:#18211b; --fg:#e8efe9; --muted:#9fb0a3; --accent:#5cc184; --line:#2b372e; }} }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:16px/1.5 system-ui,sans-serif; }}
main {{ max-width:440px; margin:8vh auto; padding:0 16px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:24px; }}
h1 {{ font-size:1.25rem; margin:0 0 12px; }} p {{ color:var(--muted); }}
label {{ display:block; margin:12px 0 4px; font-size:.9rem; }}
input[type=text],input[type=password] {{ width:100%; box-sizing:border-box; padding:10px; border:1px solid var(--line); border-radius:8px; background:transparent; color:inherit; font:inherit; }}
.opt {{ display:flex; gap:8px; align-items:center; margin:8px 0; color:var(--fg); }}
button {{ margin-top:16px; padding:10px 18px; border-radius:8px; border:1px solid var(--line); background:transparent; color:inherit; font:inherit; cursor:pointer; }}
button.primary {{ background:var(--accent); border-color:var(--accent); color:#fff; }}
.err {{ color:#c0392b; }} .actions {{ display:flex; gap:10px; }}
</style></head><body><main><div class="card">{body}</div></main></body></html>"""
    return HTMLResponse(document, status_code=status, headers=PAGE_HEADERS)


def _login_form(
    request: Request, request_id: str, client: str, error: str | None = None
) -> HTMLResponse:
    t = TEXT[_lang(request)]
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    body = f"""<h1>{t['login']}</h1><p>{t['login_intro'].format(client=html.escape(client))}</p>{err}
<form method="post" action="/oauth/authorize">
<input type="hidden" name="request_id" value="{html.escape(request_id)}"><input type="hidden" name="action" value="login">
<label for="n">{t['name']}</label><input id="n" type="text" name="name" autocomplete="username" required autofocus>
<label for="p">{t['password']}</label><input id="p" type="password" name="password" autocomplete="current-password" required>
<button class="primary" type="submit">{t['login']}</button></form>"""
    return _page(request, t["login"], body)


def _consent_form(
    request: Request, request_id: str, client: str, user: str, scope: str
) -> HTMLResponse:
    t = TEXT[_lang(request)]
    read_on, write_on = ("checked", "") if scope != "write" else ("", "checked")
    body = f"""<h1>{t['consent']}</h1><p>{t['consent_intro'].format(client=html.escape(client), user=html.escape(user))}</p>
<form method="post" action="/oauth/authorize">
<input type="hidden" name="request_id" value="{html.escape(request_id)}">
<label class="opt"><input type="radio" name="scope" value="read" {read_on}> {t['read']}</label>
<label class="opt"><input type="radio" name="scope" value="write" {write_on}> {t['write']}</label>
<p>{t['limits']}</p>
<div class="actions"><button class="primary" name="action" value="allow" type="submit">{t['allow']}</button>
<button name="action" value="deny" type="submit">{t['deny']}</button></div></form>"""
    return _page(request, t["consent"], body)


def _error_page(request: Request, key: str) -> HTMLResponse:
    t = TEXT[_lang(request)]
    return _page(
        request, "AutoFlower", f'<h1>AutoFlower</h1><p class="err">{t[key]}</p>', status=400
    )


def _redirect(uri: str, params: dict[str, str | None]) -> RedirectResponse:
    parts = urlsplit(uri)
    query = parse_qsl(parts.query) + [(k, v) for k, v in params.items() if v is not None]
    target = urlunsplit(parts._replace(query=urlencode(query)))
    return RedirectResponse(target, status_code=302, headers=PAGE_HEADERS)


async def _session_user(request: Request, session: AsyncSession, context: Any) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    user = await resolve(
        session, token=token, now=context.clock.now(), idle_after=context.settings.session_idle
    )
    await session.commit()
    return user


async def _open_flow(session: AsyncSession, request_id: str, now: datetime) -> OAuthFlow | None:
    flow = await session.scalar(
        select(OAuthFlow).where(OAuthFlow.token_hash == lookup_hash(request_id))
    )
    if flow is None or flow.kind != "request" or flow.used_at is not None or flow.expires_at <= now:
        return None
    return flow


@router.get("/oauth/authorize")
async def authorize(request: Request, session: SessionDep, context: ContextDep) -> Response:
    q = request.query_params
    now = context.clock.now()
    client = await session.scalar(
        select(OAuthClient).where(OAuthClient.client_id == q.get("client_id", ""))
    )
    redirect_uri = q.get("redirect_uri", "")
    # **Bei einem unbekannten Client oder einer falschen Redirect-URI wird nie umgeleitet**
    # (RFC 6749 §4.1.2.1): sonst wäre diese Seite ein offener Redirect.
    if client is None or redirect_uri not in client.redirect_uris:
        return _error_page(request, "invalid")
    challenge = q.get("code_challenge", "")
    if (
        q.get("response_type") != "code"
        or q.get("code_challenge_method") != "S256"
        or not 43 <= len(challenge) <= 128
    ):
        return _redirect(
            redirect_uri,
            {
                "error": "invalid_request",
                "error_description": "PKCE S256 required",
                "state": q.get("state"),
            },
        )
    scope = "write" if "write" in q.get("scope", "").split() else "read"
    request_id = secrets.token_urlsafe(32)
    session.add(
        OAuthFlow(
            token_hash=lookup_hash(request_id),
            kind="request",
            client_id=client.client_id,
            redirect_uri=redirect_uri,
            code_challenge=challenge,
            scope=scope,
            state=q.get("state"),
            expires_at=now + FLOW_LIFETIME,
            created_at=now,
        )
    )
    await session.commit()
    user = await _session_user(request, session, context)
    if user is None or user.must_change_password:
        return _login_form(request, request_id, client.client_name)
    return _consent_form(request, request_id, client.client_name, user.name, scope)


@router.post("/oauth/authorize")
async def authorize_submit(request: Request, session: SessionDep, context: ContextDep) -> Response:
    form = await request.form()
    now = context.clock.now()
    request_id = str(form.get("request_id", ""))
    action = str(form.get("action", ""))
    flow = await _open_flow(session, request_id, now)
    if flow is None:
        return _error_page(request, "expired")
    client = await session.scalar(
        select(OAuthClient).where(OAuthClient.client_id == flow.client_id)
    )
    if client is None:
        return _error_page(request, "invalid")

    if action == "login":
        name = str(form.get("name", ""))
        await context.login_throttle.wait(name)
        try:
            result = await login(
                session, name=name, password=str(form.get("password", "")), now=now
            )
        except ValidationError:
            context.login_throttle.record_failure(name)
            return _login_form(request, request_id, client.client_name, TEXT[_lang(request)]["bad"])
        context.login_throttle.record_success(name)
        await session.commit()
        if result.user.must_change_password:
            return _error_page(request, "must_change")
        page = _consent_form(request, request_id, client.client_name, result.user.name, flow.scope)
        page.set_cookie(
            COOKIE_NAME,
            result.token,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            httponly=True,
            samesite="lax",
            secure=context.settings.session_cookie_secure,
        )
        return page

    user = await _session_user(request, session, context)
    if user is None or user.must_change_password:
        return _login_form(request, request_id, client.client_name)

    flow.used_at = now
    if action != "allow":
        await session.commit()
        return _redirect(flow.redirect_uri, {"error": "access_denied", "state": flow.state})

    scope = "write" if form.get("scope") == "write" else "read"
    code = secrets.token_urlsafe(32)
    session.add(
        OAuthFlow(
            token_hash=lookup_hash(code),
            kind="code",
            client_id=flow.client_id,
            redirect_uri=flow.redirect_uri,
            code_challenge=flow.code_challenge,
            scope=scope,
            state=flow.state,
            user_id=user.id,
            expires_at=now + FLOW_LIFETIME,
            created_at=now,
        )
    )
    await session.commit()
    log.info(
        "OAuth-Freigabe",
        extra={"benutzer": user.name, "client": client.client_name, "umfang": scope},
    )
    return _redirect(flow.redirect_uri, {"code": code, "state": flow.state})


# ── Token-Endpunkt ────────────────────────────────────────────────────────────


def _pkce_ok(verifier: str, challenge: str) -> bool:
    if not 43 <= len(verifier) <= 128:
        return False
    digest = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return hmac.compare_digest(digest, challenge)


def _token_response(access: str, refresh: str, scope: str) -> JSONResponse:
    return JSONResponse(
        {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_LIFETIME.total_seconds()),
            "refresh_token": refresh,
            "scope": scope,
        },
        headers={**CORS, **NO_STORE},
    )


def _fresh(row: ApiToken, now: datetime) -> tuple[str, str]:
    """Setzt neuen Zugriffs- und Refresh-Token an dieser Zeile und liefert die Klartexte."""
    access = API_TOKEN_PREFIX + new_token()
    refresh = "afr_" + new_token()
    row.token_hash = lookup_hash(access)
    row.token_prefix = access[: len(API_TOKEN_PREFIX) + 4]
    row.expires_at = now + ACCESS_LIFETIME
    row.refresh_hash = lookup_hash(refresh)
    row.refresh_expires_at = now + REFRESH_LIFETIME
    return access, refresh


@router.post("/oauth/token")
async def token(request: Request, session: SessionDep, context: ContextDep) -> JSONResponse:
    form = await request.form()
    now = context.clock.now()
    grant = str(form.get("grant_type", ""))
    client_id = str(form.get("client_id", ""))
    client = await session.scalar(select(OAuthClient).where(OAuthClient.client_id == client_id))
    if client is None:
        return _oauth_error("invalid_client", "Unknown client.", 401)

    if grant == "authorization_code":
        flow = await session.scalar(
            select(OAuthFlow).where(OAuthFlow.token_hash == lookup_hash(str(form.get("code", ""))))
        )
        if (
            flow is None
            or flow.kind != "code"
            or flow.used_at is not None
            or flow.expires_at <= now
            or flow.client_id != client_id
            or flow.redirect_uri != str(form.get("redirect_uri", ""))
            or not _pkce_ok(str(form.get("code_verifier", "")), flow.code_challenge)
        ):
            return _oauth_error("invalid_grant", "Code invalid, expired or already used.")
        user = await session.get(User, flow.user_id) if flow.user_id else None
        if user is None or not user.enabled:
            return _oauth_error("invalid_grant", "User not available.")
        flow.used_at = now
        # Eine Freigabe je Benutzer und Client: die neue ersetzt die alte.
        for old in await session.scalars(
            select(ApiToken).where(
                ApiToken.user_id == user.id,
                ApiToken.client_id == client_id,
                ApiToken.revoked_at.is_(None),
            )
        ):
            old.revoked_at = now
        row = ApiToken(
            user_id=user.id,
            name=f"OAuth: {client.client_name}"[:80],
            token_hash="",
            token_prefix="",
            scope=TokenScope(flow.scope),
            client_id=client_id,
        )
        access, refresh = _fresh(row, now)
        session.add(row)
        await session.commit()
        return _token_response(access, refresh, flow.scope)

    if grant == "refresh_token":
        presented = str(form.get("refresh_token", ""))
        held = await session.scalar(
            select(ApiToken).where(
                ApiToken.refresh_hash == lookup_hash(presented), ApiToken.client_id == client_id
            )
        )
        if (
            held is None
            or held.revoked_at is not None
            or held.refresh_expires_at is None
            or held.refresh_expires_at <= now
        ):
            return _oauth_error("invalid_grant", "Refresh token invalid or expired.")
        owner = await session.get(User, held.user_id)
        if owner is None or not owner.enabled:
            return _oauth_error("invalid_grant", "User not available.")
        access, refresh = _fresh(held, now)
        await session.commit()
        return _token_response(access, refresh, held.scope.value)

    return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token.")
