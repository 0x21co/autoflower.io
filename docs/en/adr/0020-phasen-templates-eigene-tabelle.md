# ADR-0020 — Phase templates get a table of their own, no `ProfileKind`

**Date:** 2026-09-01 · **Status:** accepted · **Spec:** §12, §13 · **WP:** 082

## Context

The AI mode (draft `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md`) needs a **bundled,
reusable phase library**: the user says "I planted the seed",
and from then on the system knows which target values apply in which phase.

`GrowProfile` already exists with `kind: ProfileKind` and `is_template: bool`, and its
`data` **already today** contains a phase list with target ranges. The obvious
solution would thus be `ProfileKind.PHASES`: one enum line instead of a migration.

It was examined and rejected.

## Decision

Phase templates get their own table `phase_template` with their own module
(`grow/phase_templates.py`), their own YAML `kind` and their own endpoint prefix.

## Rationale

**A profile and a template answer different questions.** `grow/profiles.py` says
it in the module header: a profile is a recipe for an **installation**, "indoor soil, 60×60,
200 W LED", and brings zones and the device-independent safety limits with it. A
phase template describes only the **progression** and is chosen at a different point in the
workflow: when creating a grow, not when setting up the box.

**`data` would be read differently depending on `kind`.** That is the technical core. A
template needs fields a profile does not have and never will: `ramps` per phase,
`priority` per target quantity, `key` per phase (the profile knows only `name`). A profile
needs `zones`, which a template never has. A shared column with two
ways of reading is exactly the construction where at some point a field
lands in the wrong half and is silently ignored.

**The life cycles are different.** Templates are **bundled** (`is_system`),
protected against deletion and loaded by the seed. Profiles arise from a grow that has run
(`POST /profiles/from-grow/{id}`), the most important way a profile
arises at all. An `is_system` flag on `GrowProfile` would mean nothing for the vast
majority of rows.

**The selection would be unusable.** `GET /profiles?templates_only=true` would have to filter by `kind`
**and** `is_template` and would still return a list in which recipes for
installations and recipes for progressions sit side by side. A user who
creates a grow wants to see the second kind.

## What it costs

One migration, one table, one module and one endpoint prefix more, and a real
duplication: `validate`, `to_yaml`, `from_yaml` and `ApplyReport` look
similar in both modules.

**The duplication was resolved where it is dangerous and left where it is
harmless.** Resolved for the YAML writer: it is the answer to a real
data loss (`off: 18:00` is read by YAML 1.1 as **1080**), the project has hit the same trap
three times, and a copy would have been the fourth. It is now called
`grow.profiles.Dumper` and is imported. Left for `validate`: the two check
different formats, and a shared function with `if kind == …` would again be the
construction this decision is meant to avoid.

`ApplyReport` is shared; it is a pure data structure without format knowledge.

## Consequences

* `phase_template(key, version)` is unique. A new version does not overwrite
  but becomes version 2: a grow takes **copies**, and for a completed grow
  it must later still be possible to say which values it was run with.
* `GrowPhase.template_key` is pure provenance and **deliberately not a foreign key**.
* Bundled templates live as YAML in `backend/grow/templates/`, not as
  Python constants (CLAUDE.md §6). They thereby take the same path as a file a
  user loads: the same format, the same checks.
* Should the duplication prove larger in operation than assumed here, the
  way back is open: `data` of both tables is JSON, a merge would be a
  migration without data loss.

## Alternatives

**`ProfileKind.PHASES`**: rejected, reasoning above.

**Templates only as files, without a table.** Tempting because the bundled ones are
files anyway. Rejected: a user should be able to create and share their own templates
(§13), and for that a store the application writes is needed; a directory
in the container is none.
