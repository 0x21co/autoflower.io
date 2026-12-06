# ADR-0015 — Platform updates: one command, no automatism

**Date:** 2026-08-28 · **Status:** accepted · **Spec:** §59 · **WP:** 039c

## Context

Spec §59 names for the platform "Docker update … migrations automatic". The code
has contradicted that literally since WP-002/WP-003: `backend/api/main.py` checks at startup whether the
schema matches the application and aborts with its own `SchemaMissingError` instead of migrating
itself. The docstring there already names the reason: "an application that migrates itself in operation
changes the schema at the moment when least anyone is looking."

This package (WP-039c) was to document the update path and first had to resolve this
contradiction, not silently pass over it.

## Decision

**"Automatic" means: a single, documented command, not a process that happens
unattended at startup.**

A platform update is:

```bash
git pull
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
docker compose -f docker/docker-compose.yml exec backend alembic upgrade head
```

Four lines, no confirmation per migration, no manual looking up of which revision comes
next; that is what "automatic" should mean for the user. What does **not**
happen: the backend does not migrate by itself at startup. The difference is not
convenience versus security but **where the moment lies at which someone looks**. An
update the operator triggers has an operator who is looking at the screen right then.
A restart after a power outage at three in the morning has none.

## Downgrade

```bash
docker compose -f docker/docker-compose.yml exec backend alembic downgrade <previous-revision>
git checkout <previous-commit>
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

**Measured, not assumed:** the complete chain of all 21 migrations (as of WP-039a) runs
through completely in an isolated throwaway database: `upgrade head`, `downgrade base`,
`upgrade head` again, without error. Every migration in this project has a working
`downgrade()`; that is thereby no longer a promise but verified.

**A downgrade discards data that arose under the newer schema; that is not
glossed over.** Migration 0021 (WP-039a), for example, drops the
`firmware_release` table on rollback together with all releases registered since. A downgrade is the
right way to undo a faulty release of the *software*, not a way
to preserve data that arose in the meantime.

## No Docker image tagging

There is (as of WP-039c) **no** registry from which `docker compose pull` would fetch a finished image;
`backend` and `frontend` are built locally from the source state (ADR-0006). An
"update via Docker" is therefore today a `git pull` plus `docker compose build`, not a
version change via image tags. That is no gap in this package but the honest state:
publishing to a registry is a decision of its own (namespace, signing, who may
publish) and waits for F-002 (license); distributing an image publicly before the
license question is settled would be the wrong order.

## Consequences

- Every new migration gets a `downgrade()` that actually runs. `upgrade head` is already
  checked automatically by every test run (`tests/conftest.py` builds the test database with it);
  `downgrade` is **not** part of `scripts/check.sh`, the same trade-off as with the
  `esp32dev` build (ADR-0014): running a full chain at every gate costs time without
  delivering new information for unchanged older migrations. The proof for *this*
  chain is a fresh test against a throwaway database (see above) and is repeated for future
  migrations, not automatically enforced.
- `docs/DEVELOPMENT.md` gives the four-line command verbatim so nobody has to
  piece it together.
- As soon as F-002 is answered and a registry exists, "pull image tag" replaces
  local building; this ADR remains valid for the question *when* to migrate, not *where*
  the image comes from.
