# ADR-0035 — Redesign 2026 wird schrittweise in die bestehende Oberfläche übernommen

Status: angenommen (2026-09-29, Benutzerauftrag „setz den neuen Designvorschlag um“)

## Entscheidung
- Das Mock-up (`docs/design/redesign-2026/`) ist die Zielvorgabe. Umgesetzt wird **in Scheiben**,
  jede Scheibe ein eigenes WP, die App bleibt nach jeder Scheibe lauffähig.
- **Tokens zuerst:** Nachtwald-Farben und Schriften ersetzen die Werte der bestehenden Variablen in
  `frontend/app/globals.css` (Namen bleiben). Dadurch ändert sich das Aussehen aller Seiten, ohne dass
  Komponenten neu gebaut werden.
- **Komponentenbasis (CLAUDE.md 3b) bleibt gültig:** `Form.tsx`, `DeviceForm.tsx`, `device-overview-*`
  werden nicht still ersetzt, sondern pro Scheibe umgestaltet und dann weiterverwendet.
- Schriften über `next/font` (beim Build geladen, zur Laufzeit lokal — Local First).
- Nicht übernommen, solange nicht am echten System belegt: erfundene Regeln des Mock-ups
  (Pause der Automatik nach manuellem Schalten, „vom Gerät bestätigt“, pH/EC-Felder).

## Reihenfolge
WP-527 Tokens/Schriften · WP-565 Farbschema Graphit (ADR-0039) · WP-528 Navigation + Befehlspalette · WP-529 Heute · WP-530 Geräte-Master-Detail ·
WP-531 Verlauf · WP-532 Eintragen-Drawer.
