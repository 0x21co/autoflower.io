# Redesign 2026 — concept

As of: 2026-09-29 · belongs to `README.md` in this folder. Builds on
`docs/design/INFORMATIONSARCHITEKTUR_BENUTZERWEGE.md` (WP-518) and does not replace it.

## 1. Inventory of today's interface

Basis: `frontend/components/Chrome.tsx`, `frontend/app/mehr/page.tsx`,
`frontend/app/globals.css`, WP-518/519.

**User groups:** An operator (hobby to semi-professional) who looks in briefly every day
and enters data; the same operator rarely as installer (hardware, rules, safety, backup).

**Most frequent tasks:** Check the state, understand a conspicuous value, enter
watering/feeding, check/switch a device, browse the history, look at the camera image.

**Problems**
- "More" is a flat link list with ~15 targets in five groups.
- Devices sit in collapsible cards; operation, technical data and configuration lie in
  the same card.
- Grow settings are a long sequence of cards (`/setup?bereich=grow`).
- Direct links carry grow and measurement only partially.
- Automatic actions are hardly explained in the interface, although the backend stores
  reasons.
- Uniformly dark, flat appearance, little hierarchy between surfaces.

**Must be preserved:** all six main items including camera (WP-524), safety limits
and blocked actions in an unknown state, the distinction "By you"/"Automatic",
all targets from "More", light/dark, language choice.

## 2. Design direction

"Nachtwald" (night forest): deep, green-tinted night ground, light forest green as the
only accent color, warning orange, fault red. Titles and measurements in Fraunces (serif,
tabular figures), operation in Instrument Sans. Status always with text and shape, never
color alone. Details: `DESIGNSYSTEM.md`.

## 3. Information architecture

| Area | Question | Content | before |
|---|---|---|---|
| Today | What matters now? | Grow status with phase band, "Needs attention", 6 climate tiles, device counter, Recently happened | Overview |
| Grow | How is this run doing? | Tabs Climate (list + detail with explanation and history) and Phases & targets | Grow, All measurements, Target ranges |
| Camera | What does it look like? | Live image, time-lapse slider, daily images, capture | Camera, Images |
| Devices | What runs, what doesn't? | Filter (search/role/state), list by role, detail with switch, Status/History/Configuration | Devices, Setup › Hardware |
| History | What happened? | Timeline/table, search, source, kind filter, pages of 25, 7-day summary | History |
| More | Rare, but findable | 6 groups (Grows, Analysis, Installation, Safety, Automation, System), search, jump marks | More |

**Always there:** command palette (Ctrl+K), grow selection in the header, breadcrumbs,
"Log event" (drawer, bottom sheet on smartphone), feedback with undo.

**Smartphone:** Tab bar Today, Grow, History, Devices, More; quick button "Log" on Today
and History; list → detail as a page of its own with a back arrow; camera under
More › Grows.

## 4. Most important UX decisions

1. **Master-detail instead of collapsible cards** (climate, devices): the selection stays
   visible, no searching for the open card, detail operable without another click.
2. **"Needs attention" with action:** every deviation says what the installation is
   already doing and offers the next step.
3. **The automation explains itself:** rule name, measurement and time in the climate and
   device detail (principle "Explainable").
4. **Safety visible:** an unknown state or missing connection locks switches with a
   reason; never a blind command. Manual switching visibly pauses the automation.
5. **Filters are visible and resettable**, with counters per kind.
6. **Logging with prefill:** last amount, current grow, now; errors directly at the field.
7. **Command palette** makes rare things quickly reachable without lengthening the
   navigation.

## 5. Core flows (clickable in the prototype)

| Flow | Path | Clicks (before) |
|---|---|---|
| Log watering | Today → Watered → Save → "View in history" | 2 (4) |
| Understand a conspicuous value | Tile → climate detail with explanation → open dehumidifier | 1–2 (3 + expand) |
| Check and switch a device | Devices → device → switch → confirmation/undo | 3 (3 + expand) |
| Find a rare setting | Ctrl+K → "backup" → Enter | 1 shortcut |
| Narrow down the history | History → By you → Watering → reset filter | 2 (not possible) |

## 6. Open questions and assumptions for the implementation

1. Camera on the smartphone under "More" (five tabs) — does that fit, or should History
   move there?
2. Devices apply installation-wide, not per grow (as in WP-518).
3. "Manual switching pauses the automation for 30 min" is **invented**; the real rule
   must come from the safety/automation logic.
4. The optimistic feedback "confirmed by the device" presupposes that the API delivers the
   confirmation (actuation path WP-507).
5. Events with pH/EC as fields of their own need a data model check (today: title/note).
6. The fonts Fraunces/Instrument Sans must be shipped locally (local first, no
   Google Fonts fetch in operation).
7. Multilingual support: all texts in the draft are fixed German; implementation via
   `<T>`/`t()`.
8. Relation to CLAUDE.md 3b: the redesign does not silently replace the existing
   components (`Form.tsx`, `device-overview-*`) — the implementation needs an ADR that
   defines the new component base.
9. All sample data (varieties, values, ~200 history entries, Tent South) are invented.
