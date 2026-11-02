"""Zustellkanäle (Spec §38, §60, WP-033b).

**Geheimnisse gehen nicht wieder hinaus.** Ein Kanal speichert URLs und Tokens; die Antwort
nennt die gesetzten Schlüssel, aber nicht ihre Werte — und auch nicht die ersten vier Zeichen.
Ein Token, das einmal in einer Liste steht, steht danach in einem Log, in einem Screenshot und
in einem Fehlerbericht (§58).

`POST /notifications/channels/{id}/test` ist der wichtigste Endpunkt dieser Datei: **ein
Zustellweg, der nie ausprobiert wurde, ist eine Vermutung.** Er stellt eine Probemeldung zu
und schreibt Erfolg oder Fehler an den Kanal — dieselben Felder, die auch ein echter Alarm
füllt.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select

from alerts.channels import Notification
from alerts.engine import SEVERITY_ORDER
from alerts.models import NotificationChannel
from alerts.registry import NotifierRegistry
from api.deps import ContextDep, SessionDep
from core.logging import redact_text
from grow.models import Grow

router = APIRouter(prefix="/notifications", tags=["notifications"])

REGISTRY = NotifierRegistry()
REGISTRY.discover()

MASK = "***"
"""Was statt eines Geheimnisses in der Antwort steht.

**Nicht die ersten vier Zeichen.** Ein gekürztes Token ist eine Auskunft: es sagt, welcher
Anbieter dahintersteckt und ob sich der Wert seit gestern geändert hat.
"""


SEVERITIES = tuple(sorted(SEVERITY_ORDER, key=lambda name: SEVERITY_ORDER[name]))
"""Was `min_severity` sein darf — `info`, `warning`, `critical`.

**Ein Tippfehler hier ist kein Tippfehler, sondern eine Änderung der Alarmschwelle.**
`_severe_enough` schlägt für einen unbekannten Wert auf `0` zurück: aus `"warnung"` wird
still „ab Info", und der Kanal meldet plötzlich alles. Darum wird der Wert geprüft, statt
ihn zu nehmen, wie er kommt.
"""


def _pruefe_severity(wert: str) -> None:
    if wert not in SEVERITY_ORDER:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unbekannte Dringlichkeit '{wert}'. Erlaubt: {', '.join(SEVERITIES)}.",
        )


def _pruefe_config_felder(channel_type: str, config: dict[str, Any]) -> None:
    """Weist Schlüssel zurück, die die Kanalart nicht kennt.

    **Ein unbekannter Schlüssel ist eine Änderung, die nichts tut.** Wer `chatid` statt
    `chat_id` schreibt, bekäme sonst „gespeichert" zu sehen, während die Zustellung
    unverändert an die alte Chat-Id geht — und der Wert bliebe für immer in der Zeile
    stehen, weil die Konfiguration jetzt zusammengeführt und nicht mehr ersetzt wird.
    """
    plugin = REGISTRY.get(channel_type)
    if plugin is None:
        return
    erlaubt = set(plugin.config_schema)
    unbekannt = sorted(set(config) - erlaubt)
    if unbekannt:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unbekannte Felder für '{channel_type}': {', '.join(unbekannt)}. "
                f"Bekannt: {', '.join(sorted(erlaubt)) or 'keine'}."
            ),
        )


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str | None
    name: str
    channel_type: str
    config: dict[str, Any]
    """Die Konfiguration — **Geheimnisse maskiert**."""

    enabled: bool
    min_severity: str
    last_success_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    healthy: bool
    """Ob der letzte Versuch geklappt hat.

    `false` heisst nicht „kaputt", sondern „der letzte Versuch ging schief" — und das ist die
    Frage, die zählt: ein Kanal, der seit gestern nichts zustellt, sieht aus wie eine Anlage
    ohne Alarme.
    """


def to_out(row: NotificationChannel) -> ChannelOut:
    plugin = REGISTRY.get(row.channel_type)
    secrets = set(plugin.secret_fields) if plugin is not None else set(row.config)
    return ChannelOut(
        id=row.id,
        grow_id=row.grow_id,
        name=row.name,
        channel_type=row.channel_type,
        config={
            key: (MASK if key in secrets else value) for key, value in dict(row.config).items()
        },
        enabled=row.enabled,
        min_severity=row.min_severity,
        last_success_at=row.last_success_at,
        last_error=row.last_error,
        last_error_at=row.last_error_at,
        healthy=row.last_error is None,
    )


class ChannelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    channel_type: str = Field(min_length=1, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    grow_id: str | None = None
    """Für welchen Grow — `null` heisst: für alle.

    Eine Anlage mit drei Zelten hat meist **einen** Weg nach draussen, nicht drei.
    """

    enabled: bool = True
    min_severity: str = "warning"


@router.get("/providers", summary="Verfügbare Kanalarten")
async def providers() -> dict[str, Any]:
    """Was sich angemeldet hat (§60).

    Die Oberfläche baut daraus ihr Formular; `secret_fields` sagt, welche Felder sie als
    Passwortfeld zeigen soll — und welche nie wieder zurückkommen.
    """
    return {
        "kinds": [
            {
                **entry,
                "secret_fields": list(
                    getattr(REGISTRY.get(str(entry["key"])), "secret_fields", ())
                ),
            }
            for entry in REGISTRY.describe()
        ],
        "errors": [
            {"source": problem.source, "error": problem.error} for problem in REGISTRY.errors()
        ],
        "note": (
            "Der lokale Kanal steht nicht in dieser Liste: er ist die Datenbankzeile selbst "
            "und funktioniert ohne Netz (§2). Ein Webhook aus den Sicherheitsgrenzen "
            "(alerts.webhook_url) gilt weiter und erscheint bei einem Alarm als eigener Kanal."
        ),
    }


@router.get("/channels", response_model=list[ChannelOut], summary="Kanäle auflisten")
async def list_channels(
    session: SessionDep, grow_id: str | None = Query(default=None)
) -> list[ChannelOut]:
    """Alle Kanäle. Mit `grow_id` zusätzlich die, die für **alle** Grows gelten."""
    query = select(NotificationChannel).order_by(NotificationChannel.name)
    if grow_id is not None:
        query = query.where(
            or_(NotificationChannel.grow_id.is_(None), NotificationChannel.grow_id == grow_id)
        )
    return [to_out(row) for row in (await session.scalars(query)).all()]


@router.post(
    "/channels",
    response_model=ChannelOut,
    status_code=status.HTTP_201_CREATED,
    summary="Kanal anlegen",
)
async def create_channel(payload: ChannelIn, session: SessionDep) -> ChannelOut:
    """Legt einen Kanal an.

    **Die Art muss angemeldet sein.** Ein Kanal mit einem unbekannten Typ liesse sich anlegen
    und würde bei jedem Alarm still scheitern — die Antwort nennt stattdessen, was es gibt.
    """
    if payload.channel_type not in REGISTRY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unbekannte Kanalart '{payload.channel_type}'. Verfügbar: "
                f"{', '.join(REGISTRY.available()) or 'keine'}."
            ),
        )
    if payload.grow_id is not None and await session.get(Grow, payload.grow_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Grow '{payload.grow_id}' unbekannt",
        )
    _pruefe_severity(payload.min_severity)
    _pruefe_config_felder(payload.channel_type, payload.config)

    row = NotificationChannel(
        grow_id=payload.grow_id,
        name=payload.name,
        channel_type=payload.channel_type,
        config=payload.config,
        enabled=payload.enabled,
        min_severity=payload.min_severity,
    )
    session.add(row)
    await session.commit()
    return to_out(row)


class ChannelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    config: dict[str, Any] | None = None
    """Nur die Felder, die sich ändern sollen — sie werden in die bestehende **eingefügt**.

    Ein Feld ausdrücklich auf `null` zu setzen entfernt es. Ein Feld wegzulassen lässt es
    stehen.
    """

    enabled: bool | None = None
    min_severity: str | None = None


@router.patch("/channels/{channel_id}", response_model=ChannelOut, summary="Kanal ändern")
async def update_channel(
    channel_id: str, payload: ChannelUpdate, session: SessionDep
) -> ChannelOut:
    """Ändert einen Kanal — Name, Dringlichkeit, Ein/Aus und einzelne Zugangsdaten.

    **`config` wird zusammengeführt, nicht ersetzt** (WP-173). Vorher überschrieb jedes
    `config` die alte Konfiguration vollständig — und weil Geheimnisse nicht wieder
    herauskommen, kann die Oberfläche sie gar nicht mitschicken. Wer die Chat-Id eines
    Telegram-Kanals berichtigte, löschte damit den Bot-Token: die Zustellung hörte auf, die
    Anlage sagte „gespeichert", und aufgefallen wäre es erst beim nächsten Alarm.

    Wer ein Feld **entfernen** will, schickt es ausdrücklich als `null`. Das ist der
    Unterschied zu „nicht erwähnt" und der Grund, warum es beides braucht.
    """
    row = await session.get(NotificationChannel, channel_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kanal unbekannt")

    if payload.name is not None:
        row.name = payload.name
    if payload.config is not None:
        _pruefe_config_felder(row.channel_type, payload.config)
        zusammengefuehrt = dict(row.config)
        for schluessel, wert in payload.config.items():
            if wert is None:
                zusammengefuehrt.pop(schluessel, None)
            else:
                zusammengefuehrt[schluessel] = wert
        # Neu zuweisen, nicht in der Stelle ändern: `JSON`-Spalten merken eine Mutation des
        # bestehenden dict nicht, und die Änderung ginge beim Commit still verloren.
        row.config = zusammengefuehrt
    if payload.enabled is not None:
        row.enabled = payload.enabled
    if payload.min_severity is not None:
        _pruefe_severity(payload.min_severity)
        row.min_severity = payload.min_severity
    await session.commit()
    return to_out(row)


@router.delete(
    "/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Kanal entfernen"
)
async def delete_channel(channel_id: str, session: SessionDep) -> Response:
    row = await session.get(NotificationChannel, channel_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kanal unbekannt")
    await session.delete(row)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class TestResult(BaseModel):
    delivered: bool
    detail: str


@router.post(
    "/channels/{channel_id}/test", response_model=TestResult, summary="Probemeldung senden"
)
async def test_channel(channel_id: str, session: SessionDep, context: ContextDep) -> TestResult:
    """Stellt eine Probemeldung zu.

    **Ein Zustellweg, der nie ausprobiert wurde, ist eine Vermutung.** Der Fehler zeigt sich
    sonst zum ersten Mal in der Nacht, in der die Pumpe klemmt.

    Erfolg und Fehler landen an denselben Feldern, die auch ein echter Alarm füllt — sonst
    gäbe es zwei Wahrheiten über den Zustand eines Kanals.
    """
    row = await session.get(NotificationChannel, channel_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kanal unbekannt")

    now = context.clock.now()
    probe = Notification(
        code="test",
        severity="info",
        message=f"Probemeldung von AutoFlower an '{row.name}'.",
        grow_id=row.grow_id,
        subject_id=None,
        value=None,
        limit_value=None,
        duration_s=None,
        raised_at=now,
        timezone=str(context.settings.zone),
    )
    try:
        channel = REGISTRY.create(row.channel_type, dict(row.config))
        await channel.send(probe)
    except Exception as error:  # noqa: BLE001 — ein Fehlschlag ist das Ergebnis, nicht ein 500
        # `redact_text`: bei einem Slack- oder Discord-Webhook **ist der Pfad das Geheimnis**,
        # und `httpx` trägt die volle URL im Fehlertext (§58).
        text = redact_text(f"{type(error).__name__}: {error}")
        row.last_error = text
        row.last_error_at = now
        await session.commit()
        return TestResult(delivered=False, detail=text)

    row.last_success_at = now
    row.last_error = None
    await session.commit()
    return TestResult(delivered=True, detail="Zugestellt.")
