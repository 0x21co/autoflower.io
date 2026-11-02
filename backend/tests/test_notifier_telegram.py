"""Telegram-Zustellung für Alarme (WP-111, Spec §38, §60).

**Die eine Falle, gegen die dieser Test vor allem existiert:** Telegram antwortet auch im
Fehlerfall gern mit HTTP 200 und `{"ok": false}` im Rumpf — etwa bei einer unbekannten
Chat-ID. Ein Kanal, der nur den Status prüft, verbucht das als Erfolg. Der Benutzer hätte
dann einen Kanal, der still nichts tut, und würde es erst merken, wenn ein Alarm ausbleibt.
Genau der Fehler, den §38 („nichts passiert stillschweigend") ausschliessen soll.

Geprüft wird gegen einen **Transport-Mock von httpx**, nicht gegen die echte API: ein Test,
der ein Konto bei einem Anbieter braucht, läuft in keiner CI und wird deshalb abgeschaltet.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from alerts.channels import Notification, TelegramChannel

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


ECHTER_CLIENT = httpx.AsyncClient
"""Die **echte** Klasse, einmal beim Import festgehalten.

Der erste Anlauf dieses Tests setzte nach jedem Fall `httpx.AsyncClient = httpx.AsyncClient`
zurueck — und weil `alerts.channels.httpx` dasselbe Modulobjekt ist, stand dort zu dem
Zeitpunkt bereits die Ersatzklasse. Das "Zuruecksetzen" schrieb also den Ersatz fest, der
zweite Test bekam den Transport des ersten, und ein Test, der einzeln gruen ist, war im
Verbund rot. Genau die Sorte Fehler, die man stundenlang im Produktionscode sucht.
"""


def _kanal(monkeypatch: pytest.MonkeyPatch, handler: Any) -> TelegramChannel:
    """Ein Kanal, dessen HTTP-Aufrufe im Test beantwortet werden.

    Der Kanal baut seinen Client selbst — hier wird die Klasse untergeschoben, damit der
    Aufbau (Zeitgrenze, JSON-Rumpf, Adresse) mitgeprueft wird und nicht nur `send`.
    `monkeypatch` macht es nach jedem Test von selbst rueckgaengig.
    """
    transport = httpx.MockTransport(handler)

    class _Client(ECHTER_CLIENT):
        def __init__(self, **kwargs: Any) -> None:
            kwargs["transport"] = transport
            super().__init__(**kwargs)

    # Direkt am `httpx`-Modul, nicht ueber `alerts.channels.httpx`: es ist dasselbe
    # Objekt, aber mypy sieht in `alerts.channels` keinen exportierten Namen `httpx`.
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    return TelegramChannel("123456:TESTTOKEN", "-100999")


async def test_the_alert_reaches_the_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Normalfall — und dabei wird gleich geprüft, **was** ankommt."""
    gesehen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        gesehen["url"] = str(request.url)
        gesehen["rumpf"] = request.content.decode()
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    await _kanal(monkeypatch, handler).send(NOTIFICATION)

    assert "/bot123456:TESTTOKEN/sendMessage" in gesehen["url"]
    assert "-100999" in gesehen["rumpf"], "die Chat-ID muss mitgehen"
    assert "Bitte pr" in gesehen["rumpf"], "die Schwere steht oben"
    assert "Luftfeuchtigkeit 68" in gesehen["rumpf"]
    payload = json.loads(gesehen["rumpf"])
    assert payload["parse_mode"] == "HTML"
    assert payload["link_preview_options"] == {"is_disabled": True}
    assert "<b>" in payload["text"]


async def test_ok_false_with_status_200_is_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**Der eigentliche Grund für diesen Test.** Telegram meldet eine unbekannte Chat-ID
    mit HTTP 200 und `ok: false`. Wer nur den Status prüft, hält das für zugestellt."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "description": "Bad Request: chat not found"})

    with pytest.raises(RuntimeError, match="chat not found"):
        await _kanal(monkeypatch, handler).send(NOTIFICATION)


async def test_a_http_error_is_not_swallowed_either(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ein falscher Token ergibt 401 — das muss ebenso lautstark scheitern."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(httpx.HTTPStatusError):
        await _kanal(monkeypatch, handler).send(NOTIFICATION)


def test_the_shipped_telegram_channel_registers() -> None:
    """Ohne Registrierung taucht der Kanal in der Oberfläche nicht auf."""
    from drivers.notifier_telegram import NOTIFIER

    assert NOTIFIER.channel_type == "telegram"
    assert "bot_token" in NOTIFIER.config_schema
    assert "chat_id" in NOTIFIER.config_schema


def test_the_bot_token_is_a_secret() -> None:
    """Wer den Token hat, kann als dieser Bot schreiben — er darf nach dem Speichern
    nicht wieder hinausgehen, genau wie die Webhook-URL."""
    from drivers.notifier_telegram import NOTIFIER

    assert "bot_token" in NOTIFIER.secret_fields
    assert "chat_id" not in NOTIFIER.secret_fields, "die Chat-ID ist kein Geheimnis"


def test_a_channel_without_credentials_fails_loudly() -> None:
    """Eine halbe Konfiguration darf keinen Kanal ergeben, der still nichts tut."""
    from drivers.notifier_telegram import build

    with pytest.raises(KeyError):
        build({"chat_id": "-100999"})
    with pytest.raises(KeyError):
        build({"bot_token": "123456:TESTTOKEN"})


def test_telegram_includes_context_units_duration_and_local_time() -> None:
    from dataclasses import replace

    notification = replace(
        NOTIFICATION,
        grow_name="#001 Sommer",
        phase_name="Blüte",
        unit="percent",
        timezone="Europe/Berlin",
    )
    text = notification.as_telegram_html()
    assert "AutoFlower" in text and "#001 Sommer" in text and "Blüte" in text
    assert "68 %" in text and "60 %" in text and "+8 Prozentpunkte" in text
    assert "8 Min." in text and "05:15:00 (CEST)" in text
    assert "Was jetzt?" in text


def test_telegram_escapes_user_content_and_bounds_long_messages() -> None:
    from dataclasses import replace
    from html import unescape

    notification = replace(NOTIFICATION, message="<b>" + "&" * 9000, grow_name="<script>&")
    text = notification.as_telegram_html()
    assert "&lt;script&gt;&amp;" in text
    assert "&lt;b&gt;" in text
    assert len(unescape(text)) < 4096


def test_test_message_does_not_invent_measurements() -> None:
    from dataclasses import replace

    text = replace(
        NOTIFICATION, code="test", subject_id=None, value=None, limit_value=None, duration_s=None
    ).as_telegram_html()
    assert "Telegram-Verbindung funktioniert" in text
    assert "Messwert:" not in text and "Grenzwert:" not in text


def test_stale_sensor_value_is_age_not_humidity() -> None:
    from dataclasses import replace

    text = replace(
        NOTIFICATION, code="sensor_stale", value=480, limit_value=300, unit="percent"
    ).as_telegram_html()
    assert "480 s" in text and "300 s" in text
    assert "480 %" not in text and "Prozentpunkte" not in text
