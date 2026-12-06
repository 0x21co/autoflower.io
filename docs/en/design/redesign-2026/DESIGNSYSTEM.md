# Redesign 2026 — design system "Nachtwald"

As of: 2026-09-29. Source of the values: `mockup/mp.css`. Visual overview:
`mockup/Designsystem.dc.html`.

## Colors

The default is **Nachtwald** (dark, `.mp.dark`), the alternative is **Kalk** (light, `.mp`).

| Token | Role | Nachtwald | Kalk |
|---|---|---|---|
| `--bg` | Ground | `#0F1A16` | `#F3F0E8` |
| `--surface` | Card | `#15231D` | `#FBFAF6` |
| `--raised` | Overlay, selection | `#1B2C25` | `#FFFFFF` |
| `--sunken` | Recess, night in the chart | `#0B1310` | `#E9E5DA` |
| `--line` / `--line2` | Lines | `#2A3C34` / `#3B5247` | `#DDD8CA` / `#C9C3B2` |
| `--ink` / `--ink2` / `--ink3` | Text 1–3 | `#EAF1EC` / `#B3C3B9` / `#93A79C` | `#14251E` / `#465850` / `#61706A` |
| `--brand` / `--on-brand` | Accent, primary action | `#7FD1A0` / `#0B1F16` | `#1F5C46` / `#FFFFFF` |
| `--brand-soft` | Selection surface | `#1F3B2E` | `#DCEBDD` |
| `--leaf` / `--focus` | Target band, focus | `#8FD46B` | `#6FB350` / `#2E7D4F` |
| `--ok`, `--warn`, `--bad` (+`-soft`) | Status | `#7FD1A0`, `#F0A45C`, `#F28B82` | `#25704A`, `#9A4708`, `#B3261E` |

Contrast: all texts ≥ 4.5 : 1 (calculated, approximate — values in `Designsystem.dc.html`).

## Typography

| Style | Font | Size / weight |
|---|---|---|
| Measurement | Fraunces, tabular figures | 58 / 500 (tile 30) |
| H1 | Fraunces | 30 / 500 (smartphone 27) |
| H2 | Fraunces | 20 / 500 |
| H3 | Instrument Sans | 14 / 650 |
| Text | Instrument Sans | 14 / 400, line height 1.4 |
| Small | Instrument Sans | 12.5 |
| Overline `.eyebrow` | Instrument Sans | 11 / 650, capitals |

## Grid, radii, shadows

Spacings `--s1…--s6` = 4, 8, 12, 16, 24, 32 px. Radii 8 / 12 / 18 / 24 px
(`--r-s … --r-xl`). Shadows `--shadow` (card), `--shadow-lg` (overlay).
Minimum height of controls 40 px, fields and touch 44 px, smartphone chips 40 px.

## Components (classes in `mp.css`)

| Component | Classes |
|---|---|
| Buttons | `.btn`, `.btn.primary`, `.ghost`, `.danger`, `.sm`, `.icon`, `[disabled]`, spinner `.spin` |
| Selection | `.seg` (segments), `.chip` / `.chip.on`, `.switch` / `.switch.on` |
| Fields | `.field`, `.input`, `.input.err`, `.hint`, `.errtxt`, `.searchfield` |
| Cards | `.card`, `.card.pad`, `.tile` / `.tile.warn` with target band `.band`, `.fact` |
| Lists | `.row` / `.row.on`, `.avatar` (`.warn`, `.bad`, `.gray`), timeline `.tl` / `.tl-item` / `.tl-item.auto`, table `.dt-row` |
| Status | `.pill` (`.ok`/`.warn`/`.bad`), `.dot`, `.banner`, `.errbar`, `.toast`, `.skel`, `.empty` |
| Navigation | `.rail` / `.rail-item`, `.top`, `.crumb`, `.searchbtn`, `.tabbar` / `.tab`, `.fab`, `.popover` |
| Overlays | `.scrim`, `.palette` (`.full` on smartphone), `.drawer`, `.sheet` |
| Layout | `.page`, `.pagehead`, `.g12` + `.span-*`, `.g-tiles`, `.md`, `.g-verlauf`, `.g-mehr`; variants `.lay-tablet`, `.lay-phone` |

## Icons

Inline SVG, 24 grid, 1.7 px line, round caps; paths in `IC` (script part of
`Main.dc.html`). Class `.ic` (20 px), `.ic.s` (16), `.ic.l` (24).

## Motion

Transitions 120–220 ms, only for spatial relationships (drawer, sheet, palette,
page entry, highlighting of new entries). `prefers-reduced-motion` turns them all off.
