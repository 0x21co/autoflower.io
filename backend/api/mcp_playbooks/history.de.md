# Verlauf und Auswertung

Ziel: zeigen, was in einem Grow passiert ist, getrennt nach Urheber.

1. Frage, falls nicht klar: **welcher Grow** und **welcher Zeitraum** (Standard: 7 Tage).
2. Rufe `grow_history` mit `grow_id` und optional `since` (ISO-Zeitpunkt) und `limit` auf.
3. Das Ergebnis ist gruppiert:
   - `actions_by_actor`: **user** (Mensch), **automation** (Regeln), **ai** (KI-Entscheidungen), **agent** (Änderungen über MCP), **system**. Je Eintrag steht der Grund (`reason`) und das Ergebnis (`outcome`: angewendet, begrenzt, blockiert).
   - `notes_and_manual_events`: Notizen und von Hand angelegte Ereignisse.
   - `other_events`: Automatisches (Sensor, Gerät, Phase).
4. Fasse zuerst zusammen (Zahlen je Gruppe), dann die auffälligen Einträge: **blockierte** oder **begrenzte** Aktionen, häufige Wiederholungen, Wechsel der Phase. Stelle Zusammenhänge zwischen einer Notiz und einer Messwertänderung nur als **Vermutung** dar.
5. Für den Zusammenhang mit Messwerten `api_read` auf `/api/v1/measurements/series` (Parameter `grow_id`, `sensor_type_id`, `range`).

Du schreibst nichts. Eine einzelne Aktion erklärt `GET /api/v1/audit/{entry_id}/explanation`.
