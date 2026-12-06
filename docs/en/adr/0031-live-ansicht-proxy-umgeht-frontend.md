# ADR-0031 — The live view bypasses the Next.js rewrite, going directly from the edge proxy to the backend

**Date:** 2026-09-10 · **Status:** accepted · **Spec:** §20, §24, §26 · **ADR:** 0025
(instance isolation), 0030 (rolling single images), 0017 (TLS at the edge) · **WP:** 261

## Context

WP-261 (ADR-0030) delivers a camera's live view as a never-ending
`multipart/x-mixed-replace` stream via `GET /api/v1/cameras/{id}/stream`. Until then
every API request went the same way: edge proxy (nginx) → frontend (Next.js) → backend, with
Next.js's built-in rewrite proxy (`rewrites()` in `next.config.ts`, WP-016b) handling
the second hop.

**On the real edge node (`site-001`, camera `cam-canopy`, 2026-09-10) the
live view failed reliably**, although backend and Pi both ran flawlessly and
configuration fetches arrived on time. The troubleshooting took several attempts:

1. First suspicion, a timeout that was too short: Next.js's rewrite proxy limits a
   connection to the backend by default to 30s (`proxyTimeout`,
   `next/dist/server/lib/router-utils/proxy-request.js`), shorter than the up to 60s that
   a remote edge node needs for its first image per ADR-0030.
   `experimental.proxyTimeout` raised in `next.config.ts`: the error remained.
2. Nginx's error log showed the actual cause:
   `upstream prematurely closed connection while reading response header from upstream`
   : the frontend aborted the connection **before** any response headers
   arrived at nginx, and after seconds, not after a timeout value.
3. In the source of the rewrite proxy (`proxy-request.js`) the reason was found: for an
   ordinary (short) request it treats the connection as **finished** as soon as its
   own request to the backend (`proxyReq`) counts as "closed", and then closes
   the **entire** proxy connection, including a response still running back
   to nginx/browser. With a normal, quickly completed API response this
   is never noticed. With a deliberately never-ending stream (ADR-0030) exactly this
   mechanism strikes too early: the connection is cut off long before a camera image
   ever comes through.

**That is no configuration value that can be turned up.** Next.js's built-in
rewrite proxy is built for ordinary request/response cycles, not for a
continuous stream without a defined end.

## Decision

**Exactly one path, `GET /api/v1/cameras/{id}/stream`, bypasses the frontend, going directly
from the edge proxy to the backend.** Both nginx templates
(`docker/proxy/site.conf.template` for the container edge, `site-host.conf.template`
for the host edge) get a `location` of their own, delimited by regex, which passes
only this one path directly to the backend container, with
`proxy_buffering off` (real streaming instead of collecting before passing on). Every
other path continues to run via the frontend.

**The login does not change.** The backend checks the session itself
(`auth_guard`), independent of the transport path; this place decides only which
container answers, not who may watch.

**Why this does not soften ADR-0025 (instance isolation):** `docker-compose.instance.yml`
deliberately denies the backend alias and port, "so that no path past the Next rewrite
arises" (WP-016b). This decision remains as a principle; the exception is
narrowly drawn and follows the same pattern that frontend and MQTT already use: an
alias **unique per instance** (`${INSTANZ}-backend`, container edge) or port
(`STREAM_BACKEND_PORT`, host edge). No container can thereby reach the backend of
*another* instance, exactly the property ADR-0025 demands. The
original worry ("a backend the proxy could see directly would be a path past the
rewrite") remains correctly stated but applies only if this path opens *every*
path; here it opens exactly one, which the Next rewrite structurally cannot
serve anyway.

**A variable of its own, `STREAM_BACKEND_PORT`, not `BACKEND_PORT`.** The latter has long been the default
for a single, local installation (`.env.example`, default
`8000`) and therefore stands unchanged in every customer instance `.env`; with the same name
for the new, per-instance-unique port, two instances on the same
host-edge machine would have inherited the same value and fought over port 8000.

## Rejected alternatives

**A: Raise `proxyTimeout` further or parametrize it differently.** Rejected: see
context; the observed abort has nothing to do with this value, it strikes long before
any conceivable timeout.

**B: Replace the Next.js rewrite proxy with a route handler implementation of its own**
that passes the streaming through itself (e.g. via an app-router route
handler with a manual `fetch` pipe). Rejected for this point in time: more code in the
frontend for a single path, while the edge proxy already knows this path for
every instance individually (it already writes `location` blocks per instance). Would remain
an option should the same Next.js mechanism prove an obstacle again elsewhere.

**C: Make the backend generally reachable behind an alias/port of its own, unique per instance**,
not only for this one path. Rejected: an unnecessarily broad
intervention for a single symptom; the narrower the exception, the easier it remains to
understand why it exists.

## Consequences

**Existing instances at the host edge need a `STREAM_BACKEND_PORT` added.**
`scripts/instance.sh aktualisieren` does that automatically (search for a free port,
entry in the `.env`) before it rewrites the nginx site.

**Existing instances at the container edge do not get the new `location` by themselves.**
As already noted for WP-191: `anlegen` writes `site.conf` once,
`aktualisieren` does not touch it at this edge. An instance created before this ADR
needs the site rewritten by hand (or a future WP that has
`aktualisieren` catch up on that for the container edge too).

**A second path to the backend is a second path to keep in mind with the next feature.**
Knowingly accepted, because the alternative, no working
live view at all for a camera on a remote edge node, is exactly the
actual purpose of WP-261 that this exception makes reachable in the first place.
