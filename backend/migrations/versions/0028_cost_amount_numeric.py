"""Kostenbeträge als `numeric(12,2)` statt `double precision` (Review P2-2).

**Binäres Gleitkomma kann 0,1 nicht darstellen.** Über eine Summe vieler Posten driftet
das Ergebnis. Der Fehler ist klein und verschwindet beim Runden auf zwei Stellen — aber
diese Beträge stehen im Report (§41), im Export (§64) und im Vergleich zweier Grows (§42),
und „die Summe der Posten ist nicht die angezeigte Summe" ist eine Frage, die niemand
beantworten kann.

**Nur `amount`.** `quantity` bleibt `double precision`: 81,2 l Wasser sind eine Messung und
kein Betrag. `grow.electricity_price_per_kwh` bleibt ebenfalls, denn die Stromkosten sind
`kWh × Preis` und die kWh sind gemessen — kaufmännische Genauigkeit darauf wäre eine
Behauptung über den Zähler. Wo eine gerechnete Zahl zu einer Summe von Beträgen addiert
wird, legt `analytics.costs.as_money` sie vorher auf Cent fest.

**Bestehende Daten:** `USING round(amount::numeric, 2)`. Ein Betrag, der als
`43.399999999999999` in der Tabelle steht, wird zu `43.40` — also zu dem, was jemand
eingegeben und was die Oberfläche seit jeher angezeigt hat. Es gibt keinen Fall, in dem
mehr als zwei Nachkommastellen eine Bedeutung hatten: die API nimmt Beträge in der Währung
der Installation entgegen, und die hat Cent.

Der Rückweg ist verlustfrei — `numeric` passt in `double precision`, solange die Beträge
klein sind, und für zwölf Stellen gilt das.

Revision ID: 0025_cost_amount_numeric
Revises: 0024_measurement_grow_time_index
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_cost_amount_numeric"
down_revision: str | None = "0027_measurement_grow_time_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "cost_entry",
        "amount",
        existing_type=sa.Float(),
        type_=sa.Numeric(12, 2),
        existing_nullable=False,
        postgresql_using="round(amount::numeric, 2)",
    )


def downgrade() -> None:
    op.alter_column(
        "cost_entry",
        "amount",
        existing_type=sa.Numeric(12, 2),
        type_=sa.Float(),
        existing_nullable=False,
    )
