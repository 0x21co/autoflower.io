"""Einen Node anlegen oder auffrischen — **ohne HTTP und ohne serielle Leitung**.

Diese Regeln standen bis zum 2026-09-06 in `api/v1/provisioning.py`, dem Weg über den Hub.
Seit ADR-0026 gibt es einen zweiten Einrichtungsweg — den Browser des Kunden —, und der
kommt beim Backend ohne Kabel an. **Zwei Wege, die einen Node anlegen, dürfen nicht zwei
Vorstellungen davon haben, wann zwei Boards dasselbe Gerät sind.**

Die Regel, um die es geht: **gesucht wird zuerst über die MAC, dann über die Kennung.** Die
MAC ist die Eigenschaft des Geräts, die Kennung ist die Beschriftung. Ein zweiter Durchgang
auf demselben Board ergibt darum keinen zweiten Eintrag, und ein umbenanntes Board benennt
den vorhandenen Eintrag um, statt eine Karteileiche zu hinterlassen.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import Node, NodeStatus


async def upsert_node(
    session: AsyncSession,
    *,
    node_id: str,
    name: str | None,
    mac: str | None,
    jetzt: datetime,
    provisioned: bool,
    kind: str | None = None,
) -> Node:
    """Legt den Node an oder frischt ihn auf und gibt ihn zurück.

    `provisioned` setzt `provisioned_at` — **nur bei tatsächlich gespeicherter
    Konfiguration.** Ein Zeitstempel nach einem abgebrochenen Versuch hiesse „beschrieben,
    wartet auf Meldung", und der Node wartete nie, weil nichts bei ihm angekommen ist.

    `kind` ist das **Build-Ziel** des Boards (`esp32dev`, `m5stack-atom`) — dasselbe, unter
    dem seine Releases im Katalog stehen (WP-209). Bis dahin blieb `Node.kind` auf seinem
    Vorgabewert `esp32` stehen, während Releases ihr echtes Ziel trugen: **der Vergleich
    `FirmwareRelease.target == Node.kind` traf darum nie**, und die Oberfläche meldete „für
    den Typ esp32 ist noch keine Version verfügbar", egal wie viele im Katalog lagen.

    **`None` lässt den Wert stehen** — es gibt Aufrufer, die das Ziel nicht kennen (ein Node,
    der sich über MQTT selbst anmeldet), und ein Überschreiben mit einer Vermutung wäre
    schlimmer als der Altbestand.
    """
    node: Node | None = None
    if mac:
        node = await session.scalar(select(Node).where(Node.mac_address == mac))
    if node is None:
        node = await session.get(Node, node_id)
    if node is None:
        node = Node(id=node_id, name=name or node_id)
        session.add(node)
    if name:
        node.name = name
    if mac:
        node.mac_address = mac
    if kind:
        node.kind = kind
    if provisioned:
        node.provisioned_at = jetzt
    return node


async def vorhandene_kennung(session: AsyncSession, mac: str | None) -> str | None:
    """Die Kennung, unter der dieses Board dem Hub schon bekannt ist — oder `None`.

    **Umbenennen ist kein Teil des Einrichtens.** An einer Kennung hängen Messwerte, Aktoren
    und MQTT-Topics; sie unter laufenden Messreihen zu ändern, während der Node schon unter
    ihr redet, ergäbe zwei Wahrheiten. Am 2026-09-05 am Kabel genau so beobachtet: die
    Firmware nahm die neue Id an, die Datenbank behielt die alte, und die Antwort meldete
    Erfolg. Wer wirklich eine neue Kennung will, entfernt den Node zuerst.
    """
    if not mac:
        return None
    vorhanden = await session.scalar(select(Node).where(Node.mac_address == mac))
    return None if vorhanden is None else vorhanden.id


async def mark_node_seen(
    session: AsyncSession,
    *,
    node_id: str,
    jetzt: datetime,
    ip_address: str | None = None,
) -> None:
    """Hält fest, dass dieser Node gerade geliefert hat.

    **Ein Node, der Messwerte schickt, ist online — auch ohne Statusmeldung.** Über MQTT
    schreibt `devices/telemetry.py` den Zeitstempel aus dem `status`-Topic fort; der
    HTTPS-Weg (ADR-0026) hat kein solches Topic, und ohne diese Stelle stand ein Node auf
    `OFFLINE`, während er alle zehn Sekunden Werte lieferte (gefunden am 2026-09-06 an
    echter Hardware).

    **Das ist keine Anzeigefrage.** Eine Überwachung, die „offline" meldet, während Daten
    fliessen, ist wertlos — und ein echter Ausfall fiele danach nicht mehr auf, weil der
    Zustand ohnehin immer falsch ist. `sensor_stale` (Spec §37) hängt an derselben Zahl.

    **Ohne eigenen Commit.** Der Aufrufer schreibt seine Messwerte in derselben Transaktion;
    zwei Commits ergäben einen Zwischenzustand, in dem der Node als gesehen gilt und seine
    Werte noch nicht da sind.
    """
    node = await session.get(Node, node_id)
    if node is None:
        # Ein Token, das auf keinen Node zeigt, gibt es nicht — es sei denn, jemand loescht
        # den Node zwischen Tokenpruefung und Schreiben. Dann ist Schweigen richtig: die
        # Messwerte sind schon abgelehnt worden.
        return
    node.status = NodeStatus.ONLINE
    node.last_seen_at = jetzt
    if ip_address:
        node.ip_address = ip_address
