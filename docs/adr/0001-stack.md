# ADR-0001 — Technologie-Stack

**Datum:** 2026-08-26 · **Status:** akzeptiert · **Spec:** §46

## Kontext
Die Plattform braucht starke Data-/AI-Bibliotheken, muss auf einem Raspberry Pi
laufen und ohne Internet funktionieren.

## Entscheidung
- Backend: **Python + FastAPI** (async, OpenAPI-Generierung, bestes AI-/Sensor-Ökosystem)
- Frontend: **Next.js/React**, PWA-fähig
- Datenbank: **PostgreSQL + TimescaleDB**
- Message Bus: **MQTT / Mosquitto**
- Cache: **Redis**, optional
- Deployment: **Docker Compose**; Kubernetes nur bei zwingendem Bedarf

## Konsequenzen
Ein Sprachwechsel im Backend ist teuer — die Treiberabstraktion (ADR-0003) hält
Gerätespezifika trotzdem austauschbar. Docker Compose läuft auf dem Pi;
ARM64-Images sind bei jeder Abhängigkeit zu prüfen.
