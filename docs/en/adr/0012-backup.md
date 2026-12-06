# ADR-0012 — The installation backs itself up, without `pg_dump`

**Date:** 2026-08-27 · **Status:** accepted · **Spec:** §65, §64, §1

## Context

Spec §65 demands automatic backups. The standard way would be `pg_dump`, and exactly that is
inconvenient here, for three reasons, all measured and not assumed.

**First, the size.** `apt-get install --no-install-recommends postgresql-client` on
`python:3.12-slim` costs **85 MB**. On a Raspberry-Pi-class box (ADR-0001) that is
the same kind of decision as ffmpeg in ADR-0010, except that a backup must not be
optional.

**Second, the version.** Debian trixie delivers `pg_dump` **17.11**, the server in the stack is
**16.6**. That works (a newer dump client can read older servers), but it is
a coupling nobody maintains: the distribution decides which client version lands in the
image, and a backup is the last place where you want an unobserved coupling.

**Third: `pg_dump` is already there, just in the wrong place.** The database container
ships `pg_dump 16.6`, exactly matching. For the backend it would be reachable only via the
Docker socket, and giving that to an application container means giving it control over the
host. That is no trade for a backup.

Four possibilities:

**A: `postgresql-client` in the backend image.** 85 MB, version coupling, but the standard way.

**B: Backup as a host script** via `docker compose exec db pg_dump`. Costs nothing and is
robust, but then the platform does **not** back itself up. A backup that someone has to
set up is, on an unattended device, no backup (§1: Local First, nobody
maintains a second system).

**C: A backup container of its own** with `pg_dump`. Cleanly separated, but a fourth service
in the Compose stack for a function that rarely runs.

**D: The installation backs up its data by its own means:** tables as NDJSON, images as
files, schema from the migrations.

## Decision

**D**, with B as a documented supplement.

1. **The schema comes from the migrations, not from the backup.** Alembic is the truth
   about the structure, including hypertables, continuous aggregates and policies that no
   `INSERT` would ever restore. A restore therefore means: empty database,
   `alembic upgrade head`, load data. That is one step more and one risk less.
2. **The table list comes from `Base.metadata.sorted_tables`**, not from an enumeration.
   Thus every new table is automatically in the backup, and the order is right (topological
   by foreign keys). A hand-written list would at some point have forgotten a table,
   and you notice at restore time.
3. **A backup comprises two things:** the data **and** the media volume (ADR-0009). Whoever backs up only
   the database restores a grow with nothing but broken images. Exactly
   this case occurred once during WP-028a.
4. **A backup counts as a backup only once it has been restored.** The check does that:
   migrate into a throwaway database, load, compare rows, check images for orphans.
   Without this step a backup is a conjecture.

### The price, and why it is bearable

A logical backup is **larger and slower** than a `pg_dump -Fc` and not
byte-identical. In return it is readable with any tool in five years, the same attitude as
in §64 ("no vendor lock-in database"), only carried through to the backup. And it has
a side effect `pg_dump` does not have: you can look inside.

What it does **not** replace: point-in-time recovery via WAL archiving. Whoever needs that
operates PostgreSQL deliberately and takes `pg_dump`/`pg_basebackup`; the way is in
`docs/DEVELOPMENT.md` and is done in two lines with way B.

## Consequences

- No additional package in the image, no version coupling, no Docker socket.
- The restore **always** needs a migrated database. That is first in the
  guide, because it is the step you forget.
- Continuous aggregates are empty after a restore and fill via the
  refresh policy. For reads this goes unnoticed because since WP-045 they read in real time across the
  raw data, one more reason for that setting.
- A new table is automatically in the backup. A test checks that every table from
  `Base.metadata` is captured.
