# Layout variants (mock-ups, as of 2026-11-07)

Alternatives to the "Today" view, because the "Nachtwald" draft consists almost only of
green. Static HTML files with sample data, without dependencies, to be opened directly in
the browser (they stay in the German folder
[`docs/design/redesign-2026/varianten/`](../../../../design/redesign-2026/varianten/) and are not translated).
Not yet taken over into `mockup/` or `frontend/`.

The user's requirements (2026-11-07): dark, clean, only two colors, contemporary
(Linear/Vercel style), not colorful or playful, not "retro". The first two attempts
(colorful measurements, paper look) were discarded and exist only in the Git history.

| File | Idea |
|---|---|
| `C-graphit.html` | Neutral graphite dark, emerald as the only accent color, amber only as warning status. Top navigation, large history chart with target band and switch, compact status cards. Clickable: Today, Grow, Devices (switchable), History (filterable). |
| `D-nachtwald-kupfer.html` | Stays with dark green, plus copper as a second color (light, deviation, action). Sidebar with text, sentence headline, phase ring, climate rows with target band display. Clickable: Today, Grow, Devices (switchable), History (filterable). |
| `F-graphit-ring-licht.html` | Wish of 2026-11-07: base, colors and overall layout of C, plus from D only the tile with the progress ring (58 of 101 days) and the light tile with sun arc, in emerald instead of copper. |

Artifacts (private): C https://claude.ai/artifact/Gqc9Rjyv8kDD3no7r7Tib7 · D https://claude.ai/artifact/VfSJ2ut7rS88sMV5KrPQKg


**Decision 2026-11-07:** Variant F is implemented (WP-565, [`docs/en/adr/0039-farbschema-graphit-umschaltbar.md`](../../../adr/0039-farbschema-graphit-umschaltbar.md)); the old scheme stays selectable as "Nachtwald".
