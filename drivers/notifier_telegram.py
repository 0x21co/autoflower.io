"""Zustellkanal: Telegram-Nachricht an einen Chat (WP-111, Spec §38, §60).

**Einer von zwei Wegen, die ein Kunde bekommt** — der andere ist E-Mail. Beide sollen ohne
Bastelei funktionieren: Zugangsdaten eintragen, Probemeldung druecken, fertig.

Gebraucht werden zwei Angaben:

* **Bot-Token** — vom BotFather, Form `123456789:AA...`. Er gehoert dem Betreiber der
  Anlage und ist ein Geheimnis: wer ihn hat, kann als dieser Bot schreiben. Darum steht er
  in `secret_fields` und geht nach dem Speichern nicht wieder hinaus, genau wie die
  Webhook-URL (die bei Slack und Discord ebenfalls ein Geheimnis ist).
* **Chat-ID** — die Nummer des Chats, in den die Alarme sollen. Zu finden, indem man dem
  Bot eine Nachricht schickt und `https://api.telegram.org/bot<TOKEN>/getUpdates` aufruft;
  sie steht dort unter `chat.id`. Kein Geheimnis, aber ohne sie weiss der Bot nicht, wem er
  schreiben soll.

**Kein Bibliotheks-SDK.** Ein einzelner HTTPS-POST gegen `sendMessage` genuegt, und
`httpx` ist ohnehin da. Eine Abhaengigkeit fuer einen Aufruf waere derselbe Fehler wie
`opencv` fuer ein Kamerabild (siehe `docker/Dockerfile.backend`).
"""

from __future__ import annotations

from typing import Any

from alerts.channels import TELEGRAM_TIMEOUT_S, TelegramChannel
from alerts.registry import NotifierPlugin


def build(config: dict[str, Any]) -> TelegramChannel:
    """Baut den Kanal aus seiner Konfiguration.

    Wirft `KeyError`, wenn Token oder Chat-ID fehlen — der Aufrufer faengt das und schreibt
    es an den Kanal (`last_error`). Eine Zustellung, die still nichts tut, waere schlimmer
    als eine, die sich beschwert.
    """
    return TelegramChannel(
        str(config["bot_token"]),
        str(config["chat_id"]),
        timeout_s=float(config.get("timeout_s") or TELEGRAM_TIMEOUT_S),
    )


NOTIFIER = NotifierPlugin(
    channel_type="telegram",
    factory=build,
    description="Telegram — der Alarm als Nachricht in einen Chat",
    config_schema={
        "bot_token": {
            "type": "string",
            "required": True,
            "label": "Bot-Token",
            "hint": (
                "Vom BotFather, Form 123456789:AA… — wird nach dem Speichern nicht "
                "mehr angezeigt."
            ),
        },
        "chat_id": {
            "type": "string",
            "required": True,
            "label": "Chat-ID",
            "hint": (
                "Die Nummer des Chats. Dem Bot eine Nachricht schicken, dann "
                "api.telegram.org/bot<TOKEN>/getUpdates aufrufen — sie steht unter chat.id."
            ),
        },
        "timeout_s": {
            "type": "number",
            "required": False,
            "label": "Zeitgrenze (s)",
            "hint": (
                "Kurz halten: eine haengende Zustellung darf die Alarmverarbeitung "
                "nicht aufhalten."
            ),
        },
    },
    secret_fields=("bot_token",),
)
