#!/usr/bin/env python3
"""Erzeugt `scripts/lib/systemd_unit.sh::motherplant_compose_unit_inhalt()` fuer alle vier
Kombinationen aus BACKEND_TARGET (dev/prod) und PUBLIC_HOSTNAME (gesetzt/leer) die
erwartete Unit — insbesondere `docker-compose.prod.yml` nur bei `BACKEND_TARGET=prod`
und `--profile tls` nur, wenn PUBLIC_HOSTNAME gesetzt ist (WP-277). Prueft ausserdem
`motherplant_edge_heal_unit_inhalt()` (WP-279, Kantenproxy einer Cloud-Maschine): die
Unit muss `scripts/instance.sh heilen` aufrufen, statt eine zweite Fassung derselben
Logik (Proxy hochfahren, in alle Instanznetze haengen) nachzubauen.

**Warum das kein pytest ist.** Die Funktion ist reines Bash, `docker compose run` haengt
nur `backend/` ein — ein Test im Container saehe `scripts/lib/systemd_unit.sh` gar nicht.
Auf dem Host wie `proxy_conf_check.py`, braucht nur `bash`.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
LIB = WURZEL / "scripts" / "lib" / "systemd_unit.sh"

# (BACKEND_TARGET, PUBLIC_HOSTNAME oder None) -> muss enthalten sein / darf nicht enthalten sein
FAELLE: tuple[tuple[str, str | None, bool, bool, bool], ...] = (
    # target, hostname, erwartet_prod_overlay, erwartet_tls_profil, stream_backend_port
    ("dev", None, False, False, False),
    ("prod", None, True, False, False),
    ("dev", "example.org", False, True, False),
    ("prod", "example.org", True, True, False),
    # WP-485: Live-Ansicht der Kamera an einem schon laufenden nginx auf dem Host —
    # STREAM_BACKEND_PORT muss docker-compose.edge-host.yml auch dann noch anhaengen,
    # wenn zugleich PUBLIC_HOSTNAME gesetzt ist (beide stehen bei so einer Anlage
    # zusammen in der .env, siehe docker-compose.edge-host.yml).
    ("prod", "example.org", True, True, True),
)


def erzeuge_unit(
    ziel: Path, target: str, hostname: str | None, stream_backend_port: bool = False
) -> str:
    (ziel / "docker").mkdir(parents=True, exist_ok=True)
    (ziel / "docker" / "docker-compose.yml").touch()
    (ziel / "docker" / "docker-compose.prod.yml").touch()
    (ziel / "docker" / "docker-compose.edge-host.yml").touch()
    env_zeilen = [f"BACKEND_TARGET={target}\n"]
    if hostname:
        env_zeilen.append(f"PUBLIC_HOSTNAME={hostname}\n")
    if stream_backend_port:
        env_zeilen.append("STREAM_BACKEND_PORT=3102\n")
    (ziel / ".env").write_text("".join(env_zeilen), encoding="utf-8")

    ergebnis = subprocess.run(
        ["bash", "-c", f"source {LIB} && motherplant_compose_unit_inhalt {ziel}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return ergebnis.stdout


def pruefe(
    target: str,
    hostname: str | None,
    prod_erwartet: bool,
    tls_erwartet: bool,
    stream_backend_port: bool = False,
) -> list[str]:
    befunde: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        inhalt = erzeuge_unit(Path(tmp), target, hostname, stream_backend_port)

    label = (
        f"BACKEND_TARGET={target} PUBLIC_HOSTNAME={hostname or '(leer)'} "
        f"STREAM_BACKEND_PORT={'gesetzt' if stream_backend_port else '(leer)'}"
    )

    hat_prod = "docker-compose.prod.yml" in inhalt
    if hat_prod != prod_erwartet:
        befunde.append(
            f"{label}: docker-compose.prod.yml {'fehlt' if prod_erwartet else 'ist unerwartet enthalten'}."
        )

    hat_tls = "--profile tls" in inhalt
    if hat_tls != tls_erwartet:
        befunde.append(
            f"{label}: --profile tls {'fehlt' if tls_erwartet else 'ist unerwartet enthalten'}."
        )

    hat_edge_host = "docker-compose.edge-host.yml" in inhalt
    if hat_edge_host != stream_backend_port:
        befunde.append(
            f"{label}: docker-compose.edge-host.yml "
            f"{'fehlt' if stream_backend_port else 'ist unerwartet enthalten'}."
        )

    for pflicht in ("[Unit]", "[Service]", "[Install]", "ExecStart=", "ExecStop=", "WantedBy="):
        if pflicht not in inhalt:
            befunde.append(f"{label}: '{pflicht}' fehlt in der erzeugten Unit.")

    # **Die Wiederholung nach einem Fehlstart** (WP-459). Sie ist der Grund, warum der
    # Stack einen Reboot ueberlebt, bei dem Docker vor dem Netz startet — und damit
    # genau die Sorte Zeile, die beim naechsten Umbau still verschwindet, ohne dass
    # etwas rot wird. Das Startlimit muss mit, sonst gibt systemd vor dem Netz auf.
    for pflicht in ("Restart=on-failure", "RestartSec=", "StartLimitIntervalSec=0"):
        if pflicht not in inhalt:
            befunde.append(f"{label}: '{pflicht}' fehlt — der Stack bliebe nach einem Reboot unten.")

    return befunde


def pruefe_edge_heal() -> list[str]:
    befunde: list[str] = []
    ergebnis = subprocess.run(
        ["bash", "-c", f"source {LIB} && motherplant_edge_heal_unit_inhalt /opt/motherplant"],
        capture_output=True,
        text=True,
        check=True,
    )
    inhalt = ergebnis.stdout

    if "scripts/instance.sh heilen" not in inhalt:
        befunde.append(
            "motherplant_edge_heal_unit_inhalt: ruft nicht 'scripts/instance.sh heilen' auf — "
            "ohne das haengt der Proxy nach einem Neustart in keinem Instanznetz (WP-279)."
        )

    for pflicht in ("[Unit]", "[Service]", "[Install]", "ExecStart=", "WantedBy="):
        if pflicht not in inhalt:
            befunde.append(f"motherplant_edge_heal_unit_inhalt: '{pflicht}' fehlt in der erzeugten Unit.")

    return befunde


def main() -> int:
    if not LIB.is_file():
        print(f"systemd_unit_check: {LIB.relative_to(WURZEL)} fehlt.", file=sys.stderr)
        return 1

    befunde = [
        befund
        for target, hostname, prod_erwartet, tls_erwartet, stream_backend_port in FAELLE
        for befund in pruefe(target, hostname, prod_erwartet, tls_erwartet, stream_backend_port)
    ]
    befunde += pruefe_edge_heal()

    if befunde:
        print(f"systemd_unit_check: {len(befunde)} Befund(e)\n", file=sys.stderr)
        for befund in befunde:
            print(f"  · {befund}\n", file=sys.stderr)
        return 1

    print(
        f"systemd_unit_check: {len(FAELLE)} Kombinationen aus Ziel/TLS liefern die erwartete "
        "Unit, Kantenproxy-Heal-Unit ruft instance.sh heilen auf."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
