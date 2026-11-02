# ADR-0007 — Der Echtzeit-Layer meldet, er überträgt keinen Zustand

**Datum:** 2026-08-27 · **Status:** akzeptiert · **Spec:** §23, §44

## Kontext

Spec §44 verlangt „zusätzlich **WebSocket** für Echtzeitdaten". Die Oberfläche fragt
bisher ab (`usePolling`, 3 s), und `GET /grows/{id}/dashboard` liefert die Ansicht aus
§23 als **einen zusammenhängenden Zustand** in einem Aufruf: Messwerte,
Zielabweichungen, Kennzahlen, Gerätezustände, Alerts, alle zum selben Zeitpunkt.

Ein WebSocket bringt dagegen einzelne Ereignisse. Damit stellt sich die Frage, wie die
Oberfläche daraus ihren Zustand baut. Zwei Wege sind denkbar:

**A — Der Socket überträgt Zustand.** Jedes Ereignis trägt genug Daten, dass die
Oberfläche ihre Ansicht daraus fortschreibt. Das ist der übliche Zuschnitt und die
Antwort auf „Echtzeitdaten" im Wortsinn.

**B — Der Socket meldet nur, dass sich etwas geändert hat.** Die Oberfläche holt danach
dieselbe Momentaufnahme wie bisher.

## Entscheidung

**B.** Über den Socket gehen schmale Benachrichtigungen — Typ, Zeitpunkt, betroffener
Grow, wenige Kennfelder zur Einordnung. Den Zustand baut weiterhin ausschliesslich der
Dashboard- bzw. Serien-Endpunkt.

Konkret:

1. Beim Verbinden schickt der Server eine `hello`-Nachricht mit Grow und Serverzeit.
   Der Client holt dann seinen Zustand über REST — wie bisher, nur sofort.
2. Danach kommen Benachrichtigungen: `measurement`, `device_state`, `action`, `alert`,
   `sensor_stale`. Sie sagen **was** sich geändert hat, nicht **wie** der Zustand nun
   aussieht.
3. Der Endpunkt ist **Abnehmer** des internen Event-Busses (`EventBus.subscribe_all`),
   niemals ein zweiter Erzeuger. Wer ein neues Ereignis braucht, veröffentlicht es auf
   dem Bus; der Socket bekommt es dann geschenkt.
4. Die Abfrage bleibt bestehen, mit längerem Abstand, solange der Socket steht. Sie ist
   der Rückfall, nicht die Ausnahme.

## Begründung

**Zwei Wege, denselben Zustand zu bauen, ergeben einen, der veraltet.** Bei A gibt es
die Zielabweichung, die Kennzahlberechnung und die Stale-Erkennung zweimal: einmal in
`api/v1/grows.py`, einmal in TypeScript. Ändert sich eine Formel — und §21 hat davon
zehn —, muss man beide finden. Der zweite Weg wird still falsch, nicht laut.

**Die Latenz, die zählt, ist nicht die Übertragung.** Von 3 s Abfrage auf ~50 ms zu
kommen, schafft B genauso: die Benachrichtigung kommt sofort, das Nachladen kostet
einen Aufruf gegen eine lokale Datenbank. Der Unterschied zwischen 50 ms und 5 ms ist
für einen Menschen, der auf eine Lampe schaut, keiner.

**Ein zusammenhängender Zustand ist mehr wert als ein aktueller.** Bei A kann die
Ansicht Messwerte von 12:00:03 neben einer Kennzahl von 12:00:01 zeigen, weil zwei
Ereignisse in beliebiger Reihenfolge ankommen. Das ist bei einem Dashboard, dessen
ganze Aussage „passt Temperatur zu Feuchte zu VPD" ist, ein echter Nachteil.

**Local First (ADR-0001) ändert die Rechnung.** Die Bandbreite ist der Loopback, die
Datenbank steht daneben. Ein Nachladen ist billig. In einer Cloud-Aufstellung mit 200 ms
Wegzeit wäre A attraktiver — dann ist diese Entscheidung zu prüfen und nicht
fortzuschreiben.

## Verworfen: Server-Sent Events statt WebSocket

SSE hätte hier gereicht — ein Rückkanal ist nicht nötig, und SSE reconnectet von selbst
und geht durch jeden Reverse Proxy. Spec §44 nennt aber ausdrücklich WebSocket, und eine
Abweichung von der Spec ohne fachlichen Grund ist keine Verbesserung. Falls später ein
Reverse Proxy Probleme macht, ist SSE der dokumentierte Ausweg: die Nachrichten sind
richtungsfrei, weil der Client über den Socket nichts sendet — der Wechsel wäre eine
Transportfrage und keine Umgestaltung.

## Konsequenzen

- Die Ereignisdefinition bleibt klein und stabil. Ein neues Feld im Dashboard braucht
  keine Änderung am Socket.
- Bei einem Sturm von Ereignissen (Ingest von 100 Sensoren) darf die Oberfläche nicht
  100-mal nachladen. Die Benachrichtigungen müssen client-seitig zusammengefasst
  werden — das ist die Aufgabe von WP-016b und dort ausdrücklich zu lösen.
- Die Oberfläche muss anzeigen, wenn der Socket weg ist. Eine Ansicht, die
  stillschweigend alte Werte zeigt, ist schlimmer als eine, die „nicht verbunden" sagt.
