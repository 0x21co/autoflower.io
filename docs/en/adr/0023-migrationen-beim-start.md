# ADR-0023 — Migrations run when the server starts

**Status:** adopted · 2026-09-02 · supersedes the rule from ADR-0006/manual A.9

## Context

Up to here the rule was: `alembic upgrade head` is a **manual step**. The reasoning was in the
manual and was good: "so that the database schema never changes unobserved".

In one day this rule produced the same state three times:

1. Merge of WP-082…091 → column `device.role` missing → **every** request 500.
2. Merge of the review branch → `cost.amount` expected as `numeric` → 500 again.
3. In between a restart that helped nothing.

The sequence is always the same: new code in the working directory, old schema in the
database. At startup the hub polls the devices, the column is missing, `lifespan` aborts,
and a FastAPI without startup answers **every** call with 500. A restart does not heal it
because a restart migrates nothing. The error message is in the container log and
nowhere else; in the interface it says "500".

**The rule protected nobody.** It presupposed that between code and start there stands a
human who knows that migrations exist. The operator of this installation does not build it,
they use it; for them the rule was no observation point but a source of errors
with three attempts.

## Decision

`docker/backend-entrypoint.sh` runs `alembic upgrade head` **before** the server
starts, and then hands over to the CMD.

* **Only on server start.** The script decides on the first argument: `uvicorn` migrates,
  everything else does not. `scripts/check.sh` starts containers with `ruff`, `mypy`, `pytest` and
  `--no-deps`, so without a database; a migration there would be an error, not protection.
* **In `base`, not in the dev target.** An installation that migrates only in the development build
  would have moved the error instead of fixing it.
* **Migrations are still in one transaction** (`Will assume transactional DDL`).
  A failed migration leaves the schema unchanged and the container not
  starting; that is the right order: better a container that does not come up and
  says so in the log than one that runs and answers every request with 500.

## Consequences

**Good:** `docker compose up -d` and `restart` suffice. An update can no longer leave the schema
behind. Verified, not claimed: schema deliberately rolled back by one revision,
only `restart`; the installation pulled itself to `head` and answered with 200.

**Price:** The schema now actually changes at startup without anyone watching.
Whoever wants a backup beforehand makes it beforehand; the way is in the manual (A.8), and the
migration itself can be run backwards (`alembic downgrade`).

**What remains:** A restore from a backup is still run by hand, and that is right:
a step back in time is not a startup routine.
