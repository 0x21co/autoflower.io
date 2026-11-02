"""Zustellkanal: E-Mail über einen SMTP-Server (Spec §38, §60, WP-090).

Der zweite mitgelieferte Kanal — und der erste, der einen Menschen erreicht, der gerade
**nicht** vor der Anlage sitzt. Genau dafür ist ein Alarm da.

**Warum das trotz des Webhook-Kanals ein eigenes Plugin ist.** `notifier_webhook.py`
argumentiert, alles Weitere sei Sache des Betreibers: eine URL genügt, was dahinter liegt,
kann ein Mailer sein. Für einen Chat trägt das. Für E-Mail nicht — der selbstgebaute
Mailer dazwischen ist genau das Stück Bastelei, das im Ernstfall stillsteht, und man merkt
es an derselben Stelle nicht, an der man auch den Alarm nicht merkt.

**Kein Anbietervertrag nötig.** Ein SMTP-Server ist entweder der des eigenen
Mail-Anbieters oder einer im eigenen Netz. Local First (§1) bleibt gewahrt: fällt das
Internet aus, bleibt der lokale Kanal (die Alarmzeile in der Datenbank) unberührt.
"""

from __future__ import annotations

from typing import Any

from alerts.channels import SMTP_TIMEOUT_S, EmailChannel
from alerts.registry import NotifierPlugin


def _recipients(raw: Any) -> list[str]:
    """Empfänger aus einem Feld, das eine Liste oder eine Aufzählung sein darf.

    Ein Formularfeld liefert Text („a@x.de, b@y.de"), ein Import eine Liste. Beides
    anzunehmen ist billiger, als den Benutzer die Schreibweise raten zu lassen.
    """
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    return [part.strip() for part in str(raw or "").replace(";", ",").split(",") if part.strip()]


def build(config: dict[str, Any]) -> EmailChannel:
    """Baut den Kanal aus seiner Konfiguration.

    Wirft bei fehlenden Pflichtangaben — der Aufrufer fängt das und schreibt es an den
    Kanal (`last_error`). Eine Zustellung, die still nichts tut, wäre schlimmer als eine,
    die sich beschwert.
    """
    return EmailChannel(
        host=str(config["host"]),
        port=int(config.get("port") or 587),
        sender=str(config["sender"]),
        recipients=_recipients(config.get("recipients")),
        username=str(config["username"]) if config.get("username") else None,
        password=str(config["password"]) if config.get("password") else None,
        security=str(config.get("security") or "starttls"),
        timeout_s=float(config.get("timeout_s") or SMTP_TIMEOUT_S),
    )


NOTIFIER = NotifierPlugin(
    channel_type="email",
    factory=build,
    description="E-Mail über einen SMTP-Server — erreicht auch jemanden, der nicht da ist",
    config_schema={
        "host": {
            "type": "string",
            "required": True,
            "label": "SMTP-Server",
            "hint": "z. B. smtp.example.com",
        },
        "port": {
            "type": "integer",
            "required": False,
            "label": "Port",
            "hint": "587 für STARTTLS, 465 für SSL, 25 unverschlüsselt.",
        },
        "security": {
            "type": "string",
            "required": False,
            "label": "Verschlüsselung",
            "hint": "starttls (Vorgabe), ssl oder none.",
        },
        "sender": {
            "type": "string",
            "required": True,
            "label": "Absender",
            "hint": "Die Adresse, von der die Alarme kommen.",
        },
        "recipients": {
            "type": "string",
            "required": True,
            "label": "Empfänger",
            "hint": "Eine oder mehrere Adressen, mit Komma getrennt.",
        },
        "username": {
            "type": "string",
            "required": False,
            "label": "Benutzername",
            "hint": "Leer lassen, wenn der Server keine Anmeldung verlangt.",
        },
        "password": {
            "type": "string",
            "required": False,
            "label": "Passwort",
            "hint": "Wird nach dem Speichern nie wieder ausgegeben.",
        },
        "timeout_s": {
            "type": "number",
            "required": False,
            "label": "Zeitlimit (s)",
            "hint": "Vorgabe 15 s. Ein SMTP-Dialog braucht mehrere Runden.",
        },
    },
    secret_fields=("password",),
)
"""Nur das Passwort ist geheim.

Server, Port und Empfänger stehen bewusst **nicht** darin: wer eine Anlage einrichtet,
muss sehen können, wohin die Alarme gehen — eine Empfängerliste, die als `***` erscheint,
lässt sich nicht prüfen, und eine falsche Adresse merkt man dann erst, wenn ein Alarm
ausbleibt.
"""
