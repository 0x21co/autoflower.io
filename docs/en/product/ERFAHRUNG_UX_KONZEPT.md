# UX concept: experience and learned device effects

Status: product and documentation concept, not an implementation.

## 1. Purpose of the area

"Experience" (Erfahrung) answers exactly one domain question:

> What has AutoFlower learned from past device changes about the effect on my
> specific installation?

Example: after several comparable changes, AutoFlower can determine how much the
humidity typically changes when the exhaust output is raised by ten percentage points.
The result always belongs to this grow, this device and this measurand.

The basis is not free AI text. The application measures suitable device actions before
and after, stores the effect in the action log and, from at least four usable actions,
forms a robust median with uncertainty.

## 2. What the learned effects actually do today

The current runtime code uses learned effects to evaluate later device effects against
a grow- and device-specific expectation. After every new effect measurement the models
are recomputed automatically.

There is also code that could carefully blend PID proposals with a learned effect.
This adapter is currently **not connected to the automation scheduler** in the running
application context. The statement in the current interface that the "model weight"
determines how strongly the effect flows into the control therefore does not describe
the currently active runtime behavior.

Until a deliberate product decision and implementation exist, the interface must say
honestly:

> AutoFlower currently uses this experience to evaluate whether device actions had the
> expected effect. The running climate control is not adjusted by it yet.

Enabling adaptive control is a feature of its own that is safety-relevant, not a text
fix.

## 3. The four tabs today

### 3.1 Overview

**Current content:** Explanation of the learning method and the button "Learn again now".

**Actual purpose:** Trigger a manual rebuild of the models from already evaluated audit
entries. The process collects no new measurements, evaluates no action that is not yet
due and switches nothing. Normally the same rebuild happens automatically as soon as
new effects have been evaluated.

**Problem:** The button looks like the start of a necessary learning process although
the process already runs automatically. After success the page does not show whether
models are new, changed, unchanged or removed.

**Goal:** The overview shows the learning state and the last change. The manual rebuild
moves to "Advanced" and reports a concrete result.

### 3.2 Environment

**Current content:** Current sensor values of the grow.

**Actual purpose in this area:** None. These values are delivered together with the
learned models from the same API endpoint, but they are neither the model's samples nor
an explanation of its calculation. The page merely shows a second, simpler view of the
measurements.

**Goal:** Remove the tab. If context is needed for a learned effect, the associated
measurand, time range and example actions are shown directly at that effect. Current
measurements stay in monitoring.

### 3.3 Devices

**Current content:** Current output and on/off state of all devices of the grow.

**Actual purpose in this area:** Likewise none. The current device state is not the
learned device effect and does not explain the model. It is a redundant device
overview.

**Goal:** Remove the tab. Each learned effect names the understandable device name.
Current operation and state stay in the device view.

### 3.4 Learned effects

**Current content:** The actual domain function, currently as a table with device ID,
effect per ten percentage points, uncertainty, samples, model weight and time range.

**Actual purpose:** Show which repeatable effect was derived from evaluated actions and
how reliable the data basis is.

**Problem:** The default view shows technical raw values instead of the meaning.
"Model weight" is not a probability of success and does not influence the running
control at present. Device IDs instead of names and uncommented signs demand technical
prior knowledge.

**Goal:** This becomes the central content of the page.

## 4. Proposed new presentation

### Overview with existing experience

```text
Experience of your installation

From 23 evaluated device actions AutoFlower has
learned 3 reliable relationships.

Exhaust lowers humidity
When the exhaust was raised by 10 percentage points,
humidity typically dropped by 1.4 points.
Basis: 9 actions · assessment reliable
[Examples and calculation]

Heater raises temperature
At +10 percentage points the temperature mostly rose
by 0.3 °C. The results still scatter considerably.
Basis: 5 actions · more data needed
[Examples and calculation]
```

### Not enough experience yet

```text
AutoFlower is still gathering experience

For a reliable statement AutoFlower needs at least
four evaluable changes of the same device with the same
measurand. That happens automatically during operation.

Exhaust → humidity       3 of at least 4 actions
Heater → temperature     1 of at least 4 actions

You do not need to trigger anything.
```

The progress display presupposes that the backend also provides groups that cannot yet
form a model, including their sample count. That is a data contract change and is
recorded in the work package.

## 5. Understandable quality levels

Raw values stay in the details. The default view uses verbal categories that are
transparently derived from sample count and relative uncertainty:

| Display | Meaning |
|---|---|
| First tendency | Minimum count just reached or high scatter |
| Getting more reliable | Several repeated actions, but still noticeable uncertainty |
| Reliable experience | Enough repeated actions and low relative uncertainty |
| Contradictory effect | Sign or results do not fit together stably; do not use to adjust the control |

The categories must not be called "certainty" or "probability" if the number is merely
a blended weight of sample count and uncertainty.

## 6. Result of the manual rebuild

If the button stays as a diagnostic function, it reads "Recompute experience from log"
and sits under "Advanced". The result stands right next to it:

- "3 effect models recomputed; 1 of them has changed."
- "No new evaluated device action – experience is unchanged."
- "1 earlier assessment removed because its data basis is no longer sufficient."

For this the endpoint must deliver before/after differences. Today's endpoint returns
only the snapshot that is current afterwards.

## 7. Proposed page structure

1. **Experience** – plain-language cards of the learned effects and learning progress.
2. **Details** – samples, time range, uncertainty, method and example actions.
3. **Advanced** – manual rebuild and technical diagnosis.

The tabs "Environment" and "Devices" are dropped. Both pieces of information already
exist in their professionally correct places.

## 8. Link to the automation

The page expressly shows one of the following product states:

- **Active for evaluation only:** Learned experience evaluates device effects but does
  not change the control. This is the current state.
- **Adaptive control enabled:** Experience may influence a control proposal within
  clearly named limits. This state exists only after implementation and must be visible
  with an on/off switch, limits, audit explanation and fallback to the static
  controller.

A learned effect must never silently become control just because enough samples exist.
