# ADR-0022 — Berechtigungen werden an Pfadmustern geprüft, und Unbekanntes wird verweigert

**Datum:** 2026-09-01 · **Status:** akzeptiert · **Spec:** §57, §58 · **Ersetzt nicht:** ADR-0013

> **Nummer geändert beim Zusammenführen.** Diese Entscheidung entstand parallel zu
> [ADR-0020](0020-phasen-templates-eigene-tabelle.md) auf einem anderen Zweig; beide
> hatten die 0020. Inhaltlich unverändert.

## Kontext

Die Rollenprüfung liegt seit WP-031b in einer Middleware und nicht an jedem Endpunkt. Der
Grund steht in `api/auth_guard.py` und gilt unverändert: es gibt über hundert Endpunkte, und
eine Pflicht, die an jedem einzeln hängt, fehlt irgendwann an einem — an dem, der neu
dazukommt.

Die **Umsetzung** dieser richtigen Entscheidung war eine Zeichenkettenprüfung:
`path.startswith("/api/v1/safety")` und so fort. Der Code-Review vom 2026-09-01 hat daraus
drei Befunde gemacht, und alle drei sind derselbe Fehler — eine URL ist keine Zeichenkette,
sondern eine Folge von Segmenten:

1. **P0-1.** `api/main.py` hängte den Router zusätzlich **ohne Präfix** ein. Der Kommentar
   nannte als Grund, dass Container-Healthchecks `/health` dort erwarten; eingehängt wurden
   alle rund 130 Endpunkte. Unter der zweiten Adresse begann kein Pfad mit `/api/v1`, keine
   Regel traf, und übrig blieb die Grobregel `operator`. `PUT /safety/{id}` verlangte damit
   `operator` statt `admin` — fünf Zeichen weniger in der URL, eine Rollenstufe weniger
   verlangt, und zwar an der Grenze, die §34 als die wichtigste bezeichnet.
2. **P1-4.** Die Zeile `("/api/v1/devices/actuate", Role.OPERATOR)` traf den echten Pfad
   `/api/v1/devices/{device_id}/actuate` nie: die Geräte-ID steht zwischen den Segmenten.
   Ein `operator` konnte kein Gerät schalten — also genau das nicht, wofür es die Rolle gibt.
   Der Test dazu prüfte `/api/v1/devices/actuate`, einen Pfad, den es nicht gibt.
3. **P0-2.** `OPEN_PREFIXES = ("/api/v1/nodes/",)` nahm jeden Pfad darunter von der
   Sitzungspflicht aus, mit der Begründung, ein Sensorknoten habe kein Cookie. Unter
   `/nodes/` liegt aber kein Ingest-Endpunkt, sondern die **Verwaltung**: Token erzeugen
   (mit Klartext-Rückgabe), Token löschen, OTA auslösen. Der Ingest liegt auf
   `POST /measurements` und war nicht ausgenommen — mit eingeschalteter Anmeldepflicht
   funktionierte er gar nicht.

## Entscheidung 1: Verglichen wird auf Pfadsegmenten, `*` steht für genau eines

Die Muster in `RULES` sind **relativ zu `/api/v1`** und werden Segment für Segment
verglichen. `devices/*/actuate` passt auf `devices/exhaust-main/actuate` und nicht auf
`devices/actuate`; `devices` passt auf beides, weil es kürzer ist — darum entscheidet
weiterhin die Reihenfolge der Tabelle, und der Bedienpfad steht vor dem Einrichtungspfad.

### Warum nicht die Route selbst

Der naheliegende Weg wäre, gegen `request.scope["route"].path` zu prüfen — dann stünde dort
`/api/v1/devices/{device_id}/actuate`, exakt und ohne Muster. Das geht nicht: eine
`BaseHTTPMiddleware` läuft **vor** dem Router, und `scope["route"]` ist zu diesem Zeitpunkt
nicht gesetzt. Die Alternative wäre, die Prüfung hinter den Router zu legen — also wieder an
jeden Endpunkt, und damit zurück zu dem Problem, das die Middleware löst.

## Entscheidung 2: Was die Tabelle nicht kennt, bekommt `owner`

Ein Pfad, der nicht unter `/api/v1` liegt, verlangt die höchste Rolle.

Das ist der eigentliche Fix an P0-1. Der zweite Mount-Punkt war der Anlass, aber nicht die
Ursache: die Ursache war, dass ein **unbekannter** Pfad auf die **schwächste** Regel fiel.
Eine Berechtigungstabelle muss in die andere Richtung irren. Baut jemand morgen wieder einen
zweiten Zugang ein, ist er damit eine verschlossene Tür statt eines Lochs.

Der Preis ist ein Endpunkt, der ohne Eintrag nicht erreichbar ist — und das ist der
gewünschte Preis: er fällt beim ersten Aufruf auf, und zwar dem des Entwicklers.

## Entscheidung 3: Die Node-Ausnahme hängt am Token, nicht am Pfad

`NODE_PATHS` nennt Methode **und** vollständigen Pfad (`POST /api/v1/measurements`), und die
Ausnahme greift nur, wenn der Aufruf ein `X-Node-Token` **mitschickt**. Geprüft wird das
Token weiterhin vom Endpunkt (`api/node_auth.require_node`, ADR-0008) — die Middleware
entscheidet nur, dass eine Sitzung an dieser einen Stelle nicht die einzige mögliche Antwort
ist.

Ohne die Token-Bedingung wäre der Ingest-Pfad offen, sobald `MOTHERPLANT_REQUIRE_NODE_TOKEN`
aus ist, und aus einer Ausnahme für Sensorknoten würde eine Ausnahme für alle.
`GET /measurements/series` steht bewusst nicht in der Liste: das ist eine Abfrage der
Oberfläche und keine Einspeisung.

## Entscheidung 4: Der WebSocket prüft selbst — mit derselben Funktion

`BaseHTTPMiddleware` reicht jeden Scope unverändert weiter, dessen `type` nicht `"http"`
ist. Für `/api/v1/ws` lief darum weder die Sitzungsprüfung noch das Zugriffsprotokoll noch
die Korrelations-ID, und der Endpunkt prüfte nichts: `accept()` war seine erste Zeile. Wer
den Port erreichte, bekam ohne Anmeldung jeden Messwert, jeden Alarm und jede Schalthandlung
samt Audit-ID — und stand in keinem Protokoll (§56).

Die Prüfung steht jetzt im Endpunkt, **vor** `accept()`, und benutzt `auth_guard.authenticate`
— dieselbe Funktion wie die Middleware. Zwei Fassungen wären zwei Antworten auf dieselbe
Frage, und die zweite wäre die, die man beim Ändern vergisst. Abgelehnt wird mit Code 1008
(policy violation); angenommen und sofort geschlossen sähe für den Client aus wie ein
Netzfehler.

**Diese Ausnahme bleibt eine.** Wer einen weiteren Nicht-HTTP-Zugang baut, muss dasselbe tun
— die Middleware kann es für ihn nicht.

## Nachtrag 2026-09-07 (WP-216): auch die Ausnahmeliste braucht Muster

Entscheidung 3 legt `OPEN_ENDPOINTS` als Menge **exakter** Methode-Pfad-Paare fest. Der
Bildpfad des Camera Edge Node trägt eine Kennung in der Mitte
(`POST /api/v1/ingest/cameras/{camera_id}/images`) und ist als exakte Zeichenkette nicht
aufzuschreiben — dieselbe Lage wie bei den Rollenregeln, die diesen ADR ausgelöst hat.

Dazugekommen ist `OPEN_ENDPOINT_PATTERNS` neben der exakten Liste, **nicht an ihrer
Stelle**: was exakt ausdrückbar ist, bleibt exakt. Für die Muster gelten zwei Regeln, und
beide sind die Wiederholung des Fehlers aus Entscheidung 3:

* **`[^/]+` und nicht `.+`** — ein Segment ist ein Segment. Sonst öffnet ein Pfad mit
  weiteren Segmenten denselben Verwaltungsweg, den dieser ADR geschlossen hat.
* **An beiden Enden verankert (`^…$`)** — ein Muster ohne `$` ist ein Präfix mit mehr
  Schritten.

Die Token-Bedingung aus Entscheidung 3 gilt unverändert weiter: durchgelassen wird nur, wer
ein `X-Node-Token` mitschickt, und geprüft wird es weiterhin im Endpunkt. Ein Test hält
fest, dass `POST /api/v1/nodes/{id}/token` hinter der Anmeldung bleibt.

## Folgen

* Die Rollentabelle ist kürzer und lesbarer geworden, weil die Muster relativ sind.
* Ein neuer Endpunkt unter einem neuen Präfix erbt die Grobregel `operator`; ein neuer
  Endpunkt **ausserhalb** von `/api/v1` ist gesperrt, bis jemand ihn einträgt.
* `api/main.py` hängt nur noch `health.router` zusätzlich ohne Präfix ein.
* Die Ausnahmeliste `OPEN_PATHS` enthält nur vollständige Pfade. Ein Präfix öffnet alles
  darunter, und was darunter einmal dazukommt, fragt niemanden.
* Nicht gelöst: die Rollenprüfung kennt weiterhin nur Pfad und Methode, nicht die Absicht
  einer Anfrage. `PATCH /grows/{id}` ändert den Namen eines Grows **und** den
  Autonomie-Level; der Level wird darum im Endpunkt geprüft. Das bleibt so — ein Pfad sagt
  nicht immer, was eine Anfrage tut, und eine Tabelle, die das behauptet, ist entweder zu
  streng oder zu lasch.
