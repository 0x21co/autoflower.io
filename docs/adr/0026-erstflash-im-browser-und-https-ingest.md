# ADR-0026 — Erstflash im Browser, Messwerte über HTTPS

**Datum:** 2026-09-06 · **Status:** akzeptiert · **Spec:** §6, §45, §49, §58, §77.2
· **WP:** 186a–d · **Entschieden vom Benutzer am 2026-09-06**

## Kontext

ADR-0025 hat Form B beschlossen: der Node hängt im WLAN des Kunden und spricht über eine
öffentliche Leitung mit seiner Instanz. Zwei Fragen sind dort offen geblieben, und WP-186
hat sie nicht beantwortet, sondern nur die Möglichkeiten aufgeschrieben.

**Frage 1 — wie kommt ein Node an Firmware und Zugangsdaten?** ADR-0024 lässt den
Erstflash über den Hub des Kunden laufen. **Ein Kunde in Form B hat keinen Hub.** Der
Einrichtungsassistent (WP-166) läuft im Browser gegen das Backend, und das Backend greift
über `drivers/esp32_serial.py` auf `/dev/ttyUSB*` zu — ein Backend im Rechenzentrum hat
keine USB-Buchse. Damit fehlen **beide** Wege, die es gibt, und vorgeflashte Nodes soll es
nicht geben (ADR-0025, Entscheidung 5).

**Frage 2 — worüber sendet der Node?** ADR-0025 Entscheidung 4 legt MQTT über TLS mit
Zugangsdaten je Node und Broker-ACL fest. Vorbedingung dafür ist WP-038b, und das ist seit
ADR-0008 offen.

Am 2026-09-06 ist auf `<VPS-IP>` die erste Kundeninstanz in Betrieb gegangen (WP-190).
Dabei sind drei Dinge sichtbar geworden, die diese Entscheidung tragen:

* **Der HTTPS-Ingest ist längst gebaut.** `POST /api/v1/measurements` nimmt einen Stapel
  entgegen, prüft `X-Node-Token` (ADR-0008), antwortet mit 202 und einer Bilanz statt mit
  einem Fehler, und begrenzt auf `MOTHERPLANT_INGEST_MAX_PER_MINUTE` Werte je Minute und
  Node (WP-183b, 429 darüber).
* **Der MQTT-Weg war auf der Kundenmaschine tot** und niemandem fiel es auf: der einzige
  veröffentlichte Port jeder Instanz ist 8883, der TLS-Listener schaltet sich nur mit
  vorhandenen Zertifikaten ein, und die erzeugt auf einer Cloud-Maschine kein Skript.
  `instance.sh pruefen` meldete die ganze Zeit grün, weil es nur HTTP prüft.
* **Die Haus-CA ist eine für alle Instanzen** (Mount `../certs` ist nicht instanzbezogen).
  Mit dem zweiten Kunden teilen sich zwei Kunden ein Serverzertifikat.

## Entscheidung 1: Der Erstflash läuft im Browser über Web Serial

Der Kunde öffnet die Einrichtung **seiner eigenen Instanz**, steckt den Node an sein
Notebook und flasht aus dem Browser. **Vorausgesetzt wird ein Notebook** — ausdrücklich
festgelegt vom Benutzer am 2026-09-06, und damit ist die Einschränkung von
`navigator.serial` (Chromium, nur über HTTPS) eine bekannte Bedingung und kein Mangel.

**Was dabei nicht passiert, ist der Punkt:** der ganze Einrichtungsablauf entsteht **nicht**
ein zweites Mal in TypeScript.

1. **Geflasht wird das Factory-Image**, das es schon gibt
   (`GET /api/v1/firmware/releases/{id}/factory`). Für jeden Kunden dasselbe, **ohne
   Geheimnis darin**. Das ist ein Byte-Schreibvorgang, keine Fachlogik.
2. **Konfiguriert wird über dieselbe serielle Textschnittstelle**, die seit WP-176/177 an
   echter Hardware belegt ist: `LIST`, `SET <key> <wert>`, `UNSET`, `CHECK`, `SAVE`, dann
   Neustart und MAC lesen. Der Browser ist ein zweiter **Transport**, kein zweiter Ablauf.
3. **Die Grammatik steht an einer Stelle** — Präfix, Marker, Quittungsverben, Fristen,
   Zeilengrenze — in `backend/devices/node_protocol.py`, aus der die TypeScript-Fassung
   erzeugt und mit ihr verglichen wird (`scripts/node_protocol_check.py`, in `check.sh`).
4. **Die Reihenfolge bleibt Code, in beiden Abspielern**, und wird von einem
   **aufgezeichneten Gespräch** zusammengehalten
   (`backend/tests/fixtures/node_setup_conversation.json`), das beide Zeile für Zeile führen
   müssen.

Die Punkte 3 und 4 sind die Antwort auf den Einwand in WP-186 („zwei Fassungen desselben
Ablaufs, und nichts hält sie gleich"). Er wiegt, weil das Repository diese Schuld schon
einmal eingegangen ist: die Pin-Prüfung steht in C++ **und** in Python, und
`drivers/esp32_simulation.py` hält im Kopf fest, dass nichts erzwingt, dass sie gleich
bleiben.

> **Korrigiert am 2026-09-06, noch am Tag der Entscheidung.** Hier stand zuerst „die
> Reihenfolge steht als Daten an einer Stelle". **Das war der schlechtere Entwurf.** Der
> Ablauf ist `SET`* → `CHECK` → `SAVE`, ausser bei Widersprüchen, mit Aufräumen der Leitung
> vor jedem Befehl und einer Quittungsprüfung — das ist Kontrollfluss, nicht Konfiguration.
> Als Datei wäre es konfigurierbare Fachlogik und damit untestbare Fachlogik: ein Ablauf,
> der aus einer Datei kommt, hat keinen Ort mehr, an dem man ihn liest. Geteilt wird die
> Grammatik (Punkt 3); die Reihenfolge hält ein Golden-Test zusammen (Punkt 4), und der
> prüft Verhalten statt Implementierung.

### Verworfen

**a. Ein kleines Werkzeug beim Kunden.** Eine zweite auszuliefernde Software mit eigener
Signierung, eigenem Update-Weg und drei Betriebssystemen — für einen Vorgang von einer
Minute je Node. Die teuerste Möglichkeit je Benutzung, und sie hat den längsten
Rattenschwanz: wer signiert, wer aktualisiert, wer stützt sie auf einem macOS von 2019.

**b. SoftAP und Portal am Node.** Wäre der eleganteste Weg — kein Kabel, kein Browser-API,
und WLAN-Daten wandern nie durch einen fremden Prozess. **Gibt es in der Firmware heute
nicht** (geprüft am 2026-09-06: kein `softAP`, kein Captive Portal). Es wäre neue Firmware
in genau dem Bereich, in dem die Kopffreiheit knapp ist: 76,9 % belegt, zwei
App-Partitionen à 1,31 MB, und OTA braucht beide. Bleibt als Möglichkeit, wenn Web Serial
sich als zu sperrig erweist — dann als eigenes ADR, nicht nebenbei.

**c. Form B setzt einen Hub für die Einrichtung voraus.** Ehrlich, und widerspricht dem
Sinn von Form B: dann liefern wir Hardware aus, besitzen sie und stützen sie.

## Entscheidung 2: In Form B senden die Nodes über HTTPS, nicht über MQTT

`POST /api/v1/measurements` mit `X-Node-Token`. **Das kehrt Entscheidung 4 aus ADR-0025 für
Form B um**; für Form A bleibt MQTT unverändert der Weg (`docs/MQTT.md` wird nicht
angefasst).

**Warum:**

* **Der Endpunkt und seine Grenzen existieren.** Tokenprüfung je Node, Rate Limit je Node
  hinter der Prüfung, Teilannahme mit Bilanz. Nichts davon muss gebaut werden.
* **WP-038b entfällt für Form B.** Zugangsdaten je Node und eine Broker-ACL sind die
  genannte Vorbedingung des MQTT-Wegs und ungebaut. Akzeptanzpunkt 2 von WP-186 („die
  Zugangsdaten eines Nodes geben keinen Zugriff auf einen anderen") ist mit HTTPS trivial
  erfüllt: es gibt keine Topics, und ein Token gehört einem Node.
* **Alles über 443.** Kein Port ab 8883 je Instanz, keine Firewall-Zeile je Kunde, keine
  Portliste, die mit der Kundenzahl wächst.
* **Kein Vertrauensanker, den wir verteilen müssen.** Der Node vertraut dem öffentlichen
  Let's-Encrypt-Root, nicht unserer Haus-CA. Damit fällt der Fund aus WP-190 weg, dass eine
  CA für alle Instanzen gilt — und mit ihm die Frage, was passiert, wenn ein Kunde sie hat.
* **Die Firmware linkt HTTPS bereits** (`firmware/esp32/src/ota.cpp` für OTA). Der Sender
  kommt nicht zu einem TLS-freien Gerät dazu.

**Der Preis, ausdrücklich:**

* **Zwei Ingest-Wege**, MQTT für Form A und HTTPS für Form B. Die Treibergrenze dafür
  besteht, aber es sind zwei Wege zu prüfen, und der zweite muss in den Simulation Driver
  (§49).
* **Der Node braucht eine Uhr.** Bei einem Stapel mit eigenen Zeitstempeln zählt seine
  Zeit, nicht die Empfangszeit. **Ein Node ohne NTP liefert Unsinn, der wie eine Messung
  aussieht** — das ist Punkt 4 aus WP-186 und wird durch diese Entscheidung dringender,
  nicht kleiner.
* **HTTP hat keine Zustellzusage wie ein Broker mit QoS.** Wiederholt wird darum am Node.
  Was dabei **nicht** nötig ist, steht unten in der Korrektur.

> **Korrigiert am 2026-09-06, beim Bauen von WP-186a.** Hier stand, ein Stapel brauche einen
> **Idempotenzschlüssel**, sonst erzeuge der erste Wackler Doppelwerte. **Das war falsch, und
> zwar weil ich das Datenmodell nicht gelesen hatte.** `Measurement` hat den
> Primärschlüssel `(time, sensor_id)`, und `sensors/ingest.py` schreibt mit
> `ON CONFLICT DO UPDATE` — ein erneut geschickter Stapel überschreibt sich selbst. Der
> Kommentar dort nennt sogar den Grund: „MQTT liefert at-least-once."
>
> **Die Eindeutigkeit steckt schon im Datenmodell**, also braucht der Node keinen zweiten
> Schlüssel daneben. **Eine Bedingung bleibt und wird dadurch wichtiger:** der Node muss
> **seinen eigenen Zeitstempel mitschicken**. Ohne ihn setzt der Server `now()` ein, und
> derselbe Wert bekommt bei jeder Wiederholung eine neue Zeit — dann sind es doch Dubletten,
> nur mit anderem Namen. Das ist Punkt 4 von WP-186 („Zeit"), und es ist die eigentliche
> Anforderung.

## Konsequenzen

* **ADR-0025 Entscheidung 4 gilt für Form B nicht mehr.** Sie bleibt für Form A stehen; die
  Begründung dort ist weiterhin lesenswert, weil sie den Preis benennt.
* **ADR-0024 bleibt gültig und bekommt seinen dritten Weg.** „Kein Portal, weil der
  Erstflash über den Hub läuft" wird zu „über den Hub **oder** über den Browser des
  Kunden". Vorgeflashte Nodes gibt es weiterhin nicht — das Factory-Image ist für alle
  gleich und enthält kein Geheimnis.
* **WP-186 wird geschnitten** (186a–d). Der Transport ist ohne Hardware prüfbar und kommt
  zuerst; der Browser-Teil braucht ein Board am Kabel und gehört auf den Hub.
* **`docs/CLOUD.md` verliert den MQTT-Port aus der Firewall-Liste**, sobald Form B nicht
  mehr über 8883 spricht. Solange eine Instanz beides anbietet, bleibt er.
* **`instance.sh pruefen` prüft weiterhin nur HTTP** — und das ist ab jetzt richtig, weil
  HTTP der Weg der Nodes ist. Vorher war es eine Lücke (WP-192).
* **Die Einschränkung gehört in die Produktbeschreibung, nicht in eine Fussnote:** die
  Einrichtung eines Nodes braucht ein Notebook mit Chromium-Browser. Ein Kunde mit nur
  einem Telefon kann sie nicht durchführen.
