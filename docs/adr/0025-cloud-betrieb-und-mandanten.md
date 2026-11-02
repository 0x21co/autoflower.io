# ADR-0025 — Cloud-Betrieb: entweder lokal oder remote, eine Instanz je Kunde

**Datum:** 2026-09-06 · **Status:** akzeptiert · **Spec:** §1, §2, §49, §57, §58, §77.4
· **WP:** 183–189 · **Entschieden vom Benutzer am 2026-09-06**

## Kontext

Bis heute ist die Plattform eine Anlage im eigenen Netz: ein Hub, ein Heimnetz, eine
Handvoll benannter Benutzer. Das steht so in Spec §1, es trägt ADR-0001 (Local First),
und `docs/REVIEW.md` nennt es ausdrücklich als Maßstab: „Es gibt im ganzen Backend kein
`tenant_id`, keine Organisation, keinen Workspace — und das ist keine Lücke, sondern die
Entscheidung aus Spec §1."

**Der Benutzer will jetzt Produktivkunden.** Auf einem Hetzner-Server soll eine zentrale
Umgebung stehen, Sensoren sollen dorthin senden, und es sollen mehrere Kunden nebeneinander
laufen. Das kehrt Spec §77.4 um — dort ist Mandantenfähigkeit „erwogen und für diesen
Stand zurückgestellt".

Diese Umkehrung wird hier festgehalten, damit die nächste Session nicht das Gegenteil im
Repo liest und zurückbaut. **§77.4 gilt ab diesem ADR nicht mehr; die dortige Begründung
bleibt lesenswert, weil sie den Preis benennt, den wir jetzt zahlen.**

Zu entscheiden waren zwei Dinge, und sie hängen nicht zusammen: **wo die Plattform läuft**,
und **wie Kunden voneinander getrennt sind**.

## Die Vokabeln, damit die Entscheidung lesbar ist

Am 2026-09-06 hat sich gezeigt, dass die beiden Wörter verwechselbar sind. Sie sind im
Repo eindeutig belegt und werden hier so benutzt:

| Wort | Was es ist | Beleg |
|------|------------|-------|
| **Node** | der **ESP32** mit Sensoren und Aktoren | `docs/MQTT.md`, ADR-0008 (`Node.token_hash`) |
| **Hub** | die **Maschine, auf der die Plattform läuft** — Backend, Datenbank, Broker, Oberfläche | `ARCHITECTURE.md`: Referenz-Hardware Raspberry Pi 4/5 |

**„Hub" ist eine Rolle, kein Ort.** Der zentrale Hetzner-Server ist ein Hub — einer, der
im Rechenzentrum steht und mehrere Kunden bedient. Ein Raspberry beim Kunden wäre ebenso
einer. Ein Node ist nie ein Hub, und ein Hub ist nie ein Node.

## Entscheidung 1: Zwei Formen, und dazwischen nichts

**Geschärft am 2026-09-06 durch den Benutzer.** Es gibt zwei Formen, sie schliessen
einander aus, und **es gibt keine Mischform**:

| | **Form A — lokal** | **Form B — remote** |
|---|---|---|
| Hub | beim Kunden (Raspberry/NUC/Rechner) | der zentrale auf Hetzner |
| Node sendet an | den Hub im eigenen Netz | direkt an Hetzner |
| Cloud | **keine** | ist die ganze Anlage |
| Schaltpfad | ja, vollständig | **nein** |
| Kamera | ja (USB, `camera_v4l2`) | **heute nicht** — siehe unten |
| Internet nötig | nein | ja |

Form A ist der Stand von heute — genau so, wie der Benutzer die Anlage selbst betreibt.
**Sie bekommt keine Cloud-Anbindung.**

**Der Spiegelbetrieb `LOCAL+CLOUD` wird ausdrücklich nicht gebaut.** `ARCHITECTURE.md`
führt ihn als dritten Modus (Hub ist die Wahrheit, Cloud bekommt eine Kopie, Fernzugriff
und Backup). Er bleibt dort als Möglichkeit stehen, ist aber **kein Ziel dieses ADRs**:
er wäre ein Abgleich zweier Datenbestände mit allem, was daran hängt — Konflikte,
Reihenfolge, Teilausfälle — und der einzige Gewinn wäre Fernzugriff für Kunden, die schon
alles haben. Zwei saubere Formen sind billiger als eine Brücke dazwischen.

## Entscheidung 1a: In Form B gibt es keinen Schaltpfad

Das folgt aus ADR-0004: es gibt genau einen Codepfad zur Hardware,
`ActuationGateway.apply()` hinter der Safety Policy. Dieser Pfad steht bei den Treibern,
und die Treiber stehen bei der Hardware. Eine Schaltentscheidung über eine Internetleitung
zu schicken hieße, Safety-Entscheid und Aktor durch eine Strecke zu trennen, die ausfallen
kann — und zwar genau dann auszufallen, wenn eine Pumpe schon läuft. WP-079a hat gerade
erst gezeigt, was eine Pumpe ohne wirksame Abschaltung anrichtet.

**Kein Aktorpfad heisst: nicht vorhanden**, nicht ausgegraut und nicht „gerade nicht
erreichbar" — weder in der API noch in der Oberfläche. Empfehlungen (§55) entstehen wie
sonst und werden von einem Menschen von Hand umgesetzt.

Local First (ADR-0001) bleibt damit unangetastet, weil die Steuerung nie in die Cloud
gewandert ist: Form A läuft ohne Internet vollständig weiter. Form B verliert bei einem
Leitungsausfall die Aufzeichnung — sie hatte nie Steuerung.

## Entscheidung 1b: Form B hat heute keine Kamera, und das ist die grösste Lücke

**Geprüft am 2026-09-06:** der einzige echte Kameratreiber ist `drivers/camera_v4l2.py` —
eine USB-Kamera, die **physisch an einem Hub steckt**. Einen Netzwerkkamera-Treiber gibt es
nicht: kein ESP32-CAM, kein M5, kein HTTP-Schnappschuss. `drivers/` enthält sonst nur
`camera_simulation.py`.

Daraus folgt eine Reihe, die zusammenhängt und die man leicht übersieht:

1. Form B hat keine Kamera.
2. Ohne Kamera gibt es kein tägliches Referenzbild (§26).
3. Ohne Referenzbild gibt es keine Bildauswertung (ADR-0019).
4. Und die Bildauswertung ist nach Spec §77.3 **die grösste Funktion, die ohne Aktorzugriff
   nutzbar ist** — also genau die, die Form B tragen sollte.

**Ein Netzwerkkamera-Treiber ist damit keine Zutat, sondern die Bedingung, unter der Form B
ein Produkt ist** (WP-189). Solange er fehlt, ist Form B eine reine Messwertaufzeichnung.

**Das kehrt die Überlegung des Benutzers um:** ein lokaler Hub war nicht deshalb sinnvoll,
weil eine Netzwerkkamera fehlt — er ist heute die **einzige** Möglichkeit, überhaupt eine
Kamera zu haben. Erst mit WP-189 wird der lokale Hub für Kameras entbehrlich. Bis dahin ist
er es nicht.

**Das ist Spec §77.2, ernst genommen:** Wahrnehmung ist herstellerunabhängig, Schalten ist
es nicht. Form B erreicht jeden, der eine Steckdosenleiste eines fremden Herstellers
benutzt; sie kostet ihn nur die Steuerung, die wir ihm ohnehin nicht geben könnten.

## Entscheidung 2: Eine Instanz je Kunde, keine `tenant_id`

Jeder Kunde bekommt auf dem Server einen **eigenen, vollständigen Stack**: eigene
PostgreSQL/TimescaleDB, eigenes Backend, eigenes Frontend, eigener Mosquitto. Getrennt wird
durch Betriebssystem und Netzwerk, nicht durch Code. Ein Reverse Proxy (nginx, ADR-0017)
verteilt nach Hostname.

Verworfen: `tenant_id` auf jeder Tabelle mit einem gemeinsamen Stack.

**Der Grund ist nicht Bequemlichkeit, sondern `docs/REVIEW.md`.** Dort steht, dass die drei
schwersten Befunde des ganzen Repositories **alle drei in der Anmelde- und Rollenprüfung**
liegen, und dass sie daraus entstehen, dass die Prüfung an Pfad-Präfixen hängt (ADR-0022).
Eine Mandantengrenze im Code wäre eine zweite Grenze **auf** dieser ersten — sie wäre genau
so stark wie die schwächste Abfrage im Repository, und die schwächste Stelle ist bereits
benannt. Bei getrennten Instanzen trennt der Kernel, und ein vergessenes `WHERE tenant_id`
kann es nicht geben, weil es die Spalte nicht gibt.

Zweiter Grund: **ADR-0002 bleibt unangetastet.** Eine Datenbank je Kunde ist immer noch
*eine* Datenbank für relationale Daten und Time-Series — Hypertables, Continuous Aggregates
und Joins zwischen Messwerten und Grow-Konfiguration funktionieren unverändert. Bei einem
geteilten Stack müsste jede Retention- und Kompressionspolicy mandantenbewusst werden.

Dritter Grund: das Datenmodell ändert sich **nicht**. Es gibt keine Migration über 265
Dateien, keine Anpassung jeder Abfrage, und der bestehende Testbestand bleibt gültig.

### Der Preis, ausdrücklich benannt

- **RAM.** Grob **~1 GB je Kunde** (Postgres/Timescale, Backend, Frontend im
  Standalone-Build, Mosquitto). Auf `ubuntu-8gb-fsn1-1` sind das realistisch **3–4 Kunden**
  neben allem anderen. Das ist kein Modell, das auf Zuruf skaliert — es ist eines, das auf
  Bestellung skaliert (grössere Maschine, oder zweite Maschine).
- **Betrieb multipliziert sich.** Updates, Migrationen, Backups, Überwachung: alles je
  Instanz. Ohne Automatisierung ist bei fünf Kunden Schluss, nicht wegen der Maschine.
- **Kein kundenübergreifender Blick.** Eine Auswertung „alle Kunden" gibt es nicht und
  kann es nicht geben, ohne die Trennung wieder aufzuweichen.

### Wann das kippt

Der Umstieg auf echte Mandantenfähigkeit wird ein eigenes ADR, und die Bedingung dafür
steht hier, damit sie nicht im Gefühl entschieden wird:

1. Die Befunde aus `REVIEW.md` zur Anmelde- und Rollenprüfung sind erledigt, und
2. die Zahl der Kunden übersteigt, was eine Maschine je 1 GB tragen kann, **und** die
   Betriebsautomatisierung ist teurer als die Umstellung.

**Beides muss zutreffen.** Punkt 1 allein ist kein Grund umzustellen; Punkt 2 ohne Punkt 1
wäre fahrlässig.

## Entscheidung 3: Die Sicherheitsbasis ist Vorbedingung, nicht Ausbaustufe

Der heutige Stand ist für ein Heimnetz gebaut und dort begründet — am offenen Internet ist
er es nicht:

| Heute | Wo es steht |
|-------|-------------|
| `require_auth = false` — jeder darf schalten und flashen | `core/config.py`, WP-180 schliesst die Änderung ausdrücklich aus |
| `MOTHERPLANT_REQUIRE_NODE_TOKEN = false` | ADR-0008 |
| MQTT-Broker erlaubt anonyme Verbindungen | ADR-0008, „Grenzen"; WP-038b offen |
| TLS mit eigener CA, kein ACME | ADR-0017, Prämisse „kein öffentlicher Domainname" |
| `BIND_ADDRESS = 0.0.0.0` | WP-180 |

**Kein Kunde geht auf diesen Server, bevor WP-183 abgeschlossen ist.** Das ist der Sinn
dieser Reihenfolge: die offenen Standardwerte sind alle einzeln gut begründet — jeder
davon ist mit der Annahme „Heimnetz" richtig und ohne sie falsch. Es genügt also nicht,
sie umzustellen; die Begründungen in ADR-0008 und ADR-0017 müssen mitgezogen werden, sonst
steht im Repo weiter die alte Prämisse.

**ADR-0017 bekommt eine Ergänzung, keine Ersetzung:** die eigene CA bleibt für den Hub im
Heimnetz richtig. Für die Cloud-Instanz kommt ACME/Let's-Encrypt daneben — genau der Fall,
den ADR-0017 im Abschnitt „Konsequenzen" als „eine eigene Entscheidung" vorgemerkt hat.

## Entscheidung 4: Node-Identität wird Pflicht, sobald ein Node ins Internet spricht

> **Nachtrag 2026-09-06 (ADR-0026):** Der **Transport** dieser Entscheidung gilt für Form B
> nicht mehr. Die Nodes senden dort über **HTTPS** (`POST /api/v1/measurements` mit
> `X-Node-Token`), nicht über MQTT — der Endpunkt samt Tokenprüfung und Rate Limit war
> bereits gebaut, während der MQTT-Weg WP-038b als ungebaute Vorbedingung hatte. **Der
> Grundsatz bleibt unangetastet:** Zugangsdaten je Node, nicht je Anlage. Er wird mit einem
> Token je Node erfüllt statt mit Broker-Zugangsdaten und ACL. Für **Form A** gilt dieser
> Abschnitt unverändert weiter.


Ein Node ohne Hub redet über eine öffentliche Leitung. Damit gilt:

- Zugangsdaten **je Node**, nicht je Anlage — sonst ist ein kompromittierter Node der
  Zugang zu allen.
- MQTT nur über TLS, Broker mit ACL auf den Topic-Präfix der Instanz.
- **Der Topic-Baum bekommt keine Mandanten-Ebene.** Weil jeder Kunde einen eigenen Broker
  hat, bleibt `grow/{grow}/…` aus `docs/MQTT.md` unverändert gültig — `grow/001` zweier
  Kunden kollidiert nicht, weil es zwei Broker sind. Das ist ein direkter Gewinn aus
  Entscheidung 2 und der Grund, warum `docs/MQTT.md` nicht angefasst werden muss.

**ADR-0024 kippt damit für die Form ohne Hub.** Dort steht: kein Portal, weil die Nodes
nackt gekauft werden und der Erstflash über den Hub des Kunden läuft. Ein Kunde ohne Hub
hat keinen Hub — er braucht einen anderen Weg, an Zugangsdaten und Firmware zu kommen. Das
ist in ADR-0024 bereits als der Fall vorgemerkt, der die Entscheidung kippt, und wird in
WP-186 entschieden, nicht hier.

## Entscheidung 5: Namen, Maschine, Nodes, KI-Anbieter (2026-09-06)

Vier Festlegungen des Benutzers, die den Rest der Kette bestimmen:

**Instanzen heissen `site-001.motherplant.io`, hochgezählt.** `grow` und `node` sind im
Datenmodell vergeben, `kunde`/`customer` benennt das Verhältnis statt der Sache, `tenant`
beschreibt etwas, das es hier ausdrücklich nicht gibt. Dreistellig mit führenden Nullen wie
die Grow-Nummer in `docs/MQTT.md`. Der Preis: die Adresse verrät Zahl und Reihenfolge der
Kunden — vertretbar, weil daraus niemand Zugriff gewinnt. **Der Name ändert sich nie**; ein
sprechender Kundenname käme als CNAME daneben.

**Die Kundeninstanzen bekommen eine eigene Maschine.** Bestellt wird sie nach der
Verbrauchsmessung aus WP-185, nicht davor.

**Keine vorgeflashten Nodes.** ADR-0024 bleibt damit gültig — und **das lässt eine Frage
offen, die dieses ADR nicht beantwortet**: ein Kunde in Form B hat keinen Hub, über den
ADR-0024 den Erstflash laufen lässt, und ein Backend im Rechenzentrum erreicht kein
`/dev/ttyUSB*`. Damit fehlen beide vorgesehenen Wege. Die Möglichkeiten stehen in WP-186;
die Entscheidung gehört dem Benutzer und ist keine Nebenwirkung dieses ADRs.

**Der KI-Anbieter bleibt eine Einstellung je Kunde in dessen eigener Instanz.** Das ist ein
Gewinn aus Entscheidung 2: es gibt keine zentrale Entscheidung darüber, wessen Daten wohin
gehen, weil es keine gemeinsame Konfiguration gibt.

## Konsequenzen

- Spec §77.4 („Keine Mandantenfähigkeit") ist überholt und verweist auf dieses ADR.
- `docs/CLOUD.md` beschreibt die Zieltopologie; dieses ADR beschreibt nur, warum sie so
  aussieht.
- WP-180 (Produktivbau ohne Quell-Mounts) ist **Vorbedingung für alles hier** — eine
  Instanz je Kunde aus dem Dev-Stack zu bauen hiesse, jedem Kunden einen `next dev` und
  einen Live-Mount auf ein Arbeitsverzeichnis zu geben.
- Form A bleibt das Produkt, das die Plattform vollständig kann. Form B ist ausdrücklich
  **weniger** — und das gehört in die Produktbeschreibung, nicht in eine Fussnote.
- `ARCHITECTURE.md` führt `LOCAL+CLOUD` weiter als Modus. Er wird nicht gebaut; die Tabelle
  dort bekommt einen Hinweis auf dieses ADR (WP-188).
- **WP-189 (Netzwerkkamera) ist die Bedingung, unter der Form B ein Produkt ist.**
