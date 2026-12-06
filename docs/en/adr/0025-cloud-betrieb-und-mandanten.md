# ADR-0025 — Cloud operation: either local or remote, one instance per customer

**Date:** 2026-09-06 · **Status:** accepted · **Spec:** §1, §2, §49, §57, §58, §77.4
· **WP:** 183–189 · **Decided by the user on 2026-09-06**

## Context

Until today the platform is an installation on your own network: one hub, one home network, a
handful of named users. That is what Spec §1 says, it supports ADR-0001 (Local First),
and `docs/REVIEW.md` names it expressly as the yardstick: "There is no `tenant_id`, no
organization, no workspace in the whole backend, and that is no gap but
the decision from Spec §1."

**The user now wants production customers.** A central environment is to stand on a Hetzner server,
sensors are to send to it, and several customers are to run side by side. That reverses Spec §77.4,
where multi-tenancy is "considered and deferred for this state".

This reversal is recorded here so that the next session does not read the opposite in the
repo and roll it back. **§77.4 no longer applies from this ADR on; the reasoning there
remains worth reading because it names the price we now pay.**

Two things were to be decided, and they are not connected: **where the platform runs**,
and **how customers are separated from each other**.

## The vocabulary, so the decision is readable

On 2026-09-06 it turned out that the two words are confusable. They are
unambiguously used in the repo and are used here as follows:

| Word | What it is | Evidence |
|------|------------|-------|
| **Node** | the **ESP32** with sensors and actuators | `docs/MQTT.md`, ADR-0008 (`Node.token_hash`) |
| **Hub** | the **machine on which the platform runs**: backend, database, broker, interface | `ARCHITECTURE.md`: reference hardware Raspberry Pi 4/5 |

**"Hub" is a role, not a place.** The central Hetzner server is a hub, one that
stands in the data center and serves several customers. A Raspberry at the customer's would be just
as much one. A node is never a hub, and a hub is never a node.

## Decision 1: Two forms, and nothing in between

**Sharpened on 2026-09-06 by the user.** There are two forms, they exclude
each other, and **there is no mixed form**:

| | **Form A: local** | **Form B: remote** |
|---|---|---|
| Hub | at the customer's (Raspberry/NUC/computer) | the central one on Hetzner |
| Node sends to | the hub on the own network | directly to Hetzner |
| Cloud | **none** | is the whole installation |
| Switching path | yes, complete | **no** |
| Camera | yes (USB, `camera_v4l2`) | **not today**, see below |
| Internet needed | no | yes |

Form A is the state of today, exactly as the user operates the installation themself.
**It gets no cloud connection.**

**The mirror operation `LOCAL+CLOUD` is expressly not built.** `ARCHITECTURE.md`
lists it as a third mode (hub is the truth, cloud gets a copy, remote access
and backup). It stays there as a possibility but is **no goal of this ADR**:
it would be a reconciliation of two data sets with everything that goes with it (conflicts,
ordering, partial outages), and the only gain would be remote access for customers who already
have everything. Two clean forms are cheaper than a bridge in between.

## Decision 1a: In form B there is no switching path

That follows from ADR-0004: there is exactly one code path to the hardware,
`ActuationGateway.apply()` behind the safety policy. This path is with the drivers,
and the drivers are with the hardware. Sending a switching decision over an internet connection
would mean separating safety decision and actuator by a link that can fail, and
fail exactly when a pump is already running. WP-079a only just showed what a pump
without effective shutdown does.

**No actuator path means: not present**, not grayed out and not "currently
unreachable", neither in the API nor in the interface. Recommendations (§55) arise as
usual and are implemented by a human by hand.

Local First (ADR-0001) thereby remains untouched because control never
migrated into the cloud: form A continues to run completely without internet. Form B loses
recording on a line outage; it never had control.

## Decision 1b: Form B has no camera today, and that is the biggest gap

**Checked on 2026-09-06:** the only real camera driver is `drivers/camera_v4l2.py`,
a USB camera that **physically sits on a hub**. A network camera driver does not
exist: no ESP32-CAM, no M5, no HTTP snapshot. `drivers/` otherwise contains only
`camera_simulation.py`.

From this follows a chain that is connected and easily overlooked:

1. Form B has no camera.
2. Without a camera there is no daily reference image (§26).
3. Without a reference image there is no image evaluation (ADR-0019).
4. And image evaluation is, per Spec §77.3, **the largest function usable without actuator access**,
   so exactly the one form B should carry.

**A network camera driver is thus no ingredient but the condition under which form B
is a product** (WP-189). As long as it is missing, form B is pure measurement recording.

**That reverses the user's consideration:** a local hub was not sensible because
a network camera is missing; today it is the **only** possibility to have a
camera at all. Only with WP-189 does the local hub become dispensable for cameras. Until then
it is not.

**That is Spec §77.2, taken seriously:** perception is manufacturer-independent, switching is
not. Form B reaches anyone who uses a power strip from a third-party manufacturer; it costs
them only the control we could not have given them anyway.

## Decision 2: One instance per customer, no `tenant_id`

Every customer gets on the server a **separate, complete stack**: own
PostgreSQL/TimescaleDB, own backend, own frontend, own Mosquitto. Separation is
by operating system and network, not by code. A reverse proxy (nginx, ADR-0017)
distributes by hostname.

Rejected: `tenant_id` on every table with a shared stack.

**The reason is not convenience but `docs/REVIEW.md`.** It says that the three
most serious findings of the whole repository **all three lie in the login and role check**,
and that they arise from the check hanging on path prefixes (ADR-0022).
A tenant boundary in the code would be a second boundary **on top of** this first one; it would be exactly
as strong as the weakest query in the repository, and the weakest spot is already
named. With separate instances the kernel separates, and a forgotten `WHERE tenant_id`
cannot exist because the column does not exist.

Second reason: **ADR-0002 stays untouched.** One database per customer is still
*one* database for relational data and time series: hypertables, continuous aggregates
and joins between measurements and grow configuration work unchanged. With a
shared stack every retention and compression policy would have to become tenant-aware.

Third reason: the data model does **not** change. There is no migration over 265
files, no adaptation of every query, and the existing test base remains valid.

### The price, named explicitly

- **RAM.** Roughly **~1 GB per customer** (Postgres/Timescale, backend, frontend in
  standalone build, Mosquitto). On `ubuntu-8gb-fsn1-1` that is realistically **3–4 customers**
  next to everything else. That is no model that scales on demand; it is one that scales
  on order (bigger machine, or a second machine).
- **Operations multiply.** Updates, migrations, backups, monitoring: all per
  instance. Without automation it is over at five customers, not because of the machine.
- **No cross-customer view.** An evaluation "all customers" does not exist and
  cannot exist without softening the separation again.

### When this tips

The move to real multi-tenancy becomes an ADR of its own, and the condition for it
is stated here so that it is not decided by feeling:

1. The findings from `REVIEW.md` on the login and role check are resolved, and
2. the number of customers exceeds what a machine at 1 GB each can carry, **and** the
   operations automation is more expensive than the conversion.

**Both must apply.** Point 1 alone is no reason to convert; point 2 without point 1
would be negligent.

## Decision 3: The security baseline is a precondition, not an expansion stage

The current state is built for a home network and justified there; on the open internet
it is not:

| Today | Where it stands |
|-------|-------------|
| `require_auth = false`: anyone may switch and flash | `core/config.py`, WP-180 expressly excludes the change |
| `MOTHERPLANT_REQUIRE_NODE_TOKEN = false` | ADR-0008 |
| MQTT broker allows anonymous connections | ADR-0008, "Limits"; WP-038b open |
| TLS with own CA, no ACME | ADR-0017, premise "no public domain name" |
| `BIND_ADDRESS = 0.0.0.0` | WP-180 |

**No customer goes onto this server before WP-183 is completed.** That is the point of
this order: the open defaults are all individually well justified; each
of them is right with the assumption "home network" and wrong without it. So it does not suffice to
switch them; the reasonings in ADR-0008 and ADR-0017 have to be carried along, otherwise
the repo continues to state the old premise.

**ADR-0017 gets an addition, not a replacement:** the own CA remains right for the hub in the
home network. For the cloud instance ACME/Let's Encrypt comes alongside, exactly the case
that ADR-0017 noted in the section "Consequences" as "a decision of its own".

## Decision 4: Node identity becomes mandatory as soon as a node talks to the internet

> **Addendum 2026-09-06 (ADR-0026):** The **transport** of this decision no longer applies
> to form B. The nodes there send via **HTTPS** (`POST /api/v1/measurements` with
> `X-Node-Token`), not via MQTT; the endpoint including token check and rate limit
> was already built, while the MQTT path had WP-038b as an unbuilt precondition. **The
> principle remains untouched:** credentials per node, not per installation. It is fulfilled with
> one token per node instead of broker credentials and ACL. For **form A** this section
> continues to apply unchanged.


A node without a hub talks over a public line. Thereby it holds that:

- Credentials **per node**, not per installation, otherwise one compromised node is the
  access to all.
- MQTT only over TLS, broker with ACL on the instance's topic prefix.
- **The topic tree gets no tenant level.** Because every customer has a separate broker,
  `grow/{grow}/…` from `docs/MQTT.md` remains valid unchanged: `grow/001` of two
  customers does not collide because there are two brokers. That is a direct gain from
  decision 2 and the reason why `docs/MQTT.md` need not be touched.

**ADR-0024 thereby tips for the form without a hub.** It says there: no portal, because the nodes
are bought bare and the first flash runs via the customer's hub. A customer without a hub
has no hub; they need another way to get credentials and firmware. That
is already noted in ADR-0024 as the case that overturns the decision, and is decided
in WP-186, not here.

## Decision 5: Names, machine, nodes, AI provider (2026-09-06)

Four determinations by the user that fix the rest of the chain:

**Instances are called `site-001.motherplant.io`, counted up.** `grow` and `node` are taken in the
data model, `kunde`/`customer` names the relationship instead of the thing, `tenant`
describes something that expressly does not exist here. Three digits with leading zeros like the
grow number in `docs/MQTT.md`. The price: the address reveals number and order of the
customers; acceptable because nobody gains access from it. **The name never changes**; a
speaking customer name would come alongside as a CNAME.

**The customer instances get a machine of their own.** It is ordered after the
consumption measurement from WP-185, not before.

**No pre-flashed nodes.** ADR-0024 thereby remains valid, and **that leaves a question
open that this ADR does not answer**: a customer in form B has no hub via which
ADR-0024 runs the first flash, and a backend in the data center reaches no
`/dev/ttyUSB*`. Thus both intended ways are missing. The possibilities are in WP-166;
the decision belongs to the user and is no side effect of this ADR.

**The AI provider remains a per-customer setting in their own instance.** That is a
gain from decision 2: there is no central decision about whose data goes where,
because there is no shared configuration.

## Consequences

- Spec §77.4 ("No multi-tenancy") is superseded and points to this ADR.
- `docs/CLOUD.md` describes the target topology; this ADR describes only why it
  looks as it does.
- WP-180 (production build without source mounts) is a **precondition for everything here**: building
  one instance per customer from the dev stack would mean giving every customer a `next dev` and
  a live mount onto a working directory.
- Form A remains the product the platform can do completely. Form B is expressly
  **less**, and that belongs in the product description, not in a footnote.
- `ARCHITECTURE.md` continues to list `LOCAL+CLOUD` as a mode. It is not built; the table
  there gets a note pointing to this ADR (WP-188).
- **WP-189 (network camera) is the condition under which form B is a product.**
