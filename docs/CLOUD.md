# Cloud-Betrieb

Zieltopologie für den zentralen Server. **Warum** es so aussieht, steht in ADR-0025 —
diese Datei beschreibt nur, was gebaut wird.

Stand: 2026-09-06 · **Gebaut und auf `ubuntu-8gb-fsn1-1` durchgemessen** (WP-180, 183a/b,
184, 185, 187, 188). Offen: WP-186 (Node ohne Hub) und WP-189 (Netzwerkkamera).

**Was noch nicht geprüft werden konnte, weil die Kundenmaschine fehlt:** ein echtes
Let's-Encrypt-Zertifikat, ein Portscan von aussen, ein echter Reboot. Alles andere lief
mit zwei Instanzen nebeneinander.

## Die Maschine

| | |
|---|---|
| Host | `ubuntu-8gb-fsn1-1`, Hetzner vServer (KVM), Falkenstein |
| IP | 168.119.98.253 |
| Ausstattung | 4 vCPU · 7,6 GiB RAM · 8 GiB Swap · 150 GB |
| System | Ubuntu 26.04.1 LTS |

Diese Maschine ist die **dev**-Kiste aus dem Drei-Maschinen-Plan von WP-180
(prod · dev · Hub).

**Die Kundeninstanzen kommen auf eine eigene Maschine** (entschieden 2026-09-06). Sie ist
noch nicht bestellt. Dann sind es vier: dev, prod, **customer**, Hub.

**Kapazität — gemessen am 2026-09-06, und die Schätzung war viermal zu hoch:**

| | je Instanz |
|---|---|
| backend | 128 MiB |
| db (Postgres + TimescaleDB) | 90 MiB |
| frontend (Standalone-Build) | 33 MiB |
| mqtt | 1 MiB |
| **Summe** | **~250 MiB** |

**Das ist ein Leerlaufwert mit leerer Datenbank, und so gehört er gelesen.** Unter Last
wächst vor allem Postgres — Messreihen, Kompression, Continuous Aggregates. Die Zahl sagt
darum nicht „30 Kunden passen drauf", sondern: **der Grundverbrauch ist kein Hindernis, und
die Maschine wird nach den Daten bemessen, nicht nach der Zahl der Instanzen.** Für den
Anfang reichen 8 GB mit Reserve.

Die Images: `motherplant-frontend` 303 MB, `motherplant-backend` 416 MB.

## Die Vokabeln

| Wort | Was es ist |
|------|------------|
| **Node** | der **ESP32** mit Sensoren und Aktoren |
| **Hub** | die **Maschine, auf der die Plattform läuft** — Backend, Datenbank, Broker, Oberfläche |

**„Hub" ist eine Rolle, kein Ort.** Der zentrale Hetzner-Server ist ein Hub. Ein Raspberry
beim Kunden wäre ebenso einer. Ein Node ist nie ein Hub.

## Zwei Betriebsformen, und dazwischen nichts

Ein Kunde wählt eine. Sie schliessen einander aus — **es gibt keine Mischform und keinen
Spiegelbetrieb** (ADR-0025, Entscheidung 1).

| | **Form A — lokal** | **Form B — remote** |
|---|---|---|
| Hub | beim Kunden | der zentrale auf Hetzner |
| Node sendet an | den Hub im eigenen Netz | direkt an Hetzner |
| Cloud | **keine** | ist die ganze Anlage |
| Schaltpfad | ja, vollständig | **nein** |
| Kamera | ja (USB) | **heute nicht** (WP-189) |
| Internet nötig | nein | ja |

### Form A — lokal

```
Kunde
┌──────────────────────────────────────────────┐
│ Node ──MQTT──▶ Hub ──▶ Aktoren               │
│                 ├─ Safety + Gateway          │
│                 ├─ Datenbank · Oberfläche    │
│                 └─ Kamera (USB)              │
└──────────────────────────────────────────────┘
        keine Verbindung nach Hetzner
```

Der Stand von heute, unverändert — so betreibt der Benutzer die Anlage selbst. Läuft ohne
Internet vollständig (ADR-0001). **Bekommt keine Cloud-Anbindung.**

### Form B — remote

```
Kunde                     Hetzner
┌──────────┐              ┌──────────────────────────────┐
│ Node ────┼──MQTT/TLS───▶│ Instanz des Kunden           │
│ Node ────┤              │ Messen · Auswerten · Erklären│
│ Node ────┘              │ Empfehlen — kein Schalten    │
└──────────┘              └──────────────────────────────┘
```

Kein Gerät beim Kunden ausser den Nodes. **Es gibt keinen Aktorpfad**, weder in der
Oberfläche noch in der API — nicht „ist gerade nicht erreichbar", sondern gibt es nicht.
Empfehlungen (§55) entstehen wie sonst und werden von einem Menschen von Hand umgesetzt.

Fällt die Leitung aus, puffert der Node und liefert nach. Wie lange und was danach
passiert, entscheidet WP-186.

**Und Form B hat heute keine Kamera.** Der einzige Kameratreiber ist `camera_v4l2` — eine
USB-Kamera an einem Hub. Ohne Kamera kein Referenzbild (§26), ohne Referenzbild keine
Bildauswertung (ADR-0019) — und das ist nach Spec §77.3 gerade die grösste Funktion, die
ohne Aktorzugriff nutzbar wäre. **WP-189 ist damit die Bedingung, unter der Form B ein
Produkt ist**, keine Zutat.

### Was nicht gebaut wird

`ARCHITECTURE.md` kennt einen dritten Modus `LOCAL+CLOUD` — Hub ist die Wahrheit, die Cloud
bekommt eine Kopie. **Der wird nicht gebaut.** Er wäre ein Abgleich zweier Datenbestände
samt Konflikten, Reihenfolge und Teilausfällen, und der Gewinn wäre Fernzugriff für
Kunden, die schon alles haben.

## Aufbau des Servers

```
                    Internet
                       │
              ┌────────┴────────┐
              │  nginx          │  eigenes Compose-Projekt `motherplant-edge`
              │  Kantenproxy    │  TLS · verteilt nach Hostname
              └──┬───────────┬──┘  haengt in JEDEM Instanznetz
                 │           │
    site-001_default    site-002_default      ← eigenes Netz je Instanz
    ┌─────────────┐    ┌─────────────┐
    │ frontend    │    │ frontend    │  Alias: site-00N-frontend
    │ backend     │    │ backend     │
    │ postgres    │    │ postgres    │
    │ mosquitto   │    │ mosquitto   │  Port 8883+N auf dem Host
    └─────────────┘    └─────────────┘
     eigene Volumes     eigene Volumes
```

Ein Compose-Projekt je Kunde, aus **denselben** Images, mit `docker-compose.prod.yml` plus
`docker-compose.instance.yml`. Angelegt wird das mit `scripts/instance.sh`, nie von Hand.

**Getrennt wird durch das Betriebssystem, nicht durch Code.** Es gibt kein `tenant_id` und
wird keins geben, solange ADR-0025 gilt.

### Warum jede Instanz ihr eigenes Netz hat

Der erste Entwurf hatte ein gemeinsames Kantennetz, in dem alle Frontends hingen. **Das ist
keine Grenze.** Das Frontend leitet `/api/*` containerintern an sein Backend weiter
(WP-016b) — wer also `http://site-002-frontend:3000/api/v1/…` aufrufen kann, spricht mit
dem Backend von site-002. Die Anmeldung steht davor, aber der **Netzweg** ist offen, und
genau den soll „eine Instanz je Kunde" zumachen. Ein übernommener Container eines Kunden
hätte Reichweite zu allen anderen gehabt.

Jetzt sieht keine Instanz eine andere; nur der Proxy sieht alle. Nachgeprüft: die Instanzen
liegen in verschiedenen Subnetzen und können einander nicht auflösen.

### Was Compose von selbst richtig macht

Volumes und Netze trägt Compose unter dem **Projektnamen** ein: `site-001_db-data`,
`site-001_default`. Die Trennung ist damit der Normalfall und keine Zutat — der Gewinn, um
dessentwillen ADR-0025 „eine Instanz je Kunde" gewählt hat.

**Die Falle daneben:** `docker-compose.yml` trägt `name: motherplant` fest. Ohne `-p` fasst
jeder Aufruf die Produktivinstanz an. `scripts/instance.sh` setzt ihn immer.

### Die Befehle

```
scripts/instance.sh anlegen <instanz> <hostname> <e-mail>
scripts/instance.sh liste          Instanzen, Dienste, Proxy-Anbindung
scripts/instance.sh pruefen        erreichbar? (fuer einen Cronjob, Rueckgabewert zaehlt)
scripts/instance.sh heilen         Proxy wieder in alle Instanznetze haengen
scripts/instance.sh sichern        sichern UND zurueckspielen
scripts/instance.sh aktualisieren  einmal bauen, alle fahren dasselbe
scripts/instance.sh loeschen <instanz>
```

### Die Falle, die man kennen muss

**Ein `docker compose up -d --force-recreate proxy` nimmt den Proxy aus allen
Instanznetzen.** Ein Server-**Neustart** tut das nicht — der behält sie (nachgemessen).

Seit dem Variablen-Upstream ist das eine **Störung** statt eines Ausfalls: die betroffene
Instanz gibt 502, die Nachbarn laufen weiter. Sichtbar in der Spalte `PROXY` von
`instance.sh liste`, behoben mit `instance.sh heilen`.

**Warum das nicht anders geht:** nginx löst einen festen Upstream-Namen beim Laden der
Konfiguration auf. Mit einem festen Namen hätte eine einzige fehlende Instanz den ganzen
Proxy am Starten gehindert — im Testlauf nachgestellt, da antwortete keine einzige
Instanz mehr.

### Was daraus folgt

- **Der Topic-Baum bleibt unverändert.** `grow/{grow}/…` aus `docs/MQTT.md` — zwei Kunden
  mit `grow/001` kollidieren nicht, weil es zwei Broker sind.
- **Das Datenmodell bleibt unverändert.** Keine Migration, kein Umbau der Abfragen.
- **Backup ist je Instanz** (ADR-0016). Ein Kunde löschen heisst: Stack weg, Volume weg.
- **Eine Auswertung über alle Kunden gibt es nicht.** Das ist der Preis, nicht ein Mangel.

## Wie eine Instanz heisst

**`site-001.motherplant.io`**, hochgezählt (entschieden 2026-09-06).

**Warum nicht die naheliegenden:**

* **`grow`** ist im Datenmodell vergeben. Ein Grow ist ein erstklassiges Objekt, und **eine
  Instanz enthält viele davon** — `grow-001.motherplant.io/grows/7` wäre eine Einladung zum
  Missverständnis.
* **`kunde` / `customer` / `client`** benennt das Verhältnis, nicht die Sache. Es steht in
  jeder Adressleiste, die ein Kunde sieht, und sagt ihm nur, dass er einer ist.
* **`tenant`** ist Fachjargon und beschreibt ausserdem etwas, das es hier ausdrücklich
  nicht gibt (ADR-0025: keine Mandantenfähigkeit im Code).
* **`inst` / `instance` / `node`** ist Infrastrukturvokabular. `node` ist zusätzlich
  vergeben — das ist der ESP32.

**`site` ist frei** (im Backend kommt es nirgends vor, geprüft) und heisst schlicht: der
Ort, an dem etwas wächst. Neutral, englisch, kein Fachwort.

**Dreistellig mit führenden Nullen**, weil das die Hauskonvention ist: `docs/MQTT.md`
schreibt die Grow-Nummer als `001`, „weil eine Nummer auf einem ESP32 leichter zu
konfigurieren ist als eine UUID".

**Der Preis, ausdrücklich:** eine gezählte Adresse verrät, wie viele Kunden es gibt und in
welcher Reihenfolge sie kamen. Wer `site-002` ist, weiss, dass er der zweite war. Das ist
der Preis für „hochzählbar" und hier vertretbar — es ist keine Information, aus der jemand
Zugriff gewinnt.

**Der Name ist technisch und ändert sich nie.** Will ein Kunde später einen eigenen
sprechenden Namen, kommt der als zweiter Name **daneben** (CNAME), nicht statt seiner. Ein
Bezeichner, der umbenannt werden kann, ist kein Bezeichner — und ein Umzug beträfe DNS,
Zertifikat, Broker-ACL und jeden konfigurierten Node auf einmal.

## Der Sicherheitsstand — was heute gilt und was gelten muss

**Kein Kunde geht auf diesen Server, bevor WP-183 abgeschlossen ist.** Die heutigen
Standardwerte sind für ein Heimnetz gebaut und dort jeweils gut begründet:

| | Stand | wo |
|---|---|---|
| Rollenprüfung | **erledigt** — die drei P0-Befunde sind seit 2026-09-01 behoben, mit je einem Regressionstest | WP-078b |
| Öffentlich + offen | **erledigt** — `MOTHERPLANT_PUBLIC_INSTANCE=true` verlangt Anmeldung und Node-Token, sonst startet die Anlage nicht | WP-183a |
| MQTT | erreichbar über einen Port, TLS mit Let's Encrypt; **Zugangsdaten je Node fehlen** | WP-213 |
| TLS Oberfläche | eigene CA, kein ACME — ADR-0017 hat seinen Nachtrag | WP-184 |
| Rate Limit am Ingest | **erledigt** — 600 Werte je Minute und Node, einstellbar, 429 darüber | WP-183b |
| Geheimnisse | Klartext in der `.env`, jetzt `600` — kein Geheimnisspeicher | WP-183b |
| Firewall | **Anleitung steht unten**; einzurichten beim Aufsetzen der Maschine | WP-185 |

**Die wichtigste Zeile ist die zweite.** Alle Schutzmechanismen sind vorhanden und stehen
in der Vorgabe auf `false` — jeder einzelne gut begründet (ADR-0008: ein sicherer
Standard, der einen frischen Clone unbrauchbar macht, wird abgeschaltet und nie wieder
angeschaut). Das eigentliche Risiko war darum nie ein fehlender Schutz, sondern eine
Anlage im Internet, in der die vorhandenen aus sind — und keiner der Schalter weiss, dass
sie inzwischen öffentlich steht. Seit WP-183a weiss es einer.

**`BIND_ADDRESS` steht auf `127.0.0.1`** und bleibt dort: der Zugang läuft über den
Reverse Proxy. Nur er hört auf 80 und 443.

## Betrieb

Alles über `scripts/instance.sh` (siehe oben). Was dabei zu wissen ist:

- **Aktualisieren baut einmal und fährt alle.** Ein Bau je Instanz wäre nicht nur langsam,
  sondern gefährlich: zwei Instanzen liefen auf verschiedenen Ständen, und im Log stünde
  nichts davon. Migrationen laufen beim Start (ADR-0023).
- **Ein Weg zurück** ist die vorige Fassung auschecken und denselben Befehl noch einmal.
  **Die Datenbank kommt dabei nicht mit** — eine Migration, die Spalten entfernt, ist nicht
  rücknehmbar. Vor einem Update mit Migration gehört ein Backup davor, und das ist keine
  Floskel.
- **Backup:** jede Instanz sichert sich selbst (WP-037b, in ihr eigenes Volume).
  `instance.sh sichern` macht zusätzlich das **Zurückspielen** — ein Backup, das nie
  zurückgespielt wurde, ist eine Vermutung. Nachgemessen: „1 Zeilen in 28 Tabellen
  stimmen".
- **Überwachung:** `instance.sh pruefen` in einen Cronjob. Er prüft **von aussen über den
  Proxy**, nicht über `docker ps` — ein Container kann laufen und trotzdem unerreichbar
  sein, und genau das war der Zustand nach einem `--force-recreate` des Proxys: vier von
  vier Diensten `Up`, und die Instanz antwortete mit nichts.
  **Die Zustellung an einen Kanal fehlt bewusst.** Die Kanäle liegen in der Anlage
  (WP-111/112), und eine Überwachung, die den überwachten Dienst zum Melden braucht,
  meldet gerade dann nicht, wenn es zählt.
- **Wiederanlauf:** alle Dienste stehen auf `restart: unless-stopped`; ein Neustart der
  Maschine bringt alles hoch, und der Proxy behält seine Netzverbindungen.
- **Löschung:** `instance.sh loeschen` verlangt den Instanznamen als Bestätigung und
  entfernt Container, Volumes, Zertifikat, Site-Datei und Verzeichnis. **Nicht** entfernt
  werden der DNS-Eintrag und die Backups am entfernten Ziel — die liegen ausserhalb der
  Maschine und sind genau dafür da, eine Löschung zu überleben.

## Wie ein Node sendet

**Die Kante der Maschine entscheidet die Vorgabe** (WP-211, WP-219). Der Schalter steht in
der `.env` **jeder Instanz**:

```
MOTHERPLANT_NODE_TRANSPORT=MQTT     # Vorgabe bei eigenem Kantenproxy (instanzen/EDGE = container)
MOTHERPLANT_NODE_TRANSPORT=API      # Vorgabe an der Host-Kante, und fuer Netze ohne 8883
MOTHERPLANT_NODE_MQTT_HOST=site-001.motherplant.io
MOTHERPLANT_NODE_MQTT_PORT=8883
```

**Warum die Kante das entscheidet.** Den einen Port 8883 fuer alle Instanzen gibt es nur im
eigenen Kantenproxy (`stream` + `ssl_preread`, WP-211). Bildet das nginx der Maschine die
Kante, horcht dort nichts — und `MQTT` haette jedem neuen Node eine Adresse aufs Board
geschrieben, hinter der niemand ist. Ein solcher Node laeuft und schweigt.

**`instance.sh pruefen` prueft es mit:** bei `MQTT` mit einer echten Verbindung auf
`<hostname>:8883`. Eine Instanz, deren Weboberflaeche antwortet, ist damit noch nicht eine,
deren Nodes ankommen.

**Er entscheidet nicht, was die Anlage annimmt** — beide Wege bleiben immer offen, und
beide haben dieselbe Mengenbegrenzung (`MOTHERPLANT_INGEST_MAX_PER_MINUTE`; der Bildpfad der
Edge-Kameras hat seine eigene, `MOTHERPLANT_INGEST_MAX_IMAGES_PER_MINUTE`). Er entscheidet,
**was der Einrichtungsweg auf das Board schreibt.**

**Er ändert nichts an schon eingerichteten Nodes.** Was auf einem Board steht, steht dort;
wer umstellen will, richtet den Node neu ein.

### Ein Port für alle Instanzen

```
                        Internet :8883
                              │
                   ┌──────────┴──────────┐
                   │  nginx stream       │  ssl_preread — liest den Namen
                   │  (entschluesselt    │  aus dem TLS-Handshake und
                   │   NICHT)            │  verteilt den TCP-Strom
                   └──┬───────────────┬──┘
          site-001-mqtt:8883   site-002-mqtt:8883
```

Vorher war es ein veröffentlichter Port je Kunde (8883, 8884, …) — eine Zeile, die mit der
Kundenzahl wächst und in jede Firewall muss. Und hinter ihr horchte nichts, weil der
TLS-Listener ohne Zertifikate ausbleibt.

**Der Broker hält sein Zertifikat selbst**, weil `ssl_preread` nicht entschlüsselt. Er
bekommt das Let's-Encrypt-Zertifikat der Instanz schreibgeschützt eingehängt
(`MQTT_TLS_DIR`).

**Der Node vertraut den öffentlichen Wurzeln aus seinem Abbild** (`src/trust_roots.h`) —
dieselben, die der HTTPS-Weg benutzt. Ein PEM über `SET mqtt.ca` zu schicken geht nicht:
die Zeilengrenze des Einrichtungsprotokolls sind 192 Byte (`MAX_LINE_BYTES`, WP-221), ein
Wurzelzertifikat ist rund zehnmal so lang.

### Zertifikatserneuerung: der Broker wird neu gestartet

**Mosquitto liest Zertifikate nicht neu.** Nach einer Erneuerung durch certbot würde der
Broker mit seiner alten Kopie weiterarbeiten — und nach 90 Tagen in ein abgelaufenes
Zertifikat laufen, an einem Tag, an dem niemand etwas geändert hat. Alle Nodes verstummen
dann gleichzeitig.

**An der Host-Kante erledigt das ein Deploy-Hook von certbot** (WP-212):
`/etc/letsencrypt/renewal-hooks/deploy/motherplant-broker.sh` wird von
`instance.sh anlegen` **und** `instance.sh aktualisieren` geschrieben, sucht die Instanz
über `RENEWED_LINEAGE` und startet **nur deren** Broker neu. Er protokolliert nach `syslog`
(`journalctl -t motherplant-broker`).

**Kein Cronjob mehr.** Der Behelf war ein monatlicher Neustart aller Broker; das kostet
Node-Verbindungen für einen Vorgang, der viermal im Jahr nötig ist. Von Hand geht es
weiterhin:

```bash
cd /opt/motherplant && sudo bash scripts/instance.sh zertifikate site-001
```

**Und `instance.sh pruefen` merkt es, wenn es doch schiefgeht:** es vergleicht die
Seriennummer des Zertifikats, das der Broker auf 8883 liefert, mit der Datei unter
`/etc/letsencrypt/live/<name>/`. Weichen sie ab, läuft der Broker auf einer alten Kopie —
das ist ein Fehler, kein Hinweis.

**An der Container-Kante bleibt die Lücke offen:** dort läuft certbot im Container und
erreicht `docker compose` nicht, ohne den Docker-Socket zu bekommen — und der ist der
Zugang zur ganzen Maschine. Dort gilt weiter der Befehl von Hand oder ein Cronjob.

### Zugangsdaten je Node

**Jeder Node hat sein eigenes Broker-Konto** (WP-213, ADR-0028): Benutzername ist seine
Kennung, Passwort ist sein Node-Token — dasselbe Geheimnis, das er über HTTPS im Kopf
`X-Node-Token` schickt. Kein zweites Geheimnis, kein zweiter Lebenszyklus.

Die ACL erlaubt ihm **seinen eigenen Zweig und sonst nichts**:

```text
pattern write grow/+/node/%u
pattern write grow/+/node/%u/#
pattern read  grow/+/node/%u/#
pattern read  grow/+/hub/#
```

Das Backend schreibt `passwd` und `acl` aus der Datenbank in ein Volume, das der Broker
schreibgeschützt einhängt (`MOTHERPLANT_MQTT_AUTH_DIR`); der Broker beobachtet die Dateien
und liest sie mit `SIGHUP` neu. **Die Datenbank ist die Wahrheit**, die Dateien entstehen
beim Start des Backends und bei jedem Token neu.

**Ein Konto entsteht nur beim Erzeugen eines Tokens.** Danach existiert der Klartext nicht
mehr (ADR-0008) — ein Node aus der Zeit davor läuft über das gemeinsame Konto weiter, bis
sein Token erneuert wird:

```bash
# Einmal je Node, danach den Assistenten erneut durchlaufen
curl -X POST https://site-001.motherplant.io/api/v1/nodes/<node>/token
```

**Was noch offen ist: das gemeinsame Konto bleibt erreichbar.** Die Brücke im Backend
braucht es (sie ist kein Node), und ein Node, der noch damit läuft, würde sonst sofort
verstummen. `GET /api/v1/health` zählt darum, wie viele Nodes ein eigenes Konto haben —
solange dort nicht „alle" steht, ist der Schutz nicht vollständig.

## Firewall

**Vier Ports, sonst nichts.** Die Regeln gehören in die **Hetzner Cloud Firewall**, nicht
auf die Maschine:

| Port | Wofür |
|------|-------|
| 22 | SSH — besser auf die eigene Adresse eingeschränkt |
| 80 | ACME (HTTP-01) und die Weiterleitung auf 443 |
| 443 | die Oberfläche |
| 8883 | MQTT über TLS — an der Container-Kante **ein Port für alle Instanzen**, verteilt nach SNI (WP-211); an der Host-Kante der Port des Brokers, also **einer je Instanz** (WP-222) |

**`ufw` ist hier kein Ersatz, sondern eine Falle.** Das steht schon in `.env.example` und
gehört hierher wiederholt: **Docker schreibt seine Weiterleitungen direkt in `nftables`
(DNAT), und die greifen vor den Regeln von `ufw`.** Ein veröffentlichter Port ist damit
offen, während `ufw status` „deny" meldet — und das ist genau der Fall, den ADR-0008 den
gefährlichsten nennt: nicht eine offene Anlage, sondern eine, die man für geschlossen hält.
Eine Firewall **vor** der Maschine hat dieses Problem nicht.

**Eine Mengenbegrenzung steht davor, nicht dahinter** (WP-191). Die Site-Vorlagen bringen
zwei `limit_req`-Zonen je Instanz mit: eine für alles (20 r/s, Puffer 60 — ein Seitenaufbau
macht fünfzehn Aufrufe gleichzeitig) und eine strenge für den **Firmware-Download**
(6/min, Puffer 2), der seit WP-224 ohne Anmeldung erreichbar ist und rund 1 MB je Aufruf
kostet. Abgewiesen wird mit **429**, nicht mit der nginx-Vorgabe 503: ein 503 sagt einem
Node „die Anlage ist kaputt".

`instance.sh aktualisieren` schreibt die Site an der Host-Kante aus der Vorlage neu — sonst
erreicht eine Änderung daran eine laufende Instanz nie.

**1883 und 5432 und 8000 und 3000 gehören nicht auf die Liste.** Sie hängen ohnehin an
`BIND_ADDRESS=127.0.0.1` — die Firewall ist die zweite Linie, nicht die erste.

**Zu prüfen ist von aussen, nicht in der Konfiguration.** Ein Portscan von einem fremden
Netz, und zwar nach dem Aufsetzen jeder neuen Instanz. Wer die Regeln liest, prüft, was er
gemeint hat.

**Was von der Maschine selbst prüfbar ist — und wie** (WP-191). Nicht `ufw status`, sondern
die zwei Fragen, die zählen:

```bash
# 1. Wer horcht auf einer anderen Adresse als 127.0.0.1?
ss -tlnp | awk 'NR>1 {print $4}' | grep -vE '^127\.|^\[::1\]' | sort -u

# 2. Was hat Docker per DNAT veroeffentlicht — unabhaengig von jeder Firewall?
sudo nft list ruleset | grep -E 'dnat to' | grep -v 'daddr 127.0.0.1'
```

Die zweite ist die wichtigere: eine Zeile **ohne** `ip daddr 127.0.0.1` davor ist ein Port,
den Docker auf **allen** Adressen weiterleitet. Genau diese Unterscheidung sieht man in
`docker ps` nicht.

**Auf `<VPS-IP>` am 2026-09-07 gemessen** — und die Liste ist dort länger als die
Tabelle oben, weil auf der Maschine fremde Dienste laufen:

| Port | Wofür | Woher |
|---|---|---|
| 22 | SSH | System |
| **25** | Postfix | System — **wer ihn zumacht, nimmt der Maschine die Mail** |
| 80, 443 | nginx (Website, fremde Anwendungen, Instanzen) | System |
| 8883 | Broker von `site-001` | Docker, auf allen Adressen (WP-222) |

`3101` (Frontend) und `5432` (eine fremde Datenbank) stehen im DNAT **mit**
`ip daddr 127.0.0.1` — also nur lokal. Das ist der Zustand, den man will.

**Eine Firewall nach Vorlage richtet hier Schaden an.** Die Tabelle am Anfang dieses
Abschnitts beschreibt eine Maschine, auf der **nur** motherplant läuft. Diese hier ist es
nicht.

## Geheimnisse

In der `.env` einer Instanz stehen Datenbankpasswort, Broker-Passwort, der Einmalschlüssel
des ersten Zugangs und jeder API-Schlüssel. **Sie muss `600` sein.** `scripts/install.sh`
legt sie seit WP-183b so an und meldet es, wenn eine vorhandene Datei anders steht — es
ändert sie nicht, weil ein zweiter Lauf eine vorhandene `.env` nicht anfasst.

**Ein Geheimnisspeicher ist das nicht**, und das ist bewusst so: bei einer Instanz je
Kunde liegen die Geheimnisse ohnehin getrennt, und ein Speicher, der auf derselben
Maschine läuft, verschiebt das Problem, statt es zu lösen. Wenn es einen gibt, wird das
eine eigene Entscheidung — und dann für alle Instanzen zugleich.

## Rechtliches

Ab dem ersten Kunden liegen fremde Daten auf dieser Maschine: Auftragsverarbeitung,
Aufbewahrungsfristen, Auskunft, Löschung. **Offen und vom Benutzer zu entscheiden.**

**Der KI-Anbieter ist es nicht.** Bleibt eine Einstellung **je Kunde in dessen eigener
Instanz** (entschieden 2026-09-06) — dieselbe Haltung wie ADR-0005, das seit WP-501 aber
keinen laufenden Provider-Mechanismus mehr beschreibt (der Grow Coach und mit ihm die
gesamte KI-Anbieterschicht sind entfernt). Das bleibt ein direkter Gewinn aus „eine Instanz
je Kunde": es gibt keine zentrale Entscheidung darüber, wessen Daten wohin gehen, weil es
keine gemeinsame Konfiguration gibt. Eine künftige KI-Fläche träfe dieselbe Entscheidung je
Kunde neu.

## Entschieden am 2026-09-06

1. **Eigene Maschine für die Kundeninstanzen.** Nicht diese hier. Gekauft wird erst nach
   der Verbrauchsmessung aus WP-185.
2. **`site-001.motherplant.io`**, hochgezählt. Begründung oben.
3. **Keine vorgeflashten Nodes.** ADR-0024 bleibt damit gültig — und hinterlässt eine
   offene Frage, siehe unten.
4. **Der KI-Anbieter bleibt je Kunde offen**, in dessen eigener Instanz.

## Weiterhin offen

- **Wildcard oder je Instanz ein Zertifikat.** `*.motherplant.io` per DNS-01 braucht
  API-Zugriff auf die Zone; je Instanz ein Zertifikat geht mit HTTP-01 ohne. Gehört zu
  WP-184.
- **Wie ein Kunde in Form B seinen ersten Node einrichtet.** Er hat keinen Hub, und
  vorgeflashte Nodes soll es nicht geben — damit fehlt beides, was ADR-0024 vorsieht.
  Gehört zu WP-186 und ist dort ausgeführt.
- **Text an Cloud-KI-Anbieter.** Für Bilder gibt es eine Sperre, für Text nicht.
