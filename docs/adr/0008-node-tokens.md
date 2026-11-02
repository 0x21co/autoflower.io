# ADR-0008 — Node-Tokens sind optional, aber nicht heimlich

**Datum:** 2026-08-27 · **Status:** akzeptiert · **Spec:** §49, §58

## Kontext

Spec §58 verlangt Authentifizierung für Nodes. Das Datenmodell trägt seit dem ersten
Entwurf `Node.token_hash` mit dem Kommentar „Klartext wird nie gespeichert" — gesetzt
oder geprüft hat es **nichts**.

Gleichzeitig verlangt Spec §49 den Simulationsmodus: die Plattform muss ohne Hardware
lauffähig und automatisch testbar sein. Ein frischer Clone soll mit
`docker compose up` laufen und Messwerte annehmen.

Diese beiden Anforderungen ziehen in verschiedene Richtungen. Vier Möglichkeiten:

**A — Token immer Pflicht.** Sicher, aber der Simulationsmodus ist tot: jedes Szenario,
jeder Test und jeder erste Start bräuchte vorher einen Token. §49 wäre verletzt.

**B — Token nie.** Der bequeme Weg, und der Grund, warum `token_hash` zwei Monate
ungenutzt in der Datenbank stand.

**C — Token Pflicht, aber im Simulationsmodus abgeschaltet.** Klingt richtig, ist aber
die schlechteste Variante: die Sicherheitsprüfung hängt am Betriebsmodus, und niemand
prüft je, ob sie im Ernstfall überhaupt funktioniert. Ein Schutz, der nur dort läuft, wo
er nie getestet wird, ist keiner.

**D — Token immer möglich, Erzwingung eine eigene Entscheidung.**

## Entscheidung

**D.**

1. `POST /nodes/{id}/token` erzeugt einen Token. Der Klartext wird **einmal**
   zurückgegeben und danach nie wieder — gespeichert ist nur ein Hash
   (`sha256`, mit Salt im gespeicherten Wert).
2. `POST /measurements` und `POST /measurements/batch` akzeptieren einen Token im
   Header `X-Node-Token` und prüfen ihn **immer**, wenn einer mitgeschickt wird. Ein
   falscher Token wird mit 401 abgelehnt, auch wenn Tokens nicht erzwungen sind: ein
   falsches Geheimnis ist immer ein Fehler, nie ein „dann eben ohne".
3. Ob ein Token **verlangt** wird, entscheidet `MOTHERPLANT_REQUIRE_NODE_TOKEN`
   (Standard `false`) — unabhängig vom Betriebsmodus.
4. `GET /health` weist aus, ob Tokens erzwungen werden. Wer glaubt, eine geschützte
   Anlage zu betreiben, soll das nachsehen können, ohne die Konfiguration zu lesen.

## Begründung

**Die Prüfung läuft immer, die Pflicht ist einstellbar.** Damit wird derselbe Codepfad
im Simulationsbetrieb und im Ernstfall ausgeführt — der Unterschied ist eine
Konfiguration, nicht ein zweiter Weg. Das ist der Punkt, an dem sich D von C
unterscheidet, und der ganze Grund für diese Entscheidung.

**Der Standard ist `false`, und das steht überall dabei.** Ein geratener sicherer
Standard, der einen frischen Clone unbrauchbar macht, wird abgeschaltet und nie wieder
angeschaut. Ein offener Standard, der laut ist, wird eingeschaltet. Darum weist
`/health` es aus, `.env.example` erklärt es, und `docs/DEVELOPMENT.md` sagt, wann man es
einschalten muss.

**Nicht heimlich heisst: der Zustand ist ablesbar.** Der gefährlichste Fall ist nicht
eine offene Anlage, sondern eine, die man für geschlossen hält.

## Grenzen, ausdrücklich benannt

- **MQTT ist nicht abgedeckt.** Der Broker erlaubt anonyme Verbindungen
  (`docker/mosquitto/mosquitto.conf`). Wer im selben Netz ist, kann Messwerte
  einspeisen. Für Local First (ADR-0001) — eine Box, ein Heimnetz — ist das
  vertretbar; als Entschluss, nicht als Versäumnis. Broker-Authentifizierung und TLS
  sind WP-038b.
- **`sha256` ohne Iterationen.** Ein Node-Token ist ein Zufallswert mit 256 Bit, kein
  vom Menschen gewähltes Passwort — es gibt nichts zu erraten, und ein
  Wörterbuchangriff hat keinen Ansatzpunkt. Ein langsamer Hash (bcrypt, argon2) würde
  hier nur den Ingest-Pfad verlangsamen, den ein Node im Sekundentakt benutzt. Für
  **Benutzer**passwörter (WP-031) gilt das Gegenteil, und dort ist ein langsamer Hash
  Pflicht.
- **Kein Ablauf, keine Rechte.** Ein Token gilt, bis es ersetzt oder entfernt wird. Ein
  Rollenmodell gehört zu WP-031.

## Konsequenzen

- Wer einen neuen Ingest-Weg baut, muss den Token prüfen. Der Weg über
  `require_node_token` ist die einzige Stelle, die das entscheidet.
- Ein Node, dessen Token verloren ist, bekommt ein neues über
  `POST /nodes/{id}/token` — es ersetzt das alte. Es gibt keinen Weg, das alte zu
  erfahren, und das ist beabsichtigt.

## Nachtrag 2026-09-06 (ADR-0025, WP-183a) — die Praemisse hat sich geaendert

Dieses ADR ist unter der Annahme „eine Box, ein Heimnetz" geschrieben. Sie gilt weiter
fuer Form A (lokal). Fuer **Form B** — die Anlage steht im Internet, Nodes senden direkt
dorthin — gilt sie nicht.

**Entscheidung 3 bleibt unveraendert:** der Standard ist `false`, und die Pflicht ist eine
eigene Einstellung. Die Begruendung dafuer ist nicht schwaecher geworden, sondern staerker
— ein geratener sicherer Standard haette den Simulationsmodus (§49) gekostet und waere
abgeschaltet worden.

**Was dazukommt, ist ein Riegel statt eines strengeren Standards.**
`MOTHERPLANT_PUBLIC_INSTANCE=true` verlangt `require_node_token` **und** `require_auth`;
fehlt einer, startet die Anlage nicht (`core/config.py`). Das ist dieselbe Haltung wie
„nicht heimlich", eine Stufe weiter: der Zustand ist nicht nur ablesbar, sondern eine
oeffentliche Anlage kann den falschen gar nicht erst annehmen.

**Die Grenze „MQTT ist nicht abgedeckt" ist teilweise erledigt.** WP-038b hat
Broker-Zugangsdaten gebracht (`MQTT_PASSWORD`), und `/health` warnt, wenn
`require_node_token` an ist, waehrend der Broker anonym bleibt. Fuer Form B gehoert
beides zusammen — Zugangsdaten **je Node** und ACLs sind WP-186, und erst damit ist die
Grenze ganz geschlossen.
