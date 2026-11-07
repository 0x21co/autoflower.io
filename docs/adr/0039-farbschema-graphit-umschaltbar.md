# ADR-0039 — Farbschema „Graphit“ als Standard, „Nachtwald“ umschaltbar

Status: angenommen (2026-11-07, Benutzerauftrag nach Sichtung der Varianten A–F in
`docs/design/redesign-2026/varianten/`)

## Entscheidung
- **Variante F** (Graphit mit Fortschrittsring und Lichtbogen) ist die Zielrichtung der Oberfläche.
  Sie ersetzt das reine Grün von „Nachtwald“ (ADR-0035, WP-527) als **Standard**.
- Das bisherige Schema bleibt als Wahl **„Nachtwald“** erhalten. Beide teilen sich dieselben
  Variablennamen aus `frontend/app/globals.css`; „Graphit“ überschreibt nur die Werte
  (`frontend/app/graphit.css`, `html[data-theme="graphit"]`). Ohne `data-theme` gilt Nachtwald.
- **Genau eine Akzentfarbe** in Graphit (Smaragd). Bernstein nur für Warnung, Rot nur für Störung.
- Die Wahl liegt im Browser (`localStorage`, Schlüssel `af-farbschema`), nicht in der Anlage: sie ist
  Geschmack des Geräts, kein Betriebszustand. Ein Skript im `<head>` setzt `data-theme` vor dem
  ersten Zeichnen (`lib/theme.ts: FARBSCHEMA_STARTSKRIPT`), damit nichts aufblitzt.
- Rahmen: ab 861 px eine **obere Leiste** statt der Seitenleiste (für beide Schemata, es ist Layout,
  nicht Farbe). Darunter bleibt die Tab-Leiste am unteren Rand.
- „Heute“ zeigt statt der Zeitleiste zwei Kacheln: Fortschrittsring (Grow-Tag von Gesamttagen) und
  Licht mit Sonnenbogen (Lichtplan der laufenden Phase). Rechnung in `lib/light-arc.ts`, getestet.

## Nicht entschieden / bewusst offen
- Das große Verlaufsdiagramm mit Zielband und Umschalter aus Variante C ist **noch nicht** in
  „Heute“ übernommen (eigene Scheibe; vorhanden sind weiter `CurrentMetrics` mit Minikurven).
- Navigationsposition (oben/links) als Einstellung: nicht gebaut. Eine eigene Seitenleisten-Fassung
  würde jede Ansicht doppelt prüfbar machen; erst bei echtem Bedarf.
- Am Smartphone fehlt der Farbschema-Umschalter (die Kopfleiste ist dort ausgeblendet, wie die
  Sprachwahl). Ein Platz in „Mehr“ steht aus.
