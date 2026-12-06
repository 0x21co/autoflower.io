# ADR-0038 — Working with AI agents: task tools, playbooks, proposals, OAuth

**Date:** 2026-11-03 · **Status:** accepted (decisions by the user on 2026-11-03) ·
**ADR:** 0037 (MCP server per instance), 0004 (safety gateway) · **WP:** 558–564 ·
**Concept:** [`../AGENTEN_KONZEPT.md`](../../AGENTEN_KONZEPT.md) (German)

## Context

ADR-0037 gave an agent access: four general tools over the REST API
(`api_search`, `api_describe`, `api_read`, `api_write`). That is enough to reach *everything* but not
to **collaborate well**: for a status the agent has to chain ten calls, does not know
the rules of this installation (never invent target values, safety limits belong to the human) and
cannot complete a setup completely because it may not set safety limits and autonomy level.

## Decision 1: Three layers

1. **Task tools** that the server assembles (reading): `grow_status`, `grow_report`,
   `grow_history`, `grow_diagnose`, `setup_checklist`. Internally they call the same endpoints as
   the interface (through `AuthGuardMiddleware`, so with role and blocks) and return their responses
   bundled. **They calculate no domain logic of their own**; the only logic of their own are the
   hints in `grow_diagnose` and `setup_checklist`, and those are deliberately simple, named checks.
2. **Playbooks**: flows and rules as Markdown in the repo (`backend/api/mcp_playbooks/`), each in
   **German and English**. Delivered three ways: as an MCP **prompt**, as an MCP **resource** and via the
   tool `playbook_get`. The third way is mandatory because, by the state of our research (blog sources, not
   OpenAI docs), ChatGPT uses only tools from a remote server.
3. The general `api_*` tools from ADR-0037 remain as an emergency exit.

Playbooks carry **no numbers**: target values come from the phase templates and the knowledge base
(CLAUDE.md §6: never hardcode target values).

## Decision 2: Proposal queue for safety limits and autonomy

ADR-0037 forbids agents to **change** safety limits and the autonomy level. That remains. New:
an agent may **propose** a change. The proposal is a row in `agent_proposal` (kind, payload,
reason, originator `mcp:<token>`), has **no effect**, and appears in the interface as a card.
**A human with the role `admin`** approves or rejects; only the approval writes the change, via
the same path as the manual one (replacing limits, level with AI mode reconciliation), with an entry in the
audit log. `…/approve` and `…/reject` are blocked for agents (`AGENT_BLOCKED`).

The sentence "no path from AI to hardware without a human" thereby remains true, and a setup can
still be complete: the agent ends with "two proposals await your approval".

## Decision 3: OAuth 2.1 with PKCE (phase 2 from ADR-0037, now built)

The instance `seed.autoflower.io` is publicly reachable; ChatGPT and the connector dialog of Claude
Desktop speak OAuth. The instance becomes its **own** authorization server (one server per instance,
as with MCP): metadata per RFC 8414 and RFC 9728, dynamic client registration (RFC 7591), code flow
with **PKCE S256 mandatory**, public clients (no client secret), endpoints under `/oauth/…`.

* **The login is the interface's.** `GET /oauth/authorize` shows a login form (name,
  password, the same throttling as `/auth/login`) and then the approval with a choice of scope
  (`read only` preselected). No second password, no second user management.
* **The result is an ordinary API token** (`afl_…`, table `api_token`, lifetime 1 hour) plus a
  refresh token (30 days, renewed on every use). Everything afterwards runs through the bearer path from
  ADR-0037: same role check, same blocks, same revocation in the token list.
* **One row per user and client:** a new approval of the same client replaces the old one.
* The redirect URI must match the registered one exactly and be `https://` (or loopback `http`).
  An authorization code is valid for 10 minutes and once. The intermediate states are in `oauth_flow`
  (hashes only), registered clients in `oauth_client`.
* The fixed token from ADR-0037 remains as a way for bridges like `mcp-remote`.

## Rejected

* **Own high-risk tools "set limits"** with confirmation in the chat: the confirmation can be given by the agent
  itself, and cannot replace a human in the interface.
* **A draft store for the setup** on the server: the draft lives in the conversation and is written only
  after approval; a server draft would be a second state next to the installation.
* **Playbooks only as MCP prompts:** they do not reach ChatGPT (see decision 1).

## Consequences

* New tables `agent_proposal`, `oauth_client`, `oauth_flow`; new columns on `api_token`
  (`refresh_hash`, `refresh_expires_at`, `client_id`). Migration `0083`.
* The paths `/oauth/…` and `/.well-known/oauth-…` are reachable **without login** (they *are* the
  login) and are therefore in `OPEN_PATH_PATTERNS` with a reason; nginx passes them to the backend.
* Open: whether ChatGPT accepts a fixed bearer token is unconfirmed; with OAuth no longer needed.

## Addendum 2026-11-03: output formats and reach

* **Formats (user decision):** first a **Markdown report** (`format: "markdown"` for `grow_status`
  and `grow_report`) and **structured results** (`structuredContent`, always in addition to the text). Deferred:
  photos as image content (touches the plant intelligence product concept), PDF download link (new endpoint with
  security questions). Charts are produced by the client from `measurements/series`.
* **Reach:** MCP is included in every installation. OAuth and ChatGPT need a publicly reachable
  HTTPS address; a hub without one uses the fixed token (`BETRIEB.md` §14.1).
