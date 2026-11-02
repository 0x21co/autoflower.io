#!/usr/bin/env python3
"""Stehen die Verbindungslimits je Kundeninstanz noch in **beiden** Proxy-Vorlagen?

**Der Anlass:** das Review vom 2026-09-08 (S6) fand, dass `limit_req` an der
Kante zwar die Rate begrenzt, aber nicht die Zahl gleichzeitig offener Verbindungen —
ein Client, der viele WebSockets oder lang laufende Anfragen (Bildauswertung,
`proxy_read_timeout 300s`) gleichzeitig offen haelt, umgeht das vollstaendig. Ergaenzt
wurden `limit_conn`-Zonen je IP und je Instanz.

**Zwei Vorlagen, nicht eine** — und genau das ist die Falle, die dieser Check auch
abdeckt. `docker/proxy/site.conf.template` bedient die containerisierte Kante
(`kante=container`, ADR-0025/WP-184), `docker/proxy/site-host.conf.template` eine
Maschine, auf der schon ein System-nginx laeuft (`kante=host`, WP-190) — genau der Fall
von `site-001`. Beim ersten Ausrollen dieses Fixes auf `site-001` (2026-09-08) landeten
die neuen Zeilen nur in der ersten Vorlage; die tatsaechlich deployte Konfiguration
(System-nginx) blieb unveraendert, und das fiel erst beim Nachmessen nach dem Deploy
auf, nicht beim Schreiben. Dieser Check prueft seitdem beide Dateien.

**Warum das kein pytest ist.** `docker compose run` haengt nur `backend/` ein
(docs/STATUS.md); ein Test im Container saehe die Vorlagen unter `docker/proxy/` gar
nicht. Also auf dem Host, wie `mosquitto_conf_check.py`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
VORLAGEN: tuple[Path, ...] = (
    WURZEL / "docker" / "proxy" / "site.conf.template",
    WURZEL / "docker" / "proxy" / "site-host.conf.template",
)

# name -> (kleinster erlaubter Wert, groesster erlaubter Wert)
GRENZEN: dict[str, tuple[int, int]] = {
    "__ZONE___conn_ip": (1, 1_000),
    "__ZONE___conn_alle": (1, 10_000),
}


def pruefe(vorlage: Path) -> list[str]:
    if not vorlage.is_file():
        return [f"{vorlage.relative_to(WURZEL)} fehlt."]

    text = vorlage.read_text(encoding="utf-8")
    befunde: list[str] = []

    for zone, (mindestens, hoechstens) in GRENZEN.items():
        # `limit_conn_zone ... zone=<name>:10m;` muss vorhanden sein.
        if not re.search(rf"limit_conn_zone\s+\S+\s+zone={re.escape(zone)}:", text):
            befunde.append(f"{vorlage.name}: limit_conn_zone fuer '{zone}' fehlt.")
            continue
        # `limit_conn <name> <zahl>;` mit einem Wert im Fenster.
        treffer = re.search(rf"limit_conn\s+{re.escape(zone)}\s+(\d+)\s*;", text)
        if treffer is None:
            befunde.append(f"{vorlage.name}: limit_conn fuer '{zone}' fehlt.")
            continue
        wert = int(treffer.group(1))
        if not (mindestens <= wert <= hoechstens):
            befunde.append(
                f"{vorlage.name}: limit_conn '{zone}' steht auf {wert}, erwartet "
                f"zwischen {mindestens} und {hoechstens}."
            )

    return befunde


def main() -> int:
    befunde = [befund for vorlage in VORLAGEN for befund in pruefe(vorlage)]

    if befunde:
        print(f"proxy_conf_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(
        f"proxy_conf_check: {len(GRENZEN)} Verbindungslimits stehen in beiden "
        f"Vorlagen wie erwartet."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
