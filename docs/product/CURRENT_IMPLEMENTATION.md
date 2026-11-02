# AutoFlower — Current Product Implementation

> **Status:** Mutable implementation snapshot  
> **Last updated:** 2026-09-04  
> **Purpose:** Distinguish what is implemented now from the long-term product and UX source of truth.

This file is expected to change frequently. It must **not** become the place where long-lived product strategy is defined. Product decisions belong in `PRODUCT_CONCEPT.md`; target UX belongs in `UX_VISION.md`.

## 1. Repository

Repository:

`0x21co/motherplant.io`

Default branch:

`main`

The repository already contains substantial product documentation, including:

- `docs/SPEC.md`
- `docs/ARCHITECTURE.md`
- `docs/BENUTZERHANDBUCH.md`
- `docs/DEVELOPMENT.md`
- `docs/STATUS.md`
- ADRs under `docs/adr/`

The application is not a greenfield prototype. Existing capabilities include significant monitoring, history, images, AI, safety and automation functionality.

## 2. Consumer UX migration

A dedicated UX migration branch currently exists:

`ux/grow-companion-v1`

Draft pull request:

**PR #1 — UX: Grow Companion V1 shell and home experience**

At this snapshot the PR is:

- open
- draft
- based on `main`
- not merged
- 31 commits
- 17 changed files
- head SHA at snapshot: `ed8772bfb69e24b3fc5addb70a820736e0ca6e12`

The PR must remain treated as **work in progress** until it has been built and tested against the real development environment.

## 3. Implemented on the UX branch

The branch contains the first substantial consumer-UX migration.

### Primary navigation

Implemented target shell:

- Grow
- Timeline
- Insights
- Camera
- Mehr

Desktop uses the simplified navigation model. Mobile uses a bottom-navigation concept.

Existing technical/detail routes are retained and mapped beneath these product areas rather than removed immediately.

### Grow Home

The old tab-oriented dashboard has been replaced on the branch with a new Grow Home composition including:

- grow identity / phase header
- central status hero
- central monitoring verdict rather than a separate frontend truth
- key metrics: temperature, humidity, VPD
- semantic metric states
- prioritized “Heute interessant” content
- 24-hour climate preview
- recent Timeline preview
- climate stability
- safety-configuration nudge
- first-grow empty state

A separate lightweight `MiniChart` component was introduced for Home so the established full chart does not need to be simplified or repurposed.

### Timeline

The branch changes Timeline toward a grow-story experience:

- consumer title and explanatory copy
- quick event actions
- clearer event types such as watering, feeding, training/cut, issue and plant update
- chronological visual story
- reduced emphasis on internal metadata
- existing manual edit / image attachment behavior retained

### Insights

A dedicated Insights hub has been introduced with:

- daily interpretation framing
- open insights
- recommendations as action-oriented content
- assistant entry points
- grow report summary
- links into deeper analysis

The intent is to prioritize:

1. critical/open alerts
2. recommendations / action
3. watch patterns
4. informational insights
5. deeper chat / analysis

### Camera

A consumer Camera route has been introduced on the UX branch with the Visual Grow History direction:

- latest image emphasis
- recent visual history
- visual-analysis area
- links into timelapse/comparison/legacy image tools

The existing image functionality remains available underneath rather than being deleted.

### More

A `Mehr` hub has been introduced to remove setup/hardware/system/automation complexity from the primary navigation.

It groups links for:

- grow configuration
- measurements
- reports/comparison
- sensors and cameras
- system/data-flow status
- firmware
- safety
- notifications
- automation when device control is enabled
- full advanced settings

### Onboarding

A guided first-grow flow has been started.

Important implementation principle:

- do not hardcode a second biological phase-target truth in the frontend
- use existing backend phase templates (`phaseTemplates` / `applyPhaseTemplate`) where possible

The target flow follows the canonical UX document: crop/grow identity, photoperiod/autoflower choice, environment, intent, hardware/no-hardware path and completion.

### Translation work

The project uses German UI source text as the key for German → English translation.

The UX branch has started adding Grow Companion-specific English copy. This must be completed and reviewed before merge so the new product surfaces do not become partially untranslated.

## 4. Existing application capabilities to preserve

The UX migration must not accidentally remove or weaken the existing technical product.

Important existing capabilities include, depending on configuration:

- dashboard state
- monitoring against phase targets
- sensor readings
- derived metrics such as VPD
- zones
- historical charts
- Timeline/events
- image storage
- timelapse
- image comparison
- image observations / vision
- AI assistant
- alerts
- recommendations
- reports
- grow comparison
- experiments
- energy / costs
- sensor/node/device management
- camera management
- firmware management
- rule/automation capabilities
- AI control mode
- digital twin / learned effects
- safety limits
- audit trail
- authentication and users
- notification channels
- data retention/export

The migration strategy is to **recompose and simplify the primary experience**, not erase this depth.

## 5. Current validation status

As of this snapshot, the UX branch has **not yet been fully validated on the real deployed development environment**.

The next required workflow is on the actual dev server where the application and backend are running.

Required checks:

```text
frontend/
  npm run typecheck
  npm run lint
  npm run build
```

Then test the running application with real backend data.

### Browser review priorities

1. Grow Home
2. Mobile navigation
3. Timeline Quick Add
4. Insights
5. Camera
6. Onboarding
7. More
8. German / English switching
9. empty/loading/error states
10. desktop + mobile layouts

## 6. Known current risks / unfinished work

Before PR #1 is ready to merge, verify at least:

- TypeScript strict mode / `noUncheckedIndexedAccess`
- ESLint
- Prettier / project formatting rules
- Next.js production build
- runtime API shape compatibility
- actual data with missing/stale sensors
- VPD availability / missing inputs
- no-grow first-run state
- safety-not-configured state
- alert / breach state
- long insight and recommendation text
- Camera with and without images
- Timeline with empty and long histories
- mobile 360–430 px widths
- translation completeness
- legacy routes still function
- advanced/detail chart behavior remains intact

## 7. Development-environment recommendation

The next migration work should preferably happen in the real development environment rather than through GitHub file edits alone.

Desired loop:

```text
edit code
→ typecheck/lint/build
→ deploy/restart dev stack
→ inspect real UI
→ test real backend data
→ fix
→ repeat
```

GitHub remains the source-control layer; visual and runtime UX decisions should be checked against the deployed application.

## 8. Relationship to `main`

At the time of this snapshot:

- `main` remains the current stable/legacy product implementation.
- the Grow Companion consumer UX is in a draft migration branch.
- do not describe every target UX feature as production-ready merely because it exists in the branch.

When PR #1 or successor work is merged, update this document.

## 9. Maintenance rule

Update this file when any of the following changes materially:

- active migration branch / PR
- major screen migrated
- onboarding status
- build/test status
- deployment status
- key known blocker
- merge into `main`

Do **not** rewrite `PRODUCT_CONCEPT.md` or `UX_VISION.md` simply because implementation progress changes.

## 10. Handoff prompt for the dev server

A useful initial instruction for Codex / an AI coding session on the real development server is:

```text
Read docs/product/AI_CONTEXT.md first, then PRODUCT_CONCEPT.md,
UX_VISION.md and CURRENT_IMPLEMENTATION.md.

Work in ~/motherplant.io.
Inspect the current Git branch before changing anything.

For the Grow Companion UX branch, first run in frontend:
- npm run typecheck
- npm run lint
- npm run build

Fix failures without weakening existing backend/domain/safety behavior.
Then run/update the existing development stack and review the actual application
with real backend data, prioritizing Grow Home, mobile navigation, Timeline,
Insights, Camera, onboarding and More.

Do not merge to main until build and browser validation are complete.
```
