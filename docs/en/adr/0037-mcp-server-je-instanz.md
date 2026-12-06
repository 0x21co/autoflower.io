# ADR-0037 — MCP server: per instance, access via API token, safety and autonomy taboo

**Date:** 2026-11-03 · **Status:** accepted (draft by Claude, decisions 3–5 by the
user on 2026-11-03) · **Spec:** §57, §58 · **ADR:** 0004 (safety gateway), 0013
(passwords and sessions), 0022 (permission by path patterns), 0025 (cloud operation) ·
**WP:** 550ff (provisional)

## Context

An AI agent is to be able to operate the platform via the Model Context Protocol (MCP): read and write the
complete configuration, everything the interface can do. There are two
operating forms (ADR-0025): **form A**, the hub on your own network, and **form B**, one
instance per customer on the central server.

The current state: about 210 REST endpoints under `/api/v1`, an OpenAPI schema, login only
via user name/password with a server-side cookie session (ADR-0013), role check in
`api/auth_guard.py`. **API tokens for users do not exist** (node tokens per ADR-0008
are something different).

## Decision 1: One MCP server per instance, no central one

The MCP server runs **in every instance** and is reachable under `/mcp` on the same hostname
as the interface (`site-001.….io/mcp`; locally: the hub). There is **no
central MCP server in front of all containers.**

The reason is in ADR-0025, decision 2: customers are separated by operating system and network,
not by code. A central MCP server would be a cross-customer component: it would have to map tokens to customers,
would hold all accesses in one place,
and an error in its routing would be a tenant leak. Per instance this does not apply; hostname,
certificate and data access are already separated. Whoever has several instances enters several
MCP entries in their client.

**Built as a thin layer over the existing API, in the backend process** (mounted on
`/mcp`, internal calls via an ASGI transport against the same app). No additional
container (~250 MiB per instance total consumption; one more process would be operations times
number of customers). Every internal call runs through `auth_guard` and thus through the same
role check as a call from the interface. **There is no second permission logic
and no second path to the hardware.** The switching path remains `ActuationGateway.apply()`
behind the safety policy (ADR-0004).

**Form B gets no switching tools, without anything having to be built for it:** the tools are
generated at runtime from the instance's OpenAPI schema, and there in form B there is no
actuator path (ADR-0025, 1a).

**Implementation without the `mcp` SDK (2026-11-03).** What is needed is stateless streamable HTTP: one
JSON-RPC message in, one JSON response out. That is ~300 lines (`backend/api/mcp.py`), and the
installation keeps its dependencies (local first, ARM without a compiler; the same reasoning as with
PBKDF2, ADR-0013). No stream from server to client, no session: `GET /mcp` is `405`.

## Decision 2: Access via personal API tokens (phase 1), OAuth later

The agent does **not** log in with user name and password. A password in a
client configuration sits in plaintext on disk, in logs, and, with prompt injection, in the model context.

**Phase 1:** personal API tokens.

- Own table `api_tokens`: only the hash is stored (form as with sessions,
  ADR-0013), plus owner, name, scope (`read` or `read+write`), expiry date,
  `last_used_at`, `revoked_at`.
- The plaintext is shown **once** on creation.
- A token carries the **role of its owner**; the scope can only restrict it, never
  raise it. If the owner's role is withdrawn or the user is deactivated, that takes effect
  immediately because the role is read from the user on every call.
- `auth_guard` accepts `Authorization: Bearer …` and resolves it to the same `User`
  as a cookie. There remains **one** place where admissibility is decided.
- **The default scope is `read`.** Writing is a deliberate choice at creation.
- Managing tokens (create, revoke) works only with a cookie session, never with a
  token: a token must not issue itself further tokens.

**Phase 2 (own WP):** OAuth 2.1 with PKCE so that a client can log in via the instance's
login page. Both ways end up in the same bearer path.

## Decision 3: Safety limits and autonomy level are taboo for agents (user, 2026-11-03)

An agent may change **neither the safety limits nor the autonomy level.** That is
**no scope level** that can be unlocked at token creation, and it also applies
to a token of an `owner`. Whoever wants to change that does it in the interface.

The reason: safety limits and autonomy level are the limits that limit the agent
itself. An agent that can adjust them is not limited (Spec: no path from AI
to hardware without the safety policy engine).

**Where this is enforced, and why not only at paths:**

* `PUT /api/v1/safety/{grow_id}` (set limits): blocked for token access by a path rule.
* **The autonomy level hangs on the body of `PATCH /grows/{id}`** (`api/v1/grows.py`),
  and the same path also changes the name of a grow. A path block would be either too strict
  or too lax (exactly the warning from the header of `auth_guard.py` and ADR-0022). The
  block therefore sits **in the handler**: if the request comes via an API token and contains
  `autonomy_level`, it is rejected with `403`; the rest of the `PATCH` remains allowed.
  The same applies to `POST /grows` with an `autonomy_level` different from the default.
* Additionally blocked (check of the list from WP-550): writing calls under `/api/v1/ai-mode`
  (switching on/off shifts the autonomy level, `ai_mode.sync_level`) and
  `/api/v1/settings/betriebsart` (sets level to 0).
* The block hangs on the **login path** (token instead of cookie), not on the role. The
  `User` object carries a flag "came via API token" for that.
* Further paths touching the same state (`api/v1/ai_mode.py`, operating mode) are
  individually checked against this rule in WP-550; the list goes into the docs.

## Decision 4: Further paths a token never reaches

That nobody can unlock: user management and password change
(`/auth/users`, `/auth/password`), token management (see above), backup restore,
firmware signing and first flash. The list is in the code as **one** constant next to
`OPEN_PATHS`, with a reason per line, and has a test that plays through every path
individually, not just the prefix (lesson from ADR-0022 P0-2).

Everything else the interface can do is reachable via a token with `read+write`, limited by
the owner's role. **Expressly included:** automations,
devices, profiles, cameras, grows. Automations and devices can indirectly influence actuators;
that is intended but goes, as before, through gateway and safety policy.

## Decision 5: MCP is included in every plan (user, 2026-11-03)

MCP does **not** belong to the Pro plan (ADR-0032). There is no license check at the MCP endpoint;
Free and Pro get the same. The plan's license limits continue to apply at the
endpoints that limit them today; the MCP route is no detour around them because it runs over
the same endpoints.

## Decision 6: Shape of the tools

210 individual tools overwhelm an agent in context and choice. Two layers:

1. **Generic tools from the OpenAPI schema** (at runtime, per instance): `api_search`
   (endpoints by keyword or tag), `api_describe` (schema of an endpoint), `api_read` (GET)
   and `api_write` (POST/PUT/PATCH/DELETE, required field `reason`). **Reading and writing are two
   tools** so that a client can release reading and have writing confirmed. That makes everything reachable that the interface can do,
   and the schema is never outdated. `api_call` accepts only paths that are in the schema.
2. *(Not implemented, later if needed.)* About 10–15 hand-written tools for frequent things. The
   four generic ones cover everything; additional tools would come only for flows an agent hits
   badly with them.

Every tool carries `readOnlyHint`/`destructiveHint`, derived from the HTTP method.
`DELETE` and other destructive calls require a confirmation in the client.

## Decision 7: Traceability and limitation

* **Explainable (CLAUDE.md §6):** every writing action via a token is stored in the audit log
  with the actor `mcp:<token-name>` and the call.
* **Rate limit** at the edge, one `limit_req` per instance in the nginx templates
  (`docker/proxy/site.conf.template`, `site-host.conf.template`) for `/mcp`.
* **nginx:** `location /mcp` with buffering off and long timeouts (streamable
  HTTP), modeled on the `…/stream` location. DNS and certificate remain unchanged.
* **Prompt injection:** free text from the installation (notes, names, alerts) flows into the
  agent's context. That is why the default scope is `read` and destructive calls
  require a confirmation. The guide says so expressly.

## Rejected

* **Central MCP server in front of all instances:** see decision 1.
* **Password login in the MCP client:** see decision 2.
* **JWT as API token:** not revocable until expiry (reasoning as in ADR-0013).
* **One tool per endpoint:** too many for an agent, see decision 6.
* **Blocking safety and autonomy only by path:** does not work for the autonomy level,
  see decision 3.

## Consequences and work packages

| WP | Content |
|----|--------|
| 550 | This ADR, requirements, checklist of paths for decision 3/4 |
| 551 | `api_tokens`: migration, service, bearer in `auth_guard`, flag "via token", tests |
| 552 | Frontend: token management per the standard design (`Form.tsx`, `Karte`, `<T>`) |
| 553 | MCP server, reading: generic and hand-written tools, tested against simulation mode |
| 554 | Writing: scope, confirmation, audit actor, blocks from decision 3/4 |
| 555 | Cloud: nginx, rate limit, test with two instances side by side (a token of one must never get into the other) |
| 556 | Docs (BETRIEB.md, CLOUD.md, BENUTZERHANDBUCH.md: setup for common clients) |
| 557 | OAuth 2.1 with PKCE (phase 2) |

**Open single question for WP-550:** `POST /safety/{grow_id}/fail-safe` triggers no change of the
limits but brings the installation into the safe state. Proposal: allowed for agents
because it is the protecting direction. Confirmation by the user is pending.

## Addendum 2026-11-03: decisions of the user

* **Agents may switch devices** (`POST /devices/{id}/actuate`, role `operator`, write token). There is no
  block for it: the path runs, as in the interface, through `ActuationGateway` and safety policy (ADR-0004). In form B
  the path does not exist (ADR-0025).
* **`MOTHERPLANT_MCP_ENABLED`** (default `true`) switches MCP and OAuth off; it is included in every plan.
