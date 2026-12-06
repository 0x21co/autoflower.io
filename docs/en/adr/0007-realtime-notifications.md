# ADR-0007 — The realtime layer notifies, it does not transmit state

**Date:** 2026-08-27 · **Status:** accepted · **Spec:** §23, §44

## Context

Spec §44 demands "additionally **WebSocket** for realtime data". The interface has so far
polled (`usePolling`, 3 s), and `GET /grows/{id}/dashboard` delivers the view from
§23 as **one coherent state** in one call: measurements,
target deviations, key figures, device states, alerts, all at the same point in time.

A WebSocket, in contrast, delivers individual events. That raises the question of how the
interface builds its state from them. Two ways are conceivable:

**A: The socket transmits state.** Every event carries enough data for the
interface to update its view from it. That is the usual design and
the answer to "realtime data" in the literal sense.

**B: The socket only reports that something has changed.** The interface then fetches
the same snapshot as before.

## Decision

**B.** Slim notifications go over the socket: type, time, affected
grow, a few identifying fields for classification. The state continues to be built exclusively by the
dashboard or series endpoint.

Concretely:

1. On connecting, the server sends a `hello` message with grow and server time.
   The client then fetches its state via REST, as before, only immediately.
2. After that notifications arrive: `measurement`, `device_state`, `action`, `alert`,
   `sensor_stale`. They say **what** has changed, not **how** the state now
   looks.
3. The endpoint is a **consumer** of the internal event bus (`EventBus.subscribe_all`),
   never a second producer. Whoever needs a new event publishes it on
   the bus; the socket then gets it for free.
4. Polling remains, at longer intervals, as long as the socket is up. It is
   the fallback, not the exception.

## Rationale

**Two ways of building the same state produce one that goes stale.** With A the
target deviation, the key-figure calculation and the stale detection exist twice: once in
`api/v1/grows.py`, once in TypeScript. If a formula changes (and §21 has ten of them),
both have to be found. The second path goes wrong silently, not loudly.

**The latency that counts is not the transmission.** Going from 3 s polling to ~50 ms
is achieved by B just as well: the notification arrives immediately, reloading costs
one call against a local database. The difference between 50 ms and 5 ms is
none for a human looking at a lamp.

**A coherent state is worth more than a current one.** With A the
view can show measurements from 12:00:03 next to a key figure from 12:00:01, because two
events arrive in arbitrary order. For a dashboard whose
whole point is "does temperature fit humidity fit VPD", that is a real disadvantage.

**Local First (ADR-0001) changes the calculation.** The bandwidth is the loopback, the
database sits next to it. Reloading is cheap. In a cloud setup with 200 ms
round trip A would be more attractive; then this decision is to be reviewed, not
carried forward.

## Rejected: server-sent events instead of WebSocket

SSE would have sufficed here: a back channel is not needed, and SSE reconnects by itself
and passes through every reverse proxy. But Spec §44 explicitly names WebSocket, and a
deviation from the spec without a technical reason is no improvement. Should a
reverse proxy cause problems later, SSE is the documented way out: the messages are
direction-free because the client sends nothing over the socket, so the switch would be a
transport matter and not a redesign.

## Consequences

- The event definition stays small and stable. A new field in the dashboard needs
  no change to the socket.
- In a storm of events (ingest from 100 sensors) the interface must not
  reload 100 times. The notifications must be coalesced client-side;
  that is the task of WP-016b and is to be solved there explicitly.
- The interface must show when the socket is gone. A view that
  silently shows old values is worse than one that says "not connected".
