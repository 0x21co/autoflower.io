# ADR-0006 — Entwicklungsumgebung läuft in Docker

**Datum:** 2026-08-26 · **Status:** akzeptiert · **Spec:** §46, §49

## Kontext
Die Entwicklungsmaschine hat nur Python 3.9.6 (System-Python von macOS), kein
Homebrew-Python, kein pyenv, kein uv. Das Backend braucht Python 3.12
(moderne Typing-Syntax, aktuelle SQLAlchemy-/Pydantic-Versionen). Zielhardware ist
ein Raspberry Pi (ARM64), Deployment ist Docker Compose (§46).

## Entscheidung
Der **Container ist die einzige unterstützte Laufzeit** — für Entwicklung, Tests und
Produktion. Basis-Image `python:3.12-slim`.

- `scripts/check.sh` führt Lint, Typecheck und Tests **im Container** aus.
- Kein Schritt setzt einen Python-Interpreter auf dem Host voraus.
- System-Python 3.9 wird nirgends benutzt; entsprechend wird auch keine
  3.9-Kompatibilität gepflegt.

## Konsequenzen
Reproduzierbar und identisch zur Zielplattform; keine "läuft bei mir"-Abweichungen.
Preis: jeder Testlauf braucht Docker, und der erste Build dauert. Deshalb sind
Abhängigkeiten in einem eigenen Layer, damit Code-Änderungen den Dependency-Cache
nicht invalidieren.
