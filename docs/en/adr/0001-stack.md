# ADR-0001 — Technology stack

**Date:** 2026-08-26 · **Status:** accepted · **Spec:** §46

## Context
The platform needs strong data/AI libraries, must run on a Raspberry Pi
and work without internet.

## Decision
- Backend: **Python + FastAPI** (async, OpenAPI generation, the best AI/sensor ecosystem)
- Frontend: **Next.js/React**, PWA-capable
- Database: **PostgreSQL + TimescaleDB**
- Message bus: **MQTT / Mosquitto**
- Cache: **Redis**, optional
- Deployment: **Docker Compose**; Kubernetes only if absolutely necessary

## Consequences
Changing the backend language is expensive, but the driver abstraction (ADR-0003) keeps
device specifics interchangeable anyway. Docker Compose runs on the Pi;
ARM64 images must be checked for every dependency.
