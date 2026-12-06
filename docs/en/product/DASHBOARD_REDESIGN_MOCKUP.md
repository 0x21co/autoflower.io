# Dashboard redesign — mock-up and interaction concept

**As of:** 2026-09-17

**Status:** Implemented (WP-422) — the real start page `frontend/app/page.tsx`
follows this layout with real data. Details, boundaries and deliberate
simplifications: WP-422.

**Interactive mock-up:** [`docs/mockups/dashboard-neues-layout.html`](../../mockups/dashboard-neues-layout.html)

## 1. Goal

Within a few seconds the start page answers:

1. Is the grow running stably overall?
2. Is anything currently calling for action?
3. Are automation, devices and sensors working?
4. Which three climate values matter right now?
5. What happened last and what happens next?

The previous long event list and repeated status wording are replaced on the start
page by condensed states. Technical reasons remain reachable through the respective
details.

## 2. Information hierarchy

The page is prioritized from top to bottom:

1. Grow, phase and day
2. Overall verdict with the number of open notices
3. Temperature, humidity and VPD
4. State of the overall system
5. Automatically prioritized measurement chart
6. Active devices
7. Two last and two upcoming events

There is no artificial overall score. "Everything is running stably" is derived from
the monitoring, safety and freshness states that already exist.

## 3. Automatically prioritized measurement

The large chart area has no arbitrary default value on load. It decides in this order:

1. Safety violation or critical alarm
2. Measurement with a recommended action
3. Measurement with an observation notice
4. Strongest relevant change within the target range
5. If everything is stable: compact shared climate overview without a preferred value

The mock-up contains an observation notice about rising humidity. Therefore, without
any user interaction, **humidity** is shown. The label "Automatically chosen"
explains this prioritization.

If the user clicks another core value, that value is deliberately held. The button
"Back to automatic" restores the automatic selection. On the next normal page load the
page starts in automatic mode again; a stale, accidental selection does not override a
new need for action.

## 4. Click behavior

| Element | Behavior after the click | Way back / state |
|---|---|---|
| Temperature, humidity or VPD | Shows this value in the large chart and keeps the time range and target range. | "Back to automatic" re-enables the prioritization. |
| "Automatically chosen" / "Back to automatic" | Selects the currently most important measurement; for a fully stable grow, the shared climate overview. | Stays active until a measurement is deliberately chosen. |
| 6 h / 24 h | Changes only the time range of the visible chart. | The choice is kept when the measurement is switched. |
| "1 notice" | Opens the list of relevant notices, the humidity notice first. | Back returns to the unchanged dashboard position. |
| "Manage grow" | Opens the grow configuration for phase, target values, schedule and master data. | Back returns to the same start page. |
| Overall system "Details" | Opens a status overview for automation, devices, sensors and safety limits. | The sub-area chosen there can be opened further. |
| Climate automation | Opens the status and the understandable control tasks of the climate automation. | No direct rule change on the dashboard. |
| Devices | Opens the device overview with reachability and operation. | Direct control stays in the device view. |
| Sensors | Opens sensors and measurement locations, including freshness and data quality. | Stale sensors stay marked as a problem. |
| Safety | Opens the safety limits and the last safety status. | Changes use the existing confirmation and validation. |
| single device tile | Opens the device in question with current output, cause and last change. | The tile itself switches no device. |
| "All" under devices now | Opens the complete device overview. | The way back returns to the previous scroll position. |
| "History" | Opens the full history around the last time shown. | Filter and time range are taken over from the dashboard. |
| last event | Opens the concrete audit/history entry with an understandable reason. | Raw technical data is one level deeper. |
| next event | Opens the causing light schedule or the control task in question. | Changes happen only in the target view. |
| Navigation | Switches to the known main area. | Desktop sidebar and mobile bottom navigation are functionally equivalent. |

## 5. What is deliberately not clickable

- "Everything is running stably" is a statement of state, not a large hidden button.
- Green dots and status words trigger no action.
- The dashboard switches no device directly.
- A current measurement opens only its analysis; changes to target values belong in
  "Manage grow" or the climate automation.

This keeps actions predictable and prevents accidental device changes through
large clickable status cards.

## 6. States outside the example shown

### Everything stable

- The overall verdict stays green.
- No notice counter appears.
- The large climate area shows all three values equally in a compact overview; only a
  click opens a single chart.

### Observation needed

- The overall verdict stays fundamentally positive but names one notice.
- The affected measurement is automatically prioritized in the chart.

### Action recommended

- The overall verdict changes to "Intervention recommended".
- The necessary action comes before climate and device details.
- The relevant chart opens directly.

### Critical or uncertain state

- Safety violations take precedence over all softer states.
- With missing or stale data the verdict is "No reliable statement yet" instead of
  "stable".
- Affected sensors and dependent values are visibly marked as incomplete.

## 7. Desktop and mobile

On desktop the sidebar stays. Below 880 pixels it is replaced by the bottom
navigation. Status, values and actions stay in the same order; columns are merely
stacked. On small displays the three climate values become compact rows. The
automatically prioritized chart stays visible after the overall state and the overall
system. No core information requires hover.

## 8. Boundaries

The mock-up defines layout, prioritization and navigation. It does not yet decide on
new API fields. Before an implementation it must be checked which existing dashboard,
monitoring, device and audit contracts already deliver the required states and where a
supplementary data contract is needed.
