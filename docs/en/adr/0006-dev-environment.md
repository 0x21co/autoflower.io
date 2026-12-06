# ADR-0006 — The development environment runs in Docker

**Date:** 2026-08-26 · **Status:** accepted · **Spec:** §46, §49

## Context
The development machine has only Python 3.9.6 (the macOS system Python), no
Homebrew Python, no pyenv, no uv. The backend needs Python 3.12
(modern typing syntax, current SQLAlchemy/Pydantic versions). The target hardware is
a Raspberry Pi (ARM64), deployment is Docker Compose (§46).

## Decision
The **container is the only supported runtime** for development, tests and
production. Base image `python:3.12-slim`.

- `scripts/check.sh` runs lint, typecheck and tests **in the container**.
- No step presupposes a Python interpreter on the host.
- System Python 3.9 is not used anywhere; accordingly no
  3.9 compatibility is maintained.

## Consequences
Reproducible and identical to the target platform; no "works on my machine" deviations.
Price: every test run needs Docker, and the first build takes a while. That is why
dependencies are in a layer of their own, so that code changes do not invalidate the
dependency cache.
