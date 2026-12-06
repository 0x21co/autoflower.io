# Information architecture: grow, climate, devices and history

As of: 2026-09-28. The draft was adopted into the interface with WP-519. The following current/target table preserves the initial state before the implementation for comparison.

## Guiding decision and navigation

The **grow** is the domain context for climate, phases, targets and events. The **devices** are an installation view of their own, because their connection state and safe operation must be reachable even with a faulty grow. The main navigation should show `Dashboard`, `Grow`, `Devices`, `History` and `More`. `Grow` opens the most recently chosen active grow with the areas `Overview`, `Climate`, `Phases & targets` and `Events`; with several grows the selection is visible in the header and in the URL. The general climate overview gets no second global navigation point. An entry `All measurements` under `More` may continue to lead directly to `Grow → Climate`.

The grow header always shows name, status, current phase, phase day and selection. Deep links carry `growId` and, where needed, `quantity`, `sensorId`, `zoneId`, time range and way back. A grow change clears the detail selection or explicitly shows that the chosen sensor belongs to the other grow. Browser back restores the previous task.

| Object | Meaning | Ownership and editing |
|---|---|---|
| Grow | A concrete run | Master data, measurement locations, phase sequence and operating preferences. |
| Grow phase | Copy of a template phase in the run | Current phase, day and night targets, light schedule and target value curve; changes apply to this grow. |
| Target range | Band `min/target/max` per measurand and phase | Belongs to the phase; the time of day may have its own variant. |
| Humidity guidance (Feuchteführung) | The way the grow is to control humidity | Grow-wide control choice and tuning with a visible preview of the currently effective humidity band; the humidity target values themselves stay phase-related. |
| Phase template | Versioned reusable phase sequence | When applied, phases are copied. A later template change does not change running grows. |
| Measurement location | Place of a measurement within a grow | Optional reference of sensors and devices; no second level of grows or rooms. |
| Device group | Role such as light, circulation or exhaust | Overview for status and navigation; no configuration unit of its own. |

## Target pages

### Dashboard

The upper installation status shows the chosen grow and its most critical deviations. The device summary shows `on`, `off`, `unreachable` and leads to the device overview. Conspicuous devices name the affected device and open exactly that device. Every measurement card is a link to `Grow → Climate` with the measurand preselected and, as far as known, sensor and measurement location. For a signal that cannot be assigned, the missing context is visible at the card. The action `Log event` opens the grow event form with the grow preselected.

### Grow → Climate

The header contains grow, phase, day/night and update time. Below it come conspicuous values first, then all other measurands. A value chosen from the dashboard is focused. Its detail card shows value, unit, target band and its origin, measurement time, trend, sensor name and measurement location. Below follows the time series of the same sensor with a selectable time range; with several sensors of the same measurand they stay distinguishable. A switch to `Phases & targets` keeps grow, phase and measurand as context. Missing or old data is explicitly displayed as such. An installation overview may offer a summary across grows, but must not issue a context-free single value as "the climate".

### Grow → Phases & targets

The page begins with a compact current phase: name, day, planned period, light time and the targets effective now. Then follow three clearly named areas: `Current phase` (view/change), `Target ranges & light` (choose a phase and edit the corresponding targets, night values, ramps and light schedule) and `Humidity guidance` (control type, derived humidity band, tuning and consequences for temperature/VPD). `Choose template` is an action of its own with a preview of all phases and a clear notice when existing grow phases are replaced. A selection starts no phase and creates no automation rules. Operating mode, safety and device management do not belong to this grow task.

### Phase templates

`Grow → Phases & targets → Templates` shows a catalog with a filter by medium and cultivar type. A chosen template opens a standalone detail view. Its header shows name, version, origin, medium, cultivar type, number of phases, approximate total duration and whether it is shipped with the product. Shipped templates are readable and copyable via `Edit as own template`; changes create a new version instead of overwriting an existing one.

The editor has a side or top phase list. Within a phase there are the sections `Basics` (key, name, order, duration, note), `Target values` (cards per measurand, day/night, `min/target/max`), `Curve` (ramps including the curve and support points) and `Light` (on/off times, ramp). At template level there are `Priorities` of the competing measurands and optionally `Safety limits`; the latter may only tighten existing limits. Rare raw data or source references lie in a detail area. Cards show defaults, own deviations and the effective value separately. A permanently reachable action bar shows `Unsaved changes`, `Discard` and `Save new version`; errors link directly to the phase and field. Before applying to a grow, a preview of the phases to be replaced appears.

Completeness here means: metadata (`key`, `name`, `description`, `medium`, `cultivar_type`, `source`), every phase (`key`, `name`, `ordinal`, `planned_days`, `notes`, `targets`, `light_schedule`, `ramps`), `priority` and `safety` can be represented. The current model stores `notes` in the template file but does not copy them as a field of `GrowPhase`; in the editor this must be recognizable as a template note. Validations check unique keys and order, valid light times, `min ≤ target ≤ max`, ramps within the target band and the restriction of the safety limits. The API can already create a new versioned template; a complete editor with a copy and save flow is currently missing.

### Measurement locations

Today's `Zone` denotes a place of measurement within a grow: canopy, root zone, room, intake/exhaust or tank. Sensors and devices can refer to it; measurements and derived metrics keep the location. VPD is calculated from values of one location, and the temperature difference between locations can be evaluated. It is neither a device group nor another grow. Without explicit locations, measurements remain possible; derived values run under an empty location, and a sensor cannot be distinguished by its location from a second sensor of the same kind. The seed creates a canopy zone for new grows; the interface also lets it be removed.

Decision: **integrate as "Measurement locations" into the grow climate setup**. In the daily climate overview they are context and filter, not a main navigation point. `Add measurement location` appears when a further sensor site is set up; key/MQTT reference and deletion lie in `Advanced settings`. The previous term "measurement zone" is unnecessarily abstract for a sensor position. On deletion it must be visible which sensors/devices lose their location reference. A merge with rooms or device groups would be wrong in substance, because an installation can have several measurement locations per room and several devices per role.

### Devices

The group overview shows per role the number of devices, `on/off/unknown`, current faults and the most important active device. A group with several devices gets a real overview view with each device as a status row; with only one device it can lead directly to the device detail view. The group is no entity of its own and has no rules of its own. The device detail view shows at the top name, role, `registered/connected`, last confirmation, actual output and communication error. Safe actions `On`, `Off` or an output slider lie directly below; with an unknown state they are disabled and the reason is visible. Measurement/operating values, history and faults follow. Name, technical ID, driver, limit values and assignments lie under `Configuration`. A direct link from the dashboard opens the same detail view and keeps the way back.

### Grow → Events / main item History

The main item is called **History**; below it stands `Events and changes of your grow`, so that it is clear this is a shared log. Climate curves stay in the climate area and can show marked events instead of mixing every single measurement point into the event list. The list distinguishes `By you` and `Automatic` with text and symbol, not by color alone. The form `Log event` offers common kinds such as `Watered` as a quick choice, then date/time, optionally title, note, photo and, if needed, measurement location/device. The grow is visible and preselected. Manual entries can later be corrected including kind and time; automatic events remain unchangeable system records. The same input is reachable from dashboard and grow without a second implementation of the form.

## Validation of the seven user journeys

The click counts count deliberate navigation and action clicks from the named starting point; entries in form fields are described separately. The current path refers to the code on 2026-09-28. This check is a scenario walkthrough of the draft, not yet a browser usability test.

| # | Starting point and intent | Current path and break | Target path: clicks/decisions, destination and context | Shortcut and dead end |
|---|---|---|---|---|
| 1 | Dashboard; understand a device state and open the affected device | `All devices` → `/devices` → role → open card (3); a concrete dashboard device already uses `/devices?geraet=…` (1). The groups show numbers, but the actual operation is in a collapsible card. | Summary → `Devices` (1), role → group overview (2), device → detail (3); conspicuous device state → detail (1). The group shows faults and each device, the detail shows connection and action first. | A direct link saves two clicks. No dead end: group, detail and dashboard are reachable via the way back. |
| 2 | Dashboard; check a conspicuous sensor value and its history | Measurement card → `/ueberwachung` (1), there grow selection from local state, expand measurement detail and look for the climate history further down; sensor and measurement location are not preselected by the link. | Card → `Grow → Climate` with focused measurand/sensor/location (1). Header, target band, measurement time, sensor and curve stand together; the time range is an additional decision. | Direct value link. If the sensor assignment is missing, the target card shows this and offers `Check sensor` instead of silently showing another sensor's history. |
| 3 | `Manage grow`; edit humidity, targets and phase | `/setup?bereich=grow` (1) shows a long sequence of cards, among them phase, targets, leading measurand and template; further control details are in between. | `Grow` → `Phases & targets` (2), there `Current phase`, `Target ranges & light` or `Humidity guidance` (one clear content choice). The chosen grow and phase stay in the header. | A dashboard phase/target deviation can lead directly into the matching section (1). No empty settings page without grow context. |
| 4 | Edit a chosen phase template completely | Today: template card in the grow tab → selection shows only description/phase list → `Apply template`; no editor action in the interface. | `Grow → Phases & targets → Templates` (3), choose template (4), for a system template `Edit as own template` (5), choose phase/section and `Save new version`. Header and phase list hold the context together. | Catalog directly from the template card. If an editable field or a validation is missing, the path is not finished yet. |
| 5 | Set up a sensor at another location | `Settings → Grow → Measurement zones` and sensor creation under Hardware; the location decision is spatially separate. | `Grow → Climate → Measurement locations & sensors` (2–3), `Add measurement location`, assign sensor; then check the value in the climate overview with its location. | From a sensor warning directly there. Without additional locations the single-sensor case stays usable. |
| 6 | Via a device group to a device, check and switch | `/devices` → role → open device/card (3); operation, role, technical data, history and configuration are in the same collapsible card. | `Devices` → role (2) → device (3), status and safe action without a further expand step. History/configuration one more click each. | Dashboard device → detail (1). An unknown connection prevents a blind switching action and explains the reason. |
| 7 | Open History and log `Watered` | `History` → `Add entry` → kind `Watered` → save (4); the grow selection relies on the most recently saved selection. Manual entries are editable later. | `History` (1) → `Watered` (2) → check the visible grow/date → `Save` (3), or dashboard/grow → `Log event` → `Watered` → save. The destination is the grow event list with the new entry marked. | A preselected grow saves the choice, but is always displayed. With several active grows a wrong assignment must be correctable before saving. |

## Implementation prerequisites

1. Define a URL-capable grow context and focused links for measurand, sensor, location and device; local selection alone is not enough for direct links.
2. Check the climate API/presentation: today's measurement card knows `sensor_id`, the graph loads a measurand series. For several sensors of the same kind the series must be explicitly filtered by sensor/location or delivered as a clearly labeled multi-curve.
3. Build the template editor and the UI flow for saving a new version on the existing create API; system templates stay immutable. Before replacing running phases an explicit preview and confirmation are needed.
4. Switch the event form to a shared, context-capable building block. An optional measurement location/device reference needs API and data model checks; the current quick entry passes only `grow_id`, kind, title and note.
5. Structure the device view into group overview, primary device status/operation and secondary configuration, without bypassing the existing safety and availability checks.

Acceptance for the interface: play through all seven journeys in the browser with one grow and with several grows, including two sensors of the same measurand, an unreachable device and a shipped template. In doing so check click count, context in the page header, focus after navigation, way back, mobile view and keyboard operation.

## Implementation status (WP-519)

Grow is a main item with URL-capable selection and task tabs. Dashboard measurements open a focused climate detail; its curve loads separately by sensor or measurement location. Templates have an editor with phases, target bands, ramps, light schedule, priority and safety limits as well as versioned saving. Measurement locations are part of the grow setup. Devices show groups, state and available direct actions. In History, `Watered` opens a preselected form with optional measurement location and device. The local browser walkthrough checked the main journeys and a shipped template with test data; the local installation had no measurement sensors. The combination of several grows, two identical sensors, separate measurement locations as well as mobile and keyboard operation remains open as an acceptance of its own with suitable data.
