# Seed-based knowledge base

**As of:** 2026-09-09 · **Planning:** WP-255 (originally created as WP-252, renumbered when
merging three branches on 2026-09-10, see `docs/STATUS.md`) ·
**Status:** Product idea recorded; implementation open.

## Product goal

The user selects their seed and receives the relevant available knowledge with
sources, limits and relation to their own plant — even before sensor data exists.
The entry-level customer remains the ambitious private indoor grower.

Entry: **Breeder/manufacturer → variety → confirm the exact product variant → link the
seed profile to the grow.** A packaging photo may later suggest candidates;
it does not replace confirmation for ambiguous matches.

"Everything you need to know" is the user's intent, not a promise of complete knowledge.
Unknown properties stay unknown. A variety name is not a proven
genotype; the product is therefore initially called a variety and seed profile. Genotype data can
later be added as a separate, actually measured source.

## Three knowledge levels

| Level | Content | Maintenance |
|---|---|---|
| Basic knowledge | Plant biology, measured quantities, general relationships | Rarely, technically reviewed and versioned |
| Seed profile | Breeder, product identity, variant, declared lineage and properties; batch only if known | Add new products, changed details or new evidence in a targeted way |
| Own plant | Observations, actual course, events and deviations | Continuously from the grow; no automatic generalization |

The expectation from a seed profile is a starting point, not a diagnosis and not an
automatically set target value. Individual observations are kept separately.

## LLM and knowledge maintenance

The lasting knowledge source is a structured, versioned database. An LLM can
retrieve matching entries and grow context (retrieval-augmented generation/RAG), explain them
and present them with sources. Updated entries need no retraining of the
language model. Fine-tuning is not a prerequisite of this undertaking.

Research results are reviewed once, stored and reused; not researched again
with every user question. Every statement needs origin, retrieval/review date,
scope of validity and a version. Changes to sources produce a reviewable
change proposal instead of a silent overwrite. Review intervals depend on the source;
there is neither an obligation for a daily full import nor a promise of "never update".

A profile must be readable from the locally available stock without an LLM and without internet.
Cloud models and external image processing follow the existing approvals. An LLM must not
fill in missing facts, must not hide source conflicts and must not control devices.

## Origin and evidence

Every statement shows **source type** and **review status** separately. Intended plain-language
labels are:

- Manufacturer claim.
- Scientifically proven, with the study and its scope of validity.
- Observed in comparable grows, with case count and comparison conditions.
- Observed or confirmed for your plant.
- Unknown or contradictory.

Manufacturer claims do not become scientific evidence by repetition. A
user confirmation is not a genetic measurement. Contradictory statements are kept with their
sources. Adopted content needs documented usage rights; no
unchecked adoption of third-party catalogs or images. No data provider has been chosen yet.

## MVP contract (WP-255, made concrete 2026-09-10)

Checked reuse before anything new is created (scope #1): `grow.models.Grow`
already carries `genetics: str | None` — free text, no structured identity, stays
unchanged as a display fallback. `GrowProfile` is a recipe for an **installation**
(zones, safety limits, spec §13) and thus answers a different question from a
seed profile — the same distinction, for the same reason, that ADR-0020 once made for
`PhaseTemplate` against `GrowProfile`: a shared table with a
`kind` distinction reads the same field differently per row. The seed profile therefore gets
its own tables, no `ProfileKind.SEED`. The evidence-bound assistant (`ai/
assistant.py::Evidence`, `ai/herkunft.py::Herkunft`, WP-024/153) already provides the form
for "statement plus evidence plus origin" — the knowledge claim here takes over the same form
instead of inventing a third surface (exactly the repetition that WP-153 itself once
resolved).

### 1. Data model (new module `backend/seed_knowledge/models.py`, WP-256)

**`SeedIdentity`** (`UUIDPrimaryKey`, `Timestamped`, `HasMetadata`) — the seed identity:

| Field | Type | Remark |
|---|---|---|
| `breeder` | `str \| None` | Breeder/manufacturer. `None` means "not known", not "doesn't matter". |
| `name` | `str` | Variety name, e.g. "Testsorte #4" (fixture) — no genotype proof. |
| `variant` | `str \| None` | e.g. "Feminized", "Auto", product line. |
| `aliases` | `JSONB list[str]` | For search; does not replace `name`. |
| `batch` | `str \| None` | Optional, scope #2 of the idea above — never mandatory. |

No unique constraint on `(breeder, name, variant)`: two breeders may carry exactly the same
variety name (acceptance #2), and that is intentionally distinguishable, not a
data error. A trigram or simple `ILIKE` index on `name`/`aliases` is enough for the
candidate search (WP-256, no full-text search as a precondition).

**`Source`** (`UUIDPrimaryKey`, `Timestamped`) — the source of a statement:

| Field | Type | Remark |
|---|---|---|
| `publisher` | `str` | Publisher/author. |
| `reference` | `str \| None` | URL or citation reference. |
| `published_at` | `date \| None` | Publication date, if known. |
| `checked_at` | `datetime` | When last checked — basis for review intervals. |
| `usage_rights` | `Enum SourceRights` | `PUBLIC`, `LICENSED_EXCERPT`, `SUMMARY_ONLY`,
  `INTERNAL_NOTE` — determines whether an excerpt or only a summary may be stored.
  No `usage_rights`, no storage (scope #4/"Origin and evidence"). |

**`KnowledgeClaim`** (`UUIDPrimaryKey`, `Timestamped`) — a single knowledge statement,
both for basic knowledge (`seed_identity_id = NULL`) and for a seed profile:

| Field | Type | Remark |
|---|---|---|
| `seed_identity_id` | `FK SeedIdentity, NULL, ON DELETE CASCADE` | `NULL` = basic knowledge. |
| `property_key` | `str` | e.g. `flowering_time_days`, `photoperiod_sensitivity`. Open set like `GrowPhase.targets` — never an enum list that needs a migration for every new property. |
| `value` | `JSONB` | `{"min":.., "max":.., "unit":..}` or `{"text":..}` — range or free text, as in the existing target-value structures. |
| `scope` | `str \| None` | Scope of validity, e.g. "Indoor, temperate latitudes". |
| `evidence_type` | `Enum EvidenceType` | `MANUFACTURER`, `SCIENTIFIC`, `COMMUNITY_OBSERVED`, `USER_CONFIRMED`, `UNKNOWN_OR_CONFLICTING` — exactly the five labels from "Origin and evidence" above. |
| `review_status` | `Enum ReviewStatus` | `DRAFT`, `PENDING_REVIEW`, `APPROVED`, `REJECTED`, `SUPERSEDED`. Only `APPROVED` and not `SUPERSEDED` is visible through the read API. |
| `version` | `int` | Sequential per `(seed_identity_id, property_key, source_id)` thread. |
| `supersedes_id` | `FK KnowledgeClaim, NULL` | Points to the previous version; the old one stays in the history, only disappears from the current view. |
| `source_id` | `FK Source, NOT NULL` | **Every statement needs a source** — DB constraint, not a convention. A "observed for your plant" statement gets a `Source` with `publisher = "Grow #<n>"`, `usage_rights = INTERNAL_NOTE`. |

Manufacturer claims do not become scientific evidence through `review_status = APPROVED` —
`evidence_type` and `review_status` are two separate axes (scope #2: "review
status" means editorially reviewed/approved, not validated in substance).

**Conflicts** do not arise as a field of their own, but structurally: two `APPROVED` claims
with the same `(seed_identity_id, property_key)` and different `value` **both**
remain; the read API (§3) returns both instead of an averaged or last-written
value. This is intentional (scope #5, acceptance #3), not a gap.

**Grow assignment** — no new contract object, two new columns on `Grow` (scope #1,
existing field used instead of duplicated):

- `Grow.seed_identity_id: str | None`, `FK SeedIdentity, ON DELETE SET NULL` — analogous to
  `Grow.profile_id`. `NULL` is the normal state for "unknown", blocks nothing
  (acceptance #2). `Grow.genetics` stays unchanged as a free-text fallback, e.g. if only
  a name without a confirmed identity is entered.
- `Grow.seed_identity_confirmed_at: datetime | None` — time of confirmation. Together
  with `KnowledgeClaim.created_at`/`supersedes_id` this gives the "traceable version"
  from scope #4: `WHERE created_at <= confirmed_at AND (supersedes_id IS NULL OR
  <successor>.created_at > confirmed_at)` returns the state of knowledge at the time of
  confirmation, without maintaining a version number of its own on `SeedIdentity`.

**ADR-0025 respected:** none of the three tables presupposes a cross-tenant
production database. Each customer instance maintains its own stock; a curated export/import
(scope #6 below) is the only way to share entries between
instances — no shared catalog server.

### 2. API contract (`backend/api/v1/seed_profiles.py`, prefix `/seed-profiles`, WP-256)

| Endpoint | Purpose | States it names explicitly |
|---|---|---|
| `GET /seed-profiles/search?q=` | Candidates by name/alias/breeder. | No match → `{"results": [], "known": false}`, no error. Several matches → `ambiguous: true`, **no** automatic merging. |
| `GET /seed-profiles/{id}` | Identity + statements grouped by `property_key`, optional `?as_of=<datetime>`. | A property without an approved statement is simply missing from the response (no invented `null`). Contradictory statements: both in the same entry, `conflict: true`. |
| `GET /seed-profiles/{id}/claims/{claim_id}/evidence` | Full source citation of a single statement. | 404 for `SUPERSEDED`/`REJECTED` via this route — history is a separate, admin-side access, not part of the product interface. |
| `POST /grows/{grow_id}/seed-assignment` | Assign `{"seed_identity_id": str \| null}` to a grow. | `null` is a valid, explicit "stays unknown" call, not an error message. Sets `seed_identity_confirmed_at`. |
| `POST /admin/seed-knowledge/import` | Import a curated batch of `Source` + `KnowledgeClaim` as `DRAFT`. | No LLM involved; pure data import path (CSV/JSON), scope #6. |
| `POST /admin/seed-knowledge/claims/{id}/review` | `{"status": "approved" \| "rejected", "note": str}`. | Only this makes a statement readable (`APPROVED`) — no import is automatically approved. |

All six endpoints named above that read work without an AI provider — pure
database queries. A later `POST /seed-profiles/{id}/ask` (RAG explanation) is
explicitly **not** part of this contract, but WP-258.

### 3. Curated import without LLM retraining (scope #4)

Import (`/admin/seed-knowledge/import`) creates `Source` and `KnowledgeClaim` with
`review_status = DRAFT`. A human reviews and sets `APPROVED`/`REJECTED`
(`/admin/seed-knowledge/claims/{id}/review`) — the same two-step pattern as
recommendations in spec §55 (`new` → `accepted`/`rejected`). A changed source creates
a **new** `KnowledgeClaim` with `supersedes_id` pointing to the old one, never an overwrite
("reviewable change proposal instead of silent overwrite", as demanded above in the document).
A language model is not queried or changed at any point in this flow —
knowledge maintenance is pure database work; an LLM later reads only what was approved
here (scope #7).

### 4. Test contract (scope #5) — behaviour, not implementation

All fixtures invented (`Testzüchter`, `Testsorte`), no real breeder or variety data:

1. `test_same_name_different_breeder_stays_distinct` — two `SeedIdentity` with the same
   `name`, different `breeder`; search returns both, no merging.
2. `test_unknown_seed_does_not_block_grow` — `Grow` with `seed_identity_id=None` can be
   created, started and continued like any other.
3. `test_ambiguous_search_is_not_auto_resolved` — ambiguous match sets `ambiguous`,
   no side picks a candidate on its own.
4. `test_conflicting_approved_claims_are_both_returned` — two `APPROVED` statements on the
   same property with different `evidence_type` both appear, `conflict`
   set.
5. `test_claim_without_source_is_rejected` — `KnowledgeClaim` without `source_id` fails at
   the DB constraint, not only at an application check.
6. `test_manufacturer_evidence_is_not_upgraded_by_review` — `APPROVED` never changes
   `evidence_type`; a manufacturer claim remains a manufacturer claim.
7. `test_superseded_claim_hidden_from_profile_kept_in_history` — `GET /seed-profiles/{id}`
   shows only the successor; the previous version remains findable via the `supersedes_id` chain.
8. `test_as_of_returns_state_at_confirmation_time` — `?as_of=<confirmed_at>` returns exactly
   the state that was visible at assignment, even after newer claims were added.
9. `test_missing_property_is_absent_not_null` — a never-evidenced property is missing from the
   response object entirely, instead of appearing as a `null`/`"unbekannt"` placeholder.
10. `test_llm_explainer_degrades_without_provider` — (WP-258, noted here as a
    requirement) if a provider fails, the explanation returns the same approved
    statements unformatted, exactly the pattern from `ai/assistant.py::Herkunft`
    (`erzeugt_von = REGEL`), never an error without data content.

### 5. Follow-up packages (scope #6)

| WP | Title | Dependency | Scope |
|---|---|---|---|
| WP-256 | Seed knowledge base: data model and API | 255 | Migration, `seed_knowledge` module, endpoints and tests from §1–§4 above. Not a hardware feature — no simulation driver needed (§74 applies only to hardware). |
| WP-257 | Seed profile in the product interface | 256 | Flow manufacturer→variety→confirm variant→grow assignment; separate display of evidence types; conflict display. |
| WP-258 | Evidence-bound LLM explanation for seed profiles (optional) | 256 | Read-only over approved statements + permitted grow context, `ai/assistant.py` pattern (Evidence/Herkunft) reused, fallback without provider mandatory. |

Packaging image recognition and automated web research remain unnumbered
backlog ideas without acceptance criteria — they first need a provider/rights decision
from the user before they become a WP.

## Delimitation

WP-255 defines the first implementable cut. Runtime code, a comprehensive variety catalog,
packaging recognition, automatic web research, model training and learning across other
people's grows are follow-up packages. No genotype proof from a trade name, no diagnosis or
yield guarantee and no actuator path. Existing plant intelligence and safety limits remain.

The long-term value is the verifiable link between seed knowledge and actual
courses, not a pure variety encyclopedia. Cross-installation insights later need
consent, suitable comparison cases and separate validation.

## Scientific basis for the identity boundary

- Schwabe & McGlaughlin: [Genetic tools weed out misconceptions of strain reliability in
  Cannabis sativa](https://pmc.ncbi.nlm.nih.gov/articles/PMC7815053/), 2019.
  Trade names are not a reliable unique genetic identity.
- [Genomic and Chemical Diversity of Commercially Available High-CBD Industrial Hemp
  Accessions](https://pmc.ncbi.nlm.nih.gov/articles/PMC8293613/), 2021.
  Genetic and phenotypic consistency must be checked; seed and clone material
  must not be treated as identical.

Sources serve to delimit the concepts, not as a validated seed catalog.
