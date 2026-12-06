# ADR-0034 — Capability catalog instead of a fixed list of six AI tools

**Date:** 2026-09-17 · **Status:** accepted, concrete implementation removed (WP-501,
2026-09-27) · **Spec:** §33, §34, §54–56, §77
· **WP:** 397, 400 · **Decided by the user on 2026-09-17**

> **Addendum WP-501 (2026-09-27):** The Grow Coach, the only implementation of this
> capability catalog, was removed completely at the user's explicit request,
> including the entire AI provider layer (no other feature called a language model).
> This decision remains valid as an architectural guideline for a future AI surface
> but currently describes no running code.

## Context

With `docs/product/GROW_COACH_KONZEPT.md`, WP-397 fixed a binding target picture for
today's insights area: the **Grow Coach**. Its core requirement
from §4 is that free user questions must never be limited to a fixed list of prepared
questions or intents. Instead the language model is to **combine
capabilities dynamically** that a machine-readable catalog specifies.

That directly contradicts today's code:

- `backend/ai/tools.py` carries the header "The six and only six tools
  from Spec §33", and `definitions()` expressly comments: "a seventh function
  would be a spec violation".
- `backend/ai/assistant.py::Intent` knows exactly six fixed values (`WHY_DEVICE`,
  `CHANGES`, `NIGHT_PROBLEMS`, `STABILITY`, `ENERGY`, `VPD`) plus `UNKNOWN`; every
  question is classified to exactly one of these values.
- Spec §33 itself previously listed exactly six function names verbatim as
  an exhaustive enumeration.

This three-way agreement (spec, tool catalog, intent classification) was
until now a deliberate, narrowly drawn safety boundary: a model that can call only six
named, strictly typed functions is easy to check completely. The Grow Coach
needs more surface precisely for that reason: it is to link two areas ("My installation", "My
grow") freely and answer arbitrary combination questions (concept §3, example "Why is it
always too humid at night even though my climate automation is active?").

According to concept §11.3 the implementation must not begin before this tension
is resolved. This ADR resolves it at the decision level, **without** changing
code itself.

## Decision

**The tool catalog changes from a fixed enumeration to an extensible,
backend-registered capability catalog.** The number of capabilities is no longer a
safety boundary; the safety boundary shifts to the **properties of each
individual capability**:

1. Every capability has a unique name, a machine-readable description,
   a strictly validated input schema and a structured output schema.
2. Every capability carries one of three permission levels: **read**,
   **propose** or **change**. That is a refinement of today's informal
   two-way split (four pure read tools, two write tools that
   themselves only create proposals in state `new`).
3. The catalog is defined exclusively on the backend side. The language model sees
   only what is registered and can call nothing outside it; that remains
   structurally enforced, not just by prompt instruction.
4. Capabilities of level **change** still never directly create
   a device action. The path `AI → Proposed Action → Safety Policy → Automation
   Engine → Device` from Spec §34 remains completely untouched.
5. Every capability needs tests of its own, independent of the concrete language model
   (concept §5, now also Spec §33).

**What expressly does not change:** no direct device driver access for the
model, no new hardware action without safety policy and actuation gateway, no
softening of the audit duty, no change to Spec §34–37. This decision
opens the **number and form** of the tools, not the safety path to the
hardware.

## Consequences

- Spec §33 is already updated with this ADR (WP-400): no fixed
  six-function list any more, but the properties per capability named above.
- `backend/ai/tools.py` (header "six and only six tools", comment
  "a seventh function would be a spec violation") and `backend/ai/assistant.py`
  (`Intent` enum with six values) are from now on **technically outdated actual limits**
  but **unchanged and runnable**. This ADR changes no line of code; the
  actual migration to the new capability catalog is a separate, session-sized
  implementation WP along the four expansion stages from
  `docs/product/GROW_COACH_KONZEPT.md` §14, starting with stage 1.
- Every future new capability needs the five properties named above
  before it may be registered. A pull request that merely adds a function without
  a permission level or without a test of its own does not satisfy this ADR.
- The regression set for the model's planning performance
  (`docs/product/GROW_COACH_KONZEPT.md` §11.5) becomes more important than before with a growing catalog, because "which
  capability is called when" no longer stays manageable by hand through a fixed
  list of six.
