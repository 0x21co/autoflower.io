"""Integrationen mit externen Systemen (Spec §60, §63).

Beantwortet die in WP-033d offen gelassene Frage konkret, statt sie zu abstrahieren, bevor
ein echter Konsument da ist: eine Integration liest über den **Event-Bus** mit (wie jeder
andere Abonnent, `docs/ARCHITECTURE.md`) und schreibt **ausschliesslich** über das
Actuation Gateway (ADR-0004) — nie direkt an einen Treiber. `home_assistant.py` ist der
erste, konkrete Fall.
"""
