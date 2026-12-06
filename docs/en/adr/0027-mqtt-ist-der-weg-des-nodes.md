# ADR-0027 — MQTT is the node's path, HTTPS the justified exception

**Date:** 2026-09-07 · **Status:** accepted · **Spec:** §6, §45, §58
· **WP:** 210, 211, 219, 222 · **Decided by the user on 2026-09-07**

> "Then you now decide whether MQTT or the API is used."

## Context

**Within two days this question changed its answer three times**, and each
change was justified on its own:

| | Decision | Reason |
|---|---|---|
| 2026-09-06 | ADR-0026: **HTTPS** | The MQTT path was dead on the customer machine, the HTTPS ingest long built |
| 2026-09-07 | WP-211: **MQTT**, default | Demanded by the user; over HTTPS there is no path **to** the node |
| 2026-09-07 | WP-219: **HTTPS** at the host edge | Nothing listened on 8883 there; a node got an address with no counterpart |
| 2026-09-07 | WP-222: **MQTT**, at both edges | The broker publishes its port; checked live |

**The damage lay not in the choice but in its mobility.** Half a day went
because a correctly set-up node stayed silent: it had the broker address of an
installation whose broker was not reachable from outside. Two equivalent paths mean that
with every error it first has to be clarified which one currently applies, and that every check, every
manual and every wizard has to carry both cases.

## Decision

**MQTT over TLS is the path over which a node talks to its installation.** The default for
every new instance, at every edge, without case distinction in the setup path.

Verified on 2026-09-07 on `site-001.motherplant.io` (WP-222):

```text
ss -tlnp                     → LISTEN 0.0.0.0:8883
openssl s_client -tls1_2     → TLSv1.2, CN=site-001.motherplant.io, Verification: OK
Chain                        → YE1 → Root YE → ISRG Root X2  (X2 is in src/trust_roots.h)
mosquitto_pub over 8883/TLS  → CONNACK (0), PUBLISH
instance.sh pruefen          → "Broker reachable on 8883"
```

**Why MQTT and not HTTPS**, although ADR-0026 decided the other way round:

1. **There is a path to the node.** Availability (`/available`, retained), actuator commands
   (`.../set`) and the OTA order (`.../ota`) are deliveries **to** the device. Over
   HTTPS the node would have to ask, which is a design of its own, no longer a field (WP-210,
   point 3).
2. **The status is contained in the protocol** and retained. Over HTTPS it would be missing entirely, and
   a node would deliver measurements while the installation showed "firmware not yet reported"
   (WP-209, finding 1).
3. **The arguments of ADR-0026 were descriptions of a state, not properties**; the
   assessment in WP-211 checked that: the broker was dead because nobody had made it
   reachable, not because it was not possible.

## What happens to the HTTPS path

**It stays, as a named exception with a use case**, not as a second
equivalent path:

* **`MOTHERPLANT_NODE_TRANSPORT=API`** is for networks from which 8883 does not go out
  (corporate networks, guest WLAN with port filter). Whoever sets it does so deliberately and knows that
  they thereby forgo actuator commands and OTA.
* **`POST /api/v1/measurements` stays open.** Switching it off would gain nothing and
  make every already set-up node silent; the endpoint is checked, limited and
  token-bound (ADR-0008, WP-183b).
* **The ingest path of the edge cameras (`/api/v1/ingest/...`) is unaffected.** A
  Raspberry Pi uploads images; that is no node transport and never was one.

**What no longer happens:** an edge-dependent default. `node_transport_vorgabe()` from
WP-219 is gone again with WP-222; it was the answer to missing infrastructure, and
such answers belong in the infrastructure, not in a branch in the script.

## Consequences

* **One port per instance at the host edge** (8883, 8884, …). At the container edge it stays
  one port for all (SNI, WP-211). The stream router for the host edge is
  WP-206 and becomes due only with the second instance on a machine.
* **`instance.sh pruefen` checks the nodes' path too**, with a real connection, not
  with an assumption. That is the lesson from this day: the check was green while no
  node could arrive.
* **All nodes of an instance share one broker password.** That is the open flank
  (WP-213, point 3 from WP-211) and the only point where the HTTPS path is better: there
  each token belongs to one node (ADR-0008). It is an ADR of its own, and it does not change this
  decision; it makes it complete.
* **Certificate renewal remains a known gap:** Mosquitto does not reread certificates,
  `instance.sh zertifikate` restarts the brokers, and the cron job for it is in
  `docs/CLOUD.md` (WP-212).

## Rejected

* **Removing the HTTPS path.** It costs nothing as long as it is not the default, and it
  is the way out for a network that does not let 8883 out. Deleting code that has exactly one
  named task is no tidying up.
* **Leaving both paths equivalent.** That was the state that cost this half day.
