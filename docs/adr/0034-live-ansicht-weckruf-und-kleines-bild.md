# ADR-0034 — Live-Ansicht: Weckruf per Long-Poll und ein kleines Live-Bild

**Datum:** 2026-09-19 · **Status:** akzeptiert · **Spec:** §20, §24, §49 · **ADR:** 0029, 0030, 0031 · **WP:** 450

## Kontext

In der Cloud-Variante dauerte es bis zu einer Minute, bis das erste Bild einer Kamera an einem
Edge Node in der Live-Ansicht stand (ADR-0030, „Erster Blick dauert bis zu eine Minute").
Gemessen am 2026-09-19 am Pi `edge-zelt-01` (Logitech BRIO, `site-001`):

* **Aufwachen:** der Node erfährt nur beim Konfigurationsabruf (`ABRUF_S = 60`), dass jemand
  zusieht — im Schnitt 30 s, im ungünstigen Fall 60 s.
* **Bildgröße:** ein Live-Bild wurde mit den Werten der Stundenaufnahme aufgenommen
  (3840×2160, 15 Warmlaufbilder): rund 2 s Aufnahme und Upload, über 1 MB pro Bild.
* **Takt:** eine blockierende Schleife mit `TICK_S = 5` s.

Eine Kamera am Hub ist davon nicht betroffen (das Backend nimmt selbst auf), deshalb fühlt sich
die lokale Variante gut an.

## Entscheidung

1. **Weckruf per Long-Poll.** Neuer Endpunkt `GET /api/v1/ingest/cameras/{id}/stream-wait`
   (`?bekannt=<Zeitpunkt>&timeout=<s>`). Er antwortet, sobald sich `stream_requested_until`
   gegenüber `bekannt` ändert, spätestens nach `timeout` (höchstens 25 s) mit dem unveränderten
   Wert. Die Anlage sieht dazu einmal pro Sekunde in die Zeile der Kamera. Der Node hält so
   eine kurze Anfrage offen — weiterhin **kein offener Port am Pi**, keine neue Abhängigkeit,
   dieselbe Prüfkette (Token, Node, Kamera gehört dem Node) wie `config`.
2. **Ein Hintergrund-Thread am Node** (`motherplant_edge/weckruf.py`, stdlib `threading`, eigene
   HTTPS-Verbindung). Er tut nur das eine: fragen und die Hauptschleife über ein `Event` wecken.
   Der Dienst bleibt sonst einschleifig und blockierend (ADR-0030, Punkt 2).
3. **Ein kleines Live-Bild** mit eigenen Werten (`live:` in der Node-Konfiguration; Vorgabe
   1280×720, 3 Warmlaufbilder), und ein **Takt von 1 s**, solange jemand zusieht
   (`live.tick_seconds`, Untergrenze 0,2 s). Ohne Betrachter bleibt `TICK_S = 5`.
4. **Rückwärtsverträglich:** Antwortet eine ältere Anlage dreimal mit 404/405, gibt der Thread
   auf; der Konfigurationsabruf bleibt der Weg. Fällt der Weckruf aus, ist die Live-Ansicht so
   langsam wie vorher, aber nicht kaputt (Local First, §1).

## Erwartung (noch nicht am echten Node gemessen)

Erstes Bild nach etwa 2–4 s statt bis zu 60 s; danach etwa ein Bild pro Sekunde, sofern die
Kamera zwei Aufnahmen kurz hintereinander verträgt (an der BRIO trat bei 4K
`VIDIOC_REQBUFS: Device or resource busy` auf, siehe `CameraConfig.timeout_seconds`).

## Verworfene Alternativen

* **MQTT-Weckruf.** Der Broker steht je Instanz, aber der Pi bräuchte `paho-mqtt` und
  Broker-Zugangsdaten — genau die Abhängigkeit, die §24 vermeiden will (ADR-0027 nennt den
  Kamera-Ingest ausdrücklich als HTTPS-Ausnahme).
* **Kürzerer Konfigurationsabruf während der Ansicht.** Hilft dem ersten Bild nicht; der Abruf
  läuft ja gerade, *bevor* der Node weiß, dass jemand zusieht.
* **Echtes Video (WebSocket, WebRTC, go2rtc).** Weiter verworfen (ADR-0030, A/B): großer
  Umbau für ein Zelt. Bleibt offen als eigenes Vorhaben, falls ein Bild pro Sekunde nicht reicht.
* **Gehaltener chunked POST für mehr Bilder pro Sekunde.** Braucht wie ADR-0031 eine eigene
  nginx-`location` ohne Request-Buffering; erst sinnvoll, wenn 1 Bild/s gemessen zu wenig ist.

## Konsequenzen

* **Der Pi bekommt die Änderung erst nach einem Update der Edge-Software** dort. Die Anlage
  bleibt mit alten Nodes kompatibel (das Feld und der Endpunkt sind additiv).
* Ein offener Weckruf hält pro Node eine Anfrage bis zu 20 s offen und liest einmal pro Sekunde
  eine Zeile — vernachlässigbar, aber bei sehr vielen Nodes pro Instanz im Blick zu behalten.
* Der Pfad läuft durch den Next-Rewrite (30 s Vorgabe, ADR-0031); 25 s Höchstwartezeit bleiben
  darunter. Ein längeres Warten bräuchte wie `/stream` eine eigene `location`.

## Nachtrag (WP-451): Skalierung des Weckrufs

Die erste Fassung fragte die Kamerazeile einmal pro Sekunde und hielt dabei die
Datenbankverbindung der Anfrage bis zu 25 s fest. Bei `database_pool_size = 10` hätten wenige
wartende Kameras einer Instanz den Pool gefüllt. Geändert:

* **Wecken über den Speicher.** `StreamHub.anfrage_melden()` setzt ein `asyncio.Event` je
  Kamera, sobald die Live-Ansicht geöffnet oder aufgefrischt wird; `stream-wait` wartet darauf.
  Im Leerlauf keine Abfrage. Eine Nachprüfung alle 5 s fängt ab, was der Speicher nicht weiß
  (mehrere Backend-Prozesse).
* **Verbindung sofort zurück.** Nach der Prüfung ruft der Endpunkt `session.rollback()`; jedes
  Nachlesen läuft in einer kurzen eigenen Sitzung. Test:
  `test_a_waiting_node_does_not_hold_a_database_connection` (schlägt ohne Korrektur fehl).
* **Frontend beendet die Ansicht nach 10 Minuten** selbst; ein vergessener Tab zieht sonst
  dauerhaft ein Bild pro Sekunde vom Node.

Einordnung: Instanzen sind je Kunde isoliert (ADR-0025), die Last wächst also mit der Zahl der
Kameras je Instanz, nicht mit der Zahl der Kunden.
