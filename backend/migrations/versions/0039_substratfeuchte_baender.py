"""Substratfeuchte-Zielbereiche in laufende Phasen nachtragen (WP-165).

**WP-162 hat die Bänder in die Vorlagen geschrieben und keine laufende Anlage erreicht.**
`core.seed.seed_phase_templates` ist idempotent über `key` **und** `version` — ein
vorhandenes Template wird nicht überschrieben, auch nicht mit denselben Zahlen. Die
geänderte YAML-Datei behielt Version 1, also übersprang der Seed sie bei jedem Update
weiter. Wer seinen Grow vorher angelegt hatte, bekam die Bänder nie zu sehen: der
Substratfeuchte-Sensor lieferte, und die Plattform hatte dazu keine Aussage — keine
Bewertung, keinen Alarm, keinen Insight, keine Empfehlung.

Die Vorlage bekommt dafür Version 2 (`grow/templates/*.yaml`), damit ein **neuer** Grow
die Bänder mitzieht. Diese Migration schliesst die andere Hälfte: die Phasen, die in
einem **bestehenden** Grow schon liegen.

**Die Zahlen stehen hier ausgeschrieben, nicht aus der YAML gelesen.** Eine Migration
beschreibt eine Änderung an einem bestimmten Tag; läse sie die Vorlage, änderte sich
rückwirkend, was sie getan hat.

**Abgeschlossene Phasen bleiben unberührt** (`ended_at IS NULL`). Einem beendeten
Abschnitt nachträglich einen Zielbereich zu geben, hiesse, seine Beurteilung zu ändern —
und ein Grow-Report soll sagen, wogegen tatsächlich gemessen wurde.

Revision ID: 0039_substratfeuchte_baender
Revises: 0038_recommendation_erklaerung
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039_substratfeuchte_baender"
down_revision: str | None = "0038_recommendation_erklaerung"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


BAENDER: dict[str, dict[str, float]] = {
    "germination": {"min": 55.0, "target": 65.0, "max": 75.0},
    "seedling": {"min": 45.0, "target": 57.0, "max": 70.0},
    "vegetative_early": {"min": 40.0, "target": 55.0, "max": 70.0},
    "vegetative_late": {"min": 35.0, "target": 50.0, "max": 65.0},
    "stretch": {"min": 35.0, "target": 50.0, "max": 65.0},
    "flowering": {"min": 35.0, "target": 48.0, "max": 62.0},
    "late_flowering": {"min": 30.0, "target": 45.0, "max": 60.0},
}
"""Aus `grow/templates/*.yaml`, Stand WP-162.

**Absichtlich breit.** Die Prozentzahl eines kapazitiven Sensors ist keine physikalische
Grösse, sondern eine Lage zwischen zwei selbst gemessenen Stützstellen (0 % = Luft,
100 % = freies Wasser). Zwei Sensoren, zwei Substrate oder zwei Topfgrössen liefern bei
gleichem Zustand verschiedene Zahlen — ein enges Band wäre eine Genauigkeit, die es nicht
gibt.

**Trocknung und Fermentation stehen bewusst nicht in dieser Liste**: dort steht keine
Pflanze mehr im Topf, und ein Zielbereich ohne Gegenstand wäre ein Alarm ohne Anlass.
"""


def upgrade() -> None:
    verbindung = op.get_bind()
    # **Gebundene Parameter, kein `exec_driver_sql`.** Die Migrationen laufen über
    # asyncpg (`migrations/env.py`); dessen Platzhalter sind `$1`, nicht `%(name)s`.
    # `sa.text` lässt SQLAlchemy das übersetzen.
    #
    # `jsonb_set` mit `create_if_missing = true` und die Bedingung darunter: ein bereits
    # vorhandenes Band bleibt, wie es ist. Wer seine Werte selbst eingestellt hat, soll
    # sie nicht durch ein Update verlieren.
    anweisung = sa.text(
        "UPDATE grow_phase "
        "SET targets = jsonb_set(targets, '{substrate_moisture}', CAST(:band AS jsonb), true) "
        "WHERE template_key = :key "
        "  AND ended_at IS NULL "
        "  AND targets -> 'substrate_moisture' IS NULL"
    )
    for template_key, band in BAENDER.items():
        verbindung.execute(anweisung, {"band": json.dumps(band), "key": template_key})


def downgrade() -> None:
    """Bewusst wirkungslos.

    Die Bänder wieder zu entfernen, träfe nicht nur die hier eingetragenen: nach einem
    Auf- und Abstieg wäre auch ein selbst eingestelltes Band verschwunden. Ein
    Zielbereich zu viel ist harmloser als ein gelöschter.
    """
