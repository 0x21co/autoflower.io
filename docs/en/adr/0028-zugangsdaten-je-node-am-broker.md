# ADR-0028 — Credentials per node at the broker: the node token is the password

**Date:** 2026-09-07 · **Status:** accepted · **Spec:** §58 · **WP:** 213
· **ADR:** 0008 (node token), 0027 (MQTT is the way)

## Context

**All nodes of an instance today use the same broker password** (`MQTT_PASSWORD`).
A taken-over node can thereby read **and write** the topics of every other node of the same installation,
and measurements are the input of the control *and* of the Safety Policy
Engine. Whoever writes `grow/001/node/node-zelt-a` with 18 °C while it is 31 °C there
switches off the exhaust.

That is the point WP-211 left open as "point 3, not built", and the
only place where the HTTPS path is better: there each token belongs to one node
(ADR-0008). ADR-0027 made MQTT the nodes' path, **so this flank is no longer a
footnote.**

Today there is also **no ACL at all**: `mosquitto.conf` knows only `allow_anonymous`
and (since WP-038b) a password file with one user.

## Decision 1: The identity is the node ID, the password is the node token

No second secret. Since ADR-0008 the node has exactly one, the token that
`POST /nodes/{id}/token` returns once in plaintext, and it now becomes **both**:
`X-Node-Token` on the HTTPS path and `mqtt.password` at the broker, with `mqtt.user = <node_id>`.

**Why that is the core of the decision:** a second secret per node would have a
second life cycle (create, roll out, rotate, revoke), and the second one is the one
you forget when rotating. A node whose broker password still applies while its
token is revoked is exactly the state nobody sees.

**And it costs no firmware change.** `mqtt.user` and `mqtt.password` have existed since
WP-166a; a node with `0.3.0` on the desk can get its own credentials from now on.
That is no accidental advantage but the criterion on which the alternatives failed:
every solution that would have needed a new field would have brought every board back to the cable.

## Decision 2: Password file, generated from the database

The broker gets a `password_file` and an `acl_file` in a volume the backend
writes. When a token is created, the backend computes the Mosquitto hash
(`$7$` = PBKDF2-SHA512, 101 rounds, 12-byte salt, **verified on the component**, not
assumed: `mosquitto_passwd` and the own implementation give the same value) and
stores it in `Node.mqtt_password_hash`.

**The file is derived, not the truth.** It is rewritten from the database
when a token is created or removed, and at backend startup. That is the
invalidation rule §1 demands: a copy without a named rule is a
future bug.

**What that means for a restore, and it is no footnote:** the database carries only
hashes. A restore restores them, the file arises from them anew; the plaintext
is needed nowhere. Whoever restores only the volume and not the database,
however, has credentials without nodes; the file is overwritten at the next start. **The
database always wins.**

## Decision 3: The broker rereads because it checks itself

Mosquitto rereads `password_file` and `acl_file` on `SIGHUP`. The backend cannot
send a signal into another container, and should not be able to: a Docker socket in the
backend would be the access to the whole machine (the same consideration as in WP-212).

So the broker checks itself: `entrypoint.sh` starts, next to Mosquitto, a loop
that watches the modification time of the two files and sends `SIGHUP` on a change.
Ten lines of shell, no new dependency, no socket.

**Rejected: an auth plugin** (`mosquitto-go-auth` or similar) that asks the API. It would be the cleaner
architecture, one place for tokens, and brings two things that weigh more:
a third-party dependency in the broker (§5: dependencies are attack surface) and a
failure path that does not exist today: **backend gone, no node gets through any more.** Today
a node keeps delivering into the broker when the backend restarts.

**Rejected: Mosquitto's dynamic-security plugin.** It is bundled, so no
third-party dependency, but keeps its state in its own `dynamic-security.json`,
a second truth about the same nodes, maintained via control topics. The advantage
over a derived file would be small, the state doubled.

## Decision 4: The ACL allows a node its own branch, nothing else

```text
# The service itself (the bridge in the backend, MQTT_USERNAME): everything.
user <MQTT_USERNAME>
topic readwrite #

# Every node: only its own branch, and the hub state to read along.
pattern write   grow/+/node/%u
pattern write   grow/+/node/%u/#
pattern read    grow/+/node/%u/#
pattern read    grow/+/hub/#
```

`%u` is the user name, that is the node ID: **one rule for all nodes**, no line per
node. A file that grows with the number of nodes is a file that at some point no longer
matches.

**The actuator topics are deliberately missing.** An actuator channel publishes under
`grow/+/device/<device_id>/…`, and which device belongs to which node cannot be expressed
with `%u`; those would again be lines per node. Nothing is missing today: **in form B
there is no actuator path** (WP-186e, open), and the hub path in form A runs on the home network
without this ACL. When the actuator path comes, it comes with its ACL lines, and then it is
a decision with a use case, no preparation for an imagined one.

## Decision 5: First distribute, then switch over

The shared account stays, and it stays **deliberately** open:

* The bridge in the backend needs it (it is no node).
* A node still running with it would otherwise fall silent at the moment this change
  is rolled out, the same trap as with the TLS switch (WP-038c1).

**The protection is thus complete only when no node uses the shared account any more.**
That is no half solution but the order: `/health` counts how many
nodes have their own credentials and how many do not, and closing the shared account to nodes
is afterwards a task for the operator. **A state that is counted is
no forgotten state.**

## Consequences

* **Regenerating a token makes the node silent until it has it**, at the broker as at the
  HTTPS path. That was already so (ADR-0008) and now applies to both paths.
* **`Node.mqtt_password_hash` is a secret derivative in the database.** It belongs
  to the fields an export does not take along, and it appears in no log.
* **Migration:** one column, nullable. Nodes without a hash have no account of their own and continue
  via the shared one until their token is renewed.
* **The broker now has an ACL.** If the file is missing it starts as before; a broker
  that does not start because of a missing ACL would be an outage out of caution.
