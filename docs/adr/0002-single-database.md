# ADR-0002 — Eine Datenbank für relationale Daten und Time-Series

**Datum:** 2026-08-26 · **Status:** akzeptiert · **Spec:** §15

## Kontext
Sensordaten sind Time-Series, Grow-Konfiguration ist relational, Events sind
halbstrukturiert. Eine getrennte Time-Series-DB (InfluxDB) neben PostgreSQL wäre
möglich.

## Entscheidung
**PostgreSQL + TimescaleDB** als einzige Datenbank. Messwerte als Hypertable mit
Kompression, Retention-Policy und Continuous Aggregates.

## Konsequenzen
Ein Backup, ein Betriebssystem-Dienst, Joins zwischen Messwerten und
Grow-Konfiguration ohne Datenübertragung — wichtig für Analytics und AI-Tools.
Preis: TimescaleDB-spezifisches SQL in Migrationen; ein Wechsel auf reines
PostgreSQL würde die Aggregate kosten.
