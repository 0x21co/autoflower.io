"""`devices/firmware_publish.py` als eigener Prozess — nicht über `api.main` (Regression).

Dasselbe Muster wie `tests/test_seed.py` (WP-259) und derselbe Grund für den Subprozess:
jeder Test, der über die `client`-Fixture zuerst `api.main` importiert, registriert
`core.registry` — und damit jedes ORM-Modell — bereits, bevor dieser Test läuft. Der
reale Fehlerfall ist ein **frischer** Prozess, der ausschliesslich `devices.firmware_publish`
importiert (`python -m devices.firmware_publish`, so ruft `instance.sh anlegen` es auf).

**Der Fehler, den dieser Test festhält:** `Grow.seed_identity` (WP-256) zeigt per
String-Relationship auf `seed_knowledge.models.SeedIdentity`. `devices/firmware_publish.py`
pflegte eine eigene, von Hand aufgezählte Liste von Modellmodulen (derselbe Grund, aus
dem `core/seed.py` vor WP-259 scheiterte) und wurde beim Hinzufügen von
`seed_knowledge.models` nicht mitgezogen — die erste Abfrage in einem frischen
`python -m devices.firmware_publish`-Prozess scheiterte darum mit
`InvalidRequestError: ... failed to locate a name ('SeedIdentity')`, mitten in
„Firmware in den Katalog legen" bei einer echten Instanzanlage (`instance.sh anlegen`,
gefunden am 2026-09-10 auf `site-001`).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_firmware_publish_module_configures_mappers_in_isolation() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import devices.firmware_publish\n"
            "from sqlalchemy.orm import configure_mappers\n"
            "configure_mappers()",
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
