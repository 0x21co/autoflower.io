# ADR-0002 — One database for relational data and time series

**Date:** 2026-08-26 · **Status:** accepted · **Spec:** §15

## Context
Sensor data is time series, grow configuration is relational, events are
semi-structured. A separate time-series database (InfluxDB) next to PostgreSQL would be
possible.

## Decision
**PostgreSQL + TimescaleDB** as the only database. Measurements as a hypertable with
compression, retention policy and continuous aggregates.

## Consequences
One backup, one operating-system service, joins between measurements and
grow configuration without data transfer, which matters for analytics and AI tools.
Price: TimescaleDB-specific SQL in migrations; switching to plain
PostgreSQL would cost the aggregates.
