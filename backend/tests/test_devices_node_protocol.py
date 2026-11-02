"""Die aufgezeichneten Einrichtungsgespräche gegen den Python-Abspieler (WP-186b, ADR-0026).

**Warum es diese Datei neben `test_devices_node_setup.py` gibt.** Dort steht, was der
Abspieler kann — hier steht, dass er es **genauso** tut wie der zweite Abspieler, den
ADR-0026 dazustellt: der Browser des Kunden über Web Serial. Die Grammatik teilen beide über
`devices/node_protocol.py`; die Reihenfolge bleibt in beiden Code, und was sie
zusammenhält, ist `fixtures/node_setup_conversation.json`.

**Dieselbe Datei muss der TypeScript-Abspieler bestehen** (`frontend/tests/`, `node --test`).
Solange es ihn nicht gibt, hält dieser Test nur eine Seite fest — und das ist kein
gleichwertiger Ersatz, sondern die Vorbereitung. Der Nutzen entsteht mit dem zweiten
Abspieler; bis dahin ist es ein gewöhnlicher Golden-Test.

**Nicht hier: die beiden Gates gegen Firmware und TypeScript-Fassung.** Die stehen in
`scripts/node_protocol_check.py` und laufen **auf dem Host**, weil `docker compose run` nur
`backend/` einhängt — `firmware/` und `frontend/` sind im Container nicht da. Dieselbe
Aufteilung wie bei `scripts/compose_env_check.py`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from devices.node_protocol import expected_ack_verb
from devices.node_setup import NodeSetup
from devices.provisioning import BoardConsole

GESPRAECHE_DATEI = Path(__file__).parent / "fixtures" / "node_setup_conversation.json"


def _gespraeche() -> list[dict[str, Any]]:
    daten = json.loads(GESPRAECHE_DATEI.read_text(encoding="utf-8"))
    return list(daten["gespraeche"])


class _AufgezeichneteKonsole:
    """Spielt ein aufgezeichnetes Gespräch und **widerspricht bei jeder Abweichung**.

    Der Punkt ist nicht, Antworten zu liefern — das könnte auch eine Liste. Der Punkt ist,
    dass ein Abspieler, der die Befehle in anderer Reihenfolge oder in anderer Form schickt,
    hier scheitert und nicht stillschweigend etwas anderes prüft.
    """

    def __init__(self, exchanges: list[dict[str, Any]]) -> None:
        self._offen = list(exchanges)
        self._warteschlange: list[str] = []
        self.gesendet: list[str] = []

    async def read_line(self, timeout_s: float) -> str | None:
        # `None` heisst „nichts liegt an" — genau das erwartet `_drain`, damit die Leitung
        # als leer gilt. Eine Frist gibt es hier nicht: der Test soll nicht warten.
        if not self._warteschlange:
            return None
        return self._warteschlange.pop(0)

    async def write_line(self, line: str) -> None:
        assert self._offen, f"unerwarteter Befehl nach dem Ende des Gespraechs: {line!r}"
        naechster = self._offen.pop(0)
        assert line == naechster["send"], (
            f"Abweichung von der Aufzeichnung: erwartet {naechster['send']!r}, "
            f"geschickt {line!r}"
        )
        self.gesendet.append(line)
        self._warteschlange.extend(naechster["reply"])

    async def reset(self) -> None:
        return None

    @property
    def vollstaendig(self) -> bool:
        return not self._offen


@pytest.mark.parametrize(
    "gespraech",
    [g for g in _gespraeche() if "expect" in g],
    ids=lambda g: g["name"],
)
async def test_a_recorded_setup_conversation_is_reproduced_exactly(
    gespraech: dict[str, Any],
) -> None:
    konsole = _AufgezeichneteKonsole(gespraech["exchanges"])
    bericht = await NodeSetup(konsole).apply(dict(gespraech["values"]))

    erwartet = gespraech["expect"]
    # **Der Bericht zuerst, die Vollstaendigkeit danach.** Bricht der Bericht, sagt die
    # Meldung, *was* anders ist; bricht nur die Vollstaendigkeit, fehlt ein Befehl am Ende.
    assert bericht.applied == erwartet["applied"]
    assert bericht.errors == erwartet["errors"]
    assert bericht.missing == erwartet["missing"]
    assert bericht.problems == erwartet["problems"]
    assert bericht.saved is erwartet["saved"]
    assert konsole.vollstaendig, "das Gespraech ist nicht bis zum Ende gefuehrt worden"


async def test_unset_is_acknowledged_as_set() -> None:
    # **Ein Abspieler, der auf `OK unset` wartet, haengt bis zur Frist** und meldet danach
    # einen Node, der nicht antwortet — obwohl der Node korrekt quittiert hat. Deshalb steht
    # die Ausnahme in `node_protocol.py` und nicht in einem Kommentar.
    gespraech = next(g for g in _gespraeche() if "expect_unset_ack" in g)
    assert expected_ack_verb(gespraech["exchanges"][0]["send"]) == gespraech["expect_unset_ack"]

    konsole: BoardConsole = _AufgezeichneteKonsole(gespraech["exchanges"])
    antworten = await NodeSetup(konsole).command(gespraech["exchanges"][0]["send"])
    assert [a.kind for a in antworten] == ["value", "ok"]


def test_every_recorded_conversation_says_why_it_exists() -> None:
    # **Ein Fixture ohne Herkunft wird beim ersten Umbau geloescht**, weil niemand mehr
    # weiss, welchen Fehler es festhaelt. Die teuren Bugs kommen aus echten Datenmustern
    # (Leitlinie 11), und die Herkunft ist der einzige Beleg, dass es eines war.
    ohne_grund = [g["name"] for g in _gespraeche() if not g.get("_warum")]
    assert ohne_grund == [], f"Gespraeche ohne '_warum': {ohne_grund}"
