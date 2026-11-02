"""E-Mail-Zustellung für Alarme (WP-090, Spec §38, §60).

**Geprüft wird gegen einen echten SMTP-Server**, der im Test läuft, nicht gegen einen
Mock. Der Unterschied ist nicht akademisch: ein Mock bestätigt, dass `send_message`
aufgerufen wurde — ein Server bestätigt, dass eine Nachricht entsteht, die ein
Mailprogramm lesen kann. Genau dazwischen liegen die Fehler (fehlender Betreff, leere
Empfängerliste, kaputte Kodierung im Umlaut).
"""

from __future__ import annotations

import asyncio
import email
import email.header
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from alerts.channels import EmailChannel, Notification

NOTIFICATION = Notification(
    code="target_out_of_range",
    severity="warning",
    message="humidity 68 außerhalb des Zielbereichs der Phase",
    grow_id="grow-1",
    subject_id="humidity",
    value=68.0,
    limit_value=60.0,
    duration_s=480,
    raised_at=datetime(2026, 9, 2, 3, 15, tzinfo=UTC),
)


class Postfach:
    """Ein winziger SMTP-Server, der nur mitschreibt.

    **Selbst geschrieben statt als Abhängigkeit.** `smtpd` ist seit Python 3.12 aus der
    Standardbibliothek entfernt, und `aiosmtpd` wäre eine Testabhängigkeit für einen
    Dialog aus sechs Antworten. Die Dev-Abhängigkeiten dieses Projekts sind knapp
    gehalten; das hier ist billiger als eine weitere.

    Nur so viel Protokoll, wie `smtplib` verlangt — und kein `STARTTLS` in der
    EHLO-Antwort, damit der Client gar nicht erst danach fragt.
    """

    def __init__(self) -> None:
        self.eingang: list[tuple[str, list[str], str]] = []
        self.port = 0
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._dialog, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _dialog(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        mailfrom = ""
        rcpttos: list[str] = []

        async def sag(text: str) -> None:
            writer.write(text.encode() + b"\r\n")
            await writer.drain()

        await sag("220 postfach.invalid bereit")
        while True:
            zeile = await reader.readline()
            if not zeile:
                break
            befehl = zeile.decode(errors="replace").strip()
            oben = befehl.upper()

            if oben.startswith("EHLO"):
                await sag("250-postfach.invalid")
                await sag("250 HELP")
            elif oben.startswith("HELO"):
                await sag("250 postfach.invalid")
            elif oben.startswith("MAIL FROM:"):
                mailfrom = befehl.split(":", 1)[1].strip().strip("<>")
                await sag("250 OK")
            elif oben.startswith("RCPT TO:"):
                rcpttos.append(befehl.split(":", 1)[1].strip().strip("<>"))
                await sag("250 OK")
            elif oben == "DATA":
                await sag("354 Ende mit <CRLF>.<CRLF>")
                zeilen: list[str] = []
                while True:
                    weitere = await reader.readline()
                    if not weitere or weitere.strip() == b".":
                        break
                    zeilen.append(weitere.decode(errors="replace").rstrip("\r\n"))
                self.eingang.append((mailfrom, list(rcpttos), "\n".join(zeilen)))
                await sag("250 OK")
            elif oben == "QUIT":
                await sag("221 Tschuess")
                break
            else:
                await sag("250 OK")

        writer.close()


@pytest.fixture
async def postfach() -> AsyncIterator[Postfach]:
    server = Postfach()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


def _kanal(postfach: Postfach, **over: Any) -> EmailChannel:
    return EmailChannel(
        host="127.0.0.1",
        port=postfach.port,
        sender="anlage@example.invalid",
        recipients=over.pop("recipients", ["thomas@example.invalid"]),
        security="none",
        **over,
    )


async def _warte_auf_post(postfach: Postfach) -> tuple[str, list[str], str]:
    """Der Versand läuft in einem Thread — die Zustellung ist gleich danach da, aber
    nicht zwingend im selben Wimpernschlag."""
    for _ in range(100):
        if postfach.eingang:
            return postfach.eingang[0]
        await asyncio.sleep(0.02)
    raise AssertionError("nichts angekommen")


# ── Der Versand ─────────────────────────────────────────────────────────────────


async def test_an_alert_arrives_as_a_readable_mail(postfach: Postfach) -> None:
    await _kanal(postfach).send(NOTIFICATION)
    mailfrom, rcpttos, data = await _warte_auf_post(postfach)
    assert mailfrom == "anlage@example.invalid"
    assert rcpttos == ["thomas@example.invalid"]

    nachricht = email.message_from_string(data)
    assert nachricht["Subject"] is not None


async def test_the_subject_carries_severity_and_cause(postfach: Postfach) -> None:
    """**Wer nachts drei Mails bekommt, entscheidet an der Betreffzeile, ob er aufsteht.**"""
    await _kanal(postfach).send(NOTIFICATION)
    nachricht = email.message_from_string((await _warte_auf_post(postfach))[2])
    betreff = str(email.header.make_header(email.header.decode_header(nachricht["Subject"])))
    assert betreff.startswith("motherplant.io: WARNING")
    assert "humidity" in betreff


async def test_the_body_stands_on_its_own_without_the_ui(postfach: Postfach) -> None:
    """Eine Alarmmail, für die man erst die Oberfläche aufmachen muss, ist eine Mail
    zu wenig."""
    await _kanal(postfach).send(NOTIFICATION)
    text = (await _warte_auf_post(postfach))[2]
    assert "Grow: grow-1" in text
    assert "Betrifft: humidity" in text
    assert "target_out_of_range" in text
    assert "8 minutes" in text, "die Dauer aus §38"


async def test_several_recipients_are_addressed(postfach: Postfach) -> None:
    await _kanal(postfach, recipients=["a@example.invalid", "b@example.invalid"]).send(NOTIFICATION)
    assert set((await _warte_auf_post(postfach))[1]) == {"a@example.invalid", "b@example.invalid"}


async def test_a_dead_server_raises_instead_of_swallowing(postfach: Postfach) -> None:
    """**Ein fehlgeschlagener Versand, den niemand sieht, sieht aus wie „kein Alarm"** —
    und das ist der gefährlichste Zustand von allen (Modulkopf `alerts/channels.py`).

    Der Kanal wirft; die Alarm-Engine schreibt das an `last_error` des Kanals.
    """
    kanal = EmailChannel(
        host="127.0.0.1",
        port=1,
        sender="a@example.invalid",
        recipients=["b@example.invalid"],
        security="none",
        timeout_s=1.0,
    )
    with pytest.raises(OSError):
        await kanal.send(NOTIFICATION)


# ── Die Konfiguration ───────────────────────────────────────────────────────────


def test_missing_essentials_are_refused_at_construction() -> None:
    """Ein Kanal ohne Empfänger ist kein Kanal, sondern ein stiller Ausfall."""
    with pytest.raises(ValueError, match="Empfänger"):
        EmailChannel(host="h", sender="a@b.c", recipients=[])
    with pytest.raises(ValueError, match="Absender"):
        EmailChannel(host="h", sender="", recipients=["a@b.c"])
    with pytest.raises(ValueError, match="SMTP-Server"):
        EmailChannel(host="", sender="a@b.c", recipients=["a@b.c"])
    with pytest.raises(ValueError, match="Verschlüsselung"):
        EmailChannel(host="h", sender="a@b.c", recipients=["a@b.c"], security="rot13")


def test_recipients_may_be_a_list_or_a_line_of_text() -> None:
    """Ein Formularfeld liefert Text, ein Import eine Liste. Beides anzunehmen ist
    billiger, als den Benutzer die Schreibweise raten zu lassen."""
    from drivers.notifier_email import _recipients

    assert _recipients(["a@x.de", "b@y.de"]) == ["a@x.de", "b@y.de"]
    assert _recipients("a@x.de, b@y.de") == ["a@x.de", "b@y.de"]
    assert _recipients("a@x.de; b@y.de") == ["a@x.de", "b@y.de"]
    assert _recipients("") == []


def test_only_the_password_is_secret() -> None:
    """Wer eine Anlage einrichtet, muss sehen können, wohin die Alarme gehen.

    Eine Empfängerliste, die als `***` erscheint, lässt sich nicht prüfen — und eine
    falsche Adresse merkt man dann erst, wenn ein Alarm ausbleibt.
    """
    from drivers.notifier_email import NOTIFIER

    assert NOTIFIER.secret_fields == ("password",)
    assert "recipients" in NOTIFIER.config_schema
    assert NOTIFIER.config_schema["recipients"]["required"] is True


def test_the_plugin_builds_a_usable_channel() -> None:
    from drivers.notifier_email import build

    kanal = build(
        {
            "host": "smtp.example.invalid",
            "sender": "a@example.invalid",
            "recipients": "b@example.invalid",
        }
    )
    assert isinstance(kanal, EmailChannel)
    assert kanal.name == "email"
