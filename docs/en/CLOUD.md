# Cloud operation

Target topology for the central server. **Why** it looks this way is in ADR-0025;
this file only describes what is being built.

Status: 2026-09-06 · **Built and measured through on `ubuntu-8gb-fsn1-1`** (WP-180, 183a/b,
184, 185, 187, 188). Open: WP-186 (node without hub) and WP-189 (network camera).

**What could not yet be verified because the customer machine is missing:** a real
Let's Encrypt certificate, a port scan from outside, a real reboot. Everything else ran
with two instances side by side.

## The machine

| | |
|---|---|
| Host | `ubuntu-8gb-fsn1-1`, Hetzner vServer (KVM), Falkenstein |
| IP | 168.119.98.253 |
| Specs | 4 vCPU · 7.6 GiB RAM · 8 GiB swap · 150 GB |
| System | Ubuntu 26.04.1 LTS |

This machine is the **dev** box from the three-machine plan of WP-180
(prod · dev · hub).

**The customer instances go on a machine of their own** (decided 2026-09-06). It has
not been ordered yet. Then there are four: dev, prod, **customer**, hub.

**Capacity, measured on 2026-09-06, and the estimate was four times too high:**

| | per instance |
|---|---|
| backend | 128 MiB |
| db (Postgres + TimescaleDB) | 90 MiB |
| frontend (standalone build) | 33 MiB |
| mqtt | 1 MiB |
| **Total** | **~250 MiB** |

**This is an idle value with an empty database, and it should be read that way.** Under load
mainly Postgres grows: time series, compression, continuous aggregates. The number
therefore does not say "30 customers fit on it" but: **the base consumption is no obstacle, and
the machine is sized by the data, not by the number of instances.** For the
start, 8 GB with reserve is enough.

The images: `motherplant-frontend` 303 MB, `motherplant-backend` 416 MB.

## The vocabulary

| Word | What it is |
|------|------------|
| **Node** | the **ESP32** with sensors and actuators |
| **Hub** | the **machine on which the platform runs**: backend, database, broker, UI |

**"Hub" is a role, not a place.** The central Hetzner server is a hub. A Raspberry
at the customer would be one just the same. A node is never a hub.

## Two operating forms, and nothing in between

A customer chooses one. They exclude each other: **there is no hybrid form and no
mirror operation** (ADR-0025, decision 1).

| | **Form A: local** | **Form B: remote** |
|---|---|---|
| Hub | at the customer | the central one on Hetzner |
| Node sends to | the hub in the own network | directly to Hetzner |
| Cloud | **none** | is the entire system |
| Switching path | yes, complete | **no** |
| Camera | yes (USB) | **not today** (WP-189) |
| Internet needed | no | yes |

### Form A: local

```
Customer
┌──────────────────────────────────────────────┐
│ Node ──MQTT──▶ Hub ──▶ Actuators             │
│                 ├─ Safety + Gateway          │
│                 ├─ Database · UI             │
│                 └─ Camera (USB)              │
└──────────────────────────────────────────────┘
        no connection to Hetzner
```

The state of today, unchanged: this is how the user operates the system themselves. Runs fully without
internet (ADR-0001). **Gets no cloud connection.**

### Form B: remote

```
Customer                  Hetzner
┌──────────┐              ┌──────────────────────────────┐
│ Node ────┼──MQTT/TLS───▶│ Customer's instance          │
│ Node ────┤              │ Measure · Analyze · Explain  │
│ Node ────┘              │ Recommend — no switching     │
└──────────┘              └──────────────────────────────┘
```

No device at the customer except the nodes. **There is no actuator path**, neither in the
UI nor in the API: not "currently unreachable", but nonexistent.
Recommendations (§55) arise as usual and are implemented by a human by hand.

If the line fails, the node buffers and delivers later. How long and what happens afterwards
is decided by WP-186.

**And Form B has no camera today.** The only camera driver is `camera_v4l2`, a
USB camera on a hub. Without a camera there is no reference image (§26), without a reference image no
image analysis (ADR-0019), and per Spec §77.3 that is exactly the biggest function that
would be usable without actuator access. **WP-189 is therefore the condition under which Form B is a
product**, not an ingredient.

### What is not being built

`ARCHITECTURE.md` knows a third mode `LOCAL+CLOUD`: the hub is the truth, the cloud
gets a copy. **That is not being built.** It would be a reconciliation of two data sets
including conflicts, ordering and partial failures, and the gain would be remote access for
customers who already have everything.

## Layout of the server

```
                    Internet
                       │
              ┌────────┴────────┐
              │  nginx          │  own Compose project `motherplant-edge`
              │  edge proxy     │  TLS · distributes by hostname
              └──┬───────────┬──┘  is attached to EVERY instance network
                 │           │
    site-001_default    site-002_default      ← own network per instance
    ┌─────────────┐    ┌─────────────┐
    │ frontend    │    │ frontend    │  alias: site-00N-frontend
    │ backend     │    │ backend     │
    │ postgres    │    │ postgres    │
    │ mosquitto   │    │ mosquitto   │  port 8883+N on the host
    └─────────────┘    └─────────────┘
     own volumes        own volumes
```

One Compose project per customer, from the **same** images, with `docker-compose.prod.yml` plus
`docker-compose.instance.yml`. It is created with `scripts/instance.sh`, never by hand.

**Separation is done by the operating system, not by code.** There is no `tenant_id` and
there will not be one as long as ADR-0025 applies.

### Why every instance has its own network

The first draft had a shared edge network in which all frontends hung. **That is
not a boundary.** The frontend forwards `/api/*` inside the container to its backend
(WP-016b), so whoever can call `http://site-002-frontend:3000/api/v1/…` talks to
the backend of site-002. The login sits in front, but the **network path** is open, and
that is exactly what "one instance per customer" is supposed to close. A taken-over container of one customer
would have had reach to all the others.

Now no instance sees another; only the proxy sees all. Verified: the instances
sit in different subnets and cannot resolve each other.

### What Compose gets right by itself

Compose registers volumes and networks under the **project name**: `site-001_db-data`,
`site-001_default`. Separation is thus the normal case and not an extra: the gain
for the sake of which ADR-0025 chose "one instance per customer".

**The trap next to it:** `docker-compose.yml` hard-codes `name: motherplant`. Without `-p`
every call touches the production instance. `scripts/instance.sh` always sets it.

### The commands

```
scripts/instance.sh anlegen <instance> <hostname> <email>
scripts/instance.sh liste          instances, services, proxy attachment
scripts/instance.sh pruefen        reachable? (for a cron job, the return value counts)
scripts/instance.sh heilen         attach the proxy to all instance networks again
scripts/instance.sh sichern        back up AND restore
scripts/instance.sh aktualisieren  build once, all run the same
scripts/instance.sh loeschen <instance>
```

(The sub-commands are German words: `anlegen` = create, `liste` = list, `pruefen` = check, `heilen` = heal,
`sichern` = back up, `aktualisieren` = update, `loeschen` = delete, `zertifikate` = certificates.)

### The trap you need to know

**A `docker compose up -d --force-recreate proxy` takes the proxy out of all
instance networks.** A server **reboot** does not do that; it keeps them (verified).

Since the variable upstream this is a **disruption** instead of an outage: the affected
instance returns 502, the neighbors keep running. Visible in the `PROXY` column of
`instance.sh liste`, fixed with `instance.sh heilen`.

**Why it cannot be done differently:** nginx resolves a fixed upstream name when loading the
configuration. With a fixed name, a single missing instance would have prevented the whole
proxy from starting; reproduced in the test run, where not a single
instance answered any more.

### What follows from it

- **The topic tree remains unchanged.** `grow/{grow}/…` from `docs/MQTT.md`: two customers
  with `grow/001` do not collide because they are two brokers.
- **The data model remains unchanged.** No migration, no rebuild of the queries.
- **Backup is per instance** (ADR-0016). Deleting a customer means: stack gone, volume gone.
- **There is no analysis across all customers.** That is the price, not a defect.

## What an instance is called

**`site-001.motherplant.io`**, counted up (decided 2026-09-06).

**Why not the obvious ones:**

* **`grow`** is taken in the data model. A grow is a first-class object, and **one
  instance contains many of them**: `grow-001.motherplant.io/grows/7` would be an invitation to
  misunderstanding.
* **`kunde` / `customer` / `client`** names the relationship, not the thing. It appears in
  every address bar a customer sees, and only tells them that they are one.
* **`tenant`** is jargon and moreover describes something that expressly does not exist here
  (ADR-0025: no multi-tenancy in code).
* **`inst` / `instance` / `node`** is infrastructure vocabulary. `node` is additionally
  taken: that is the ESP32.

**`site` is free** (it does not occur anywhere in the backend, verified) and simply means: the
place where something grows. Neutral, English, not a technical term.

**Three digits with leading zeros**, because that is the house convention: `docs/MQTT.md`
writes the grow number as `001`, "because a number is easier to configure on an ESP32 than
a UUID".

**The price, explicitly:** a counted address reveals how many customers there are and in
which order they came. Whoever is `site-002` knows they were the second. That is
the price for "countable" and acceptable here: it is not information from which anyone
gains access.

**The name is technical and never changes.** If a customer later wants a nice name of their own,
it comes as a second name **alongside** (CNAME), not instead of it. An
identifier that can be renamed is not an identifier, and a move would affect DNS,
certificate, broker ACL and every configured node at once.

## The security state: what applies today and what must apply

**No customer goes onto this server before WP-183 is complete.** Today's
default values are built for a home network and are each well justified there:

| | State | where |
|---|---|---|
| Role check | **done**: the three P0 findings have been fixed since 2026-09-01, each with a regression test | WP-078b |
| Public + open | **done**: `MOTHERPLANT_PUBLIC_INSTANCE=true` requires login and node token, otherwise the system does not start | WP-183a |
| MQTT | reachable via one port, TLS with Let's Encrypt; **credentials per node missing** | WP-213 |
| TLS UI | own CA, no ACME; ADR-0017 has its addendum | WP-184 |
| Rate limit at ingest | **done**: 600 values per minute and node, configurable, 429 above | WP-183b |
| Secrets | plain text in the `.env`, now `600`; no secret store | WP-183b |
| Firewall | **instructions are below**; to be set up when setting up the machine | WP-185 |

**The most important line is the second.** All protection mechanisms exist and are
`false` in the defaults, each one well justified (ADR-0008: a secure
default that makes a fresh clone unusable gets switched off and never looked at again). The real risk was therefore never a missing protection, but
a system on the internet in which the existing ones are off, and none of the switches knows that
it has meanwhile become public. Since WP-183a one of them knows.

**`BIND_ADDRESS` is `127.0.0.1`** and stays there: access runs via the
reverse proxy. Only it listens on 80 and 443.

## Operation

Everything via `scripts/instance.sh` (see above). What to know about it:

- **Updating builds once and runs all.** One build per instance would not only be slow
  but dangerous: two instances would run on different versions, and the log would say
  nothing about it. Migrations run at startup (ADR-0023).
- **A way back** is to check out the previous version and run the same command again.
  **The database does not come along** — a migration that removes columns cannot be
  reverted. Before an update with a migration a backup belongs in front, and that is not
  an empty phrase.
- **Backup:** every instance backs itself up (WP-037b, into its own volume).
  `instance.sh sichern` additionally does the **restore**: a backup that was never
  restored is a guess. Verified: "1 rows in 28 tables
  match".
- **Monitoring:** `instance.sh pruefen` in a cron job. It checks **from outside via the
  proxy**, not via `docker ps`: a container can run and still be unreachable,
  and that was exactly the state after a `--force-recreate` of the proxy: four of
  four services `Up`, and the instance answered with nothing.
  **Delivery to a channel is deliberately missing.** The channels live in the system
  (WP-111/112), and a monitoring that needs the monitored service to report
  does not report exactly when it matters.
- **Restart:** all services are on `restart: unless-stopped`; a reboot of the
  machine brings everything up, and the proxy keeps its network connections.
- **Deletion:** `instance.sh loeschen` requires the instance name as confirmation and
  removes containers, volumes, certificate, site file and directory. **Not** removed
  are the DNS entry and the backups at the remote target: those lie outside the
  machine and are there precisely to survive a deletion.

## How a node sends

**The edge of the machine decides the default** (WP-211, WP-219). The switch is in
the `.env` of **every instance**:

```
MOTHERPLANT_NODE_TRANSPORT=MQTT     # default with an own edge proxy (instanzen/EDGE = container)
MOTHERPLANT_NODE_TRANSPORT=API      # default at the host edge, and for networks without 8883
MOTHERPLANT_NODE_MQTT_HOST=site-001.motherplant.io
MOTHERPLANT_NODE_MQTT_PORT=8883
```

**Why the edge decides this.** The one port 8883 for all instances exists only in the
own edge proxy (`stream` + `ssl_preread`, WP-211). If the machine's nginx forms the
edge, nothing listens there, and `MQTT` would have written an address onto every new node's board
behind which nobody is. Such a node runs and stays silent.

**`instance.sh pruefen` checks it too:** with `MQTT` with a real connection to
`<hostname>:8883`. An instance whose web UI answers is thus not necessarily one
whose nodes arrive.

**It does not decide what the system accepts**: both paths always remain open, and
both have the same rate limit (`MOTHERPLANT_INGEST_MAX_PER_MINUTE`; the image path of the
edge cameras has its own, `MOTHERPLANT_INGEST_MAX_IMAGES_PER_MINUTE`). It decides
**what the setup path writes onto the board.**

**It changes nothing on already set-up nodes.** What is on a board stays there;
whoever wants to switch sets the node up again.

### One port for all instances

```
                        Internet :8883
                              │
                   ┌──────────┴──────────┐
                   │  nginx stream       │  ssl_preread: reads the name
                   │  (does NOT          │  from the TLS handshake and
                   │   decrypt)          │  distributes the TCP stream
                   └──┬───────────────┬──┘
          site-001-mqtt:8883   site-002-mqtt:8883
```

Before, it was one published port per customer (8883, 8884, …), a line that grows with the
number of customers and has to go into every firewall. And nothing listened behind it, because the
TLS listener does not start without certificates.

**The broker holds its certificate itself**, because `ssl_preread` does not decrypt. It
gets the Let's Encrypt certificate of the instance mounted read-only
(`MQTT_TLS_DIR`).

**The node trusts the public roots from its image** (`src/trust_roots.h`),
the same ones the HTTPS path uses. Sending a PEM via `SET mqtt.ca` does not work:
the line limit of the setup protocol is 192 bytes (`MAX_LINE_BYTES`, WP-221), a
root certificate is about ten times as long.

### Certificate renewal: the broker is restarted

**Mosquitto does not reload certificates.** After a renewal by certbot the
broker would keep working with its old copy, and after 90 days run into an expired
certificate, on a day on which nobody changed anything. All nodes then fall silent
at the same time.

**At the host edge a certbot deploy hook handles this** (WP-212):
`/etc/letsencrypt/renewal-hooks/deploy/motherplant-broker.sh` is written by
`instance.sh anlegen` **and** `instance.sh aktualisieren`, finds the instance
via `RENEWED_LINEAGE` and restarts **only its** broker. It logs to `syslog`
(`journalctl -t motherplant-broker`).

**No cron job any more.** The workaround was a monthly restart of all brokers; that costs
node connections for a procedure that is needed four times a year. By hand it still works:

```bash
cd /opt/motherplant && sudo bash scripts/instance.sh zertifikate site-001
```

**And `instance.sh pruefen` notices if it goes wrong anyway:** it compares the
serial number of the certificate that the broker delivers on 8883 with the file under
`/etc/letsencrypt/live/<name>/`. If they differ, the broker runs on an old copy;
that is an error, not a hint.

**At the container edge the gap remains open:** there certbot runs in a container and
cannot reach `docker compose` without getting the Docker socket, and that is the
access to the whole machine. There the manual command or a cron job still applies.

### Credentials per node

**Every node has its own broker account** (WP-213, ADR-0028): the username is its
identifier, the password is its node token, the same secret it sends over HTTPS in the header
`X-Node-Token`. No second secret, no second life cycle.

The ACL allows it **its own branch and nothing else**:

```text
pattern write grow/+/node/%u
pattern write grow/+/node/%u/#
pattern read  grow/+/node/%u/#
pattern read  grow/+/hub/#
```

The backend writes `passwd` and `acl` from the database into a volume that the broker mounts
read-only (`MOTHERPLANT_MQTT_AUTH_DIR`); the broker watches the files
and reloads them with `SIGHUP`. **The database is the truth**; the files are created
at backend start and anew with every token.

**An account is created only when a token is generated.** Afterwards the plain text no longer exists
(ADR-0008); a node from the time before keeps running via the shared account until
its token is renewed:

```bash
# Once per node, then run the wizard again
curl -X POST https://site-001.motherplant.io/api/v1/nodes/<node>/token
```

**What is still open: the shared account remains reachable.** The bridge in the backend
needs it (it is not a node), and a node still running with it would otherwise fall silent immediately.
`GET /api/v1/health` therefore counts how many nodes have their own account;
as long as it does not say "all", the protection is not complete.

## Firewall

**Four ports, nothing else.** The rules belong in the **Hetzner Cloud Firewall**, not
on the machine:

| Port | Purpose |
|------|---------|
| 22 | SSH; better restricted to your own address |
| 80 | ACME (HTTP-01) and the redirect to 443 |
| 443 | the UI |
| 8883 | MQTT over TLS: at the container edge **one port for all instances**, distributed by SNI (WP-211); at the host edge the port of the broker, so **one per instance** (WP-222) |

**`ufw` is not a substitute here but a trap.** That is already in `.env.example` and
deserves repeating here: **Docker writes its forwardings directly into `nftables`
(DNAT), and they take effect before the rules of `ufw`.** A published port is thus
open while `ufw status` reports "deny", and that is exactly the case that ADR-0008 calls the
most dangerous: not an open system but one that you believe to be closed.
A firewall **in front of** the machine does not have this problem.

**A rate limit sits in front, not behind** (WP-191). The site templates bring
two `limit_req` zones per instance: one for everything (20 r/s, buffer 60: a page load
makes fifteen simultaneous calls) and a strict one for the **firmware download**
(6/min, buffer 2), which has been reachable without login since WP-224 and costs about 1 MB per call.
Rejection is with **429**, not with the nginx default 503: a 503 tells a
node "the system is broken".

`instance.sh aktualisieren` rewrites the site at the host edge from the template, otherwise
a change to it never reaches a running instance.

**1883 and 5432 and 8000 and 3000 do not belong on the list.** They hang on
`BIND_ADDRESS=127.0.0.1` anyway; the firewall is the second line, not the first.

**It has to be checked from outside, not in the configuration.** A port scan from a foreign
network, after setting up every new instance. Whoever reads the rules checks what they
meant.

**What can be checked from the machine itself, and how** (WP-191). Not `ufw status` but
the two questions that matter:

```bash
# 1. Who listens on an address other than 127.0.0.1?
ss -tlnp | awk 'NR>1 {print $4}' | grep -vE '^127\.|^\[::1\]' | sort -u

# 2. What has Docker published via DNAT, independent of any firewall?
sudo nft list ruleset | grep -E 'dnat to' | grep -v 'daddr 127.0.0.1'
```

The second is the more important: a line **without** `ip daddr 127.0.0.1` in front is a port
that Docker forwards on **all** addresses. This distinction is exactly what you do not see in
`docker ps`.

**Measured on `<VPS-IP>` on 2026-09-07**, and the list there is longer than the
table above, because foreign services run on the machine:

| Port | Purpose | From |
|---|---|---|
| 22 | SSH | system |
| **25** | Postfix | system; **whoever closes it takes the machine's mail away** |
| 80, 443 | nginx (website, foreign applications, instances) | system |
| 8883 | broker of `site-001` | Docker, on all addresses (WP-222) |

`3101` (frontend) and `5432` (a foreign database) appear in the DNAT **with**
`ip daddr 127.0.0.1`, so only locally. That is the state you want.

**A firewall from a template does damage here.** The table at the beginning of this
section describes a machine on which **only** motherplant runs. This one is
not that.

## Secrets

An instance's `.env` contains the database password, broker password, the one-time key
of the first access and every API key. **It must be `600`.** `scripts/install.sh`
has created it that way since WP-183b and reports it if an existing file has other permissions; it does not
change it, because a second run does not touch an existing `.env`.

**This is not a secret store**, and that is deliberate: with one instance per
customer the secrets are separate anyway, and a store that runs on the same
machine moves the problem instead of solving it. If there is one, it becomes a
decision of its own, and then for all instances at once.

## Legal

From the first customer on, foreign data lies on this machine: data processing agreement,
retention periods, access, deletion. **Open and to be decided by the user.**

**The AI provider is not part of it.** It remains a setting **per customer in their own
instance** (decided 2026-09-06), the same attitude as ADR-0005, which however since WP-501
no longer describes a running provider mechanism (the Grow Coach and with it the
entire AI provider layer have been removed). That remains a direct gain from "one instance
per customer": there is no central decision about whose data goes where, because there
is no shared configuration. A future AI surface would make the same decision per
customer anew.

## Decided on 2026-09-06

1. **A separate machine for the customer instances.** Not this one. It is bought only after
   the consumption measurement from WP-185.
2. **`site-001.motherplant.io`**, counted up. Reasoning above.
3. **No pre-flashed nodes.** ADR-0024 thus remains valid, and leaves one
   open question, see below.
4. **The AI provider remains open per customer**, in their own instance.

## Still open

- **Wildcard or one certificate per instance.** `*.motherplant.io` via DNS-01 needs
  API access to the zone; one certificate per instance works with HTTP-01 without it. Belongs to
  WP-184.
- **How a customer in Form B sets up their first node.** They have no hub, and
  pre-flashed nodes are not supposed to exist, so both things that ADR-0024 provides for are missing.
  Belongs to WP-186 and is worked out there.
- **Text to cloud AI providers.** For images there is a block, for text there is not.
