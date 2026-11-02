"""Initiales Schema (WP-003).

Legt das relationale Modell an und macht die drei Zeitreihen-Tabellen zu
TimescaleDB-Hypertables (ADR-0002):

* `measurement`    Rohmesswerte der Sensoren (Spec §14)
* `device_output`  Verlauf der Geräteausgänge, für Charts und Energie (§24, §39)
* `derived_metric` berechnete Kennzahlen wie VPD (§21)

Kompression und Aufbewahrung sind gesetzt, damit ein Raspberry Pi über Jahre
Messwerte halten kann. Continuous Aggregates kommen mit WP-004.

Revision ID: 0001_initial
Revises: keine
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Zeitreihen-Tabellen: (Tabelle, Chunk-Intervall, Kompression ab, Aufbewahrung,
# Spalten für segmentby)
# Benannte Enum-Typen. PostgreSQL löscht sie beim DROP TABLE nicht mit — ohne das
# Aufräumen unten scheitert ein erneutes `upgrade` mit "type already exists".
ENUM_TYPES: tuple[str, ...] = (
    "action_outcome",
    "actor_type",
    "alert_severity",
    "automation_priority",
    "control_mode",
    "device_health",
    "event_source",
    "grow_status",
    "node_status",
    "profile_kind",
    "subject_type",
)

HYPERTABLES: tuple[tuple[str, str, str, str, str], ...] = (
    ("measurement", "7 days", "7 days", "5 years", "sensor_id"),
    ("device_output", "7 days", "7 days", "5 years", "device_id"),
    ("derived_metric", "7 days", "7 days", "5 years", "grow_id, metric"),
)


def upgrade() -> None:
    # Timescale muss vor den Tabellen da sein; das Image bringt die Erweiterung mit.
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")

    op.create_table(
        "alert",
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column(
            "severity",
            sa.Enum("INFO", "WARNING", "CRITICAL", name="alert_severity"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("subject_type", sa.String(length=40), nullable=True),
        sa.Column("subject_id", sa.String(length=120), nullable=True),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("limit_value", sa.Float(), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=True),
        sa.Column("raised_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_channels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert")),
    )
    op.create_index(
        "ix_alert_grow_severity_time", "alert", ["grow_id", "severity", "raised_at"], unique=False
    )
    op.create_index("ix_alert_open", "alert", ["resolved_at"], unique=False)
    op.create_table(
        "audit_entry",
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "actor_type",
            sa.Enum("USER", "AUTOMATION", "AI", "SYSTEM", name="actor_type"),
            nullable=False,
        ),
        sa.Column("actor_id", sa.String(length=120), nullable=True),
        sa.Column(
            "subject_type",
            sa.Enum(
                "DEVICE",
                "CONFIGURATION",
                "TARGET",
                "AUTOMATION",
                "GROW",
                "SENSOR",
                name="subject_type",
            ),
            nullable=False,
        ),
        sa.Column("subject_id", sa.String(length=120), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("value_before", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("value_after", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "outcome",
            sa.Enum(
                "APPLIED",
                "CLAMPED",
                "BLOCKED",
                "FAILED",
                "PENDING_APPROVAL",
                "REJECTED",
                name="action_outcome",
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("automation_name", sa.String(length=120), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("observations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("prediction", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("blocked_reason", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("effect_window_s", sa.Integer(), nullable=True),
        sa.Column("effect", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("effectiveness", sa.String(length=24), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name=op.f("ck_audit_entry_confidence_in_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_entry")),
    )
    op.create_index(
        "ix_audit_entry_grow_time", "audit_entry", ["grow_id", "occurred_at"], unique=False
    )
    op.create_index(
        "ix_audit_entry_subject",
        "audit_entry",
        ["subject_type", "subject_id", "occurred_at"],
        unique=False,
    )
    op.create_index("ix_audit_entry_time", "audit_entry", ["occurred_at"], unique=False)
    op.create_table(
        "derived_metric",
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("zone_id", sa.String(length=36), nullable=False),
        sa.Column("metric", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("time", "grow_id", "metric", "zone_id", name="pk_derived_metric"),
    )
    op.create_index(
        "ix_derived_metric_grow_metric_time",
        "derived_metric",
        ["grow_id", "metric", "time"],
        unique=False,
    )
    op.create_table(
        "grow_profile",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "COMPLETE", "ENVIRONMENT", "LIGHTING", "CLIMATE", "IRRIGATION", name="profile_kind"
            ),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_template", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=160), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grow_profile")),
        sa.UniqueConstraint("name", "version", name="uq_grow_profile_name_version"),
    )
    op.create_table(
        "node",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("location", sa.String(length=120), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column(
            "status", sa.Enum("ONLINE", "OFFLINE", "FALLBACK", name="node_status"), nullable=False
        ),
        sa.Column("firmware_version", sa.String(length=40), nullable=True),
        sa.Column("available_firmware", sa.String(length=40), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_timeout_s", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=True),
        sa.Column("fallback_profile", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_node")),
    )
    op.create_table(
        "sensor_type",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("default_interval_s", sa.Integer(), nullable=False),
        sa.Column("min_value", sa.Float(), nullable=True),
        sa.Column("max_value", sa.Float(), nullable=True),
        sa.Column("precision", sa.Integer(), nullable=False),
        sa.Column("is_builtin", sa.Boolean(), nullable=False),
        sa.Column("plugin", sa.String(length=80), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("default_interval_s > 0", name=op.f("ck_sensor_type_interval_positive")),
        sa.CheckConstraint(
            "min_value IS NULL OR max_value IS NULL OR min_value < max_value",
            name=op.f("ck_sensor_type_range_ordered"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sensor_type")),
    )
    op.create_table(
        "grow",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "status",
            sa.Enum("PLANNED", "ACTIVE", "COMPLETED", "ABORTED", name="grow_status"),
            nullable=False,
        ),
        sa.Column("started_at", sa.Date(), nullable=False),
        sa.Column("ended_at", sa.Date(), nullable=True),
        sa.Column("plant_count", sa.Integer(), nullable=False),
        sa.Column("genetics", sa.String(length=160), nullable=True),
        sa.Column("medium", sa.String(length=80), nullable=True),
        sa.Column("container_size_l", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("profile_id", sa.String(length=36), nullable=True),
        sa.Column("autonomy_level", sa.Integer(), nullable=False),
        sa.Column("electricity_price_per_kwh", sa.Float(), nullable=True),
        sa.Column("is_experiment", sa.Boolean(), nullable=False),
        sa.Column("experiment_question", sa.Text(), nullable=True),
        sa.Column("experiment_primary_metric", sa.String(length=120), nullable=True),
        sa.Column("baseline_grow_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name=op.f("ck_grow_ended_after_started")
        ),
        sa.CheckConstraint("plant_count >= 0", name=op.f("ck_grow_plant_count_non_negative")),
        sa.ForeignKeyConstraint(
            ["baseline_grow_id"],
            ["grow.id"],
            name=op.f("fk_grow_baseline_grow_id_grow"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["grow_profile.id"],
            name=op.f("fk_grow_profile_id_grow_profile"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grow")),
        sa.UniqueConstraint("number", name=op.f("uq_grow_number")),
    )
    op.create_index("ix_grow_status_started", "grow", ["status", "started_at"], unique=False)
    op.create_table(
        "automation",
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("trigger", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("action", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("constraints", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("hysteresis", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cooldown_s", sa.Integer(), nullable=False),
        sa.Column(
            "priority",
            sa.Enum("LOW", "NORMAL", "HIGH", "CRITICAL", name="automation_priority"),
            nullable=False,
        ),
        sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trigger_count", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("cooldown_s >= 0", name=op.f("ck_automation_cooldown_non_negative")),
        sa.ForeignKeyConstraint(
            ["grow_id"], ["grow.id"], name=op.f("fk_automation_grow_id_grow"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_automation")),
    )
    op.create_index(
        "ix_automation_grow_enabled", "automation", ["grow_id", "enabled"], unique=False
    )
    op.create_index(op.f("ix_automation_grow_id"), "automation", ["grow_id"], unique=False)
    op.create_table(
        "grow_event",
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column(
            "source",
            sa.Enum(
                "MANUAL", "AUTOMATION", "AI", "SYSTEM", "SENSOR", "DEVICE", name="event_source"
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("subject_type", sa.String(length=40), nullable=True),
        sa.Column("subject_id", sa.String(length=120), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("show_on_timeline", sa.Boolean(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["grow_id"], ["grow.id"], name=op.f("fk_grow_event_grow_id_grow"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grow_event")),
    )
    op.create_index(
        "ix_grow_event_grow_time", "grow_event", ["grow_id", "occurred_at"], unique=False
    )
    op.create_index("ix_grow_event_type_time", "grow_event", ["type", "occurred_at"], unique=False)
    op.create_table(
        "grow_phase",
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("planned_days", sa.Integer(), nullable=True),
        sa.Column("targets", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("light_schedule", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("ordinal >= 0", name=op.f("ck_grow_phase_ordinal_non_negative")),
        sa.ForeignKeyConstraint(
            ["grow_id"], ["grow.id"], name=op.f("fk_grow_phase_grow_id_grow"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grow_phase")),
        sa.UniqueConstraint("grow_id", "ordinal", name="uq_grow_phase_ordinal"),
    )
    op.create_index(op.f("ix_grow_phase_grow_id"), "grow_phase", ["grow_id"], unique=False)
    op.create_table(
        "zone",
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["grow_id"], ["grow.id"], name=op.f("fk_zone_grow_id_grow"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_zone")),
        sa.UniqueConstraint("grow_id", "key", name="uq_zone_grow_key"),
    )
    op.create_index(op.f("ix_zone_grow_id"), "zone", ["grow_id"], unique=False)
    op.create_table(
        "device",
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("node_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("type", sa.String(length=48), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("driver_type", sa.String(length=48), nullable=False),
        sa.Column("driver_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "control_mode",
            sa.Enum("ON_OFF", "PERCENT", "PWM", "ANALOG_0_10V", "COMMAND", name="control_mode"),
            nullable=False,
        ),
        sa.Column("capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("min_output", sa.Float(), nullable=False),
        sa.Column("max_output", sa.Float(), nullable=False),
        sa.Column("min_switch_interval_s", sa.Integer(), nullable=False),
        sa.Column("max_runtime_s", sa.Integer(), nullable=True),
        sa.Column("rated_power_w", sa.Float(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("min_output <= max_output", name=op.f("ck_device_output_range_ordered")),
        sa.CheckConstraint(
            "min_output >= 0 AND max_output <= 100", name=op.f("ck_device_output_within_percent")
        ),
        sa.CheckConstraint(
            "min_switch_interval_s >= 0", name=op.f("ck_device_switch_interval_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["grow_id"], ["grow.id"], name=op.f("fk_device_grow_id_grow"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["node_id"], ["node.id"], name=op.f("fk_device_node_id_node"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["zone_id"], ["zone.id"], name=op.f("fk_device_zone_id_zone"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_device")),
    )
    op.create_index(op.f("ix_device_grow_id"), "device", ["grow_id"], unique=False)
    op.create_index("ix_device_grow_type", "device", ["grow_id", "type"], unique=False)
    op.create_index(op.f("ix_device_node_id"), "device", ["node_id"], unique=False)
    op.create_index(op.f("ix_device_zone_id"), "device", ["zone_id"], unique=False)
    op.create_table(
        "sensor",
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("node_id", sa.String(length=64), nullable=True),
        sa.Column("sensor_type_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("external_key", sa.String(length=80), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_s", sa.Integer(), nullable=True),
        sa.Column("stale_after_s", sa.Integer(), nullable=False),
        sa.Column("offset", sa.Float(), nullable=False),
        sa.Column("scale", sa.Float(), nullable=False),
        sa.Column("last_value", sa.Float(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "interval_s IS NULL OR interval_s > 0", name=op.f("ck_sensor_interval_positive")
        ),
        sa.ForeignKeyConstraint(
            ["grow_id"], ["grow.id"], name=op.f("fk_sensor_grow_id_grow"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["node_id"], ["node.id"], name=op.f("fk_sensor_node_id_node"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["sensor_type_id"],
            ["sensor_type.id"],
            name=op.f("fk_sensor_sensor_type_id_sensor_type"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["zone_id"], ["zone.id"], name=op.f("fk_sensor_zone_id_zone"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sensor")),
        sa.UniqueConstraint("node_id", "external_key", name="uq_sensor_node_key"),
    )
    op.create_index(op.f("ix_sensor_grow_id"), "sensor", ["grow_id"], unique=False)
    op.create_index("ix_sensor_grow_type", "sensor", ["grow_id", "sensor_type_id"], unique=False)
    op.create_index(op.f("ix_sensor_node_id"), "sensor", ["node_id"], unique=False)
    op.create_index(op.f("ix_sensor_zone_id"), "sensor", ["zone_id"], unique=False)
    op.create_table(
        "device_output",
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("grow_id", sa.String(length=64), nullable=True),
        sa.Column("power", sa.Boolean(), nullable=False),
        sa.Column("output", sa.Float(), nullable=False),
        sa.Column("power_w", sa.Float(), nullable=True),
        sa.Column("energy_wh", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["device.id"],
            name=op.f("fk_device_output_device_id_device"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("time", "device_id", name="pk_device_output"),
    )
    op.create_index(
        "ix_device_output_grow_time", "device_output", ["grow_id", "time"], unique=False
    )
    op.create_table(
        "device_state",
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("power", sa.Boolean(), nullable=False),
        sa.Column("output", sa.Float(), nullable=False),
        sa.Column(
            "health",
            sa.Enum("OK", "DEGRADED", "UNREACHABLE", "FAILED", name="device_health"),
            nullable=False,
        ),
        sa.Column("health_detail", sa.Text(), nullable=True),
        sa.Column("power_w", sa.Float(), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=48), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["device.id"],
            name=op.f("fk_device_state_device_id_device"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("device_id", name=op.f("pk_device_state")),
    )
    op.create_table(
        "measurement",
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sensor_id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("sensor_type_id", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("quality", sa.Float(), nullable=False),
        sa.CheckConstraint(
            "quality >= 0 AND quality <= 1", name=op.f("ck_measurement_quality_in_range")
        ),
        sa.ForeignKeyConstraint(
            ["sensor_id"],
            ["sensor.id"],
            name=op.f("fk_measurement_sensor_id_sensor"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("time", "sensor_id", name="pk_measurement"),
    )
    op.create_index(
        "ix_measurement_grow_type_time",
        "measurement",
        ["grow_id", "sensor_type_id", "time"],
        unique=False,
    )
    op.create_index("ix_measurement_zone_time", "measurement", ["zone_id", "time"], unique=False)

    for table, chunk, compress_after, retain, segment_by in HYPERTABLES:
        # migrate_data ist nicht nötig: die Tabellen sind hier immer leer.
        op.execute(
            f"SELECT create_hypertable('{table}', 'time', "
            f"chunk_time_interval => INTERVAL '{chunk}')"
        )
        op.execute(
            f"ALTER TABLE {table} SET ("
            "  timescaledb.compress,"
            f"  timescaledb.compress_segmentby = '{segment_by}',"
            "  timescaledb.compress_orderby = 'time DESC'"
            ")"
        )
        op.execute(f"SELECT add_compression_policy('{table}', INTERVAL '{compress_after}')")
        op.execute(f"SELECT add_retention_policy('{table}', INTERVAL '{retain}')")


def downgrade() -> None:
    for table, *_ in HYPERTABLES:
        op.execute(f"SELECT remove_retention_policy('{table}', if_exists => true)")
        op.execute(f"SELECT remove_compression_policy('{table}', if_exists => true)")

    op.drop_index("ix_measurement_zone_time", table_name="measurement")
    op.drop_index("ix_measurement_grow_type_time", table_name="measurement")
    op.drop_table("measurement")
    op.drop_table("device_state")
    op.drop_index("ix_device_output_grow_time", table_name="device_output")
    op.drop_table("device_output")
    op.drop_index(op.f("ix_sensor_zone_id"), table_name="sensor")
    op.drop_index(op.f("ix_sensor_node_id"), table_name="sensor")
    op.drop_index("ix_sensor_grow_type", table_name="sensor")
    op.drop_index(op.f("ix_sensor_grow_id"), table_name="sensor")
    op.drop_table("sensor")
    op.drop_index(op.f("ix_device_zone_id"), table_name="device")
    op.drop_index(op.f("ix_device_node_id"), table_name="device")
    op.drop_index("ix_device_grow_type", table_name="device")
    op.drop_index(op.f("ix_device_grow_id"), table_name="device")
    op.drop_table("device")
    op.drop_index(op.f("ix_zone_grow_id"), table_name="zone")
    op.drop_table("zone")
    op.drop_index(op.f("ix_grow_phase_grow_id"), table_name="grow_phase")
    op.drop_table("grow_phase")
    op.drop_index("ix_grow_event_type_time", table_name="grow_event")
    op.drop_index("ix_grow_event_grow_time", table_name="grow_event")
    op.drop_table("grow_event")
    op.drop_index(op.f("ix_automation_grow_id"), table_name="automation")
    op.drop_index("ix_automation_grow_enabled", table_name="automation")
    op.drop_table("automation")
    op.drop_index("ix_grow_status_started", table_name="grow")
    op.drop_table("grow")
    op.drop_table("sensor_type")
    op.drop_table("node")
    op.drop_table("grow_profile")
    op.drop_index("ix_derived_metric_grow_metric_time", table_name="derived_metric")
    op.drop_table("derived_metric")
    op.drop_index("ix_audit_entry_time", table_name="audit_entry")
    op.drop_index("ix_audit_entry_subject", table_name="audit_entry")
    op.drop_index("ix_audit_entry_grow_time", table_name="audit_entry")
    op.drop_table("audit_entry")
    op.drop_index("ix_alert_open", table_name="alert")
    op.drop_index("ix_alert_grow_severity_time", table_name="alert")
    op.drop_table("alert")

    for enum_type in ENUM_TYPES:
        op.execute(f"DROP TYPE IF EXISTS {enum_type}")
