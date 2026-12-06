# ADR-0017 — TLS for the interface: nginx as a separate, opt-in service

**Date:** 2026-08-28 · **Status:** accepted · **Spec:** §58 · **WP:** 038c2

## Context

The browser does not talk to the backend but to the frontend: the Next rewrite
`/api/:path*` → `backend:8000` (WP-016b) runs inside the container network. TLS "for the API" therefore means
TLS at the frontend port, and `next start`/`next dev` cannot do that. WP-038c1 (MQTT TLS) has
already set up a CA of its own and a server certificate (`scripts/certs.sh`); the question
for this package is only **what** terminates it.

## Decision

**nginx (`nginx:1.27-alpine`) as a separate, opt-in Compose service, not Caddy.**

Caddy brings automatic HTTPS via ACME/Let's Encrypt as its default behavior. For an
installation on a home network without a public domain (Local First, ADR-0001) that is not only useless
but a behavior that would first have to be actively switched off in order not to phone
home unwantedly. nginx has no such default behavior: one static configuration,
one certificate, one upstream. For the functionality needed here (terminate TLS,
pass the WebSocket upgrade through, forward to `frontend:3000`) it is the smaller,
more predictable solution.

**The same contract as with the MQTT TLS listener (WP-038c1, `docker/mosquitto/entrypoint.sh`):
the certificate **files** decide, not an environment variable.** `docker/nginx/entrypoint.sh`
checks `server.crt`/`server.key` and starts nginx only if they are there; otherwise an error with
the instructions, not silent operation without TLS.

**Opt-in via a Compose profile (`profiles: ["tls"]`), not always on.** Unlike with the
MQTT listener (which runs in addition to 1883 when certificates are present), this service
has no sensible operation without TLS: a reverse proxy that merely passes on, unencrypted, the same content
that `frontend:3000` already offers is no progress. `docker compose up`
therefore leaves it out; `docker compose --profile tls up` (or `up proxy`) starts it deliberately,
after `scripts/certs.sh` has run.

**The same CA as MQTT TLS**, no second certificate, no second trust decision for
browser or operator. The price of WP-038c1 (one CA, not an individual certificate, because of the
distribution effort with several devices) pays off here at no further cost.

## Measured, not assumed

Checked live against the running stack: TLS handshake with the root CA successful, `GET
/api/v1/health` reachable through the proxy (the Next rewrite remains the only way to the backend;
the proxy knows only `frontend:3000`, no second path), and, the actual risk point,
a real WebSocket connection to `wss://.../api/v1/ws` delivers the expected
`hello` message of the realtime layer (WP-016a/b). Without the `map $http_upgrade
$connection_upgrade` trick in `nginx.conf`, exactly that would have silently stopped working:
no error, just an interface that falls back to polling because the socket never connects.

## Limits, named explicitly

- **Browsers do not know the own CA.** The same warning as with MQTT TLS: `certs/ca.crt`
  belongs in the computer's certificate store, otherwise the warning remains, and a
  warning that is clicked away daily trains people to click it away.
- **No HTTP→HTTPS redirect, no port 80 in this service.** `frontend:3000` stays reachable in parallel
  unencrypted (development); switching it off is a decision of the
  operator (remove the port mapping), not of this package, the same attitude as with 1883
  next to 8883 (WP-038c1).
- **No certificate of its own for the proxy.** It uses the server certificate from
  `scripts/certs.sh`; a separate, narrower name list for the interface would be another
  certificate management for the same benefit.

## Consequences

- `scripts/certs.sh` must have run before `docker compose --profile tls up proxy`, otherwise
  `entrypoint.sh` aborts with a clear message instead of hanging in a restart loop.
- A future second reverse-proxy need (e.g. Let's Encrypt for a public domain,
  if F-002/F-005 ever allow it) is a decision of its own, not an extension of this ADR;
  the premise here (no public domain name, no ACME) applies only to the home-network target
  from ADR-0001.

## Addendum 2026-09-06 (ADR-0025, WP-183b): the premise does not hold for form B

This ADR stands on one sentence: "an installation on a home network without a public domain (Local
First, ADR-0001)". Everything else follows from it: the own CA, the rejection of Caddy's
automatic ACME, the opt-in service.

**For form A (local) the sentence applies unchanged.** The own CA stays, `scripts/certs.sh`
stays, and the MQTT TLS listener (WP-038c1) continues to depend on it.

**For form B (remote) it does not apply.** There is a public domain there
(`site-001.motherplant.io`), and an own CA would be harmful there instead of merely unnecessary:
the warning a customer clicks away daily trains people to click it away; that is already
under "Limits" in this ADR and was acceptable for the home network. For a customer who
never gets to know the installation any other way, it is not.

**What follows is a second path next to the first, not a replacement.** The section
"Consequences" provided for exactly that: "A future second reverse-proxy need
(e.g. Let's Encrypt for a public domain) is a decision of its own, not an
extension of this ADR." That decision is **WP-184**; what remains open there is only whether a
wildcard (`*.motherplant.io`, DNS-01, API access to the zone) or one certificate per instance
(HTTP-01, no DNS access).

**The trick remains the most important part.** `map $http_upgrade $connection_upgrade` in
`nginx.conf`: without it the WebSocket silently stops working, and the
interface falls back to polling without any error appearing. Whoever sets up the proxy anew checks that first and not last.

**And one point that comes from WP-183b:** `MOTHERPLANT_SESSION_COOKIE_SECURE` belongs
to TLS like the certificate. In a public installation it is mandatory; `Settings`
otherwise refuses to start (ADR-0025). A session cookie without `Secure` nullifies the
login requirement as soon as anything sends the browser to `http://` once.
