"""`core/seed.py` als eigener Prozess — nicht über `api.main` (Regression, WP-259).

**Warum ein Subprozess und kein In-Prozess-Test wie `test_all_orm_mappers_configure`
(`tests/test_health.py`).** Dieselbe Prüfung im laufenden Testprozess würde nichts
beweisen: praktisch jeder andere Test importiert über die `client`-Fixture zuerst
`api.main`, und das registriert `core.registry` — und damit jedes ORM-Modell — bereits,
bevor ein Seed-Test überhaupt läuft. Der reale Fehlerfall ist ein **frischer** Prozess,
der ausschliesslich `core.seed` importiert (`python -m core.seed`, so ruft
`scripts/install.sh` es auf) — ohne den Import-Graphen der übrigen Anwendung. Nur ein
echter Subprozess bildet das nach.

**Der Fehler, den dieser Test festhält:** `Grow.seed_identity` (WP-256) zeigt per
String-Relationship auf `seed_knowledge.models.SeedIdentity`. `core/seed.py` importierte
dieses Modul nie selbst und (anders als `api/main.py`, `core/backup.py`,
`scripts/backup_cli.py`) auch nicht `core.registry` — die erste Abfrage in einem frischen
`python -m core.seed`-Prozess scheiterte darum mit
`InvalidRequestError: ... failed to locate a name ('SeedIdentity')`, mitten in
„Stammdaten einspielen" bei einer echten Installation (`scripts/install.sh`).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_seed_module_configures_mappers_in_isolation() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import core.seed\nfrom sqlalchemy.orm import configure_mappers\nconfigure_mappers()",
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
