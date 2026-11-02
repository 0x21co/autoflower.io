"""Zugangsdaten je Node am Broker — Format und ACL (WP-213, ADR-0028)."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import create_app
from core.config import Settings
from core.database import Database
from devices.mqtt_auth import (
    MOSQUITTO_RUNDEN,
    NodeZugang,
    acldatei,
    mosquitto_hash,
    passwortdatei,
)

# **Der Vektor stammt aus `mosquitto_passwd` selbst**, aus `eclipse-mosquitto:2.0.20`:
#
#     mosquitto_passwd -c -b /tmp/p testnode geheim123
#
# Er ist der Beleg, dass hier kein selbstbezüglicher Vergleich steht — ein Test, der den
# Hash mit derselben Funktion erzeugt, die er prüft, garantiert nichts.
ECHTE_ZEILE = (
    "$7$101$jFqMszvfPC52GALp$fQFsshVuJ+cI7oaPQG6noWg4c8x/1h8s++6B12/5N7f"
    "rhRGRSvdfnD9KS7zGTdsrOE/1xG2BYqgD03oGyF/+mg=="
)


def test_der_hash_stimmt_mit_mosquitto_passwd_ueberein() -> None:
    salz = base64.b64decode(ECHTE_ZEILE.split("$")[3])
    assert mosquitto_hash("geheim123", salz=salz) == ECHTE_ZEILE


def test_jeder_aufruf_bekommt_ein_eigenes_salz() -> None:
    """Zwei Nodes mit demselben Token dürfen nicht denselben Hash haben.

    Sonst verrät die Datei, welche Konten dasselbe Geheimnis benutzen — und bei einem
    Diebstahl der Datei ist das der erste Hinweis, an dem ein Angreifer ansetzt.
    """
    assert mosquitto_hash("gleiches-token") != mosquitto_hash("gleiches-token")


def test_die_rundenzahl_bleibt_die_von_mosquitto() -> None:
    """**Kein Spielraum nach oben.** Eine eigene Zahl wäre mit einer von Hand erzeugten
    Zeile nicht mehr kompatibel, und der Hash wird bei jedem Verbindungsaufbau geprüft."""
    assert MOSQUITTO_RUNDEN == 101
    assert mosquitto_hash("x").split("$")[2] == "101"


def test_ein_leeres_passwort_wird_abgewiesen() -> None:
    """Ein leerer Eintrag in der Passwortdatei ist ein Konto ohne Geheimnis."""
    with pytest.raises(ValueError):
        mosquitto_hash("")


def test_die_bruecke_steht_in_der_passwortdatei() -> None:
    """Ohne den Dienstbenutzer wäre die Brücke nach dem ersten Neuladen ausgeschlossen —
    und die Anlage bekäme keinen Messwert mehr, während jeder Node meldet, er sende."""
    text = passwortdatei(
        dienst="motherplant",
        dienst_hash="$7$101$a$b",
        nodes=[NodeZugang(node_id="node-b", hash="$7$101$c$d")],
    )
    assert "motherplant:$7$101$a$b" in text
    assert "node-b:$7$101$c$d" in text


def test_die_nodes_stehen_in_stabiler_reihenfolge() -> None:
    """Sonst unterscheidet sich die Datei bei jedem Schreiben, der Broker liest jedes Mal
    neu, und jeder Node verliert dabei seine Verbindung."""
    nodes = [
        NodeZugang(node_id="node-c", hash="$7$101$x$y"),
        NodeZugang(node_id="node-a", hash="$7$101$x$y"),
    ]
    assert passwortdatei(dienst=None, dienst_hash=None, nodes=nodes) == passwortdatei(
        dienst=None, dienst_hash=None, nodes=list(reversed(nodes))
    )


def test_die_acl_beschraenkt_einen_node_auf_seinen_zweig() -> None:
    text = acldatei(dienst="motherplant")
    assert "pattern write grow/+/node/%u/#" in text
    assert "topic read grow/+/hub/#" in text
    # Der Dienst darf alles, ein Node nicht.
    assert "user motherplant\ntopic readwrite #" in text
    # **Kein Fremdzugriff über eine zu weite Regel.** Ein `pattern readwrite #` wäre die
    # naheliegende Zeile, die die ganze Datei wertlos macht.
    assert "pattern readwrite #" not in text
    assert "pattern write grow/+/node/+" not in text


def test_der_dienst_darf_sys_lesen() -> None:
    """**`#` deckt `$SYS` nicht ab.** Topics mit `$` am Anfang sind von Wildcards
    ausgenommen — und der Healthcheck des Brokers abonniert `$SYS/broker/uptime`. Ohne
    diese Zeile gilt der Container als krank, Compose startet ihn neu, und im Log steht ein
    Berechtigungsfehler, den niemand mit der ACL verbindet."""
    assert "topic read $SYS/#" in acldatei(dienst="motherplant")


def test_ohne_dienst_steht_keine_leere_userzeile_drin() -> None:
    """Ein `user` ohne Namen ist für Mosquitto ein Syntaxfehler — und ein Broker, der wegen
    der ACL nicht startet, ist ein Ausfall aus Vorsicht."""
    text = acldatei(dienst=None)
    assert "user " not in text
    assert "pattern write grow/+/node/%u/#" in text


# ── Die Dateien entstehen aus der Datenbank (WP-213, ADR-0028) ──────────────────────


@pytest.fixture
async def broker_client(
    settings: Settings, clean_database: Database, tmp_path: Path
) -> AsyncIterator[tuple[AsyncClient, Path]]:
    """Eine App, die die Broker-Dateien schreibt — die Cloud-Einstellung.

    **`Settings` ist eingefroren**, also eine Kopie und eine eigene App. Das ist dasselbe
    Muster wie bei `locked_client` in `test_api_ingest.py` und es ist das richtige: eine
    Einstellung, die ein Test zur Laufzeit umbiegt, gilt auch fuer den naechsten.
    """
    ziel = tmp_path / "auth"
    mit_dateien = settings.model_copy(
        update={"mqtt_auth_dir": ziel, "mqtt_username": "motherplant", "mqtt_password": "geheim"}
    )
    application = create_app(
        mit_dateien, database=Database(mit_dateien, engine=clean_database.engine)
    )
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http_client,
        application.router.lifespan_context(application),
    ):
        yield http_client, ziel


async def test_ein_neues_token_legt_ein_broker_konto_an(
    broker_client: tuple[AsyncClient, Path], committed_session: AsyncSession
) -> None:
    """`POST /nodes/{id}/token` ist der **einzige** Moment, in dem ein Broker-Konto
    entstehen kann — danach existiert der Klartext nicht mehr (ADR-0008)."""
    from devices.models import Node

    client, ziel = broker_client
    node = Node(id="node-broker", name="Broker-Node")
    committed_session.add(node)
    await committed_session.commit()

    antwort = await client.post("/api/v1/nodes/node-broker/token")
    assert antwort.status_code == 201, antwort.text
    token = antwort.json()["token"]

    await committed_session.refresh(node)
    assert node.mqtt_password_hash is not None
    # **Der Hash passt zum ausgegebenen Token** — sonst haette der Node ein Geheimnis, das
    # der Broker nicht kennt, und laege auf einer Abweisung, die niemandem auffaellt.
    salz = base64.b64decode(node.mqtt_password_hash.split("$")[3])
    assert mosquitto_hash(token, salz=salz) == node.mqtt_password_hash

    passwd = (ziel / "passwd").read_text()
    assert f"node-broker:{node.mqtt_password_hash}" in passwd
    # Der Dienst steht daneben, sonst waere die Bruecke ausgeschlossen.
    assert "motherplant:$7$" in passwd
    assert (ziel / "acl").read_text().count("pattern write grow/+/node/%u/#") == 1


async def test_das_entziehen_nimmt_beide_derivate_mit(
    broker_client: tuple[AsyncClient, Path], committed_session: AsyncSession
) -> None:
    """Ein Node, dessen Token entzogen ist und dessen Broker-Konto weiterlebt, koennte
    weiter einspeisen — der Zustand, den niemand sieht."""
    from devices.models import Node

    client, ziel = broker_client
    committed_session.add(Node(id="node-weg", name="Weg"))
    await committed_session.commit()

    assert (await client.post("/api/v1/nodes/node-weg/token")).status_code == 201
    assert "node-weg:" in (ziel / "passwd").read_text()

    assert (await client.delete("/api/v1/nodes/node-weg/token")).status_code == 204
    node = await committed_session.get(Node, "node-weg")
    assert node is not None
    await committed_session.refresh(node)
    assert node.token_hash is None
    assert node.mqtt_password_hash is None
    assert "node-weg:" not in (ziel / "passwd").read_text()


async def test_das_loeschen_eines_nodes_nimmt_sein_brokerkonto_mit(
    broker_client: tuple[AsyncClient, Path], committed_session: AsyncSession
) -> None:
    """**Der Fund hinter WP-311c.** `DELETE /nodes/{id}` löschte bisher nur die
    Datenbankzeile — das Broker-Konto blieb bestehen. Ein Node, der aus Sicht der
    Datenbank nur offline war, aber physisch noch lief (Board eingesteckt, Sensor
    abgebaut), veröffentlichte seinen nächsten Heartbeat trotzdem mit gültigen
    Zugangsdaten — `devices/telemetry.py` trug ihn augenblicklich wieder ein, mit
    derselben Kennung. Auf einer Produktivanlage sah das aus wie ein Node, der partout
    nicht löschbar ist."""
    from devices.models import Node

    client, ziel = broker_client
    committed_session.add(Node(id="node-weg-mit-konto", name="Weg"))
    await committed_session.commit()

    assert (await client.post("/api/v1/nodes/node-weg-mit-konto/token")).status_code == 201
    assert "node-weg-mit-konto:" in (ziel / "passwd").read_text()

    assert (await client.delete("/api/v1/nodes/node-weg-mit-konto")).status_code == 204
    assert "node-weg-mit-konto:" not in (ziel / "passwd").read_text()


async def test_ohne_verzeichnis_wird_nichts_geschrieben(
    client: AsyncClient, committed_session: AsyncSession, tmp_path: Path
) -> None:
    """Der Normalfall einer Box im Heimnetz (ADR-0001) — und **kein Fehler**: dort ist der
    Broker nicht oeffentlich, und eine Datei je Node waere Zeremonie.

    Der Hash entsteht trotzdem: er kostet nichts, und ohne ihn muesste beim Einschalten der
    Dateien jedes Token neu erzeugt werden.
    """
    from devices.models import Node

    committed_session.add(Node(id="node-heim", name="Heim"))
    await committed_session.commit()

    antwort = await client.post("/api/v1/nodes/node-heim/token")
    assert antwort.status_code == 201, antwort.text
    node = await committed_session.get(Node, "node-heim")
    assert node is not None
    await committed_session.refresh(node)
    assert node.mqtt_password_hash is not None
    assert not list(tmp_path.glob("**/passwd"))


# ── /health zaehlt nur Nodes, die ueberhaupt je ein Token hatten ────────────────────
#
# **Direkt gegen `_broker_konten`, nicht ueber `GET /health`.** Der volle Endpunkt
# braucht einen verbundenen MQTT-Client (`_mqtt_health` gibt ohne ihn "nicht
# verbunden" zurueck, bevor es zur Kontenzaehlung kommt) — dafuer bräuchte es einen
# echten Broker im Test. Was hier zählt, ist die Zaehlung selbst; ein Stub mit nur
# `settings` und `database` reicht dafuer, dasselbe Muster wie `_Stub` in
# `test_mqtt_tls.py`.


class _KontenStub:
    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database


async def test_ein_node_ohne_token_zaehlt_nicht_mit(
    settings: Settings, clean_database: Database, committed_session: AsyncSession, tmp_path: Path
) -> None:
    """**Gefunden am 2026-09-08 an `node-01`:** ein reiner Simulations-Node fuer zwei
    Aktoren, der nie ein Token bekommen hat — MQTT spricht er nie, egal wie sein
    Broker-Konto steht. Vor dem Fix zaehlte `/health` ihn trotzdem in "alle" mit und
    behauptete, er laufe "noch ueber das gemeinsame Konto"."""
    from api.v1.health import _broker_konten
    from devices.models import Node

    # Nie ein Token bekommen — wie node-01: ein Aktor-Host ohne eigene Verbindung.
    committed_session.add(Node(id="node-nur-aktor", name="Nur ein Aktor-Host"))
    await committed_session.commit()

    mit_verzeichnis = settings.model_copy(update={"mqtt_auth_dir": tmp_path})
    stub = _KontenStub(mit_verzeichnis, clean_database)
    detail = await _broker_konten(stub)  # type: ignore[arg-type]
    assert detail == "Zugangsdaten je Node aktiv, noch kein Node angemeldet"


async def test_ein_angemeldeter_node_ohne_broker_konto_zaehlt_weiterhin(
    settings: Settings, clean_database: Database, committed_session: AsyncSession, tmp_path: Path
) -> None:
    """Ein Node mit Token, aber (noch) ohne Broker-Konto, gehoert weiterhin in die
    Zaehlung — das ist genau der Fall, den WP-213 sichtbar machen soll. Nur der Node
    ohne jedes Token faellt raus."""
    from api.v1.health import _broker_konten
    from devices.models import Node

    committed_session.add(Node(id="node-nur-aktor", name="Nur ein Aktor-Host"))
    committed_session.add(Node(id="node-mit-token", name="Hat ein Token", token_hash="x"))
    await committed_session.commit()

    mit_verzeichnis = settings.model_copy(update={"mqtt_auth_dir": tmp_path})
    stub = _KontenStub(mit_verzeichnis, clean_database)
    detail = await _broker_konten(stub)  # type: ignore[arg-type]
    assert detail == (
        "0 von 1 Nodes mit eigenem Broker-Konto — "
        "1 laufen noch ueber das gemeinsame (Token neu erzeugen)"
    )


async def test_ein_camera_edge_node_zaehlt_nicht_mit(
    settings: Settings, clean_database: Database, committed_session: AsyncSession, tmp_path: Path
) -> None:
    """**Gefunden am 2026-09-08 an `edge-zelt-01`:** `edge/camera-node` spricht
    ausschliesslich HTTPS mit seinem eigenen Node-Token — es gibt in seiner
    Konfiguration kein `mqtt.user`/`mqtt.password`. Ein Camera-Edge-Node hat also sein
    eigenes Zugangsmittel, nur eben nicht ueber MQTT, und kann strukturell nie ein
    Broker-Konto bekommen. Ein Token allein (wie bei einem gewoehnlichen Node) reicht
    hier nicht, um mitgezaehlt zu werden."""
    from api.v1.edge_cameras import EDGE_KIND
    from api.v1.health import _broker_konten
    from devices.models import Node

    committed_session.add(Node(id="edge-zelt-01", name="Kamera-Pi", kind=EDGE_KIND, token_hash="x"))
    committed_session.add(Node(id="node-mit-token", name="Hat ein Token", token_hash="x"))
    await committed_session.commit()

    mit_verzeichnis = settings.model_copy(update={"mqtt_auth_dir": tmp_path})
    stub = _KontenStub(mit_verzeichnis, clean_database)
    detail = await _broker_konten(stub)  # type: ignore[arg-type]
    assert detail == (
        "0 von 1 Nodes mit eigenem Broker-Konto — "
        "1 laufen noch ueber das gemeinsame (Token neu erzeugen)"
    )
