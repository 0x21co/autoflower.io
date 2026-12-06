# Draft — AI mode with phase templates

As of: 2026-09-01 · Historical decision of 2026-09-01; since 2026-09-08
**superseded** for the current plant intelligence, **not to be implemented as a control mandate**.

> The current product basis is the
> [plant intelligence product concept](../../PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md) (German),
> made concrete by the [hardware plan](../../KI_VISION_HARDWAREPLAN.md) (German).
> Rule synthesis, actuator access and adaptive setpoint changes are not part of it.
> The following draft is kept as decision history. Phase context,
> versioned templates and sources may continue to be used for observation and comparison;
> that gives no control authority. Work packages already implemented and ADR-0020
> are not retroactively treated as unbuilt by this document correction.
Spec: §3, §11, §12, §13, §17–§21, §35, §36, §49, §51, §56

The user wants to be able to say: *"I have planted the seed, I am in the seedling
phase"* — and from then on the installation knows which values apply, and holds them
itself. This document describes how that is built, which numbers stand behind it and
where they come from.

---

## 1. What is already there, and what is missing

Almost all building blocks exist. That is the most important insight of this draft — **no
second control path** is built.

| Present | Where |
|---|---|
| `GrowPhase` with `targets` (min/target/max per measurand) and `light_schedule` | `grow/models.py` |
| Phase change as API + timeline event | `api/v1/grows.py` — `POST /grows/{id}/phases/activate` |
| `GrowProfile` with `is_template`, import/export as YAML | `grow/profiles.py` |
| Deterministic rule engine with hysteresis, PID, conflict resolution | `automation/engine.py`, `rules.py` |
| Safety policy engine + actuation gateway + audit | `automation/safety.py`, `gateway.py` |
| Autonomy level 0–5 on the grow, autopilot from level 4 | `Grow.autonomy_level`, `ai/recommendations.py:autopilot` |
| Target ranges are already read — alerts, stability score, PID setpoint | `sensors/metrics.py:parse_targets` |

**The four gaps:**

1. **Target values must be typed in by hand per grow.** There is no reusable,
   professionally substantiated phase library. The example grow in `core/seed.py` has five
   phases with usable values — but these are seed data for *one* grow, not a catalog.
2. **Manual work lies between target value and device.** The phase says "RH 45–62 %".
   For the exhaust to ramp up because of it, someone has to write an `Automation` and
   enter the device ID there. Exactly this step is to disappear.
3. **The concept "role" is missing.** `grow/profiles.py` says expressly in its module
   header why devices do not belong in the profile: they have installation IDs. A recipe
   that is to switch needs the mapping *"role in the recipe" → "device in this box"*.
   The module header calls that "a package of its own". This is that package.
4. **The autopilot acts only on recommendations**, not on a setpoint. It executes
   `Recommendation` objects that arise from pattern detection — it does not control.

---

## 2. Strategy — the one decision that determines everything else

> **The AI mode does not generate switching commands. It generates rules.**

From *phase + target values + role assignment* a complete, readable rule set is
synthesized and stored as perfectly ordinary `Automation` rows. From there everything
runs along the path that already exists:

```
Phase template  ──►  Target values of the phase  ─┐
Role assignment ────────────────────────────────┬─┴─►  Rule synthesis
                                                │           │
                                                │           ▼
Measurements ──► Key figures ──► Rule engine ◄───── Automation rows
                                     │
                                     ▼
                          Safety policy ──► Gateway ──► Driver ──► Audit
```

Why so and not as a controller of its own:

* **Explainable (§2, CLAUDE.md).** The user can look at *what* the AI mode is doing right
  now — as a rule in plain language (`Rule.describe()` already exists), not as a black
  box. "Why did the exhaust run?" has an answer that can be written down.
* **Safety first.** No new path to the hardware arises. The safety policy engine stays
  the only passage, and it is not bypassed but used.
* **Testable without hardware (§49).** Rule synthesis is a pure function:
  `(phase, roles, devices) → list[Rule]`. It can be checked with tables.
* **No language model in the control loop.** Deliberate. §17 demands a deterministic
  engine, and an installation that switches a heater because a model continued a
  sentence cannot be justified. Where the AI really helps is in §7.

---

## 3. The phases — researched basis

The values below are the consensus from cultivation literature and LED manufacturer
specifications, cross-checked against the values already in `core/seed.py` (they
coincide). Sources are in §9.

**Two premises that apply to the whole table:**

* **Baseline without CO₂ enrichment.** All temperature and PPFD values apply to a room
  with ambient CO₂ (400–600 ppm). Whoever enriches runs hotter and brighter — that is a
  **template of its own** (`*-co2`), not a footnote, because otherwise someone would
  adopt the high temperatures without the CO₂ system.
* **RH values are day values (light on).** At night the humidity is naturally higher;
  the templates therefore keep `humidity_night` separately.

### 3.1 Photoperiod (standard)

| # | Phase (key) | Days | Light | Temp day °C<br>min/target/max | Temp night °C | RH % day<br>min/target/max | VPD kPa | PPFD<br>µmol/m²s | DLI<br>mol/m²d | EC<br>mS/cm | pH soil |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `germination` Germination | 3–10 | dark/18 h dim | 22 / 24 / 26 | 21–24 | 70 / 75 / 85 | 0.4–0.6 | 0–100 | – | 0.0–0.4 | 6.0–6.5 |
| 2 | `seedling` Seedling | 14–21 | 18/6 | 22 / 24 / 27 | 20 / 22 / 24 | 60 / 70 / 80 | 0.4–0.8 | 150–300 | 12–20 | 0.4–0.8 | 6.0–6.5 |
| 3 | `vegetative_early` Early vegetative | 14–21 | 18/6 | 22 / 25 / 28 | 20 / 22 / 24 | 58 / 65 / 75 | 0.8–1.0 | 300–500 | 22–30 | 0.8–1.4 | 6.0–6.5 |
| 4 | `vegetative_late` Late vegetative | 7–28 | 18/6 | 23 / 26 / 28 | 21 / 23 / 25 | 55 / 62 / 70 | 1.0–1.2 | 500–700 | 30–40 | 1.2–1.8 | 6.0–6.5 |
| 5 | `stretch` Transition / stretch (flowering week 1–3) | 21 | 12/12 | 23 / 25 / 28 | 20 / 22 / 24 | 55 / 60 / 70 | 1.0–1.2 | 600–800 | 30–40 | 1.4–1.8 | 6.0–6.5 |
| 6 | `flowering` Flowering (week 4–6) | 21 | 12/12 | 22 / 24 / 27 | 19 / 21 / 23 | 45 / 52 / 60 | 1.2–1.4 | 700–1000 | 35–45 | 1.8–2.2 | 6.0–6.5 |
| 7 | `late_flowering` Late flowering / ripening (week 7 → harvest) | 14–21 | 12/12 | 20 / 22 / 25 | 17 / 19 / 21 | 38 / 45 / 52 | 1.2–1.6 | 600–900 | 30–40 | 1.8–2.2 →&nbsp;flush 0.0–0.4 | 6.0–6.5 |
| 8 | `drying` Drying | 7–14 | dark | 15 / 18 / 20 | = day | 55 / 60 / 65 | 0.7–0.9 | 0 | – | – | – |
| 9 | `curing` Curing | 21+ | dark | 15 / 18 / 21 | = day | 58 / 62 / 65 | – | 0 | – | – | – |

For hydro/coco **pH 5.6–6.0** applies instead of 6.0–6.5 — therefore the medium is a
feature of the template (`medium: soil | coco | hydro`), not a free note.

### 3.2 Autoflower

Autoflowering varieties switch **by age**, not by light length. The template is called
`autoflower-standard`, has **18/6 or 20/4 throughout**, skips `stretch` as a light change
of its own and is shorter:

`germination` 3–7 d · `seedling` 14 d · `vegetative_early` 14 d · `flowering` 28 d ·
`late_flowering` 14–21 d · `drying` · `curing` — in total under 10 weeks from sowing.

**The important difference in code:** with autoflower the phase change must *not* set the
light schedule from 18/6 to 12/12. A template that did this would cost yield. That is why
every phase carries its light schedule itself instead of deriving it from the kind of
phase.

### 3.3 Ramps within a phase

The research is unambiguous at one point that a rigid min/target/max cannot represent: in
**late flowering temperature and humidity are lowered over the weeks** — roughly from
26 °C / 60 % to 20 °C / 45 % in the last week. A jump at the phase change would be a cold
shock.

Therefore a phase optionally gets `ramps`: support points over the phase day, between
which one interpolates linearly.

```yaml
- key: late_flowering
  planned_days: 21
  targets:
    temperature: { min: 20, target: 22, max: 25 }
  ramps:
    temperature: [{ day: 0, target: 25 }, { day: 14, target: 22 }, { day: 21, target: 20 }]
    humidity:    [{ day: 0, target: 52 }, { day: 21, target: 45 }]
```

If `ramps` is missing, `targets` applies constantly. The ramp shifts **only** `target`;
`min`/`max` stay the band limits of the whole phase so that the alert margin does not
move along.

---

## 4. Data model

Four additions. Three of them are new columns on existing tables — the catalog is the
only new table.

### 4.1 `phase_template` — the catalog (new)

```
phase_template
  id            uuid
  key           text        # "photoperiod-soil-standard"
  version       int
  name          text        # "Photoperiodisch · Erde · Standard"
  description   text
  medium        text        # soil | coco | hydro | null
  cultivar_type text        # photoperiod | autoflower
  is_system     bool        # shipped, not deletable
  source        text        # origin/evidence, see §9
  data          jsonb       # phase list, format below
  unique(key, version)
```

**Why a table of its own instead of `GrowProfile(is_template=True)`?** According to its
module header a `GrowProfile` is a *recipe for an installation* — it brings zones and
safety limits with it. A phase template is narrower and is used differently: it is
shipped, versioned, and when creating a grow exactly one is chosen. Putting both into one
table would mean reading `data` differently depending on `kind`.

Alternative, if this proves to be a duplication during the build: add
`ProfileKind.PHASES`. Decided when building WP-082 and recorded as an ADR.

### 4.2 `device.role` — the missing assignment (new column)

```
device.role  text | null
```

A closed list, unlike `device.type` (free text):

`exhaust` · `intake` · `circulation` · `heater` · `cooler` · `humidifier` ·
`dehumidifier` · `light` · `pump` · `co2` · `dehumidifier_passive`

It **must** be closed because the rule synthesis derives from it in which direction a
device acts. With free text one would have "Abluft", "abluft" and "exhaust-main" as three
roles, and the installation would guess. Whoever has not assigned a role gets it reported
as an open point when switching on the AI mode — not guessed.

Several devices per role are allowed (two circulation fans). One role per device.

### 4.3 `grow` — the mode itself (new columns)

```
grow.ai_mode_enabled        bool   default false
grow.phase_template_id      text | null   # from which the phases arose
grow.ai_mode_config         jsonb  default {}
```

`autonomy_level` stays what it is and is **not** replaced. The AI mode is no sixth level,
but the question *"where do the setpoints come from"*. Both together:

| `ai_mode_enabled` | `autonomy_level` | Behavior |
|---|---|---|
| off | 0–5 | as today |
| **on** | 0–2 | Rules are generated and **displayed**, but nothing is switched — the dry run |
| **on** | 3 | every synthesized action needs approval |
| **on** | **4–5** | **what the user describes**: the installation holds the phase itself |

The dry run is intentional: one wants to see what the installation *would do* before
giving it the devices. That is also how a user builds trust (§2, "Progressive
Autonomy").

### 4.4 `grow_phase` — ramps and origin (new columns)

```
grow_phase.ramps        jsonb default {}
grow_phase.template_key text | null   # from which template phase it arose
```

The phases stay **copies** in the grow, not references into the template. A running grow
must not change because someone edits a template or imports a new version. Exactly for
this reason the catalog is versioned and `template_key` is only origin.

---

## 5. Configuration — what a template looks like

A template is YAML, in the same style as the grow profiles (`grow/profiles.py`), so that
import/export/sharing take the same path. (The shipped example texts are German; they are
reproduced here with translated comments.)

```yaml
format_version: 1
kind: phase_template
key: photoperiod-soil-standard
version: 1
name: Photoperiodisch · Erde · Standard
description: >
  Baseline without CO2 enrichment, LED, pot in soil. Conservatively designed:
  the values are the consensus range, not the maximum.
medium: soil
cultivar_type: photoperiod
source: see docs/design/AI-MODUS-PHASEN.md §9

# What counts as leading in this template when targets contradict each other.
# Exhaust lowers humidity AND temperature - somebody has to win.
priority:
  default: [humidity, temperature, vpd, co2]
  late_flowering: [humidity, temperature, vpd]   # mold beats warmth

phases:
  - key: seedling
    name: Keimling
    ordinal: 1
    planned_days: 18
    light_schedule: { on: "06:00", off: "00:00", ramp_min: 15 }
    targets:
      temperature:       { min: 22, target: 24, max: 27 }
      temperature_night: { min: 20, target: 22, max: 24 }
      humidity:          { min: 60, target: 70, max: 80 }
      vpd:               { min: 0.4, target: 0.6, max: 0.8 }
      ppfd:              { min: 150, target: 220, max: 300 }
      co2:               { min: 400, target: 600, max: 900 }
      ec:                { min: 0.4, target: 0.6, max: 0.8 }
      ph:                { min: 6.0, target: 6.3, max: 6.5 }
    irrigation:
      per_event_ml: 100
      max_daily_ml: 300
      substrate_moisture: { min: 45, target: 55, max: 70 }
    notes: >
      Little light, much humidity. Almost no fertilizer - the seedling lives off the seed.

  - key: late_flowering
    name: Späte Blüte
    ordinal: 6
    planned_days: 21
    light_schedule: { on: "08:00", off: "20:00", ramp_min: 15 }
    targets:
      temperature: { min: 20, target: 22, max: 25 }
      humidity:    { min: 38, target: 45, max: 52 }
      vpd:         { min: 1.2, target: 1.4, max: 1.6 }
    ramps:
      temperature: [{ day: 0, target: 25 }, { day: 21, target: 20 }]
      humidity:    [{ day: 0, target: 52 }, { day: 21, target: 45 }]
```

And the configuration on the grow (`grow.ai_mode_config`) — what the user sets per
installation, not per recipe:

```yaml
leading_metric: vpd          # DECIDED as default. Alternative: temperature+humidity
night_control: true          # run own setpoints at night
phase_advance: confirm       # DECIDED as default. Alternatives: automatic | manual
roles_required: [exhaust, circulation]   # without these the mode does not start
excluded_roles: [pump, co2]  # first cut: climate only (see §6.4)
regeneration: on_phase_change   # when rules are regenerated
```

**`leading_metric: vpd` is decided.** At a fixed VPD, temperature and humidity are not
independent — whoever controls both separately gets two controllers working against each
other.

What "VPD leads" means concretely for the synthesis, see §6.2.1: the VPD is the
**controlled variable**, temperature and humidity are **manipulated means**, and their
min/max from the template remain **boundary conditions** that the controller may not
leave. Switchable to `temperature+humidity`, then two separate loops control as before.

---

## 6. The control loop

### 6.1 What happens when switching on

`POST /api/v1/grows/{id}/ai-mode` with `{"enabled": true, "template_key": "..."}`:

1. **Check** — are there phases? Is one active? Are the roles in `roles_required`
   filled? Is there a sensor delivering current values for every controlled quantity?
   Are safety limits set (§35)? If something is missing, the mode does **not** start and
   the report says what is missing — like `ApplyReport` for the profiles.
2. **Synthesize rules** from active phase + roles + device properties.
3. **Replace old synthesized rules**; hand-created ones stay untouched.
4. **Timeline event** `ai_mode_enabled` with the generated rule set in the payload (§16, §56).

### 6.2 Rule synthesis — the core function

```python
def synthesize(phase: GrowPhase, day: int, devices: Sequence[Device],
               config: AiModeConfig) -> list[Rule]:
    """(phase, phase day, devices, configuration) -> rule set. Pure, no DB."""
```

For every target quantity and every matching role a rule arises. The kind depends on the
device's `ControlMode`, which already exists:

| `ControlMode` | Rule kind | Example |
|---|---|---|
| `ON_OFF` | **Hysteresis** (mandatory, §19) | Dehumidifier ON above `max`, OFF below `target` |
| `PERCENT` / `PWM` | **PID** on `target` | Exhaust, setpoint = interpolated target temperature |
| `COMMAND` | Schedule | Light from `light_schedule` |

The hysteresis falls out of the target band: `on_above = max`, `off_below = target`. The
gap is thus automatically `max - target` — larger than `MIN_HYSTERESIS_GAP = 1.0` for all
templates in §3, except for pH. **pH and EC are not controlled**, only monitored (see
§6.4).

For roles that contradict each other, `priority` from the template decides over
`Rule.priority` — the conflict resolution in `RuleEngine._resolve_conflicts` already
exists.

Example, late flowering, day 14, target temperature interpolated 22.3 °C:

```
[AI] Exhaust — PID on temperature=22.3 °C, output 20–90 %, priority normal
[AI] Dehumidifier — ON when humidity > 52 %, OFF when < 45 %, priority high
[AI] Circulation — permanently 40 %, priority low
[AI] Heater — ON when temperature < 19 °C (night), OFF when > 21 °C
[AI] Light — 08:00–20:00, ramp 15 min
```

These five lines are what the user sees. That is the answer to "what is the AI mode doing
right now".

### 6.2.1 How "VPD leads" works concretely

A single PID on the VPD whose output goes to heater, exhaust, humidifier and
dehumidifier at once would be a controller with four manipulated means and no conflict
resolution. Instead a **cascade** — two loops, both with existing building blocks:

**Outer loop — the VPD becomes a humidity target band.**

The temperature is closely bound in a phase anyway (light, root zone, inertia) and is the
expensive, slow manipulated means. The humidity is the fast and cheap one. So the
temperature is controlled to its phase `target`, and from the VPD target band at the
**actual** leaf temperature the matching RH band is calculated back:

```
rh_target = 100 · (1 − vpd_target / SVP(t_leaf))
```

`SVP` is the saturation vapor pressure curve; the formula is already in
`sensors/metrics.py`, where the VPD is computed as a derived key figure — it is only
rearranged, not reinvented.

**Leaf temperature:** If there is a `leaf_temperature` sensor (the example grow in
`core/seed.py` has one), it is used. Otherwise air temperature minus an offset, default
**2 K**, configurable. The offset is **reported when it is estimated** — a VPD from a
guessed leaf temperature is an estimate, and it should not look like a measurement.

**Inner loop — boundary condition beats setpoint.**

The computed RH band is **intersected** with the RH band of the template:

```
rh_effective = [max(rh_target_min, rh_template_min), min(rh_target_max, rh_template_max)]
```

Why the intersection and not simply the VPD value: the RH band of the template is not a
convenience but a limit for other reasons — 70 % in late flowering is a mold risk even if
the VPD arithmetically fits at the temperature currently prevailing. **The boundary
condition wins.**

**If the intersection is empty, nothing is guessed.** Then the VPD target and the RH
target are incompatible at this temperature — usually because the temperature is far from
its target. The mode then controls to the RH band of the template, reports the conflict
as an alert and writes it into the reasoning. A controller that invents an intermediate
value in such a case produces a number nobody can explain.

The rule set from §6.2 then looks like this in late flowering, day 14, at 22.3 °C:

```
[AI] Exhaust      — PID on temperature = 22.3 °C, output 20–90 %
[AI] Dehumidifier — ON when humidity > 51 %, OFF when < 44 %
                    (from VPD 1.4 kPa at T_leaf 20.3 °C → RH 41–52 %,
                     intersected with template 38–52 %)
[AI] Circulation  — permanently 40 %
[AI] Heater       — ON when temperature < 19 °C (night), OFF when > 21 °C
[AI] Light        — 08:00–20:00, ramp 15 min
```

The parenthesis is the point: **every threshold is traceable back to its origin.**

### 6.3 Phase progress

The scheduler checks per cycle: `phase_day >= planned_days`?

* `phase_advance: confirm` (default) — a `Recommendation` arises
  ("Day 21 of flowering reached — switch to late flowering?"). The human decides.
* `automatic` — the change is executed, with a timeline event.
* `manual` — nothing; the user switches themselves.

**`confirm` is the default, and that is a decision in substance, not a convenience.** A
plant is not a calendar: the switch into flowering depends on its size, the end of
flowering on the trichomes. A calendar day is a proposal, not a finding. With `automatic`
this is stated in the confirmation.

At every change: re-synthesize rules, event `grow_phase_changed` (already exists), reset
PID states (otherwise the integral part carries the old setpoint along).

### 6.4 What the AI mode does **not** touch — and why

This list is the most important part of the draft.

* **The pump / irrigation.** **Decided: the first cut is climate only, irrigation stays
  by hand** and is added later (WP-087). That is the only defensible order anyway,
  because **WP-079 is open**: the maximum run time *only blocks the next request* and
  does **not** switch off a running pump; `duration_s` is evaluated nowhere. Autonomous
  irrigation on this basis would mean that a jammed rule lets the pot overflow while the
  safety net looks on. WP-087 therefore depends on WP-079. Until then the mode says when
  switching on that irrigation runs by hand — it does not conceal the gap.
* **pH and EC.** They stand in the templates as **target ranges for monitoring** — the
  alert triggers when they drift out. They are not controlled: that would need dosing
  pumps as a role, a stirrer, a dwell time and a safety consideration ("what if the pH
  sensor has dried out"), which are packages of their own. A target range that is only
  observed is honest; one that is half controlled is dangerous.
* **Safety limits.** A template may set `safety_limits` **only tighter**, never wider.
  That is a hard check on application, not a hint. Otherwise an imported template would
  be a way to undermine §35 — and they are supposed to be importable.
* **CO₂ enrichment.** **Decided: not in the first cut.** The CO₂ target ranges stand in
  the templates and are **monitored**, but not dosed. If later after all: only with the
  role `co2` filled **and** a CO₂ sensor present — dosing without measurement is a danger
  to people with CO₂, not a yield topic.

**The roles in the first cut are thus:** `exhaust`, `intake`, `circulation`, `heater`,
`cooler`, `humidifier`, `dehumidifier`, `light`. The list in §4.2 is still created
completely — extending a closed enum later costs a migration, and `pump` and `co2` are
already right as a role even if the mode does not touch them.

### 6.5 Failure

If the leading sensor fails (`sensor_stale_timeout_s`, §36), the existing emergency
operation in the gateway takes effect. In addition: the AI mode **does not switch itself
off**, but reports and drives the affected quantity to the last known safe output. A mode
that silently ends on a sensor fault leaves an installation without control and without
a message — worse than both.

---

## 7. Where the AI actually sits

Not in the control loop. It sits at three places around it, and all three already exist
as a building block:

1. **Target value correction** — `ai/digital_twin.py` knows how *this* box reacts. After
   enough cycles it can propose: "In this box the night humidity in flowering lies
   permanently at the upper edge; lower the target band by 3 %?" That is a
   `Recommendation` (§55) — the human decides, and from level 4 the autopilot. **The
   template is never overwritten in doing so**, only the phase of this grow.
2. **Explanation** — `ai/assistant.py` answers "why did the exhaust run at 80 % last
   night?" from audit log and effect measurement (§51). The rule set makes this question
   answerable at all.
3. **Forecast** — `ai/forecast.py` sees the humidity rise coming after lights-off and
   raises the exhaust *beforehand*. Exactly the level-2 example from §3. As feed-forward
   onto the synthesized rule set, not next to it.

---

## 8. Work packages

| WP | Title | Dep | Content |
|---|---|---|---|
| **WP-082** | Phase template library | 078 | `phase_template` table + migration, YAML format, import/export, seed of the two templates from §3 (`photoperiod-soil-standard`, `autoflower-standard`), API `GET/POST /phase-templates`, apply to a grow, ADR "own table instead of GrowProfile" |
| **WP-083** | Device roles | 082 | `device.role` + migration, closed role list (complete, §6.4), assignment in the interface, check report "which role is missing" |
| **WP-084** | Climate rule synthesis | 083 | `automation/synthesis.py` — pure function `(phase, day, devices, config) → list[Rule]`, VPD cascade from §6.2.1, ramp interpolation, marking of synthesized `Automation` rows, table tests |
| **WP-085** | AI mode as operating mode | 084 | `grow.ai_mode_*` + migration, switching on/off with check report, dry run at level 0–2, phase progress (`confirm`), regeneration on phase change, timeline/audit, view "what is the mode doing right now", simulation driver (§49) |
| **WP-086** | Adaptive target values | 085 | Digital twin proposes band corrections as `Recommendation` — downstream |
| **WP-087** | Irrigation in AI mode | 085, **079** | Role `pump` in the rule set, substrate moisture as target quantity, watering events in the timeline. **Only after WP-079** (§6.4) |

**WP-079 is thereby decoupled.** It remains a standalone safety finding and must be done
— but because the first cut does not touch the pump, it no longer blocks WP-082 to
WP-085. It is a prerequisite only for WP-087.

Every package follows the feature process from CLAUDE.md §3a. The first visible benefit
arises after **WP-085**; WP-082 alone already brings the catalog when creating a grow.

---

## 9. Sources

Environmental values and phases:

- [VPD-based environmental parameters per stage (LED and HPS, day/night separate)](https://www.rvlsmo.com/blogs/news/environmental-parameter-suggestions)
- [VPD table and calculator per growth phase](https://www.norddampf.com/en/vaporizer-blog/vpd-rechner-und-tabelle/)
- [VPD basics and target ranges per phase (Atami)](https://atami.com/usa/blog/cultivation/what-is-vpd-perfect-your-cannabis-growing-with-ideal-humidity-and-temperature-settings)
- [Optimal VPD values for seedling, vegetative, flowering](https://marijuanapackaging.com/blogs/resources/optimal-vpd-levels-for-different-plant-growth-stages-seedlings-vegetative-and-flowering)
- [Temperature and humidity chart for the grow room](https://trimleaf.com/blogs/articles/grow-room-temp-and-humidity-chart-for-perfect-climate-control)

Light:

- [PPFD targets for seedling, vegetative, flowering](https://www.thriveagritech.com/blog-posts/cannabis-ppfd-guide-seedling-veg-flower-targets)
- [DLI and PPFD per growth phase](https://loyaltothesoil.neocities.org/cannabis-light-requirements)
- [Yield, potency and leaf photosynthesis with increasing light intensity (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8144505/)
- [High light intensity and cannabinoid biosynthesis (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12583074/)

CO₂:

- [CO₂ in the phases of the life cycle](https://mgmagazine.com/products-innovation/flower-cultivation/harnessing-co2-for-potency-and-yield/)
- [CO₂ for cannabis cultivation (Fluence)](https://fluence-led.com/resources/co2-for-cannabis-cultivation/)

pH and EC:

- [pH and EC values per growth phase](https://www.greengenius.com.au/blogs/news/ph-and-ec-levels-by-growth-stage-chart)
- [EC per phase for soil, coco and hydro](https://www.greenavengerseeds.com/dialing-ec-by-phase-seedling-veg-flower-flush-no-guesswork/)

Phases, duration, autoflower:

- [Life cycle and phase duration](https://growithjane.com/cannabis-plant-life-cycle-stages/)
- [Morphological characterization over the complete life cycle (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10610221/)
- [Flower development controlled via photoperiod and gibberellin (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11560369/)
- [Autoflowering cannabis — switching by age instead of light length](https://en.wikipedia.org/wiki/Autoflowering_cannabis)

Drying and curing:

- [The 60/60 method for drying](https://www.planacan.io/post/a-quick-guide-to-the-60-60-drying-method-for-cannabis)
- [Correct RH when drying and curing](https://thehouseofhydro.com/blogs/fog-blog/cannabis-drying-curing-humidity)
- [Elevated RH lowers cannabinoid content and delays flowering (peer-reviewed)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12666426/)

**On reliability:** The peer-reviewed works cover light, humidity effect and phase
morphology. Temperature, VPD and EC bands come from consistent practitioner literature —
they are consensus ranges, not measurement results. The templates are therefore designed
**conservatively** (middle of the consensus range, not the edge), carry their origin in
`source`, and **every value is overridable** (CLAUDE.md §6: nothing hard in code).

---

## 10. Decided framework

Decided by the user on 2026-09-01:

| Question | Decision | Affects |
|---|---|---|
| Leading quantity | **VPD** | §5 `leading_metric`, §6.2.1 cascade |
| Irrigation | **by hand for now**, add later | §6.4, WP-087 (dep 079) |
| Scope of the first cut | **climate only** — no CO₂ dosing | §6.4, role list, WP-084 |
| Templates at the start | **`photoperiod-soil-standard` + `autoflower-standard`** | WP-082 |
| Phase progress | **`confirm`** | §6.3 |

**What remains open from this and is decided in the respective package:**

* WP-082 — own table or `ProfileKind.PHASES`? Record as an ADR (§4.1).
* WP-084 — default air→leaf offset: 2 K assumed (§6.2.1). Check against the simulation
  during the build and correct if needed.
* WP-085 — what happens to hand-created rules that apply to the same role as a
  synthesized one? Proposal: leave them, report the conflict, do not overwrite.
