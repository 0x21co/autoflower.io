# Analysis, derivations and data life cycle

As of: 16 September 2026. This document describes the current runtime code.

## The short answer to the level question

The installation does **not** start analyzing only at automation level 2. For every
active grow the following already run independently of the automation level:

- storing measurements,
- searching for conspicuous patterns ("observations"),
- computed forecasts,
- effect measurement after suitable device actions and
- learning grow- and device-specific effects.

Level 2 unlocks a different processing layer: from existing data and observations,
**recommendations** may now arise. A recommendation supplements an observation with a
possible action. This separation is important:

```mermaid
flowchart LR
    A[Measurements and device actions] --> B[Analysis]
    B --> C[Observation]
    B --> D[Forecast]
    B --> E[Learned device effect]
    C --> F{Automation level at least 2?}
    D --> F
    E --> F
    F -->|No| G[No new recommendation]
    F -->|Yes| H[Recommendation with reasoning]
    H --> I{Level and kind of recommendation}
    I -->|Level 2| J[Human carries it out themselves]
    I -->|from level 3| K[Execution possible after approval]
    I -->|from level 4| L[Certain device actions possible automatically]
```

The precise classification is therefore:

| Level | Collect data | Analyze and store derivations | New recommendations | Rules may act |
|---|---|---|---|---|
| 0 | Yes | Yes | No | No |
| 1 | Yes | Yes | No | Yes |
| 2 | Yes | Yes | Yes | Yes |
| 3–5 | Yes | Yes | Yes | Yes |

The difference between 0 and 1 in the current code is therefore mainly the permission
for already active rules. The older name "Insights" for level 1 wrongly suggests that
the analysis starts there. It does not.

## What is a "derivation"?

The term is not a single data type. Different results arise in the system with different
tasks:

| Result | Meaning | Storage |
|---|---|---|
| Observation / insight | A conspicuous pattern, e.g. an unusual rise or a missing device effect | Own database row with text, evidence, period, occurrences and software version |
| Forecast | Verifiable statement whether a measurand is expected to leave its target band | Own database row with prediction, target time and later hit/miss evaluation |
| Recommendation | Observation plus possible action, risk, expected result and, where applicable, a concrete action or rule | Own database row with status history |
| Learned effect | Measured relationship between an output change and a measurand for grow and device | One current model row per grow, device and measurand |
| Action effect | Before/after measurement of an executed device action | In the associated audit entry |

These procedures are predominantly hard-coded statistics and domain logic. They need no
language model. An external or local AI provider is added only for the model-based
functions intended for it.

## How often is it analyzed?

For active grows the pattern analysis runs every ten minutes by default. In the same run
forecasts arise and – from level 2 – recommendations. From level 4 the recommendation
autopilot follows.

The effect of executed actions is checked in a cycle of its own of one minute, because
later measurements must exist first. As soon as new effects have been evaluated, the
learned effect models of the affected grow are recomputed automatically from the audit
log. The button "Learn again now" repeats this calculation manually; it starts no
fundamentally different learning process.

## Are the stored derivations limited?

There is no uniform upper limit for all derivations. The data types behave differently:

- **Observations:** A persisting identical finding is not created anew every ten
  minutes. The open entry is updated and counts its occurrences. When the state is over,
  it is closed and kept as grow history.
- **Forecasts:** For the same measurand at most one forecast arises per hour. Due
  forecasts are later evaluated as hit, miss or "no data" and stay stored.
- **Recommendations:** An identical, still-open proposal is updated. Proposals already
  decided are not rewritten; if the situation recurs later, a new entry can arise.
- **Learned effects:** There is exactly one model row per combination of grow, device
  and measurand. A learning run overwrites it with the current result or removes it if
  the basis no longer suffices.
- **Action log:** Device actions and their measured effects stay part of the history.
  The effect models are recomputed from this log.

The calculation procedures use limited observation windows, for example seven days for
certain baselines or one hour of forecast horizon. This is to be distinguished from the
retention period: a closed result is not deleted automatically because of it.

## What happens when completing, aborting and deleting a grow?

### Complete or abort

The grow stays fully preserved and readable. Its measurements, observations, forecasts,
recommendations, rules, action logs and learned effects remain in the application. The
periodic analysis and recommendation runs process only active grows and create no new
results for the completed grow.

### Delete permanently via the interface

The normal delete dialog first requires "complete" or "abort", shows the scope of the
deletion, requires the full grow name and then uses the complete deletion. In doing so
all database tables with this grow ID as well as the associated measurement aggregates
and image files are removed. This includes in particular:

- measurements, key figures and phases,
- observations, forecasts and recommendations,
- learned effect models,
- automation rules and grow events,
- audit/action logs of this grow,
- images and image analyses.

Sensors, cameras and devices are reusable hardware. They are kept, lose their grow
assignment and are deactivated.

A pure usage row about a paid or counted AI model call remains without grow assignment.
It contains neither question nor answer, measurement or content-related derivation, but
only surface, provider, model, time and billing status. Messages already sent,
downloaded exports and external backups lie outside the application deletion.

```mermaid
flowchart TD
    A[Grow no longer actively used] --> B{What should happen?}
    B -->|Complete or abort| C[Everything stays readable]
    B -->|Delete permanently| D[Delete grow-related content and derivations]
    D --> E[Detach and deactivate hardware]
    D --> F[Remove media from application storage]
    D --> G[Keep pure AI usage row without grow reference]
```

## Consequence for the product terms

The levels should not be explained as if they switched on "data collection", "analysis"
and "thinking" one after another. The more understandable relationship is:

- The installation observes and learns in the background as long as the grow is active.
- The automation level determines **which action may arise from it**.
- Level 0 prevents automatic device actions.
- Level 1 allows set-up rules.
- Level 2 allows new recommendations.
- From level 3 the implementation of these recommendations is released step by step.

## Code basis

- Analysis flow: `backend/api/main.py::_insight_loop`
- Observations: `backend/ai/insights.py`
- Forecasts: `backend/ai/forecasts.py`
- Recommendations and level barrier: `backend/ai/recommendations.py`
- Effect measurement: `backend/automation/effects.py`
- Learned effects: `backend/ai/digital_twin.py`
- Complete deletion: `backend/grow/deletion.py`
- Delete dialog: `frontend/app/grows/page.tsx`
