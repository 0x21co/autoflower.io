# AutoFlower — Benutzerhandbuch

Dieses Handbuch richtet sich an den **Betreiber der Anlage** — nicht an Entwickler. Es setzt
kein Wissen über den Programmcode voraus, nur die Bereitschaft, ein paar Befehle in einem
Terminal einzutippen. Technische Begriffe (Docker, MQTT, TLS, Broker …) werden bei ihrem
ersten Auftauchen kurz erklärt.

Wer stattdessen am Code arbeiten will, findet die Entwicklerdokumentation in
[`docs/DEVELOPMENT.md`](DEVELOPMENT.md) und die Architekturentscheidungen in
[`docs/adr/`](adr/).

**Aufbau dieses Handbuchs:**

- **Teil A — Installation und Inbetriebnahme:** alles von „noch nichts installiert" bis
  „läuft dauerhaft und ist abgesichert", Schritt für Schritt.
- **Teil B — Oberflächen-Referenz:** jede Seite der Weboberfläche einzeln, mit jedem Feld,
  jedem Knopf und jeder Fehlermeldung erklärt.

**Direkt zur Anleitung:** [Grow umbenennen, löschen und Sensoren weiterverwenden](#grows-loeschen).

---

# Teil A — Installation und Inbetriebnahme

## A.0 Zwei Formen — und welche Sie haben

Es gibt AutoFlower in **zwei Formen**. Welche Sie haben, entscheidet, was die Anlage
kann — und der Unterschied ist grösser als eine Ausstattungsliste.

|  | **Sie haben einen Hub** | **Sie haben nur Sensoren** |
|---|---|---|
| Wo die Software läuft | bei Ihnen, auf einem kleinen Rechner | auf unserem Server |
| Ohne Internet | **läuft vollständig weiter** | nichts |
| Geräte schalten (Licht, Abluft, Pumpe) | **ja** | **nein** |
| Kamera | ja | **noch nicht** |
| Was Sie einrichten müssen | den Rechner einmal aufsetzen (Teil A) | nichts — Sie melden sich an |

**Wenn Sie keinen Hub haben, schaltet die Anlage nichts.** Das ist keine Einstellung, die
man umlegen kann, und keine Funktion, die später nachkommt: Sie werden in der Oberfläche
keinen Knopf dafür finden. Der Grund ist Sicherheit, und er lässt sich in einem Satz sagen:
**die Entscheidung, eine Pumpe abzuschalten, darf nicht über eine Leitung laufen, die
ausfallen kann — schon gar nicht, während die Pumpe läuft.** Darum sitzt sie dort, wo auch
die Pumpe hängt.

Was die Anlage ohne Hub sehr wohl tut: messen, aufzeichnen, Zusammenhänge erkennen, warnen
und **Vorschläge machen**. Sie sagt Ihnen, dass gegossen werden sollte. Giessen müssen Sie
selbst.

**Der Rest von Teil A gilt für die erste Form.** Wenn Sie nur Sensoren haben, überspringen
Sie ihn: Sie bekommen eine Adresse und einen Zugang, und es gibt nichts zu installieren.

## A.1 Was ist AutoFlower

AutoFlower ist ein **Grow Operating System**: eine Software, die Sensoren (Temperatur,
Feuchte, CO₂ …) und Geräte (Abluft, Licht, Bewässerung …) einer Anlage zusammenführt,
Messwerte dauerhaft speichert, Zusammenhänge erkennt, Vorschläge macht und — wenn man es
erlaubt — innerhalb fest gesetzter Sicherheitsgrenzen selbst gegensteuert. Jede automatische
Aktion wird mit einer Begründung protokolliert.

Wichtigste Eigenschaft für den Betrieb zuhause: **Local First.** Die Kernfunktion läuft
vollständig auf dem eigenen Rechner im eigenen Netz, ohne Internet und ohne Cloud-Zwang.
Fällt die Internetverbindung aus, läuft die Anlage unverändert weiter.

## A.2 Voraussetzungen

**Hardware**

- Ein Rechner, der dauerhaft laufen kann — ein eigener PC, ein NUC, oder ein
  **Raspberry Pi 4/5** (die vom Projekt genannte Referenz-Hardware). Sowohl 64-Bit-PC-Prozessoren
  als auch die ARM-Prozessoren des Raspberry Pi werden unterstützt.
- Für einen echten Sensor/Aktor-Knoten (später, Abschnitt A.7): ein **ESP32**-Mikrocontroller,
  optional ein DHT22-Temperatur/Feuchte-Sensor und Aktoren (Relais, PWM- oder 0–10-V-Ausgänge
  für Lüfter, Licht, Pumpen).
- Ausreichend freien Speicherplatz. Kamerabilder wachsen schnell — bei regelmässigen
  Intervallaufnahmen kommen pro Grow-Durchlauf mehrere Gigabyte zusammen, dazu die Backups.

**Software**

- **Docker** (mit Docker Compose). Das ist die **einzige** Voraussetzung auf dem Rechner —
  die eigentliche Anwendung läuft komplett in abgeschotteten „Containern", man muss also
  weder Python noch Node.js noch eine Datenbank selbst installieren.
- Ein Terminal, um Befehle einzutippen.
- Optional `git`, um das Projekt herunterzuladen (alternativ: Download als ZIP-Datei).
- Optional `curl`, um später direkt mit der Programmierschnittstelle (API) zu sprechen — für
  ein paar Einrichtungsschritte praktisch, aber nicht zwingend, da fast alles auch über die
  Weboberfläche geht.

**Netzwerk**

- Der Hub-Rechner, alle Sensor-Knoten und die Geräte, mit denen man die Oberfläche aufruft
  (Laptop, Handy, Tablet), sollten im selben **Heimnetz** (WLAN/LAN) hängen.
- In der Grundeinstellung ist der Nachrichten-Vermittler für Sensoren (MQTT-Broker, siehe
  A.6.2) offen für jedes Gerät im selben Netz erreichbar — für ein reines Heimnetz vertretbar,
  nicht für ein Netz mit fremden oder nicht vertrauenswürdigen Geräten.

## A.3 Herunterladen und vorbereiten

```bash
git clone git@github.com:0x21co/autoflower.io.git
cd AutoFlower
```

Das Verzeichnis heisst wie das Repository, also `AutoFlower` — nicht wie der
Projektname in älteren Notizen. Wer über HTTPS statt SSH klont, nimmt
`https://github.com/0x21co/autoflower.io.git`; das Verzeichnis heisst in beiden Fällen
gleich.

(Alternativ: als ZIP-Datei herunterladen und entpacken.)

Die Konfigurationsvorlage kopieren — das ist die Datei, in der später alle eigenen
Einstellungen stehen:

```bash
cp .env.example .env
```

Diese `.env`-Datei enthält später auch Passwörter und bleibt deshalb bewusst **nur auf dem
eigenen Rechner** — sie gehört nirgendwo hochgeladen oder geteilt.

## A.4 Erster Start

Aus dem Hauptverzeichnis des heruntergeladenen Projekts:

```bash
docker compose -f docker/docker-compose.yml up
```

Das lädt bzw. baut alle nötigen Bausteine (Datenbank, Nachrichten-Vermittler, Backend,
Oberfläche) und startet sie. Ohne jede weitere Einstellung läuft die Anlage sofort im
**Simulationsmodus** — es wird keine echte Hardware gebraucht, ein eingebautes physikalisches
Modell erzeugt selbst plausible Messwerte. Das ist der einfachste Weg, sich die Oberfläche
zunächst ohne echte Sensoren anzusehen.

Für den Dauerbetrieb im Hintergrund (ohne offenes Terminal):

```bash
docker compose -f docker/docker-compose.yml up -d
```

**Empfehlenswerte Anpassungen in der `.env` schon vor dem ersten „richtigen" Start:**

- `POSTGRES_PASSWORD=change-me` → durch ein eigenes Passwort ersetzen.
- `MOTHERPLANT_TIMEZONE=UTC` → auf die eigene Zeitzone setzen, z. B. `Europe/Berlin`. Das ist
  wichtig, weil Lichtpläne und zeitgesteuerte Regeln **Ortszeit** meinen — in UTC belassen,
  liefe ein Lichtplan im mitteleuropäischen Sommer zwei Stunden falsch.

Alles andere (MQTT-Passwort, Verschlüsselung, Login, Backup-Ziel, KI-Anbindung) ist für den
ersten Start unwichtig und wird in den folgenden Abschnitten behandelt.

**Datenbank einrichten** (in einem zweiten Terminal, während der Stack läuft):

```bash
docker compose -f docker/docker-compose.yml exec backend python -m core.seed
```

Das **Schema** legt der Backend-Container beim Start selbst an (`alembic upgrade head` im
Startpunkt, ADR-0023). Nur die Stammdaten kommen von Hand — sie sind Inhalt, kein Schema.

Der erste Befehl richtet das Datenbankschema ein bzw. bringt es auf den aktuellen Stand —
das ist **kein optionaler Schritt**. Ohne ihn läuft das Backend zwar an, aber jeder Aufruf,
der die Datenbank braucht, scheitert mit einer klaren Fehlermeldung, die genau auf diesen
Befehl verweist. Der zweite Befehl legt die mitgelieferten Sensor-Typen (Temperatur, Feuchte,
CO₂ …) an; er lässt sich gefahrlos mehrfach ausführen, ohne Duplikate zu erzeugen.

## A.5 Erster Aufruf der Oberfläche

| Adresse | Inhalt |
|---|---|
| http://localhost:3000 | Weboberfläche |
| http://localhost:3000/setup | Einstellungsseite (siehe Teil B) |
| http://localhost:8000/health | Systemzustand (Rohdaten) |
| http://localhost:8000/docs | Interaktive API-Dokumentation |

Ruft man `localhost:3000` auf einem anderen Gerät im selben Netz auf (Handy, Tablet), ersetzt
man `localhost` durch die Netzwerkadresse des Hub-Rechners, z. B. `http://192.168.1.50:3000`.

**Falls die Oberfläche über die Netzwerkadresse zwar erscheint, aber auf nichts reagiert**
(Knöpfe bleiben ausgegraut, obwohl Felder ausgefüllt sind; nichts lädt nach): Dann liefert der
Entwicklungs-Server seine JavaScript-Dateien nicht an diese Adresse aus. Übliche private
Netzbereiche (`192.168.x.x`, `10.x.x.x`, `172.16–31.x.x`) und Namen auf `.local` sind
vorgegeben und funktionieren ohne Zutun. Wird die Anlage unter einer anderen Adresse
aufgerufen — etwa einem festen Hostnamen aus dem eigenen DNS —, gehört diese in die `.env`:

```bash
MOTHERPLANT_DEV_ORIGINS=hub.meine-domain.example
```

Danach `docker compose -f docker/docker-compose.yml up -d --force-recreate frontend`. Die
zugehörige Meldung steht im Log des Containers
(`docker compose -f docker/docker-compose.yml logs frontend`) und beginnt mit
„Blocked cross-origin request" — in der Oberfläche selbst ist davon nichts zu sehen.

**Beim allerersten Aufruf gibt es noch keinen Grow.** Das ist normal — die Einrichtung
geschieht über die Seite `/setup` (ausführlich in Teil B beschrieben): dort werden ein Grow,
Sensoren, Geräte und Sicherheitsgrenzen angelegt.

**Wichtig zu wissen für den Erstkontakt:** Ein neu angelegter Grow steht auf
**Autonomie-Level 0 (nur Monitoring)**. Das bedeutet: Es wird nichts automatisch geschaltet,
selbst wenn Regeln existieren. Wenn also anfangs kein Gerät reagiert, ist das kein Fehler,
sondern Absicht — der Level muss auf der Einstellungsseite bewusst erhöht werden (Details in
Teil B, Abschnitt „Autonomie-Level", und die Level-Tabelle in A.9).

Um die Oberfläche gleich mit Beispieldaten zu sehen (z. B. um das Verlaufsdiagramm mit echten
Kurven zu testen), lässt sich ein Simulationsszenario einspielen:

```bash
docker compose -f docker/docker-compose.yml run --rm backend \
  python /simulations/run_scenario.py humidity_spike_after_lights_off --ingest
```

Danach im Verlauf (`/charts`) den Zeitraum „ganzer Grow" wählen.

## A.6 Absicherung

Grundhaltung des Projekts: **alle Schutzmechanismen sind in der Vorgabe ausgeschaltet.** Der
Grund: eine erzwungene Anmeldung oder Verschlüsselung, die eine frische Installation
unbenutzbar macht, endet in der Praxis mit einem Passwort auf einem Zettel neben dem
Growzelt. `GET /health` zeigt jederzeit ehrlich, was gerade aktiv ist und was nicht — der
gefährlichste Zustand ist nicht eine offene Anlage, sondern eine, die man fälschlich für
geschlossen hält.

**Empfehlung für einen reinen Heimanwender** (Anlage nur im eigenen, vertrauenswürdigen
Heimnetz, keine fremden Personen oder Geräte im selben Netz):

- **Login aktivieren**, sobald mehr als eine Person Zugriff hat, oder sobald die Anlage
  wichtig genug ist, dass eine versehentliche Fehlbedienung schmerzt (Abschnitt A.6.1).
- **MQTT-Passwort setzen** — geringer Aufwand, sinnvolle Grundabsicherung (Abschnitt A.6.2).
- **TLS (Verschlüsselung)** ist für die meisten reinen Heimanwender verzichtbar. Der Aufwand
  (eigene Zertifizierungsstelle, Verteilung an alle Geräte) lohnt sich vor allem, wenn das
  Netz auch fremde oder nicht vertrauenswürdige Geräte enthält (Abschnitt A.6.3).

### A.6.1 Login/Benutzerverwaltung

Ersten Benutzer anlegen (das geht ohne vorherige Anmeldung und macht diesen Benutzer
automatisch zum **Owner**, der obersten Rolle):

```bash
curl -X POST localhost:8000/api/v1/auth/users \
  -H 'content-type: application/json' \
  -d '{"name": "thomas", "password": "ein-langes-passwort"}'
```

Das lässt sich auch direkt über die Oberfläche erledigen — aber nur, **sobald Login aktiviert
ist** (`MOTHERPLANT_REQUIRE_AUTH=true`, siehe unten): erst dann zeigt die Startseite
automatisch die Anmeldemaske mit der Überschrift „Ersten Zugang anlegen" (siehe Teil B,
Abschnitt „Anmeldemaske"). In der Vorgabe (Login **aus**, siehe A.6) erscheint diese Maske
**nicht** — die Oberfläche ist dann ohne Anmeldung nutzbar, und ein erster Benutzer lässt
sich nur über den `curl`-Befehl oben oder später über `/setup` anlegen.

Anmeldepflicht dauerhaft erzwingen — in der `.env`:

```bash
MOTHERPLANT_REQUIRE_AUTH=true
```

Danach neu starten (`docker compose -f docker/docker-compose.yml up -d --force-recreate backend`).
Ohne diese Einstellung bleibt der Login **optional**: die Oberfläche funktioniert auch ohne
Anmeldung, ein angelegter Benutzer kann sich aber freiwillig anmelden.

Rollen, vom geringsten zum höchsten Recht:

| Rolle | Darf |
|---|---|
| `viewer` | nur ansehen |
| `operator` | zusätzlich Geräte schalten, Kosten/Notizen erfassen |
| `admin` | zusätzlich Grows/Sensoren/Geräte einrichten |
| `owner` | zusätzlich weitere Benutzer anlegen und verwalten |

Weitere Benutzer legt man über die Oberfläche unter `/setup` an, Reiter **System**, Karte
„Benutzer" (nur für Owner sichtbar) — siehe Teil B.

### A.6.2 MQTT-Passwort setzen (empfohlener Basisschritt)

In der `.env`:

```bash
MQTT_USERNAME=motherplant
MQTT_PASSWORD=ein-langes-passwort
```

Neu starten:

```bash
docker compose -f docker/docker-compose.yml up -d --force-recreate mqtt backend
```

Sobald ein Passwort gesetzt ist, verlangt der Broker (der Nachrichten-Vermittler zwischen
Sensoren/Geräten und dem Hub) Zugangsdaten und lehnt anonyme Verbindungen ab. Zu prüfen:

```bash
# Ohne Zugangsdaten — sollte mit "Connection Refused" abgelehnt werden
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_sub -h localhost -t 'test/#' -C 1 -W 3

# Mit Zugangsdaten — sollte funktionieren
docker compose -f docker/docker-compose.yml exec mqtt \
  mosquitto_pub -h localhost -u motherplant -P ein-langes-passwort -t test/x -m hallo
```

Wichtig: Ohne zusätzliche Verschlüsselung (TLS, siehe A.6.3) gehen diese Zugangsdaten im
Klartext über das Netz — besser als kein Passwort, aber kein Schutz gegen jemanden, der aktiv
im selben Netz mitliest.

### A.6.3 TLS (Verschlüsselung) — optional

TLS verschlüsselt die Netzwerkverbindung, sodass niemand im Netz mitlesen oder Daten
verfälschen kann. AutoFlower erzeugt dafür eine eigene, kleine Zertifizierungsstelle: einmal
verteilt, akzeptiert jedes Gerät danach automatisch jedes künftige Zertifikat der Anlage.

1. **Zertifikate erzeugen** — bei einer festen Adresse oder eigenem Namen im Netz gleich
   mitgeben:
   ```bash
   HOSTS="growbox.local,192.168.1.50" scripts/certs.sh
   ```
   Ergebnis liegt in `certs/` (bleibt lokal, wird nie ins Repository übertragen):
   `ca.crt` (auf Nodes und in den Zertifikatsspeicher von Browsern), `ca.key` (geheim, bleibt
   auf dem Hub), `server.crt`/`server.key` (für den Broker).
2. **`certs/ca.crt` verteilen** — auf jeden ESP32-Node (Abschnitt A.7) und in den
   Zertifikatsspeicher jedes Rechners/Browsers, mit dem man zugreifen will. **Erst danach
   weitermachen** — sonst „verstummen" Nodes nach der Umstellung, was wie ein Defekt aussieht,
   aber keiner ist.
3. **Broker neu starten:**
   ```bash
   docker compose -f docker/docker-compose.yml up -d --force-recreate mqtt
   ```
   Prüfen:
   ```bash
   docker compose -f docker/docker-compose.yml exec mqtt \
     mosquitto_pub -h localhost -p 8883 --cafile /mosquitto/tls/ca.crt -t test/tls -m hallo
   ```
4. **Hub auf TLS umstellen** (in der `.env`: `MQTT_TLS=1`, dann neu starten):
   ```bash
   docker compose -f docker/docker-compose.yml up -d --force-recreate backend
   ```
   `GET /health` zeigt danach bei der MQTT-Komponente den Zusatz „· TLS".

**TLS auch für die Weboberfläche** (optional, als zuschaltbares Compose-Profil, startet
standardmässig nicht mit):

```bash
docker compose -f docker/docker-compose.yml --profile tls up -d proxy
```

Aufruf danach über `https://<adresse>` (Portfreigabe `PROXY_TLS_PORT`, Vorgabe 443). Der
Browser warnt, solange `certs/ca.crt` nicht in seinem Zertifikatsspeicher eingetragen ist.

## A.7 Einen physischen ESP32-Knoten in Betrieb nehmen

Ein „Knoten" ist ein ESP32-Mikrocontroller mit der mitgelieferten Firmware, der Sensoren
ausliest und Geräte (Lüfter, Licht, Pumpen) schaltet.

**Es gibt zwei Wege, und für den Normalfall ist es der erste.**

| | Wer | Was gebraucht wird |
|---|---|---|
| **A.7 (dieser Abschnitt)** | jeder, der einen Knoten anschliessen will | ein USB-Kabel |
| **A.7b** | wer die Firmware selbst ändert | Repository, Docker, Kommandozeile |

### Der kurze Weg: über die Oberfläche

1. **Knoten anstecken.** USB-Kabel vom Knoten an den Rechner, auf dem diese Anlage läuft.
   Nicht an den Rechner, an dem du gerade sitzt — falls das zwei verschiedene sind.
2. **Oberfläche öffnen**, Seite **Firmware**, Bereich **„Neuen Knoten einrichten"**.
3. **Gerät wählen.** Der Knoten steht dort mit seinem Chip und seiner MAC-Adresse. Hängt nur
   einer dran, ist er schon ausgewählt. Steht nichts da: **„Neu suchen"**. Bleibt es leer,
   sagt der Hinweis darunter, woran es liegt — fast immer ein reines Ladekabel ohne
   Datenadern.
4. **Firmware schreiben.** Die passende Version ist vorausgewählt; angeboten wird nur, was zu
   diesem Gerät gehört. Der Balken zeigt den Fortschritt. Das dauert etwa eine Minute —
   **in dieser Zeit das Kabel nicht abziehen.**
5. **Beschreiben, was das für ein Knoten ist:** Kennung, Name, WLAN, die Adresse dieser
   Anlage im Netz, und welche Sensoren dranhängen. Dann **„Einrichten"**.
6. **Warten, bis er sich meldet.** Erst dann steht dort „Der Knoten hat sich bei der Anlage
   gemeldet. Das Kabel kann ab." Bis dahin darf es stecken bleiben.

**Danach nie wieder ans Kabel.** Name, Zone, Sensoren und Zielwerte werden später in der
Oberfläche eingestellt, Updates laufen über das WLAN.

**Drei Dinge, die schiefgehen können, und was sie bedeuten:**

- **„Nur 2,4 GHz."** Ein ESP32 sieht ein reines 5-GHz-Netz nicht. Wenn dein Router beide
  Bänder unter demselben Namen führt, genügt das meistens; sonst braucht es den Namen des
  2,4-GHz-Netzes.
- **Die Adresse dieser Anlage im Netz** ist die IP-Adresse des Rechners, auf dem sie läuft —
  so, wie ein Gerät im WLAN sie erreicht (z. B. `192.168.1.50`). Sie lässt sich nicht
  erraten: mit einer falschen Adresse sieht der Knoten richtig eingerichtet aus und meldet
  sich nie.
- **Der Feuchtesensor gehört an einen Anschluss zwischen GPIO 32 und 39.** An anderen misst
  er am Schreibtisch und schweigt im Betrieb. Der Knoten weist sie deshalb ab, statt sie
  anzunehmen.

**Zugabe, solange das Kabel steckt:** Ist ein Substratfeuchte-Sensor eingeschaltet, laufen
seine Rohwerte im Fenster mit, und zwei Knöpfe („An der Luft", „Im Wasser") gleichen ihn ab.
Vorher brauchte das eine Konsole und einen neuen Firmware-Bau.

### Eine Waage (Wägezelle) anschliessen

Die üblichen Bausätze bestehen aus **vier 50-kg-Zellen und einem HX711-Modul**. Zwei Dinge
sind dabei wichtig, und beide kosten Zeit, wenn man sie erst hinterher erfährt:

**Die vier Zellen gehören zusammen.** Es sind Halbbrücken — einzeln ist keine davon messbar.
Erst alle vier zusammen ergeben eine Waage, dann bis etwa 200 kg. Schliesst du eine einzelne
an, zeigt der Knoten einen Anschlagwert und sagt dir das auch:
„sind alle vier Halbbrücken zu einer Vollbrücke verschaltet?"

**Kabelfarben stehen hier bewusst nicht.** Sie unterscheiden sich zwischen Anbietern, und
eine Tabelle, die für deine Lieferung nicht stimmt, richtet mehr Schaden an als keine. Liegt
dem Bausatz eine kleine Kombinationsplatine bei, benutze deren Beschriftung — sie gilt für
genau diese Zellen.

**Der Anschluss am Knoten:** zwei Leitungen vom HX711 zum ESP32, „DOUT" und „SCK". Im
Assistenten trägst du beide Anschlussnummern ein; vorgeschlagen sind 32 und 26, die beiden
Kontakte am Grove-Stecker des M5Stack Atom Lite. **SCK muss ein Anschluss sein, der ausgeben
kann** — 34 bis 39 können das nicht, und der Knoten weist sie ab.

**Prüfen, bevor du kalibrierst.** Solange das Kabel steckt, laufen die Rohwerte im Fenster
mit. Drei Dinge müssen stimmen: der Wert liegt nicht am Anschlag, er ist ruhig, und er
**ändert sich deutlich, wenn du auf die Zellen drückst**. Stimmt eines nicht, ist eine Ader
vertauscht — weiterzumachen wäre vergeudete Zeit.

**Abgleichen** dann mit zwei Knöpfen: **„Leer tarieren"** bei leerer Waage, danach ein
Gegenstand mit bekanntem Gewicht darauf, das Gewicht eintragen und **„Gewicht liegt auf"**.
Bis beides gemacht ist, meldet der Knoten **nichts** — eine Zahl in Kilogramm sieht plausibel
aus, auch wenn sie es nicht ist.

**Was hier nicht steht, und mit Absicht:** wie du den Sensor ansteckst. Welche Stifte dein
Board hat, steht beim Hersteller — und ein falsch gestecktes Kabel fällt an den Messwerten
auf, die im selben Fenster mitlaufen, nicht an einem Bild in dieser Anleitung.

---

## A.7b Der Entwicklerweg: Firmware selbst bauen

**Nur nötig, wenn du die Firmware änderst.** Wer einen gekauften Knoten in Betrieb nimmt,
braucht diesen Abschnitt nicht — A.7 reicht.

Das Bauen läuft komplett in Docker; es muss nichts zusätzlich auf dem eigenen Rechner
installiert werden.

**Die beiden Kopfdateien unten sind nur noch eine Vorbelegung.** Was der Knoten tatsächlich
benutzt, steht in seinem eigenen Flash (NVS). Wer will, kann A.7b.1 bis A.7b.3 überspringen:
die Firmware baut auch ohne die beiden Dateien, und dasselbe Abbild passt dann auf jeden
Knoten.

### A.7b.1 Konfigurationsdateien vorbereiten (optional)

```bash
cd firmware/esp32
cp include/secrets.h.example include/secrets.h
cp include/node_config.h.example include/node_config.h
```

Beide Kopien enthalten gleich anschliessend Zugangsdaten bzw. Wiring-Informationen und werden
nie ins Repository übertragen.

### A.7b.2 `secrets.h` ausfüllen — WLAN und Broker-Zugangsdaten

| Eintrag | Bedeutung / Herkunft |
|---|---|
| `GM_WIFI_SSID` | Name des WLAN-Netzes |
| `GM_WIFI_PASSWORD` | WLAN-Passwort |
| `GM_MQTT_HOST` | Netzwerkadresse des Hub-Rechners, z. B. `192.168.1.50` |
| `GM_MQTT_PORT_PLAIN` | Vorgabe `1883` |
| `GM_MQTT_PORT_TLS` | Vorgabe `8883` |
| `GM_MQTT_USE_TLS` | `0` oder `1`, je nachdem ob A.6.3 (TLS) eingerichtet ist |
| `GM_MQTT_USERNAME` / `GM_MQTT_PASSWORD` | dieselben Werte wie in der Hub-`.env` (A.6.2) |
| `GM_MQTT_CA_CERT` | nur bei TLS: Inhalt von `certs/ca.crt` hier einfügen |

### A.7b.3 `node_config.h` ausfüllen — Wiring und Kennungen

| Eintrag | Bedeutung / Herkunft |
|---|---|
| `GM_FIRMWARE_PUBLIC_KEY_HEX` | öffentlicher Firmware-Signierschlüssel (siehe A.9, Firmware-Update) — der Wert `public_key_hex` aus `curl localhost:8000/api/v1/firmware/signing-key`, unverändert in Anführungszeichen. **Er ist pro Anlage verschieden**; ohne ihn nimmt der Node kein Firmware-Update an |
| `GM_GROW_ID` | dreistellige Grow-Nummer, wie im Backend angezeigt (z. B. `"001"`) |
| `GM_NODE_ID` | frei wählbarer, eindeutiger Name dieses Knotens, z. B. `"node-zelt-a"` |
| `GM_FAILSAFE_TIMEOUT_S` | Sekunden ohne Verbindung zum Hub, bevor der Knoten selbständig ein Sicherheits-Fallback-Profil fährt (Vorgabe 60) |
| `GM_FALLBACK_LIGHT_ON_S` / `GM_FALLBACK_LIGHT_OFF_S` | Notfall-Lichtplan für diesen Fall |
| `GM_LOCAL_UTC_OFFSET_S` | feste UTC-Verschiebung der Ortszeit |
| `GM_DHT_PIN` | GPIO-Pin des Temperatur-/Feuchte-Sensors |
| `GM_SENSOR_SOURCE` | Zone/Name, unter dem Messwerte veröffentlicht werden (z. B. `"canopy"`) |
| `GM_MEASUREMENT_INTERVAL_MS` / `GM_STATUS_INTERVAL_MS` | Takt für Messwerte bzw. Statusmeldung |
| `GM_DEFAULT_ACTUATORS(X)` | Liste der Aktor-Kanäle: jede `device_id` **muss** exakt mit der später im Backend angelegten Geräte-ID übereinstimmen, sonst gehen die Schaltbefehle ins Leere. Die Liste darf entfallen — ein reiner Sensor-Knoten hat keine Aktoren |

### A.7b.4 Bauen (Docker, kein lokales Werkzeug nötig)

```bash
cd firmware/esp32
docker run --rm -v "$(pwd)":/fw -v gm_pio_cache:/root/.platformio -w /fw python:3.12-slim \
  bash -c "pip install -q platformio && pio run -e esp32dev"
```

Der erste Lauf lädt Werkzeuge und Bibliotheken herunter (rund 5 Minuten), spätere Läufe sind
schneller. Das fertige Firmware-Paket liegt danach unter
`firmware/esp32/.pio/build/esp32dev/firmware.bin`. Das eigentliche Übertragen auf den ESP32
per USB-Kabel geschieht mit dem üblichen PlatformIO- bzw. `esptool`-Vorgehen bei
angeschlossenem Gerät.

### A.7b.5 Den Knoten von Hand am Kabel einrichten

**Das geht seit WP-166c auch über die Oberfläche** (A.7) — dieser Abschnitt beschreibt den
Weg von Hand, für den Fall, dass gerade keine Oberfläche zur Hand ist.

Der Knoten wird über dasselbe USB-Kabel eingerichtet, über das er geflasht wurde. Serielle
Konsole öffnen (115200 Baud, z. B. `pio device monitor`) und `HELP` senden — der Knoten
antwortet mit einer Befehlsübersicht. Jede seiner Antworten beginnt mit `cfg> `.

```
SET node.id node-zelt-a
SET node.grow 001
SET node.source canopy
SET wifi.ssid Name des WLAN
SET wifi.password das WLAN-Passwort
SET mqtt.host 192.168.1.50
SET mqtt.user motherplant
SET mqtt.password das Broker-Passwort
SET ota.public_key <public_key_hex aus A.9>
CHECK
SAVE
REBOOT
```

`LIST` zeigt alle Einstellungen, `CHECK` sagt, was noch fehlt, `SAVE` schreibt sie in den
Knoten, `REBOOT` übernimmt sie. `ERASE` setzt den Knoten auf den Auslieferungszustand zurück.

**Der Knoten sagt beim Start selbst, was ihm fehlt.** Gleich nach dem Einschalten nennt er
seine MAC-Adresse, seine Einstellungen und jede Lücke als `fehlt : …`. Ein Knoten ohne
Einstellungen läuft trotzdem an — ein stiller Knoten wäre von einem defekten nicht zu
unterscheiden.

**Passwörter kommen nicht zurück.** `GET wifi.password` antwortet `<gesetzt>` oder `<leer>`;
dass etwas angekommen ist, lässt sich so prüfen, ohne dass das Passwort über das Kabel
zurückwandert.

### A.7b.6 Knoten im Backend erkennen lassen

Ein Node wird **nicht manuell angelegt** — sobald er sich einmal beim Broker meldet, erscheint
er automatisch:

```bash
curl localhost:8000/api/v1/nodes
```

Danach auf der Einstellungsseite (`/setup`, Teil B) Sensoren und Geräte anlegen und dabei
genau diesen Node bzw. dieselben Geräte-IDs wie in `kActuatorChannels[]` verwenden.

## A.8 Backup einrichten

Backups sind **standardmässig aktiv** — bei einer Anlage, die niemand betreut, wäre ein
Backup, das man erst einschalten muss, praktisch kein Backup. Wichtige Einstellungen:

```bash
MOTHERPLANT_BACKUP_ENABLED=true      # Vorgabe: an
MOTHERPLANT_BACKUP_DIR=/backups      # Zielverzeichnis; ein NAS lässt sich hier einhängen
MOTHERPLANT_BACKUP_INTERVAL_H=24
MOTHERPLANT_BACKUP_KEEP=7
MOTHERPLANT_BACKUP_MIN_FREE_GB=2
```

Ein Backup umfasst immer **beides**: die Datenbank (Messwerte, Konfiguration, Protokoll) und
die Kamerabilder — nie nur eines von beidem.

**Manuelles Backup mit Rückspiel-Test** (empfohlen, um sich zu vergewissern, dass ein Backup
im Ernstfall wirklich funktioniert):

```bash
scripts/backup.sh                        # schreiben, prüfen, probeweise zurückspielen
scripts/backup.sh --no-verify            # nur schreiben, ohne Test (schneller)
BACKUP_DIR=/mnt/nas scripts/backup.sh    # z. B. direkt auf ein NAS sichern
```

Der Zustand des letzten Backups lässt sich jederzeit über `GET /health` prüfen — ist es älter
als das Doppelte des eingestellten Intervalls, meldet die Anlage sich selbst als
beeinträchtigt.

**Backup verschlüsseln** (empfohlen, sobald ein Backup ein Ziel ausserhalb des eigenen Hauses
erreicht — Backups enthalten unter anderem Passwort-Hashes). Genau **eine** der beiden
folgenden Varianten wählen:

```bash
# A) Öffentlicher Schlüssel — der private Schlüssel liegt bewusst NICHT auf der Anlage
MOTHERPLANT_BACKUP_GPG_RECIPIENT=backup@example.com

# B) Passwort — die Anlage kann ihre eigenen Backups vollständig selbst prüfen
MOTHERPLANT_BACKUP_GPG_PASSPHRASE=ein-langes-passwort
```

**Entferntes Ziel (z. B. bei einem Cloud-Speicheranbieter), optional:**

```bash
MOTHERPLANT_BACKUP_S3_BUCKET=meine-backups
MOTHERPLANT_BACKUP_S3_ACCESS_KEY=...
MOTHERPLANT_BACKUP_S3_SECRET_KEY=...
MOTHERPLANT_BACKUP_S3_MAX_MONTHLY_GB=20
```

Nur **verschlüsselte** Backups werden dorthin hochgeladen — dafür gibt es keinen
Ausnahme-Schalter. Eine Kostenobergrenze pro Monat ist Pflicht, sobald ein Ziel gesetzt ist,
damit keine überraschende Rechnung entsteht.

**Im Ernstfall zurückspielen:**

```bash
docker compose -f docker/docker-compose.yml exec backend alembic upgrade head
docker compose -f docker/docker-compose.yml exec backend \
  python /app/scripts/backup_cli.py restore --target /backups/<zeitstempel>
# Nach Prüfung der Ausgabe, wirklich ausführen:
docker compose -f docker/docker-compose.yml exec backend \
  python /app/scripts/backup_cli.py restore --target /backups/<zeitstempel> --force
```

Ein Restore ist ein Rückschritt in der Zeit — alles, was danach entstanden ist, geht dabei
verloren.

## A.9 Laufender Betrieb — wiederkehrende Aufgaben

**Plattform-Update einspielen** (neuen Code-Stand übernehmen):

```bash
git pull
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

**Die Migration ist kein eigener Schritt mehr** (ADR-0023): der Backend-Container fährt das
Schema beim Start auf den Stand des Codes. Sie stand hier bis zum 2026-09-02 als
Pflichtzeile — und wurde dreimal vergessen, mit demselben Ergebnis: der Hub kam nicht hoch
und beantwortete jede Anfrage mit 500. Wer ein Backup davor will, macht es **vor** dem
`up -d` (A.8).

Der letzte Befehl ist wieder **kein optionaler Schritt** — Datenbank-Migrationen laufen nie
automatisch beim Start, bewusst, damit sich das Datenbankschema nie unbeobachtet ändert.

**Zurückrudern, falls ein Update Probleme macht:**

```bash
docker compose -f docker/docker-compose.yml exec backend alembic downgrade <vorherige-revision>
git checkout <vorheriger-commit>
docker compose -f docker/docker-compose.yml build backend frontend
docker compose -f docker/docker-compose.yml up -d
```

Achtung: Ein Downgrade verwirft Daten, die unter dem neueren Stand entstanden sind.

**Firmware-Update an einen Node ausrollen** — einmalig ein Signierschlüsselpaar erzeugen:

```bash
scripts/firmware_key.sh
```

Danach ein neues Firmware-Paket registrieren (wird automatisch signiert) und an einen
bestimmten Node schicken:

```bash
curl -X POST localhost:8000/api/v1/firmware/releases \
  -F target=esp32 -F version=1.5.0 \
  -F file=@firmware/esp32/.pio/build/esp32dev/firmware.bin

curl -X POST localhost:8000/api/v1/nodes/<node-id>/ota \
  -H 'Content-Type: application/json' \
  -d '{"release_id":"<id>","grow":"001","base_url":"http://<hub-adresse>:8000"}'
```

Der Node prüft die digitale Signatur der Firmware, **bevor** er auch nur ein Byte der Datei
herunterlädt — eine falsche oder manipulierte Quelle liefert höchstens verworfene Daten, nie
eine unbemerkt akzeptierte Fälschung. Schlägt ein Update unterwegs fehl (falsche Signatur,
abgebrochene Übertragung, falsche Prüfsumme), bleibt die zuvor laufende Firmware unangetastet.

**Bequemer geht beides über die Oberfläche:** unter `/firmware` (Teil B, B.15) lässt sich das
Paket hochladen und anschliessend je Node per Knopf ausrollen — Release, Grow und Hub-Adresse
sind dort vorausgewählt bzw. vorgeschlagen. Die Befehle oben sind der gleichwertige Weg für
Skripte und Automatisierung.

**Was auch die Oberfläche nicht kann: den allerersten Flash.** Ein neuer Node hat noch keine
Firmware, kein WLAN und keine Verbindung zum Broker — er kann den Update-Befehl gar nicht
empfangen. Der Erstkontakt läuft immer über USB (Abschnitt A.7), danach nie wieder.

**Systemzustand regelmässig prüfen:**

```bash
curl localhost:8000/health
```

Zeigt unter anderem: Alter des letzten Backups, ob Login/Node-Tokens/TLS aktiv sind, den
Verbindungsstatus zum Broker, die Anzahl nicht zuordenbarer MQTT-Nachrichten (ein Hinweis auf
einen falsch konfigurierten Node), sowie ob Kamera-Videoexport technisch verfügbar ist.

**Sensoren/Geräte pflegen:** Zum vorübergehenden oder dauerhaften Ausserbetriebnehmen immer
zuerst **Stilllegen** statt Löschen verwenden — dabei bleibt die gesamte bisherige Historie
erhalten, das Objekt liefert nur keine neuen Werte mehr bzw. wird nicht mehr angesteuert
(siehe Teil B, Abschnitt „Einstellungen").

**Autonomie-Level zur Erinnerung:**

| Level | Name | Verhalten |
|---|---|---|
| 0 | Monitoring | nur messen und speichern, nichts schalten |
| 1 | Insights | die Anlage beschreibt erkannte Muster |
| 2 | Empfehlungen | Vorschläge zum Annehmen/Ablehnen, Umsetzung von Hand |
| 3 | Freigabe-Automation | Vorschläge mit einem Knopf „Freigeben & ausführen" |
| 4 | Guarded Autopilot | die Anlage schaltet selbst, aber nur innerhalb eigens erlaubter Bereiche je Gerät |
| 5 | Full Autopilot | die Anlage steuert selbständig; man setzt nur noch Ziele und Grenzen |

## A.10 Alle Konfigurationsvariablen im Überblick

Alle Werte kommen in die eigene `.env`-Datei. Nicht aufgeführte Werte haben einen sinnvollen
eingebauten Standard und müssen nicht gesetzt werden.

### Betrieb, Zeit, Sprache

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `MOTHERPLANT_MODE` | `SIMULATION` | `SIMULATION` (keine Hardware nötig), `LOCAL` (echter Betrieb, ohne Internet-Pflicht), `LOCAL_CLOUD` (zusätzlich Fernzugriff/Push) | Nach Einrichtung eines echten Nodes auf `LOCAL` |
| `MOTHERPLANT_TIMEZONE` | `UTC` | Zeitzone für Lichtpläne/Zeitregeln (Ortszeit); Zeitstempel bleiben immer UTC | Eigene Zeitzone, z. B. `Europe/Berlin` |
| `MOTHERPLANT_LOG_LEVEL` | `INFO` | Protokoll-Detailgrad | Vorgabe belassen |

### Netzwerk

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `BACKEND_PORT` | `8000` | Port der Programmierschnittstelle | Vorgabe, ausser Portkonflikt |
| `FRONTEND_PORT` | `3000` | Port der Weboberfläche | Vorgabe, ausser Portkonflikt |
| `MOTHERPLANT_CORS_ORIGINS` | `http://localhost:3000` | erlaubte Adresse, von der aus der Browser zugreifen darf | Anpassen, wenn die Oberfläche über eine andere Adresse aufgerufen wird |

### Datenbank

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `POSTGRES_USER` | `motherplant` | Datenbank-Benutzername | Vorgabe belassen |
| `POSTGRES_PASSWORD` | `change-me` | Datenbank-Passwort | **Unbedingt eigenes Passwort setzen** |
| `POSTGRES_PORT` | `5432` | Port | Vorgabe, ausser Portkonflikt |

### MQTT (Nachrichten-Vermittler für Sensoren/Aktoren)

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `MOTHERPLANT_MQTT_ENABLED` | `true` | Anbindung an-/abschaltbar | An lassen, ausser es gibt nur Geräte über andere Wege |
| `MQTT_PORT` | `1883` | unverschlüsselter Port | Vorgabe |
| `MQTT_TLS_PORT` | `8883` | verschlüsselter Port | Vorgabe |
| `MQTT_USERNAME` | `motherplant` | Broker-Benutzername | Vorgabe belassen |
| `MQTT_PASSWORD` | leer | Broker-Passwort; leer = offen für jeden im Netz | Setzen, sobald andere Geräte im Netz sind (A.6.2) |
| `MQTT_TLS` | aus | schaltet den Hub auf den TLS-Port um | Erst nach abgeschlossener Zertifikatsverteilung (A.6.3) |

### Zugriff und Sicherheit

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `MOTHERPLANT_REQUIRE_NODE_TOKEN` | `false` | Pflicht-Zugangstoken für Sensordaten per HTTP | `true`, wenn das Netz auch fremde Geräte enthält |
| `MOTHERPLANT_REQUIRE_AUTH` | `false` | Login-Pflicht für die gesamte Anlage | `true`, sobald mehrere Personen Zugriff haben |
| `MOTHERPLANT_SESSION_COOKIE_SECURE` | `false` | Sitzungscookie nur noch über eine verschlüsselte Verbindung senden | `true`, sobald TLS für die Oberfläche aktiv ist |

### Bilder und Kamera

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `MOTHERPLANT_IMAGE_RETENTION_DAYS` | `0` | Aufbewahrungsdauer für Intervallbilder in Tagen; `0` = nie automatisch löschen | Vorgabe, ausser Speicherplatz wird knapp |
| `MOTHERPLANT_MAX_IMAGE_MB` | `10` | maximale Bildgrösse | Vorgabe belassen |

### Backup

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `MOTHERPLANT_BACKUP_ENABLED` | `true` | automatisches Backup | An lassen |
| `MOTHERPLANT_BACKUP_DIR` | `/backups` | Zielverzeichnis; ein NAS lässt sich hier einhängen | Auf externe Platte/NAS zeigen, falls vorhanden |
| `MOTHERPLANT_BACKUP_INTERVAL_H` | `24` | Backup-Takt in Stunden | Vorgabe belassen |
| `MOTHERPLANT_BACKUP_KEEP` | `7` | Anzahl aufbewahrter Backups | Vorgabe oder höher, bei genug Speicherplatz |
| `MOTHERPLANT_BACKUP_GPG_RECIPIENT` / `_GPG_PASSPHRASE` | leer | Backup verschlüsseln (nur eines von beiden setzen) | Setzen, sobald ein Backup das Haus verlässt |
| `MOTHERPLANT_BACKUP_S3_BUCKET` u. a. | leer | entferntes Backup-Ziel | Nur bei Bedarf, erfordert Verschlüsselung und Kostenobergrenze |

### Home Assistant (optional)

| Variable | Vorgabe | Bedeutung | Empfehlung |
|---|---|---|---|
| `MOTHERPLANT_HOME_ASSISTANT_ENABLED` | `false` | spiegelt Sensoren/Geräte automatisch nach Home Assistant | Nur aktivieren, wenn Home Assistant genutzt wird |

---

## A.11 Was ist elementar, was ist Kür?

Die Anlage lässt sich mit sehr wenig Hardware betreiben oder mit sehr viel — diese
Übersicht trennt, was für ein sicheres, funktionierendes Grow-Ergebnis wirklich nötig
ist, von dem, was die Bedienung komfortabler macht oder zusätzliche Erkenntnisse liefert,
aber am eigentlichen Ergebnis wenig ändert. Die Einteilung folgt zwei Quellen: was die
Software selbst als „Kern" gegenüber „optional" führt (`docs/SPEC.md` §7), und was ohne
den jeweiligen Baustein praktisch nicht mehr funktioniert.

### Elementare Sensoren

Ohne diese beiden Werte **in derselben Zone** bleibt das Dashboard weitgehend leer — die
Anlage sagt das auch selbst so, wörtlich: „Braucht Temperatur und Feuchte in derselben
Zone."

- **Lufttemperatur** — Grundlage jeder Sicherheitsgrenze, jeder Zielbereichs-Auswertung
  und der Klimastabilität.
- **Relative Luftfeuchtigkeit** — zusammen mit der Temperatur die Grundlage für VPD
  (Vapor Pressure Deficit), die zentrale abgeleitete Kennzahl dieser Anlage. Ohne
  Feuchte gibt es kein VPD, keine Klimastabilität, keine sinnvolle Regelung.

Mit nur diesen beiden Sensoren funktioniert bereits der komplette Grundregelkreis
(Messwert → Kennzahl → Regel → Sicherheitsprüfung → Gerät → Protokoll) für Temperatur
und Feuchte.

### Elementare Aktoren

- **Abluft (Exhaust)** — der wichtigste Hebel gegen zu hohe Temperatur/Feuchte.
- **Umluft (Circulation)** — verhindert Kalt-/Warmluftnester und damit lokalen
  Schimmelbefall; ohne sie kann ein einzelner Temperatur-/Feuchtesensor unbemerkt
  unrepräsentativ für den Rest der Zone sein.
- **Licht mit festem Zeitplan** — die Photoperiode bestimmt die Wachstumsphase
  (vegetativ vs. Blüte) und ist damit keine Komfortfunktion, sondern eine
  Grundvoraussetzung für ein plangemässes Ergebnis.

### Elementare Software-Funktionen

- **Sicherheitsgrenzen setzen** (`/setup`, Reiter **Sicherheit**, Karte
  „Sicherheitsgrenzen"). Ein Grow ohne
  gesetzte Grenzen läuft nach Aussage der Anlage selbst „ungeschützt" — das ist die
  einzige Einstellungsseite, die das Dashboard mit einer Warnung quittiert, wenn sie
  fehlt.
- **Zonen und Phasen anlegen.** Ohne Phase gibt es keine Zielbereiche und keine
  Klimastabilität — die Zahl steht dann einfach nicht da, nicht falsch, aber auch nicht
  hilfreich.
- **Node-/Geräte-Zuordnung**, damit Messwerte und Schaltbefehle überhaupt ankommen.

### Optionale Sensoren („Kür")

Aus `docs/SPEC.md` §7, jeweils mit dem praktischen Nutzen, den sie zusätzlich liefern —
keiner davon verhindert ein Grow-Ergebnis, wenn er fehlt:

| Sensor | Wofür er zusätzlich gut ist |
|---|---|
| CO₂ | Beschleunigtes Wachstum in späteren Phasen bei CO₂-Anreicherung sichtbar/regelbar machen — ohne Anreicherungsanlage kaum ein praktischer Zusatznutzen. |
| Blatt-/Oberflächentemperatur | Verfeinert den VPD auf den tatsächlichen Blattwert statt der Lufttemperatur — spürbar genauer erst bei sehr dichten Beständen. |
| Substratfeuchtigkeit | Ermöglicht eine bedarfsgerechte statt zeitgesteuerte Bewässerung — ohne sie funktioniert eine feste Giesszeit trotzdem. |
| Wassertemperatur | Vor allem für Hydro-/Nährlösungssysteme relevant (Wurzelgesundheit); bei Erde meist nachrangig. |
| Tankfüllstand | Verhindert Trockenlaufen einer Pumpe — wichtig, sobald automatisiert bewässert wird, sonst verzichtbar. |
| Strom-/Leistungsaufnahme | Grundlage der Energie-/Kostenkarte auf dem Dashboard — rein informativ, kein Einfluss auf das Wachstum. |
| Luftdruck, VOC, Luftgeschwindigkeit | Feinere Umgebungsdiagnose, kein direkter Regeleingriff in dieser Anlage vorgesehen. |
| **Gewicht** | Zeigt Wasserverbrauch/Trockengewicht eines Topfs oder Reservoirs — nützlich als Frühindikator für Trockenstress, aber (Stand jetzt) nur ein aufgezeichneter Messwert, keine automatisierte Bewässerungslogik danach. |
| Durchfluss, Wasserverbrauch | Für automatisierte Bewässerungsanlagen mit mehreren Kreisen relevant; bei Handgiessen ohne Bedeutung. |
| pH, EC | Bei Hydro-/Fertigation-Systemen praktisch Pflicht (Nährstoffsperren durch falschen pH sind ein echtes Risiko); bei Erde mit Handdüngung meist verzichtbar. |
| Leckage-/Türsensor | Reine Schadensvermeidung (Wasserschaden, unbefugter Zugriff) — betrifft die Anlage, nicht die Pflanze. |
| Kameras | Dokumentation und Zeitraffer — kein Regelungseingriff. |

### Optionale Software-Funktionen („Kür")

- **Autonomie-Level 2 und höher** (Empfehlungen, Freigabe-Automation, Autopilot) — Level 0
  (nur Monitoring) und Level 1 (feste Regeln) liefern bereits ein funktionierendes,
  sicheres Grundgerüst; höhere Level sind Komfort- und Optimierungsstufen darüber.
- **Digital Twin/„Erfahrung"** — verbessert Feinschliff, ändert nichts an der
  Grundsicherheit.
- **Vergleich, Kosten-Tracking** — Auswertung und Verständnis, kein
  Regelungseingriff.
- **Home-Assistant-Integration, Firmware-OTA über die Oberfläche** — betriebliche
  Bequemlichkeit, keine Voraussetzung für ein Grow-Ergebnis.

**Kurz zusammengefasst:** Temperatur- und Feuchtesensor, Ab-/Umluft, ein Lichtzeitplan
und gesetzte Sicherheitsgrenzen sind die Mindestausstattung für ein sicheres,
funktionierendes Grow. Alles andere — von CO₂ über Substratfeuchte bis zur
KI-gestützten Automation — verbessert Genauigkeit, Komfort oder Auswertung, ist aber
nachrüstbar, ohne dass vorher etwas „fehlt".

---

## A.12 Hardware-Einkaufsliste

Diese Liste sagt, **welche Geräte man tatsächlich kaufen muss**, um die Anlage vollständig
zu betreiben. Sie ist in drei Stufen aufgebaut: Minimum (läuft sicher), Empfohlen
(vollständiger Regelkreis), Vollausbau (alles, was die Software auswerten kann).

**Wichtig vorab — was diese Liste *nicht* ist:** die konkreten Bauteil- und Modellnamen
unten sind Beispiele für den jeweiligen Sensortyp, keine geprüften Kaufempfehlungen. Die
Anlage ist hardware-agnostisch: sie spricht mit allem, was über einen Treiber angebunden
ist. Welches Modell im Einzelfall taugt, hängt von Genauigkeit, Preis und Verfügbarkeit
ab — das ist eine Kaufentscheidung, keine Software-Vorgabe. Die Ausnahme sind die Sensoren,
die die mitgelieferte ESP32-Firmware **selbst** lesen kann:

| Sensor | Anschluss | Einschalten mit |
|---|---|---|
| **DHT22** (Temperatur, Feuchte) | eine Datenleitung | `sensor.dht.enabled 1` + `sensor.dht.pin` |
| **SHT3x** (Temperatur, Feuchte) — u. a. **M5Stack ENV II und ENV III** | I²C (SDA/SCL) | `sensor.sht.enabled 1` + `sensor.sht.sda` / `.scl` |
| **MLX90614** (Blatttemperatur, kontaktlos) — **M5Stack NCIR** | I²C (SDA/SCL, geteilter Bus mit SHT3x möglich) | `sensor.ncir.enabled 1` + `sensor.ncir.sda` / `.scl` |
| kapazitiver Substratfeuchte-Sensor | Analogeingang (nur ADC1: GPIO32–39) | `sensor.soil.enabled 1`, dann kalibrieren |
| Wägezelle über **HX711** | zwei Digitalpins | `sensor.weight.enabled 1`, dann tarieren |

**DHT22 und SHT3x nicht gleichzeitig.** Beide melden `temperature` und `humidity`; in der
Anlage würde still einer von beiden die Kurve zeichnen. Die Firmware weist die Kombination
ab, und der Assistent wählt den anderen automatisch ab.

**Der M5Stack NCIR misst ein Blatt, nicht die Luft.** Die Firmware veröffentlicht seinen
Wert unter einem eigenen Schlüssel (`leaf_temperature`), getrennt von der
Luft-/Umgebungstemperatur des DHT22/SHT3x — beide bestehen nebeneinander. Damit der Wert
in der Anlage ankommt, muss dafür einmalig ein Sensor angelegt werden (`/devices`, wie
jeder andere Sensor: Sensortyp „Blatttemperatur", Quelle dieses Nodes). Er teilt sich den
I²C-Bus mit dem SHT3x, sofern beide am selben Grove-Stecker betrieben werden — dann
müssen `sensor.ncir.sda`/`.scl` dieselben Pins wie `sensor.sht.sda`/`.scl` tragen (der
Assistent weist eine abweichende Kombination ab).

**Der Luftdrucksensor der ENV-III-Einheit (QMP6988) wird noch nicht gelesen.** Die Einheit
funktioniert trotzdem vollständig für Temperatur und Feuchte — der Druck fehlt einfach.

Alles andere braucht entweder eine Firmware-Erweiterung oder ein fertiges Gerät, das selbst
MQTT spricht.

### Stufe 0 — der Hub (immer nötig)

| Was | Menge | Wofür | Anmerkung |
|---|---|---|---|
| Rechner als Hub | 1 | Führt die gesamte Plattform aus (Datenbank, Broker, Oberfläche) | Raspberry Pi 4/5 ist die Referenz-Hardware des Projekts; jeder Rechner mit Docker geht auch (amd64 und arm64 unterstützt) |
| SD-Karte / SSD | 1 | Betriebssystem + Daten | Bei einem Pi: eine SSD statt SD-Karte spart Ärger, Messwerte und Bilder schreiben dauerhaft |
| Netzteil, Gehäuse | 1 | — | — |
| Netzwerk (LAN/WLAN) | — | Verbindung Hub ↔ Nodes ↔ Browser | Alle Geräte im selben Heimnetz |

Ohne einen physischen Node läuft die Anlage bereits vollständig — im **Simulationsmodus**
mit selbst erzeugten Messwerten. Zum Ausprobieren braucht man also zunächst gar keine
Sensorhardware.

### Stufe 1 — Minimum für ein echtes, sicheres Grow

Das ist die kleinste Ausstattung, mit der der komplette Regelkreis (messen → bewerten →
schalten → protokollieren) funktioniert:

| Was | Menge | Wofür | Anbindung |
|---|---|---|---|
| **ESP32-Entwicklungsboard** | 1 | Der „Grow Node": liest Sensoren, schaltet Aktoren, spricht MQTT | Von der mitgelieferten Firmware direkt unterstützt |
| **DHT22** *oder* **SHT3x / M5Stack ENV III** (Temperatur + Feuchte) | 1 | Die beiden elementaren Messwerte in einem Bauteil | Beide in der Firmware unterstützt — der DHT an einer Datenleitung, der SHT3x am I²C-Bus (am M5Stack Atom Lite ohne Löten am Grove-Stecker) |
| **Relais-Modul oder MOSFET/PWM-Modul** | 1 (mehrkanalig) | Schaltet Licht, Abluft, Umluft | Firmware kennt Relais, PWM und 0–10 V |
| Abluftventilator | 1 | Wichtigster Hebel gegen zu hohe Temperatur/Feuchte | Über Relais (an/aus) oder PWM/0–10 V (stufenlos) |
| Umluftventilator | 1 | Verhindert Kalt-/Warmluftnester und lokalen Schimmel | wie oben |
| Pflanzenlicht | 1 | Photoperiode bestimmt die Wachstumsphase | Über Relais; dimmbar per PWM/0–10 V, falls das Vorschaltgerät das kann |
| Netzteil 5 V für den ESP32 | 1 | — | — |
| Kleinteile: Steckbrett/Platine, Kabel, Gehäuse | — | Verdrahtung | Netzspannung nur mit passenden Relais und, wenn unsicher, mit fachkundiger Hilfe |

**Sicherheitshinweis:** Sobald Netzspannung (230 V) geschaltet wird, gehört die Verdrahtung
in ein geschlossenes Gehäuse mit ausreichend dimensionierten Relais. Im Zweifel eine
Elektrofachkraft hinzuziehen — die Software ersetzt keine sichere Installation.

### Stufe 2 — Empfohlen für ein optimales Ergebnis

Zusätzlich zu Stufe 1. Damit werden die aussagekräftigsten Kennzahlen der Anlage nutzbar
und die Regelung geht über reines Ein/Aus hinaus:

| Was | Menge | Wofür | Warum es sich lohnt |
|---|---|---|---|
| Zweiter ESP32-Node | 1 | Trennt Canopy von Wurzelzone/Raum | Die Anlage rechnet Kennzahlen je Zone — zwei Zonen erst machen den Zonen-Temperaturgradienten sichtbar |
| Zweiter Temperatur-/Feuchtesensor | 1 | Zweite Zone (z. B. Raum oder Intake) | siehe oben |
| **Substratfeuchtesensor** (kapazitiv) | 1 je Topf | Bedarfsgerecht statt zeitgesteuert giessen | Kapazitiv statt resistiv: resistive Sensoren korrodieren im Dauereinsatz |
| **Dimmbare Ansteuerung** (PWM- oder 0–10-V-Modul) | 1 | Stufenlose Abluft-/Umluftregelung | Erst damit wirkt der PID-Regler; mit reinem Ein/Aus schwankt das Klima deutlich stärker |
| **Bewässerungspumpe + Ventil** | 1 | Automatisiertes Giessen | Zusammen mit dem Substratfeuchtesensor der grösste Komfortgewinn |
| **Tankfüllstandssensor** (Schwimmer oder Ultraschall) | 1 | Verhindert Trockenlaufen der Pumpe | Sobald automatisiert gegossen wird: faktisch Pflicht, nicht Kür |
| **Smart Plug mit Verbrauchsmessung** | 1 je Gerät | Energie- und Kostenkarte mit echten statt geschätzten Zahlen | Shelly Plug S/Plus/Gen3 (eigener Treiber `shelly`) oder jedes andere Tasmota-/ESPHome-fähige Modell (Treiber `mqtt`) — beide sprechen direkt MQTT, ohne eigene Firmware |
| Luftbe- oder -entfeuchter | 1 | Feuchte aktiv regeln statt nur beobachten | Je nach Klima am Standort |
| Heizung / Heizmatte | 1 | Untere Temperaturgrenze halten | Vor allem in kühlen Räumen und in der Nacht |

### Stufe 3 — Vollausbau

Alles Weitere, was die Software auswerten kann. Jeder Punkt ist einzeln nachrüstbar:

| Was | Wofür | Sinnvoll wenn |
|---|---|---|
| CO₂-Sensor (NDIR) | CO₂-Anreicherung regeln/überwachen | Nur mit CO₂-Anlage; ohne sie wenig praktischer Nutzen |
| CO₂-Anlage (Ventil/Generator) | Beschleunigtes Wachstum in der Blüte | Fortgeschrittene Optimierung |
| Lichtsensor (Lux) oder PPFD-Sensor | Tatsächliche Lichtmenge messen | PPFD ist für Pflanzen die aussagekräftigere Grösse, aber deutlich teurer als ein Lux-Sensor |
| Infrarot-Blatttemperatursensor | Genauerer VPD (Blatt- statt Lufttemperatur) | Bei dichten Beständen spürbar; sonst Feinschliff |
| Wassertemperatursensor (z. B. DS18B20) | Wurzelgesundheit | Vor allem Hydro/Nährlösung |
| **pH- und EC-Sonde** | Nährstoffverfügbarkeit überwachen | Bei Hydro/Fertigation praktisch Pflicht (falscher pH sperrt Nährstoffe); bei Erde mit Handdüngung verzichtbar |
| Durchflusssensor | Tatsächlich ausgebrachte Wassermenge | Mehrere Bewässerungskreise |
| Waage / Wägezelle (HX711) | Topfgewicht als Trockenstress-Frühindikator | Wird als Messwert aufgezeichnet und angezeigt; **keine** automatisierte Bewässerung danach |
| Leckagesensor | Wasserschaden früh erkennen | Schadensvermeidung, betrifft die Anlage, nicht die Pflanze |
| Türkontakt | Unbefugten Zugriff / Lichtlecks erkennen | Schadensvermeidung |
| Luftdruck-, VOC-, Luftgeschwindigkeitssensor | Feinere Umgebungsdiagnose | Kein Regeleingriff dafür vorgesehen |
| **Kamera** | Zeitraffer, Referenzbilder, Dokumentation | Rein dokumentarisch; braucht einen Kameratreiber |

### Muss ich löten?

**Nein — wenn man beim Kauf auf die richtige Variante achtet.** Von fast jedem Bauteil gibt
es zwei Versionen, und nur eine davon braucht einen Lötkolben:

| Bauteil | Ohne Löten | Mit Löten |
|---|---|---|
| ESP32-Board | **mit verlöteten Pin-Headern** kaufen | Variante mit lose beiliegenden Stiftleisten |
| DHT22 | **als Modul (3-polig)** — Pull-up-Widerstand ist auf der Platine | nackter Sensor (4-polig), braucht einen 10-kΩ-Pull-up zwischen Datenleitung und 3,3 V |
| Relais | **fertiges Relais-Modul** mit Optokoppler: Stiftleisten auf der Steuerseite, Schraubklemmen auf der Lastseite | einzelnes Relais auf Lochraster |
| Verbindungen | Breadboard + Dupont-Kabel (Buchse-Buchse) | feste Verdrahtung |

**Zum Ausprobieren** reicht damit: ESP32 mit Headern, DHT22-Modul, Relais-Modul,
Steckbrett, Dupont-Kabel — kein Werkzeug ausser einem kleinen Schraubendreher für die
Klemmen.

**Für den Dauerbetrieb** sollte das Steckbrett trotzdem raus: Steckverbindungen wackeln
sich über Wochen los, und ein Wackelkontakt am Temperatursensor sieht in der Software
aus wie ein ausgefallener Sensor — man sucht dann an der falschen Stelle. Zwei Wege ohne
Lötkolben:

- **ESP32-Schraubklemmen-Adapterplatine** („Terminal Adapter Board"): der ESP32 wird
  aufgesteckt, alle Kabel kommen in Schraubklemmen. Die bequemste Dauerlösung.
- **Klemmverbinder** (z. B. WAGO) für die Verbindungen ausserhalb des Boards.

Löten lohnt sich, wenn es sauber und dauerhaft werden soll — nötig ist es nicht.

**Die 230-V-Seite ist davon ausgenommen.** Dort wird zwar auch nichts gelötet (das Relais
hat Schraubklemmen), aber die Verdrahtung gehört in ein geschlossenes Gehäuse mit
Zugentlastung und ausreichend dimensionierten Relais. Bei Unsicherheit eine
Elektrofachkraft hinzuziehen — das ist der eine Teil, bei dem „wird schon halten"
schlecht ausgeht.

### Wie die Hardware angebunden wird

Es gibt drei Wege, und alle drei lassen sich mischen:

1. **Eigener ESP32-Node mit der mitgelieferten Firmware** — der vorgesehene Standardweg
   (Abschnitt A.7). Sensoren und Aktoren hängen direkt am ESP32, die Firmware meldet sich
   selbst am Hub an. Für Sensoren, die die Firmware nicht kennt (Tabelle oben), muss sie
   erweitert werden.
2. **Fertiges Gerät, das bereits MQTT spricht** (Tasmota, ESPHome, viele Smart Plugs) —
   in der Oberfläche als Gerät mit dem Treiber `mqtt` anlegen, Firmware-Anpassung
   entfällt. Der bequemste Weg für Steckdosen und Fertigsensoren. **Eine Shelly-Steckdose
   (Plus/Gen3) bekommt stattdessen den eigenen Treiber `shelly`** (`docs/MQTT.md`,
   Abschnitt „Fremdgeräte mit eigenem MQTT-Vokabular") — sie spricht ihr eigenes
   MQTT-Schema, nicht das des Treibers `mqtt`.
3. **Direkt per HTTP** — jedes Gerät oder Skript, das `POST /api/v1/measurements`
   aufrufen kann, speist Messwerte ein, ganz ohne MQTT.

Für den Anfang ohne jede Hardware: der **Simulationsmodus** (Vorgabe) erzeugt eigene
Messwerte, sodass sich die komplette Oberfläche und der Regelkreis vorher ausprobieren
lassen.

---

# Teil B — Oberflächen-Referenz

Diese Referenz beschreibt **jede Seite** der Weboberfläche einzeln: was sie zeigt, jedes
Eingabefeld, jeden Knopf und was er auslöst, sowie die genauen Hinweis- und Fehlertexte, die
einem begegnen können.

## B.1 Grundgerüst — auf jeder Seite gleich

### Seitenleiste und Navigation

Die Hauptnavigation steht als **Seitenleiste am linken Rand**. Auf schmalen Bildschirmen
(unter 860 Pixeln, etwa am Handy) erscheint sie unten mit Symbolen und kurzen
Beschriftungen.

| Menüpunkt | Adresse | Beschrieben in |
|---|---|---|
| Überblick | `/` | B.2 |
| Grow | `/grow` | Phasen, Zielbereiche, Feuchteführung und Messorte |
| Kamera | `/camera` | B.4a |
| Verlauf | `/timeline` | B.4 |
| Geräte | `/devices` | B.6 |
| Mehr | `/mehr` | siehe unten |

Der gerade geöffnete Menüpunkt ist optisch hervorgehoben. Seiten, die aus einem anderen
Bereich heraus geöffnet wurden (zum Beispiel „Alarme" über „Mehr"), zeigen oben einen
„Zurück"-Verweis dorthin, woher Sie kamen.

**Unter den Menüpunkten** stehen der **Systemzustand** (ein farbiger Punkt plus „`<modus>` ·
v`<version>`", z. B. „production · v1.4.2"; grün = alles in Ordnung, gelb/orange = etwas ist
beeinträchtigt, rot = etwas ist ausgefallen; mit der Maus darüber erscheinen die betroffenen
Komponenten, sonst „Alles in Ordnung."), die **Sprachwahl** „Deutsch · Englisch" und ganz
unten, wer angemeldet ist: Name und Rolle mit dem Knopf **„abmelden"**. Ohne Anmeldepflicht
steht dort „Gast · Lokal". Der Systemzustand wird alle zehn Sekunden aktualisiert.

**„Mehr" (`/mehr`)** sammelt alles, was man nicht bei jedem Blick auf den Grow braucht, in
fünf Gruppen:

| Gruppe | Einträge |
|---|---|
| Dein Grow | Grow verwalten (B.17), Neuen Grow starten, Alle Messwerte (B.8b), Reports & Vergleiche (B.12) |
| Hardware | Knoten (B.15), Sensoren & Kameras (Einstellungen → Hardware), Schaltbare Geräte |
| Sicherheit & Benachrichtigungen | Sicherheitsgrenzen, Benachrichtigungen, Alarme (B.10) |
| Automation | Klima-Automatik (B.8a), Regeln (B.7), Erfahrung (B.8), Energie & Kosten (B.11) |
| System | Einrichtungsstatus, Systemeinstellungen, Backup, Sprachwahl |

Jeder Eintrag unter **Mehr** öffnet direkt seine eigene Aufgabe. Dort führt **Zurück zu Mehr**
zur Übersicht; eine zweite Reiterleiste mit den anderen Mehr-Einträgen erscheint nicht.
Hat die Zielseite nur eine aufklappbare Aufgabe, ist sie beim Öffnen bereits aufgeklappt,
etwa bei **Benachrichtigungen**. Auf Seiten mit mehreren Aufgaben wählst du die passende Karte.

**„Schaltbare Geräte" und die ganze Gruppe „Automation" erscheinen nur, wenn die Anlage
Geräte steuern darf.** Ist die Betriebsart „nur überwachen" eingestellt, fehlen sie —
Überwachung, Alarme und Sicherheit laufen unverändert weiter.

### Anmeldemaske

Ist eine Anmeldung erforderlich und niemand angemeldet, ersetzt die Anmeldemaske die gesamte
Seite (bewusst nicht als Fenster darüber, damit im Hintergrund keine „nicht berechtigt"-Fehler
entstehen).

- **Existiert noch kein Benutzer:** Überschrift „Ersten Zugang anlegen", Text: „Diese Anlage
  hat noch keinen Benutzer. Wer sich hier einträgt, wird **Owner** und kann später weitere
  Zugänge anlegen." Felder Name und Passwort, Knopf **„Anlegen und anmelden"** (während der
  Verarbeitung: „…").
- **Existieren schon Benutzer:** Überschrift „Anmelden", Felder Name und Passwort (Enter sendet
  ab), Knopf **„Anmelden"**. Der Knopf ist gesperrt, solange eines der beiden Felder leer ist.
- Bei fehlgeschlagener Anmeldung erscheint eine rote Fehlermeldung, in der Regel „Anmeldung
  fehlgeschlagen".
- Läuft die Verbindung ohne Verschlüsselung, erscheint zusätzlich der Hinweis: „Die Verbindung
  läuft ohne HTTPS — im Heimnetz üblich. Wer die Anlage von aussen erreichbar macht, sollte TLS
  einrichten."

### Live-Status-Anzeige

Auf mehreren Seiten erscheint neben
der Überschrift eine kleine Anzeige, ob die Seite in Echtzeit mit dem Server verbunden ist:

| Anzeige | Bedeutung |
|---|---|
| grauer Punkt, „live" | Echtzeitverbindung besteht, Werte sind aktuell. Ein unauffälliger, guter Zustand. |
| grauer Punkt, „verbinde …" | Verbindung wird gerade aufgebaut. |
| gelb/orange hervorgehoben, „nicht verbunden" | Keine Echtzeitverbindung — die Seite fragt trotzdem weiter automatisch Daten ab, nur seltener. Die angezeigten Werte können dann bis zu einigen Sekunden alt sein. Das ist eine Verzögerung, **kein** Datenverlust. |

**Bei eingeschalteter Anmeldepflicht braucht auch diese Verbindung eine Anmeldung.** Wer
nicht angemeldet ist, sieht dauerhaft „nicht verbunden" — die Seite bleibt benutzbar und
fragt weiter ab. Das ist der erwartete Zustand und kein Fehler: über diese Verbindung gehen
jeder Messwert, jeder Alarm und jede Schalthandlung, und sie ohne Anmeldung offen zu lassen
hiesse, den ganzen Zustand der Anlage offen zu lassen.

### Grow-Umschalter

Auf Seiten, die sich auf genau einen Grow beziehen, erscheint oben rechts ein Auswahlfeld mit
allen angelegten Grows (Nummer und Name) — aber nur, wenn mehr als ein Grow existiert. Die
Auswahl wird im Browser gemerkt, nicht in der Adresse — ein Tablet an der Wand zeigt nach
einem Neustart wieder denselben Grow. Wird der gemerkte Grow ungültig (z. B. gelöscht),
springt die Auswahl automatisch auf den aktiven bzw. jüngsten Grow.

### Sensoren, Geräte und andere Einträge löschen

Für einzelne Einträge wie Sensoren, Geräte, Kameras und Kanäle gilt das folgende Muster.
**Einen ganzen Grow** löschst du dagegen mit einer Namensbestätigung unter
**Mehr → Grows verwalten**; siehe [B.17](#grows-loeschen).

1. Existiert zum Objekt noch **keine** Historie, wird beim ersten Klick sofort und endgültig
   gelöscht.
2. Existiert bereits Historie, verweigert der Server das direkte Löschen und nennt die genaue
   Zahl, z. B.: „Sensor 'Canopy' hat Historie: 4 Messwerte. … Zum Stilllegen ohne
   Datenverlust: mit `enabled: false` markieren." Erst danach erscheint ein zweiter, rot
   hervorgehobener Knopf **„Endgültig löschen"** — erst ein Klick darauf löscht wirklich.

**Löschen ist nicht rückgängig zu machen.** Als datenschonende Alternative gibt es überall
zuerst **Stilllegen** (Sensor/Gerät/Kamera) bzw. **Abschalten** (Benutzer/Kanal): dabei bleibt
die komplette bisherige Historie erhalten, das Objekt liefert nur keine neuen Werte mehr bzw.
wird nicht mehr angesteuert.

---

## B.2 Überblick (`/`)

Die Startseite — der schnelle Überblick über den aktuell gewählten Grow. (Stand der
Oberfläche vom 19.09.2026; der frühere Zustandssatz und die Karten „Aufgefallen" und
„Handlungsempfehlung" gibt es hier nicht mehr — Warnungen liegen unter Alarme, B.10.)

**Ohne angelegten Grow:** „Willkommen bei AutoFlower" mit dem Knopf **„Grow einrichten"**
(führt zu `/start`).

**Kopfzeile:** Name des Grows als Überschrift, rechts die Live-Anzeige (B.1), der Grow-
Umschalter (nur bei mehr als einem Grow) und der Knopf **„Grow verwalten"** (B.17).

**Hinweis „Schutz noch nicht vollständig eingerichtet":** erscheint, solange für den Grow
keine Sicherheitsgrenzen gesetzt sind. Der Knopf **„Jetzt einrichten"** führt zu Einstellungen
→ Sicherheit. Bitte nachholen — ohne Grenzen kann Sie die Anlage bei kritischen Werten nicht
zuverlässig warnen.

**Messwerte:** eine Reihe Kacheln für die wichtigsten Messgrößen der Hauptzone (Zonenname und
„Stand `<Uhrzeit>`" darüber, höchstens vier; steht dort „Gezeigt: 4 von 7", gibt es weitere
Messgrößen unter „Alle Messwerte"). Jede Kachel zeigt:

- die Messgröße und ein **Urteil** gegen den Zielbereich der laufenden Phase: **„Im Ziel"**,
  **„Zu hoch"**, **„Zu niedrig"**, **„Nicht aktuell"** (Sensor meldet zu lange nichts),
  **„Ohne Ziel"** (die Phase nennt keinen Zielbereich), **„Kein Sensor"** oder „Unbekannt",
- den aktuellen Wert mit Einheit,
- eine kleine Verlaufslinie der letzten sechs Stunden („Noch kein Verlauf", solange zu wenig
  Werte vorliegen),
- den Zielbereich und die Veränderung in sechs Stunden (z. B. „+1,2 °C / 6 h"),
- „Sensor gemeldet vor …" — wie alt der letzte Wert ist.

Ein Klick auf eine Kachel öffnet den Klimaüberblick (`/ueberwachung`, B.8b) mit dem gewählten Grow, Messwert, Sensor und Messort. Der zugehörige Zeitverlauf steht dort direkt beim Wert. „Noch keine
Messwerte" heißt: noch kein Sensor hat geliefert („Sensoren einrichten →").

**Geräte:** die Geräte des Grows, getrennt in **„Dimmbare Geräte"** (Ausgang in Prozent) und
**„An/Aus-Geräte"**. Ein Klick auf eine Karte öffnet das Gerät (B.6). Jede Karte zeigt den Zustand („An", „Aus" oder den Prozentwert) und
darunter „Aktiv", „Bereit" oder „Bitte prüfen" (Gerät nicht erreichbar). **„Alle Geräte →"**
öffnet die Geräteseite (B.6). Ohne Geräte: „Noch keine Geräte eingerichtet." mit
**„Geräte einrichten →"**.

**Verlauf:** bis zu acht jüngste Ereignisse der letzten 24 Stunden mit Uhrzeit, Quelle und
Begründung — automatische und manuelle. Die Liste scrollt innerhalb der Karte; die Karte
endet unten auf Höhe der Gerätekarte. **„Vollständiger Verlauf →"** führt zur Timeline (B.4).
„In diesem Zeitraum ist nichts passiert." ist ein guter Zustand. Einen Gieß-Eintrag
legst du im Verlauf an.

**Grow-Zeitlinie:** ein Balken über alle Phasen des Grows, die laufende Phase hervorgehoben,
mit „`<Phase>` · Tag `<n>` · Grow-Tag `<m>`" und einem Symbol für Licht an/aus (mit der Maus
darüber steht der aktuelle Lichtzustand).

---

## B.3 Klimaverlauf (`/charts`)

Zeitverläufe der Messwerte als Diagramm, zusammen mit den automatischen Schaltvorgängen der
Anlage.

**Zeitraum-Auswahl:** 1 h · 6 h · 24 h · 7 d · 30 d · ganzer Grow. Die Wahl wird gemerkt.

**Messgrössen-Auswahl (Mehrfachauswahl):** Temperatur, Feuchte, CO₂, VPD, Blatttemperatur,
Substratfeuchte — jede mit eigener, über alle Diagramme hinweg gleichbleibender Farbe. Ohne
Auswahl: „Keine Größe ausgewählt."

**Das Diagramm:**
- Bei gleicher Einheit teilen sich die Kurven eine gemeinsame Werteachse links.
- Bei unterschiedlichen Einheiten bekommt jede Kurve ihren eigenen Wertebereich, ohne
  Zahlenachse — der Bereich steht stattdessen in der Legende, damit nichts falsch abgelesen
  wird.
- Um jede Kurve legt sich, wo verfügbar, ein schattiertes Band aus Minimum/Maximum je
  Zeitpunkt — so verschwinden kurze Ausschläge nicht im Mittelwert.
- Jeder automatische Schaltvorgang aus dem Protokoll erscheint als senkrechte Linie mit Punkt;
  nicht wirksam gewordene (blockierte) Aktionen werden nicht gezeigt.
- Die Maus über dem Diagramm zeigt eine Fadenkreuzlinie mit den Werten aller aktiven Kurven
  zum jeweiligen Zeitpunkt.
- Bei den drei kürzesten Zeiträumen (1 h/6 h/24 h) erscheint zusätzlich eine gestrichelte
  Prognoselinie, mit Fehlerband, sobald eine Genauigkeit gemessen wurde.
- Es gibt kein Zoomen/Ziehen im Diagramm selbst — der Zeitraum wird ausschliesslich über die
  Knopfreihe oben gewählt.

**Ohne Messwerte im Zeitraum:** „Keine Messwerte im gewählten Zeitraum."

Unter dem Diagramm stehen feste Erklärtexte zu den senkrechten Linien (Schaltvorgänge) und —
falls sichtbar — zur Prognose und ihrem Fehlerband.

---

## B.4 Timeline (`/timeline`)

Chronologischer Verlauf aller Ereignisse eines Grows — automatische Systemereignisse und von
Hand eingetragene Notizen gemeinsam, um z. B. einen Sprung in einer Kurve einzuordnen.

**Eintrag hinzufügen:** Ein Klick auf **„Eintrag hinzufügen"** öffnet ein Formular
(„Ereignis hinzufügen"):
- **Art** (Auswahl) — Gegossen, Gedüngt, Training / Schnitt, Problem entdeckt, Ernte,
  Pflanzen-Update, Notiz. Die Überschrift und das Symbol folgen der gewählten Art.
- **Titel** — optional; ohne Titel wird die Art des Ereignisses verwendet.
- **Notiz** — optional, Freitext. „Nur das festhalten, was später noch wichtig ist."
- **Foto** (optional) — JPEG, PNG oder WebP.
- Knopf **„Speichern"** — Schlägt der Bild-Upload fehl, bleibt der Eintrag trotzdem bestehen.
- Knopf **„Abbrechen"** — verwirft die Eingabe.

**Liste der Ereignisse** (neueste zuerst): Tag im Grow, Titel, Zeitpunkt, Art, Herkunft
(„manuell" oder eine Systemquelle), Text, Bild-Miniaturen (anklickbar für Originalgrösse). Ein
defektes Bild zeigt statt eines kaputten Symbols den Text „Das Bild kann nicht angezeigt werden. Die Datei fehlt
oder ist beschädigt."

**Bearbeiten** ist nur bei selbst erstellten (manuellen) Einträgen möglich — automatische
Systemereignisse lassen sich nur löschen, nicht verändern, weil sie als Beleg dafür dienen,
was die Anlage tatsächlich getan hat.

**Ohne Ereignisse:** „Dein Grow-Verlauf beginnt hier — Noch nichts festgehalten."

---

## B.4a Kamera (`/camera`)

*Hauptmenüpunkt „Kamera".*

Die Kameraseite zeigt, wie sich der Grow entwickelt — nicht nur, wie er gerade aussieht. Ohne
gewählten Grow: „Wähle einen Grow aus." Gibt es noch keine Aufnahme, erscheint „Deine erste
Aufnahme fehlt noch." mit den Knöpfen **„Kamera einrichten"** und **„Bilder öffnen"**.

Drei Reiter:

- **Kamera** — das **aktuellste Bild** in Originalgröße (Klick öffnet es in einem neuen Tab)
  mit Aufnahmezeit, darunter der Knopf **„Jetzt aufnehmen"**. Bei einer Kamera an einem Edge
  Node heißt er **„Aufnahme anfordern"**: der Node holt den Wunsch beim nächsten Abruf ab, das
  Bild erscheint spätestens nach etwa einer Minute. Bei mehreren aktiven Kameras gibt es einen
  Knopf je Kamera. Eine stillgelegte Kamera nimmt nicht auf; schlägt eine Aufnahme fehl,
  erscheint der Grund („Aufnahme fehlgeschlagen: …").
- **Live-Ansicht** — rollierende Einzelbilder, kein Video. Ohne live-fähige Kamera: „Keine
  live-fähige Kamera eingerichtet."
- **Letzte Aufnahmen** — die letzten acht Bilder als Streifen.

Rechts steht **„Mehr aus deinen Bildern"** mit Zeitraffer, Zwei Tage vergleichen und Alle
Aufnahmen (alle drei führen zu B.5).

Denselben Knopf **„Jetzt aufnehmen"** / **„Aufnahme anfordern"** gibt es unter Einstellungen →
Hardware → Kamera, im Bereich **„Bild einstellen"** — dort, um nach dem Ändern von Helligkeit
oder Kontrast sofort ein Bild zu sehen.

---

## B.5 Bilder (`/bilder`)

Kamerabilder ansehen: als Zeitraffer, als Vergleich zweier Tage, und als vollständige Galerie.

**Ohne gewählten Grow:** „Kein Grow gewählt."

Drei Reiter (`Tabs`-Muster wie auf anderen Seiten): **„Zeitraffer"**, **„Zwei Tage"**,
**„Galerie"** — nie gleichzeitig sichtbar (WP-077): wer ein Timelapse laufen lässt, vergleicht
in diesem Moment keine zwei Tage.

### Reiter „Zeitraffer"

- **Auswahl der Bildart:** Tagesbilder (gleiche Uhrzeit) · Intervallaufnahmen · Manuelle
  Aufnahmen · Alle Aufnahmen. Hinweis: „Tagesbilder zur gleichen Uhrzeit machen das Wachstum
  gut sichtbar. Bei allen Aufnahmen zusammen fallen Lichtwechsel stärker auf."
- **„Nur um … Uhr":** wählt je Tag die zeitlich nächstgelegene Aufnahme (Ortszeit) — macht aus
  Intervallbildern eine vergleichbare Tagesreihe.
- Grosse Bildanzeige mit Beschriftung „TAG `<n>` · `<Datum/Uhrzeit>`".
- Knopf **„Abspielen"**/**„Pause"** für automatischen Bildwechsel, Schieberegler zum manuellen
  Wählen (`<Index>` / `<Anzahl>`), Geschwindigkeit 2/4/8/16 Bilder pro Sekunde, Knopf
  **„Vollbild"**/**„Vollbild verlassen"** (folgt auch `Esc` oder einer browsereigenen Taste).
- Statuszeile mit Anzahl und Zeitspanne der Aufnahmen.
- **„Als Videodatei herunterladen (MP4)"** — nur sichtbar, wenn eine Videodatei tatsächlich
  erzeugt werden kann (abhängig davon, ob das nötige Werkzeug auf dem Server verfügbar ist);
  sonst steht dort der Grund, warum nicht.
- **Ohne passende Bilder:** „Für diese Auswahl gibt es noch keine Aufnahmen. Unter Einstellungen
  kannst du Kameras und ihre Aufnahmepläne einrichten. Für automatische Aufnahmen ist ein
  Zeitplan nötig."

### Reiter „Zwei Tage"

Felder **„Tag"** und **„Vergleichstag"** (Tagesnummern), Knopf **„Vergleichen"** — zeigt die
Referenzbilder beider Tage nebeneinander, anklickbar für Originalgrösse. Liefert der Server zu
einem Tag einen Hinweis (z. B. weil kein passendes Bild vorlag), erscheint dieser wörtlich in
Warnfarbe darunter.

### Reiter „Galerie"

Rasteransicht aller Bilder, neueste zuerst (höchstens 200 — für längere Verläufe ist das
Zeitraffer oben da). Klick öffnet Originalgrösse. Jedes Bild lässt sich **löschen** (zweistufiges
Muster, siehe B.1). **Ohne Bilder:** „Noch keine Bilder vorhanden. Unter Einstellungen kannst du
eine Kamera hinzufügen."

---

## B.6 Geräte (`/devices`)

> **Eigener Punkt der Hauptnavigation** (B.1) und zusätzlich über „Mehr" → „Schaltbare
> Geräte" verlinkt. Zeigt **alle** Geräte des gewählten Grows (Grow-Umschalter oben, B.1) mit
> aktuellem Zustand und erlaubt manuelles Schalten.

**Zwei Reiter: „Übersicht" und „Verwalten".** Beide nutzen dieselbe Ansicht — Rollen-Kacheln,
Suche, aufklappbare Geräte-Zeilen (WP-447) —, „Verwalten" zeigt in der aufgeklappten Zeile
zusätzlich das vollständige Bearbeiten-Formular und darüber **„Gerät anlegen"**.

**Kopfzeile der Übersicht:** Zusammenfassung „`<n>` an · `<n>` aus" und, falls zutreffend,
„· `<n>` nicht erreichbar" / „· `<n>` nicht aktiv". Antwortet mindestens ein aktives Gerät
nicht, erscheint zusätzlich ein Hinweis „Ein Gerät antwortet nicht"/„Mehrere Geräte antworten
nicht" mit den Namen und dem Satz „Ob diese Geräte gerade an oder aus sind, ist unbekannt."

**Rollen-Kacheln:** eine Kachel je Rolle mit vorhandenen Geräten — „Beleuchtung", „Lüftung",
„Klima", „Bewässerung", „Ohne Rolle" — mit Symbol, Anzahl Geräte und Zustand
(„`<n>` nicht erreichbar", sonst „`<n>` an" oder „Aus"). Klick öffnet die Geräte dieser Rolle
als Liste; **„← Alle Rollen"** führt zurück. Das **Suchfeld** sucht rollenübergreifend über
alle Gerätenamen und zeigt Treffer mit Rollen-Etikett.

**Jede Geräte-Zeile** zeigt Symbol, Name, Rolle (bzw. beim Suchergebnis die Rollen-Etikett),
Zeitpunkt der letzten Änderung, Zustand mit Punkt und Text (**„An"**, **„Aus"**, **„Nicht
aktiv"** oder **„Unbekannt"**, bei laufendem dimmbaren Gerät zusätzlich der Prozentwert) und
„bestätigt `<Zeit>`" (wann der Zustand zuletzt bestätigt wurde). Aufklappen öffnet die Karte
**„Bedienen & Details"** (Reiter „Übersicht") bzw. **„Bearbeiten"** (Reiter „Verwalten").

**„Bedienen & Details" (Übersicht):**
- Bei nicht nutzbarem Gerät zuerst der Treiberfehler bzw. Gesundheitsdetail als Fehlerzeile.
- Dimmbare Geräte: ein **Stepper** (Minus/Plus, Wert in der Mitte antippbar für Direkteingabe)
  statt eines Schiebereglers (WP-352). Meldet der Treiber feste Stufen (bei AC Infinity: 0 =
  aus, dann 1–10), zeigt der Stepper „Stufe `<n>`" und zählt in Stufen; sonst „`<n>` %". Beim
  Stufenwechsel vibriert ein unterstütztes Endgerät kurz. Jeder Tap zeigt sofort den neuen
  Wert, geschaltet wird aber erst 350 ms nach dem letzten Tap — mehrfaches schnelles Antippen
  löst einen Schaltvorgang aus, nicht einen je Tap. Nicht dimmbare Geräte haben die Knöpfe
  **„Aus"**/**„An"**.
- Dropdown **„Rolle"** (wirkt sofort, keine Bestätigung nötig).
- Kleine technische Zeile: Geräte-ID · Treibertyp · Zone, bei stillgelegtem Gerät zusätzlich
  „stillgelegt".
- Tabelle **„Zustand"**: aktueller Ausgang, Leistung in W (falls bekannt), Gesundheit (mit
  Detailtext), „Zuletzt gesehen", „Letzte Änderung".
- Aufklappbare Unterkarte **„Änderungshistorie"**: Tabelle der Schaltungen dieses Geräts
  (Zeit, Ausgelöst durch, Änderung, Grund, Ergebnis) — dieselbe Quelle wie die Timeline
  (B.13), hier auf das Gerät gefiltert; lädt erst beim Aufklappen.
- Bearbeitungsfelder **Name**, **Zone**, **Ausgang min %**, **Ausgang max %** (Hinweis, wenn
  der Treiber technisch weniger erlaubt, als eingetragen ist), darunter Speichern/Verwerfen,
  **„Stilllegen"**/**„Wieder aktivieren"** und **„Löschen"** (zweistufiges Muster, B.1).

**„Bearbeiten" (Verwalten):** dasselbe vollständige Formular wie beim Anlegen eines Geräts
(Name, Zone, Node, Treiber, Grenzen usw.), statt der Bedienelemente oben.

**Wichtig: kein direktes Schalten.** Jeder Wunsch läuft durch die Sicherheitsprüfung der
Anlage (ADR-0004) und erscheint sofort als Hinweiszeile — wörtlich vom Server, zum Beispiel
„erlaubt", „begrenzt auf `<n>` % statt `<n>` % (`<Grenze>`): `<Detail>`" oder „blockiert
(`<Grenze>`): `<Detail>`". Ein begrenztes oder blockiertes Ergebnis ist **kein Fehler**,
sondern eine bewusste Sicherheitsentscheidung — das steht auch als feststehender Hinweistext
unter der Übersicht: „Jede Geräteänderung wird auf deine Sicherheitsgrenzen geprüft und
protokolliert. Wird eine Änderung begrenzt oder blockiert, schützt die Anlage damit deine
festgelegten Grenzen." Es gibt keinen Bestätigungsdialog beim Schalten selbst; der Klick wirkt
sofort, die Sicherheitsprüfung passiert danach auf dem Server.

**Ohne Geräte:** „Noch kein Gerät eingerichtet."

---

## B.7 Automation (`/automations`)

> **Erreichbar über Mehr → Automation → Regeln.** Diese Gruppe erscheint nur, wenn die Anlage
> Geräte steuern darf (B.1): jede Regel braucht ein eigenes Gerät, ohne eines gibt es nichts,
> was eine Regel tun könnte.

**Seit WP-264 lässt sich eine Regel hier vollständig anlegen, ändern und löschen** —
vorher eine reine Leseansicht, deren Formular über die Programmierschnittstelle
(`docs/DEVELOPMENT.md`) bedient werden musste.

**Knopf „Automatisierungs-Wizard" (WP-299)** oben rechts: geführte Ersteinrichtung für einen
Grow, dessen Geräte schon konfiguriert sind. Schlägt anhand der laufenden Phase, ihrer
Zielwerte, des Lichtplans und der vorhandenen Geräte einen ganzen Regelsatz mit sinnvollen
Vorgaben vor (eine Zeile je Vorschlag, mit Kurzbeschreibung, an-/abwählbar und teils
anpassbar); **„`<n>` Regel(n) anlegen"** übernimmt nur die angehakten. Fehlt etwas dafür
(kein laufendes Stadium, keine Zielwerte, kein zugewiesenes Gerät), listet „Für Vorschläge
fehlt noch:" die fehlenden Voraussetzungen. Jede übernommene Regel bleibt danach im gewohnten
Formular weiter bearbeitbar — der Wizard ist ein Vorschlag, keine eigene Regelart.

**Regel anlegen:** ein Satz-Formular — zuerst der **Auslöser**: „Ein Messwert" (wie
bisher) oder **„Ein Uhrzeitfenster"** (WP-292). Bei „Ein Messwert": „Wenn diese
Messgrösse in dieser Zone einen zu hohen/niedrigen Wert hat" → „Schalten (an/aus)"
(braucht getrennte Ein-/Ausschaltschwelle, sonst flattert das Gerät um den Grenzwert)
oder „Auf Prozentwert stellen" (setzt den Ausgang bei Bedingung, stellt ihn aber
**nicht** von selbst zurück, sobald die Bedingung nicht mehr gilt — für ein Gerät, das
von selbst wieder ausschalten soll, ist „Schalten (an/aus)" die richtige Wahl). Bei „Ein
Uhrzeitfenster": „Von"/„Bis" (darf über Mitternacht gehen, z. B. 22:00 bis 06:00) — das
Gerät schaltet direkt zwischen diesen Uhrzeiten an und ausserhalb wieder aus, **ohne**
Sensor und **ohne** den Lichtplan der Phase zu berühren (dafür siehe B.16.9, Lichtplan).
Beide Formen dann → **Ziel: „Ein Gerät" oder „Alle Geräte einer Rolle"**
(WP-267), **„Freigabeschwelle: über/unter (optional)"** (WP-433: hält den Ausgang, bis der
Wert diese Grenze erreicht, statt sofort loszulassen, sobald er knapp unter/über der
Auslöseschwelle liegt — sinnvoll, wenn ein PID-Regler dasselbe Gerät steuert; leer = altes
Verhalten), Mindestpause, Priorität. **„Jetzt prüfen"** rechnet die Regel vor dem Speichern
gegen den aktuellen Zustand durch und zeigt, ob sie **jetzt** ausgelöst hätte.

**„Alle Geräte einer Rolle" ist die „Gruppe von Geräten"** aus einem naheliegenden
Wunsch — zwei Umluftventilatoren im selben Zelt zusammen schalten, ohne für jeden eine
eigene Regel zu pflegen. Es ist kein eigenes Gruppen-Konzept, sondern dieselbe Rolle,
die auf `/devices` je Gerät zugewiesen wird. Beispiel: zwei Geräte mit Rolle „Abluft" —
eine Regel „Temperatur über 28 °C → Rolle Abluft an" schaltet beide, unabhängig
voneinander: ein Ventilator, der schon läuft, bleibt einfach an, der andere springt an.
Ein später hinzugefügtes drittes Abluftgerät wird automatisch mitgeschaltet, ohne die
Regel erneut zu speichern. Bei diesem Ziel zeigt „Jetzt prüfen" eine Zeile **je
betroffenem Gerät**.

**Tabelle je Regel:** Statuspunkt (grün = aktiv **und** greift gerade, grau =
deaktiviert oder greift gerade nicht — mit Begründung darunter, laufend
aktualisiert), Name mit Kurzbeschreibung, wie oft schon ausgelöst, Zeitpunkt der
letzten Auslösung. Ein Klick auf „Bearbeiten" öffnet dasselbe Formular mit den
gespeicherten Werten, dort auch Deaktivieren/Aktivieren und Löschen.

**Ohne Regeln:** „Noch keine Regeln angelegt. Mit Regeln kannst du angeschlossene Geräte
automatisch steuern. Dafür brauchst du mindestens ein eigenes Gerät."

**Karte „Logikprüfung"** (unterhalb der Regelliste, nur wenn Regeln existieren): Knopf
**„Regelsatz prüfen"** rechnet alle Regeln dieses Grows zusammen mit den Sicherheitsgrenzen und
den Lichtplänen der Phasen durch — unabhängig vom aktuellen Messwert. Findet z. B. Regeln auf
demselben Gerät, die sich nicht zuverlässig kombinieren, oder Zielwerte jenseits der
Sicherheitsgrenzen. Ohne Befund: „Keine Auffälligkeiten gefunden. (`<n>` Regeln geprüft)"; sonst
je Fund eine Zeile mit Schweregrad-Etikett und Text.

**Wichtig für das Verständnis:** Eine Regel schaltet nie „direkt" ein Gerät — jeder Vorschlag
durchläuft dieselbe Sicherheitsprüfung wie eine manuelle Schaltung auf der Geräteseite, das
Ergebnis erscheint in der Timeline im Reiter „Geräteaktionen".

---

## B.8 Erfahrung / Digital Twin (`/digital-twin`)

Zeigt, was die Anlage über die Wirkung der eigenen Geräte auf das Klima **dieses konkreten**
Grows weiss — aus gemessener Vergangenheit, nicht aus einem Lehrbuch.

**Der Menüpunkt hiess bis zum 2026-09-02 „Lernen".** Der Name versprach mehr, als die Seite
tut: hier wird kein Modell trainiert, sondern der Median über vergangene, tatsächlich
nachgemessene Schaltvorgänge gebildet — mit Stichprobenzahl, Unsicherheit und Zeitraum
daneben. Das ist Erfahrung, kein Lernen.

**Die Seite braucht eigene Geräte.** Gelernt wird ausschliesslich aus dem Audit-Log dieser
Anlage — also aus Schaltvorgängen, die sie selbst ausgeführt und danach nachgemessen hat.
Was ein fremder Controller tut (Spec §77), steht dort nicht drin: die Tabellen bleiben dann
leer, und das ist keine Ungenauigkeit, sondern die richtige Auskunft.

**Vier Reiter (WP-377): „Erfahrung", „Prognosen", „Details", „Erweitert".** Zwei frühere
Reiter „Umgebung" und „Geräte" entfielen — sie zeigten dieselben Werte wie Überwachung (B.8b)
und Geräte (B.6) ein zweites Mal, ohne das gelernte Modell selbst zu erklären.

**Reiter „Erfahrung":** Einleitungstext („AutoFlower nutzt diese Erfahrung derzeit zur
Bewertung, ob Geräteaktionen die erwartete Wirkung hatten. Die laufende Klimaregelung wird
dadurch noch nicht angepasst."). Ohne jede Erfahrung: „AutoFlower hat noch keine bewerteten
Geräteaktionen für diesen Grow. Sobald Regeln oder manuelle Schaltungen wirken und ihre Wirkung
gemessen wird, sammelt sich hier Erfahrung — von selbst, ohne dass du etwas tun musst." Sonst:
„AutoFlower hat aus `<n>` bewerteten Geräteaktionen `<n>` belastbare Zusammenhänge gelernt."
Je gelernter Wirkung eine Zeile in Klartext (Richtung, Effekt, Stichprobenanzahl und Güte).
Darunter, falls vorhanden, **„AutoFlower sammelt noch Erfahrung"**: Geräte/Messgrössen-Paare
unterhalb der Mindestanzahl (Vorgabe 4), mit Stichprobenstand „`<n>` von mindestens `<n>`
Aktionen" — Hinweis „Du musst nichts auslösen."

**Reiter „Prognosen":** neu gegenüber der alten Kartenansicht. Karte **„Wie gut sind die
Prognosen?"** — Trefferquote je Messgrösse („`<n>` % zutreffend", Anzahl zutreffend/daneben/
nicht prüfbar); ohne ausgewertete Prognose: „Noch keine ausgewertete Prognose." Karte
**„Prognosen"** mit Erklärung „Eine Prognose sagt voraus, ob ein Wert das Zielband verlässt.
Sie schaltet nichts und wird später daran gemessen, ob sie stimmte." Liste je Prognose:
Messgrösse, „Verlässt das Zielband"/„Bleibt im Zielband", Zeitpunkt und vorhergesagter Wert,
Status **offen**/**zutreffend**/**daneben**/**nicht prüfbar**.

**Reiter „Details":** Tabelle **„Details je gelernter Wirkung"** — je Gerät/Messgrösse die
erwartete Änderung bei +10 % Ausgang mit Einheit, Unsicherheit (`±`), Anzahl Messungen,
Einschätzung, Modellgewicht in %, Zeitraum und Verfahren. Ohne Modell: „Noch keine gelernte
Wirkung — siehe Reiter „Erfahrung" für den Lernfortschritt." Feststehender Hinweis:
„Modellgewicht ist keine Erfolgswahrscheinlichkeit, sondern eine Mischgröße aus Anzahl der
Messungen und relativer Unsicherheit. Die laufende Klimaregelung nutzt diesen Wert derzeit
nicht — das Modell bewertet Aktionen im Nachhinein, beeinflusst aber noch keine Steuerung."

**Reiter „Erweitert":** Knopf **„Erfahrung aus Protokoll neu berechnen"** stösst einen Lernlauf
aus dem Protokoll an. Normalerweise wird er nicht gebraucht: gelernte Wirkungen werden
automatisch neu berechnet, sobald eine neue Geräteaktion bewertet wurde; der Knopf ist für die
gezielte Diagnose gedacht, zum Beispiel nach einem manuellen Eingriff im Aktionsprotokoll. Nach
dem Lauf erscheint eine Zusammenfassung sowie, falls vorhanden, Listen „Neu", „Verändert" und
„Entfernt".

---

### Eine USB-Kamera anschliessen

**Anstecken, in der Oberfläche auswählen, fertig.** Es muss kein Gerätepfad herausgesucht
und nirgends eingetragen werden.

1. Kamera per USB anstecken.
2. Einmalig — und nur, wenn die Anlage von vor September 2026 stammt — den Backend-Dienst
   mit der aktuellen `docker-compose.yml` neu starten:

   ```bash
   docker compose -f docker/docker-compose.yml up -d backend
   ```

   Sie enthält seither die Zeile `device_cgroup_rules: "c 81:* rmw"`. Damit darf der Hub
   Videogeräte öffnen — **alle**, nicht ein vorher benanntes, und andere Geräteklassen
   weiterhin nicht.
3. Unter *Einstellungen → Hardware → Kamera hinzufügen* steht oben das Feld **Kamera**. Es
   sucht beim Öffnen und listet, was angeschlossen ist, mit Klarnamen — etwa „Logitech
   BRIO". Auswählen, ID und Name vergeben, speichern.
4. „Jetzt aufnehmen" testet die Verbindung sofort.

**Warum kein Gerätepfad?** `/dev/video0` ist keine Eigenschaft der Kamera, sondern eine
Reihenfolge: die Nummer vergibt der Kernel beim Anstecken. Ein anderer USB-Port, ein
Neustart mit angestecktem Stick — und dieselbe Kamera heisst `/dev/video2`. Gespeichert
wird deshalb die Identität der Kamera (Hersteller, Modell, Seriennummer); den Pfad sucht
die Anlage bei jeder Aufnahme neu. **Umstecken ist damit folgenlos**, auch im laufenden
Betrieb.

**Nicht jeder Eintrag der Liste liefert Bilder.** Eine Webcam belegt oft mehrere Knoten
(Bild, Metadaten, ggf. Infrarot); zur Auswahl steht nur, was MJPG liefert. Schon
eingerichtete Kameras werden ausgeblendet — eine USB-Kamera erlaubt meist nur einen
Nutzer gleichzeitig, zweimal angelegt scheitern beide.

**Findet die Suche nichts**, sagt sie warum. Der häufigste Grund ist nicht die Kamera,
sondern ein Backend, das noch ohne die Zugriffsregel läuft (Schritt 2).

**Bekannte Einschränkung:** mit `BACKEND_TARGET=prod` läuft der Hub als Benutzer ohne das
Recht, Gerätedateien anzulegen; die Suche meldet dann fehlenden Zugriff. Die Vorgabe
`BACKEND_TARGET=dev` ist nicht betroffen (WP-092).

---

## B.8b Überwachung (`/ueberwachung`)

**Die Seite, die eine Frage beantwortet: stimmt es gerade?** Sie geht dabei von der
**Phase** aus, nicht von den Messwerten — und das ist der Unterschied zum Dashboard.

Das Dashboard zeigt, was gemessen wird, und den Zielbereich daneben. Diese Seite geht
jede Grösse durch, die die laufende Phase *vorschreibt*, und fragt, wie es darum steht.
Damit kennt sie einen Zustand, den eine Liste der Messwerte nicht kennen kann: eine
Grösse mit Zielbereich, für die es **keinen Sensor** gibt. In einer Messwertliste fehlt
sie einfach — und der Zielbereich sieht aus wie einer, der eingehalten wird.

**Kopfzeile:** Phase mit Tag, dahinter „Lichtphase" oder „Dunkelphase" (aus dem
gemessenen bzw. eingestellten Lichtstatus).

**Zusammenfassung** (farbiger Balken oben, mit Ampel-Symbol) zeigt einen von fünf festen
Sätzen: „Die Verbindung ist unterbrochen" (letzter Abruf fehlgeschlagen), „Ein/Mehrere
Messwerte liegen außerhalb des Sollbereichs" (mind. eine Grösse zu hoch/zu niedrig),
„Alle gemessenen Werte liegen im Soll" (alles vollständig geprüft und in Ordnung) oder
„Die Einschätzung ist noch nicht vollständig" (Phase fehlt, keine Messwerte, oder
mindestens eine Grösse ohne Sensor/veraltet/unbewertet). Ein unvollständiges Bild zählt
ausdrücklich **nicht** als „alles in Ordnung" — das wäre die gefährlichere der beiden
Lügen.

**Messwertkarten** — eine je Grösse mit Zielbereich und aktuellem oder früherem Wert:
- **Zustand**, mit Symbol: *Im Soll*, *Zu hoch*, *Zu niedrig*.
- der aktuelle Wert,
- der **eingestellte Bereich** (tags ein anderer als nachts) oder der Hinweis, dass für
  diesen Wert noch kein Sollbereich eingestellt ist,
- der **Anteil der letzten 24 Stunden im eingestellten Bereich**, oder „noch ohne
  ausreichende Daten".

**Messdetails** (Ausklappung je Karte, WP-270): Erklärtext, letzte Messung, Abweichung
vom Soll (wenn ausserhalb) und die Veränderung der letzten 10 Minuten (wenn sie
nennenswert ist). Liefert ein Sensor die Grösse, steht hier zusätzlich dessen
**Lebenszeichen** — wann er zuletzt einen Wert geschickt hat — und dasselbe
Balkendiagramm über die letzten 24 Stunden, das unter „Knoten" den Datenfluss zeigt. So
sieht man ohne Seitenwechsel, ob ein „zu hoher" oder „veralteter" Wert an der Messgrösse
liegt oder am Knoten dahinter.

**Karte „Noch nicht vollständig bewertet"** erscheint nur, wenn es etwas zu klären gibt:
fehlende Phase (mit Link „Phase prüfen"), gar keine Messwerte, oder je Grösse mit Lücke
eine Zeile — *Sensor fehlt* (Zielbereich ohne passende Sonde, z. B. CO₂ oder EC), *Nicht
aktuell* (Sensor liefert, aber veraltet — Verbindung/Stromversorgung prüfen) oder *Noch
nicht bewertet* (Sensor liefert, aber kein Sollbereich eingestellt, mit Link „Sollbereich
einstellen"). **Diese Grössen werden nicht überwacht**, und ohne diese Karte sähe genau
das aus wie „alles in Ordnung".

**Klimaverlauf:** darunter die Charts derselben Messgrössen über die Zeit (dieselbe
Komponente wie unter Klimaverlauf, B.3), ohne die Seite wechseln zu müssen.

### Was diese Seite nicht tut

Sie steuert nichts und schlägt nichts vor. Sie ist für den Fall gebaut, in dem Licht und
Lüfter einem Hersteller-Controller gehören und die Plattform beobachtet (Spec §77).

---

## B.8a AI-Modus (`/ai-modus`)

> **Erreichbar über Mehr → Automation → Klima-Automatik** (nur bei steuerbaren Geräten, B.1).
> Ohne eigene schaltbare Geräte mit Rollen (`exhaust`, `circulation`, …) kann der Modus nichts
> tun.

Die Betriebsart, in der die Anlage die Zielwerte der laufenden Wachstumsphase **selbst
hält** — Temperatur, Feuchte, Umluft, Licht.

**Was der Modus tut, und was nicht.** Er erzeugt **Regeln**, keine Schaltbefehle. Aus der
Phase, ihren Zielwerten und der Rolle jedes Geräts entsteht ein Regelsatz, und der läuft
über denselben Weg wie jede von Hand geschriebene Regel: Rule Engine → Safety Policy →
Gerät → Protokoll. Deshalb ist auf dem Reiter „Regelsatz" wörtlich nachlesbar, was gerade
passiert. Er regelt **nicht**: Bewässerung, CO₂-Dosierung, pH und EC. Deren Zielbereiche
werden überwacht, und beim Einschalten steht das als Hinweis da.

**Voraussetzung sind Geräterollen.** Unter *Geräte* (`/devices`) bekommt jedes Gerät eine
Rolle — `exhaust`, `circulation`, `heater`, `humidifier`, `light` und so weiter. Ohne
Rolle ist ein Gerät für den Modus unsichtbar. **Pflicht sind Abluft und Umluft:** die
Abluft ist das einzige Stellmittel, das Temperatur *und* Feuchte senkt, und ohne Umluft
ist die gemessene Feuchte nicht die, die die Pflanze am Blatt erlebt.

**Reiter „Zustand":**
- Karte **„Betriebsart"** — eingeschaltet/ausgeschaltet, Autonomie-Level, laufende Phase
  mit Tag. Knopf „Modus einschalten" (gesperrt, solange die Startprüfung nicht bestanden
  ist) und „Regelsatz neu bauen".
- Karte **„Kann der Modus starten?"** — die Startprüfung, mit **allen** offenen Punkten auf
  einmal: fehlende Phase, unbesetzte Pflichtrolle, Sensor ohne Messwerte, fehlende
  Sicherheitsgrenzen. Darunter Hinweise, die den Start nicht verhindern (etwa: keine
  Heizung vorhanden — dann regelt der Modus nur in eine Richtung).
- Karte **„Zielwerte für heute"** — die **interpolierten** Werte, nicht die rohen aus der
  Phase. In der späten Blüte werden Temperatur und Feuchte über die Wochen abgesenkt;
  hier steht, was heute gilt. Je Grösse ist vermerkt, ob sie geregelt oder überwacht wird.

**Reiter „Steuerungsaufgaben":** jede erzeugte Regel, verständlich gruppiert, mit Name,
Begründung ihrer Schwellen, Priorität und letzter Auslösung. Die Begründung ist der
Punkt: dort steht zum Beispiel „Für ein gesundes Verdunstungsklima der Pflanze
(Fachbegriff VPD) läge die Luftfeuchte bei aktuell 24 °C zwischen 42 und 48 %. Diese
Phase erlaubt 45–60 %, darum wird tatsächlich auf 45–48 % geregelt." Jede Schwelle ist
damit bis zu ihrem Ursprung nachvollziehbar, ohne Vorwissen zu VPD oder kPa
vorauszusetzen.

**Reiter „Phasen-Vorlage":** eine der mitgelieferten Vorlagen auf den Grow anwenden.
Mitgeliefert sind „Photoperiodisch · Erde · Standard" (neun Phasen von der Keimung bis
zur Fermentation) und „Automatik · Standard" (sieben Phasen, durchgehend 18/6 — eine
Automatiksorte wechselt nach Alter, nicht nach Lichtlänge). Die Phasen werden **kopiert**:
ein laufender Grow ändert sich nicht, wenn die Vorlage später bearbeitet wird. Anwenden
**ersetzt** vorhandene Phasen.

### Der Trockenlauf — der empfohlene Einstieg

Bei **Autonomie-Level 0 bis 2** erzeugt der eingeschaltete Modus den vollständigen
Regelsatz, aber **abgeschaltet**: nichts wird geschaltet. Man sieht auf dem Reiter
„Regelsatz" genau, was die Anlage täte. Erst ab Level 3 handelt sie. Das ist kein
Sonderfall, sondern der vorgesehene Weg hinein.

### Simulationsmodus — mitrechnen, ohne die Kontrolle zu haben

> Einstellbar unter „Grow einrichten" → „Simulationsmodus" (`PUT /ai-mode/{grow_id}/simulation`).

Anders als der Trockenlauf oben (der nur bei **niedriger Autonomiestufe** greift und den
Modus selbst voraussetzt): der Simulationsmodus ist ein **eigener Schalter**, unabhängig
davon, ob die Klima-Automatik überhaupt eingeschaltet ist oder welche Autonomiestufe
gilt. Er rechnet **fortlaufend** mit, was der Regelsatz gerade täte, und schaltet dabei
nie ein Gerät.

**Wofür er gedacht ist.** Wer die Anlage gerade mit einem Referenzgerät fährt (z. B.
einem AC-Infinity-Controller im eigenen Automatikmodus) und trotzdem sehen will, wie
unser Regelsatz entschieden hätte — zum Vergleichen, ohne die Geräte dafür abzugeben.
Der Trockenlauf oben beantwortet „was tut die Automatik, sobald ich ihr die Geräte
gebe"; der Simulationsmodus beantwortet „was täte sie **jetzt gerade**, während etwas
anderes die Geräte führt".

**Wo das Ergebnis erscheint.** In der Grow-Timeline, klar als **„Simulation"** markiert
und im Konjunktiv formuliert — „hätte Abluft auf 50 % gestellt", nicht „Abluft auf 50 %
gestellt". Das ist kein optisches Detail: daneben stehen echte Schaltungen, und der
Wortlaut allein sagt schon, dass hier nichts passiert ist.

**Fortlaufend, nicht rückwirkend.** Der Modus beginnt beim Einschalten und rechnet von
da an vorwärts, alle paar Minuten ein Stück weiter. Er holt **keine** ältere Historie
nach — wer wissen will, was der Regelsatz vor Tagen oder Wochen getan hätte, braucht den
Regel-Backtest (Entwicklerwerkzeug, nicht Teil der Oberfläche).

**Kann er versehentlich etwas schalten?** Nein. Der Simulationsmodus hat keinen Zugriff
auf die Actuation Gateway, die Safety Policy oder einen Gerätetreiber — strukturell, nicht
nur der Absicht nach: der zuständige Code importiert diese Pakete gar nicht.

### Was beim Ausschalten passiert

Die Regeln des Modus werden entfernt, von Hand angelegte bleiben unberührt. **Die Geräte
bleiben auf ihrem letzten Stand** — der Modus fährt beim Ausschalten nichts zurück. Ein
Schaltvorgang in dem Moment, in dem man die Kontrolle zurücknimmt, wäre genau der, den
niemand angeordnet hat.

### Phasenwechsel

Der Regelsatz gilt nur für seine Phase und wird beim Wechsel automatisch neu gebaut
(auch der Reglerzustand wird verworfen). Ist der geplante Tag einer Phase erreicht,
erscheint auf dem Reiter „Zustand" ein Hinweis — als **Vorschlag**. Der Wechsel in die
Blüte hängt an der Grösse der Pflanze, das Ende der Blüte an den Trichomen; ein
Kalendertag ist ein Anlass nachzusehen, kein Befund.

### Die Autonomiestufen 0 bis 5 im Detail

> Diese Vertiefung war bisher eine eigene Datei (`docs/AUTOMATIKSTUFEN.md`) und ist jetzt Teil des Handbuchs, direkt bei der Oberfläche, die sie erklärt.

Stand: 16. September 2026. Geprüfter Code: `501166b`.

Diese Anleitung beschreibt das tatsächlich implementierte Verhalten von AutoFlower.
Die Namen entsprechen den Einstellungen der Oberfläche. Die ältere Spezifikation
verwendet teilweise andere Namen und beschreibt an einigen Stellen ein weitergehendes
Zielbild. Solche Unterschiede werden hier ausdrücklich benannt.

#### 1. Die drei getrennten Einstellungen

**Die Automatikstufe beantwortet, wer handeln darf. Eine Regel beschreibt, wann und
wie gehandelt wird. Der KI-Modus erzeugt einen zusammenhängenden Regelsatz.**

Eine Stufe allein richtet keine vollständige Klimasteuerung ein. Insbesondere erzeugt
das Umschalten auf Stufe 5 nicht automatisch die Regeln des KI-Modus.

| Baustein | Aufgabe | Beispiel |
|---|---|---|
| Automatikstufe | Erlaubnisse für Empfehlungen und automatische Eingriffe | Stufe 3 verlangt eine menschliche Freigabe für die Ausführung einer Empfehlung. |
| Aktive Automationsregeln | Wiederkehrende Steuerung nach festgelegter Logik | Heizung unter einer Temperatur einschalten und beim Zielwert ausschalten. |
| KI-Modus | Regeln aus Phase, Zielwerten und Geräterollen erzeugen | Temperaturregelung, Feuchteregeln, Grundlast und Lichtplan gemeinsam aufbauen. |

Daneben gibt es den **Betriebsumfang der Installation**: nur überwachen oder Geräte
steuern. Dieser gilt für die ganze Installation. Beim Umstellen auf nur überwachen
setzt die Anwendung die Grows auf Stufe 0 und blendet die Gerätebedienung aus. Die
Automatikstufe selbst wird dagegen je Grow gespeichert.

```mermaid
flowchart TD
    A[Anlage einrichten] --> B[Sensoren und Messwerte]
    A --> C[Geräte, Rollen und Ausgangsgrenzen]
    A --> D[Phase, Ziele und Lichtplan]
    A --> E[Sicherheitsgrenzen]
    B --> F[Beobachtungen und Empfehlungen]
    C --> F
    D --> F
    C --> G[KI-Modus separat einschalten]
    D --> G
    E --> G
    G --> H[Erzeugte Automationsregeln]
    I[Manuell eingerichtete Regeln] --> J[Regel-Engine]
    H --> J
    K[Automatikstufe] --> L[Erlaubnisprüfung]
    F --> M[Freigabe oder Autopilot]
    M --> L
    J --> L
    E --> L
    L --> N[Geräteaktion und Protokoll]
```

Der Ausdruck „Vorschlag“ hat zwei Bedeutungen: Die Regel-Engine berechnet intern einen
Schaltwunsch, der unmittelbar geprüft wird. Eine **Empfehlung in der Oberfläche** ist
dagegen ein gespeicherter Vorgang mit Begründung und Status. Nicht jeder interne
Schaltwunsch landet als Empfehlung mit einem Freigabeknopf in der Oberfläche.

#### 2. Alle Stufen im Vergleich

| Verhalten | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| Messwerte erfassen und anzeigen | Ja | Ja | Ja | Ja | Ja | Ja |
| Bestehende aktive Regeln dürfen schalten | Nein | Ja | Ja | Ja | Ja | Ja |
| Neue Empfehlungen erzeugen | Nein | Nein | Ja | Ja | Ja | Ja |
| Empfehlung annehmen oder ablehnen | Alte Einträge bleiben erhalten | Alte Einträge bleiben erhalten | Ja | Ja | Ja | Ja |
| Konkrete Empfehlung per Ausführen umsetzen | Nein | Nein | Nein | Ja | Ja | Ja |
| Neue konkrete Geräteempfehlung selbst ausführen | Nein | Nein | Nein | Nein | Mit ausdrücklich gesetztem Gerätebereich | Auch ohne zusätzlichen Gerätebereich |
| Dauerregel aus einer Empfehlung selbst anlegen und aktivieren | Nein | Nein | Nein | Nein | Nein | Nein |
| KI-Modus beim Einschalten | Deaktivierte Regeln | Deaktivierte Regeln | Deaktivierte Regeln | Aktive Regeln | Aktive Regeln | Aktive Regeln |

„Ja“ ist eine Erlaubnis, keine Erfolgsgarantie: Eine unpassende Bedingung, ein nicht
erreichbares Gerät oder eine Sicherheitsprüfung kann eine Aktion verhindern.

**Beobachtungen sind derzeit keine scharfe Grenze zwischen 0 und 1.** Die periodische
Analyse und Prognose laufen für aktive Grows ohne Prüfung der Automatikstufe. Auch
Alarme sind kein Privileg höherer Stufen. Die klare Laufzeitgrenze zwischen 0 und 1
ist die Erlaubnis für regelbasierte Geräteaktionen.

Anders gesagt: Die Anlage sammelt und analysiert auf Stufe 0 bereits Daten. Stufe 1
schaltet nicht das „Denken“ ein, sondern erlaubt vorhandenen aktiven Regeln zu handeln.
Stufe 2 erlaubt erstmals, aus der Analyse neue Empfehlungen abzuleiten. Welche
Analyseergebnisse dabei entstehen, wie sie gespeichert werden und was beim Löschen
eines Grows geschieht, erklärt [Analyse und Datenlebenszyklus](ANALYSE_UND_DATENLEBENSZYKLUS.md).

#### 3. Gemeinsame Voraussetzungen

##### 3.1 Sensoren und Daten

Für Überwachung müssen Sensoren dem Grow zugeordnet sein und Messwerte liefern. Für
eine sensorgesteuerte Regel muss die benötigte Messgröße verfügbar sein. Historische
Analysen benötigen ausreichend Verlauf; eine frisch eingerichtete Anlage kann noch
keine belastbare Aussage über mehrere Nächte oder längerfristige Gerätewirkung machen.

Ein Zeitplan benötigt dagegen primär eine korrekte Uhr und Zeitzone. Die
Sicherheitsprüfung behandelt zeitgesteuerte Aktionen ohne Messwertabhängigkeit anders
als sensorgestützte Aktionen.

##### 3.2 Geräte und Rollen

Für tatsächliche Steuerung braucht es eingerichtete, aktivierte und erreichbare Geräte
mit passendem Treiber. Steuerungsart und Grenzen müssen stimmen: Eine Ein-/Aus-Steckdose
ist kein stufenlos regelbarer Dimmer.

Bei Regeln mit direkter Gerätezuordnung ist eine Rolle nicht zwingend. Für den
KI-Modus und rollenbasierte Vorschläge ist sie wesentlich: Erst die Rolle sagt dem
System, ob ein Gerät heizt, entfeuchtet, befeuchtet oder Luft austauscht. Ein Gerätename
allein ersetzt diese Zuordnung nicht.

##### 3.3 Phase und Ziele

Eine manuell definierte Regel mit festen Schwellen benötigt nicht grundsätzlich ein
komplettes Phasenprofil. Ein PID-Regler, der auf den Phasensollwert regelt, benötigt
diesen Sollwert jedoch. Der KI-Modus benötigt eine laufende Phase mit Zielwerten.

Diese drei Zahlenarten sind zu unterscheiden:

| Einstellung | Bedeutung | Wirkung |
|---|---|---|
| Zielwert und Zielband | Gewünschtes Klima | Grundlage für Regelung, Bewertung und Vorschläge |
| Regelschwelle | Auslöser einer bestimmten Regel | Löst eine konkrete, konfigurierte Aktion aus |
| Sicherheitsgrenze | Begrenzung zulässiger Aktionen oder Alarmbedingung | Begrenzt oder blockiert Eingriffe; ersetzt keine Regel |

Ein eingetragener Feuchte-Maximalwert bedeutet deshalb nicht automatisch, dass ein
Lüfter eingeschaltet wird. Dafür muss ein Steuerungsweg eine passende Aktion anfordern.

##### 3.4 Hintergrundbetrieb

Die Regel-Engine läuft standardmäßig alle **10 Sekunden**. Der langsamere
Analyse-/Empfehlungslauf läuft standardmäßig alle **10 Minuten**; er erzeugt zunächst
Beobachtungen und Prognosen, dann Empfehlungen und führt ab Stufe 4 anschließend den
Autopiloten aus. Einzelne Regler besitzen zusätzlich ihr eigenes Abtastintervall.
Die periodischen Grow-Läufe bearbeiten aktive Grows. Ein offener Browser ist dafür
nicht erforderlich.

Die hier beschriebenen eingebauten Empfehlungen und die Regelsynthese benötigen
**kein Sprachmodell und keinen Cloud-API-Schlüssel**. Sie sind ausprogrammierte
Verfahren.

#### 4. Stufe 0: nur überwachen

##### Idee und allgemeines Verhalten

Du nutzt die Anlage zum Messen, Beobachten und Dokumentieren. Normale automatische
Geräteaktionen aus Regeln und KI-Empfehlungen sind gesperrt. Neue Empfehlungen werden
nicht erzeugt.

Die Stufe ist **kein Not-Aus**: Sie schaltet laufende Geräte nicht pauschal aus.
Handbedienung ist in der zentralen Erlaubnisprüfung weiterhin zulässig; ob sie in der
Oberfläche verfügbar ist, hängt zusätzlich vom Betriebsumfang und deinen Rechten ab.
Systemaktionen für Schutzfunktionen bleiben ebenfalls zulässig.

##### Benötigte Konfiguration

- Grow und Sensoren mit tatsächlichen Messwerten.
- Zielbereiche, wenn du Abweichungen vom gewünschten Klima beurteilen möchtest.
- Alarmkonfiguration, wenn du Benachrichtigungen brauchst.
- Keine Aktoren und keine Automationsregeln erforderlich.

##### Muss ich Regeln definieren?

Nein. Vorhandene Regeln bleiben gespeichert, dürfen aber keine normalen automatischen
Schaltvorgänge ausführen. Beim Einschalten des KI-Modus werden seine erzeugten Regeln
auf dieser Stufe deaktiviert gespeichert.

##### Was passiert mit Ergebnissen und Interaktionen?

Messwerte, Analysen und Alarme bleiben beobachtbar. Bereits vorhandene Empfehlungen
werden durch einen Stufenwechsel nicht gelöscht. Ihre Geräteaktion lässt sich auf
Stufe 0 nicht über die Empfehlung ausführen. Eine Statusänderung an einem historischen
Eintrag ist von einer tatsächlichen Geräteaktion zu unterscheiden.

```mermaid
flowchart LR
    A[Messwerte] --> B[Anzeige, Verlauf, Analyse und Alarme]
    C[Aktive Regel fordert Aktion an] --> D[Stufe 0 blockiert Automation]
    E[Neue Empfehlung] --> F[Erzeugung auf Stufe 0 gesperrt]
```

#### 5. Stufe 1: Beobachtungen und Regeln

##### Idee und allgemeines Verhalten

Du bestimmst die Steuerungslogik selbst. Die Anlage führt eingerichtete Regeln
automatisch aus und liefert Beobachtungen. Neue Handlungsempfehlungen entstehen noch
nicht. Der ältere Name „Insights“ allein beschreibt diese Stufe unvollständig:
**Aktive Regeln dürfen bereits ohne einzelne Freigabe schalten.**

##### Benötigte Konfiguration

Für reine Beobachtung genügt die Einrichtung aus Stufe 0. Für automatische Steuerung
benötigst du zusätzlich Geräte, passende Regeln und sinnvoll eingerichtete Grenzen.
Jede Regel braucht einen Auslöser und eine Aktion; abhängig vom Typ zusätzlich
Rückschaltschwellen, Zeiten, Phasensollwerte oder Bedingungen.

##### Muss ich Regeln definieren?

**Für wiederkehrende Steuerung: ja, es müssen aktive Regeln vorhanden sein.** Sie
können von Hand angelegt oder über den Automatisierungsassistenten eingerichtet sein.
Der separat eingeschaltete KI-Modus speichert seine Regeln unterhalb von Stufe 3
zunächst deaktiviert. Das Hochsetzen auf 1 allein erzeugt keine Regeln.

Für eine erstmalige aktive Einrichtung ist die Reihenfolge deshalb relevant: zuerst
die gewünschte Automatikstufe festlegen, danach den KI-Modus einschalten. Wer den
KI-Modus auf Stufe 0–2 einschaltet und erst später auf 3–5 erhöht, muss den Regelsatz
derzeit zusätzlich neu aufbauen oder den Modus aus- und wieder einschalten. Der reine
Stufenwechsel aktiviert die zuvor deaktiviert gespeicherten Regeln nicht.

##### Was passiert mit Ergebnissen und Interaktionen?

Eine erfüllte Regel führt zu einem internen Schaltwunsch. Nach Konfliktauflösung und
Sicherheitsprüfung wird dieser ausgeführt, begrenzt oder blockiert. Du bestätigst
nicht jeden Regelzyklus. Beobachtungen beschreiben Auffälligkeiten; sie ändern selbst
kein Gerät und keine Regel.

Beispiel: Du definierst eine Heizungsregel mit einer Ein- und einer Ausschaltschwelle.
Die Anlage schaltet danach selbstständig entsprechend dieser Vorgabe. Sie erfindet
keine neue Heizstrategie.

```mermaid
flowchart LR
    A[Du aktivierst eine Regel] --> B[Messwert oder Uhrzeit prüfen]
    B --> C{Bedingung erfüllt?}
    C -->|Nein| D[Keine neue Aktion]
    C -->|Ja| E[Konflikt- und Sicherheitsprüfung]
    E --> F[Schalten oder begründet blockieren]
```

#### 6. Stufe 2: Empfehlungen

##### Idee und allgemeines Verhalten

Die Anlage macht zusätzlich konkrete Vorschläge. Du entscheidest, ob du ihnen folgen
möchtest, und setzt sie selbst um. Bestehende aktive Regeln laufen wie auf Stufe 1.

##### Benötigte Konfiguration

Die benötigten Daten hängen von der Empfehlung ab:

| Empfehlungsquelle | Benötigte Grundlage |
|---|---|
| Fehlende Dauerregel | Laufende Phase, Zielband und passende Geräterolle; noch keine passende aktive Regel |
| Situative Feuchteanpassung | Frischer Feuchtemesswert außerhalb des Phasenbands und ein geeignetes stufenlos regelbares Gerät |
| Gerät wirkt nicht wie erwartet | Ausgewertete frühere Geräteaktionen und Messwerte |
| Auffälliger Energieverbrauch | Ausreichende Verbrauchsdaten und ein entsprechender Analysebefund |

Nicht jede Quelle liefert eine ausführbare Aktion. „Regel überprüfen“ kann ein reiner
Hinweis sein. Wenn ein Gerät schon an seiner Grenze läuft, kann ebenfalls ein Hinweis
ohne ausführbaren Schaltwunsch entstehen.

##### Muss ich Regeln definieren?

Für Empfehlungen nicht grundsätzlich. Eine Empfehlung kann gerade darauf hinweisen,
dass eine Regel fehlt. Für dauerhafte automatische Steuerung brauchst du weiterhin
aktive Regeln. Empfehlungen allein bilden keinen vollständigen Regelsatz.

##### Was passiert mit Vorschlägen?

- **Annehmen:** Der Eintrag erhält den Status `accepted`. Das schaltet nichts.
- **Ablehnen:** Der Eintrag erhält `rejected` und bleibt dokumentiert.
- **Nicht reagieren:** Der Vorschlag wird nicht ausgeführt. Solange er offen ist,
  kann ein späterer Analyselauf denselben Vorschlag mit aktuellen Daten fortschreiben.
- **Selbst umsetzen:** Du kannst beispielsweise eine Regel konfigurieren oder ein
  Gerät von Hand bedienen. Das Ergebnis kann anschließend dokumentiert werden.

Der Ausführen-Endpunkt für eine Empfehlung verlangt mindestens Stufe 3. Selbst wenn
eine Empfehlung bereits ein konkretes Gerät und einen Prozentwert enthält, ist
„Annehmen“ auf Stufe 2 kein Schaltbefehl.

```mermaid
flowchart LR
    A[Analyse] --> B[Neue Empfehlung]
    B --> C[Annehmen]
    B --> D[Ablehnen]
    B --> E[Offen lassen]
    C --> F[Du setzt die Änderung selbst um]
    F --> G[Ergebnis dokumentieren]
    D --> H[Entscheidung bleibt gespeichert]
    E --> I[Keine Ausführung]
```

#### 7. Stufe 3: Ausführen nach Freigabe

##### Idee und allgemeines Verhalten

Die Anlage bereitet konkrete Änderungen vor. Du gibst ihre Umsetzung frei. Im
Aktionsprotokoll gilt der Eingriff als **Benutzerentscheidung**, weil du die Freigabe
erteilt hast.

Diese Freigabepflicht betrifft die Ausführung von Empfehlungen. Bereits aktivierte
Regeln werden weiterhin ohne Bestätigung pro Schaltvorgang ausgeführt. Auch der
separat eingeschaltete KI-Modus erzeugt ab dieser Stufe aktive Regeln.

##### Benötigte Konfiguration

Zusätzlich zu den Grundlagen aus Stufe 2 müssen das vorgeschlagene Gerät und sein
Treiber betriebsbereit sein. Der Vorschlag muss eine Geräteaktion oder eine ganze
Regel enthalten. Für eine Geräteaktion müssen Gültigkeitsfrist und Sicherheitsprüfung
passen. Ein reiner Textvorschlag lässt sich nicht als Geräteaktion ausführen.

##### Muss ich Regeln definieren?

Für die Freigabe einer einzelnen Geräteaktion nein. Für wiederkehrendes Verhalten
brauchst du aktive Regeln. Du kannst sie selbst erstellen, aus einer Empfehlung
übernehmen oder mit dem KI-Modus erzeugen lassen.

##### Was passiert beim Freigeben?

Die Oberfläche kann Annehmen und Ausführen in einem Knopf zusammenfassen. Technisch
sind es zwei Schritte: zuerst annehmen, anschließend ausführen.

**Bei einer Geräteaktion:** Das System prüft Status, Stufe und Aktualität, übergibt
die Aktion an die zentrale Sicherheitsprüfung und steuert danach das Gerät an.
Erfolg verbindet die Empfehlung mit dem Audit-Eintrag und setzt sie auf `executed`.
Eine Sicherheitsblockade lässt sie auf `accepted`; der Grund wird zurückgegeben.
Sie kann später erneut versucht werden, solange die Aktion noch gültig ist.

**Bei einem Regelvorschlag:** Das System legt die Dauerregel **deaktiviert** an.
Du prüfst sie unter Automatisierungen und aktivierst sie dort gesondert. „Empfehlung
ausgeführt“ bedeutet hier „Regel angelegt“, nicht „Gerät geschaltet“. Existiert bereits
eine Regel für dasselbe Gerät und dieselbe Messgröße, wird keine zweite angelegt.

```mermaid
flowchart TD
    A[Neue Empfehlung] --> B[Du gibst frei]
    B --> C[Status angenommen]
    C --> D{Art des Vorschlags}
    D -->|Geräteaktion| E[Frist und Sicherheit prüfen]
    E -->|Erlaubt| F[Gerät schalten und Audit verknüpfen]
    E -->|Blockiert| G[Angenommen bleiben, Grund anzeigen]
    D -->|Dauerregel| H[Regel deaktiviert anlegen]
    H --> I[Du prüfst und aktivierst die Regel]
    I --> J[Regel-Engine führt sie künftig aus]
    D -->|Nur Hinweis| K[Keine technische Ausführung]
```

#### 8. Stufe 4: KI mit Gerätegrenzen

##### Idee und allgemeines Verhalten

Du gibst der Anlage die Erlaubnis, geeignete neue Geräteempfehlungen selbst
auszuführen. Dafür legst du für jedes betreffende Gerät ausdrücklich einen erlaubten
Bereich fest. Der Autopilot wartet dann nicht auf eine individuelle Freigabe.

##### Benötigte Konfiguration

- Die Grundlagen zur Erzeugung einer konkreten Empfehlung aus Stufe 2.
- Ein betriebsbereites Gerät.
- Ein expliziter Eintrag unter **Erlaubte Bereiche je Gerät**.
- Ein vorgeschlagener Ausgang innerhalb dieses Bereichs.
- Eine noch gültige Aktion und bestandene weitere Sicherheitsprüfungen.

Beispiel zur Funktionsweise, keine Empfehlung für konkrete Anlagenwerte: Für die
Abluft ist 30–75 % erlaubt. Ein neuer Vorschlag mit 60 % kann automatisch ausgeführt
werden. Ein Vorschlag mit 85 % bleibt liegen. Fehlt der zusätzliche Gerätebereich,
bleibt der Vorschlag ebenfalls liegen.

**Die technischen Min-/Max-Werte im Geräteeintrag ersetzen diese ausdrückliche
Freigabe auf Stufe 4 nicht.**

##### Muss ich Regeln definieren?

Für automatische Einzelaktionen aus Empfehlungen nein. Für eine fortlaufende
Klimaregelung brauchst du aktive Regeln oder den eingeschalteten KI-Modus. Stufe 4
allein baut keinen vollständigen Regelsatz auf.

Die Pflicht zu einem ausdrücklich gesetzten Gerätebereich gehört zum
**Empfehlungs-Autopiloten**. Normale Regeln, einschließlich der vom KI-Modus erzeugten
Regeln, laufen als `automation` und durchlaufen diesen speziellen Vorfilter nicht.
Ihre Aktionen unterliegen trotzdem den konfigurierten Grenzen der Safety Policy.

##### Was passiert mit Vorschlägen?

Der Autopilot berücksichtigt ausschließlich **neue Empfehlungen mit konkreter
Geräteaktion**. Erfolgreiche Ausführung wechselt direkt von `new` nach `executed`.
Es gibt dabei keinen menschlichen Annahmeschritt. Das Protokoll nennt die KI als
Akteur und die Automatikstufe als Teil der Begründung.

Nicht passende oder blockierte Empfehlungen bleiben offen. Bereits angenommene
Empfehlungen übernimmt der Autopilot nicht automatisch; diese bleiben im menschlichen
Freigabepfad. Reine Hinweise und vorgeschlagene Dauerregeln werden nicht automatisch
umgesetzt. Dauerregeln aus Empfehlungen müssen weiterhin übernommen, geprüft und
aktiviert werden.

```mermaid
flowchart TD
    A[Neue Empfehlung mit Geräteaktion] --> B{Aktion noch gültig?}
    B -->|Nein| X[Offen lassen, Grund protokollieren]
    B -->|Ja| C{Gerätebereich ausdrücklich gesetzt?}
    C -->|Nein| X
    C -->|Ja| D{Vorschlag innerhalb des Bereichs?}
    D -->|Nein| X
    D -->|Ja| E[Zentrale Sicherheitsprüfung]
    E -->|Blockiert| X
    E -->|Erlaubt oder begrenzt| F[Gerät schalten]
    F --> G[Direkt als ausgeführt dokumentieren]
```

Der Bereichsvorfilter verwirft Vorschläge außerhalb des ausdrücklich gesetzten
Bereichs. Weitere Sicherheitsgrenzen können einen danach zugelassenen Wunsch noch
begrenzen. Maßgeblich ist dann der tatsächlich protokollierte Ausgang.

#### 9. Stufe 5: KI mit allgemeinen Grenzen

##### Idee und allgemeines Verhalten

Die Anlage darf konkrete Geräteempfehlungen selbst ausführen, auch wenn für das
Gerät kein zusätzlicher erlaubter Bereich gesetzt wurde. Geräte- und allgemeine
Sicherheitsgrenzen gelten weiterhin. Ein vorhandener zusätzlicher Gerätebereich wird
auch auf Stufe 5 beachtet.

Der Unterschied zu Stufe 4 ist im aktuellen Code genau diese zusätzliche
Bereichspflicht. Stufe 5 verwendet denselben Empfehlungs-Autopiloten; sie schaltet
keinen grundsätzlich anderen, allwissenden Optimierer frei.

##### Benötigte Konfiguration

Für Einzelaktionen gelten die Voraussetzungen aus Stufe 4, jedoch ohne Pflicht zu
einem zusätzlichen Gerätebereich. Für die gewünschte vollständige Klimaregelung
benötigst du außerdem eine passende Phase, Zielwerte, Geräterollen, Sicherheitsgrenzen
und entweder selbst eingerichtete aktive Regeln oder den separat aktivierten KI-Modus.

Prioritäten und physische Möglichkeiten bleiben entscheidend: Eine Anlage ohne
Heizung kann zu niedrige Temperaturen nicht aktiv durch Heizen korrigieren. Mehr
Autonomie ergänzt keine fehlende Hardware.

##### Muss ich Regeln definieren?

**Nicht von Hand, wenn du den KI-Modus mit erfüllten Voraussetzungen aktivierst.**
Dieser erzeugt die unterstützten Regeln. Ohne KI-Modus entstehen allein durch Stufe 5
keine solchen Regeln. Einzelne Empfehlungen können trotzdem selbst ausgeführt werden.

##### Was passiert mit Vorschlägen?

Der Ablauf entspricht Stufe 4, nur der fehlende zusätzliche Gerätebereich ist kein
Ablehnungsgrund mehr. Reine Hinweise bleiben Hinweise. Neue Dauerregeln aus
Empfehlungen bleiben auch hier ein Vorgang mit menschlicher Prüfung und Aktivierung.
Die bereits aktivierten Regeln und der Empfehlungs-Autopilot können nebeneinander
arbeiten; ihre Wechselwirkung muss berücksichtigt werden.

```mermaid
flowchart TD
    A[Neue konkrete Geräteempfehlung] --> B{Noch gültig?}
    B -->|Nein| X[Keine automatische Ausführung]
    B -->|Ja| C{Zusätzlicher Gerätebereich vorhanden?}
    C -->|Ja| D{Vorschlag liegt darin?}
    D -->|Nein| X
    D -->|Ja| E[Geräte- und Sicherheitsprüfung]
    C -->|Nein| E
    E -->|Blockiert| X
    E -->|Erlaubt oder begrenzt| F[Schalten und dokumentieren]
```

##### Vorschau, solange du auf einer niedrigeren Stufe bist

Läufst du auf Stufe 1 bis 3, zeigt dir die Anlage von selbst, was eine weiter gefasste
Automatik mit den gerade offenen Empfehlungen getan hätte — ohne irgendetwas zu
schalten. Du findest das als eigenen Eintrag in der Timeline, sobald sich gegenüber dem
letzten Mal etwas geändert hat, und als kurzen Hinweis direkt bei der Automatikstufe
unter Einstellungen. Das hilft bei der Entscheidung, ob sich eine höhere Stufe lohnt,
ohne dass du sie dafür erst umstellen musst.

#### 10. Der separate KI-Modus

##### 10.1 Voraussetzungen beim Einschalten

Vor dem Einschalten prüft der Modus:

1. Es gibt eine laufende Wachstumsphase.
2. Diese Phase enthält Zielwerte.
3. Die Pflichtrollen **Abluft und Umluft** sind durch aktivierte Geräte besetzt.
4. Aktivierte Sensoren für **Temperatur und Feuchtigkeit** sind vorhanden und haben
   bereits mindestens einmal Daten geliefert.
5. Für den Grow sind Sicherheitsgrenzen hinterlegt.

Fehlende Pflichtangaben verhindern den Start mit einer Problemliste. Fehlende optionale
Geräte wie Heizung, Kühlung, Be- oder Entfeuchter werden gemeldet, verhindern den Start
aber nicht grundsätzlich. Geräte ohne Rolle werden nicht für die Synthese verwendet.

Diese Vorprüfung ist keine vollständige Live-Funktionsprüfung: Ein jemals liefernder
Sensor ist nicht zwingend gerade aktuell. Die Laufzeitprüfungen bleiben notwendig.
Auch ist das Vorhandensein von Zielwerten noch keine Garantie, dass für jede Messgröße
ein vollständiges und brauchbares Zielband vorliegt.

##### 10.2 Welche Regeln entstehen?

| Aufgabe | Regeltyp | Herkunft der Vorgabe |
|---|---|---|
| Temperatur, stufenlos regelbares Gerät | Kontinuierlicher PID-Regler | Aktueller Temperatur-Sollwert der Phase |
| Temperatur, Ein-/Aus-Gerät | Hysterese mit Ein- und Ausschaltschwelle | Rand und Zielwert des Phasenbands |
| Nachttemperatur, falls konfiguriert | Hysterese, an Licht-aus gebunden | Nachtband der Phase |
| Befeuchten und Entfeuchten | Hysterese | Feuchteband; bei VPD-Führung aus dem VPD-Ziel abgeleitet und mit dem Phasenband geschnitten, bei Temperatur+Feuchte-Führung direkt das eingetragene Feuchteband der Phase (umstellbar unter „Grow einrichten" → „Feuchte-Führung", WP-471) |
| Abluft bei zu hoher Feuchte | Schwellwertregel mit erhöhtem Ausgang, die ihren Ausgang hält (siehe 12.2a) | Obergrenze des Feuchtebands, Freigabeschwelle 3 Punkte darunter (nie unter dem Zielwert) und konfigurierte Verstärkung |
| Umluft und Zuluft | Kontinuierliche Grundlast | Konfigurierte Grundlast, begrenzt auf das Gerät |
| Licht | Phasenlichtplan | Lichtzeiten und Vorgaben der Phase |
| Licht in einer Phase ohne Lichtplan | Dunkelregel | Ausgang 0 % |

Bewässerung und CO₂-Dosierung werden durch diese Synthese nicht eingerichtet. Ebenso
entsteht daraus keine automatische pH-/EC-Dosierung.

##### 10.3 Warum fehlen bei manchen Regeln Schwellwerte?

Ein PID-Regler fragt nicht „Ist eine feste Grenze überschritten?“, sondern
„Wie weit liegt der Messwert vom aktuellen Sollwert entfernt, und welcher Ausgang
ergibt sich daraus?“. Der Sollwert wird bei der Auswertung aus der laufenden Phase
gelesen. Deshalb muss er nicht als feste Schwelle in der Regel stehen.

Die Standardkonfiguration der Synthese verwendet für Temperatur ein Intervall von
60 Sekunden, eine Totzone von 0,2 °C und einen proportionalen plus integralen Anteil;
der Differentialanteil ist standardmäßig null. Die Totzone hält den Ausgang bei
kleinen Abweichungen unverändert. Die Werte sind konfigurierbar.

Grundlastregeln benötigen ebenfalls keine Messwertschwelle: Sie fordern eine
festgelegte Leistung an. Lichtplanregeln folgen der Uhr und dem Phasenplan.

Bei Hystereseregeln sind dagegen zwei Schaltgrenzen ausdrücklich vorgesehen. Sie
verhindern ständiges Ein-/Ausschalten an derselben Grenze. Bei zu engen Zielbändern
kann die Synthese eine Schwelle anpassen und dies melden oder die Regel auslassen.

##### 10.4 Zusammenhang mit der Stufe

```mermaid
flowchart TD
    A[KI-Modus einschalten oder neu aufbauen] --> B[Voraussetzungen prüfen]
    B -->|Fehlen| C[Probleme melden, Start verweigern]
    B -->|Erfüllt| D[Phase und Geräterollen in Regeln übersetzen]
    D --> E{Aktuelle Stufe}
    E -->|0 bis 2| F[Erzeugte Regeln deaktiviert speichern]
    E -->|3 bis 5| G[Erzeugte Regeln aktiv speichern]
    G --> H[Regel-Engine, Akteur Automation]
    H --> I[Konfliktauflösung und Safety Policy]
    I --> J[Gerät und Audit]
```

Die Aktivierung des Modus ist auf Stufe 3 bereits die Einrichtung eines laufenden
Regelsatzes. Seine einzelnen Geräteaktionen warten nicht anschließend auf eine
Freigabe als Empfehlung.

##### 10.5 Änderungen und Ausschalten

Beim Neuaufbau ersetzt der Modus seine eigenen, mit `ai_mode` markierten Regeln.
Manuell angelegte Regeln bleiben erhalten. Reglerzustände werden beim Ersetzen
verworfen, damit beispielsweise ein aufgelaufener Integralanteil aus der alten Phase
nicht weiterwirkt. Individuelle Änderungen an erzeugten Regeln können beim Neuaufbau
verloren gehen.

Ein Phasenwechsel stößt bei eingeschaltetem Modus einen Neuaufbau an. Zusätzlich gibt
es einen expliziten Neuaufbau-Endpunkt. PID-Ziele werden zur Laufzeit aus den gültigen
Phasenzielen einschließlich Rampen gelesen. In Hysteresen und Schwellwertregeln
gespeicherte Zahlen sind dagegen konkrete Werte des Erzeugungszeitpunkts: Ihre
Aktualität nach Änderungen ist über einen Neuaufbau sicherzustellen.

Beim Ausschalten entfernt der KI-Modus seine Regeln. **Geräte behalten ihren letzten
Stand.** Ausschalten des Modus bedeutet nicht, dass alle Geräte ausgeschaltet werden.
Andere aktive Regeln bleiben wirksam.

#### 11. Lebenslauf einer Empfehlung

##### 11.1 Drei verschiedene Inhalte

| Inhalt | Was lässt sich ausführen? | Ergebnis |
|---|---|---|
| Textlicher Hinweis | Keine technische Aktion | Mensch prüft und setzt gegebenenfalls selbst etwas um |
| Konkrete Geräteaktion | Ab Stufe 3 mit Freigabe; ab 4 gegebenenfalls automatisch | Geräteausgang geändert, Audit verknüpft |
| Ganze Dauerregel | Ab Stufe 3 durch menschliche Übernahme | Deaktivierte Regel angelegt; Aktivierung separat |

##### 11.2 Zustände

```mermaid
stateDiagram-v2
    [*] --> neu
    neu --> angenommen: Mensch nimmt an
    neu --> abgelehnt: Mensch lehnt ab
    neu --> ausgefuehrt: Autopilot ab Stufe 4, nur Geräteaktion
    neu --> hinfaellig: Anlass eines Regelvorschlags entfällt
    angenommen --> abgelehnt: Zusage vor Ausführung zurücknehmen
    angenommen --> ausgefuehrt: Ausführen oder Umsetzung dokumentieren
    ausgefuehrt --> erfolgreich: Wirkung bestätigt
    ausgefuehrt --> nicht_erfolgreich: Wirkung nicht erreicht
    abgelehnt --> [*]
    hinfaellig --> [*]
    erfolgreich --> [*]
    nicht_erfolgreich --> [*]
```

Die internen Statuswerte heißen `new`, `accepted`, `rejected`, `executed`,
`superseded`, `successful` und `unsuccessful`.

„Ausgeführt“ ist noch kein Wirksamkeitsnachweis. Bei verknüpften Geräteaktionen kann
die Wirkungsmessung den Ausgang später bewerten. Hohe oder mittlere Wirkung kann
automatisch als Erfolg gewertet werden; keine oder gegenläufige Wirkung als Misserfolg.
Bei nur geringer Wirkung bleibt die Bewertung offen und verlangt menschliche
Einordnung. Ohne geeignete Messdaten oder verknüpften Audit-Eintrag gibt es keinen
automatischen Nachweis.

##### 11.3 Offene, abgelehnte und veraltete Vorschläge

Ein offener Vorschlag mit demselben Schlüssel wird bei erneuter Erkennung
fortgeschrieben: aktuelle Werte, Begründung, Aktion, letzter Erkennungszeitpunkt und
Anzahl der Vorkommen werden aktualisiert. Bereits entschiedene Einträge werden nicht
nachträglich umgeschrieben.

Eine Ablehnung bleibt als Entscheidung erhalten, ist aber kein allgemeines dauerhaftes
Verbot dieser Empfehlungsart. Bei späterer erneuter Erkennung kann ein neuer Eintrag
entstehen. Für bereits angenommene oder ausgeführte Regelvorschläge gibt es zusätzliche
Vorkehrungen gegen doppelte Vorschläge und doppelte Regeln.

Eine abgelaufene Geräteaktion wird nicht verspätet ausgeführt. Ihre Frist wird vor
der Ausführung geprüft. Ein späterer Analyselauf kann einen noch offenen Vorschlag
aktualisieren, wenn die Situation weiterhin besteht. Das ist von einer Ausführung des
alten, unverändert abgelaufenen Schaltwunsches zu unterscheiden.

**Gültigkeitsfrist und Laufzeit sind verschieden.** `valid_until` begrenzt den
Zeitpunkt, bis zu dem eine Aktion ausgeführt werden darf. `duration_s` beschreibt die
vorgeschlagene Dauer. Daraus entsteht derzeit im zentralen Gateway kein allgemeiner
Timer, der anschließend den vorherigen Geräteausgang wiederherstellt; siehe Abschnitt 14.

#### 12. Sicherheit, Konflikte und Nachvollziehbarkeit

##### 12.1 Der gemeinsame Weg zur Hardware

```mermaid
flowchart TD
    A[Handbedienung oder freigegebene Empfehlung] --> U[Akteur Benutzer]
    B[Aktive Regel, auch aus KI-Modus] --> V[Akteur Automation]
    C[Empfehlungs-Autopilot] --> W[Akteur KI]
    D[Schutzfunktion] --> X[Akteur System]
    U --> G[Actuation Gateway]
    V --> G
    W --> G
    X --> G
    G --> S[Safety Policy: Stufe, Aktualität, Schaltabstand, Laufzeit, Mengen und Ausgangsgrenzen]
    S -->|Blockiert| N[Keine Geräteaktion, Ergebnis protokollieren]
    S -->|Erlaubt oder begrenzt| T[Gerätetreiber]
    T --> R[Erreichter Zustand oder Treiberfehler]
    R --> P[Audit und Ereignis]
```

Die zulässigen Akteure sind:

| Stufe | Benutzer | Automation | KI | System |
|---|---|---|---|---|
| 0 | Ja | Nein | Nein | Ja |
| 1–3 | Ja | Ja | Nein | Ja |
| 4–5 | Ja | Ja | Ja | Ja |

Welche weiteren Prüfungen greifen, hängt von der Konfiguration und Aktionsart ab.
Beispielsweise gilt die Blindflug-Sperre für automatisch messwertabhängig gesteuerte
Aktionen bei entsprechend gesetztem Timeout. Benutzer- und Systemaktionen sind davon
ausgenommen. Das gilt aktuell auch für eine vom Benutzer freigegebene Empfehlung;
deren zusätzliche Aktualitätsprüfung ist die Gültigkeitsfrist der Aktion.

Eine Ausgangsgrenze ist keine Garantie, dass eine Umweltgröße eingehalten wird. Ein
Lüfter kann trotz maximaler Leistung zu schwach sein. Die Sicherheitsprüfung begrenzt
angeforderte Aktionen; ein überschrittener Umweltgrenzwert erzeugt nicht automatisch
eine fehlende Klimaregel. Laufzeitwächter und Ausfallschutz sind eigene Mechanismen.

##### 12.2 Mehrere Regeln für dasselbe Gerät

Innerhalb einer Regelauswertung gewinnt die höhere Priorität. Bei gleicher Priorität
gewinnt der höhere angeforderte Ausgang. Eine Regel, deren geforderter Ausgang bereits
anliegt, kann diesen bei Konkurrenz weiter verteidigen, ohne erneut zu schalten.

Beispiel: Die Temperaturregel möchte wenig Abluft, die höher priorisierte
Feuchteregel fordert mehr. Solange die Feuchtebedingung gilt, setzt sich die
Feuchteregel durch. Welche Messgröße bevorzugt wird, hängt unter anderem von der
Prioritätenliste der Phasenvorlage ab; standardmäßig wird Feuchte vor Temperatur
eingeordnet.

Diese Konfliktauflösung betrifft Regelvorschläge innerhalb der Rule Engine. Eine
befristete Aktion (eine Aktion mit Dauer, zum Beispiel eine freigegebene Empfehlung
„Abluft 30 Minuten auf 70 %") reserviert das Gerät dagegen: Solange die Frist läuft,
schaltet keine Regel das Gerät, danach stellt die Anlage es auf den Wert von vor dem
Eingriff zurück. Eine Aktion ohne Dauer reserviert nichts und kann vom nächsten
Regelzyklus wieder verändert werden.

##### 12.2a Warum pendelt meine Abluft? „Halten" einfach erklärt

Dieser Abschnitt erklärt Schritt für Schritt, was passiert, wenn zwei Regeln dasselbe
Gerät steuern, und was die Anlage dagegen tut. Sie brauchen dafür kein Vorwissen.

**Das Bild dazu: zwei Personen, ein Drehknopf.** Stellen Sie sich einen einzigen
Lautstärkeknopf vor. Zwei Personen dürfen daran drehen. Person A („Temperatur") schaut
jede Minute auf das Thermometer und stellt den Knopf so, wie es ihr passt. Person B
(„Feuchte") schaut auf das Feuchtemessgerät und dreht nur dann kräftig auf, wenn es zu
feucht ist. Wenn B aufgedreht hat und dann kurz wegschaut, dreht A den Knopf sofort
wieder zurück. Danach ist es wieder zu feucht, und B dreht wieder auf. So geht es hin und
her. Genau das ist das „Pendeln".

**Was dabei in Ihrer Anlage gemeint ist:**

- Der Knopf ist die **Abluft**, ein Lüfter, der stufenlos in Prozent läuft.
- Person A ist die **Temperaturregel**. Sie ist ein *Regler* (PID): Er rechnet jede Minute
  neu, wie viel Abluft die Temperatur braucht, und stellt das ein. Ist es kühl, will er
  wenig oder gar keine Abluft.
- Person B ist die **Feuchteregel**. Sie ist eine *Schwellenregel*: „Wenn die Feuchte über
  einer Grenze liegt, Abluft auf 50 %."

**Was früher schiefging.** Die Feuchteregel galt nur, *solange* die Feuchte über der Grenze
lag. Die Abluft senkt die Feuchte schnell. Nach etwa einer Minute lag der Wert knapp unter
der Grenze, und die Feuchteregel schwieg. In genau diesem Moment stellte die
Temperaturregel die Abluft wieder auf 0 % zurück. Die Feuchte stieg, und alles begann von
vorn. Beispiel aus einer echten Anlage (Grenze 66,6 % Feuchte):

| Uhrzeit | Feuchte | Was passiert |
|---|---|---|
| 10:14 | 66,6 % | Über der Grenze: Feuchteregel stellt die Abluft auf 50 %. |
| 10:15 | 64,8 % | Knapp unter der Grenze: Feuchteregel schweigt, Temperaturregel stellt auf 0 %. |
| 10:21 | 66,7 % | Wieder über der Grenze: Abluft wieder auf 50 %. |

**Was die Anlage jetzt tut: „Halten".** Die Feuchteregel bekommt zusätzlich eine
**Freigabeschwelle**, in der Standardeinstellung 3 Prozentpunkte unter der Grenze (aber nie
unter dem Zielwert der Phase). Die Regel gilt dann so:

1. **Einschalten:** Die Feuchte steigt über die Grenze (66,6 %). Die Regel stellt die
   Abluft auf 50 %.
2. **Halten:** Die Feuchte sinkt, ist aber noch nicht unter der Freigabeschwelle (zum
   Beispiel 63,6 %). Die Regel *hält* die 50 %. Die Temperaturregel darf in dieser Zeit
   nichts daran ändern, weil die Feuchteregel Vorrang hat.
3. **Loslassen:** Erst wenn die Feuchte unter die Freigabeschwelle gefallen ist, lässt die
   Regel los. Jetzt ist die Luft sichtbar trockener, und die Temperaturregel übernimmt
   wieder und regelt die Abluft nach der Temperatur.

Zurück zum Bild: Person B behält den Knopf in der Hand, bis es wirklich trocken genug ist,
und gibt ihn erst dann an Person A.

**Wichtige Einzelheiten:**

- **Nur was die Regel selbst gesetzt hat.** Die Regel hält nur dann, wenn die Abluft
  tatsächlich noch auf ihrem Wert (50 %) steht. Wenn Sie die Abluft von Hand ändern, holt
  die Regel sie nicht gegen Ihren Willen zurück.
- **Wann das Halten endet:** Spätestens, wenn die Feuchte die Freigabeschwelle erreicht.
  Erreicht sie sie nie (zum Beispiel weil der Lüfter zu schwach ist), bleibt die Abluft auf
  50 % — das ist gewollt, denn dann ist die Luft nach wie vor zu feucht.
- **Ein- und Ausschalter (zum Beispiel Steckdosen) sind nicht betroffen.** Ein Luftbefeuchter
  an einer Shelly-Steckdose kennt nur „an" und „aus" und hat für sich eine eigene
  An/Aus-Regel mit zwei Grenzen. Das Halten betrifft nur Geräte, die in Prozent laufen,
  vor allem die Abluft.
- **Der Hinweis in der Konsistenzprüfung.** Die Prüfung meldete bisher immer eine Warnung,
  wenn zwei Regeln dasselbe Gerät steuern. Steuert ein Regler (PID) das Gerät zusammen mit
  einer Schwellenregel, die eine Freigabeschwelle hat, ist das abgesichert und die Prüfung
  zeigt nur noch einen Hinweis („abgesichert") statt einer Warnung.

**Wie sehe ich, dass es wirkt?** Im Aktionsprotokoll steht bei jeder Schaltung die
auslösende Regel und der Grund. Hält die Feuchteregel gerade, lautet der Grund zum Beispiel
„humidity über 66,6, gehalten bis unter 63,6 (aktuell 65,1) — Ausgang wird gehalten, bis
der Wert 63,6 erreicht". Sie sehen dann, dass die Abluft nicht zwischen dem Feuchtewert und
der Grundlast hin- und herspringt, sondern eine Weile auf 50 % bleibt.

**Wichtig: bestehende Regeln müssen neu erzeugt werden.** Die Freigabeschwelle steht in der
Regel selbst. Regeln, die der KI-Modus *vor* dieser Änderung erzeugt hat, haben sie noch
nicht. Schalten Sie den KI-Modus einmal aus und wieder ein (oder wechseln Sie die Phase),
damit die Regeln neu erzeugt werden. Handgeschriebene Regeln bleiben unverändert. Bei einer Schwellenregel (Ausgang in %)
finden Sie im Regel-Editor unter „Automation" das Feld **Freigabeschwelle (optional)**:
Tragen Sie dort die Grenze ein, bei der die Regel loslassen soll (bei „über 66" zum Beispiel
63). Leer bedeutet das alte Verhalten ohne Halten. Die Freigabeschwelle muss bei „über" unter
und bei „unter" über der Schwelle liegen; sonst weist der Editor sie ab.

**Was tun, wenn es trotzdem pendelt?**

1. Schauen Sie ins Aktionsprotokoll: Welche zwei Regeln wechseln sich ab?
2. Ist die Feuchte ständig genau an der Grenze, liegt die Grenze am Betriebspunkt der
   Anlage. Stellen Sie dann den Zielbereich der Phase weiter ein, damit die Grenze
   nicht mehr genau dort liegt, wo Ihre Anlage im Normalbetrieb sitzt.
3. Im Zweifel schalten Sie eine der beiden Regeln ab. Eine Regel weniger ist besser als
   zwei, die gegeneinander arbeiten.

##### 12.2b Regler-Beiwerte (PID) einstellen — ohne Vorwissen

Dieser Abschnitt richtet sich an alle, die noch nie etwas mit Reglern zu tun hatten.
Sie finden die hier beschriebenen Felder unter **Einstellungen → [Grow] → Karte
„Regler-Beiwerte (PID)"**. Die Werte gelten nur für **stufenlos regelbare Geräte**
(Dimmer, 0–10-V-Module) — eine reine Steckdose kennt nur an/aus und hat stattdessen eine
Ein-/Ausschaltschwelle (siehe 12.2a).

**Das Bild dazu: eine Dusche mit Temperaturregler.** Sie drehen den Hahn auf, das Wasser
ist noch kalt, Sie drehen weiter auf. Dreht man zu langsam und zu wenig, dauert es ewig,
bis es warm genug ist. Dreht man zu hastig und zu viel, wird es plötzlich zu heiß, man
dreht erschrocken zurück — und schwankt eine Weile zwischen zu heiß und zu kalt, bevor es
sich einpendelt. Genau dieses Verhalten stellen Sie mit den fünf Werten hier ein: wie
kräftig, wie geduldig und wie vorsichtig die Anlage nachregelt.

**Die fünf Werte, der Reihe nach:**

- **kp — Verstärkung.** Wie stark der Ausgang reagiert, wenn der Messwert vom Ziel
  abweicht. Eine Abweichung von 1 °C bei `kp = 5` ergibt einen Ausgangssprung von 5
  Prozentpunkten. **Zu hoch:** die Anlage überschießt und schwingt hin und her (wie beim
  zu hastigen Aufdrehen). **Zu niedrig:** sie reagiert kaum merklich, die Abweichung baut
  sich kaum ab.
- **ki — Ausdauer.** Gleicht eine Abweichung aus, die **über die Zeit bestehen bleibt**,
  obwohl kp bereits etwas tut — zum Beispiel, weil ein Gerät an seiner Leistungsgrenze
  hängt und trotzdem nicht ausreicht. ki addiert sich langsam auf, solange die Abweichung
  anhält. **Zu hoch:** der Ausgang läuft "davon" und schießt über das Ziel hinaus, auch
  nachdem der Messwert längst nah dran ist (man spürt das oft erst mit Verzögerung — wie
  bei einer Dusche mit trägem Warmwasserboiler, die minutenlang unbeeindruckt bleibt und
  dann plötzlich zu heiß wird). **Zu niedrig oder 0:** eine kleine, aber dauerhafte
  Abweichung vom Ziel wird nie ganz ausgeglichen.
- **kd — Dämpfung.** Bremst schnelle Änderungen ab, quasi eine Vorsicht gegen zu
  ruckartiges Reagieren. In der Praxis bei Klimasensoren meist überflüssig, weil deren
  Messwerte ohnehin leicht verrauscht sind und kd dieses Rauschen sonst mitverstärkt.
  **Lassen Sie kd auf 0, wenn Sie nicht genau wissen, warum Sie ihn brauchen.**
- **Totzone.** Ab dieser Abweichung vom Regelpunkt hält die Anlage einen neuen Befehl
  für nicht mehr der Mühe wert — sie **rechnet weiter mit**, verschickt aber keinen neuen
  Wert, solange die Änderung zu klein wäre, um am Gerät überhaupt etwas zu bewirken.
  **Zu klein oder 0:** die Anlage reagiert auf jedes Sensorrauschen, der Ausgang tackt
  ständig in Trippelschritten. **Zu groß:** die Anlage lässt eine spürbare Abweichung
  lange unangetastet stehen, bevor sie wieder eingreift (siehe Beispiel unten) —
  seit einer Korrektur im September 2026 (WP-482) kann sie dabei aber nicht mehr für
  immer hängen bleiben: die Rechnung läuft innerhalb der Totzone unverändert weiter,
  nur der Versand pausiert.
- **Toleranz.** Verschiebt den tatsächlichen Regelpunkt ein Stück vom eigentlichen
  Zielwert weg, in die Richtung, in der ein Überschießen ungefährlich ist (bei einer
  Heizung nach unten, bei einer Kühlung/Abluft nach oben, bei einem Be-/Entfeuchter
  entsprechend Richtung). Der Sinn: die Anlage muss nicht exakt auf den Punkt regeln,
  sie darf sich innerhalb des ohnehin erlaubten Bandes ausruhen und schaltet seltener.
  **Zu groß:** der tatsächliche Regelpunkt rutscht spürbar vom Zielwert weg, und in
  Kombination mit einer grosszügigen Totzone (siehe unten) kann die Anlage lange bevor
  der Zielwert erreicht ist aufhören zu regeln.

**Wie Totzone und Toleranz zusammenwirken — und wie es schiefgehen kann.** Beide
zusammen ergeben den tatsächlichen "Ruhebereich": Regelpunkt = Zielwert minus/plus
Toleranz, und um diesen Regelpunkt herum noch einmal die Totzone. Ein Beispiel aus einer
echten Anlage: Zielwert Feuchte 60 %, Toleranz 3,0, Totzone 2,0. Der Regelpunkt liegt
dann bei 57 % (60 minus Toleranz), die Totzone reicht von 55 % bis 59 %. Sinkt die
Feuchte auf 56 % — spürbar unter dem eigentlichen Ziel von 60 % — liegt sie in diesem
Ruhebereich, und die Anlage verschickt vorerst keinen neuen Befehl.

**Bis September 2026 blieb es dabei — für immer, bis die Feuchte von selbst wieder aus
der Totzone lief.** Das war ein echter Fehler (WP-482, an der Anlage beobachtet: ein
Luftbefeuchter stand acht Stunden lang auf 0 %, eine Abluft mit vollem Ausgang blieb
trotz erreichter Zieltemperatur stundenlang auf Maximum stehen), kein gewolltes
Verhalten — die Totzone fror dabei nicht nur den Befehl, sondern auch die interne
Rechnung ein. Seit der Korrektur rechnet die Anlage innerhalb der Totzone normal weiter
und holt sich selbst zurück, sobald sich genug angesammelt hat, um einen neuen Befehl zu
rechtfertigen. Trotzdem bleibt die Faustregel sinnvoll, weil eine grosszügige Kombination
aus Toleranz und Totzone die Reaktion spürbar **verzögert**: **die Summe aus Toleranz und
Totzone sollte deutlich kleiner sein als die Bandbreite, die Sie um den Zielwert noch für
akzeptabel halten.**

**Symptom → Ursache → was tun:**

| Was Sie beobachten | Wahrscheinliche Ursache | Was ändern |
|---|---|---|
| Gerät schaltet alle 1–2 Minuten spürbar um, "tackt" ständig | Totzone zu klein, kp zu hoch | Totzone leicht erhöhen; wenn das nicht reicht, kp senken |
| Gerät taktet weiterhin im 1–3-Minuten-Rhythmus, obwohl Totzone/Toleranz schon grosszügig sind und der Messwert laut Timeline sogar *innerhalb* des Ruhebereichs lag | Kleinste mögliche Gerätestufe (z. B. 10 % bei manchen AC-Infinity-Controllern) schiesst selbst über das Ziel hinaus — ein Grenzzyklus, den Totzone/Toleranz allein nicht auflösen (WP-500) | „Bestätigungszyklen" (siehe unten) auf 2 oder 3 setzen, statt Totzone/Toleranz weiter zu erhöhen |
| Messwert schießt über das Ziel hinaus und schwingt mehrfach hin und her, bevor er sich beruhigt | kp zu hoch, eventuell zusätzlich ki zu hoch | kp senken, in kleinen Schritten (z. B. um ein Viertel) |
| Messwert nähert sich dem Ziel nur sehr langsam an und erreicht es nie ganz | ki zu niedrig oder 0 | ki vorsichtig erhöhen, kleine Schritte |
| Messwert schießt erst spät, dafür heftig über das Ziel hinaus, mit Verzögerung zum Eingreifen | ki zu hoch | ki senken |
| Gerät reagiert erst nach ungewöhnlich langer Zeit, obwohl der Messwert spürbar vom Zielwert abweicht (siehe Beispiel oben) | Toleranz + Totzone zusammen zu groß | Totzone verkleinern; wenn das nicht reicht, auch Toleranz verkleinern |
| Alles wirkt stabil, aber die Regelung reagiert "träge" auf echte Ereignisse (Tür geöffnet, Lampe an) | Totzone zu groß für den Zweck | Totzone verkleinern |

**Empfohlenes Vorgehen — eine Zahl nach der anderen:**

1. **Nur einen Wert gleichzeitig ändern.** Ändern Sie zwei Werte auf einmal, wissen Sie
   hinterher nicht, welcher gewirkt hat.
2. **Klein anfangen.** Ändern Sie einen Wert um etwa ein Viertel bis die Hälfte, nicht
   um das Zehnfache.
3. **Abwarten, nicht sofort nachlegen.** Ein Regler braucht ein paar Zyklen (siehe
   `sample_interval_s`, meist 60 Sekunden), bis eine Änderung sichtbar wirkt. Schauen Sie
   nach 10–15 Minuten ins Aktionsprotokoll (Reiter „Geräteaktionen" der Timeline), nicht
   nach 30 Sekunden.
4. **Am Grund in der Timeline ablesen, nicht raten.** Jede Reglerentscheidung zeigt dort
   ihre Rechnung, zum Beispiel „humidity 56.4 gegen Ziel 60 (geregelt auf 57) ·
   Abweichung +0.53 · P +2.6 I +3.2 D +0.0". P, I und D zeigen genau, welcher Anteil
   gerade wie stark wirkt — das ist die beste Rückmeldung, ob eine Änderung in die
   richtige Richtung ging.
5. **Erst kp, dann ki, kd meist unangetastet lassen.** Fangen Sie mit der Verstärkung
   an: so hoch wie möglich, ohne dass es überschwingt. Erst danach ki einsetzen, falls
   eine dauerhafte kleine Abweichung übrig bleibt. kd nur anfassen, wenn Sie einen
   konkreten Grund dafür haben.
6. **Nach jeder Änderung einmal gezielt in den Ruhebereich rechnen** (wie im Beispiel
   oben): Regelpunkt = Ziel ± Toleranz, Ruhebereich = Regelpunkt ± Totzone. Liegt der
   Rand dieses Bereichs spürbar weiter vom Zielwert weg, als Ihnen recht ist, sind
   Toleranz oder Totzone zu groß — unabhängig davon, wie ruhig es dadurch geworden ist.

**Wichtig:** Läuft die Klima-Automatik gerade, wirkt eine Änderung sofort — der Regelsatz
wird mit den neuen Werten neu gebaut. Ein bereits fest auf einem alten Wert stehendes
Gerät bewegt sich nicht von selbst; die Wirkung zeigt sich erst beim nächsten
Regelzyklus danach.

**Bestätigungszyklen (nur für den Feuchteregler, WP-500).** Manche Geräte kennen nur
grobe Stufen — ein AC-Infinity-Controller etwa schaltet in Zehner-Schritten. Bei einem
kleinen Raum kann schon die kleinste Stufe (10 %) die Feuchte so weit übers Ziel
hinausschiessen, dass der nächste Regelzyklus sofort wieder zurückschaltet — ein Takt
alle 1–3 Minuten, den eine grosszügigere Totzone allein nicht auflöst, weil das
Überschiessen selbst schon grösser ist als die Totzone. Der Wert „Bestätigungszyklen"
verlangt, dass dieselbe Änderung mehrmals hintereinander angefordert wird, bevor sie
tatsächlich verschickt wird — ein einzelner Ausreisser reicht dann nicht mehr, ein
anhaltender Bedarf (z. B. weil die Tür offen stand) weiterhin schon. Vorgabe `0`
(ausgeschaltet, kein Unterschied zum bisherigen Verhalten). Ein Wert von 2–3 ist ein
guter erster Versuch; höher macht die Regelung spürbar träger.

##### 12.3 Wo sehe ich, was passiert ist?

- **Empfehlung:** Beobachtung, Begründung, erwartete Wirkung, Risiko, Daten,
  Konfidenz und Bearbeitungsstatus.
- **Automatisierungen:** eingerichtete Regeln, Aktivierung, Bedingungen und Aktionen.
- **KI-Modus:** Phase, Ziele, erzeugte Regeln und Hinweise zur Einrichtung.
- **Audit/Aktionsprotokoll:** angeforderter und tatsächlich angewendeter Ausgang,
  Akteur, Begründung, Begrenzung, Blockade oder Treiberfehler.
- **Verlauf:** tatsächliche Ausgangsänderungen und relevante Grow-Ereignisse.
- **Backend-Log:** unter anderem Gründe für vom Autopiloten übersprungene Vorschläge.

Ein übersprungener Vorschlag ist nicht zwingend eine neue sichtbare Statusmeldung an
der Empfehlung. Eine Änderung ohne neue Ausgangsdifferenz ist ebenso wenig ein neuer
sichtbarer Schaltvorgang. Für die Frage „Warum hat die Anlage nichts getan?“ sind
deshalb Status, Regelbedingungen und Protokolle gemeinsam zu betrachten.

#### 13. Stufenwechsel und Fehlersuche

##### 13.1 Was ändert ein Stufenwechsel?

Die Änderung der Automatikstufe verlangt Admin-Rechte. Sie ändert die Erlaubnisse
für folgende Vorgänge, baut aber nicht automatisch den gesamten Grow um.

- **Auf 0 zurückstellen:** Normale neue Automations-/KI-Aktionen werden blockiert.
  Bereits laufende Geräte werden dadurch nicht pauschal ausgeschaltet.
- **Von 0 auf 1 oder höher:** Bereits aktive Regeln können wieder schalten.
- **Auf 2 oder höher:** Neue Empfehlungen können im nächsten Analyselauf entstehen.
- **Auf 3 oder höher:** Geeignete angenommene Empfehlungen können ausgeführt werden.
- **Auf 4 oder 5:** Noch neue, gültige Geräteempfehlungen können vom nächsten
  Autopilotenlauf ohne individuellen Klick ausgeführt werden.

**Der Stufenwechsel baut KI-Modus-Regeln nicht automatisch neu auf.** Wurde der Modus
unter Stufe 3 eingeschaltet, bleiben seine damals deaktiviert gespeicherten Regeln
auch nach dem Hochstellen zunächst deaktiviert. Für den aktiven Regelsatz den
KI-Modus neu aufbauen und die Aktivierung prüfen.

Umgekehrt bleiben auf Stufe 3 oder höher erzeugte aktive Regeln nach dem Absenken auf
1 oder 2 aktiv: Diese Stufen erlauben normale Automation. Die Bezeichnung Trockenlauf
im KI-Modus leitet sich aus der aktuellen Stufe ab und ersetzt keine Prüfung des
tatsächlichen Aktivierungszustands bestehender Regeln. Für einen sicheren Wechsel in
reine Beobachtung ist daher Stufe 0 maßgeblich; zum Entfernen des erzeugten Regelsatzes
den KI-Modus ausschalten.

##### 13.2 Warum passiert nichts?

| Beobachtung | Prüfen |
|---|---|
| Keine Empfehlungen | Stufe mindestens 2? Grow aktiv? Genügend passende Messdaten, Ziele und Geräte? Analysezyklus schon gelaufen? |
| Regel vorhanden, Gerät reagiert nicht | Regel aktiv? Stufe mindestens 1? Auslöser/Bedingungen erfüllt? Gerät erreichbar? Messwert vorhanden? Cooldown oder Sicherheitsblockade? |
| Stufe 3, Empfehlung angenommen, keine Aktion | Enthält sie überhaupt eine Aktion? Wurde Ausführen ausgelöst? Ist sie noch gültig? Wurde sie blockiert? |
| Regelvorschlag ausgeführt, nichts schaltet | Neu angelegte Regel ist zunächst deaktiviert. Separat prüfen und aktivieren. |
| Stufe 4, KI handelt nicht | Zusätzlicher Gerätebereich gesetzt? Vorschlag darin? Status noch `new`? Konkrete Aktion vorhanden und aktuell? |
| Stufe 5, keine automatisch angelegten Regeln | KI-Modus separat einschalten; Stufe 5 allein erzeugt keinen Regelsatz. |
| KI-Modus nach Hochstellen ohne Wirkung | Regeln eventuell noch aus einem früheren Trockenlauf deaktiviert; Neuaufbau prüfen. |
| Keine Schwelle in einer Regel | PID, Grundlast oder Lichtplan? Dann stehen Vorgaben an anderer Stelle. |
| Einzelaktion wird schnell überschrieben | Aktive Regeln für dasselbe Gerät und deren Prioritäten prüfen. |
| Feuchtealarm, aber keine Gegensteuerung | Existiert eine passende aktive Regel oder ausführbare Empfehlung? Ein Alarm selbst schaltet keinen Lüfter. |

#### 14. Grenzen der aktuellen Implementierung

Diese Punkte sind für das Verständnis des tatsächlichen Verhaltens wesentlich und
dürfen nicht durch die Bezeichnung „Full Autopilot“ überdeckt werden:

1. **Stufe 0 stoppt nicht sämtliche Analyse.** Der Hintergrundlauf analysiert aktive
   Grows auch auf Stufe 0; die Stufe sperrt neue Empfehlungen und normale automatische
   Geräteaktionen. Die ältere Spezifikation beschreibt hier eine strengere Trennung.
2. **Stufe 3 verlangt keine Freigabe für jeden Regelzyklus.** Die Freigabe betrifft
   Empfehlungen, nicht bereits aktivierte Dauerregeln.
3. **Stufe 4 prüft den zusätzlichen Gerätebereich im Empfehlungs-Autopiloten.**
   KI-Modus-Regeln sind normale Automation und durchlaufen diese spezielle
   Bereichspflicht nicht. Gesetzte Sicherheitsgrenzen gelten trotzdem.
4. **Stufe 5 aktiviert keine beliebige neue Dauerregel.** Regelvorschläge werden
   durch menschliche Übernahme deaktiviert angelegt; die separate KI-Modus-Synthese
   ist ein anderer, ausdrücklich eingeschalteter Weg.
5. **Vorgeschlagene Dauer ist kein garantierter Rückstelltimer.** Der geprüfte
   Gateway-Pfad übergibt dem Treiber Leistung und Ein-/Aus-Zustand, aber keine
   allgemeine Rückkehr zum vorherigen Ausgang nach `duration_s`. Die Gültigkeitsfrist
   schützt gegen verspätete Ausführung. Eine spätere Änderung kann durch andere Regeln,
   Handbedienung oder konfigurierte Schutzfunktionen erfolgen. Aussagen wie „für
   30 Minuten“ sind deshalb derzeit keine Zusage einer automatischen Wiederherstellung.
6. **Einzelaktionen und Dauerregeln besitzen keine gemeinsame zeitliche Reservierung.**
   Die Konfliktauflösung innerhalb der Rule Engine verhindert nicht, dass ein anderer
   Steuerungsweg anschließend denselben Ausgang verändert.
7. **Ein Stufenwechsel synchronisiert bestehende KI-Modus-Regeln nicht.** Aktivierung
   und aktuelle Anzeige des Trockenlaufs können auseinanderlaufen; siehe Abschnitt 13.
8. **Nicht alle Empfehlungsquellen nutzen identische Zielaufbereitung.** Der PID-Pfad
   berücksichtigt die aktuell aufbereiteten Phasenziele. Die situative
   Feuchteempfehlung liest derzeit das rohe Feuchteband der laufenden Phase. Deshalb
   ist nicht zugesichert, dass jede Empfehlung dieselbe Rampen-/Nacht-/VPD-Aufbereitung
   verwendet wie die laufende Regelung.

Die Dokumentation beschreibt diese Grenzen; sie ändert weder Laufzeitcode noch
Konfiguration der produktiven Anlage.

#### 15. Quellen im Code

Die folgenden Stellen sind die Grundlage der Beschreibung. Kommentare wurden mit den
ausgeführten Bedingungen abgeglichen; bei Widersprüchen beschreibt diese Anleitung
den ausgeführten Code.

| Thema | Quelle |
|---|---|
| Sichtbare Stufennamen und Einstellungen | [frontend/app/setup/page.tsx](../frontend/app/setup/page.tsx), `LEVELS`, `AutonomyForm`, Betriebsumfang |
| Älteres Zielbild | [docs/SPEC.md](SPEC.md), §3 |
| Erlaubte Akteure, Sicherheitsgrenzen und Ausnahmen | [backend/automation/safety.py](../backend/automation/safety.py), `ALLOWED_ACTORS_BY_LEVEL`, `SafetyPolicy` |
| Gemeinsame Geräteausführung | [backend/automation/gateway.py](../backend/automation/gateway.py), `apply` |
| Regelzyklus und Akteur Automation | [backend/automation/scheduler.py](../backend/automation/scheduler.py), `run_for_grow`, `_to_request` |
| PID-Zielwert und Regelkonflikte | [backend/automation/engine.py](../backend/automation/engine.py), `_evaluate_pid`, `_resolve_conflicts` |
| Reglerverhalten | [backend/automation/pid.py](../backend/automation/pid.py) |
| KI-Modus-Vorprüfung, Speicherung und Ausschalten | [backend/automation/ai_mode.py](../backend/automation/ai_mode.py), `preflight`, `_store`, `enable`, `disable`, `state` |
| Erzeugte Regeltypen und Vorgaben | [backend/automation/synthesis.py](../backend/automation/synthesis.py) |
| Pflichtrollen | [backend/devices/roles.py](../backend/devices/roles.py), `REQUIRED_ROLES` |
| Empfehlungen, Zustände, Ausführung und Autopilot | [backend/ai/recommendations.py](../backend/ai/recommendations.py), `generate`, `record`, `execute`, `_execute_rule_suggestion`, `autopilot`, `settle` |
| Freigabe-API und Ausführbarkeit | [backend/api/v1/recommendations.py](../backend/api/v1/recommendations.py), `to_out`, `execute_now`, `_transition` |
| KI-Werkzeuge erzeugen Vorschläge statt Geräteschaltungen | [backend/ai/tools.py](../backend/ai/tools.py) |
| Analyseintervall und Stufenschranken | [backend/api/main.py](../backend/api/main.py), `_insight_loop` |
| Stufenänderung und Phasenwechsel | [backend/api/v1/grows.py](../backend/api/v1/grows.py), `update_grow`, Phasenwechsel |
| Expliziter Neuaufbau | [backend/api/v1/ai_mode.py](../backend/api/v1/ai_mode.py) |

---

### E-Mail als Zustellkanal

Unter *Einstellungen → Benachrichtigungen* lässt sich neben dem Webhook auch **E-Mail**
einrichten. Nötig sind SMTP-Server, Absender und mindestens eine Empfängeradresse;
Benutzername und Passwort nur, wenn der Server eine Anmeldung verlangt.

| Feld | Bedeutung |
|---|---|
| SMTP-Server | z. B. `smtp.example.com` |
| Port | 587 für STARTTLS (Vorgabe), 465 für SSL, 25 unverschlüsselt |
| Verschlüsselung | `starttls`, `ssl` oder `none` |
| Absender | Die Adresse, von der die Alarme kommen |
| Empfänger | Eine oder mehrere, mit Komma getrennt |

Der Betreff trägt Schwere und Ursache — „motherplant: WARNING — humidity 68 ausserhalb des
Zielbereichs der Phase". Das ist Absicht: wer nachts drei Mails bekommt, entscheidet an
der Betreffzeile, ob er aufsteht. Der Text enthält zusätzlich Grow, betroffene Grösse,
Dauer und den Code, sodass die Mail ohne die Oberfläche brauchbar ist.

**Das Passwort geht nach dem Speichern nie wieder hinaus.** Server, Port und Empfänger
schon — wer eine Anlage einrichtet, muss sehen können, wohin die Alarme gehen; eine
Empfängerliste als `***` liesse sich nicht prüfen, und eine falsche Adresse merkt man
sonst erst, wenn ein Alarm ausbleibt.

---

## B.9 Insights (`/insights`) — entfallen

Die Seite „Insights" gibt es nicht mehr (WP-427). Ihre Aufgaben sind verteilt:

- **Warnungen:** die Seite Alerts (B.10).
- **Empfehlungen, Prognosen und Beobachtungen** laufen im Hintergrund weiter (siehe Abschnitt
  zu den Automatikstufen), haben aber keine eigene Übersichtsseite mehr.

Die Beschreibungen weiter unten im Handbuch, die noch auf `/insights` verweisen, sind
veraltet.

---

## B.10 Alarme (`/alerts`)

*Erreichbar über Mehr → Sicherheit & Benachrichtigungen → Alarme.*

Übersicht aller Warn- und Störmeldungen des gewählten Grows, oben rechts mit der
Live-Anzeige (B.1).

**Zwei Reiter:** **„Offen"** (mit der Zahl der offenen Alarme) und **„Mit Verlauf"** — dort
stehen auch bereits beendete Alarme, und ein Suchfeld („Suche nach Meldung oder Alarmtyp …")
filtert die Liste nach Text oder Code.

**Tabelle:** Spalten *Dringlichkeit* (farbiges Etikett — kritisch rot, Warnung gelb/orange,
Info), *Meldung* (Text mit internem Code darunter), *Dauer*, *Seit*, *Zustellung* (je
Benachrichtigungskanal, bei einem Fehlschlag „— nicht zugestellt: `<Grund>`") und der Zustand
**„offen"** oder **„beendet"**.

Ein Alarm lässt sich hier nicht „quittieren" — er bleibt in der Liste sichtbar, bis die Anlage
selbst erkennt, dass die Ursache nicht mehr besteht (siehe Hinweis unten).

Hinweis unter der Tabelle: „Ein Alarm bleibt aktiv, bis die Anlage erkennt, dass die Ursache
nicht mehr besteht." Der Alarm wird also von der Anlage beendet, nicht von Ihnen.

**Leere Zustände:** „Kein offener Alarm." (Reiter „Offen"), „Noch kein Alarm aufgetreten."
(Reiter „Mit Verlauf"), „Kein Alarm passt zur Suche."

**Wächter-Alarme (WP-448).** Neben den Grenzen und Zielbereichen prüft die Anlage drei Dinge, die
sonst niemand bemerkt, weil sie in der Konfiguration liegen und nicht in der Hardware. Sie
erscheinen wie jeder andere Alarm (Liste, Benachrichtigung):

| Code | Wann | Was du tun kannst |
|---|---|---|
| `device_cycling` | Ein Ein/Aus-Gerät hat in der letzten Stunde mindestens 6-mal automatisch geschaltet (Einstellung `max_switches_per_hour` bei den Sicherheitsgrenzen, `null` schaltet den Wächter ab). | Regelband der Phase verbreitern oder die Mindestschaltzeit des Geräts erhöhen (Geräte → Verwalten). |
| `targets_inconsistent` | Temperatur-, Feuchte- und VPD-Ziel der Phase sind zusammen nicht erreichbar, oder das VPD-Ziel verlangt bei der Ziel-Temperatur eine Feuchte außerhalb des Feuchtebereichs. | Eine der drei Zielgrößen der Phase anpassen. |
| `power_data_missing` | Ein Gerät ist seit über einem Tag angelegt, hat aber weder eine gemessene Leistung noch eine Nennleistung — sein Strom fehlt in der Kostenauswertung. Nur Information. | Nennleistung eintragen (Geräte → Verwalten). |
| `target_unreachable` | Ein stufenlos geregeltes Gerät läuft seit einer halben Stunde auf Volllast, ohne seinen Zielwert zu erreichen (Einstellung `notify_target_unreachable` bei den Sicherheitsgrenzen). Das Gerät ist am Ende seiner Wirkung: eine Abluft kann das Zelt nicht unter die Temperatur des Raums kühlen, aus dem sie ansaugt, ein Befeuchter nicht über dessen Feuchte hinaus befeuchten. **Mehr Leistung bringt hier nichts.** | Zielwert der Phase realistisch setzen, die Umgebung ändern (Raum kühlen/entfeuchten) oder ein stärkeres Gerät einsetzen. Weiterlaufen lassen kostet nur Strom. |

---

## B.11 Kosten (`/kosten`)

> **Erreichbar über Mehr → Automation → Energie & Kosten** (nur bei steuerbaren Geräten, B.1).
> Der Stromanteil lässt sich ohne Gerätezeitreihe nicht rechnen; Wasser, Verbrauchsmaterial und
> Anlage lassen sich von Hand erfassen.

Kosten erfassen und einsehen — getrennt nach „was dieser Grow verbraucht hat" und „was die
Anlage insgesamt gekostet hat" (Hardware, die über mehrere Grows hinweg genutzt wird). Es gibt
bewusst **keine** gemeinsame Gesamtsumme aus beidem, weil sie unterschiedliche Fragen
beantworten.

Drei Reiter: **„Dieser Grow"**, **„Anlage"**, **„Erfassen"**. Die beiden Summenkarten stehen
oberhalb der Reiter und sind immer sichtbar; Postenliste und Erfassen-Formular gehören zu ihrem
jeweiligen Reiter.

**Karte „Dieser Grow":** Gesamtbetrag, darunter Strom (aus dem gemessenen/geschätzten
Verbrauch gerechnet, nicht selbst eingetragen — „kein Preis gesetzt" ohne hinterlegten
Strompreis, dort auch **bearbeitbar**), eine aufklappbare Liste **„Je Gerät"** mit den
Stromkosten je Steckdose sowie — nur für Kategorien mit tatsächlichen Einträgen, nach Betrag
absteigend sortiert — Zeilen für Wasser, Verbrauchsmaterial, Ausstattung, Sonstiges. **Geräte
ohne Messung und ohne eingetragene Nennleistung zählen beim Strom nicht mit** (siehe Alarm
„Leistung fehlt", B.10).

**Karte „Anlage":** einmalige Kosten, die über mehrere Grows laufen. **Ohne Einträge:**
„Noch keine Kosten erfasst."

**Formular „Kosten erfassen":**
- **Art** (Auswahl): Wasser / Verbrauchsmaterial (Erde, Dünger, Filter) / Ausstattung (Lampe,
  Zelt, Lüfter) / Sonstiges.
- **Gehört zu** (Auswahl): „diesem Grow" oder „der Anlage" — bei Art „Ausstattung" wird „der
  Anlage" automatisch vorgeschlagen, lässt sich aber überschreiben.
- **Bezeichnung**, **Betrag** (Pflichtfelder), **Menge** und **Einheit** (optional), **Datum**
  (leer = heute).
- Knopf **„Erfassen"** — gesperrt ohne Bezeichnung oder Betrag. Hinweis daneben:
  „Stromkosten werden automatisch berechnet. Du brauchst sie hier nicht einzutragen."

**Listen** je erfasstem Posten mit **„Bearbeiten"** (Felder ändern, speichern) und
**„Entfernen"**.

---

## B.12 Vergleich (`/vergleich`)

> **Erreichbar über Mehr → Dein Grow → „Reports & Vergleiche".**

Stellt Kennzahlen mehrerer Grows nebeneinander — **ohne** eine Rangfolge oder einen „Sieger" zu
bestimmen, weil Unterschiede viele Ursachen haben können (Dauer, Sorte, Jahreszeit,
Aufmerksamkeit).

**Karte „Grows wählen":** Kontrollkästchen je Grow (Nummer, Name, Status). Solange weniger als
zwei gewählt sind: „Wähle mindestens zwei Grows für den Vergleich aus."

**Karte „Kennzahlen":** Tabelle mit Kennzahlen als Zeilen (mit Einheit und der Angabe, ob mehr
oder weniger davon besser ist) und den gewählten Grows als Spalten. Nicht erfasste Werte
stehen ausgegraut als „nicht erfasst", nicht als 0. Keine Spalte wird optisch als „Gewinner"
markiert.

**Karte „Was den Vergleich einschränkt":** vom Server gelieferte Einschränkungstexte (z. B.
unterschiedliche Laufzeiten, fehlende Daten) — der genaue Wortlaut hängt von den gewählten
Grows ab.

---

## B.13 Geräteaktionen (Reiter der Timeline)

> **Erreichbar über Verlauf (Timeline) → Reiter „Geräteaktionen".** Die frühere Seite „Protokoll"
> (`/audit`) gibt es nicht mehr (WP-441); die Adresse leitet zur Timeline weiter.

Lückenloses Protokoll aller angeforderten Geräteaktionen — wer/was hat wann was verändert, aus
welchem Grund, mit welchem Ergebnis und welcher gemessenen Wirkung. Rein informativ. Die
Timeline (B.4) zeigt nur, was tatsächlich geschaltet wurde; **blockierte Versuche stehen nur
hier.** Damit ist der Reiter die Antwort auf „Warum hat die Anlage X nicht getan?".

**Tabelle** (letzte 60 Einträge): Zeitpunkt, Auslöser (roh als `user`/`automation`/`ai`/`system`,
nicht übersetzt, mit Regelname falls zutreffend), Gerät, Änderung des Ausgangs (z. B.
„0 → 80 %"), angegebener Grund (bei einer Begrenzung oder Blockade zusätzlich die Grenze, die
gegriffen hat), Ergebnis (roh als `applied`/`clamped`/`blocked`/`failed`/`pending_approval`/
`rejected`; nur `applied` und `blocked` sind farblich hervorgehoben), gemessene Wirkung (steht
„—", solange das Bewertungsfenster noch läuft). Wiederholt identische Vorgänge werden
zusammengefasst („×`<n>`") statt die Tabelle mit Wiederholungen zu füllen.

**Ohne Einträge:** „Für diesen Grow wurden noch keine Geräteaktionen protokolliert." Bei einem
Grow nur mit Sensoren ist das normal.

---

## B.15 Firmware (`/firmware`)

> **Seit WP-200 unter „Knoten" (`/knoten`, Mehr → Hardware → Knoten)** als eigener Reiter
> „Firmware". Die frühere Adresse `/firmware` leitet dorthin um.

Verwaltung bekannter Nodes und registrierter Firmware-Pakete — **grow-unabhängig**.

Feststehender Hinweis oben: ein Release wird beim Registrieren signiert, ein Node nimmt nur
signierte Updates an und prüft die Signatur, **bevor** er die Datei lädt. Das Ausrollen
schickt nur den Befehl — der Node lädt und flasht selbst, das dauert einen Moment.
**Der allererste Flash geht nicht über diesen Weg:** ein neuer Knoten ist noch mit nichts
verbunden und muss einmalig per USB bespielt werden — dafür gibt es den ersten Bereich
(Abschnitt A.7).

**Wichtig:** Das blosse Hochladen eines Pakets flasht noch nichts — es macht das Update nur
verfügbar. Das Ausrollen ist der separate Knopf je Node (siehe unten).

**Bereich „Neuen Knoten hinzufügen":** der Ablauf für ein frisch angestecktes Gerät, in vier
Schritten (ausführlich in A.7).

1. **Gerät wählen** — angezeigt werden Chip und MAC-Adresse der angesteckten Geräte, **kein
   Gerätepfad**: `/dev/ttyUSB0` ist keine Eigenschaft des Geräts, sondern eine Reihenfolge,
   und nach einem Portwechsel heisst dasselbe Gerät anders. Ist ein Gerät bereits als Knoten
   eingerichtet, steht das dabei. Knopf **„Neu suchen"**; gesucht wird nur auf Klick, weil
   jede Suche jedes Gerät einzeln anspricht.
2. **Firmware schreiben** — angeboten werden nur Versionen mit Erstinstallations-Abbild, die
   zum erkannten Gerät passen. Balken mit Fortschritt. Ein unpassendes Abbild wird
   verweigert, nicht geschrieben.
3. **Was ist das für ein Knoten** — Kennung, Name, Grow-Nummer, Quelle, WLAN, die Adresse
   dieser Anlage im Netz, und die Bestückung (Sensortyp und Anschluss, vorbelegt). Für
   schaltende Knoten darunter die Schaltkanäle. **Ein leeres Passwortfeld heisst
   „unverändert".**
4. **Angekommen?** — was der Knoten zurückgemeldet hat, was ihm noch fehlt, seine serielle
   Ausgabe zum Mitlesen, und die Bestätigung. **„Eingerichtet" heisst nicht „angekommen":**
   bestätigt ist es erst, wenn sich der Knoten über das WLAN bei der Anlage meldet.

Ist ein Substratfeuchte-Sensor eingeschaltet, stehen hier zusätzlich die beiden Knöpfe
**„An der Luft"** und **„Im Wasser"** für den Abgleich.

**Bereich „Nodes":** je Zeile Name/ID, aktuelle Firmware-Version (oder „noch nicht gemeldet"),
darunter Zustand (**Online** / **Im Notbetrieb** / **Offline**), Zeitpunkt der letzten Meldung
und die Zahl der Sensoren an diesem Knoten. Falls zutreffend ein grüner Hinweis
„Update verfügbar: `<Version>`".

**Knopf „Knoten entfernen"** — nur bei Knoten, die **nicht** online sind. Er nimmt den Knoten
aus dieser Liste; ein zweiter Klick auf **„Wirklich entfernen"** führt es aus.

- **Es ist kein Eingriff an der Hardware.** Meldet sich der Knoten wieder, erscheint er
  automatisch erneut — mit derselben Kennung. Deshalb gibt es hier keine Namensbestätigung wie
  beim Löschen eines Grows.
- **Ein Knoten, an dem noch Sensoren, Geräte oder Kameras hängen, wird nicht entfernt.** Die
  Meldung nennt die genaue Zahl. Diese Einträge brauchen ihren Knoten als Herkunftsangabe:
  zuerst die Zuordnung lösen (unter Einstellungen, Feld „Node") oder die Einträge löschen.
- **Ein Knoten, der gerade online ist, wird nicht entfernt.** Er wäre in Sekunden wieder da.
  Wer ihn dauerhaft loswerden will, schaltet ihn ab oder nimmt ihm sein Token.

Sinnvoll ist das Entfernen für Testboards, vertippte Kennungen und Knoten, die es nicht mehr
gibt — sie stehen sonst für immer in der Liste.

Darunter je Node ein Knopf **„Update ausrollen"** (bzw. **„Firmware ausrollen"**, wenn der
Node noch keine Version gemeldet hat). Gibt es für den Node-Typ gar kein Release, steht dort
stattdessen der Hinweis, dass nichts auszurollen ist. Ein Klick klappt das Rollout-Formular
auf:

| Feld | Bedeutung |
|---|---|
| **Release** | Nur Releases, die zum Node-Typ passen. Vorausgewählt ist das verfügbare Update, sonst das neueste. Eine bereits laufende Version trägt den Zusatz „(läuft bereits)" — erneutes Flashen und Downgrades sind möglich. |
| **Grow** | Muss zu `GM_GROW_ID` in der Node-Firmware passen. Stimmt es nicht, landet der Befehl auf einem Topic, das der Node nicht abonniert hat — er passiert dann **folgenlos und ohne Fehlermeldung**. |
| **Hub-Adresse** | Die Adresse, unter der **der Node** den Hub erreicht — nicht die des Browsers. Vorgeschlagen wird die aktuelle Adresse mit Backend-Port und im Browser gemerkt; hinter einem Reverse Proxy oder bei getrennten Hosts muss sie überschrieben werden. |

Knopf **„Jetzt ausrollen"** veröffentlicht den signierten Befehl. Die Rückmeldung nennt Topic
und Version und weist darauf hin, dass der Node jetzt selbst lädt und flasht — die neue
Version erscheint in der Liste erst, wenn er sich das nächste Mal meldet.

Ein Rollout geht an **einen** Node. Bei mehreren Nodes den Vorgang je Node wiederholen.

**Formular „Release registrieren":** Node-Typ (das Build-Ziel, z. B. „esp32dev" oder
„m5stack-atom"), Version (nur Ziffern, punktgetrennt, z. B. „1.5.0" — sonst nicht
vergleichbar), Notizen (optional), Datei (Pflicht). Knopf **„Registrieren"**, gesperrt ohne
Datei/Version.

**Eine Version kann zwei Dateien tragen.** Das gewöhnliche Update-Abbild (`firmware.bin`)
geht an einen laufenden Knoten; das Erstinstallations-Abbild (`factory.bin`) auch auf ein
leeres, frisch ausgepacktes Gerät. Das Erstinstallations-Abbild lässt sich **nicht über
dieses Formular** hochladen — es wird beim Anlegen der Anlage vom Betreiber per
Kommandozeile hinterlegt (`devices.firmware_publish`). Ob ein Release eines besitzt, zeigt
die Liste hier nicht an; das lässt sich nur an einem erfolgreichen Erstflash im Bereich
„Neuen Knoten hinzufügen" ablesen. **Die beiden Dateien lassen sich verwechseln**, sie
heissen gleich und sehen gleich aus; die Anlage prüft deshalb beide Richtungen und sagt in
der Fehlermeldung, welche gemeint war.

**Liste „Registrierte Releases":** Node-Typ und Version, Dateigrösse, Dateiname, Prüfsumme
(gekürzt), Notizen, Knopf **„Entfernen"** (löscht sofort, ohne Bestätigungsdialog).

---

## B.16 Einstellungen (`/setup`)

Die zentrale Konfigurationsseite — hier entsteht die gesamte Anlage. Alle Formulare zeigen bei
einem Fehler die Meldung wörtlich so, wie sie vom Server kommt. Nach erfolgreichem Speichern
erscheint „Gespeichert." und bleibt stehen, bis der nächste Versuch beginnt.

**Die Seite ist in sechs Bereiche geteilt** (Reiter unter der Überschrift). Es wird immer nur
ein Bereich angezeigt; der zuletzt gewählte bleibt bis zum nächsten Aufruf gemerkt. Solange
noch nie einer gewählt wurde, startet die Seite im **Überblick**.

| Reiter | Enthält | Wann man ihn braucht |
|---|---|---|
| **Überblick** | Nächste Schritte, Anlage auf einen Blick | bei jedem Aufruf |
| **Grow** | Grow anlegen, Phase, Lichtplan, Experiment | Beginn, Phasenwechsel |
| **Hardware** | Sensoren, Kameras — je eine Karte mit Liste und Anlegen-Formular; ein Verweis zu den Knoten | Aufbau, gelegentlich |
| **Sicherheit** | Sicherheitsgrenzen, erlaubte Bereiche je Gerät, Autonomie-Level | einmal, dann selten |
| **Benachrichtigungen** | Kanäle, über die die Anlage bei Alarmen erreicht | einmal, dann selten |
| **System** | Eigenes Passwort, Benutzer, AC-Infinity-Konto, Bilder aufbewahren, Export | selten |

Am Reiter **Überblick** steht eine Zahl, solange Pflichtschritte offen sind.

**Solange noch kein Grow angelegt ist**, erscheinen keine Reiter — dann gibt es nur das
Formular „Grow anlegen", weil alles Übrige daran hängt.

**Zwei Muster, die auf der ganzen Seite gelten:**

- **Anlegen liegt unter der Liste.** Sensoren, Geräte und Kameras haben je *eine* Karte: oben
  steht, was da ist, darunter ein zugeklappter Bereich „… hinzufügen". Ab acht Einträgen
  bekommt die Liste einen eigenen Scrollbereich, damit die Seite nicht endlos wächst.
- **Was noch nicht geht, steht trotzdem da — gesperrt und mit Begründung.** Ein Lichtplan ohne
  Phase oder Sicherheitsgrenzen ohne Sensor erscheinen als gestrichelte Karte mit dem Grund im
  Klartext und meist einem Knopf, der dorthin führt, wo sich die Voraussetzung erfüllen lässt.
  Sie werden bewusst nicht ausgeblendet: eine fehlende Karte sieht aus wie eine fehlende
  Funktion.

Die folgenden Abschnitte beschreiben die einzelnen Karten. Der Reiter, unter dem eine Karte zu
finden ist, steht jeweils dabei.

### B.16.1 Überblick: „Nächste Schritte" und „Anlage auf einen Blick"

*Reiter: Überblick*

Der Reiter enthält zwei Karten.

**„Nächste Schritte"** zeigt, was für einen funktionierenden Grow schon eingerichtet ist:
Grow angelegt, Zonen, Sensoren (mit Warnung, falls ein Sensor ohne Node keine MQTT-Werte
bekommen kann), Geräte, Sicherheitsgrenzen (mit Warnung „läuft ungeschützt", falls keine
gesetzt sind), Autonomie-Level, laufende Phase. **Jeder offene Punkt hat einen Knopf
„Erledigen"**, der in den Reiter springt, in dem er erledigt wird — man muss ihn nicht selbst
suchen. Erledigte Punkte haben keinen Knopf.

Sind **alle** Pflichtschritte erledigt, heisst die Karte „Eingerichtet" und sagt das im
Klartext („Alle Pflichtschritte sind erledigt …"). Sie verschwindet nicht: eine leere Stelle
liesse offen, ob wirklich nichts aussteht oder die Anzeige nur fehlt.

Dieselbe Liste liefert die Zahl am Reiter „Überblick" — es gibt sie im Code genau einmal
(`pflichtSchritte`), damit Liste und Zahl nicht auseinanderlaufen können.

**„Anlage auf einen Blick"** ist eine vierzeilige Kurzübersicht: Sensoren (angelegt), Geräte
(registriert), Kameras (eingerichtet), Autonomie-Level (mit „nur Monitoring" bei Level 0). Je
Zeile ein Knopf **„Öffnen"** in den zuständigen Reiter.

Ohne jeden Grow gibt es keine Reiter und keinen Überblick — dann steht dort nur der Hinweis
„Noch kein Grow angelegt. Alles Weitere — Sensoren, Geräte, Sicherheitsgrenzen — hängt daran
und erscheint, sobald er steht." und darunter das Formular „Grow anlegen".

### B.16.1a Betriebsart

*Reiter: Grow · steht ganz oben, vor „Grow anlegen"*

Auswahl **„Diese Anlage"**: „beobachtet nur — messen, auswerten, warnen" oder „beobachtet
und steuert — mit schaltbaren Geräten". Gilt **anlagenweit**, nicht je Grow — Verkabelung
ist eine Eigenschaft des Zelts. Knopf **„Übernehmen"**.

Wer auf „beobachtet nur" umstellt: **jeder Grow geht auf Automatikstufe 0**, jede
Automation hört auf zu handeln. Angelegte Geräte bleiben mit ihrem Verlauf erhalten;
schaltet man später wieder auf „beobachtet und steuert", ist alles wieder da. Die
Rückmeldung nennt, wie viele Grows dabei umgestellt wurden. Diese Einstellung entscheidet,
ob Schaltpanel, Automation, Regel-Assistent, Erfahrung, Autonomie-Level und die
Gerätekarten der Einstellungen überhaupt erscheinen (B.1).

### B.16.2 Grow anlegen

*Reiter: Grow*

- **Name** (Pflicht), **Pflanzen** (Zahl, Vorgabe 4), **Medium** (Text, Vorgabe „Erde").
- Kontrollkästchen **„Phasen anlegen (vegetativ, Blüte) mit Zielbereichen"** (Vorgabe: an) —
  legt automatisch zwei Phasen mit vorbereiteten Ziel-Klimawerten an (vegetativ 28 Tage,
  22–25–28 °C / 55–65–72 % Feuchte; Blüte 56 Tage, 22–25–28 °C / 45–55–62 % Feuchte).
- Kontrollkästchen **„Zone „Room" zusätzlich zur Canopy"** (Vorgabe: an) — die Zone „Canopy"
  wird immer angelegt.
- Knopf **„Grow anlegen"**, gesperrt ohne Namen. Hinweis: „Die laufende Nummer wird automatisch
  vergeben. Der Autonomie-Level steht zunächst auf 0 — es wird nichts geschaltet, bis du es
  erlaubst."

### B.16.3 Sensor anlegen

*Reiter: Hardware · gleiche Karte wie B.16.10, unter „Sensor hinzufügen“*

- **Messgrösse** (Auswahl, z. B. Temperatur, Feuchte …), **Zone** (Auswahl, inkl. „ohne
  Zone"), **Name** (optional — leer lassen ergibt einen Namen aus Zone + Messgrösse), **Node**
  (Auswahl aus bekannten Nodes, inkl. „ohne Node" — kann nicht frei getippt werden), **Offset**
  (Kalibrierung, Vorgabe 0 — z. B. „liest ein Sensor 1,2 °C zu hoch, hier −1.2 eintragen").
- Ohne bekannten Node: „Noch kein Node bekannt. Nodes erscheinen hier von selbst, sobald sie
  sich per MQTT melden — bis dahin erreichen den Sensor nur Werte, die mit seiner Sensor-ID an
  die API gehen."
- Existiert für dieselbe Messgrösse+Zone bereits ein Sensor, erscheint (kein Fehler, nur
  Hinweis): „Für diese Größe und Zone gibt es schon einen Sensor. Zwei Sensoren derselben
  Größe in einer Zone sind erlaubt."

### B.16.4 Gerät anlegen — entfällt hier

Geräte werden **nicht mehr unter Einstellungen** angelegt oder bearbeitet, sondern
vollständig unter Geräte (B.6), Reiter „Verwalten" (WP-446/447) — damit es dafür nicht zwei
konkurrierende Orte gibt. Alle Felder (ID, Name, Art, Treiber, Zone, Ausgang min/max %,
treiberspezifische Konfiguration) stehen dort im Bearbeiten-Formular.

### B.16.5 Sicherheitsgrenzen

*Reiter: Sicherheit · gesperrt ohne Sensor*

- **Temperatur max/min °C**, **Feuchte max %**, **Geräteausgang max %** (gilt für alle
  Geräte), **Sensor-Timeout s** (siehe unten).
- **Wichtig:** Dieses Formular **ersetzt beim Speichern alle** Sicherheitseinstellungen
  vollständig — leere Felder werden nicht geprüft, bestehende, nicht bearbeitete Werte werden
  im Hintergrund automatisch mitgeführt, damit sie nicht verloren gehen.
- Notfall-Halten und feinere geräteweise Grenzen lassen sich in dieser Oberfläche nicht
  einstellen, nur über die Programmierschnittstelle direkt.

#### Sensor-Timeout — die wichtigste Einstellung für eine Überwachungsanlage

Der Wert sagt: **wie lange darf eine Messgrösse schweigen, bevor die Anlage das meldet.**
Er tut zwei Dinge, und für die meisten Anlagen zählt das zweite:

1. **Er sperrt die Automation.** Sind alle Sensoren älter als der Wert, schaltet keine
   Regel mehr — wer nichts sieht, soll nicht steuern. Eingriffe von Hand bleiben erlaubt:
   ein Mensch darf im Blindflug handeln, eine Regel nicht. *Ohne eigene schaltbare Geräte
   hat dieser Teil keine Wirkung.*
2. **Er erzeugt die Ausfallwarnung.** Jede Messgrösse, die länger als der Wert nichts
   liefert, wird als Warnung gemeldet und über den eingerichteten Kanal zugestellt.

**Ein leeres Feld bedeutet nicht „Vorgabe", sondern: keine Ausfallwarnung.** Das ist die
gefährlichste Einstellung, die dieses Formular kennt — denn ein stiller Sensor sieht auf
dem Dashboard aus wie ein stabiles Klima. Die letzte gemessene Zahl steht weiter da,
unverändert, und nichts sagt, dass sie von vor drei Stunden ist. Genau eine unveränderte
Zahl wirkt beruhigend.

**Empfehlung: 300 Sekunden (5 Minuten).** Das Feld ist damit vorbelegt.

| | |
|---|---|
| Ein ESP32-Knoten sendet typisch alle | 10–15 Sekunden |
| 300 s entsprechen damit | rund 25 verpassten Meldungen in Folge — kein Zufall mehr |
| **Kürzer** (z. B. 60–120 s) | Fehlalarme: ein WLAN-Aussetzer oder ein Router-Neustart dauert leicht eine Minute |
| **Länger** (z. B. 1800 s) | Ein echter Ausfall bleibt eine halbe Stunde unbemerkt — in der Zeit wandert die Temperatur in einem Zelt weit |

**Faustregel:** etwa das **Zwanzigfache des Sendeintervalls** des langsamsten Sensors,
mindestens aber zwei Minuten. Wer später einen Sensor mit trägerem Takt ergänzt (eine
Bodenfeuchte, die alle fünf Minuten misst), muss den Wert mitziehen — sonst meldet die
Anlage einen Ausfall, den es nicht gibt.

Der Wert gilt **je Grow**, nicht je Sensor. Er ist damit die grobe Zusage „irgendetwas
schweigt"; die feine Frage, ob ein einzelner Messwert für eine Kennzahl noch frisch genug
ist, beantwortet `stale_after_s` am Sensor selbst (Vorgabe 120 s, siehe B.16.10).

### B.16.6 Erlaubte Bereiche je Gerät

*Reiter: Sicherheit · gesperrt ohne Gerät*

- Je Gerät ein Feldpaar „min %"/„max %". **Ohne gesetzten Bereich schaltet die Anlage dieses
  Gerät auf Autonomie-Level 4 nicht selbständig** — leer bedeutet „kein erlaubter Bereich",
  nicht automatisch 0–100 %.
- Ab Level 4: „die Anlage schaltet selbst — aber nur Geräte, für die hier ein Bereich steht,
  und nur innerhalb davon." Unter Level 4 begrenzen diese Werte nur, was Regeln/Freigaben
  schalten dürfen.

### B.16.7 Autonomie-Level

*Reiter: Sicherheit · gesperrt ohne Sicherheitsgrenzen oder ohne Gerät*

Auswahl der sechs Level (siehe Tabelle in Teil A.9), Knopf **„Übernehmen"**. Erläuterungstext
direkt darunter, welche Wirkung jeder Level konkret hat.

### B.16.8 Phase (Phasenwechsel)

*Reiter: Grow*

Zeigt die laufende Phase, Auswahl zum Wechseln zu einer anderen angelegten Phase, Knopf
**„Phase wechseln"** (gesperrt, wenn die Auswahl schon die laufende Phase ist). Ein Wechsel
beendet die laufende Phase, setzt die Zielbereiche der neuen und trägt ein Ereignis in die
Timeline ein — **nicht ohne Weiteres rückgängig** zu machen.

### B.16.9 Lichtplan

*Reiter: Grow · gesperrt ohne angelegte Phase*

Nur bearbeitbar, wenn eine Phase läuft (der Plan gehört zur Phase, nicht zum Gerät). Felder
**„An"**/**„Aus"** (Ortszeit, Format HH:MM, darf über Mitternacht gehen), **„Rampe (min)"**
(Vorgabe 15, 0 = hart schalten). Bei ausgefüllten Zeiten wird die Tageslichtdauer direkt
angezeigt. Knopf **„Lichtplan setzen"**, Knopf **„Plan entfernen"**.

**Wichtig:** Ein gesetzter Lichtplan **allein schaltet noch kein Gerät** — dafür braucht es
zusätzlich eine passende Automationsregel, die auf diesen Zeitplan reagiert.

### B.16.10 Sensoren verwalten

Unter **Mehr → Sensoren** stehen direkt bei jedem Sensor der letzte Messwert mit
Einheit und Messzeit sowie die grünen Datenfluss-Balken der letzten 24 Stunden.
Die Anzeige aktualisiert sich alle 30 Sekunden. Die Balken zählen empfangene
Messwerte; graue, flache Abschnitte zeigen Lücken. „Nicht aktuell“ richtet sich nach
der eingestellten Sensor-Wartezeit. Ohne Knotenzuordnung ist kein Balkenverlauf
verfügbar; der letzte Messwert bleibt sichtbar. **Bearbeiten** steht daneben.

*Reiter: Hardware · oberer Teil derselben Karte wie B.16.3*

Liste bestehender Sensoren mit Bearbeiten-Bereich: Name, Zone, Node, Offset, „Veraltet nach
(s)". Aktionen: **Speichern**, **Stilllegen/Wieder aktivieren** (behält Messwerte, liefert nur
keine neuen mehr), **Löschen** (zweistufiges Muster, siehe B.1).

**Sensor aus einem gelöschten Grow weiterverwenden:** Unter **Vorhandenen Sensor
übernehmen** erscheinen Sensoren, die gerade keinem Grow zugeordnet sind. Wähle zuerst
oben den neuen Grow, dann den Sensor und **Diesem Grow zuweisen**. Die ausführliche
Anleitung mit Beispiel steht in [B.17](#grows-loeschen).

### B.16.11 Geräte verwalten — entfällt hier

Siehe B.16.4: Geräte verwalten (inklusive der treiberspezifischen Konfiguration, die dort
im Gegensatz zu früher **mit** bearbeitet werden kann) geschieht vollständig unter Geräte
(B.6), Reiter „Verwalten".

### B.16.12 Benutzer

*Reiter: System*

**Nur sichtbar für die Rolle „owner".** Liste bestehender Benutzer mit Rollenauswahl direkt in
der Zeile (wirkt sofort) und Knopf „abschalten"/„freigeben" (der eigene Zugang und der letzte
verbliebene Owner lassen sich nicht abschalten). Formular für einen neuen Benutzer: Name,
Passwort (mind. 10 Zeichen), Rolle. Es gibt **keine** Löschfunktion für Benutzer — nur
Abschalten, damit die Herkunft jedes Protokolleintrags nachvollziehbar bleibt.

### B.16.13 Alarm-Zustellung

*Reiter: System*

Liste eingerichteter Kanäle mit Statuspunkt, Knopf **„Probemeldung"** (testet die Zustellung
sofort), **„abschalten"/„einschalten"**, **„entfernen"**. Zeigt Zeitpunkt der letzten
erfolgreichen bzw. fehlgeschlagenen Zustellung. Neuer Kanal: Name, Webhook-URL, Mindest-
Schweregrad (ab info / ab Warnung / nur kritisch). Ein zuvor gesetztes Geheimnis (z. B. in
der Webhook-Konfiguration) erscheint beim Bearbeiten leer — leer lassen ändert daran nichts.

### B.16.14 Bilder aufbewahren

*Reiter: System*

Vorschau der automatischen Foto-Aufräumregel: Anzahl Bilder, die beim nächsten Lauf entfernt
würden, Anzahl, die als Tagesbild bleibt, Anzahl geschützter Bilder. Knopf **„Jetzt
aufräumen"** — **nicht rückgängig zu machen**. Die Aufbewahrungsfrist selbst lässt sich nur
über eine Server-Einstellung setzen (`MOTHERPLANT_IMAGE_RETENTION_DAYS`, Teil A.10), nicht über
diese Oberfläche.

### B.16.15 Experiment

*Reiter: Grow*

Kontrollkästchen „Dieser Grow ist ein Experiment" — erst dann erscheinen: Frage (Freitext, was
der Grow beantworten soll), Baseline (Auswahl eines anderen Grows als Vergleich), Primary
Metric (Auswahl aus den Kennzahlen, die die Anlage tatsächlich messen kann). Ergebnis erscheint
danach auf dem Dashboard (B.2).

### B.16.16 Kamera hinzufügen

*Reiter: Hardware · gleiche Karte wie B.16.17, unter „Kamera hinzufügen“*

Fehlt ein Kameratreiber, ist der Anlegen-Knopf gesperrt mit dem Hinweis „Es ist kein
Kameratreiber geladen." Felder: ID (Pflicht), Name (leer → ID), Zone, Treiber (Auswahl mit
Beschreibung), „Aufnahme alle … Minuten" (leer = keine Intervallaufnahme), „Tagesbild um …
Uhr" (leer = kein tägliches Referenzbild), Auswahl **„Nachts nicht aufnehmen"** (Vorgabe:
aus) — schaltet, wenn aktiviert, in einem Zeitfenster **„Nachtruhe von"**/**„Nachtruhe bis"**
(Ortszeit) die Aufnahme ab; sinnvoll für Kameras ohne Infrarot.

**Zwei Treiber stehen zur Auswahl:**

| Treiber | Wofür |
|---|---|
| `simulation` | Ohne Hardware — erzeugt Bilder mit wachsender Fläche, immer verfügbar (Spec §49). |
| `v4l2` | Eine echte USB-Webcam am Hub-Rechner (UVC-Standard, z. B. per USB an einen Raspberry Pi oder NUC gesteckt). |

**Eine USB-Kamera einrichten (`v4l2`):**

1. Kamera per USB anstecken. **Mehr ist am Host nicht zu tun** — kein Pfad heraussuchen,
   nichts in die `.env` eintragen. Der Hub darf über
   `device_cgroup_rules: "c 81:* rmw"` in `docker/docker-compose.yml` auf Videogeräte
   zugreifen, findet sie über `/sys/class/video4linux` und legt sich die Gerätedatei
   selbst an. Läuft der Backend-Dienst noch aus einer älteren Compose-Datei, einmal
   `docker compose -f docker/docker-compose.yml up -d backend`.
2. Auf `/setup`, Reiter **Hardware**, unter „Kamera hinzufügen": das Feld **Kamera**
   sucht beim Öffnen und listet die angeschlossenen mit Klarnamen. Auswählen, ID und Name
   vergeben. Optional `width`/`height` (Vorgabe 1920×1080) —
   `v4l2-ctl --list-formats-ext` zeigt, welche Auflösungen das Gerät in MJPG tatsächlich
   unterstützt.
3. Zur Auswahl steht nur, was **MJPG** liefert: eine Webcam legt oft mehrere Knoten an
   (Bild, Metadaten, ggf. Infrarot für Windows Hello), und nur einer davon liefert
   Bilder. Die übrigen zeigt die Suche mit Grund an, statt sie zu verschweigen.
4. Gespeichert wird die **Kennung** der Kamera (`046d:085e:7AC013F9:0` — Hersteller,
   Modell, Seriennummer, Knoten), nicht `/dev/video0`. Ein Portwechsel ändert die Nummer,
   nicht die Seriennummer: die Einrichtung überlebt ihn. Ein fester Pfad bleibt über das
   Feld `device` möglich, wird aber nicht empfohlen.
5. „Jetzt aufnehmen" (B.16.17) testet die Verbindung sofort. Eine Fehlermeldung nennt die
   Ursache im Klartext (Kamera nicht gefunden, keine Rechte, falsche Auflösung,
   Zeitüberschreitung).

### B.16.17 Kameras (Verwaltung)

*Reiter: Hardware · oberer Teil derselben Karte wie B.16.16*

Nur sichtbar bei mindestens einer Kamera. Je Kamera: Name, Treiber, Zone, Zeitplan, Knopf
**„Jetzt aufnehmen"** (sofortige Aufnahme), letztes Bild als Vorschau, Gesamtzahl der
Aufnahmen, ggf. Fehlermeldung der letzten fehlgeschlagenen Aufnahme. Bearbeiten, Stilllegen,
Entfernen wie bei Sensoren/Geräten.

### B.16.18 Daten exportieren

*Reiter: System*

- **„Ganzen Grow herunterladen"** — eine ZIP-Datei mit Manifest, allen Tabellen und Bildern.
- Liste einzelner Datensätze/Tabellen mit Zeilen-/Spaltenzahl und Download in CSV und NDJSON;
  ein Parquet-Link erscheint nur, wenn dieses Format tatsächlich verfügbar ist.
- Aufklappbarer Bereich **„Was nicht enthalten ist"** — nennt wörtlich, welche Daten fehlen.
- Zusätzlicher Link **„Manifest als JSON"**.

Alle Daten des eigenen Grows lassen sich damit jederzeit vollständig mitnehmen.


<a id="grows-loeschen"></a>

## B.17 Grow umbenennen, löschen und Sensoren weiterverwenden

### Grow-Aufgaben

Der Menüpunkt **Grow** öffnet den gewählten Grow. Im Kopf stehen Name, Status und
aktuelle Phase. Der Einstieg öffnet direkt **Aktuelle Phase**. Die weiteren Aufgabenreiter
führen zu **Zielbereiche & Licht**, **Feuchteführung**, **Vorlagen**, **Messorte** und
**Grow-Daten**. Wenn mehrere Grows existieren,
bleibt die Auswahl im Seitenkopf und in der Adresse sichtbar.

**Messorte** beschreiben Sensorpositionen innerhalb eines Grows, etwa Pflanzenbestand
und Raum. Ein einzelner Sensor funktioniert ohne zusätzlichen Messort. Beim Entfernen
zeigt die Oberfläche, wie viele Sensoren und Geräte ihre Ortszuordnung verlieren;
die technische Kennung liegt in einem aufklappbaren Detail.

Unter **Vorlagen** lässt sich die Phasenfolge vor dem Anwenden ansehen. Das Ersetzen
vorhandener Phasen erfordert einen zweiten, ausdrücklichen Schritt. Über
**Ausgewählte Vorlage bearbeiten** öffnet sich der Editor für Metadaten, alle Phasen,
Tag-/Nachtziele, Rampen, Lichtpläne, Prioritäten und Sicherheitsgrenzen. Eine
mitgelieferte Vorlage wird als eigene Kopie gespeichert; bei einer eigenen Vorlage
entsteht eine neue Version. Laufende Grows ändern sich durch das Bearbeiten der
Vorlage nicht automatisch.

### Einen Grow umbenennen

Der Name ist nur eine Beschriftung — du kannst ihn jederzeit ändern.

1. Öffne **Grow verwalten** (neben der Grow-Auswahl auf der Startseite) oder
   **Mehr → Grow verwalten**.
2. Wähle den Grow aus.
3. Ändere in der Karte **Name** das Feld und klicke **Namen speichern**.

**Was sich dadurch nicht ändert:** Messwerte, Fotos, Timeline, Phasen, Sensoren und
Geräte bleiben unverändert an diesem Grow — sie hängen an seiner Nummer, nicht am Namen.
Auch die Nummer selbst (`#3`) bleibt.

**Ein Hinweis zum Löschen:** die Sicherheitsfrage beim endgültigen Löschen verlangt den
**aktuellen** Namen. Wenn du umbenennst, tippe danach den neuen.

### Einen alten Grow löschen

Ein **Grow** ist ein einzelner Durchlauf mit seinen Messwerten, Fotos und Notizen.
Dein Temperatursensor kann dagegen viele Durchläufe begleiten. Deshalb kannst du einen
alten Grow löschen und denselben Sensor anschließend für einen neuen Grow verwenden.
Für die folgenden Schritte brauchst du kein Terminal und keine Programmierkenntnisse.

### Erst entscheiden: nur beenden oder wirklich löschen?

| Dein Wunsch | Passende Aktion | Was passiert mit den bisherigen Daten? |
|---|---|---|
| Der Durchlauf ist fertig; ich möchte später noch Fotos und Werte ansehen. | **Grow abschließen** | Die Daten bleiben erhalten. |
| Ich habe den Durchlauf vorzeitig beendet und möchte die Aufzeichnungen behalten. | **Grow abbrechen** | Die Daten bleiben erhalten. |
| Ich brauche den alten Durchlauf nicht mehr und möchte seine Daten entfernen. | **Grow mit allen Daten endgültig löschen** | Die Daten werden aus der Anwendung entfernt. Es gibt keinen Papierkorb. |

**Nur für einen neuen Grow musst du den alten nicht löschen.** Wenn du noch unsicher
bist, schließe ihn zunächst ab und behalte seine Aufzeichnungen.

### Schritt für Schritt: einen alten Grow löschen

**Direkt von der Startseite:** Neben der Grow-Auswahl findest du **Grow verwalten**.
Damit öffnest du die Verwaltung bereits mit dem angezeigten Grow. Über **Zurück zu
Grow** gelangst du wieder zur Startseite. Alternativ führt der folgende Weg über Mehr.

1. Öffne in der Navigation **Mehr**. Auf dem Handy steht dieser Punkt unten.
2. Öffne **Grows verwalten**.
3. Wähle unter **Grow auswählen** den alten Durchlauf. Prüfe **Nummer und Name**, damit
   du nicht versehentlich einen anderen Grow auswählst.
4. Läuft er noch, klicke zuerst auf **Grow abschließen** oder **Grow abbrechen**.
   Dieser Schritt allein löscht noch nichts. Anschließend erscheint der Löschbereich.
5. Lies die Übersicht unter **Dauerhaft löschen**. Dort steht beispielsweise, wie viele
   Bilder, Messwerte und Timeline-Einträge betroffen sind. Sichere vorher die Fotos oder
   Aufzeichnungen, die du behalten möchtest; einen Export findest du unter
   **Mehr → Grow-Einstellungen → System → Daten exportieren** (B.16.18).
6. Gib im Bestätigungsfeld den **vollständigen Namen genau wie angezeigt** ein,
   einschließlich Leerzeichen und Groß-/Kleinschreibung. Heißt dein Grow etwa
   „Sommer 2026“, gib `Sommer 2026` ein. Die Nummer gehört nur dazu, wenn sie tatsächlich
   Teil des Namens ist.
7. Erst bei passendem Namen wird **Grow mit allen Daten endgültig löschen** anklickbar.
   Prüfe den Namen ein letztes Mal und klicke darauf.
8. Warte auf die Erfolgsmeldung. Der Grow verschwindet danach aus der Liste.
   Wenn du ihn zuvor auf einer anderen Seite ausgewählt hattest, wird nach dem
   Aktualisieren der Grow-Liste ein verbleibender Grow ausgewählt.

Solange du Schritt 7 nicht ausgeführt hast, kannst du den Löschbereich einfach verlassen.

### Was wird gelöscht, was bleibt?

**Gelöscht werden die Daten dieses Grows:** seine Fotos einschließlich der gespeicherten
Bilddateien und Bildanalysen, Messwerte und daraus berechnete Verläufe, Phasen und
Zielbereiche, Notizen und Ereignisse in der Timeline, Hinweise und Empfehlungen,
Alarme, Protokolle, Kosten- und Geräteverläufe sowie seine Automationen und eigenen
Benachrichtigungseinstellungen. Die Aufzeichnungen anderer Grows bleiben erhalten.

**Deine Hardware bleibt eingerichtet:** Sensoren, Kameras und steuerbare Geräte werden
nicht aus der Hardware-Liste gelöscht. Sie werden deaktiviert und sind dem alten Grow
nicht mehr zugeordnet. „Deaktiviert“ bedeutet hier: Die Software verwendet sie zunächst
nicht weiter. Das ist kein Ausschalten ihrer Stromversorgung. Noch eingeschaltete,
zugeordnete Geräte müssen vor der Grow-Löschung über die Gerätesteuerung ausgeschaltet
werden; andernfalls nennt die Anwendung diesen Grund und verhindert die Löschung.

Auch gemeinsame Vorlagen und allgemeine Einstellungen bleiben erhalten. Bereits
heruntergeladene Dateien, versendete Nachrichten und vorhandene **Backups** werden nicht
mitgelöscht. Ein Backup ist eine separat gespeicherte Sicherung; wenn du eine alte
Sicherung wiederherstellst, kann darin auch der gelöschte Grow wieder enthalten sein.

### Schritt für Schritt: den erhaltenen Sensor im neuen Grow verwenden

Beispiel: Du hast „Sommer 2026“ gelöscht und möchtest deinen vorhandenen
Temperatursensor jetzt für „Herbst 2026“ nutzen.

1. Falls noch nicht geschehen, lege über **Mehr → Neuen Grow starten** den neuen Grow an.
2. Öffne **Mehr → Sensoren & Kameras**.
3. Wähle **oben den neuen Grow** aus, im Beispiel „Herbst 2026“. Wenn es nur einen Grow
   gibt, wird kein zusätzliches Auswahlfeld angezeigt.
4. Suche im Bereich **Sensoren** nach **Vorhandenen Sensor übernehmen**.
5. Wähle unter **Sensor auswählen** den gewünschten Sensor.
6. Klicke auf **Diesem Grow zuweisen**. Der Sensor erscheint anschließend in der
   Sensorliste des neuen Grows und wird wieder aktiviert.
7. Wenn du einen Messort angeben möchtest, öffne beim Sensor **Bearbeiten** und wähle
   eine **Zone** des neuen Grows. Eine Zone bezeichnet den Messort, etwa den Bereich
   über den Pflanzen. Die Zone des alten Grows wird nicht übernommen.
8. Prüfe auf der Grow-Startseite, ob neue Messwerte eintreffen. Das kann bis zur nächsten
   regulären Messung dauern. Der Sensor und sein angeschlossener Sensorknoten müssen
   dafür erreichbar und eingeschaltet sein.

Du musst den Sensor nicht erneut anlegen. Seine Verbindungseinstellungen und seine
**Kalibrierung** bleiben erhalten. Kalibrierung bedeutet hier eine gespeicherte Korrektur
für die Messung, etwa ein Ausgleich um 0,5 °C. Die gelöschten Messwerte des alten Grows
kommen durch die Wiederverwendung nicht zurück; neue Messungen gehören zum neuen Grow.

Die Auswahl **Vorhandenen Sensor übernehmen** gilt für Sensoren. Sie übernimmt Kameras
und steuerbare Geräte nicht automatisch mit.

### Wenn etwas nicht klappt

| Was du siehst | Was du tun kannst |
|---|---|
| Der Löschknopf bleibt grau. | Prüfe den vollständigen Grow-Namen im Bestätigungsfeld. Während eines laufenden Löschvorgangs bleibt der Knopf ebenfalls gesperrt. |
| Es erscheint nur „Grow abschließen“ oder „Grow abbrechen“. | Beende den Grow zuerst mit einer dieser Aktionen. Danach lässt sich die endgültige Löschung bestätigen. |
| Es fehlen die nötigen Rechte. | Bei aktivierter Anmeldung darf nur ein Administrator oder Eigentümer einen Grow vollständig löschen. Bitte die Person, die deine Anlage verwaltet. |
| Zugeordnete Geräte sind noch eingeschaltet. | Schalte sie über die Gerätesteuerung aus und versuche die Löschung erneut. |
| „Die Bilddateien werden im Hintergrund weiter bereinigt.“ | Die Grow-Daten sind bereits gelöscht, aber noch nicht alle Dateien entfernt. Lass die Anwendung laufen; sie versucht die Dateibereinigung erneut. Bleibt das Problem bestehen, lass die Anlage auf Speicher- oder Zugriffsfehler prüfen. |
| „Vorhandenen Sensor übernehmen“ fehlt oder mein Sensor steht nicht darin. | Die Auswahl zeigt nur Sensoren ohne Grow-Zuordnung. Prüfe, ob der alte Grow wirklich gelöscht und nicht nur abgeschlossen wurde. Prüfe außerdem, ob du den richtigen neuen Grow ausgewählt hast. |
| Nach der Übernahme kommen keine Werte. | Prüfe Stromversorgung und Verbindung des Sensors beziehungsweise seines Sensorknotens. Kontrolliere unter **Bearbeiten** die Einstellungen; lege nicht vorschnell einen zweiten Eintrag für denselben Sensor an. |
