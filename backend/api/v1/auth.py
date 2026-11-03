"""Anmelde-Endpunkte (Spec §57, §58, ADR-0013, WP-031a).

**Das Sitzungstoken geht als HttpOnly-Cookie hinaus und nie in einer Antwort.** Ein Token im
Antwortkörper landet in Logs, in der Browser-Konsole und in `curl`-Verläufen; als Cookie mit
`HttpOnly` kommt kein Skript daran.

`GET /auth/status` ist ohne Anmeldung erreichbar und verrät genau zwei Dinge: ob eine Anmeldung
verlangt ist und ob es überhaupt schon einen Benutzer gibt. Beides braucht die Oberfläche, um
zu entscheiden, was sie zeigt — und beides sagt einem Angreifer nichts, was er nicht durch
einen Anmeldeversuch erfahren würde.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi import status as http_status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from auth.models import Role, TokenScope, User, may
from auth.service import (
    COOKIE_NAME,
    SESSION_LIFETIME,
    change_password,
    count_users,
    create_api_token,
    create_user,
    first_user_pending,
    list_api_tokens,
    login,
    logout,
    logout_everywhere,
    revoke_api_token,
    set_enabled,
    set_role,
)
from core.errors import ForbiddenError, ValidationError

router = APIRouter(prefix="/auth", tags=["auth"])


def current_user(request: Request) -> User:
    """Der angemeldete Benutzer — oder 401.

    Kommt aus `request.state`, das die Middleware gesetzt hat. **Auch wenn keine Anmeldung
    verlangt ist**, gibt es hier keinen Ersatzbenutzer: „wer bin ich" ohne Anmeldung ist keine
    Frage mit einer Antwort, und ein erfundener Benutzer würde im Audit Log stehen.
    """
    user = getattr(request.state, "user", None)
    if not isinstance(user, User):
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail="Nicht angemeldet.",
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]


class StatusOut(BaseModel):
    """Was die Oberfläche vor der Anmeldung wissen muss."""

    auth_required: bool
    users_exist: bool
    logged_in_as: str | None
    role: Role | None
    must_change_password: bool
    """Ob dieser Zugang erst ein eigenes Passwort braucht (WP-124). Solange `true`, weist die
    API alles ausser dem Wechsel selbst ab — die Oberfläche zeigt deshalb nichts anderes an,
    statt in lauter 403 zu laufen."""

    cookie_secure: bool
    """Ob das Cookie nur über HTTPS gesendet wird. `false` heisst: die Anmeldung geht auch über
    `http://` — im Heimnetz üblich (§1), im Internet ein Fehler."""


@router.get("/status", response_model=StatusOut, summary="Anmeldezustand")
async def auth_status(request: Request, session: SessionDep, context: ContextDep) -> StatusOut:
    """Sagt, ob eine Anmeldung verlangt ist und ob es Benutzer gibt.

    Ohne Anmeldung erreichbar — sonst könnte die Oberfläche nicht entscheiden, ob sie eine
    Anmeldemaske zeigt. Der gefährlichste Fall ist nicht eine offene Anlage, sondern eine, die
    man für geschlossen hält: darum steht `auth_required` hier und in `/health`.
    """
    user = getattr(request.state, "user", None)
    return StatusOut(
        auth_required=context.settings.require_auth,
        users_exist=await count_users(session) > 0,
        logged_in_as=user.name if user is not None else None,
        role=user.role if user is not None else None,
        must_change_password=bool(user is not None and user.must_change_password),
        cookie_secure=context.settings.session_cookie_secure,
    )


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)
    """Obergrenze, damit ein Megabyte-Passwort nicht 600 000 Runden PBKDF2 darauf auslöst —
    das wäre ein Weg, die Anlage mit einem einzigen Aufruf zu beschäftigen."""


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    role: Role
    enabled: bool
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime


@router.post("/login", response_model=UserOut, summary="Anmelden")
async def login_now(
    payload: Credentials, response: Response, session: SessionDep, context: ContextDep
) -> User:
    """Prüft Name und Passwort und setzt das Sitzungscookie.

    **Dieselbe Meldung für falschen Namen und falsches Passwort** („Name oder Passwort
    falsch"): wer Namen durchprobieren kann, weiss danach, welche Konten es gibt.

    **Fehlversuche werden gezählt und die Antwort wächst mit ihnen** (Review P1-7). Nicht
    als Sperre — der Zugang bleibt offen, er wird nur langsam. Eine Sperre bräuchte einen
    Weg zurück, und den gibt es an einer Anlage im Heimnetz nicht (ADR-0013). Die
    Begründung der Zahlen steht bei `auth.service.LoginThrottle`.
    """
    await context.login_throttle.wait(payload.name)
    try:
        result = await login(
            session,
            name=payload.name,
            password=payload.password,
            now=context.clock.now(),
        )
    except ValidationError:
        context.login_throttle.record_failure(payload.name)
        raise
    context.login_throttle.record_success(payload.name)
    await session.commit()
    response.set_cookie(
        COOKIE_NAME,
        result.token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=context.settings.session_cookie_secure,
    )
    return result.user


@router.post("/logout", summary="Abmelden")
async def logout_now(request: Request, response: Response, session: SessionDep) -> dict[str, bool]:
    """Zieht diese Sitzung zurück — **sofort wirksam** (ADR-0013).

    Das Cookie wird auch dann gelöscht, wenn keine Sitzung gefunden wurde: ein Cookie, das auf
    eine abgelaufene Sitzung zeigt, führt sonst bei jedem Aufruf zu einer erfolglosen Suche.
    """
    token = request.cookies.get(COOKIE_NAME) or ""
    ended = await logout(session, token=token)
    await session.commit()
    response.delete_cookie(COOKIE_NAME)
    return {"ended": ended}


@router.post("/logout-everywhere", summary="Überall abmelden")
async def logout_all(user: CurrentUser, response: Response, session: SessionDep) -> dict[str, int]:
    """Zieht **alle** Sitzungen dieses Benutzers zurück.

    Für den Fall, dass ein Gerät verlorengegangen ist. Dass es das gibt, ist der halbe Grund
    dafür, dass Sitzungen in der Datenbank stehen und kein JWT sind.
    """
    count = await logout_everywhere(session, user_id=user.id)
    await session.commit()
    response.delete_cookie(COOKIE_NAME)
    return {"ended": count}


@router.get("/me", response_model=UserOut, summary="Wer bin ich")
async def me(user: CurrentUser) -> User:
    return user


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current: str = Field(min_length=1, max_length=1024)
    new: str = Field(min_length=1, max_length=1024)


@router.post("/password", summary="Passwort wechseln")
async def set_password(
    payload: PasswordChange, user: CurrentUser, response: Response, session: SessionDep
) -> dict[str, int]:
    """Wechselt das Passwort und beendet **alle** Sitzungen — auch die eigene.

    Das ist unbequem und richtig: wer sein Passwort wechselt, tut es oft, weil er jemand
    anderen aussperren will. Das aktuelle Passwort wird verlangt, obwohl der Benutzer
    angemeldet ist — ein offener Browser an einem geteilten Rechner ist der häufigste Weg zu
    einem gekaperten Konto.
    """
    # **Der Benutzer muss in diese Sitzung geholt werden, bevor er geändert wird** (WP-124).
    # `authenticate` (api/auth_guard.py) lädt ihn in einer eigenen Sitzung und schliesst sie
    # sofort wieder — was hier ankommt, ist ein abgelöstes Objekt. Eine Zuweisung darauf
    # landet in keiner Sitzung, `flush` findet nichts zu schreiben, und `commit` schreibt
    # nichts. Der Endpunkt antwortete trotzdem 200 und beendete alle Sitzungen: es sah aus
    # wie ein Wechsel, das alte Passwort galt weiter, und niemand konnte das bemerken —
    # denn wer sich danach anmeldet, benutzt ja das Passwort, das er kennt.
    #
    # Aufgefallen erst, als WP-124 den Wechsel erzwang: da hing plötzlich der Zugang zur
    # Anlage daran, dass er wirklich stattfindet.
    gebunden = await session.get(User, user.id)
    if gebunden is None:  # pragma: no cover — die Sitzung ist gerade erst geprüft worden
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED, detail="Nicht angemeldet."
        )
    ended = await change_password(session, user=gebunden, current=payload.current, new=payload.new)
    await session.commit()
    response.delete_cookie(COOKIE_NAME)
    return {"sessions_ended": ended}


# ── Benutzerverwaltung (nur owner) ────────────────────────────────────────────


class NewUser(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)
    role: Role = Role.VIEWER
    """Vorgabe `viewer` — die Rolle mit den wenigsten Rechten.

    Wer mehr braucht, bekommt es ausdrücklich. Eine Vorgabe von `operator` würde bedeuten,
    dass ein vergessenes Feld jemandem erlaubt, Geräte zu schalten.
    """


@router.get("/users", response_model=list[UserOut], summary="Benutzer auflisten")
async def list_users(user: CurrentUser, session: SessionDep) -> list[User]:
    """Alle Benutzer. Nur für einen Owner — die Middleware prüft den Pfad, und hier steht es
    noch einmal, damit es auch ohne Anmeldepflicht gilt."""
    _require_owner(user)
    return list((await session.scalars(select(User).order_by(User.name))).all())


@router.post(
    "/users",
    response_model=UserOut,
    status_code=http_status.HTTP_201_CREATED,
    summary="Benutzer anlegen",
)
async def add_user(
    payload: NewUser, request: Request, session: SessionDep, context: ContextDep
) -> User:
    """Legt einen Benutzer an.

    **Der erste Benutzer darf ohne Anmeldung angelegt werden — und wird `owner`.** Eine frisch
    aufgesetzte Anlage hat niemanden, der ihn anlegen könnte; die Alternative wäre ein
    Standardpasswort im Repository (§58 verbietet das ausdrücklich) oder ein Eingriff in die
    Datenbank. Sobald ein Benutzer existiert, gilt die Regel: nur ein Owner legt Benutzer an.
    """
    if await first_user_pending(session):
        created = await create_user(
            session,
            name=payload.name,
            password=payload.password,
            role=Role.OWNER,
            now=context.clock.now(),
        )
        await session.commit()
        return created

    _require_owner(current_user(request))
    created = await create_user(
        session,
        name=payload.name,
        password=payload.password,
        role=payload.role,
        now=context.clock.now(),
    )
    await session.commit()
    return created


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    enabled: bool | None = None


@router.patch("/users/{user_id}", response_model=UserOut, summary="Benutzer ändern")
async def update_user(
    user_id: str, payload: UserUpdate, user: CurrentUser, session: SessionDep
) -> User:
    """Ändert Rolle oder Zustand.

    **Der letzte Owner bleibt einer**, und der eigene Zugang lässt sich nicht abschalten: es
    gibt an einer Anlage im Heimnetz keinen „Passwort vergessen"-Weg, und ein Eingriff in die
    Datenbank ist keine Antwort für jemanden, der Tomaten zieht.
    """
    _require_owner(user)
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Benutzer unbekannt")
    if payload.role is not None:
        await set_role(session, user=target, role=payload.role, actor=user)
    if payload.enabled is not None:
        await set_enabled(session, user=target, enabled=payload.enabled, actor=user)
    await session.commit()
    return target


def _require_owner(user: User) -> None:
    """Verlangt `owner` — und antwortet mit **403**, nicht mit 422.

    Vorher war es ein `ValidationError`, also „Eingabe ungültig". Eine abgelehnte
    Berechtigung als Eingabefehler zu melden, ist für einen Client von einem Tippfehler
    nicht zu unterscheiden (Review P2-7).
    """
    if not may(user.role, Role.OWNER):
        raise ForbiddenError("Benutzer verwalten darf nur ein Owner.")


# ── API-Tokens für Agenten (ADR-0037) ─────────────────────────────────────────


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    token_prefix: str
    scope: TokenScope
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class TokenCreated(TokenOut):
    token: str
    """Der Token im Klartext. **Er steht nur in dieser Antwort** — gespeichert wird sein Hash."""


class TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    scope: TokenScope = TokenScope.READ
    expires_in_days: int = Field(default=90, ge=1, le=365)


@router.get("/tokens", response_model=list[TokenOut], summary="Eigene API-Tokens")
async def tokens(user: CurrentUser, session: SessionDep) -> list[TokenOut]:
    return [TokenOut.model_validate(row) for row in await list_api_tokens(session, user=user)]


@router.post(
    "/tokens",
    response_model=TokenCreated,
    status_code=http_status.HTTP_201_CREATED,
    summary="API-Token anlegen",
)
async def new_token(
    payload: TokenIn, user: CurrentUser, session: SessionDep, context: ContextDep
) -> TokenCreated:
    """Legt einen Token für den Angemeldeten an. Es gibt **keine** Tokens für andere Benutzer."""
    created = await create_api_token(
        session,
        user=user,
        name=payload.name,
        scope=payload.scope,
        now=context.clock.now(),
        expires_in=timedelta(days=payload.expires_in_days),
    )
    await session.commit()
    return TokenCreated(**TokenOut.model_validate(created.token).model_dump(), token=created.plain)


@router.delete(
    "/tokens/{token_id}",
    status_code=http_status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="API-Token widerrufen",
)
async def delete_token(
    token_id: str, user: CurrentUser, session: SessionDep, context: ContextDep
) -> None:
    if not await revoke_api_token(session, user=user, token_id=token_id, now=context.clock.now()):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Unbekannter Token.")
    await session.commit()
