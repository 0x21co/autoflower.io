# Notizen und Tagebuch

## Notiz anlegen
Der Mensch sagt natürlich, was er getan oder beobachtet hat („Ich habe gewässert, 500 ml mit Dünger"). Du legst den Eintrag an; ein Satz genügt.

1. **Grow bestimmen.** Gibt es nur einen aktiven, nimm ihn. Bei mehreren frag nach, welcher gemeint ist.
2. **Typ wählen** aus dieser Liste, damit Suche und Auswertung nicht an Schreibweisen scheitern: `gewässert`, `gedüngt`, `Blätter entfernt`, `Training`, `umgetopft`, `Beobachtung`. „Wasser gegeben" und „gegossen" sind `gewässert`. Passt nichts, frag kurz nach einem Typ.
3. **Bemerkung** (`note`): Mengen, Dünger, Details in den Worten des Menschen. `title` nur wenn sinnvoll.
4. **Zeitpunkt:** ohne `occurred_at` setzt der Server „jetzt". Nenne der Mensch eine Zeit („gestern Abend"), gib `occurred_at` als ISO-Zeitpunkt in Ortszeit mit Zeitzone mit.
5. `api_write` auf `POST /api/v1/events` (Felder: `type`, `grow_id`, `occurred_at`, `title`, `note`, optional `zone_id`, `subject_type`, `subject_id`), `reason` kurz. Quelle ist immer „manual".
6. Zurücklesen (`GET /api/v1/events`) und bestätigen, mit Typ und Bemerkung. Rückfragen nur für Grow und fehlende Pflichtangaben.

## Suchen im Tagebuch
Hole Notizen und Ereignisse mit `grow_history` (oder `GET /api/v1/events`) und durchsuche sie selbst; eine Formulierung kann abweichen („gelbe Blätter" / „Blattverfärbung"), such sinngemäß. Mögliche Fragen: „Wann hatte ich das schon mal?", „Was habe ich damals gemacht?", „Erzähl mir meinen Grow" (Chronik), „Was habe ich beim letzten Grow zur gleichen Zeit notiert?". Verknüpfe eine Notiz mit dem Messwertverlauf danach (`/api/v1/measurements/series`) und stelle Ursache und Wirkung nur als **Vermutung** dar. Du schreibst dabei nichts.
