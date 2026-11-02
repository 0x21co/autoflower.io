"""Broker-Konto je Node (WP-213, ADR-0028).

Alle Nodes einer Instanz teilten bisher `MQTT_PASSWORD`. Ein uebernommener Node konnte
damit die Topics jedes anderen lesen **und beschreiben** — und Messwerte sind die Eingabe
der Regelung und der Safety Policy Engine.

Die Spalte traegt denselben Klartext wie `token_hash`, im Hash-Format des Brokers: aus
`token_hash` ist er nicht ableitbar, und der Klartext existiert nur im Moment der
Erzeugung (ADR-0008).

**Nullable, und das bleibt so.** Ein Node ohne Hash hat kein eigenes Konto und laeuft
ueber das gemeinsame weiter, bis sein Token erneuert wird. Erst verteilen, dann umstellen —
dieselbe Reihenfolge wie bei der TLS-Umstellung (WP-038c1).

Revision ID: 0043_node_broker_konto
Revises: 0042_image_capture_id
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0043_node_broker_konto"
down_revision: str | None = "0042_image_capture_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("node", sa.Column("mqtt_password_hash", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("node", "mqtt_password_hash")
