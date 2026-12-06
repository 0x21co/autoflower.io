# ADR-0039 — Color scheme "Graphit" as default, "Nachtwald" switchable

Status: adopted (2026-11-07, user order after reviewing variants A–F in
`docs/design/redesign-2026/varianten/`)

## Decision
- **Variant F** (Graphit with progress ring and light arc) is the direction of the interface.
  It replaces the pure green of "Nachtwald" (ADR-0035, WP-527) as the **default**.
- The previous scheme remains available as the choice **"Nachtwald"**. Both share the same
  variable names from `frontend/app/globals.css`; "Graphit" overrides only the values
  (`frontend/app/graphit.css`, `html[data-theme="graphit"]`). Without `data-theme`, Nachtwald applies.
- **Exactly one accent color** in Graphit (emerald). Amber only for warning, red only for fault.
- The choice lives in the browser (`localStorage`, key `af-farbschema`), not in the installation: it is
  a taste of the device, no operating state. A script in the `<head>` sets `data-theme` before the
  first paint (`lib/theme.ts: FARBSCHEMA_STARTSKRIPT`) so that nothing flashes.
- Frame: from 861 px a **top bar** instead of the sidebar (for both schemes, it is layout,
  not color). Below it the tab bar remains at the bottom edge.
- "Today" keeps the large grow timeline at the top. The progress ring and light tile with sun arc (variant F)
  were built and withdrawn on the same day at request; the drafts are in the mock-up.

## Not decided / deliberately open
- The daily chart with target band (variant C) was built and removed at request; the draft is in the mock-up.
- Navigation position (top/left) as a setting: not built. A separate sidebar version
  would make every view checkable twice; only with real need.
- On smartphones the color-scheme switch sits under "More", next to the language choice (the
  header bar is hidden there).
