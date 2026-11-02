"""Zustellkanal: HTTP POST an eine URL (Spec §38, §60, WP-033b).

Der einfachste Kanal und der einzige mitgelieferte: **er setzt nichts voraus ausser einer
URL**. Was dahinter liegt — ein Chat, ein Skript, ein Mailer —, ist Sache des Betreibers, und
genau das ist der Punkt: eine Anlage, die im eigenen Netz laeuft (§1), soll fuer eine
Benachrichtigung kein Konto bei jemandem brauchen.

Dass hier kein Telegram- oder Pushover-Kanal steht, ist Absicht: sie brauchen Zugangsdaten,
eine Bibliothek und einen Vertrag mit einem Anbieter — sie gehoeren als **eigenes Paket**
installiert (`motherplant.notifiers`), so wie das Beispiel-Relais in `examples/plugins/`.
"""

from __future__ import annotations

from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

from alerts.channels import WEBHOOK_TIMEOUT_S, WebhookChannel
from alerts.registry import NotifierPlugin

_ERLAUBTE_SCHEMATA = frozenset({"http", "https"})
_GESPERRTE_HOSTNAMEN = frozenset({"localhost"})


def _pruefe_ziel_url(url: str) -> None:
    """Weist ein Ziel im eigenen Netz oder an bekannten Metadaten-Adressen zurueck (WP-504).

    **Wer einen Kanal anlegen darf** (`operator`, `api/auth_guard.py` faellt hier auf die
    Grobregel zurueck), **darf damit keine Anfragen an interne Adressen ausloesen.** Ein
    Webhook ist ein HTTP-Client mit den Netzrechten des Backends; ohne diese Pruefung war
    `POST /notifications/channels/{id}/test` ein SSRF-Weg zu jeder Adresse, die der
    Hub selbst erreicht.

    **Was das nicht abdeckt:** ein Hostname, der jetzt oeffentlich aufloest und spaeter auf
    eine interne Adresse zeigt (DNS Rebinding), waere davon nicht erfasst — dafuer braeuchte
    es eine Pruefung der tatsaechlich verbundenen Adresse im HTTP-Client selbst, nicht nur
    der URL vor dem Aufruf. Bewusst nicht gebaut: eine DNS-Aufloesung hier waere ein
    blockierender Netzaufruf ausserhalb von `asyncio.to_thread` (siehe WP-506) fuer einen
    Angriff, der eine literale interne Adresse als einfacheren Weg hat.
    """
    teile = urlsplit(url)
    if teile.scheme not in _ERLAUBTE_SCHEMATA:
        raise ValueError(f"Nur http/https erlaubt, nicht '{teile.scheme or '(keins)'}'.")
    host = teile.hostname
    if not host:
        raise ValueError("Die URL hat kein Ziel (keinen Host).")
    if host.lower() in _GESPERRTE_HOSTNAMEN:
        raise ValueError(f"Ziel '{host}' ist das eigene Netz.")
    try:
        adresse = ip_address(host)
    except ValueError:
        return  # ein Domainname — keine Aufloesung hier, siehe Docstring
    if not adresse.is_global:
        raise ValueError(f"Ziel '{host}' ist keine oeffentliche Adresse.")


def build(config: dict[str, Any]) -> WebhookChannel:
    """Baut den Kanal aus seiner Konfiguration.

    Wirft `KeyError`, wenn die URL fehlt — der Aufrufer faengt das und schreibt es an den
    Kanal (`last_error`). Eine Zustellung, die still nichts tut, waere schlimmer als eine, die
    sich beschwert. Wirft `ValueError` (WP-504), wenn die URL auf eine nicht oeffentliche
    Adresse zeigt — derselbe Aufrufer faengt das genauso.
    """
    url = str(config["url"])
    _pruefe_ziel_url(url)
    return WebhookChannel(
        url,
        timeout_s=float(config.get("timeout_s") or WEBHOOK_TIMEOUT_S),
    )


NOTIFIER = NotifierPlugin(
    channel_type="webhook",
    factory=build,
    description="HTTP POST an eine URL — der Alert als JSON im Rumpf",
    config_schema={
        "url": {
            "type": "string",
            "required": True,
            "label": "URL",
            "hint": "Wohin der Alert als JSON geschickt wird.",
        },
        "timeout_s": {
            "type": "number",
            "required": False,
            "label": "Zeitgrenze (s)",
            "hint": (
                "Kurz halten: ein hängender Webhook darf die Alarmverarbeitung nicht " "aufhalten."
            ),
        },
    },
    # Die URL kann ein Geheimnis enthalten (Slack- und Discord-Webhooks tun das) — sie geht
    # darum nicht wieder hinaus.
    secret_fields=("url",),
)
