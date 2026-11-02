"""Energie: woher die Zahl kommt (WP-029a, Spec §39).

`device_output.energy_wh` gibt es seit 0001 und wird auch geschrieben — aber aus zwei
verschiedenen Quellen: aus der **gemessenen** Leistung, wenn das Gerät eine liefert, und
sonst linear geschätzt aus `rated_power_w`. Welche von beiden, war nicht ablesbar. Damit
vermischt „Total 1.93 kWh" (Spec §39) Messung und Schätzung, und für eine Kostenrechnung
ist das zu wenig: 30 EUR gemessen und 30 EUR geschätzt sind nicht dieselbe Aussage.

`energy_estimated` sagt es. Der Wert bezieht sich ausdrücklich auf `energy_wh` dieser
Zeile — also auf die Leistung, die **seit dem vorigen Punkt** anlag, denn daraus wird die
Energie gerechnet. Bestehende Zeilen bekommen `false`: sie sind aus einer Zeit, in der die
Unterscheidung nicht getroffen wurde, und `true` wäre eine Behauptung.

**Betriebsstunden brauchen eine eigene Spalte, und der erste Versuch war falsch.** Ich
hatte sie aus der Zahl der Stichproben gerechnet — Punkte mit `power = true` mal
Stichprobenabstand. Am laufenden Stack ergab das für eine Lampe **15,83 Betriebsstunden
an einem Tag, der erst 13,4 Stunden alt war**: geschrieben wird nämlich nicht nur im
festen Abstand, sondern auch bei jeder Änderung, und eine Lichtrampe erzeugt viele
Punkte. Eine plausibel aussehende falsche Zahl ist schlechter als keine. `on_seconds` hält
darum die Dauer des abgelaufenen Intervalls, falls das Gerät in diesem Intervall lief —
dieselbe Rechnung wie bei `energy_wh` und aus derselben Quelle.

**Kein Continuous Aggregate.** Der erste Entwurf hatte einen (`device_energy_1h`), nach
dem Vorbild von 0002. Er war ein Fehler, und zwar ein gefährlicher: eine Aggregation
materialisiert bis zu einem Wasserzeichen, und alles **davor** kommt danach aus der
Materialisierung und nicht aus den Rohdaten. Nachträglich eingefügte Zeilen sind damit
unsichtbar, bis der nächste Refresh läuft. Beim Prüfen am laufenden Stack habe ich
3.121 Wh eingefügt und **241 Wh** zurückbekommen — ein Faktor 13, und die Zahl sah
plausibel aus.

Gemessen lohnt die Verdichtung ausserdem nicht: bei **207.609 Zeilen** in `device_output`
kostet die Summe über einen ganzen Grow (vier Geräte, 90 Tage) **40 ms**. Sie läuft
höchstens einmal je Minute. 35 ms Ersparnis sind keine stille Falschaussage wert. Für
Messwerte ist die Rechnung eine andere (0002): ein Chart lädt 260.000 Rohwerte **je
Sensor**, und die Energie sind ein paar Zahlen.

Revision ID: 0008_energy
Revises: 0007_camera
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_energy"
down_revision: str | None = "0007_camera"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "device_output",
        sa.Column(
            "energy_estimated",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column("device_output", sa.Column("on_seconds", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("device_output", "on_seconds")
    op.drop_column("device_output", "energy_estimated")
