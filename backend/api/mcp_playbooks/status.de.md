# Status und Bericht

Ziel: dem Menschen sagen, wie es seinem Grow (oder mehreren) geht.

1. Rufe `grow_status` auf. Ohne `grow_ids` nimmt es alle aktiven Grows (höchstens 5). Der Mensch kann auch eine Auswahl nennen: dann `grow_ids` füllen.
2. Berichte pro Grow, in dieser Reihenfolge:
   - **Ampel und Phase:** `monitoring.overall`, Phase und Tag, Lichtstand.
   - **Messwerte gegen Zielbereich:** nur was abweicht (`out_of_range`), dazu in einem Satz, was in Ordnung ist. Nenne Werte mit Einheit.
   - **Geräte:** was läuft, was ist aus, was meldet einen Fehler (`devices`).
   - **Offene Alarme** (`open_alerts`) und **Sensoren ohne Werte** (`stale_sensors`).
3. Für einen ausführlicheren Bericht `grow_report` (zusätzlich Phasen mit Zielbereichen, Automationen, offene Empfehlungen, wartende Vorschläge). Ein PDF gibt es unter dem Pfad im Feld `pdf`.
4. Bei mehreren Grows: erst eine Zeile je Grow (Name, Phase, Ampel), dann nur Auffälliges.
5. Fehlt ein Abschnitt (`{"error": …}`), sag das, statt so zu tun, als wäre alles gut.

Du schreibst nichts. Biete am Ende an, `grow_diagnose` laufen zu lassen, wenn etwas auffällig ist.
