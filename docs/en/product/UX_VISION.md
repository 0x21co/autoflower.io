# AutoFlower — UX Vision

> **Status:** Canonical UX source of truth  
> **Scope:** User experience, information architecture, interaction principles and screen intent.  
> **Implementation note:** Existing routes and backend structures may differ. This document defines the desired product experience, not necessarily the current code layout.

## 1. UX north star

motherplant must **not feel like an IoT dashboard**.

The interface should answer the user's questions in this order:

1. Is my grow okay?
2. What is important right now?
3. Do I need to do anything?
4. Why?
5. Show me the details if I want them.

A normal user should not need to understand the internal architecture to understand the grow.

## 2. Primary navigation

The target top-level navigation has exactly five areas:

1. **Grow** — current status and the primary home experience
2. **Timeline** — chronological story of the grow
3. **Insights** — interpretation, recommendations and assistant
4. **Camera** — visual grow history, comparison and timelapse
5. **Mehr / More** — setup, zones, devices, reports, automation and system settings

### Desktop

Use a left sidebar.

### Mobile

Use a bottom navigation bar:

```text
Grow · Timeline · Insights · Camera · Mehr
```

Do not expose the following as primary top-level concepts:

- Sensor Registry
- Device Registry
- MQTT
- Analytics
- VPD
- Events
- Automations
- API

Those are implementation or advanced concepts.

## 3. Grow Home

The Grow screen should handle roughly 80% of everyday visits.

The user should understand the current situation within approximately five seconds.

### Target hierarchy

```text
WHITE WIDOW
Tag 43 · Blütewoche 4

● Alles sieht gut aus
Dein Grow liegt aktuell im Zielbereich.
Die letzten 24 Stunden waren stabil.

────────────────────────

24,8 °C       58 %       1,27 kPa
Optimal       Optimal    Optimal
Temperatur    Feuchte    VPD

Alle Messwerte →

────────────────────────

✦ HEUTE INTERESSANT

Nach dem Ausschalten des Lichts steigt
Deine Luftfeuchtigkeit regelmäßig an.

Aktuell musst du nichts ändern.

Warum? →

────────────────────────

KLIMA · 24 STUNDEN

[ simple trend ]

Verlauf ansehen →

────────────────────────

HEUTE
09:42  Gegossen · 2,0 L
12:04  Tagesfoto
18:10  Klima stabil

Ganze Timeline →

────────────────────────

KLIMASTABILITÄT
92 % · Sehr stabil
```

### Home rule

**Meaning is more important than the raw number.**

`24.8 °C — Optimal` is better than just `24.8 °C`.

### No artificial overall score for now

Do not introduce a Grow Score such as 91/100 unless its calculation is transparent, useful and defensible.

The existing climate stability and central monitoring verdict are better foundations than an invented composite score.

## 4. Status hero

The existing central monitoring logic should remain the source of truth. The frontend should not independently invent another interpretation.

Consumer-facing states:

### Healthy

**Alles sieht gut aus**

> Dein Grow liegt aktuell im Zielbereich.

### Watch

**Dein Grow braucht Aufmerksamkeit**

> Die Luftfeuchtigkeit liegt aktuell über deinem Zielbereich.

### Action

**Eingreifen empfohlen**

> Die Temperatur hat deine Sicherheitsgrenze überschritten.

### Unknown

**Noch keine sichere Aussage**

> Es fehlen noch aktuelle Messwerte.

Safety violations take precedence over softer monitoring states.

## 5. Metric cards

Default Home metrics:

- Temperature
- Humidity
- VPD

Each card contains:

- large value
- semantic state
- metric name
- optionally the primary zone in subtle text

Example:

```text
24,8 °C
Optimal
Temperatur
Canopy
```

Tap/click opens deeper detail.

Do not place every calculated value on Home. Values such as absolute humidity, dew point, temperature gradient and technical source details belong one or more levels deeper.

## 6. Metric detail

A metric detail screen should answer:

- What is the current value?
- Is it okay for this phase?
- What is the target?
- How has it changed?
- How stable has it been?
- Where was it measured?

Example:

```text
24,8 °C
Optimal

Deine Temperatur liegt aktuell im Zielbereich
für diese Grow-Phase.

Target: 23–27 °C
24h: 22,1–26,2 °C
Average: 24,3 °C
92 % der letzten 24h im Zielbereich

[24h chart]

Technische Details ▾
```

Expanded technical details may include:

- Zone: Canopy
- sensor name / ID
- last measurement
- interval
- raw readings

## 7. Zones UX

The location is primary; the sensor is the source.

Target overview:

```text
MESSORTE

Canopy
24,8 °C · 58 % · 1,27 kPa
● Optimal

Root Zone
22,4 °C · 46 %
● Optimal

Room
21,9 °C · 55 %
● Optimal
```

Zone detail shows:

- key metrics
- current state
- history
- trends
- technical source at the bottom

Do not make users reason about sensor IDs when their actual question is about a location in the grow.

## 8. Insights

Insights is the main interpretation area.

### Intro

```text
Heute

Dein Grow läuft insgesamt stabil.
2 Dinge sind interessant.
```

### Insight severity

Use user-centered levels:

- **Information** — useful context, no action
- **Beobachten** — monitor this pattern
- **Handlung empfohlen** — action is recommended
- **Kritisch** — urgent / safety relevant; use sparingly

Do not create alarm fatigue.

### Insight structure

Each important insight follows the same structure:

1. What happened?
2. How strong / frequent is it?
3. Why is it relevant?
4. What should I do?
5. Why does motherplant say this?

Example:

```text
Nächtliche Luftfeuchtigkeit steigt
BEOBACHTEN

Nach Licht-Aus steigt deine Luftfeuchtigkeit
seit vier Nächten stärker an.

Aktuell musst du nichts ändern.

[Bild/Chart/Evidence]

Basiert auf:
✓ Canopy-Luftfeuchtigkeit
✓ Canopy-Temperatur
✓ Lichtplan
✓ aktueller Phase
✓ 7 Nächten dieses Grows
```

## 9. Recommendations

Recommendations become prominent only when the user can actually benefit from taking action.

Example:

```text
HANDLUNG EMPFOHLEN

Die Luftfeuchtigkeit liegt nachts regelmäßig
über deinem Zielbereich.

Etwas mehr Luftaustausch nach Licht-Aus
könnte helfen.

Warum empfiehlt motherplant das? →
```

The backend may provide confidence, reasoning, risk and a proposed action. The consumer UI should translate these into clear language rather than dumping raw metadata.

## 10. Ask motherplant

The assistant is part of Insights, not the entire AI experience.

Prompt:

> Was möchtest du über deinen Grow wissen?

Suggested questions:

- Warum steigt meine Luftfeuchtigkeit nachts?
- Ist mein VPD für diese Phase gut?
- Wann habe ich zuletzt gegossen?
- Hat sich mein Klima diese Woche verbessert?
- Gab es letzte Nacht Probleme?

The strongest assistant entry is contextual:

> **Frag motherplant dazu**

from a metric, insight, image or recommendation.

## 11. Timeline

Timeline turns telemetry and manual actions into a coherent grow story.

Example:

```text
Heute · 3. September

09:42
💧 Gegossen
2,0 Liter

12:04
📷 Tagesfoto

14:18
✦ Klima besonders stabil
Temperaturschwankungen geringer als üblich.

22:00
☾ Licht aus
```

Do not show internal metadata such as `source=manual` or raw event type by default.

### Automatic + manual together

The grow story should contain both:

- automatic system events
- manual grow events
- images
- observations
- relevant insights

Automatic evidence events should remain trustworthy and not silently editable.

## 12. Quick Add

A global or Timeline `+` action should offer understandable grow events:

- 💧 Gegossen
- 🧪 Gedüngt
- ✂️ Training / Schnitt
- 🌱 Pflanzen-Update
- 🐛 Problem entdeckt
- 💡 Licht geändert
- 📷 Foto
- 📝 Notiz

### Watering example

Default interaction:

```text
Wie viel?

       2,0 L
     −       +

Mit Dünger?  Nein / Ja

Speichern
```

Advanced information is collapsible.

Principle:

> **Simple first, precision optional.**

## 13. Camera

Camera is a visual grow experience, not a file manager.

### Camera home

```text
CAMERA

HEUTE · TAG 43

[ large current plant image ]

Aufgenommen um 12:04
```

Then:

- Today
- 7 days
- 30 days
- whole grow

### Compare

Show today vs. a previous day, ideally eventually with a before/after slider.

### Visual insight

Safe phrasing:

> Keine auffälligen Veränderungen erkannt.

or:

> Mögliche Veränderung erkannt. Die Blattstellung unterscheidet sich sichtbar von den vergangenen drei Tagen.

Avoid certain diagnoses from ambiguous image evidence.

## 14. Timelapse

Default consumer options:

- last 7 days
- last 30 days
- whole grow

Advanced options may expose:

- image kind
- hour
- FPS
- frame selection

Future share action:

> **Timelapse teilen**

This is both a delight feature and a potential social acquisition loop.

## 15. More

`Mehr` contains the second level of the product, grouped intentionally.

Suggested structure:

### Dein Grow

- Grow settings
- zones
- all measurements
- reports / comparisons

### Hardware

- sensors
- cameras
- motherplant Node
- system/data-flow status
- firmware

### Safety & notifications

- safety limits
- notification channels
- users / account

### Automation

Only visible when relevant:

- guided automation
- advanced rules
- AI control mode
- learned device effects / digital twin

### System

- data retention
- exports
- AI provider settings for advanced installations
- developer/API options

## 16. Automation consumer UX

Do not lead with raw rule syntax.

Prefer intent:

```text
Klima stabil halten

motherplant kann Abluft und Umluft automatisch
innerhalb deiner Sicherheitsgrenzen anpassen.

Einrichten
```

Or:

```text
Nächtliche Luftfeuchtigkeit unter Kontrolle halten

Abluft erhöhen, wenn die Feuchtigkeit über deinen
Zielbereich steigt.

Maximale Lüfterleistung: 70 %
Ruhezeit: 23:00–07:00

Aktivieren
```

The raw rule engine remains available as Advanced.

## 17. Reports

Bundle analytical output under Reports rather than separate top-level modules.

Suggested sections:

- This week
- current grow
- previous grows
- comparisons
- experiments
- energy & costs

A report should summarize what mattered rather than simply export every available metric.

## 18. Onboarding

Onboarding should not begin with technical architecture.

### Step 1

**Willkommen bei motherplant**

> Lass uns deinen Grow einrichten.

### Step 2

**Was baust du an?**

Initially Cannabis; architecture remains plant-agnostic.

### Step 3

**Welche Sorte?**

Allow `Ich weiß es nicht`.

### Step 4

**Wie wächst sie?**

- Autoflower
- Photoperiod
- I don't know

Use existing backend phase templates where possible. Do not duplicate biological target truth in the frontend.

### Step 5

**Wo wächst sie?**

- Grow tent
- grow room
- outdoor where supported

### Step 6

**Wie groß ist dein Zelt?**

Offer common presets and custom dimensions.

### Step 7

**Was möchtest du mit motherplant machen?**

Recommended:

> **Meinen Grow überwachen**  
> Sensoren, Verlauf, Warnungen, Kamera und Insights.

Optional:

> **Auch Geräte automatisch steuern**  
> Zusätzlich Licht, Lüfter und andere Geräte regeln.

This is clearer than exposing an internal “operating mode” concept.

### Step 8

**Hardware verbinden**

Primary:

> motherplant Node verbinden

Secondary:

> **Erst ohne Hardware starten**

The app should be usable as a grow journal before hardware purchase.

### Step 9

**Dein Grow ist eingerichtet.**

Go directly to Grow Home.

## 19. Empty states

Avoid dead technical messages.

### No readings

Instead of:

> No data available.

Use:

> **motherplant wartet auf die ersten Messwerte.**  
> Sobald dein Sensor Daten sendet, siehst du hier Temperatur, Luftfeuchtigkeit und erste Trends.

### Learning state

```text
motherplant lernt deinen Grow kennen

Jetzt verfügbar
✓ aktuelle Messwerte
✓ Zielbereiche
✓ Warnungen

Mit mehr Verlauf
○ Tages-Insights
○ Mustererkennung
○ Wochenvergleich
```

### Empty Timeline

> **Dein Grow-Verlauf beginnt hier.**  
> Bewässerungen, Fotos, Beobachtungen und wichtige Änderungen erscheinen automatisch oder können ergänzt werden.

## 20. Loading, empty and error are different states

Never render these as the same thing:

- data is loading
- no data exists yet
- data request failed
- sensor is stale/offline

The existing product already values this distinction. Keep it.

## 21. Notifications

Use a quiet hierarchy:

- **Wichtig** — push / active notification
- **Beobachten** — mostly in app
- **Insight** — daily or digest-style information

Avoid notifying on every minor threshold fluctuation.

### Daily briefing

Potential retention feature:

> Guten Morgen. Dein Grow hatte eine ruhige Nacht. Temperatur stabil, VPD im Zielbereich, Luftfeuchtigkeit leicht erhöht. Alle Sensoren online.

Then one interesting observation.

## 22. Weekly Grow Report

Possible contents:

- climate stability
- average temperature
- average VPD
- watering count
- critical events
- meaningful changes
- short AI summary

Future:

> Report teilen

## 23. Progressive disclosure

The whole product effectively has two layers:

### Simple

For most users.

Example:

> 24,8 °C — Optimal

### Advanced

For technical users.

Expand to:

- min/max/average
- time in target range
- zone
- sensor source
- update age
- raw readings
- device IDs
- protocol/driver details

Do not create a completely separate application for power users. Reveal depth progressively.

## 24. Mobile-first principle

The common usage context is standing near the tent with a phone.

Mobile must not be a squeezed desktop dashboard.

Priorities on mobile:

- status hero
- three key metrics
- one insight
- recent event(s)
- thumb-friendly quick add
- bottom navigation

Desktop can provide more simultaneous analytical context, but should preserve the same information hierarchy.

## 25. Visual design direction

Keep the restrained current motherplant/Slash design foundations where possible.

### Desired

- dark charcoal / neutral canvas
- restrained green brand accent
- large meaningful numbers
- whitespace
- few borders
- rounded surfaces without becoming bubbly
- no unnecessary shadows
- plant photos add natural color

### Typography

Serif for:

- grow name
- large headings
- editorial insight moments
- large primary values where appropriate

Sans for:

- navigation
- buttons
- body copy
- forms
- tables
- technical details

### Status color

Brand green is not automatically equivalent to “good”. Keep semantic status colors distinct:

- muted green = healthy
- amber = watch
- red = critical
- gray = unknown/offline

## 26. Language and copy

Tone should be:

- calm
- useful
- direct
- human
- minimally promotional

Translate backend state into user meaning.

Examples:

**Technical:** `Temperature threshold exceeded.`  
**Product:** `Die Temperatur liegt über deinem Zielbereich.`

**Technical:** `Sensor data unavailable.`  
**Product:** `Wir haben seit 10 Minuten nichts von deinem Canopy-Sensor gehört.`

**Technical:** `Device health degraded.`  
**Product:** `Der Sensor meldet sich unregelmäßig.`

## 27. AI presentation rule

Do not label every intelligent feature with “AI”.

Prefer:

- Heute interessant
- Veränderung erkannt
- motherplant empfiehlt
- Visuelle Veränderung
- Frag motherplant

AI should feel like part of the product, not a decorative badge.

## 28. AI confidence language

Do not expose raw confidence numbers by default unless they genuinely help.

Prefer human interpretation:

- `Dieses Muster ist inzwischen klar erkennbar.`
- `Dafür haben wir noch wenig Daten.`
- `Das ist eine mögliche visuelle Veränderung, keine sichere Diagnose.`

## 29. Feedback loop

Future insights should support feedback such as:

- Helpful
- Not helpful
- This is wrong

This is valuable product-quality and future model-training data.

## 30. Mapping of existing routes to target UX

Existing URLs may remain during migration.

| Existing area | Target product area |
|---|---|
| `/` | Grow |
| `/ueberwachung` | Grow → All measurements |
| `/charts` | Grow → History / metric detail |
| `/timeline` | Timeline |
| `/bilder` | Camera / legacy detail |
| `/ki` | Insights → Ask motherplant / advanced AI |
| `/analyse` | Insights + System diagnostics |
| `/alerts` | surfaced in Grow / Insights; history deeper |
| `/vergleich` | Reports → Comparisons |
| `/setup` | More / setup detail |
| `/ai-modus` | Automation |
| `/automations` | Automation → Advanced rules |
| `/kosten` | Reports → Energy & costs |
| `/digital-twin` | Automation / advanced learned effects |
| `/devices` | More → Hardware / control |
| `/firmware` | More → System |

This migration can be incremental. Do not force a risky big-bang backend rewrite just to match navigation labels.

## 31. What does not belong on Grow Home

Do not put these on the primary Home screen by default:

- automation level
- absolute humidity
- dew point
- temperature gradient
- raw device output
- energy today
- experiment controls
- system version
- sensor ID
- driver type
- audit log
- firmware
- raw rule definitions

These can remain fully accessible deeper in the product.

## 32. V1 definition

The consumer-facing V1 promise is:

> **motherplant monitors my grow, explains what is happening in understandable language, documents it automatically and tells me when something deserves attention.**

V1 should center on:

- Grow Home
- monitoring / climate
- Timeline
- Camera
- Insights
- alerts
- journal events
- understandable setup

Full automation is not required to be the main V1 selling point even if technical automation already exists.

## 33. UX implementation priorities

### P0

- five-area navigation
- Grow Home
- key metric status cards
- prioritized Home insight
- Timeline Quick Add
- simplified Timeline
- Insights hub
- Camera product experience
- More hub
- onboarding

### P1

- empty/error states
- polished mobile navigation
- metric detail screens
- reports consolidation
- hardware simplification
- zones UX

### P2

- consumer automation UX
- shareable timelapse/report
- AI feedback
- explicit advanced mode refinements

## 34. UX acceptance test

A first-time mainstream user should be able to answer these without documentation:

- Is everything okay right now?
- Which value matters?
- Where was that value measured?
- What changed today?
- When did I water?
- Why is motherplant warning me?
- What should I do next?
- How do I add a grow event?
- How do I see my plant from a week ago?
- Where do I configure hardware if I need it?

If the user instead has to understand sensors, MQTT, rules and subsystem names before answering these questions, the UX has regressed.
