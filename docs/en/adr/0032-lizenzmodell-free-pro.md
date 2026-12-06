# ADR-0032 — License model Free/Pro: one settings row, no key, no tenant

**Date:** 2026-09-11 · **Status:** accepted · **Spec:** — (new business area, no
spec reference) · **WP:** 269 · **Decided by the user on 2026-09-11**

## Context

The user wants to be able to distinguish paying customers between two packages: **Free**
(monitoring) and **Pro** (automation, AI, thermal imaging). ADR-0025 has already decided
how customers are operated: **one complete instance per customer**, no shared
stack, no `tenant_id`. The obvious first consideration was to build a license check like
with classic desktop software: a signed key the customer enters, checked locally, without
a call back to the vendor.

**That consideration started from the wrong trust boundary.** It assumed the
customer has root or database access to their instance and could rewrite a pure
feature-flag row themself, the assumption behind every classic
self-hosted license model (the customer installs the software on their own
machine). **That does not apply here.** As already established with `site-001`, the
vendor operates the machine; the customer sees only the web interface, never a
shell, never the database directly. The instance-per-customer architecture from ADR-0025 was
chosen expressly for onboarding reasons, not because the customer should have control over
their machine; on the contrary, they do not have it.

A plain database row is thus as safe as any other server setting of this
platform: the customer cannot get at it because they cannot get at anything there.

**Second requirement from the user:** the model should still hold if the
architecture later (per ADR-0025 only under both conditions named there, not
on demand) changes to real multi-tenancy. An instance-wide setting that
is already treated today like a record for exactly one customer then migrates without
a change of concept into a table with many rows; only the question "how many rows"
changes, not "what is in a row".

## Decision

### 1. No key, no signature, no network callback

The license is an instance setting, written by the operator (the vendor), never
by the customer. There is no cryptographic mechanism because there is no threat
it would have to protect against: the customer has no way to reach the row that would
not also reach every other part of the instance. A key or a
callback to a central license server would be complexity without return, and the latter
would break with **Local First** (ADR-0001): an instance's core function must not depend
on a foreign server answering.

### 2. A storage path of its own, separate from the rest of the settings mechanism

`core/settings_store.py` (WP-118) already stores runtime settings in the
table `app_setting` (key/value, JSONB), with one decisive property:
`speichere()` refuses every key not in the exhaustive list
`AENDERBAR` with `KeyError`. This list is code, not database content: "it
cannot be extended by a write access", as the module header itself says.

The license values use **the same table** but a **set of keys of their own**
in a module of its own (`core/license.py`) that never appears in `AENDERBAR`. Every
API route customers can reach (even with the role `owner`, which is the customer's
role for their **own** instance, not the vendor's) thereby cannot change license values
structurally, even if a future bug extends `AENDERBAR` by accident:
the license lies outside this entire mechanism, not just outside
today's list.

It is written exclusively via a command-line tool
(`scripts/license_set.py`, pattern like `scripts/backup_cli.py`), called by the vendor
with access to `docker compose exec`, the same access ADR-0025 already presupposes as
sole control over the instance.

### 3. Numbers are configuration, not a tier case distinction in the code

`max_grows`, `max_nodes`, `max_sensors_per_node` are **values** that belong to each
instance, not results of an `if tier == "pro"` at every check point. The `tier`
itself remains decisive only for the three pure unlockings (`automations_enabled`,
`ai_mode_enabled`, `thermal_enabled`); those too are stored as values of their own in
the same row, not derived from `tier`. A future third package or a special contract
with a single customer ("5 nodes for this one tent") then changes
a number, not a branch. The same attitude as everywhere else in `CLAUDE.md`:
"Target values, limits, profiles: never hardcode, always configuration."

### 4. If the row is missing, Free applies: never a crash, never accidentally Pro

A fresh instance without a set license behaves like Free (see default values
below). A missing or unreadable setting must never lead to more being
unlocked than paid for, and just as little may it lock a running instance out of
the core function. That is the same caution as with any other
configuration of this platform (Spec §2: nothing is invented, but also nothing breaks
without reason).

### 5. No `tenant_id`, no word "tenant" in the code

ADR-0025, decision 2, applies unchanged: **one instance per customer**, no
tenant boundary in the code. This ADR adds no exception; the license row is an
ordinary instance setting like any other in `app_setting`, not a
tenant-capable table. If the platform ever changes to real multi-tenancy
(its own future ADR, tied to the conditions named in ADR-0025), this
one row there gets a foreign key to a tenants table: an additive
extension, no rebuild.

## The packages (as of 2026-09-11, user decision)

| | **Free** | **Pro** |
|---|---|---|
| Grows | 1 | unlimited |
| Nodes | up to 3 | unlimited |
| Sensors per node | up to 3 | unlimited |
| Dashboard, time series, timelapse (ESP32-Cam) | ✓ | ✓ |
| Alerts (Telegram, email) | ✓ | ✓ |
| Backup | ✓ | ✓ |
| Automations (rule editor, WP-264, actuator switching) | – | ✓ |
| AI mode (autonomous rule synthesis, recommendations) | – | ✓ |
| Thermal imaging (MLX90640, WP-252/253) | – | ✓ |

The Raspberry Pi camera is independent of this ADR: a question of what is supported,
not a license question (as of today: not supported, WP-189 open).

## Consequences

- New module `core/license.py`, new keys in `app_setting` separate from `AENDERBAR`, a
  command-line tool for the vendor, a `GET /license` for the
  interface (the customer sees their state, cannot change it).
- Check points at four existing places: `POST /grows`, node registration,
  `POST /sensors`, `POST /automations`, switching on AI mode,
  `POST /thermal-sensors`.
- No migration of an existing table, no change to ADR-0025.
