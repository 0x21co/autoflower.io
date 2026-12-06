# UX concept: automatic climate control

Status: product and documentation concept, not an implementation.

## 1. What this area actually is

Today's "rule assistant" (Regel-Assistent) is not an assistant you converse with, nor a
list of loose AI suggestions. It is a **switch and control area for an automatically
generated rule set**:

1. It reads the running growth phase and the target values valid today.
2. It assigns set-up devices through their roles.
3. From that it generates rules for temperature, humidity, light and base load.
4. It stores these rules as ordinary automation rules.
5. The normal rule engine executes them behind the safety policy.

The area should therefore answer three user questions:

1. **What is AutoFlower trying to achieve for my grow?**
2. **Is AutoFlower currently controlling devices – and if so, which tasks?**
3. **Do I need to do anything?**

Technical names, synthesis notes and internal rules matter only afterwards.

## 2. Recommended name

Recommendation: **Climate automation** (Klima-Automatik).

Subtitle: "AutoFlower keeps temperature, humidity and light at the target values of
your current growth phase."

"Rule assistant" is misleading: the word "rule" is technical, and "assistant" sounds
like a one-time setup dialog or a chat. "AI mode" would be catchy for marketing but
technically imprecise: generating this rule set is deterministic logic and not a free
language model. If "AI" is to stay visible, **AI-assisted climate automation** is
defensible, provided the explanation says that AutoFlower generates traceable rules
from phase and installation.

## 3. Meaning of today's "Operating mode" tile

In future the tile should not describe an operating mode abstractly. It should show the
current operating state of the climate automation in one sentence.

### State: active

```text
Climate automation                      ACTIVE

AutoFlower controls this grow according to the target
values of the phase "Flowering", day 18.

Controlled:
Temperature · Humidity · Light · Circulation

7 control tasks are active.

[Switch automation off]   [What is controlled?]
```

### State: prepared, but without device actions

```text
Climate automation                      PREVIEW

AutoFlower has prepared 7 control tasks.
At your current automation level they do not yet
control any devices.

[View automation level]   [View prepared control]
```

### State: off

```text
Climate automation                      OFF

AutoFlower monitors the grow but does not control
temperature, humidity and light automatically.

[Set up automation]
```

### State: blocked

```text
Climate automation cannot start yet

Temperature and humidity can be measured.
For automatic control the following are still missing:

• Assign exhaust                          [Assign device]
• Set safety limits                       [Set now]
```

This makes it immediately clear **which** mode is active: not "something", but the
automatically generated rule set of this grow.

## 4. New order of the status page

### 4.1 Target values for today

This information comes first because it explains the intent of the whole page.

Instead of "Use: controlled/monitored", the interface shows concrete statements:

| Measurand | Target for today | What AutoFlower does with it |
|---|---|---|
| Temperature | 25 °C, allowed 22–26 °C | Exhaust and heater keep the temperature in range |
| Humidity | 55 %, allowed 50–60 % | Exhaust and humidifier keep the humidity in range |
| VPD | 1.2 kPa | Together with the temperature determines the humidity target |
| CO₂ | 800–1,200 ppm | Observed; AutoFlower does not dose CO₂ |
| EC | 1.4–1.8 mS/cm | Observed; AutoFlower does not dose nutrients |

"Controlled" is replaced by the actual consequence. This statement must be derived from
the existing devices and generated rules, not from a fixed frontend list.

### 4.2 Climate automation

Next comes the state tile described above with exactly one main action. A successful
state shows no general readiness check.

### 4.3 Only when action is needed: complete the setup

"Is everything ready? – ready, 3 notices" is dropped. If everything suffices for
operation, there is no second green confirmation tile. If something prevents the start,
the page shows the concrete missing steps with a direct action.

Optional capabilities are shown only if their effect is relevant for the current grow.
Example:

```text
AutoFlower can lower high humidity with the exhaust.
Too-low humidity the installation currently cannot raise,
because no humidifier is assigned.

For your current target range this is no acute problem.
[Assign device]  [Leave as is]
```

A neutral notice needs a way to be closed. "Leave as is" does not mean merely clicking
it away visually: for the decision to survive the next load, the implementation needs a
stored acceptance model. Until that data model is defined, the interface must not feign
a permanent confirmation.

### 4.4 What AutoFlower is controlling right now

Today's technical rule table is grouped into understandable tasks:

```text
Keep temperature stable
Exhaust and heater · target 25 °C · active

Keep humidity in the target range
Exhaust and humidifier · target 50–60 % · active

Follow the light schedule
06:00–00:00 · active
```

A click opens the details with thresholds, priority, source and technical name. The
default view shows neither `ai:device-id:feuchte` nor raw priority values.

## 5. Assign notices correctly

The current notices sit under "Operating mode" although they mean different things.
They belong at the place of their consequence:

| Current notice | Meaning | Future place and text |
|---|---|---|
| "Leaf temperature estimated: air minus 2 K" | Calculation assumption for the VPD humidity target | Under the target value humidity/VPD, collapsed as "How was this target calculated?" |
| "Switch-off threshold for humidity raised" | Technical correction against too-tight switching | Detail of the affected control task; prominent only if the deviation is relevant in substance |
| "Without supply air, cooling, dehumidifier …" | Limited direction of effect of the existing hardware | Name only the concrete missing counter-direction, neutral and in relation to the current target |
| "3 devices without a task" | These devices are not used | Device names, current type and direct choice "Assign role" or stored "do not use for climate automation" |
| "Irrigation stays in your hands" | Irrigation is not part of this mode | Show only if a pump exists or the user can expect irrigation in this area |

Notices without action and without importance for understanding stay in a collapsible
section "Technical details" or are dropped.

## 6. Handling devices without a task

The mere count is not enough. For every device, the name, current type and possible
effect are shown:

```text
The climate automation does not use these devices:

"Shelly left" · socket
AutoFlower does not yet know what this device does.
[As heater] [As humidifier] [Other task] [Do not use]
```

The assignment changes control behavior and must therefore not be suggested blindly. An
automatic analysis may explain from existing history which effect was observed, but may
change the role only after explicit confirmation.

## 7. Rule names and technical details

Internal names such as `ai:acabluft:feuchte` stay as a stable technical identifier in
the database. The user interface generates a display name from them:

| Internal | Display name |
|---|---|
| `ai:acabluft:temperatur` | Exhaust – keep temperature stable |
| `ai:acabluft:feuchte` | Exhaust – lower high humidity |
| `ai:umluft:grundlast` | Circulation – move air evenly |
| `ai:licht:plan` | Light – follow the phase schedule |

Device ID, rule ID, priority and raw definition stay available in "Technical details"
and in the advanced rule editor.

## 8. The phase template does not belong in this area

When a phase template is applied, phases, target ranges, light schedules, value curves
and phase-dependent priorities are copied into the grow. **No automation rules are
generated** and no phase is started automatically.

Only when a phase is running and the climate automation is switched on or rebuilt are
rules created from them. At a later phase change an already switched-on climate
automation rebuilds its rule set automatically.

The phase template therefore belongs under "Set up grow → Phases and targets". The
climate automation may link there if targets are missing, but should not contain the
template as a tab of its own.

```mermaid
flowchart LR
    A[Choose phase template] --> B[Copy phases, targets, ramps and light schedules]
    B --> C[Start phase explicitly]
    C --> D[Switch on or rebuild climate automation]
    D --> E[Generate rules for the running phase]
```

## 9. Order when switching on for the first time

The safe and understandable user path is:

1. Set up hardware, roles, phase, targets and safety limits.
2. Set the desired automation level.
3. Then switch on the climate automation.
4. Review the summarized control tasks.

Technical reason: when switched on, the rules are generated immediately and, depending
on the level set **at that moment**, stored as active or deactivated. At level 0–2
deactivated rules are created; from level 3 active rules.

If the level is raised from 0–2 to 3–5 only later, the level change currently does not
automatically activate these already stored rules. A rebuild or switching the mode off
and on is then necessary. This gap belongs to WP-374 and must be explicitly visible in
the UI until the technical solution exists.

For level 5 the currently reliable flow is therefore:

```text
Set automation level 5 → switch on climate automation → review generated tasks
```

## 10. Proposed page structure

The three tabs today are replaced:

1. **Overview** – targets today, state, need for action, controlled tasks.
2. **Control tasks** – understandable groups with expandable technical details.
3. **Advanced** – rebuild, raw rules, synthesis notes and link to the rule editor.

"Phase template" moves to the grow setup. A separate "Status" tab is not needed; the
overview is the status.
