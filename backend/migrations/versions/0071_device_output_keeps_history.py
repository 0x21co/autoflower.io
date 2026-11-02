"""Energiehistorie überlebt das Löschen eines Geräts (WP-446).

`device_output.device_id` war `ON DELETE CASCADE`: wer ein Gerät löschte (weil sich seine
Einstellungen nicht bearbeiten liessen), nahm dessen gesamte Energie- und Laufzeit-
Historie mit — die Stromkosten sanken schlagartig (Befund site-001, 2026-09-19: elf
gelöschte Geräte, ihre kWh weg). Ohne den Fremdschlüssel bleiben die Zeilen; die
Energieauswertung führt sie unter der alten Geräte-ID („gelöscht"). Beim vollständigen
Löschen eines Grows räumt `grow.deletion.purge` die Tabelle weiterhin über `grow_id` auf.

Revision ID: 0071_device_output_keeps_history
Revises: 0070_humidifier_switch_interval
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0071_device_output_keeps_history"
down_revision: str | None = "0070_humidifier_switch_interval"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE device_output DROP CONSTRAINT IF EXISTS fk_device_output_device_id_device"
    )


def downgrade() -> None:
    # Zeilen gelöschter Geräte würden den Fremdschlüssel verletzen — sie gehen dabei verloren.
    op.execute("DELETE FROM device_output WHERE device_id NOT IN (SELECT id FROM device)")
    op.execute(
        "ALTER TABLE device_output ADD CONSTRAINT fk_device_output_device_id_device "
        "FOREIGN KEY (device_id) REFERENCES device (id) ON DELETE CASCADE"
    )
