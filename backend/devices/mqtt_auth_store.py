"""Die Zugangsdaten je Node aus der Datenbank in die Dateien des Brokers (WP-213, ADR-0028).

**Die Datenbank ist die Wahrheit, die Dateien sind abgeleitet.** Sie werden neu geschrieben,
wenn ein Token entsteht oder verschwindet, und beim Start des Backends. Das ist die
Invalidierungsregel, die eine Kopie braucht, um kein künftiger Bug zu sein — eine Kopie ohne
benannte Regel veraltet, und niemand sieht es.

**Warum überhaupt eine Kopie:** Mosquitto liest Passwörter aus einer Datei. Die Alternative
wäre ein Plugin, das die API fragt — und damit ein Ausfallpfad, den es heute nicht gibt
(Backend weg, kein Node kommt mehr durch). Die Begründung steht vollständig in ADR-0028.

**Geschrieben wird atomar** (`.neu` + `os.replace`): der Broker sieht die Datei jederzeit
entweder alt oder neu, niemals halb. Ein halb geschriebenes `password_file` im Moment eines
`SIGHUP` wäre eine Anlage, deren Nodes alle gleichzeitig abgewiesen werden.
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from devices.models import Node
from devices.mqtt_auth import NodeZugang, acldatei, mosquitto_hash, passwortdatei

log = get_logger(__name__)

PASSWORTDATEI = "passwd"
ACLDATEI = "acl"


async def schreibe_broker_dateien(
    session: AsyncSession,
    *,
    verzeichnis: Path | None,
    dienst: str | None,
    dienst_passwort: str | None,
) -> bool:
    """Schreibt `passwd` und `acl` aus dem aktuellen Stand der Datenbank.

    `False`, wenn es nichts zu tun gibt (kein Verzeichnis konfiguriert) — das ist der
    Normalfall einer Box im Heimnetz und **kein Fehler**.

    **Der Dienst bekommt seinen Hash hier gerechnet**, nicht in der Datenbank: sein Passwort
    steht im Klartext in der Umgebung (`MQTT_PASSWORD`), es ist also jederzeit verfügbar. Es
    in die Datenbank zu spiegeln hiesse, ein Geheimnis an eine zweite Stelle zu tragen, ohne
    etwas zu gewinnen.
    """
    if verzeichnis is None:
        return False

    zeilen = [
        NodeZugang(node_id=node_id, hash=hash_)
        for node_id, hash_ in (
            await session.execute(
                select(Node.id, Node.mqtt_password_hash).where(Node.mqtt_password_hash.isnot(None))
            )
        ).all()
        if hash_ is not None
    ]

    verzeichnis.mkdir(parents=True, exist_ok=True)
    dienst_hash = mosquitto_hash(dienst_passwort) if dienst and dienst_passwort else None
    _atomar(
        verzeichnis / PASSWORTDATEI,
        passwortdatei(dienst=dienst, dienst_hash=dienst_hash, nodes=zeilen),
    )
    _atomar(verzeichnis / ACLDATEI, acldatei(dienst=dienst))

    # **Gezählt, nicht aufgezählt.** Die Node-IDs stehen in der Datei; sie zusätzlich ins Log
    # zu schreiben, brächte nichts und verteilte die Namen der Geräte eines Kunden über die
    # Logrotation.
    log.info(
        "Broker-Zugangsdaten geschrieben",
        extra={"nodes_mit_eigenem_konto": len(zeilen), "verzeichnis": str(verzeichnis)},
    )
    return True


def _atomar(ziel: Path, inhalt: str) -> None:
    vorlaeufig = ziel.with_suffix(".neu")
    vorlaeufig.write_text(inhalt, encoding="utf-8")
    # `0640`: der Broker liest als eigener Benutzer, sonst niemand. Eine Passwortdatei, die
    # jeder Prozess der Maschine lesen kann, ist keine (§5).
    os.chmod(vorlaeufig, 0o640)
    os.replace(vorlaeufig, ziel)
