# ADR-0004 — Exactly one path to the hardware

**Date:** 2026-08-26 · **Status:** accepted · **Spec:** §33, §34, §35, §36

## Context
AI is supposed to be allowed to control devices (autonomy level 4/5) but must never
create dangerous states. An LLM with direct device access cannot be
secured.

## Decision
1. There is **one** Actuation Gateway. Every actuator change, whether from the rule engine, PID,
   scheduler, AI or user, passes through it. Direct driver access from
   other modules is a bug, not a shortcut.
2. In front of the gateway sits the **Safety Policy Engine**, which checks against the constraints from
   §35 and clips or blocks actions.
3. The LLM receives **only** the tools from §33. There is no `set_fan(100)`.
   An AI wish is a *proposal*, not an action.
4. Blocked actions are logged with a reason, never silently discarded.
5. If the hub fails, nodes go into a local fail-safe profile (§36, §37).

## Consequences
All actuation is testable and auditable in one place; explainability (§2) and
effect measurement (§51) hang on exactly this point. The gateway is thus a
single point of failure and needs the highest test coverage in the project.
