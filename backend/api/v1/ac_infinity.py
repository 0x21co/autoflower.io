"""Das eine AC-Infinity-Konto der Anlage — Einrichtung und Geräteliste (WP-332).

**Nur die Zugangsdaten und „was gibt es zum Einrichten".** Diese Datei schaltet nichts
— die eigentliche Lüftersteuerung kommt mit dem Treiber (WP-333) über das Actuation
Gateway (ADR-0004). Hier geht es nur darum, ein Konto zu hinterlegen und zu prüfen, und
danach zu zeigen, welche Controller die Cloud dafür kennt — die Grundlage, um sie in
WP-334 als `Device` einzurichten.

**Geheimnisse gehen nicht wieder hinaus (§58), wie bei `NotificationChannel`
(`api/v1/notifications.py`).** Die Antwort nennt die E-Mail (kein Geheimnis) und ob ein
Konto eingerichtet ist, nie das Passwort.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from devices.ac_infinity_account import ACInfinityAccount
from drivers._ac_infinity_client import ACInfinityClient, ACInfinityDevice, ACInfinityError

router = APIRouter(prefix="/ac-infinity", tags=["ac-infinity"])


def _new_client() -> ACInfinityClient:
    """Eigene Funktion statt `ACInfinityClient()` direkt an den beiden Aufrufstellen —
    Tests ersetzen sie per `monkeypatch.setattr`, um einen `transport=httpx.MockTransport
    (...)` einzuschleusen, ohne die Cloud wirklich zu erreichen (Funktion statt Instanz,
    weil der Client hier nicht über eine Anfrage hinaus lebt)."""
    return ACInfinityClient()


async def _get_account(session: SessionDep) -> ACInfinityAccount | None:
    """Die eine Zeile, falls es sie gibt — siehe `devices/ac_infinity_account.py`."""
    row: ACInfinityAccount | None = await session.scalar(select(ACInfinityAccount).limit(1))
    return row


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    configured: bool
    email: str | None
    last_checked_at: datetime | None
    last_error: str | None
    healthy: bool
    """Ob die letzte Prüfung geklappt hat — dieselbe Bedeutung wie bei
    `ChannelOut.healthy`: `false` heisst „der letzte Versuch ging schief", nicht
    zwingend „kaputt seit jeher"."""


def _to_out(row: ACInfinityAccount | None) -> AccountOut:
    if row is None:
        return AccountOut(
            configured=False, email=None, last_checked_at=None, last_error=None, healthy=False
        )
    return AccountOut(
        configured=True,
        email=row.email,
        last_checked_at=row.last_checked_at,
        last_error=row.last_error,
        healthy=row.last_error is None,
    )


@router.get("/account", response_model=AccountOut, summary="AC-Infinity-Konto ansehen")
async def get_account(session: SessionDep) -> AccountOut:
    return _to_out(await _get_account(session))


class AccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=255)


@router.put("/account", response_model=AccountOut, summary="AC-Infinity-Konto einrichten")
async def put_account(payload: AccountIn, session: SessionDep, context: ContextDep) -> AccountOut:
    """Prüft die Zugangsdaten **vor** dem Speichern — ein Konto, das nie geprüft wurde,
    ist eine Vermutung, dieselbe Haltung wie bei `POST /notifications/channels/{id}/test`.
    Schlägt die Prüfung fehl, wird nichts gespeichert; ein bestehendes Konto bleibt
    unverändert stehen."""
    client = _new_client()
    try:
        token = await client.login(email=payload.email, password=payload.password)
    except ACInfinityError as fehler:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(fehler)
        ) from fehler

    now = context.clock.now()
    row = await _get_account(session)
    if row is None:
        row = ACInfinityAccount(email=payload.email, password=payload.password)
        session.add(row)
    else:
        row.email = payload.email
        row.password = payload.password
    row.token = token
    row.token_fetched_at = now
    row.last_checked_at = now
    row.last_error = None
    await session.commit()
    return _to_out(row)


@router.delete(
    "/account", status_code=status.HTTP_204_NO_CONTENT, summary="AC-Infinity-Konto entfernen"
)
async def delete_account(session: SessionDep) -> None:
    row = await _get_account(session)
    if row is not None:
        await session.delete(row)
        await session.commit()


class DeviceOut(BaseModel):
    dev_id: str
    dev_name: str
    dev_type: int
    online: bool


async def _ensure_token(
    session: SessionDep, context: ContextDep, row: ACInfinityAccount, client: ACInfinityClient
) -> str:
    """Meldet nur an, wenn noch kein Token gecacht ist — die Anmeldung selbst ist der
    teure Schritt, den `row.token` genau dafür zwischenspeichert."""
    if row.token is not None:
        return row.token
    token = await client.login(email=row.email, password=row.password)
    row.token = token
    row.token_fetched_at = context.clock.now()
    await session.commit()
    return token


@router.get(
    "/devices",
    response_model=list[DeviceOut],
    summary="Controller des AC-Infinity-Kontos auflisten",
)
async def list_devices(session: SessionDep, context: ContextDep) -> list[DeviceOut]:
    """Roh, wie die Cloud sie meldet — keine Zuordnung zu einem `Device` dieser Anlage
    (das ist WP-333/334). Ein abgelaufener Token wird **einmal** durch eine neue
    Anmeldung ersetzt, bevor der Fehler an den Aufrufer geht — dieselbe Zurückhaltung
    wie überall in dieser Codebasis: kein endloses Wiederholen bei einer Cloud, die
    schon beim ersten Versuch ablehnt."""
    row = await _get_account(session)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kein AC-Infinity-Konto eingerichtet.",
        )

    client = _new_client()

    async def _hole(token: str) -> list[ACInfinityDevice]:
        return await client.list_devices(token)

    try:
        token = await _ensure_token(session, context, row, client)
        geraete = await _hole(token)
    except ACInfinityError:
        try:
            token = await client.login(email=row.email, password=row.password)
        except ACInfinityError as fehler:
            row.last_error = str(fehler)
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(fehler)
            ) from fehler
        try:
            geraete = await _hole(token)
        except ACInfinityError as fehler:
            row.last_error = str(fehler)
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=str(fehler)
            ) from fehler
        row.token = token
        row.token_fetched_at = context.clock.now()

    row.last_checked_at = context.clock.now()
    row.last_error = None
    await session.commit()
    return [
        DeviceOut(dev_id=g.dev_id, dev_name=g.dev_name, dev_type=g.dev_type, online=g.online)
        for g in geraete
    ]
