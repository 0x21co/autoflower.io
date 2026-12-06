# ADR-0008 — Node tokens are optional, but not secretly so

**Date:** 2026-08-27 · **Status:** accepted · **Spec:** §49, §58

## Context

Spec §58 demands authentication for nodes. Since the first draft the data model has carried
`Node.token_hash` with the comment "plaintext is never stored", but **nothing**
set or checked it.

At the same time Spec §49 demands the simulation mode: the platform must be runnable without hardware
and automatically testable. A fresh clone should run with
`docker compose up` and accept measurements.

These two requirements pull in different directions. Four possibilities:

**A: Token always mandatory.** Secure, but the simulation mode is dead: every scenario,
every test and every first start would need a token beforehand. §49 would be violated.

**B: Never a token.** The convenient way, and the reason `token_hash` sat
unused in the database for two months.

**C: Token mandatory, but switched off in simulation mode.** Sounds right but is
the worst variant: the security check depends on the operating mode, and nobody ever
checks whether it works in a real emergency. A protection that runs only where
it is never tested is none.

**D: Token always possible, enforcement a decision of its own.**

## Decision

**D.**

1. `POST /nodes/{id}/token` generates a token. The plaintext is returned **once**
   and never again; only a hash is stored
   (`sha256`, with salt in the stored value).
2. `POST /measurements` and `POST /measurements/batch` accept a token in the
   header `X-Node-Token` and **always** check it when one is sent. A
   wrong token is rejected with 401 even if tokens are not enforced: a
   wrong secret is always an error, never "fine, then without".
3. Whether a token is **required** is decided by `MOTHERPLANT_REQUIRE_NODE_TOKEN`
   (default `false`), independent of the operating mode.
4. `GET /health` states whether tokens are enforced. Whoever believes they operate a protected
   system should be able to check without reading the configuration.

## Rationale

**The check always runs, the requirement is configurable.** The same code path
is thereby executed in simulation operation and in a real emergency; the difference is a
configuration, not a second path. That is the point where D differs from C,
and the whole reason for this decision.

**The default is `false`, and that is stated everywhere.** A guessed secure
default that makes a fresh clone unusable is switched off and never looked at again.
An open default that is loud gets switched on. That is why `/health` states it, `.env.example` explains it,
and `docs/DEVELOPMENT.md` says when to switch it on.

**Not secretly means: the state is readable.** The most dangerous case is not
an open system but one believed to be closed.

## Limits, named explicitly

- **MQTT is not covered.** The broker allows anonymous connections
  (`docker/mosquitto/mosquitto.conf`). Anyone on the same network can feed in
  measurements. For Local First (ADR-0001), one box, one home network, that is
  acceptable; as a decision, not as an oversight. Broker authentication and TLS
  are WP-038b.
- **`sha256` without iterations.** A node token is a 256-bit random value, not a
  password chosen by a human; there is nothing to guess, and a
  dictionary attack has no foothold. A slow hash (bcrypt, argon2) would
  here only slow down the ingest path a node uses every second. For
  **user** passwords (WP-031) the opposite applies, and there a slow hash is
  mandatory.
- **No expiry, no permissions.** A token is valid until replaced or removed. A
  role model belongs to WP-031.

## Consequences

- Whoever builds a new ingest path must check the token. The path via
  `require_node_token` is the only place that decides this.
- A node whose token is lost gets a new one via
  `POST /nodes/{id}/token`, which replaces the old one. There is no way to learn the old one,
  and that is intended.

## Addendum 2026-09-06 (ADR-0025, WP-183a): the premise has changed

This ADR was written under the assumption "one box, one home network". It still applies
to form A (local). For **form B**, where the system stands on the internet and nodes send directly
to it, it does not.

**Decision 3 remains unchanged:** the default is `false`, and the requirement is a
setting of its own. The reasoning for it has not become weaker but stronger:
a guessed secure default would have cost the simulation mode (§49) and would have been
switched off.

**What is added is a latch rather than a stricter default.**
`MOTHERPLANT_PUBLIC_INSTANCE=true` requires `require_node_token` **and** `require_auth`;
if one is missing, the system does not start (`core/config.py`). That is the same attitude as
"not secretly", one step further: the state is not only readable, but a
public system cannot even accept the wrong one.

**The limit "MQTT is not covered" is partly resolved.** WP-038b brought
broker credentials (`MQTT_PASSWORD`), and `/health` warns when
`require_node_token` is on while the broker stays anonymous. For form B both belong
together: credentials **per node** and ACLs are WP-186, and only with them is the
limit closed completely.
