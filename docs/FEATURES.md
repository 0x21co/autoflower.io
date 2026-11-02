# Funktionsumfang und Entwicklungsstand

Ausführliche Beschreibung dessen, was AutoFlower kann und wo die Grenzen liegen. Der kurze
Überblick steht im [`README.md`](../README.md), der aktuelle Arbeitsstand in
[`STATUS.md`](STATUS.md).

## Regelkreis

**Der Regelkreis läuft:**

```
Messwert → Kennzahl → Regel → Safety Policy → Gerät → Audit-Eintrag
```

### Überwachung: stimmt es gerade?

Die Anlage muss die Geräte **nicht** steuern, um nützlich zu sein. Wer ein Komplettset
gekauft hat, hat die Regelung mitgekauft — Licht und Lüfter hängen dann am
Hersteller-Controller, und daran ändert keine Software etwas (Spec §77). Was jeder hat,
ist Wahrnehmung.

`/ueberwachung` beantwortet eine Frage: *stimmen die gemessenen Werte gerade?* Aktueller
Wert, Sollbereich und der Anteil der letzten 24 Stunden im Soll stehen gross und gemeinsam
in einer Karte. Auffällige Karten kommen zuerst; der 24-Stunden-Anteil ist keine Randnotiz.
Messzeitpunkt, Abweichung und Trend sind in lesbaren Messdetails aufklappbar. Fehlende
Sensoren, veraltete Messungen und fehlende Sollbereiche bleiben sichtbar und verhindern
eine pauschale Entwarnung. Die Einschätzung beschreibt gemessene Bedingungen, keine
vollständige Pflanzengesundheit.

Alarme gehen als lokale Meldung, per Webhook oder **per E-Mail**.

### AI-Modus: die Anlage hält die Phase selbst

Man sagt der Anlage, in welcher Wachstumsphase der Grow steht — und sie weiss ab da,
welche Werte gelten, und hält sie. Zwei Vorlagen sind mitgeliefert: neun Phasen von der
Keimung bis zur Fermentation für photoperiodische Sorten, sieben für Automatiksorten.
Die Zahlen sind recherchiert und in `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §9 belegt.

**Der Modus erzeugt Regeln, keine Schaltbefehle.** Aus Phase, Zielwerten und der
Rolle jedes Geräts entsteht ein Regelsatz, und der läuft über den Weg oben — es gibt
keinen zweiten Pfad zur Hardware. Was die Anlage tut, sind fünf lesbare Zeilen:

```
ai:exhaust:temperatur        PID auf das Phasenziel, invers
ai:exhaust:temperatur-nacht  Hysterese auf dem Nachtband, nur bei Licht aus
ai:exhaust:feuchte           Feuchte über Band → Abluft hoch, Priorität hoch
ai:circulation:grundlast     dauerhaft 40 %, Priorität niedrig
ai:light:plan                folgt dem Lichtplan der Phase
```

Geführt wird über die **VPD**: die Temperatur wird auf ihr Phasenziel geregelt, und
daraus das passende Feuchteband zurückgerechnet — geschnitten mit dem Band der Phase,
denn 70 % in der späten Blüte sind ein Schimmelrisiko, auch wenn die VPD rechnerisch
passt. Passt beides nicht zusammen, wird nicht geraten, sondern gemeldet.

Unterhalb von Autonomie-Level 3 läuft der Modus **trocken**: die Regeln sind vollständig
da und schalten nichts. Man sieht, was die Anlage täte, bevor man ihr die Geräte gibt.

**Bewässerung, CO₂-Dosierung, pH und EC regelt er nicht.** Sie werden überwacht. Die
Begründung steht in `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §6.4 — und der Modus sagt es beim
Einschalten, statt die Lücke zu verschweigen.

Fertig: Backend-Grundgerüst, Datenmodell mit TimescaleDB-Hypertables,
Telemetrie-Ingest mit Zeitreihen-API, Treiber-Abstraktion mit MQTT- und
Simulationstreiber, Device Registry, abgeleitete Kennzahlen (VPD, Trends,
Climate Stability Score), Rule Engine mit erzwungener Hysterese, PID-Regler,
Safety Policy Engine, Actuation Gateway und Audit Log — sowie der Simulationsmodus
mit physikalischem Growbox-Modell.

Dazu Alerting mit zwei Stufen, ein Audit Log mit Wirkungsmessung und eine Oberfläche
mit Dashboard, Verlaufsdiagramm, Timeline, Geräteschaltung, Automationsübersicht,
Alerts und Protokoll.

Eine Installation lässt sich vollständig über die Oberfläche einrichten
(http://localhost:3000/setup): Grow mit Zonen und Phasen, Sensoren, Geräte,
Sicherheitsgrenzen, Autonomie-Level. Die Gerätefelder entstehen aus dem
`config_schema` des jeweiligen Treibers — ein neuer Treiber bringt seine Felder mit.

Stetige Regelung ist da: ein PID-Regler nach Spec §20 mit Zielwert aus der laufenden
Phase. Im Simulator hält er die Temperatur mit 0,022 K mittlerer Abweichung gegen
0,394 K einer Schwellwertregel — gegenrechenbar mit
`run_scenario.py temperature_pid --compare temperature_threshold`.

Lichtpläne gehören zur Phase und fahren die Lampe über eine Rampe hoch und runter
(Spec §12). Die Uhrzeiten sind Ortszeit der Anlage — `MOTHERPLANT_TIMEZONE`; Zeitstempel
bleiben überall UTC.

`WS /api/v1/ws` liefert Benachrichtigungen in Echtzeit. Über den Socket geht **kein
Zustand** — den holt die Oberfläche wie bisher über REST; die Begründung steht in
[ADR-0007](adr/0007-realtime-notifications.md).

Die Oberfläche hängt am Echtzeit-Layer: eine Benachrichtigung löst ein sofortiges
Nachladen aus, gemessen 959 ms von der MQTT-Veröffentlichung bis zum Wert auf dem
Schirm. Der Verbindungszustand steht in jeder Ansicht — eine Ansicht, die
stillschweigend alte Werte zeigt, ist schlimmer als eine, die es sagt.

Nodes können sich mit einem Token ausweisen (`POST /api/v1/nodes/{id}/token`). Die
Prüfung läuft immer, die Pflicht ist einstellbar — Begründung in
[ADR-0008](adr/0008-node-tokens.md). **MQTT ist bewusst nicht geschützt:** der
Broker erlaubt anonyme Verbindungen, was für eine Box im Heimnetz vertretbar ist und in
einem Netz mit fremden Geräten nicht. `GET /health` weist darauf hin.

Notizen und **Bilder** hängen an der Timeline: eine Notiz ist ein Ereignis mit
`type: note`, ein Bild gehört dazu und erscheint daneben (Spec §16, §25, §26). Nur
manuelle Einträge lassen sich ändern — ein automatisches Ereignis ist der Beleg dafür,
was das System getan hat.

Bilder liegen als **Dateien in einem Volume**, nicht als Blobs in der Datenbank:
4–9 GB je Grow machen `pg_dump` sonst zu einer Sicherung, die niemand mehr macht
([ADR-0009](adr/0009-bildablage.md)). Die Datenbankzeile bleibt die Wahrheit
darüber, welche Bilder es gibt; `GET /api/v1/images/orphans` benennt Abweichungen,
statt zu behaupten, es könne keine geben. **Ein Backup umfasst darum zwei Dinge.**

Kameras nehmen selbst auf: `interval_minutes` für die Intervallaufnahme, `reference_hour`
für das tägliche Referenzbild in Ortszeit (Spec §26). **Eine Kamera ist eine Quelle und
kein Aktor** — eigener Treibervertrag, kein Weg durch das Actuation Gateway, keine Zeilen
im Audit Log. Wann zuletzt aufgenommen wurde, leitet sich aus der Bildtabelle ab: ein
Neustart nimmt darum nicht sofort wieder auf, und ein verpasstes Referenzbild wird
nachgeholt. Die Simulationskamera liefert Bilder ohne Hardware (§49), mit über die Tage
wachsender Canopy-Fläche.

Das **Timelapse** läuft auf `/bilder` im Browser: der Server schickt die Reihenfolge, die
Oberfläche spielt sie ab. Standardmässig nur die Referenzbilder — aus allen Aufnahmen
zeigt ein Timelapse vor allem das Licht an- und ausgehen. Dazu der Vergleich zweier Tage
in Tagesnummern („DAY 2 gegen DAY 13") und eine Galerie, weil Intervallaufnahmen sonst
nirgends auftauchen. Eine **Videodatei** gibt es, wenn ffmpeg installiert ist; es liegt
nicht im Image, weil es dessen Größe fast vervierfacht
([ADR-0010](adr/0010-timelapse.md)) — ohne ffmpeg sagt der Endpunkt das, statt einen
leeren Download zu liefern.

**Energie** steht auf dem Dashboard, in der Darstellung aus §39 — und **jede Zahl sagt,
woher sie kommt**: gemessen, aus der Nennleistung geschätzt, oder gar nicht erfasst. Der
dritte Fall ist der gefährlichste, weil eine Summe ohne ihn vollständig aussieht; die
betroffenen Geräte werden darum beim Namen genannt. Ohne gesetzten Strompreis gibt es
keine Kosten statt einer geratenen Zahl.

**Kosten** (§40) haben eine eigene Seite — und **zwei Summen, keine gemeinsame**: was ein
Grow verbraucht hat, und was die Anlage gekostet hat. Eine Lampe für 200 EUR läuft durch
viele Grows; sie dem Grow zuzuschlagen, in dem sie gekauft wurde, würde jeden Vergleich
zwischen Grows verzerren ([ADR-0011](adr/0011-kosten.md)). Strom lässt sich nicht
eintragen — er wird gerechnet.

Der **Grow-Report** (§41) steht auf dem Dashboard: Dauer, Energie, Wasser, Kosten,
Durchschnittswerte, Klimastabilität und Eingriffe je Akteur. Die Stabilität wird **je Phase
gegen deren Zielbereiche** gerechnet — eine einzige Zahl gegen die Ziele der aktuellen Phase
hätte ein Blütenziel auf Sämlingsdaten gelegt. Und was nicht gerechnet werden konnte, steht
darunter: „Water 0.0 L" würde behaupten, es sei nicht gegossen worden.

Der **Vergleich** (§42) stellt Grows nebeneinander — jede Mengenkennzahl absolut **und je
Tag**, weil ein kürzerer Grow weniger verbraucht, ohne sparsamer zu sein. Er markiert
**keinen Sieger**: aus einem Unterschied folgt keine Ursache, und was den Vergleich
einschränkt, steht darunter.

Ein Grow kann ein **Experiment** sein (§43): Frage, Baseline, Primary Metric. Auswertbar
sind nur Kennzahlen, die die Plattform messen kann — freier Text bleibt erlaubt und wird als
nicht messbar benannt. Und das Ergebnis sagt nie mehr, als die Daten tragen: **ein Lauf je
Bedingung ist ein Hinweis, kein Beweis**, ein Unterschied unter 5 % ist keiner.

**Plugins** (§60) melden sich an, statt im Kern aufgezählt zu werden — mitgeliefert über
das Paket `drivers/`, fremde über Entry-Points, also **ohne Änderung am Kern**.
`GET /api/v1/plugins` zeigt, was geladen ist und **was nicht geladen werden konnte**; ein
vollständiges Beispiel steht in [`examples/plugins/`](../examples/plugins/). Von den sechs
Arten aus §60 gibt es zwei — was fehlt, nennt derselbe Endpunkt mit Grund.

**Home Assistant** (§63) sieht Sensoren und Geräte über MQTT Discovery — ein Schaltbefehl
von dort nimmt denselben Weg wie ein Klick in der eigenen Oberfläche, über die Safety
Policy und das Actuation Gateway (ADR-0004), niemals direkt. Vorgegeben aus: keine
ungefragten Nachrichten auf dem eigenen Broker.

**Alle Daten gehören dem Benutzer** (§64), und dafür gibt es jetzt einen Knopf: jede Tabelle
eines Grows als **CSV oder NDJSON**, streamend — 2,3 Millionen Messwerte sprengen keinen
Speicher. Das **Manifest** sagt vorher, was drin ist und **was nicht** (Bilder liegen als
Dateien, Stromkosten sind gerechnet), und enthält den Grow-Report als festen Stand.

**Backups** (§65) macht die Anlage selbst — **zyklisch und standardmässig an**, denn ein
Backup, das jemand starten muss, ist auf einem Gerät ohne Betreuung keins. Ohne `pg_dump`,
weil das 85 MB im Image kostet und in einer Version käme, die nicht zum Server passt
([ADR-0012](adr/0012-backup.md)): Tabellen als NDJSON, Bilder als Dateien, **Schema aus
den Migrationen**.

`scripts/backup.sh` **spielt das Backup gleich zurück** — in eine Wegwerf-Datenbank, mit
Vergleich der Zeilen. Ein Backup, das nie zurückgespielt wurde, ist eine Vermutung; beim
ersten Lauf war es genau das. Und `GET /health` nennt das Alter des letzten Backups, weil ein
still ausgefallener Zeitplan genau wie ein laufender aussieht.

Ein **entferntes Ziel** gibt es zweifach: ein NAS ist ein Mount (`BACKUP_DIR`), S3 ein eigener,
schlanker Client mit AWS-Signierung über `httpx` — kein `boto3`, das kostet 32 MB für drei
gebrauchte HTTP-Methoden ([ADR-0016](adr/0016-s3-backup-ziel.md)). Nur **verschlüsselte**
Backups verlassen das Haus, ohne Ausnahme, und eine monatliche Kostenobergrenze ist Pflicht,
sobald ein Bucket konfiguriert ist — kein Vorgabewert, der eine Rechnung überraschen könnte.

Ein Grow lässt sich als **eine Datei** mitnehmen: ein ZIP mit Manifest, allen Tabellen und
den Bildern — über einen Strom gebaut, damit 9 GB Bilder keinen Speicher brauchen. **Parquet**
gibt es, wenn `pyarrow` installiert ist (197 MB im Image, darum optional wie ffmpeg); der
Knopf erscheint nur dann, und sonst sagt der Endpunkt warum. Der **Grow Report als PDF**
(§64) ist dagegen immer da — reportlab kostet nur 8,7 MB und ist darum Teil des Basis-Images,
kein optionales Nachinstallieren.

Die Anlage **bemerkt** Ungewöhnliches — alle vier Muster aus §29: eine Messgröße, die sich
schneller ändert als in diesem Grow üblich; zwei Sensoren derselben Größe, die
auseinanderlaufen; ein Gerät, das schaltet, ohne dass sich etwas ändert; ein Verbrauch, der
seit drei Tagen über dem üblichen liegt. Was „normal" ist, ist die Vorgeschichte **dieses**
Grows — mit Median und MAD gerechnet, damit eine einzige Spitze nicht definiert, was normal
ist. Jede Beobachtung trägt ihre Belege, damit jemand widersprechen kann.

Und sie **schlägt vor**, was zu tun ist (§55): „Abluft 15 Minuten vor Lights-Off hochfahren"
— mit der Beobachtung, aus der es folgt, dem erwarteten Ergebnis, dem Risiko und einem
gerechneten Vertrauenswert. Entschieden wird das von einem Menschen. Ab Autonomie-Level 3 (§3)
gibt es dafür einen Knopf:
freigeben schaltet über **denselben** Weg wie jeder Handgriff — Sicherheitsprüfung,
Geräteansteuerung, Protokoll —, und im Protokoll steht der Mensch als Verursacher, denn er hat
entschieden. Was dabei herauskam, misst die Anlage selbst: die Wirkungsmessung bewertet den
Eingriff, und daraus wird „hat geholfen" oder „hat nichts gebracht". Damit ist am Ende eines
Grows nachvollziehbar, wie gut die Vorschläge tatsächlich waren.

Ab Level 4 handelt die Anlage selbst — aber **nur bei Geräten, für die ein Bereich ausdrücklich
gesetzt ist**, und nur innerhalb davon. Was erst begrenzt werden müsste, tut sie nicht: begrenzt
schaltet es etwas anderes, als der Vorschlag sagt. Und eine Empfehlung, die niemand angesehen
hat, holt sie nicht nach — es gilt die Frist der Aktion. Im Protokoll steht dann `ai` als
Verursacher, und die Empfehlung sagt ausdrücklich, dass niemand zugestimmt hat.

Zwei Entscheidungen dabei sind wichtiger als die Schwellenwerte: ob ein Eingriff gewirkt hat,
**rechnet niemand zweimal** — der Detektor zählt, was die Wirkungsmessung am Audit Log schon
bewertet hat. Und ein Phasenbeginn im Vergleichszeitraum wird **genannt**, nicht
herausgerechnet: sonst wäre nach jedem Wechsel zwei Wochen Stille, genau in der Zeit, in der
sich am meisten ändert. Und **sie handelt nicht**: der Weg zur Aktion führt über Empfehlungen
und den Autonomie-Level.

Sie **sagt kurzfristig voraus**, wie Temperatur, Feuchte, CO2 und VPD in 15, 30 und 60
Minuten stehen — und wie gut sie das weiss. Der Maßstab ist „der Wert bleibt, wie er ist":
was diese Vorhersage nicht schlägt, hat nichts beigetragen, und die Antwort sagt in einer Zahl,
ob sie sie schlägt. Das Verfahren lebt vom **Glätten**, nicht vom Trend — den gemessenen
Anstieg linear fortzuschreiben ist auf jedem Horizont schlechter, weil er zum größten Teil
Sensorrauschen ist. Was mit dem Horizont wächst, ist deshalb nicht der Wert, sondern die
Fehlerspanne: 0,26 °C auf 15 Minuten, 0,71 °C auf eine Stunde.

Für die Nacht sagt sie etwas anderes, weil dort etwas anderes gilt: der Feuchtesprung nach
Lights-Off steht in keinem Trend der letzten zwanzig Minuten. Gerechnet wird mit der
Vorgeschichte **derselben Tageszeit** — „nach Lights-Off steigt die Luftfeuchtigkeit in diesem
Grow um +8,0 Prozentpunkte (± 0,7, 6 Nächte)". Und sie zeigt, was die Regeln bei der
prognostizierten Lage voraussichtlich tun, **ohne etwas zu schalten** — mit dem Hinweis, was
diese Vorschau nicht ist: die Kette der Eingriffe rechnet sie nicht fort, dafür gibt es die
Simulation.

Und sie **lernt, wie dieser konkrete Grow auf Geräte reagiert** (§50–§52): aus vier oder mehr
gemessenen Aktionen entsteht je Gerät und Messgrösse eine robuste Wirkung samt Streuung,
Unsicherheit, Stichprobenzahl und Zeitraum. `/digital-twin` zeigt aktuellen Zustand und diese
strukturierte Memory. Eine neue Aktion wird gegen die gelernte Erwartung bewertet; der PID
mischt sie vorsichtig als Feed-forward bei. Widersprechen sich Modell und konfigurierte
Regelrichtung, bleibt der statische PID unverändert. Geschaltet wird weiterhin nur über
Safety Policy und Actuation Gateway.

**Ein Grow Node darf nicht von der Cloud abhängen — und auch nicht vom Hub.** Fällt der
Raspberry Pi aus, aktiviert der ESP32-Node nach 60 Sekunden ohne Hub-Heartbeat selbst ein
Fallback-Profil (§36, §37): Abluft und Umluft auf 50 %, Licht folgt einem lokalen
Zeitplan, Bewässerung ist gesperrt. Die Zustandsmaschine dafür — plus der MQTT-Nutzlasten-Codec
aus `docs/MQTT.md` — ist bewusst getrennt von der WiFi-/MQTT-Anbindung (ADR-0014) und darum
ohne jede Zielhardware nativ testbar: `firmware/esp32/core/`, 25 Tests im Gate-Check. Die
Hardware-Anbindung (WiFi, MQTT-TLS, GPIO/PWM/0–10 V, Hardware-Watchdog) ist gebaut und der
PlatformIO-Build für `esp32dev` gemessen — Flash 60,8 %, RAM 13,8 % —, ein Betrieb an echter
Zielhardware bleibt offen, bis F-004 sie benennt.

**Firmware-Updates werden signiert ausgerollt, nicht blind nachgeladen** (§59, ADR-0018): ein
Release wird beim Registrieren mit ECDSA (P-256) signiert (`scripts/firmware_key.sh` erzeugt
das Schlüsselpaar), `POST /nodes/{id}/ota` stösst es per MQTT an, und der Node prüft die
Signatur, bevor er auch nur ein Byte der Datei lädt — eine falsche oder umgeleitete Bezugsadresse
kann höchstens verworfene Bytes liefern, nie eine akzeptierte Fälschung. Ein Fehlschlag während
des Updates (ungültige Signatur, abgebrochener Download, falsche Prüfsumme) lässt die laufende
Firmware unangetastet.

**Wer die Anlage nicht allein bedient**, kann eine Anmeldung einschalten (§57): lokale
Benutzer mit vier Rollen, Passwörter mit PBKDF2, Sitzungen, die sich **sofort** zurückziehen
lassen. Vorgegeben ist sie **aus** — eine erzwungene Anmeldung an einem Gerät im eigenen Netz
endet mit einem Passwort auf einem Zettel am Zelt. Ein falsches Sitzungstoken wird trotzdem
immer abgelehnt, und `/health` sagt, ob die Anlage geschützt läuft: der gefährlichste Fall ist
nicht eine offene Anlage, sondern eine, die man für geschlossen hält.

**Version 0.1 (MVP nach Spec §66) ist vollständig, 0.2 (§67) ebenfalls** — VPD, Phasen,
Profile, PID, Energie, Kosten, Kamera, Timelapse, Multi-Zone, erweiterte Regeln, Plugin-System,
Export und Backup stehen. Version 0.3 (§68) ist vollständig; von 0.4 (§69) sind Prognose,
grow-spezifischer Digital Twin und Adaptive Control gebaut — mitsamt Prognoseband im Verlauf
und Fehlerspanne auf dem Dashboard — und §55 schlägt daraus Handlungen vor (die gewichtete
Mehrzieloptimierung aus §53 wurde nach Fertigstellung auf ausdrücklichen Benutzerwunsch
wieder vollständig entfernt, WP-108);
alle sechs Autonomie-Level (§3) stehen —
bis zu einer Anlage, die innerhalb ausdrücklich erlaubter Bereiche selbst handelt. Dazu die
lokale Anmeldung (§57, §58) mit Rollen, Anmeldemaske und Benutzerverwaltung, und eine
Aufbewahrungsregel für Bilder, die vorgegeben nichts löscht, und Zustellkanäle für Alarme, die
sich als Plugin anmelden — mit einem Knopf, der eine Probemeldung schickt, denn ein Zustellweg,
der nie ausprobiert wurde, ist eine Vermutung. Der MQTT-Broker lässt sich mit Zugangsdaten
schliessen und **über TLS betreiben** — ein Skript erzeugt eine eigene kleine CA, und der
Broker nimmt den verschlüsselten Port *zusätzlich* an, nicht anstelle: ein Node, der die CA
noch nicht kennt, würde sonst verstummen, und eine Anlage, deren Nodes schweigen, sieht aus
wie eine kaputte. **Dieselbe CA trägt auch die Oberfläche** — ein opt-in nginx-Dienst
(`docker compose --profile tls up proxy`, [ADR-0017](adr/0017-tls-oberflaeche.md))
terminiert TLS davor; Caddys automatisches Internet-HTTPS wäre für eine Anlage ohne
öffentliche Domain unerwünschtes Standardverhalten gewesen. **Backups lassen sich
verschlüsseln** — mit einem öffentlichen Schlüssel, dessen privater Teil woanders liegt, oder
mit einer Passphrase; die Anlage sagt bei jedem Backup, welche der beiden gilt, und was sie
damit prüfen kann und was nicht. Ein **entferntes Ziel** (S3, [ADR-0016](adr/0016-s3-backup-ziel.md))
nimmt nur verschlüsselte Backups an, mit einer Pflicht-Kostenobergrenze je Monat.

Der jeweils aktuelle Stand steht **immer** in [`docs/STATUS.md`](STATUS.md).
