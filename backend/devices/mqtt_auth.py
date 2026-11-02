"""Zugangsdaten und ACL je Node für den Broker (WP-213, ADR-0028).

**Die Identität ist die Node-ID, das Passwort ist das Node-Token** (ADR-0008). Kein zweites
Geheimnis je Node — ein zweites hätte einen zweiten Lebenszyklus, und der zweite ist der,
den man beim Rotieren vergisst.

Hier stehen die **reinen** Funktionen: der Hash im Format von Mosquitto und die beiden
Dateien als Text. Wer sie schreibt und wann, steht in `devices/mqtt_auth_store.py` — diese
Trennung ist der Grund, warum das Format ohne Datenbank und ohne Broker prüfbar ist.

**Das Format ist nicht angenommen, sondern am Bauteil abgelesen:** `mosquitto_passwd` aus
`eclipse-mosquitto:2.0.20` erzeugt

    testnode:$7$101$<12 Byte Salt, base64>$<PBKDF2-SHA512, 64 Byte, base64>

und `pbkdf2_hmac("sha512", passwort, salt, 101, dklen=64)` ergibt denselben Wert. Der Test
`test_mqtt_auth.py` hält genau diesen Vektor fest — er ist der Beleg, dass hier kein
selbstbezüglicher Vergleich steht.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass

MOSQUITTO_ART = "7"
"""Die Kennung des Hash-Verfahrens in der Passwortdatei (`$7$` = PBKDF2-SHA512)."""

MOSQUITTO_RUNDEN = 101
"""Iterationen, wie `mosquitto_passwd` sie setzt.

**Bewusst genau diese Zahl und keine höhere.** Der Hash wird bei **jedem** Verbindungsaufbau
geprüft, und ein Node verbindet nach jedem Netzausfall neu; Mosquitto hat die Zahl aus
diesem Grund niedrig gewählt. Eine eigene, höhere Zahl wäre ausserdem nicht mehr
kompatibel mit einer von Hand mit `mosquitto_passwd` erzeugten Zeile — und dass beide Wege
dieselbe Datei schreiben können, ist die Eigenschaft, die diesen Entwurf einfach hält.
"""

SALZ_BYTES = 12
"""Länge des Salzes, wie `mosquitto_passwd` sie verwendet."""


def mosquitto_hash(passwort: str, *, salz: bytes | None = None) -> str:
    """Der `$7$`-Eintrag für ein Passwort.

    `salz` ist nur für Tests gedacht — im Betrieb entsteht es hier, aus `secrets`.
    """
    if not passwort:
        raise ValueError("ein leeres Passwort ergibt keinen Zugang, sondern einen offenen Broker")
    tatsaechlich = salz if salz is not None else secrets.token_bytes(SALZ_BYTES)
    abgeleitet = hashlib.pbkdf2_hmac(
        "sha512", passwort.encode(), tatsaechlich, MOSQUITTO_RUNDEN, dklen=64
    )
    return (
        f"${MOSQUITTO_ART}${MOSQUITTO_RUNDEN}$"
        f"{base64.b64encode(tatsaechlich).decode()}${base64.b64encode(abgeleitet).decode()}"
    )


@dataclass(frozen=True, slots=True)
class NodeZugang:
    """Ein Node mit eigenem Broker-Konto."""

    node_id: str
    hash: str


def passwortdatei(*, dienst: str | None, dienst_hash: str | None, nodes: list[NodeZugang]) -> str:
    """Die `password_file`: der Dienst und jeder Node mit eigenem Hash.

    **Der Dienst steht drin, obwohl er kein Node ist.** Die Brücke im Backend
    (`devices/telemetry.py`) verbindet sich mit `MQTT_USERNAME`; ohne ihn in dieser Datei
    wäre sie nach dem ersten Neuladen ausgeschlossen — und die Anlage bekäme keinen
    Messwert mehr, während jeder Node meldet, er sende.
    """
    zeilen = [
        "# Von motherplant erzeugt (WP-213, ADR-0028) — Aenderungen gehen beim naechsten",
        "# Token verloren. Quelle ist die Datenbank (Node.mqtt_password_hash).",
    ]
    if dienst and dienst_hash:
        zeilen.append(f"{dienst}:{dienst_hash}")
    for eintrag in sorted(nodes, key=lambda n: n.node_id):
        zeilen.append(f"{eintrag.node_id}:{eintrag.hash}")
    return "\n".join(zeilen) + "\n"


def acldatei(*, dienst: str | None) -> str:
    """Die `acl_file` — **eine Regel für alle Nodes**, keine Zeile je Node.

    `%u` ist der Benutzername, also die Node-ID. Eine Datei, die mit der Nodezahl wächst,
    ist eine Datei, die irgendwann nicht mehr stimmt.

    **Die Aktor-Topics fehlen bewusst** (ADR-0028, Entscheidung 4): welches Gerät zu welchem
    Node gehört, lässt sich mit `%u` nicht ausdrücken, und in Form B gibt es keinen
    Aktorpfad (WP-186e). Wenn er kommt, kommt er mit seinen Zeilen.
    """
    zeilen = [
        "# Von motherplant erzeugt (WP-213, ADR-0028).",
        "",
        "# **Vor jedem `user`-Block, damit es fuer alle gilt.** Der Zustand des Hubs ist",
        "# fuer jeden Node zu lesen (Fail-Safe-Heartbeat, Spec §36).",
        "#",
        "# Hier stand `pattern read grow/+/hub/#`, und der Broker hat es kommentiert:",
        "# „ACL pattern does not contain '%c' or '%u'" + '"' + " — ein `pattern` ohne Platzhalter",
        "# ist keines. Am 2026-09-07 an eclipse-mosquitto:2.0.20 gesehen.",
        "topic read grow/+/hub/#",
        "",
    ]
    if dienst:
        zeilen += [
            "# Die Bruecke im Backend ist kein Node und braucht den ganzen Baum.",
            f"user {dienst}",
            "topic readwrite #",
            # **`#` deckt `$SYS` nicht ab** — Topics, die mit `$` beginnen, sind von
            # Wildcards ausgenommen (MQTT-Spezifikation, und Mosquitto haelt sich daran).
            # Ohne diese Zeile scheitert der **Healthcheck** des Brokers, der
            # `$SYS/broker/uptime` abonniert: der Container gilt als krank, Compose startet
            # ihn neu, und im Log steht ein Berechtigungsfehler, den niemand mit der ACL
            # verbindet. Genau die Sorte Folgefehler, die eine Sicherheitsmassnahme in
            # Verruf bringt.
            "topic read $SYS/#",
            "",
        ]
    zeilen += [
        "# Jeder Node nur seinen eigenen Zweig. %u ist der Benutzername = die Node-ID.",
        "pattern write grow/+/node/%u",
        "pattern write grow/+/node/%u/#",
        "pattern read grow/+/node/%u/#",
    ]
    return "\n".join(zeilen) + "\n"
