# Redesign 2026 — Designsystem „Nachtwald“

Stand: 2026-09-29. Quelle der Werte: `mockup/mp.css`. Visuelle Übersicht:
`mockup/Designsystem.dc.html`.

## Farben

Standard ist **Nachtwald** (dunkel, `.mp.dark`), Alternative **Kalk** (hell, `.mp`).

| Token | Rolle | Nachtwald | Kalk |
|---|---|---|---|
| `--bg` | Grund | `#0F1A16` | `#F3F0E8` |
| `--surface` | Karte | `#15231D` | `#FBFAF6` |
| `--raised` | Overlay, Auswahl | `#1B2C25` | `#FFFFFF` |
| `--sunken` | Vertiefung, Nacht im Diagramm | `#0B1310` | `#E9E5DA` |
| `--line` / `--line2` | Linien | `#2A3C34` / `#3B5247` | `#DDD8CA` / `#C9C3B2` |
| `--ink` / `--ink2` / `--ink3` | Text 1–3 | `#EAF1EC` / `#B3C3B9` / `#93A79C` | `#14251E` / `#465850` / `#61706A` |
| `--brand` / `--on-brand` | Akzent, Primäraktion | `#7FD1A0` / `#0B1F16` | `#1F5C46` / `#FFFFFF` |
| `--brand-soft` | Auswahlfläche | `#1F3B2E` | `#DCEBDD` |
| `--leaf` / `--focus` | Zielband, Fokus | `#8FD46B` | `#6FB350` / `#2E7D4F` |
| `--ok`, `--warn`, `--bad` (+`-soft`) | Status | `#7FD1A0`, `#F0A45C`, `#F28B82` | `#25704A`, `#9A4708`, `#B3261E` |

Kontrast: alle Texte ≥ 4,5 : 1 (gerechnet, ≈ — Werte in `Designsystem.dc.html`).

## Typografie

| Stil | Schrift | Größe / Stärke |
|---|---|---|
| Messwert | Fraunces, tabellarische Ziffern | 58 / 500 (Kachel 30) |
| H1 | Fraunces | 30 / 500 (Smartphone 27) |
| H2 | Fraunces | 20 / 500 |
| H3 | Instrument Sans | 14 / 650 |
| Text | Instrument Sans | 14 / 400, Zeilenhöhe 1,4 |
| Klein | Instrument Sans | 12,5 |
| Überzeile `.eyebrow` | Instrument Sans | 11 / 650, Versalien |

## Raster, Radien, Schatten

Abstände `--s1…--s6` = 4, 8, 12, 16, 24, 32 px. Radien 8 / 12 / 18 / 24 px
(`--r-s … --r-xl`). Schatten `--shadow` (Karte), `--shadow-lg` (Overlay).
Mindesthöhe Bedienelemente 40 px, Felder und Touch 44 px, Smartphone-Chips 40 px.

## Komponenten (Klassen in `mp.css`)

| Komponente | Klassen |
|---|---|
| Buttons | `.btn`, `.btn.primary`, `.ghost`, `.danger`, `.sm`, `.icon`, `[disabled]`, Spinner `.spin` |
| Auswahl | `.seg` (Segmente), `.chip` / `.chip.on`, `.switch` / `.switch.on` |
| Felder | `.field`, `.input`, `.input.err`, `.hint`, `.errtxt`, `.searchfield` |
| Karten | `.card`, `.card.pad`, `.tile` / `.tile.warn` mit Zielband `.band`, `.fact` |
| Listen | `.row` / `.row.on`, `.avatar` (`.warn`, `.bad`, `.gray`), Zeitleiste `.tl` / `.tl-item` / `.tl-item.auto`, Tabelle `.dt-row` |
| Status | `.pill` (`.ok`/`.warn`/`.bad`), `.dot`, `.banner`, `.errbar`, `.toast`, `.skel`, `.empty` |
| Navigation | `.rail` / `.rail-item`, `.top`, `.crumb`, `.searchbtn`, `.tabbar` / `.tab`, `.fab`, `.popover` |
| Overlays | `.scrim`, `.palette` (`.full` am Smartphone), `.drawer`, `.sheet` |
| Layout | `.page`, `.pagehead`, `.g12` + `.span-*`, `.g-tiles`, `.md`, `.g-verlauf`, `.g-mehr`; Varianten `.lay-tablet`, `.lay-phone` |

## Icons

Inline-SVG, 24er-Raster, Linie 1,7 px, runde Enden; Pfade in `IC` (Skriptteil von
`Main.dc.html`). Klasse `.ic` (20 px), `.ic.s` (16), `.ic.l` (24).

## Bewegung

Übergänge 120–220 ms, nur für räumliche Zusammenhänge (Drawer, Sheet, Palette,
Seiteneintritt, Hervorhebung neuer Einträge). `prefers-reduced-motion` schaltet alle ab.
