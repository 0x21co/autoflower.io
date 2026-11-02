#!/usr/bin/env python3
"""Stehen die Broker-Grenzen noch in mosquitto.conf, und mit einem brauchbaren Wert?

**Der Anlass:** das Review vom 2026-09-08 (S6/S7) fand `docker/mosquitto/
mosquitto.conf` ohne jede Payload-, Connection-, Inflight- oder Queue-Grenze — ein
Client konnte beliebig grosse Nachrichten schicken und beliebig viele Verbindungen
oeffnen. Die Zeilen sind ergaenzt; dieser Check haelt fest, dass sie es bleiben.

**Warum das kein pytest ist.** `docker compose run` haengt nur `backend/` ein
(docs/STATUS.md); ein Test im Container saehe `docker/mosquitto/mosquitto.conf` gar
nicht — er wuerde sich selbst ueberspringen und gruen dastehen. Also auf dem Host, wie
`compose_env_check.py`.

**Warum ein Mindestwert und nicht nur "kommt die Zeile vor".** Eine Grenze, die jemand
auf einen praktisch unbegrenzten Wert hochsetzt, um einen Fehler wegzubekommen, sieht
im Diff aus wie eine bestehende Zeile — ohne eine Obergrenze im Check faellt das nicht
auf.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
KONFIGURATION = WURZEL / "docker" / "mosquitto" / "mosquitto.conf"

# name -> (kleinster erlaubter Wert, groesster erlaubter Wert)
GRENZEN: dict[str, tuple[int, int]] = {
    # 1024 Byte deckt die Firmware (MQTT_MAX_PACKET_SIZE), 8 KiB ist die bewusste
    # Reserve. Alles ueber ein paar hundert KiB waere keine Grenze mehr.
    "max_packet_size": (1024, 262_144),
    "max_connections": (1, 10_000),
    "max_inflight_messages": (1, 1_000),
    "max_queued_messages": (1, 100_000),
    "max_queued_bytes": (1024, 100 * 1024 * 1024),
}


def main() -> int:
    if not KONFIGURATION.is_file():
        print(f"mosquitto_conf_check: {KONFIGURATION} fehlt.", file=sys.stderr)
        return 1

    text = KONFIGURATION.read_text(encoding="utf-8")
    befunde: list[str] = []

    for name, (mindestens, hoechstens) in GRENZEN.items():
        treffer = re.search(rf"^{re.escape(name)}\s+(\d+)\s*$", text, re.M)
        if treffer is None:
            befunde.append(
                f"{name} steht nicht (mehr) in {KONFIGURATION.relative_to(WURZEL)}. "
                f"Ohne diese Zeile ist die Grenze aus dem Review vom 2026-09-08 (S6/S7) "
                f"wieder offen."
            )
            continue
        wert = int(treffer.group(1))
        if not (mindestens <= wert <= hoechstens):
            befunde.append(
                f"{name} steht auf {wert}, erwartet zwischen {mindestens} und "
                f"{hoechstens}. Ein Wert ausserhalb dieses Fensters ist entweder keine "
                f"Grenze mehr oder bricht legitime Nodes."
            )

    if befunde:
        print(f"mosquitto_conf_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(f"mosquitto_conf_check: {len(GRENZEN)} Broker-Grenzen stehen wie erwartet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
