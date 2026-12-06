# ADR-0022 — Permissions are checked against path patterns, and the unknown is denied

**Date:** 2026-09-01 · **Status:** accepted · **Spec:** §57, §58 · **Does not replace:** ADR-0013

> **Number changed when merging.** This decision arose in parallel to
> [ADR-0020](0020-phasen-templates-eigene-tabelle.md) on a different branch; both
> had 0020. Unchanged in content.

## Context

Since WP-031b the role check has lived in a middleware and not at every endpoint. The
reason is in `api/auth_guard.py` and still applies: there are over a hundred endpoints, and
a duty that hangs on each one individually is missing at some point at one of them, the one that is newly
added.

The **implementation** of this correct decision was a string check:
`path.startswith("/api/v1/safety")` and so on. The code review of 2026-09-01 turned this into
three findings, and all three are the same error: a URL is not a string
but a sequence of segments:

1. **P0-1.** `api/main.py` additionally mounted the router **without a prefix**. The comment
   named as the reason that container health checks expect `/health` there; what was mounted was
   all of the roughly 130 endpoints. Under the second address no path began with `/api/v1`, no rule
   matched, and what remained was the coarse rule `operator`. `PUT /safety/{id}` thereby required
   `operator` instead of `admin`: five characters less in the URL, one role level less
   required, and at the boundary §34 calls the most important one.
2. **P1-4.** The line `("/api/v1/devices/actuate", Role.OPERATOR)` never matched the real path
   `/api/v1/devices/{device_id}/actuate`: the device ID sits between the segments.
   An `operator` could not switch a device, exactly what the role exists for.
   The test for it checked `/api/v1/devices/actuate`, a path that does not exist.
3. **P0-2.** `OPEN_PREFIXES = ("/api/v1/nodes/",)` exempted every path below it from the
   session requirement, with the reasoning that a sensor node has no cookie. Below
   `/nodes/` there is no ingest endpoint, however, but the **management**: creating a token
   (with plaintext return), deleting a token, triggering OTA. The ingest is at
   `POST /measurements` and was not exempted: with the login requirement switched on,
   it did not work at all.

## Decision 1: Comparison is on path segments, `*` stands for exactly one

The patterns in `RULES` are **relative to `/api/v1`** and are compared segment by
segment. `devices/*/actuate` matches `devices/exhaust-main/actuate` and not
`devices/actuate`; `devices` matches both because it is shorter, so the order of the
table continues to decide, and the operating path comes before the setup path.

### Why not the route itself

The obvious way would be to check against `request.scope["route"].path`; then
`/api/v1/devices/{device_id}/actuate` would be there, exact and without a pattern. That does not work: a
`BaseHTTPMiddleware` runs **before** the router, and `scope["route"]` is not set at that
point. The alternative would be to put the check behind the router, so again
at every endpoint, and thus back to the problem the middleware solves.

## Decision 2: What the table does not know gets `owner`

A path that does not lie under `/api/v1` requires the highest role.

That is the actual fix for P0-1. The second mount point was the occasion but not the
cause: the cause was that an **unknown** path fell to the **weakest** rule.
A permission table must err in the other direction. If someone builds a
second access again tomorrow, it is thereby a locked door instead of a hole.

The price is an endpoint that is unreachable without an entry, and that is the
desired price: it is noticed on the first call, namely the developer's.

## Decision 3: The node exception hangs on the token, not the path

`NODE_PATHS` names method **and** full path (`POST /api/v1/measurements`), and the
exception applies only if the call **sends along** an `X-Node-Token`. The token is still checked
by the endpoint (`api/node_auth.require_node`, ADR-0008); the middleware
only decides that a session is not the only possible answer at this one point.

Without the token condition the ingest path would be open as soon as `MOTHERPLANT_REQUIRE_NODE_TOKEN`
is off, and an exception for sensor nodes would become an exception for everyone.
`GET /measurements/series` is deliberately not in the list: that is a query from the
interface and not an ingest.

## Decision 4: The WebSocket checks itself, with the same function

`BaseHTTPMiddleware` passes on unchanged every scope whose `type` is not `"http"`.
For `/api/v1/ws` therefore neither the session check nor the access log nor
the correlation ID ran, and the endpoint checked nothing: `accept()` was its first line. Whoever
reached the port got, without login, every measurement, every alert and every switching action
with audit ID, and appeared in no log (§56).

The check is now in the endpoint, **before** `accept()`, and uses `auth_guard.authenticate`,
the same function as the middleware. Two versions would be two answers to the same
question, and the second would be the one you forget when changing. Rejection is with code 1008
(policy violation); accepting and closing immediately would look to the client like a
network error.

**This exception remains one.** Whoever builds a further non-HTTP access must do the same;
the middleware cannot do it for them.

## Addendum 2026-09-07 (WP-216): the exception list needs patterns too

Decision 3 fixes `OPEN_ENDPOINTS` as a set of **exact** method-path pairs. The image path
of the Camera Edge Node carries an identifier in the middle
(`POST /api/v1/ingest/cameras/{camera_id}/images`) and cannot be written down as an exact string,
the same situation as with the role rules that triggered this ADR.

`OPEN_ENDPOINT_PATTERNS` has been added next to the exact list, **not in its
place**: what is expressible exactly stays exact. Two rules apply to the patterns,
and both are the repetition of the error from Decision 3:

* **`[^/]+` and not `.+`**: a segment is a segment. Otherwise a path with
  further segments opens the very management route this ADR closed.
* **Anchored at both ends (`^…$`)**: a pattern without `$` is a prefix with more
  steps.

The token condition from Decision 3 continues to apply unchanged: only whoever sends an
`X-Node-Token` along is let through, and it is still checked in the endpoint. A test
holds that `POST /api/v1/nodes/{id}/token` stays behind the login.

## Consequences

* The role table has become shorter and more readable because the patterns are relative.
* A new endpoint under a new prefix inherits the coarse rule `operator`; a new
  endpoint **outside** `/api/v1` is locked until someone enters it.
* `api/main.py` mounts only `health.router` additionally without a prefix.
* The exception list `OPEN_PATHS` contains only full paths. A prefix opens everything
  below it, and what is added below later asks nobody.
* Not solved: the role check still knows only path and method, not the intent
  of a request. `PATCH /grows/{id}` changes the name of a grow **and** the
  autonomy level; the level is therefore checked in the endpoint. That stays so: a path does not
  always say what a request does, and a table that claims to is either too
  strict or too lax.
