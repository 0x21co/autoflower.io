# ADR-0030 — Die Live-Ansicht ist eine Kette rollierender Einzelbilder, kein Video-Stream

**Datum:** 2026-09-10 · **Status:** akzeptiert · **Spec:** §20, §24, §26, §49 · **WP:** 256

## Kontext

Der Benutzer wollte, zusätzlich zur stündlichen Intervallaufnahme, jederzeit ein
Live-Bild seiner Zeltkamera im Admin-Interface ansehen können — auf Zuruf, nicht
dauerhaft laufend. Die Kamera hängt heute an einem Camera Edge Node (WP-216/218), also
an einem Raspberry Pi ohne offenen Port (§20, §24, ADR-0029).

Drei Eigenschaften des bestehenden Weges bestimmen, was hier überhaupt geht:

1. **Ein Pi hat keinen offenen Port.** ADR-0029 hat das für Einstellungen entschieden:
   der Node fragt, die Anlage schickt nicht. Dieselbe Grenze gilt für Bilddaten — eine
   Anlage kann eine entfernte Kamera nicht „anrufen" und um ein Video bitten.
2. **Der Edge Node ist absichtlich einschleifig und blockierend**
   (`edge/camera-node/motherplant_edge/main.py`), ohne `requests`/`httpx`/`asyncio`, mit
   `urllib` aus der Standardbibliothek (§24: Abhängigkeiten minimal halten, Betrieb auf
   Raspberry Pi OS Lite). Ein Durchgang alle `TICK_S` = 5 Sekunden erledigt Abholen,
   Aufnehmen, Hochladen, Aufräumen, Heartbeat — nacheinander, blockierend.
3. **ADR-0029 hat eine dauerhafte Verbindung (WebSocket/MQTT) für Einstellungen bereits
   geprüft und verworfen** — „viel Maschinerie" für etwas, das sich selten ändert. Für
   echtes Video wäre eine solche Verbindung nicht mehr Komfort, sondern Voraussetzung:
   ein kontinuierlicher Bildstrom lässt sich mit `urllib`-Einzelanfragen aus einer
   5-Sekunden-Schleife nicht ruckelfrei bauen, ohne den Node zu einem völlig anderen,
   nebenläufigen Dienst umzubauen.

## Entscheidung

**Die Live-Ansicht ist eine Kette einzelner JPEGs, kein Video-Codec, kein WebRTC.**

* Ein Betrachter öffnet `GET /api/v1/cameras/{id}/stream`. Die Antwort ist
  `multipart/x-mixed-replace` — von jedem Browser nativ als `<img>` darstellbar, ohne
  eigenen Abspielcode im Frontend.
* Für eine Kamera an einem Edge Node: das Öffnen setzt `Camera.stream_requested_until`
  auf `jetzt + 90s` und frischt diesen Zeitpunkt alle 20s auf, solange die Antwort offen
  bleibt. Der Node liest den Wert über den ohnehin bestehenden Konfigurationsabruf
  (`GET .../config`, höchstens einmal pro Minute, ADR-0029) und schickt, solange der
  Zeitpunkt in der Zukunft liegt, bei **jedem** Durchgang (alle `TICK_S` = 5s) ein
  Einzelbild an `POST .../stream-frame` — kein neuer Takt, keine gehaltene Verbindung,
  eine Zeile mehr im bestehenden Durchgang.
* Für eine Kamera am Hub: dasselbe Verhalten, aus Konsistenzgründen — eine eigene
  Schleife im Backend-Prozess nimmt alle 3s ein Bild auf (`_lokale_aufnahmeschleife`),
  ohne den Treiber dauerhaft geöffnet zu halten (dieselbe Entscheidung wie in
  `media/capture.py`: eine offene USB-Verbindung ist der Zustand, der irgendwann hängt).
* **Kein Bild wird abgelegt.** Ein Live-Frame erreicht `media.stream.StreamHub`, einen
  reinen Speicherverteiler ohne Historie, und verschwindet, sobald niemand mehr zusieht.
  Die Bildtabelle (§26) bleibt unverändert — Timelapse, Galerie und Vergleich sehen
  keinen einzigen Live-Frame.

**Die erreichbare Bildrate ist damit bewusst niedrig** — ein Bild alle 3–5 Sekunden,
kein Video mit 15–30 fps. Das ist keine Zwischenlösung, sondern die Konsequenz aus
Punkt 2 und 3 oben: ein echter Videostrom bräuchte einen grundsätzlich anderen,
nebenläufigen Edge-Node (Threads oder `asyncio`, eine gehaltene Verbindung) — eine
Änderung, die ADR-0029 aus gutem Grund nicht eingegangen ist, und die dieses WP nicht
nebenbei nachholt.

## Verworfene Alternativen

**A — WebSocket-Relay mit echtem Videostrom.** Sofortwirkung, glatteres Bild. Braucht
einen nebenläufigen Edge Node (Threads/`asyncio`) und eine dauerhafte Verbindung
zwischen Node und Hub — beides eine Neukonstruktion des Edge-Runtime-Kerns, nicht ein
zusätzliches Feature. Verworfen: Aufwand und Risiko stehen nicht im Verhältnis zu „auf
Zuruf ansehen, was gerade im Zelt passiert".

**B — WebRTC.** Löst das Problem der Gegenrichtung (Pi ohne offenen Port) eleganter
als ein reiner Relay, braucht aber einen Signalisierungsserver, STUN/TURN und eine
WebRTC-fähige Bibliothek auf dem Pi — die genaue Art Abhängigkeit, die §24 vermeiden
will, für ein Gerät, das bisher ganz ohne auskommt.

**C — Ein fest verdrahteter, hochfrequenter Sonderabruf nur für die Streaming-Phase.**
Der Node würde, sobald eine Ansicht offen ist, viel öfter als einmal pro Minute nach
Konfiguration fragen. Verworfen, weil es zwei Abruftakte für dieselbe Frage einführt
(ADR-0029 kennt genau einen) und keinen Vorteil gegenüber der gewählten Lösung hat: die
eigentliche Bildrate hängt ohnehin an `TICK_S`, nicht am Konfigurationsabruf.

## Konsequenzen

**Erster Blick dauert bis zu eine Minute.** Ein Node erfährt erst beim nächsten
Konfigurationsabruf (höchstens 60s, ADR-0029), dass jemand zusieht. Danach folgen
Bilder im `TICK_S`-Takt (5s). Das ist dieselbe Wartezeit, die ADR-0029 für
Einstellungsänderungen bereits als hinnehmbar entschieden hat, aus demselben Grund:
kein offener Port am Pi.

**Eine Live-Ansicht ohne Betrachter kostet nichts.** `StreamHub` hält kein Bild ohne
Abonnenten, und eine Kamera am Hub läuft ihre Aufnahmeschleife nur, solange mindestens
ein Betrachter zusieht (`StreamHub.abonnieren_mit_lokalem_lauf`).

**Ein echtes Video ist ein eigenes, deutlich größeres Vorhaben**, sollte der Benutzer
später mehr als ein rollierendes Standbild wollen — es bräuchte einen nebenläufigen
Edge-Node-Kern und würde ADR-0029 nicht widersprechen, sondern ergänzen (die
Konfigurationsfrage bliebe unverändert; nur der Bildtransport bekäme einen zweiten,
gehaltenen Weg). Dieses ADR nimmt das nicht vorweg.
