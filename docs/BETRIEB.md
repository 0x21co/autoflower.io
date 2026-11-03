# AutoFlower installieren, aktualisieren und wiederherstellen

**Technischer Stand: geprüft am 6. September 2026 gegen Commit `f1ccc1218f243252b57b50b05fc8ec4899d72bb7`.**

Diese Anleitung beschreibt den geprüften Repository-Stand. Sie ist keine Zusicherung, dass jede Hardware oder jeder Server damit bereits getestet wurde. Insbesondere die Cloud-Einrichtung hat noch technische Lücken; diese stehen bei den betroffenen Schritten.

## Inhalt

1. [Betriebsform und Voraussetzungen](#1-betriebsform-und-voraussetzungen)
2. [Standardweg: eine lokale Anlage installieren](#2-standardweg-eine-lokale-anlage-installieren)
3. [Befehle immer für die richtige Anlage ausführen](#3-befehle-immer-für-die-richtige-anlage-ausführen)
4. [Zugang und Konfiguration](#4-zugang-und-konfiguration)
5. [Cloud-Instanzen einrichten](#5-cloud-instanzen-einrichten)
6. [Betrieb und Funktionsprüfung](#6-betrieb-und-funktionsprüfung)
7. [Backups](#7-backups)
8. [Updates](#8-updates)
9. [Rollback aus einer kalten Sicherung](#9-rollback-aus-einer-kalten-sicherung)
10. [Anwendungsbackup wiederherstellen](#10-anwendungsbackup-wiederherstellen) (Notfall-Umzug: 10.3, Oberfläche: 10.4)
11. [Troubleshooting](#11-troubleshooting)
12. [Grenzen und Quellen](#12-grenzen-und-quellen)
13. [Kamera-Node auf einem Raspberry Pi](#13-kamera-node-auf-einem-raspberry-pi)
14. [KI-Agenten anbinden (MCP)](#14-ki-agenten-anbinden-mcp)

## 1. Betriebsform und Voraussetzungen

Ein **Hub** ist der Rechner mit Datenbank, Anwendung und MQTT-Broker. Ein **Node** ist beispielsweise ein ESP32, der Messwerte liefert. Eine **Instanz** ist eine eigenständige Anlage mit eigenen Daten und Zugangsdaten.

| Bedarf | Weg |
|---|---|
| Eine eigene Anlage im privaten Netz | **Standardweg in Abschnitt 2** |
| Mehrere getrennte Kundenanlagen auf einem zentralen Server | Abschnitt 5; Administration von DNS, TLS und Reverse Proxy erforderlich |
| Nur mit simulierten Daten ausprobieren | Entwicklungsweg in `README.md`; keine Anleitung für eine abgesicherte reale Anlage |

Eine lokale Anlage verwendet `.env` im Repository-Hauptverzeichnis. Cloud-Instanzen verwenden jeweils `instanzen/NAME/.env`. Auf einem Cloud-Server **keinen lokalen Stack daneben starten**: Ein Compose-Aufruf ohne Instanznamen kann ein anderes Projekt anlegen oder ansprechen.

### Vorab entscheiden: Braucht der Hub direkten USB-Zugriff?

**USB-Kameras funktionieren seit WP-092 im Produktionsimage ohne root-Server.**
Der private Geräteordner `/run/motherplant-camera` gehört UID 10001 (0700).
Der Treiber erzeugt dort mit der vorhandenen CAP_MKNOD die aktuell in sysfs gefundenen
Videoknoten. Die stabile USB-Kennung übersteht Neustart und Umstecken (ADR-0033).

Direkt angeschlossene **ESP32-Boards** verwenden einen anderen Gerätepfad: dessen
Schreibrechte sind damit nicht repariert. Ein Board am Browser-Rechner ist ebenfalls
ein eigener Zugriffsweg. Für Kameras ist kein Wechsel auf den Entwicklungsbau nötig.


### Benötigt

- Für den beschriebenen Installer: ein eigener Debian- oder Ubuntu-Rechner mit `apt`, Bash ab Version 4 (die Skripte verwenden `mapfile`), systemd und Administratorzugang über `sudo`.
- Internetzugang während Installation und Builds: Betriebssystempakete, GitHub, Container-Images und Paketabhängigkeiten werden heruntergeladen. Kernfunktionen der lokalen Anlage benötigen anschließend keine Cloud; ein späterer Neubau kann wieder Internet benötigen.
- Docker Engine und Docker Compose **ab 2.24.4** für die verwendeten `!override`-Overlays. Der Installer installiert Docker, wenn kein Docker samt Compose gefunden wird. Eine vorhandene, zu alte Compose-Version aktualisiert er nicht automatisch. [Docker-Dokumentation](https://docs.docker.com/reference/compose-file/merge/)
- Ausreichend Speicher für Container-Builds, Datenbank, Bilder **und zusätzliche Sicherungskopien**. Das Repository nennt keine verlässlich getestete Mindestgröße für alle Einsatzfälle. Die Cloud-Leerlaufmessung ist keine Kapazitätsgarantie.
- Einen getrennten Aufbewahrungsort für Backups. Eine zweite Datei auf derselben Platte schützt nicht vor einem Plattenausfall.

Die Compose-Datei nennt amd64 und arm64 als Zielplattformen. Die Verfügbarkeit sämtlicher Image-Tags und Hardwarefunktionen muss auf dem Zielgerät geprüft werden; ein fehlerfreier Build auf einer anderen Architektur genügt dafür nicht.

**Vor einer Neuinstallation:** Auf dem Ziel dürfen keine vorhandene motherplant-Installation und keine fremden Dienste liegen, deren Ports oder Docker-Konfiguration unklar sind. Einen bereits genutzten Server zuerst inventarisieren. `install.sh` ist kein Reparaturbefehl.

## 2. Standardweg: eine lokale Anlage installieren

### 2.1 Auf dem Zielrechner vorbereiten

Die folgenden Befehle gehören auf den **Hub**, nicht auf den Laptop, von dem aus später der Browser geöffnet wird.

```bash
sudo -s
bash
```

Ab hier wird in dieser **Administrator-Bash** gearbeitet. `exit` beendet zunächst diese Bash, ein weiteres `exit` die vorherige Administrator-Shell. Die Rechte gelten nur für diese Sitzung; kein Eintrag in die Docker-Gruppe ist erforderlich.

Vorhandenen Zustand ansehen:

```bash
cat /etc/os-release
uname -m
free -h
df -h / /var/lib
ss -ltnp
```

Standardmäßig werden lokal die Ports 3000, 8000, 5432, 1883, 9001 und 8883 benötigt. Bei belegten Ports nicht blind Prozesse beenden. Auf einem bereits verwendeten Rechner die Installation hier unterbrechen und Portbelegung klären.

Repository holen; der Block bricht ab, wenn `/opt/motherplant` schon existiert:

```bash
(
  set -eu
  test ! -e /opt/motherplant || {
    echo '/opt/motherplant existiert bereits. Keine Neuinstallation ausführen.' >&2
    exit 1
  }
  apt-get update
  apt-get install -y git ca-certificates curl openssl
  git clone https://github.com/0x21co/autoflower.io.git /opt/motherplant
)
```

**Erwartet:** Der Klon wurde angelegt; kein Fehler im Block. Bei einem Fehler nicht mit dem nächsten Abschnitt fortfahren.

```bash
cd /opt/motherplant
```

Diese Anleitung ist gegen den oben genannten Commit geprüft. `git rev-parse HEAD` zeigt den ausgecheckten Stand. Der Installer holt bei vorhandenem `/opt/motherplant` zusätzlich den aktuellen Stand mit `git pull --ff-only`. Ist `main` inzwischen weiter, zuerst die Änderungen an Installations- und Compose-Dateien gegen den geprüften Stand ansehen; ein zukünftiger Stand ist hier nicht als getestet zugesagt.

### 2.2 Installer ausführen

```bash
bash scripts/install.sh
```

Der Installer installiert bei Bedarf Docker, erzeugt `.env` mit zufälligen Passwörtern, legt eine lokale Zertifizierungsstelle in `certs/` an, baut und startet den Stack und spielt Stammdaten sowie den ersten Benutzer ein. Die voreingestellte Anlagenzeitzone ist `Europe/Berlin`.

**Erwartet:** Am Ende erscheinen „Installation fertig“, die lokalen Adressen und der erste Zugang, standardmäßig Benutzer `admin`. Das Anfangspasswort in einem Passwortmanager ablegen; die Ausgabe nicht öffentlich teilen. Scheitert ein Schritt, hier anhalten und Abschnitt 11 verwenden.

**Seit WP-197:** Der Installer setzt bei einer Neuinstallation `BACKEND_TARGET=prod` und lädt dafür das Produktions-Overlay. Der lokale Updater wertet denselben Eintrag aus. Die Konfigurationsauswahl ist implementiert; laut Arbeitsplan steht der Nachweis einer echten lokalen Neuinstallation noch aus. Deshalb Abschnitt 2.3 zur Kontrolle durchführen, bevor Netzwerkzugang oder reale Steuerung freigegeben werden.

**Seit WP-277:** Der Installer richtet am Ende zusätzlich die systemd-Unit `motherplant-compose.service` ein (`scripts/lib/systemd_unit.sh`) und aktiviert sie. Sie startet nach einem Neustart des Hosts (Reboot oder Docker-Daemon-Neustart) den kompletten Stack mit `docker compose ... up -d --wait`, statt sich auf `restart: unless-stopped` der einzelnen Container zu verlassen — das prüft keine Startreihenfolge/Health-Abhängigkeiten und kann Backend/Proxy dauerhaft auf „Exited" stehen lassen, wenn Postgres oder ein anderer Dienst beim ersten Versuch noch nicht bereit ist. Die Unit wählt automatisch dieselben Compose-Dateien wie der Installer (`docker-compose.prod.yml` nur bei `BACKEND_TARGET=prod`) und `--profile tls`, sobald `PUBLIC_HOSTNAME` gesetzt ist — `scripts/tls.sh` schreibt sie beim nachträglichen Einrichten von TLS erneut, damit der Proxy nach einem späteren Neustart mitkommt. Prüfen: `systemctl status motherplant-compose.service`. Nur für den lokalen Hub (`ROLLE=hub`) — eine Cloud-Maschine (`--cloud`) bekommt seit WP-279 die eigene Unit `motherplant-edge-heal.service` (Abschnitt 5.1).

### 2.3 Produktionsmodus prüfen

Zuerst Abschnitt 3.1 in derselben Shell ausführen. Der Zertifikatsgenerator setzt den privaten Server-Schlüssel im geprüften Stand auf `644`. Die Broker-Startroutine kopiert ihn inzwischen selbst mit passenden Rechten; auf dem Host kann er deshalb geschützt werden:

```bash
chmod 600 certs/server.key
```

Danach:

```bash
docker compose version
dc config --quiet
dc ps
```

Jeden Befehl einzeln ausführen und nur nach Erfolg fortfahren. `config --quiet` darf keinen Fehler ausgeben. Build, Start und Stammdateninitialisierung hat der Installer bereits ausgeführt; sie werden hier nicht ohne Anlass wiederholt. Die fachliche Prüfung folgt in Abschnitt 6.

**Erwartet:** Datenbank, Broker, Backend und Frontend laufen. Backend und Frontend verwenden `motherplant-backend-prod` und `motherplant-frontend-prod`. Das Frontend startet mit `node server.js`, und weder Frontend noch Backend mounten Anwendungsquellcode unter `/app`.

```bash
docker inspect "$(dc ps -q frontend)" --format '{{json .Config.Cmd}}'
docker inspect "$(dc ps -q backend)" "$(dc ps -q frontend)" \
  --format '{{.Name}} {{range .Mounts}}{{.Destination}} {{end}}'
```

Für direkte Compose-Befehle weiterhin Abschnitt 3 verwenden. Installer und Updater erkennen den Produktionsmodus derzeit an einer Zeile `BACKEND_TARGET=prod` ohne Anführungszeichen oder angehängten Kommentar. Den Eintrag genau so schreiben. `scripts/tls.sh` und das lokale `scripts/backup.sh` verwenden weiterhin nur die Grundkonfiguration. Den Installer nicht als Update- oder Reparaturwerkzeug erneut starten.

### 2.4 Anmelden

Auf dem **eigenen Laptop**, in einem separaten Terminal:

```bash
read -r -p 'SSH-Ziel (Benutzer@Hub-IP): ' SSH_ZIEL
ssh -N -L 3000:127.0.0.1:3000 "$SSH_ZIEL"
```

Das Terminal bleibt offen; der Tunnel zeigt normalerweise keine weitere Ausgabe. Im Browser des Laptops `http://localhost:3000` öffnen. Falls Port 3000 dort belegt ist, im Tunnel links `13000` verwenden und `http://localhost:13000` öffnen.

Mit dem ausgegebenen Anfangspasswort anmelden und das verlangte neue Passwort setzen. Anschließend in der Administrator-Bash auf dem Hub:

```bash
sed -i 's/^MOTHERPLANT_INITIAL_OWNER_PASSWORD=.*/MOTHERPLANT_INITIAL_OWNER_PASSWORD=/' .env
chmod 600 .env
dc up -d backend
```

Der vorhandene Benutzer bleibt in der Datenbank. Die Variable dient nur zur Erstanlage und ist kein Passwort-Reset. Ein Beispiel-Grow kann durch die Stammdaten angelegt worden sein; vor echten Messungen die Einrichtung durchsehen.

## 3. Befehle immer für die richtige Anlage ausführen

Die Funktion `dc` ist eine Abkürzung für einen vollständigen Docker-Compose-Aufruf. Sie existiert nur in der aktuellen Bash. **Nach einer neuen Anmeldung erneut definieren. Genau einen der folgenden Wege wählen.** Alle späteren `dc`-Befehle betreffen diese Auswahl.

### 3.1 Einzelne lokale Anlage

In der Administrator-Bash:

```bash
cd /opt/motherplant
ART=lokal
PROJEKT=motherplant
ENV_DATEI=/opt/motherplant/.env
COMPOSE=(docker compose -p "$PROJEKT" --env-file "$ENV_DATEI"
  -f /opt/motherplant/docker/docker-compose.yml
  -f /opt/motherplant/docker/docker-compose.prod.yml)
dc() { "${COMPOSE[@]}" "$@"; }
```

Falls der lokale TLS-Proxy bereits eingerichtet ist, das Profil zusätzlich aktivieren:

```bash
COMPOSE+=(--profile tls)
```

### 3.2 Eine vorhandene Cloud-Instanz

```bash
cd /opt/motherplant
ART=cloud
read -r -p 'Vorhandener Instanzname: ' PROJEKT
ENV_DATEI="/opt/motherplant/instanzen/$PROJEKT/.env"
EDGE=$(cat /opt/motherplant/instanzen/EDGE)
test -f "$ENV_DATEI"
printf 'Instanz: %s; Kantenmodus: %s\n' "$PROJEKT" "$EDGE"
```

Nur fortfahren, wenn die Datei existiert und `EDGE` genau `host` oder `container` ist. Eine fehlende `EDGE`-Datei nicht durch Raten ersetzen; zuerst den tatsächlich laufenden Proxy feststellen.

```bash
COMPOSE=(docker compose -p "$PROJEKT" --env-file "$ENV_DATEI"
  -f /opt/motherplant/docker/docker-compose.yml
  -f /opt/motherplant/docker/docker-compose.prod.yml
  -f /opt/motherplant/docker/docker-compose.instance.yml
  -f "/opt/motherplant/docker/docker-compose.edge-$EDGE.yml")
dc() { "${COMPOSE[@]}" "$@"; }
```

### 3.3 Auswahl kontrollieren

```bash
printf 'Zielprojekt: %s\nKonfiguration: %s\n' "$PROJEKT" "$ENV_DATEI"
dc config --quiet
dc ps -a
```

Bei unerwartetem Projekt oder Fehler stoppen. Ein bloßes `docker compose -p NAME logs` genügt im Repository-Hauptverzeichnis nicht: Der Pfad zur Compose-Datei fehlt. `dc` führt Projektname, Konfiguration und alle Overlays zusammen.

## 4. Zugang und Konfiguration

### 4.1 Wichtige Einstellungen

Konfiguration mit `sudoedit /opt/motherplant/.env` aus der normalen Benutzershell bearbeiten; für eine Cloud-Instanz deren tatsächlichen Pfad einsetzen. Geheimnisse nicht in Chats oder Tickets kopieren. **Vorhandene `.env` niemals mit `.env.example` überschreiben.**

| Einstellung | Bedeutung |
|---|---|
| `MOTHERPLANT_MODE=LOCAL` | Reale Anlage; `SIMULATION` erzeugt simulierte Daten |
| `MOTHERPLANT_TIMEZONE=Europe/Berlin` | Beispiel für Deutschland; an den Anlagenstandort anpassen |
| `MOTHERPLANT_REQUIRE_AUTH=true` | Anmeldung für Benutzer erforderlich |
| `MOTHERPLANT_REQUIRE_NODE_TOKEN=true` | Node-Token erforderlich; ersetzt nicht das Brokerpasswort |
| `POSTGRES_PASSWORD` | Eine Änderung in `.env` ändert nicht das Passwort einer bestehenden Datenbank |
| `MQTT_PASSWORD` | Nicht leer lassen; sonst erlaubt der Broker anonyme Verbindungen |
| `BIND_ADDRESS=127.0.0.1` | Lokale Portfreigaben nur auf dem Hub; gilt auch für PostgreSQL und Klartext-MQTT |
| `MQTT_TLS_BIND=127.0.0.1` | Separate Bindung des lokalen MQTT-TLS-Ports |
| `MOTHERPLANT_SESSION_COOKIE_SECURE=false` | Für HTTP am SSH-Tunnel; bei HTTPS auf `true` |
| `MOTHERPLANT_PUBLIC_INSTANCE=true` | Für öffentliche Instanzen; verlangt Anmeldung, Node-Token, Secure-Cookie und einen anderen Modus als Simulation |
| `PUBLIC_HOSTNAME` | Tatsächlicher DNS-Name des HTTPS-Zugangs |

`.env` wird für die Compose-Ersetzung gelesen, aber **nicht vollständig** als Container-Umgebung übernommen. Nur ausdrücklich in Compose aufgeführte Werte kommen an. Beispielsweise sind Backup-Intervall und Aufbewahrung im geprüften Compose-Stand nicht durchgereicht. Die Backend-Vorgaben lauten: Backup an, alle 24 Stunden, sieben Sicherungen, mindestens 2 GiB freier Platz. Eine zusätzliche Zeile in `.env` genügt hier nicht; eine Änderung benötigt eine geprüfte Compose-Erweiterung.

Nach unterstützten Änderungen:

```bash
dc config --quiet
dc up -d
```

`restart` allein übernimmt keine geänderte Container-Umgebung. Ein vollständiges `dc config` kann Passwörter ausgeben; für reine Prüfung `--quiet` benutzen.

### 4.2 Zugang im privaten Netz

Der SSH-Tunnel ist der Standard für die erste Anmeldung. Er macht den Hub noch nicht für Nodes im LAN erreichbar.

**Seit WP-259 erledigt `scripts/install.sh` das bei einer frischen, lokalen Installation
selbst** — bei einem interaktiven Lauf mit einer einzigen Rückfrage (Vorgabe: ja), bei
`curl | sudo bash` ohne Terminal automatisch. Die Abschlussmeldung des Skripts nennt dann
bereits Host, Port und die vollständigen Node-Einrichtungsbefehle. Der Rest dieses
Abschnitts bleibt für den manuellen Weg gültig: bei „nein" gesagt, bei einer bereits
bestehenden `.env` (ein zweiter `install.sh`-Lauf fragt nicht erneut) oder wenn sich die
LAN-Adresse des Hosts später ändert.

`BIND_ADDRESS=0.0.0.0` öffnet mehrere Dienste auf allen IPv4-Schnittstellen, **einschließlich PostgreSQL, API und Klartext-MQTT**. Es ist kein Schalter „nur Oberfläche im Heimnetz“. Auf öffentlich adressierten Servern nicht verwenden. Für dauerhaften LAN-Zugang die private Bindeadresse und erforderlichen Ports bewusst festlegen oder Reverse Proxy/VPN einrichten. Ein VPN allein macht einen ausschließlich an Loopback gebundenen Dienst nicht erreichbar.

Für MQTT-TLS auf einer lokalen Anlage können HTTP und Datenbank auf Loopback bleiben: `MQTT_TLS_BIND` auf die tatsächliche LAN-IP des Hubs setzen. Nodes benötigen passenden Hostnamen, Port, die CA aus `certs/ca.crt` und Brokerzugangsdaten. Der Name muss im Serverzertifikat enthalten sein.

- `MQTT_TLS_PORT=8883` bestimmt den veröffentlichten Port auf dem Hub.
- `MQTT_TLS=8883` schaltet die **interne Backend-Verbindung** zum Broker auf TLS; es ist keine boolesche Variable.
- Der Broker aktiviert TLS erst mit lesbaren Dateien `ca.crt`, `server.crt` und `server.key`.
- Port 1883 bleibt in der Grundkonfiguration bestehen. TLS einzuschalten entfernt keine Klartextfreigabe.

Keine privaten Schlüssel auf Nodes verteilen. Vor Zertifikatsänderungen `certs/` sichern. `scripts/certs.sh` erhält eine vorhandene CA, erstellt aber das Serverzertifikat neu. Danach den Broker neu erstellen und jeden Node prüfen.

### 4.3 Öffentlicher Zugang

Voraussetzungen: eigener DNS-Name, korrekter A-Record, gegebenenfalls korrekter AAAA-Record, von außen erreichbarer Port 80 für ACME und Port 443 für HTTPS, vorhandener Owner mit geändertem Passwort sowie passende Sicherheitsvariablen. Die Skripte stimmen den Let's-Encrypt-Bedingungen mit `--agree-tos` zu.

`scripts/tls.sh DOMAIN EMAIL` existiert, verwendet aber nur die Grund-Compose-Datei und kann eine lokale Anlage wieder aus dem Entwicklungsquellcode starten. Den öffentlichen Sicherheitsriegel setzt es nicht selbst. **Es ist deshalb kein empfohlener Copy-paste-Weg für die bereits auf Produktion umgestellte Anlage.** Den vorhandenen TLS-Profilbetrieb nur mit einer dazu passenden, geprüften Einrichtung verwenden; für getrennte öffentliche Kundeninstanzen Abschnitt 5 lesen.

Netzwerkregeln beim Anbieter bzw. am Router prüfen. Sich nicht allein auf eine gewöhnliche UFW-Regel verlassen: Docker-Portfreigaben benötigen eine passende Firewall-Konfiguration. Vorhandene SSH-, Mail- und Webdienste erhalten. Keine allgemeine Firewallvorlage auf gemeinsam genutzte Server übertragen.

## 5. Cloud-Instanzen einrichten

**Dieser Weg ist im geprüften Stand noch keine unbeaufsichtigt nutzbare Installation.** Die Skripte enthalten Fehler, die unter anderem Proxy-Kommandos und Firmware-Veröffentlichung betreffen. Wer lediglich seine eigene Anlage installieren möchte, verwendet Abschnitt 2. Hier folgen der vorhandene Ablauf und seine Grenzen.

### 5.1 Wer bedient 80 und 443?

| Kantenmodus | Voraussetzung |
|---|---|
| `container` | Dedizierter Rechner; 80/443 frei; eigener nginx-Container |
| `host` | Bestehender System-nginx bedient 80/443; seine Konfiguration wird erweitert |

In der Administrator-Bash, nach Klonen des Repositorys:

```bash
cd /opt/motherplant
ss -ltnp
mkdir -p instanzen
```

**Genau eine** Variante eintragen; bei bestehenden Instanzen den tatsächlichen Modus erhalten:

```bash
printf 'container\n' > instanzen/EDGE
```

Oder bei vorhandenem System-nginx:

```bash
printf 'host\n' > instanzen/EDGE
```

**`install.sh --cloud` liest diese Datei nicht und startet immer einen Container-Proxy auf 80/443. Auf einem Host mit vorhandenem nginx nicht ausführen.** Nur auf einem frischen dedizierten Server mit freien Ports:

```bash
bash scripts/install.sh --cloud
```

Erwartet: Docker und Kantenproxy laufen; es gibt noch keine Kundeninstanz und keine lokale Anlagen-`.env`.

**Seit WP-279:** `install.sh --cloud` richtet zusätzlich die systemd-Unit `motherplant-edge-heal.service` ein und aktiviert sie. Sie ruft nach einem Neustart des Hosts `scripts/instance.sh heilen` auf — denselben Befehl, der schon vorher für einen manuellen `--force-recreate` des Proxys galt: Kantenproxy hochfahren und **in jedes bestehende Instanznetz erneut hängen** (`docker/proxy/docker-compose.yml` hat absichtlich kein eigenes `networks:`, ein frisch angelegter Container hängt darum in keinem). Ohne diese Unit kam der Proxy zwar per `restart: unless-stopped` zurück, aber isoliert — jede Kundeninstanz wäre bis zu einem manuellen `instance.sh heilen` unerreichbar gewesen. Prüfen: `systemctl status motherplant-edge-heal.service`. Eine bereits eingerichtete Cloud-Maschine bekommt die Unit nachträglich durch einen erneuten Lauf von `sudo bash scripts/install.sh --cloud` (idempotent, siehe Kopf des Skripts).

Im Modus `host` müssen Docker/Compose und System-nginx bereits eingerichtet sein. Zusätzlich werden `certbot`, `openssl`, `curl`, `getent` und `ss` benötigt. Das Skript erwartet `/etc/nginx/sites-available`, `/etc/nginx/sites-enabled` und `/etc/nginx/conf.d`. Vorher nginx-Konfiguration und `/etc/letsencrypt` sichern und `nginx -t` ausführen.

**Host-nginx und ACME:** Die neue Domain muss bereits vor dem Aufruf Dateien aus `/var/www/html/.well-known/acme-challenge/` über HTTP ausliefern. Das Skript fordert das Zertifikat an, bevor es die neue Site schreibt. Eine bestehende Website stellt diesen Pfad nicht automatisch für jeden Hostnamen bereit. Von einem anderen Rechner prüfen. Zertifikatserneuerung samt nginx-Reload muss beim Host-nginx separat eingerichtet und getestet werden.

### 5.2 Instanz anlegen

DNS und Firewall zuerst vorbereiten. Pro Instanz wird ein MQTT-TLS-Port ab 8883 vergeben; belegte Ports werden übersprungen. Das Instanz-Overlay entfernt öffentliche Direktfreigaben von Datenbank und Backend.

```bash
read -r -p 'Neuer Instanzname (z. B. site-001): ' NEUE_INSTANZ
read -r -p 'Vollständiger DNS-Name: ' NEUER_HOST
read -r -p 'E-Mail für das Zertifikat: ' ACME_EMAIL
bash scripts/instance.sh anlegen "$NEUE_INSTANZ" "$NEUER_HOST" "$ACME_EMAIL"
```

Der beabsichtigte Ablauf: DNS prüfen, eigene `.env` erzeugen, Webzertifikat anfordern, Instanz starten, Stammdaten und Owner erzeugen, Firmware-Katalog befüllen, Site eintragen.

**Im aktuellen Stand beachten:**

- Manche internen Proxy-Aufrufe enthalten nur `-p motherplant-edge` und keine `-f`-Datei. Aus dem Repository-Hauptverzeichnis können sie mit „no configuration file provided“ abbrechen. Auch `liste` kann deshalb eine falsche Dienstzahl ausgeben.
- Bei Abbruch bleiben `.env`, Container oder Zertifikate möglicherweise bestehen. `anlegen` ist kein Wiederaufnahmebefehl: Ein zweiter Lauf lehnt ein vorhandenes Instanzverzeichnis ab. **Nicht löschen und neu anfangen**, bevor Datenbestand und fehlgeschlagener Schritt geklärt sind.
- Das HTTPS-Zertifikat von Let's Encrypt ist nicht automatisch das MQTT-Zertifikat. Der Broker mountet das gemeinsame `certs/`. Der Cloud-Installer erzeugt dort keine MQTT-CA und kein Serverzertifikat. Eine Portfreigabe 8883 beweist keinen funktionierenden TLS-Broker.
- `firmware_seed.sh` verwendet fest das Host-Overlay, auch bei Container-Kante. Ein Firmwarefehler wird von `anlegen` nur gemeldet; die Anlage kann trotzdem als angelegt erscheinen.

Der Cloud-Updater wartet inzwischen bei seiner HTTP-Abnahme durch Wiederholungen auf das Hochfahren. Das verbessert die Startprüfung, behebt aber die obigen Einrichtungsprobleme nicht.

Erst nach fehlerfreiem Ablauf, Login mit Passwortwechsel, Messwerteingang und Abschnitt 6 als betriebsbereit übergeben. Bei diesen Skriptfehlern ist eine Korrektur oder gezielte manuelle Fertigstellung erforderlich; diese Anleitung behauptet keinen funktionierenden Ein-Klick-Weg.

### 5.3 Firmware

Für eine bestehende Cloud-Instanz, ausgewählt gemäß Abschnitt 3.2, ist vorgesehen:

```bash
bash scripts/firmware_seed.sh "$PROJEKT"
```

Die Browser-Einrichtung wählt inzwischen die höchste angebotene Firmwareversion mit Factory-Image voraus, schreibt das WLAN-Passwort unter `wifi.password` und startet den Node nach der Einrichtung neu. Abgelehnte Konfigurationswerte werden nicht mehr allein wegen eines erfolgreichen Speicherns als vollständiger Erfolg angezeigt. Zielhardware und ausgewählte Version trotzdem prüfen.

Der lokale Installer füllt den Katalog nicht auf diesem Weg. Standard des Firmware-Skripts ist `esp32dev`, keine automatische Erkennung beliebiger Boards. Vor dem Flashen Zielhardware und Katalog prüfen.

Der gemeinsame Schlüssel `certs/firmware-signing.key` muss geschützt und extern gesichert werden. Alle Instanzen der Maschine verwenden denselben Signierschlüssel. Ein Verlust kann einen neuen Vertrauensanker auf bestehenden Nodes erforderlich machen.

Vorhandene `firmware.bin` und `factory.bin` werden wiederverwendet: Ein Git-Update erzwingt keinen Neubau. PlatformIO ist im tatsächlichen Installationsbefehl nicht versioniert (`pip install platformio`), trotz anderslautendem Kommentar. Firmware-Rollout und Plattformupdate getrennt planen; Veröffentlichung beweist noch keine Aktualisierung der Nodes.

## 6. Betrieb und Funktionsprüfung

Zuerst die richtige `dc`-Auswahl aus Abschnitt 3 herstellen:

```bash
dc ps -a
dc logs --tail 100 backend mqtt frontend
dc exec -T backend python -c \
  'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=10).read().decode())'
```

**Erwartet:** `mode` ist `LOCAL`, `require_auth` und `require_node_token` sind `true`; bei öffentlicher Instanz zusätzlich `public_instance: true`. Datenbankkomponente `ok`; MQTT-, Backup-, Kamera- und weitere Komponenten einzeln ansehen.

**`status: ok` oder HTTP 200 genügt nicht.** Der Gesamtstatus orientiert sich an der Datenbank. MQTT und andere Komponenten können gestört sein. Im Browser anmelden, aktuelle Messwerte und gegebenenfalls ein neues Kamerabild prüfen. Nach Wartung/Restore auch Automatisierungen, Zeitzone und tatsächliche Gerätezustände kontrollieren.

Öffentlichen Zugriff zusätzlich von einem **anderen Rechner außerhalb des Servers** prüfen:

```bash
read -r -p 'Öffentlicher Hostname: ' PRUEF_HOST
curl --fail --show-error --max-time 15 "https://$PRUEF_HOST/api/v1/health"
```

MQTT-TLS separat von dort prüfen; `./ca.crt` muss eine vertrauenswürdige Kopie der tatsächlichen Broker-CA sein:

```bash
read -r -p 'MQTT-TLS-Port: ' PRUEF_PORT
openssl s_client -connect "$PRUEF_HOST:$PRUEF_PORT" \
  -servername "$PRUEF_HOST" -verify_hostname "$PRUEF_HOST" \
  -CAfile ./ca.crt -verify_return_error </dev/null
```

Erwartet: erfolgreiche Zertifikatsprüfung. Anschließend echter Node-Verbindungsversuch und aktueller Messwert. Ein TLS-Handshake prüft weder Brokerpasswort noch Sensorzuordnung. Bei Nodes, die per HTTPS statt MQTT liefern, den tatsächlichen HTTPS-Messwerteingang prüfen: Authentifizierter Ingest aktualisiert jetzt auch Online-Status und letzten Kontakt. Die Firmware meldet fehlendes WLAN und den ersten erfolgreichen API-Versand; diese neuen Meldungen setzen einen entsprechenden Firmware-Build auf dem Node voraus.

### Regelmäßige Kontrolle und Logs

`instance.sh pruefen` ruft öffentliche HTTPS-Adressen **vom Server aus** auf und prüft nur den HTTP-Status. Es ist kein unabhängiger externer Monitor und prüft weder Antwortinhalt noch MQTT.

Das Repository installiert **keinen** Zehn-Minuten-Cronjob automatisch. Falls gewünscht, mit `crontab -e` in der Root-Crontab ergänzen:

```cron
*/10 * * * * cd /opt/motherplant && /bin/bash scripts/instance.sh pruefen
```

Eine funktionierende Auswertung/Benachrichtigung muss dazugehören; sonst bleiben Fehler möglicherweise unbemerkt. Zusätzlich Backupalter, Speicher, Zertifikatsablauf und externen Zugriff überwachen.

Container-Proxy korrekt ansprechen:

```bash
docker compose -p motherplant-edge -f docker/proxy/docker-compose.yml logs --tail 100 proxy certbot
```

System-nginx:

```bash
nginx -t
journalctl -u nginx -n 100 --no-pager
```

`instance.sh heilen` versucht im Container-Modus Proxy-Netzverbindungen wiederherzustellen, enthält aber ebenfalls unvollständige Compose-Aufrufe. Seine Ausgabe beweist keine Reparatur. Im Host-Modus testet und lädt es System-nginx neu.

## 7. Backups

| Art | Inhalt | Verwendung |
|---|---|---|
| Anwendungsbackup | Tabellen als NDJSON, Manifest, Bilder | Regelmäßige Datensicherung und Datenimport |
| Kalte Sicherung | Gestoppte Docker-Volumes, Konfiguration, Code- und Image-Stand | Rückweg nach Update/Migration auf kompatibler Plattform |

**Einrichten geht in der Oberfläche (Abschnitt 7.4):** Zeitplan, USB-Stick, Aufbewahrung und Wiederherstellen.

Das automatische Backup ist keine vollständige Serversicherung: `.env`, TLS-/Firmware-Schlüssel, Proxy-Konfiguration und Images zusätzlich sichern. Das lokale Update-Skript sichert wiederum nur das DB-Volume.

### 7.1 Anwendungsbackup erzeugen und prüfen

**Vor einem Codewechsel**, mit zur Datenbank passendem Code, bei laufender Datenbank. Die `dc`-Auswahl aus Abschnitt 3 muss stimmen. So bleibt auch die Sicherung im tatsächlich verwendeten Produktionsmodus:

```bash
BACKUP_PFAD="/backups/$(date -u +%Y%m%dT%H%M%SZ)"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py dump \
  --target "$BACKUP_PFAD" --defer-encryption
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py check --target "$BACKUP_PFAD"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py verify --target "$BACKUP_PFAD"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py encrypt --target "$BACKUP_PFAD"
```

Jeden Schritt nur nach Erfolg des vorherigen ausführen. Ohne eingerichtete Verschlüsselung meldet der letzte Schritt, dass nichts zu verschlüsseln ist. Diese Folge entspricht den Aufgaben von `scripts/backup.sh`, verwendet aber konsequent die ausgewählten Overlays. Das lokale `backup.sh` verwendet nur die Grundkonfiguration; `instance.sh sichern [NAME]` ruft es mit der jeweiligen Cloud-Instanz auf.

**Erwartet:** Dump erfolgreich, Prüfsummen in Ordnung, Zeilenzahlen nach Test-Restore stimmen. Der Test erfolgt in der separaten Datenbank `motherplant_verify`; die aktive Anlagendatenbank wird nicht ersetzt. Die Prüfdatenbank bleibt bestehen und wird beim nächsten Test gelöscht. Tests derselben Anlage nicht gleichzeitig starten.

Bei Fehlern nicht mit `--no-verify` einen erfolgreichen Test vortäuschen. Die Sicherungen liegen unter `/backups` **im Docker-Volume**, nicht im gleichnamigen Hostverzeichnis. `BACKUP_DIR=/mnt/nas` bindet kein NAS ein; dafür ist ein entsprechender Mount erforderlich.

Dateien ansehen und eine Sicherung auf den Host kopieren:

```bash
dc exec -T backend ls -lah /backups
read -r -p 'Exakter Backupname aus der Liste: ' BACKUP_NAME
HOST_KOPIE="/var/backups/motherplant/$PROJEKT/$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 700 "$HOST_KOPIE"
dc cp "backend:/backups/$BACKUP_NAME" "$HOST_KOPIE/"
```

Bei verschlüsselten Backups die zugehörige `.manifest.json` zusätzlich kopieren. Die Hostkopie anschließend auf getrennten geschützten Speicher übertragen und dort Wiederherstellbarkeit testen. `/var/backups` allein ist kein externer Speicher.

GPG-Verschlüsselung und S3 sind vorgesehen. Für S3 müssen Verschlüsselung, Zugangsdaten und Kostenobergrenze zusammen passen. Den Upload übernimmt der automatische Scheduler; `backup.sh` selbst enthält keinen Upload-Schritt. Ein erfolgreiches manuelles Backup beweist keinen S3-Upload.

### 7.2 Rückweg vor einem Update vorbereiten

Die ausgewählte Anlage aus Abschnitt 3 wird gesichert. Bei Cloud für **jede betroffene Instanz** ausführen. Reale Geräte zuerst in einen sicheren Wartungszustand bringen: Während der Pause laufen Backend-Steuerung und Überwachung nicht.

Dieser Block stoppt die Anlage und lässt sie anschließend gestoppt. Er sichert tatsächlich eingebundene benannte Volumes, Konfiguration sowie Images von Datenbank, Broker, Backend und Frontend. Genug freien Platz vorsehen; auch das Backup-Volume wird mitgesichert.

```bash
SICHERUNG="/var/backups/motherplant/$PROJEKT/$(date -u +%Y%m%dT%H%M%SZ)-kalt"
(
  set -euo pipefail
  umask 077
  install -d -m 700 "$SICHERUNG"
  git rev-parse HEAD > "$SICHERUNG/commit.txt"
  printf '%s\n' "$PROJEKT" > "$SICHERUNG/projekt.txt"
  printf '%s\n' "$ART" > "$SICHERUNG/art.txt"
  git bundle create "$SICHERUNG/repository.bundle" --all HEAD
  cp "$ENV_DATEI" "$SICHERUNG/anlage.env"
  tar -czf "$SICHERUNG/docker-konfiguration.tgz" docker
  if test -d certs; then tar -czf "$SICHERUNG/certs.tgz" certs; fi
  if test -d instanzen; then tar -czf "$SICHERUNG/instanzen.tgz" instanzen; fi
  : > "$SICHERUNG/images.tsv"
  for dienst in db mqtt backend frontend; do
    container=$(dc ps -q "$dienst")
    test -n "$container"
    image=$(docker inspect "$container" --format '{{.Image}}')
    printf '%s\t%s\n' "$dienst" "$image" >> "$SICHERUNG/images.tsv"
    docker image save "$image" | gzip > "$SICHERUNG/image-$dienst.tar.gz"
  done
  docker inspect $(dc ps -q) \
    --format '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}' \
    | sed '/^$/d' | sort -u > "$SICHERUNG/volumes.txt"
  test -s "$SICHERUNG/volumes.txt"
  docker pull alpine:3
  dc stop
  while IFS= read -r volumen; do
    docker run --rm --network none \
      --mount "type=volume,src=$volumen,dst=/quelle,readonly" \
      --mount "type=bind,src=$SICHERUNG,dst=/ziel" \
      alpine:3 tar czf "/ziel/volume-$volumen.tgz" -C /quelle .
    test -s "$SICHERUNG/volume-$volumen.tgz"
    tar -tzf "$SICHERUNG/volume-$volumen.tgz" >/dev/null
  done < "$SICHERUNG/volumes.txt"
  cd "$SICHERUNG"
  sha256sum *.tgz *.gz *.txt *.tsv *.env *.bundle > SHA256SUMS
  sha256sum -c SHA256SUMS
  touch VOLLSTAENDIG
)
```

**Erwartet:** Alle Prüfsummen `OK`, Datei `$SICHERUNG/VOLLSTAENDIG` vorhanden. Dies prüft Archivlesbarkeit, noch keinen Systemstart nach Restore. Den Rückweg zusätzlich auf isolierter Testmaschine ohne Verbindung zu realen Aktoren erproben.

Bei Fehler **kein Update** starten. Wurde bereits gestoppt, kann die Anlage vor einem Codewechsel mit `dc up -d --wait --wait-timeout 180` wieder starten. Unvollständige Sicherungen nicht verwenden.

Zusätzlich bei Cloud die **gemeinsame Infrastruktur** sichern: im Host-Modus `/etc/nginx` und `/etc/letsencrypt`; im Container-Modus Proxy-Konfiguration, Sites und dessen Let's-Encrypt-Volume. Volume-Namen mit `docker inspect` am tatsächlichen Proxy ermitteln. Dieser Restore betrifft alle Instanzen und muss vor einem Serverumzug separat geprobt werden.

Die Archive enthalten Geheimnisse; `instanzen.tgz` kann Zugangsdaten aller Instanzen enthalten. Zugriff beschränken, verschlüsselt extern aufbewahren, nicht als Supportanhang versenden.

### 7.3 Zusätzliche Kopie bei Google Drive (WP-462)

Ergänzt Abschnitt 7.1/7.2, ersetzt sie nicht — der lokale Weg bleibt die Grundlage. Dies ist eine **zweite, ausser Haus liegende** Kopie für den Fall, dass der lokale Host ausfällt (Diebstahl, Defekt, Brand). Enthält bewusst **keine Bilder**, nur die Datenbank — kleiner, schneller, günstiger, und Bilder sind laut Benutzerentscheidung hierfür verzichtbar. Eine vollständige Sicherung inklusive Bilder bleibt Abschnitt 7.1/7.2 (S3, NAS, kalte Sicherung) vorbehalten.

**Einmalig einrichten**, auf der Maschine, die das Backup erzeugt (dem Hub):

```bash
sudo apt-get install rclone   # oder https://rclone.org/downloads/
rclone config
```

Im interaktiven Dialog: neues Remote, Typ `drive` (Google Drive), Browser-Login zum Autorisieren. Name frei wählbar — passt er nicht zur Vorgabe `gdrive`, `GDRIVE_REMOTE` beim Aufruf setzen. Details zu Scopes und Service-Accounts: [rclone-Dokumentation für Google Drive](https://rclone.org/drive/).

**Voraussetzung: Verschlüsselung ist konfiguriert** (`MOTHERPLANT_BACKUP_GPG_RECIPIENT` oder `_PASSPHRASE`, Abschnitt 7.1). Ein Backup, das das Haus verlässt, muss verschlüsselt sein — dieselbe Regel wie beim S3-Ziel (`core/backup_remote.py`). `scripts/backup_gdrive.sh` bricht ohne Verschlüsselung ab.

**Ausführen:**

```bash
scripts/backup_gdrive.sh
```

Ruft `scripts/backup.sh --no-media --no-verify` auf (nur Datenbank, siehe dort — die Waisen-Prüfung von `verify` ergäbe ohne Bilder ausschliesslich Fehlalarme), lädt das verschlüsselte `.tar.gpg` samt `.manifest.json` zum Remote hoch und entfernt dort ältere Kopien (Vorgabe: die letzten 14 behalten, `GDRIVE_KEEP` ändert das). `GDRIVE_ORDNER` wählt den Zielordner (Vorgabe: `motherplant-backups`).

**Regelmässig ausführen:** ein Cronjob oder systemd-Timer auf dem Host, ausserhalb dieses Repos (wie bei den übrigen Host-Konfigurationen, siehe `docs/STATUS.md`-Fallen). Beispiel für täglich 03:15 Uhr:

```
15 3 * * * cd /home/<user>/motherplant.io && ./scripts/backup_gdrive.sh >> /var/log/motherplant-backup-gdrive.log 2>&1
```

**Wiederherstellen:** Datei von Google Drive herunterladen (`rclone copy gdrive:motherplant-backups/<datei>.tar.gpg .` plus zugehöriges `.manifest.json`), dann wie ein lokales verschlüsseltes Backup behandeln — Abschnitt 10.2, danach 10.3 für eine komplette neue Instanz.

### 7.4 Backup über die Oberfläche: Zeitplan, USB-Stick, Wiederherstellen (WP-463)

**Mehr → System → Backup** (`/backup`). Vier Reiter:

| Reiter | Was er tut |
|---|---|
| **Zeitplan** | Automatisch sichern an/aus, **Häufigkeit** (täglich, wöchentlich, alle *n* Stunden oder ein eigener **Cron-Ausdruck**, z. B. `30 2 * * 1-5` = werktags 02:30), **Ziel** (interne Platte oder USB-Stick), **wie viele Backups behalten** (ältere werden gelöscht), **Fotos mitsichern** (Vorgabe: aus). Gerechnet wird in der Ortszeit der Anlage (`MOTHERPLANT_TIMEZONE`). Die Werte liegen in der Datenbank und gelten ohne Neustart — und sind selbst Teil jedes Backups. |
| **Backups** | Stand des letzten Laufs, Ziel, Verschlüsselung, alle vorhandenen Generationen; „Jetzt sichern". |
| **USB-Stick** | Nur auf dem lokalen Gerät (siehe unten). Stick erkennen, **einrichten (formatieren)**, sicher entfernen. |
| **Wiederherstellen** | Ein Backup einspielen — Abschnitt 10.4. |

**Was gesichert wird:** jede Tabelle der Datenbank (Messwerte, Geräte, Regeln, Grows, Ereignisse, Benutzer, Einstellungen …), **ohne** angemeldete Sitzungen. Fotos nur, wenn „Fotos mitsichern" an ist — sie machen ein Backup gross, und auf FAT32 darf eine einzelne Datei höchstens 4 GB haben. Ohne Fotos kommen nach einem Restore die `Image`-Zeilen zurück, die Bilddateien nicht.

**Verschlüsselung** ist weiterhin eine Sache der `.env` (`MOTHERPLANT_BACKUP_GPG_RECIPIENT` oder `_PASSPHRASE`, Abschnitt 7.1) und steht auf dem Reiter „Backups". Für ein Backup, das die Anlage verlässt (USB-Stick, Google Drive, S3), gilt die Empfehlung: **verschlüsseln** — es enthält Passwort-Hashes.

**Fehlt der Stick, wird nicht ersatzweise intern gesichert.** Wer USB gewählt hat, will die Kopie mitnehmen können; ein stilles Ausweichen wäre das Gegenteil. Der Fehler steht dann in `GET /health` (Komponente `backup`), bis der Stick wieder steckt.

#### USB-Stick am NUC einrichten

Nur die **lokale** Anlage: ein Host-Dienst (`scripts/usb_agent.py`, systemd-Unit `motherplant-usb-agent`) erkennt USB-Datenträger, hängt den eingerichteten Stick unter `/srv/motherplant-usb` ein und formatiert auf Anforderung aus der Oberfläche. Das Backend selbst formatiert nichts (es läuft im Container). Cloud-Instanzen haben den Dienst nicht — dort erscheint der Reiter „USB-Stick" gar nicht.

**Einmalig auf dem Host** (bei einer Neuinstallation macht `scripts/install.sh` das mit):

```bash
sudo bash scripts/usb_agent_setup.sh          # installiert dosfstools, richtet den Dienst ein
```

Danach das Backend einmal neu erzeugen, damit der Container `/usb` und `/usb-agent` sieht (die beiden neuen Einhängepunkte in `docker/docker-compose.yml`): das nächste `scripts/update.sh` erledigt das, oder `docker compose ... up -d --force-recreate backend` mit den Dateien aus Abschnitt 3.1.

Danach: Stick einstecken → Reiter **USB-Stick** → **Als Backup-Stick einrichten**, „FORMATIEREN" eintippen. Im Hintergrund wird die Partitionstabelle neu geschrieben und **eine FAT32-Partition mit der Kennung `MOTHERPLANT`** angelegt, weil ein FAT32-Stick an **jedem** Rechner lesbar ist — das ist der Fall im Notfall (Abschnitt 10.3). Danach im Reiter **Zeitplan** als Ziel „USB-Stick" wählen. Backups landen im Ordner `motherplant-backups` auf dem Stick. **Vor dem Abziehen „Sicher entfernen"** drücken.

**Was der Dienst nie tut:** nur Datenträger mit Transport `usb` kommen überhaupt in Frage (die Systemplatte nicht); ein Datenträger, von dem etwas unter `/`, `/boot`, `/home`, `/var`, `/usr` oder als Swap eingehängt ist, wird **nie** formatiert. Geprüft in `scripts/usb_agent_check.py` (Teil von `check.sh infra`).

**Grenze von FAT32:** eine Datei höchstens 4 GB. Ein Backup ohne Fotos ist weit darunter; mit Fotos ist das der Grund, sie auf dem Stick auszulassen.

## 8. Updates

**Für einen kontrollierten Rückweg den folgenden manuellen Ablauf verwenden.** Der lokale Updater erhält inzwischen bei `BACKEND_TARGET=prod` das Produktions-Overlay. Die übrigen Grenzen bleiben: unvollständige Updatesicherung, schreibendes Cloud-`--check` und kein verlässlicher versionsgebundener Rollback. Der manuelle Ablauf sichert Code, Images und Daten zusammen.

### 8.1 Änderungen ansehen

Als Eigentümer des Repositorys, beim beschriebenen root-eigenen Klon in der Administrator-Bash:

```bash
git status --short
git fetch origin main
ZIEL_COMMIT=$(git rev-parse origin/main)
printf 'Vorgesehener Stand: %s\n' "$ZIEL_COMMIT"
git log --oneline HEAD.."$ZIEL_COMMIT"
git diff HEAD "$ZIEL_COMMIT" -- .env.example docker scripts backend/migrations
```

`fetch` aktualisiert Git-Metadaten, nicht ausgecheckten Code oder Container. Eigene Änderungen zuerst separat sichern und bewerten; kein `reset --hard`. Besonders prüfen: Migrationen, Datenbank-Image, Pflichtkonfiguration, Mounts und Ports. Eine geänderte PostgreSQL-/TimescaleDB-Version braucht einen dafür geprüften Upgradeweg; dieser allgemeine Ablauf ersetzt ihn nicht.

**Lokale Anlage mit USB-Kamera oder direkt angeschlossenem Board:** vor dem Update Abschnitt 1 beachten. Bei `BACKEND_TARGET=prod` verwendet der neue Updater jetzt tatsächlich das Produktions-Overlay. USB-Kameras sind seit WP-092 im Produktionsimage geprüft; direkt angeschlossene serielle Boards bleiben ein separater Zugriffspfad.

Cloud: Quellcode und Prod-Image-Namen werden geteilt. Alle betroffenen Instanzen einplanen; keine parallelen Updates oder Instanzanlagen. Der geprüfte Cloud-Updater gleicht Konfigurationen nicht automatisch pro Instanz ab.

### 8.2 Sichern, Code wechseln, starten

1. Anwendungsbackup aus 7.1 erstellen und prüfen.
2. Kalte Sicherung aus 7.2 erstellen, bei Cloud für alle betroffenen Instanzen. Alle bleiben gestoppt.
3. Erst dann Code wechseln:

```bash
git switch --detach "$ZIEL_COMMIT"
```

Notwendige Änderungen gezielt in der jeweiligen bestehenden `.env` ergänzen, Passwörter erhalten. Die Auswahl aus Abschnitt 3 gegebenenfalls erneut herstellen.

```bash
dc config --quiet
dc build backend frontend
dc up -d --wait --wait-timeout 180
dc exec -T backend python -m core.seed
```

Nur nach Erfolg des vorigen Befehls fortfahren. Migrationen laufen beim Serverstart automatisch. `core.seed` gleicht Stammdaten ab. Bei Fehler keine weiteren Instanzen starten: Logs prüfen, gegebenenfalls Abschnitt 9. Für weitere Cloud-Instanzen dieselben Images verwenden; kein erneuter Build je Instanz nötig.

Danach Abschnitt 6 vollständig durchführen. Bei Container-Kante muss der Proxy weiterhin in den Instanznetzen hängen; nach seiner Neuerstellung ist das nicht automatisch gewährleistet. Ein Plattformupdate aktualisiert außerdem nicht automatisch Firmware auf Nodes.

Erst nach erfolgreicher Prüfung Wartung beenden. Sicherung und alte Images bis nach Beobachtungszeit und erfolgreichem neuem Backup erhalten; während der Wartung keine Image-Bereinigung.

### 8.3 Grenzen der vorhandenen Skripte

| Aufruf | Tatsächliche Grenze |
|---|---|
| `update.sh` | Wählt lokal bei `BACKEND_TARGET=prod` das Produktions-Overlay; sichert weiterhin nur DB-Volume und erst nach Git-Aktualisierung |
| `update.sh --check` | Führt `fetch` aus; kann vor dem Prüf-Ausstieg nach Rückfrage alte `.env` verschieben oder erzeugen |
| `update.sh --cloud --check` | Gemeinsames `git pull` liegt vor Cloud-Prüf-Ausstieg; kann Checkout aktualisieren |
| `update.sh --cloud` | Kein automatisches Backup; aktualisiert alle Instanzen und prüft danach HTTP bis zu zwölfmal, mit fünf Sekunden Pause zwischen Fehlversuchen. Antwortinhalt und MQTT bleiben ungeprüft |
| `--no-backup` | Unterdrückt DB-Kopie bzw. Cloud-Hinweis; macht den Vorgang nicht offline |
| `instance.sh aktualisieren [NAME]` | Baut gemeinsame Prod-Images, startet Instanzen; kein Stammdatenabgleich und keine vollständige Abnahme |

## 9. Rollback aus einer kalten Sicherung

**Ersetzt Daten durch den Sicherungsstand. Alles danach Erfasste kann verloren gehen.** Fehlerzustand möglichst separat sichern, reale Geräte absichern und Zugriffe während Restore sperren.

Dieser Weg gilt für dieselbe kompatible Plattform und die Sicherung aus 7.2. Keine PostgreSQL-Dateikopie ungeprüft zwischen Architekturen oder Datenbank-Hauptversionen verwenden.

### 9.1 Auswahl und Prüfung

`dc` aus Abschnitt 3 für die betroffene Anlage herstellen:

```bash
read -r -p 'Absoluter Pfad zur vollständigen kalten Sicherung: ' SICHERUNG
cat "$SICHERUNG/projekt.txt" "$SICHERUNG/commit.txt"
test -f "$SICHERUNG/VOLLSTAENDIG"
(cd "$SICHERUNG" && sha256sum -c SHA256SUMS)
```

Nur bei vollständigem Erfolg und richtigem Projekt fortfahren. `volumes.txt` enthält die tatsächlichen Namen vom Sicherungszeitpunkt; auf einem anderen Rechner ist eine kontrollierte Zuordnung nötig.

### 9.2 Alten Stand herstellen

```bash
dc stop
ALT_COMMIT=$(cat "$SICHERUNG/commit.txt")
git switch --detach "$ALT_COMMIT"
cp "$SICHERUNG/anlage.env" "$ENV_DATEI"
chmod 600 "$ENV_DATEI"
```

Bei fehlendem Git-Objekt kann das Bundle in einen separaten Klon eingelesen werden. Keinen vorhandenen Klon mit eigenen Änderungen gewaltsam überschreiben. **Kein `update.sh` aufrufen:** Es würde einen Branch erneut holen oder an Detached HEAD scheitern.

Die gesicherten Images laden und eine temporäre Ergänzung im Sicherungsverzeichnis anlegen, die genau diese Images auswählt:

```bash
(
  set -euo pipefail
  while IFS=$'\t' read -r dienst image; do
    gzip -dc "$SICHERUNG/image-$dienst.tar.gz" | docker image load
  done < "$SICHERUNG/images.tsv"
  printf 'services:\n' > "$SICHERUNG/rollback-images.yml"
  while IFS=$'\t' read -r dienst image; do
    printf '  %s:\n    image: "%s"\n' "$dienst" "$image" \
      >> "$SICHERUNG/rollback-images.yml"
  done < "$SICHERUNG/images.tsv"
)
```

`dc` aus Abschnitt 3 erneut definieren und anschließend ergänzen:

```bash
COMPOSE+=(-f "$SICHERUNG/rollback-images.yml")
dc config --quiet
```

### 9.3 Volumes ersetzen

**Dieser Block löscht den bisherigen Inhalt jedes aufgeführten Volumes.** Nur eigene vollständig geprüfte Sicherungen verwenden. Alle Container mit Zugriff auf diese Volumes müssen gestoppt sein; keine gemeinsam genutzten Volumes nebenbei zurücksetzen.

```bash
read -r -p "Zum Ersetzen der Daten exakt $PROJEKT eingeben: " BESTAETIGUNG
if test "$BESTAETIGUNG" = "$PROJEKT" &&
   test "$(cat "$SICHERUNG/projekt.txt")" = "$PROJEKT"; then
  (
    set -euo pipefail
    test -z "$(dc ps --status running -q)"
    while IFS= read -r volumen; do
      docker volume inspect "$volumen" >/dev/null
      test -s "$SICHERUNG/volume-$volumen.tgz"
      docker run --rm --network none \
        --mount "type=volume,src=$volumen,dst=/ziel" \
        --mount "type=bind,src=$SICHERUNG,dst=/quelle,readonly" \
        -e ARCHIV="volume-$volumen.tgz" alpine:3 sh -eu -c \
        'find /ziel -mindepth 1 -maxdepth 1 -exec rm -rf {} \; ; tar xzf "/quelle/$ARCHIV" -C /ziel'
    done < "$SICHERUNG/volumes.txt"
  )
else
  echo 'Nicht bestätigt oder falsches Projekt. Keine Volumes ersetzt.'
fi
```

Bei jedem Fehler hier stoppen. Nur nach erfolgreichem Ersetzen:

```bash
dc up -d --no-build --pull never --wait --wait-timeout 180
```

Nicht neu bauen. Abschnitt 6 vollständig durchführen. Benutzer, Passwörter und Einstellungen stammen aus der Sicherung; ein späterer Passwortwechsel kann zurückgenommen sein.

TLS-/Firmware-Schlüssel und gemeinsame Proxy-Infrastruktur müssen noch passen. Wurden diese verändert, zusätzlich gesicherte Dateien gezielt nach Prüfung wiederherstellen. `certs/`, `instanzen/` und Cloud-Proxy können mehrere Kunden betreffen; nicht pauschal über die laufende Maschine entpacken.

## 10. Anwendungsbackup wiederherstellen

NDJSON stellt Anwendungsdaten und Bilder wieder her, aber kein altes Schema. Passenden Code und passend migrierte Datenbank verwenden. Versionsübergreifenden Restore zuerst isoliert testen.

### 10.1 Unverschlüsseltes Backup

Benötigt wird ein Verzeichnis mit `manifest.json`, `data/` und gegebenenfalls `media/` unter `/backups` des ausgewählten Backends. Eine Hostkopie mit `dc cp` dorthin übertragen; sie muss für den Containerbenutzer lesbar sein.

Wartung ankündigen, reale Geräte absichern und aktuellen Zustand möglichst separat sichern:

```bash
read -r -p 'Backupverzeichnis im Container (z. B. /backups/20260906T120000Z): ' BACKUP_PFAD
dc stop frontend backend mqtt
dc up -d --wait --wait-timeout 120 db
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py check --target "$BACKUP_PFAD"
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py verify --target "$BACKUP_PFAD"
```

Nur nach erfolgreichen Prüfungen Vorschau ausführen:

```bash
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py restore --target "$BACKUP_PFAD"
```

**Erwartet:** Warnung über zu ersetzende Daten, Rückgabewert **2**. Dies ist die beabsichtigte Vorschau, keine interaktive Rückfrage. Die Anzahl neuerer Datensätze ist nur eine Näherung.

Erst nach Prüfung tatsächlich ersetzen:

```bash
dc run --rm --no-deps -T backend python /app/scripts/backup_cli.py restore \
  --target "$BACKUP_PFAD" --force
```

Bei Fehler gestoppt lassen. Der Code schreibt zuerst die Datenbank und kopiert danach Medien; ein Kopierfehler setzt die Datenbank nicht automatisch zurück. Zusätzliche Mediendateien werden nicht entfernt.

Bei Erfolg:

```bash
dc up -d --wait --wait-timeout 180
```

Login, Messwerte, Bilder, Geräte und Backups prüfen. Aggregationen werden über Refresh-Policies wieder aufgebaut. Zugangsdaten stammen aus dem Backup; `.env` setzt vorhandene Benutzerpasswörter nicht neu.

### 10.2 Verschlüsselte Sicherungen

Der aktuelle `restore`-Befehl kann **keine `.tar.gpg` direkt importieren**. Erst entschlüsseln/entpacken, dann Abschnitt 10.1. Dafür sind Passphrase oder passender privater GPG-Schlüssel erforderlich. Vor einem Notfall testen.

Auf einem geschützten Wiederherstellungsrechner mit GnuPG und Python ab 3.12:

```bash
umask 077
read -r -p 'Absoluter Pfad zur .tar.gpg-Datei: ' GPG_DATEI
ENTPACKT=$(mktemp -d)
gpg --output "$ENTPACKT/backup.tar" --decrypt "$GPG_DATEI"
```

GnuPG fordert die Entschlüsselung über seinen vorgesehenen Dialog an. Keine Passphrase als Befehlsargument. Nur nach Erfolg ein eigenes vertrauenswürdiges Archiv entpacken:

```bash
python3 - "$ENTPACKT" <<'PY'
import sys, tarfile
from pathlib import Path
ziel = Path(sys.argv[1])
with tarfile.open(ziel / "backup.tar", "r") as archiv:
    archiv.extractall(ziel, filter="data")
print(ziel)
PY
```

Den enthaltenen Zeitstempelordner vollständig auf den Hub und in dessen Backup-Volume übertragen; Prüfsummen und Test-Restore aus 10.1 durchführen. Klartext anschließend gemäß eigenem Schutzkonzept entfernen. `backup_cli.py fetch-s3 --key … --target …` lädt eine S3-Datei herunter, entschlüsselt oder importiert sie aber nicht.

### 10.3 Notfall: Ausfall des lokalen Hosts (WP-462, erweitert WP-463)

**Kein Instant-Switch, kein Spiegelbetrieb.** ADR-0025 lehnt einen laufenden `LOCAL+CLOUD`-Mirror bewusst ab (Datenabgleich zweier Instanzen, Konflikte, Teilausfälle — der einzige Gewinn wäre Fernzugriff für eine Anlage, die schon alles hat). Was hier beschrieben ist, ist stattdessen ein **geübter, kurzer Wiederherstellungsablauf**: dauert Minuten, nicht Sekunden, hat aber keines der Risiken eines echten Mirrors. Fällt der lokale Host aus (Hardware-Defekt, Diebstahl, Stromausfall über die Backup-Batterie hinaus), wird die Anlage auf einer **anderen** Maschine — einem Ersatzrechner im selben Netz oder einer vorbereiteten Cloud-Instanz nach Abschnitt 5 — aus dem jüngsten Backup neu aufgesetzt. **Nach dem Einspielen ist alles wieder da** (Geräte, Regeln, Grows, Messwerte, Benutzer, Einstellungen, auch der Backup-Zeitplan); zu tun bleibt nur, die **Nodes auf die neue Adresse umzustellen** (Schritt 5).

**Wo das Backup herkommt** — in dieser Reihenfolge der Bequemlichkeit:

| Quelle | Wann | Wie |
|---|---|---|
| **USB-Stick** (7.4) | Ersatzmaschine steht daneben | Stick in die neue Maschine stecken (FAT32, an jedem Rechner lesbar), Schritt 3 |
| **Google Drive** (7.3) | Stick ist weg | `rclone copy gdrive:motherplant-backups/<datei>.tar.gpg .` plus `.manifest.json` |
| **S3 / NAS** (7.1) | falls konfiguriert | `backup_cli.py fetch-s3`, oder Datei vom NAS |

1. **Ziel vorbereiten:** `scripts/install.sh` (lokal) oder `scripts/install.sh --cloud` (Abschnitt 5) auf der Ersatzmaschine durchlaufen lassen — frisches, leeres System, gleicher Code-Stand wie der ausgefallene Host (`git log -1` vom letzten bekannten Deploy, falls dokumentiert, sonst `main`). Mit dem Anmeldenamen aus der Installation anmelden.
2. **Bei einem verschlüsselten Backup die Passphrase bereithalten** (`MOTHERPLANT_BACKUP_GPG_PASSPHRASE` der alten Anlage, aus deinem Passwortmanager). Im Empfängerbetrieb (`MOTHERPLANT_BACKUP_GPG_RECIPIENT`) muss der **private** Schlüssel auf der neuen Maschine importiert sein (10.2).
3. **In der Oberfläche einspielen (empfohlen):** **Mehr → System → Backup → Wiederherstellen** (10.4). Lokal mit Stick: Stick einstecken und einrichten-Schritt überspringen — ein bereits eingerichteter Stick wird erkannt und seine Backups erscheinen in der Liste. Ohne Stick (Cloud): die Dateien `<zeitstempel>.tar.gpg` und `<zeitstempel>.manifest.json` unter „Backup-Datei hochladen" wählen (bis 64 MB) oder per `scp` in den Backup-Ordner legen. Backup wählen, Passphrase eintragen, „WIEDERHERSTELLEN" tippen. Danach neu anmelden — mit den **Benutzern der alten Anlage** (sie sind Teil des Backups).
   *Alternativ auf der Kommandozeile:* Abschnitt 10.2 (Entschlüsseln), dann 10.1 (`check`, `verify`, `restore --force`).
4. **Prüfen:** Übersicht, Geräte, Regeln, Grows. Ohne „Fotos mitsichern" fehlen die Bilddateien (die `Image`-Zeilen sind da) — der bewusste Preis eines kleinen Backups.
5. **Nodes umstellen:** Nodes zeigen weiterhin auf den alten Host (MQTT-Zieladresse). Ändert sich die Adresse (neue IP, neuer Hostname), müssen sie **neu geflasht bzw. neu konfiguriert** werden (`MOTHERPLANT_NODE_MQTT_HOST`/DNS auf die neue Maschine, Abschnitt 5.3 und Handbuch „Knoten"). Bleibt die Adresse gleich (DNS-Name auf die neue Maschine umgehängt, oder gleiche IP), sind sie nach dem Einspielen sofort wieder da. **Kein automatischer Pfad**, ADR-0025 Entscheidung 1a.
6. **Backup-Ziel der neuen Anlage prüfen:** Der Zeitplan kommt aus dem Backup mit. War „USB-Stick" gewählt und steckt keiner, meldet die neue Anlage einen Backup-Fehler (`GET /health`) — Stick einrichten (7.4) oder das Ziel auf „Interne Platte" stellen.

**Diesen Ablauf vor dem Ernstfall mindestens einmal üben** (isolierte Testmaschine, kein Bezug zu realen Aktoren) — ungeübte Notfallabläufe sind Vermutungen, kein Plan.

### 10.4 Wiederherstellen in der Oberfläche (WP-463c)

**Mehr → System → Backup → Wiederherstellen.** Die Liste zeigt alle Backups aus dem internen Backup-Ordner, vom eingesteckten Stick und aus dem Ordner `upload/` (hochgeladene Dateien), neueste zuerst.

* **Ersetzt die gesamte Anlage** — nicht „zusammenführen". Alles, was nach dem Backup entstanden ist, geht verloren; die Oberfläche nennt vorher, wie viele Grows jetzt vorhanden sind. Bestätigt wird durch **Eintippen von „WIEDERHERSTELLEN"**.
* Läuft im Hintergrund; der Reiter zeigt den Schritt (Entschlüsseln → Prüfsummen prüfen → Daten einspielen → Einstellungen übernehmen). Ein Fehler in einem der Schritte lässt die bestehenden Daten unverändert (das Einspielen läuft in einer Transaktion).
* Nur mit Rolle `admin` (sobald eine Anmeldung verlangt ist).
* **Danach neu anmelden:** die Benutzer kommen aus dem Backup, die alten Sitzungen sind ungültig.
* **Code und Backup sollten denselben Stand haben** (Einleitung dieses Abschnitts): ein Backup enthält Daten, kein Schema — versionsübergreifend zuerst auf einer Testmaschine üben.

## 11. Troubleshooting

**Zuerst richtige Anlage aus Abschnitt 3 auswählen.** Dann `dc ps -a` und Logs. Keine Volumes löschen, kein `down -v`, kein `docker system prune --volumes`, kein `git reset --hard` als allgemeine Reparatur.

| Symptom | Prüfen und handeln |
|---|---|
| „no configuration file provided“ | Vollständiges `dc` bzw. `-f docker/proxy/docker-compose.yml` verwenden. Innerhalb eines Skripts muss dessen Aufruf korrigiert werden. |
| „unknown tag !override“ | Compose mindestens 2.24.4 erforderlich. |
| „port is already allocated“ | `ss -ltnp`, `dc ps -a`; Dienst erhalten, Port oder Kantenmodus gezielt korrigieren. |
| Installer: `gelb: command not found` | Fehler im aktuellen Entwicklungszweig des Installers. Nicht blind auf `prod` wechseln, wenn USB benötigt wird; Skriptkorrektur bzw. geprüften Hardwareweg abwarten. |
| USB-Kamera am Hub fehlt im Prod-Modus | Seit WP-092: Produktionsimage neu bauen und Backend neu erstellen. `MOTHERPLANT_CAMERA_DEVICE_ROOT=/run/motherplant-camera`, Ordner UID 10001/0700; vorhandene CAP_MKNOD und Video-Cgroup erforderlich (ADR-0033). Kamera muss in `/sys/class/video4linux` erscheinen. Kein `privileged` oder Host-`/dev`-Mount nötig. Serielle Boards sind ein separater Zugriffspfad. |
| Docker „permission denied“ | Administrator-Bash/`sudo`; nicht Docker-Socket für alle öffnen. |
| Falsches Datenbankpasswort | Richtige `.env` und Projektwahl. `.env` ändert vorhandenes PostgreSQL-Passwort nicht. DB-Volume erhalten. |
| Oberfläche nur auf Hub erreichbar | Bei Loopback beabsichtigt; SSH-Tunnel verwenden, nicht blind alle Ports öffnen. |
| HTTP-Login bleibt nicht angemeldet | Secure-Cookie prüfen: bei HTTPS `true`, HTTP-Tunnel `false`; Backend mit `up -d` neu erstellen. |
| Backend nach Update ausgefallen | `dc logs --tail 150 backend db`; Migration, Schema, Konfiguration prüfen; gegebenenfalls gesicherten Rückweg verwenden. |
| Seite sichtbar, Knöpfe reagieren nicht | Im Dev-Modus Origins prüfen; Prod-Modus anhand Startbefehl/Mounts nachweisen; Browserkonsole und Frontendlogs. |
| HTTPS 502 | Frontend/Backend, beim Container-Proxy Netzmitgliedschaft, beim Host-nginx Loopback-Port prüfen. |
| HTTP 200, Nodes still | MQTT-Komponente, Logs, TLS, Zugangsdaten, Node-Token und Sensorzuordnung separat prüfen. |
| Zertifikatsausstellung fehlgeschlagen | A/AAAA, Port 80, tatsächlichen ACME-Webroot prüfen; nicht blind mehrfach anfordern. |
| „Keine Firmware mit Factory-Image“ | Katalog, Boardziel, Build und Veröffentlichung prüfen; Grenzen aus Abschnitt 5.3 beachten. |
| `role "motherplant" does not exist` nach „was jetzt im Katalog steht“ | Veralteter Stand von `instance.sh`: Die Firmware kann bereits korrekt importiert sein, nur der Kontrollabruf verwendete einen Host-Fallback. Aktuellen Stand einspielen und `instance.sh firmware <NAME>` erneut ausführen; keine Rolle auf Verdacht in der Datenbank anlegen. |
| Backup „Permission denied“ | Mit `dc run --rm --no-deps -T --entrypoint sh backend -c 'id; ls -ld /backups /data/media'` Eigentümer prüfen. Prod-UID ist 10001; kein pauschales `chmod 777`. |
| `volume ... already exists but was not created by Docker Compose` | Typisch nach einem manuellen Projekt-/Volume-Umzug: Inhalt und Compose-Besitzlabels getrennt prüfen. Nicht allein wegen der Warnung `external: true` setzen — das ändert die Löschsemantik von `instance.sh loeschen`. Erst kalt sichern, Prüfsummen prüfen und das Volume kontrolliert durch Compose neu anlegen oder den abweichenden Lebenszyklus ausdrücklich dokumentieren. |
| Guter Backupstatus, keine externe Kopie | Docker-Volume ist lokal. Externe Kopie/Upload und Restore separat nachweisen. |
| Falsche Zeitpläne | Anlagenzeitzone und in der Anwendung gespeicherte Einstellungen prüfen. |
| Anfangspasswort vergessen | Vor erstem Wechsel in geschützter `.env`; danach kein Resetweg. Keine Neuinstallation oder Löschung der Benutzer. |
| Stack nach Host-Neustart nicht wieder oben (WP-277) | `systemctl status motherplant-compose.service`; existiert die Unit nicht (Installation vor WP-277), `motherplant_compose_unit_einrichten` aus `scripts/lib/systemd_unit.sh` einmal von Hand aufrufen. Kein manuelles `dc up -d` als Dauerlösung. |
| Kundeninstanzen einer Cloud-Maschine nach Host-Neustart nicht erreichbar, Kantenproxy läuft (WP-279) | `systemctl status motherplant-edge-heal.service`; existiert die Unit nicht (Installation vor WP-279), `sudo bash scripts/instance.sh heilen` einmal von Hand aufrufen — hängt den Proxy wieder in jedes Instanznetz. Kein manuelles `docker network connect` als Dauerlösung. |

Für Fehlerberichte: Schritt, Commit, Compose-Version, Projekt, Dienst und relevante Logs notieren. Geheimnisse und personenbezogene Inhalte vorher entfernen.

## 12. Grenzen und Quellen

Berücksichtigt sind die Änderungen bis zum oben genannten technischen Stand: Produktions-Overlay-Auswahl, wiederholte Cloud-Erreichbarkeitsprüfung, Verbesserungen der Node-Einrichtung und der dokumentierte offene USB-Zugriff. Die pauschale Aussage der Repository-Betriebsanleitung, USB bleibe in beiden Fassungen verfügbar, widerspricht der anschließend ergänzten WP-092-Einschränkung im Arbeitsplan.

Diese Anleitung behebt keine Programmfehler. Vor unbeaufsichtigtem Betrieb insbesondere Cloud-Einrichtung, MQTT-TLS, Firmware, Restore und Geräteverhalten auf der Zielumgebung abnehmen.

Die pauschale Installer-Warnung, Höchstlaufzeiten schalteten grundsätzlich nicht ab, ist laut aktuellem Status überholt: WP-079a ist erledigt; `duration_s` ist dort weiterhin als offene Teilaufgabe genannt. Weder uneingeschränkte Sicherheit noch den alten Fehler ungeprüft zusagen. Aktoren nur nach Prüfung ihres konkreten Abschaltverhaltens verwenden; für Wartung sicheren Zustand außerhalb der laufenden Anwendung vorsehen.

Abgeglichen wurden insbesondere:

- Installations-, Update-, Instanz-, Backup-, TLS-, Zertifikats- und Firmware-Skripte
- `.env.example`, `docker/.env`, Grund-, Produktions-, Instanz- und Kanten-Compose-Dateien
- Dockerfiles, Backend-, nginx- und Mosquitto-Startskripte
- Backup-CLI, Datenimport, Verschlüsselung, Scheduler und Backendkonfiguration
- Health-Endpunkte und Stammdateninitialisierung
- `README.md`, `docs/CLOUD.md`, relevante Betriebsabschnitte in `docs/DEVELOPMENT.md` und `docs/STATUS.md`

[Geprüfter Repository-Stand](https://github.com/0x21co/autoflower.io/tree/main)

**Prüfumfang:** Quellcodeabgleich, Syntaxprüfung der Bash-Blöcke, lokale Auflösung der Compose-Konfigurationen und isolierter Ablaufnachweis des Cloud-`--check`-Fehlers im ersten geprüften Stand mit Testattrappen; dessen weiterhin fehlerhafte Reihenfolge im neuen Stand wurde am Code abgeglichen; keine Serverinstallation, kein echter Daten-Restore, kein Hardwaretest und kein produktiver Eingriff.

---

## 13. Kamera-Node auf einem Raspberry Pi

**Der Weg von einem frischen Raspberry Pi OS Lite bis zu einem scharfen Bild in der
Oberfläche.** Fünfzehn Minuten, wenn nichts dazwischenkommt.

> **Diese Fassung ist eine Zwischenlösung, und das steht hier absichtlich.** Sie verlangt
> SSH, einen Git-Checkout auf dem Pi und ein von Hand abgeschriebenes Token. Für einen
> Kunden ist das kein Weg — **WP-236** baut ihn. Bis dahin ist das hier die ehrliche
> Anleitung, und sie ist am 2026-09-07 einmal komplett gelaufen.

### 13.1 Was vorher steht

* Ein Raspberry Pi (getestet: Pi 4) mit **Raspberry Pi OS Lite**, erreichbar über SSH.
* Eine **UVC-Webcam** am USB. Getestet: Logitech BRIO, MJPG bis 4096×2160.
* Eine laufende Anlage mit einem **Grow**, erreichbar über HTTPS. Nur HTTPS — der Node
  lehnt `http://` ab (§24).
* Auf dem Pi genug Platz für die Warteschlange (Vorgabe 5 GiB, §11.3).

### 13.2 In der Oberfläche anlegen — zuerst, nicht danach

**Die Kamera muss existieren, bevor der Pi etwas liefern kann.** `Camera.node_id` ist die
Grenze, an der die Anlage entscheidet, ob dieser Node diese Kamera bespielen darf (§16).
Ein Pi, der vorher sendet, bekommt `404` und behält seine Aufnahmen.

Unter **Einrichtung → Kameras → Edge-Kamera anlegen**: Node-Name, Kamera-ID, Grow, Zone,
Takt und optional die Nachtruhe. Die Antwort enthält drei Dinge, die du gleich brauchst:

* den **Node-Token** — er wird **genau einmal** angezeigt (ADR-0008). Danach existiert nur
  noch sein Hash. Verloren heisst: neu erzeugen.
* den fertigen **Konfigurationsblock** für den Pi,
* die **Kamera-ID**, die du dort einträgst.

### 13.3 Die Software auf den Pi bringen

Bis WP-236 braucht der Pi einen Checkout des Repositories:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone git@github.com:0x21co/autoflower.io.git ~/motherplant.io
cd ~/motherplant.io
git branch --set-upstream-to=origin/main main
```

**Das `set-upstream-to` ist kein Feinschliff.** Ohne es scheitert jedes spätere `git pull`
mit „There is no tracking information for the current branch" — der `fetch` läuft, der
Merge nicht, und der Installer baut danach wortlos den **alten** Stand. Am 2026-09-07 hat
genau das eine halbe Stunde gekostet, weil „Fertig" wie Erfolg aussieht.

Ohne Deploy-Key auf dem Pi geht auch HTTPS:

```bash
git clone https://github.com/0x21co/autoflower.io.git ~/motherplant.io
```

Dann installieren:

```bash
cd ~/motherplant.io && sudo edge/camera-node/scripts/install.sh
```

Das Skript legt Systempakete, den Benutzer `motherplant-edge`, die Verzeichnisse, das venv
und die systemd-Unit an. **Es überschreibt eine bestehende Konfiguration und ein
bestehendes Token nie** — es ist damit auch der Update-Weg (§25, siehe 13.7).

### 13.4 Einrichten

Die Liste, die der Installer am Ende druckt, gilt **nur beim ersten Mal**. Bei jedem
weiteren Lauf ist sie erledigt und kann ignoriert werden.

```bash
# 1. Kamera-Kennung ablesen — nicht /dev/video0 eintragen (§8):
#    der Kernel vergibt die Nummer beim Anstecken neu, die Seriennummer nicht.
/opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge --cameras

# 2. Konfiguration füllen: den Block aus 13.2 einsetzen, dazu camera.device_key
#    aus Schritt 1 und die Auflösung, die die Kamera wirklich kann:
sudo nano /etc/motherplant-camera-edge/config.yaml
v4l2-ctl -d /dev/video0 --list-formats-ext | grep -E "^\s*\[|Size:"

# 3. Token ablegen — er steht nirgends sonst, auch nicht in der config.yaml (§24).
#    Der Dienst startet nicht, wenn die Datei für Gruppe oder alle lesbar ist:
sudo install -m 0600 -o motherplant-edge -g motherplant-edge /dev/stdin \
  /etc/motherplant-camera-edge/node-token

# 4. Prüfen, ohne aufzunehmen:
sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge \
  --config /etc/motherplant-camera-edge/config.yaml --check

# 5. Ein Bild und ein Upload:
sudo -u motherplant-edge /opt/motherplant-camera-edge/venv/bin/motherplant-camera-edge \
  --config /etc/motherplant-camera-edge/config.yaml --once

# 6. Dauerbetrieb:
sudo systemctl start motherplant-camera-edge
```

**Es gibt keinen Befehl im `PATH`.** Die systemd-Unit ruft den absoluten Pfad; `sudo
motherplant-camera-edge` scheitert mit „command not found". Und immer `sudo -u
motherplant-edge`: als root erzeugte Dateien in der Warteschlange gehören danach root, und
der Dienst kommt nicht mehr an sie heran.

Nach Schritt 5 muss `Warteschlange: 0 Aufnahmen offen` dastehen. Steht dort eine Zahl > 0,
nennt die Zeile darüber den Grund; die Aufnahme ist nicht verloren, sie wartet.

**7. Live-Ansicht testen (WP-261, ADR-0030) — Teil der Abnahme, nicht optional.** Die
stündliche Aufnahme aus Schritt 5 beweist, dass die Kamera aufnimmt und hochlädt — sie
beweist **nicht**, dass die Live-Ansicht geht. Beide Wege teilen sich zwar den Code
(`main.py::_durchgang`), aber die Live-Ansicht hängt zusätzlich an
`Camera.stream_requested_until`, das nur ankommt, wenn jemand `/camera` öffnet und „Live
ansehen" klickt. Am 2026-09-10 lief ein Pi monatelang unbemerkt mit einem so alten Stand,
dass dieser Teil im installierten Code komplett fehlte (`grep stream_requested_until
.../motherplant_edge/main.py` fand nichts) — die stündlichen Bilder kamen die ganze Zeit
trotzdem an, niemand hat es bemerkt, bis die Live-Ansicht gebraucht wurde.

Nach Schritt 6 also: in AutoFlower `/camera` öffnen, „Live ansehen" klicken, bis zu eine
Minute warten (ADR-0030), dann sollte alle 3–5s ein neues Bild kommen. Kommt keins,
zuerst diesen Befehl auf dem Pi:

```bash
grep -c stream_requested_until \
  /opt/motherplant-camera-edge/venv/lib/python3*/site-packages/motherplant_edge/main.py
```

Steht dort `0`, ist die Live-Ansicht im installierten Code nie angekommen — Abschnitt
13.7 (Aktualisieren) fehlt oder ist fehlgeschlagen, unabhängig davon, wie lange die
stündliche Aufnahme schon lief.

**Und, bevor irgendetwas davon geprüft wird: bist du wirklich auf dem richtigen Gerät?**
`hostname` und `lsusb` (steht die erwartete Kamera drin, z. B. `046d:085e Logitech,
Inc. BRIO`?) zuerst — ein Heimnetz mit mehreren Rechnern (Hub, NUC, Pi) verwechselt sich
leicht über SSH-Tabs hinweg, und die Fehlermeldungen einer falschen Maschine
(„Kein Videogerät sichtbar" auf einem Rechner ohne angeschlossene Kamera) sehen aus wie
ein Software-Fehler, sind aber keiner.

### 13.5 Scharfstellen — der Teil, der übersehen wird

**Der Fokus aus `config.example.yaml` ist fast sicher falsch.** Er wurde an einem anderen
Aufbau gemessen, und `focus_absolute` hängt am Abstand zwischen Kamera und Bestand. Ein
übernommener Startwert hat am 2026-09-07 einen Abend gekostet.

**Autofokus einzuschalten ist keine Lösung** — auf gleichförmigem, im Luftzug bewegtem
Blattwerk findet er keinen Anker, und zwei Bilder verschiedener Tage wären nicht mehr
vergleichbar (§9.4). Fester Fokus, richtiger Wert.

Seit WP-233 geht das **in der Oberfläche**: Einrichtung → Kameras → *Bild einstellen*.
Werte speichern, dann *Aufnahme anfordern*; der Node holt beides binnen einer Minute ab.

Wer den Bereich erst eingrenzen will, misst ihn auf dem Pi — bei fester Belichtung ist die
JPEG-Grösse ein brauchbares Schärfemass:

```bash
sudo systemctl stop motherplant-camera-edge
mkdir -p /tmp/fokus && rm -f /tmp/fokus/*.jpg
for F in $(seq 0 20 240); do
  v4l2-ctl -d /dev/video0 --set-ctrl=focus_automatic_continuous=0,focus_absolute=$F
  sleep 1
  v4l2-ctl -d /dev/video0 --set-fmt-video=width=1920,height=1080,pixelformat=MJPG \
    --stream-mmap=3 --stream-skip=20 --stream-count=1 --stream-to=/tmp/fokus/f$F.jpg
  printf 'focus %3d → %8d Byte\n' "$F" "$(stat -c%s /tmp/fokus/f$F.jpg)"
done
sudo systemctl start motherplant-camera-edge
```

**Den Dienst danach wieder starten, unbedingt.** Bleibt er gestoppt, nimmt der Pi nichts
mehr auf — und die Anlage meldet ihn trotzdem als `online`, weil der Heartbeat ein
eigener Weg ist. In einer SSH-Sitzung gehört das in ein Skript mit
`trap '... systemctl start ...' EXIT`, sonst hinterlässt ein Verbindungsabbruch genau
diesen Zustand.

Der Sweep dient nur der Eingrenzung. **Entschieden wird am Bild**, nicht an der Dateigrösse.

### 13.6 Prüfen, dass der Weg wirklich steht

Auf der **Anlage**, nicht auf dem Pi:

```bash
sudo grep -h "ingest/cameras" /var/log/nginx/access.log | tail -5
```

Erwartet: `POST …/images` mit `201` und, seit WP-233, `GET …/config` mit `200` im
Minutentakt.

**Das Log des Backend-Containers ist hier nicht die verlässliche Quelle.** Am 2026-09-07
hat es stundenlang gar nichts geschrieben, während die Anlage einwandfrei antwortete —
`docker logs` war leer, obwohl Bilder ankamen. Ein leeres Backend-Log ist kein Beweis.

Fehlt der `…/config`-Abruf, läuft auf dem Pi eine Fassung ohne WP-233:

```bash
ls /opt/motherplant-camera-edge/venv/lib/python3*/site-packages/motherplant_edge/fernkonfig.py
```

### 13.7 Aktualisieren

**Braucht einen Weg zu GitHub, der über den einmaligen Klon in 13.3 hinaus hält.** Ein
per HTTPS geklonter Pi ohne hinterlegten Zugang kann `git fetch` später nicht mehr
ausführen (`fatal: could not read Username`) — am 2026-09-10 an einem Pi gefunden, der
seit Monaten nicht mehr aktualisiert worden war, genau darum. Ein **Deploy Key**
(read-only, pro Pi ein eigener) behebt das dauerhaft:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_motherplant_deploy -N "" -C "<pi-name>-deploy"
cat ~/.ssh/id_ed25519_motherplant_deploy.pub   # bei GitHub eintragen: Settings → Deploy keys,
                                               # "Allow write access" NICHT setzen
```

Danach den öffentlichen Schlüssel unter `github.com/<org>/motherplant.io` → **Settings →
Deploy keys → Add deploy key** hinterlegen, und die Fernverzweigung einmalig auf diesen
Schlüssel umstellen:

```bash
git remote set-url origin git@github.com:<org>/motherplant.io.git
# oder, falls ein Host-Alias mit eigenem IdentityFile in ~/.ssh/config eingetragen ist:
git remote set-url origin git@<alias>:<org>/motherplant.io.git
```

```bash
cd ~/motherplant.io
git status --short          # eigene Änderungen? Erst klären, nichts wegwerfen.
git fetch origin main
git merge --ff-only origin/main
git log --oneline -1        # steht hier der erwartete Commit?
sudo edge/camera-node/scripts/install.sh
```

**`--ff-only` ist Absicht:** gibt es auf dem Pi eigene Commits, bricht es ab, statt zu
mergen.

**Und die Zeile mit `git log` ist der eigentliche Punkt.** Der Installer nennt seine
Quelle nicht und meldet „Fertig", auch wenn er einen ein Jahr alten Stand ausgerollt hat.
Ohne diese Prüfung sieht ein Update, das nichts getan hat, wie ein erfolgreiches aus —
dieselbe Falle wie WP-229. Dass der Installer das selbst sagen muss, steht in WP-236.

### 13.8 Wenn etwas klemmt

| Symptom | Ursache |
|---|---|
| `command not found` bei `sudo motherplant-camera-edge` | Kein Befehl im `PATH`; absoluten Pfad benutzen (13.4) |
| `Cannot open device /dev/video0` | Pfad mit Leerzeichen/Tabulator aus `--list-devices` übernommen, oder der Dienst hält die Kamera — erst `systemctl stop` |
| Kamera „nicht gefunden", steckt aber | `device_key` passt nicht mehr; mit `--cameras` neu ablesen |
| `401` beim Upload | Token falsch oder nicht gesetzt |
| `403` beim Upload | Die Kamera gehört einem anderen Node (§16) |
| `404` beim Upload | Kamera-ID gibt es in der Anlage nicht |
| Node „online", aber keine Bilder | Dienst gestoppt — der Heartbeat ist ein eigener Weg |
| Bild unscharf nach einem Neustart | Fokus stand nur lokal und wurde nicht angewandt; Werte in der Oberfläche pflegen (13.5) |

Journal des Dienstes:

```bash
journalctl -u motherplant-camera-edge -n 50 --no-pager
```

### 13.9 Was dieser Weg noch nicht kann

* **Kein SSH-freier Einstieg.** Checkout, YAML und Token von Hand — WP-236.
* **Der Installer prüft seine eigene Quelle nicht** (13.7).
* **Die Auflösung ist nur in der Datei einstellbar**, nicht in der Oberfläche: die Anlage
  weiss nicht, welche Modi die Kamera kann — WP-234.
* **Keine Aktualisierung aus der Ferne.** Ein ausgelieferter Pi bekommt nie neue Software;
  der ESP32 hat dafür OTA, der Pi nicht — WP-236.

## 14. KI-Agenten anbinden (MCP)

Jede Instanz hat einen **MCP-Server** unter `/mcp` und, für die Anmeldung von Clients, OAuth-Endpunkte
unter `/oauth/…`. Entscheidungen und Grenzen: [`adr/0037-mcp-server-je-instanz.md`](adr/0037-mcp-server-je-instanz.md),
[`adr/0038-agenten-zusammenarbeit.md`](adr/0038-agenten-zusammenarbeit.md); das Gesamtbild:
[`AGENTEN_KONZEPT.md`](AGENTEN_KONZEPT.md). Es gibt **keinen zentralen** MCP-Server: wer mehrere Instanzen hat,
trägt mehrere Einträge in seinen Client ein.

MCP ist in jedem Plan enthalten (Free und Pro). `MOTHERPLANT_MCP_ENABLED=false` in der `.env` schaltet
`/mcp` und `/oauth/…` ab; Standard ist `true`.

### 14.1 Lokal oder gehostet — was geht wo

| | **Lokal (Form A, Hub im eigenen Netz)** | **Gehostet (Form B, öffentliche Adresse mit HTTPS)** |
|---|---|---|
| `/mcp` vorhanden | ja: `http://<hub>:8000/mcp` (Backend-Port, standardmäßig nur auf `127.0.0.1`) | ja: `https://<name>/mcp` über den nginx der Instanz |
| Anbindung mit festem Token (Claude Desktop über `mcp-remote`, Claude Code) | ja, im Heimnetz, über SSH-Tunnel oder einen freigegebenen Port | ja |
| **OAuth, Connector-Dialog, ChatGPT** | **nur mit einer öffentlich erreichbaren HTTPS-Adresse** (eigene Domain, Reverse Proxy oder Tunnel); ein Hub ohne sie kann das nicht | ja |
| Geräte schalten über den Agenten | ja, über denselben Weg wie die Oberfläche (Safety Policy und Gateway greifen) | **nein**: Form B hat keinen Schaltpfad (ADR-0025) |
| Sicherheitsgrenzen, Autonomie-Level | für Agenten gesperrt, nur als Vorschlag | dasselbe |

**Voraussetzung auf jeder Instanz:** ein Benutzerkonto. Mit `MOTHERPLANT_REQUIRE_AUTH=false` gibt es keine
Anmeldepflicht, MCP verlangt trotzdem immer einen Token. Dann meldet man sich einmal über die API an und legt
den Token an:

```bash
curl -c jar -X POST http://<hub>:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"name":"<benutzer>","password":"<passwort>"}'
curl -b jar -X POST http://<hub>:8000/api/v1/auth/tokens -H 'Content-Type: application/json' \
  -d '{"name":"claude","scope":"read"}'
```

### 14.2 Anmelden: OAuth (empfohlen, wo erreichbar) oder fester Token

**OAuth (Connector-Dialog in Claude Desktop, ChatGPT Developer Mode):** als Server-Adresse
`https://<name>/mcp` eintragen. Der Client öffnet die Anmeldeseite der Instanz; dort meldet man sich mit seinem
normalen AutoFlower-Zugang an und wählt den Umfang (`nur lesen` ist vorausgewählt). Der Zugang gilt eine Stunde und
wird vom Client selbst erneuert; der Widerruf geschieht unter Einstellungen → System → Agenten-Zugang.

**Fester Token:** Einstellungen → System → **Agenten-Zugang (MCP)**, Token anlegen (wird nur einmal gezeigt),
im Client als `Authorization: Bearer afl_…` eintragen. Beispiel Claude Code:

```bash
claude mcp add --transport http autoflower https://<name>/mcp --header "Authorization: Bearer afl_…"
```

Claude Desktop über die Konfigurationsdatei (Brücke `mcp-remote`, benötigt Node.js):

```json
"autoflower": {
  "command": "npx",
  "args": ["-y", "mcp-remote", "https://<name>/mcp", "--header", "Authorization: Bearer afl_…"]
}
```

### 14.3 Was der Agent bekommt

- **Aufgaben-Werkzeuge:** `grow_status`, `grow_report`, `grow_history`, `grow_diagnose`, `setup_checklist`,
  `propose_change`. Status und Report liefern auf Wunsch (`format: "markdown"`) einen fertig lesbaren Bericht; jedes
  Ergebnis enthält zusätzlich die strukturierten Daten.
- **Playbooks** (Deutsch und Englisch): `rules`, `status`, `history`, `diagnose`, `setup`, als MCP-Prompt, MCP-Resource
  und über das Werkzeug `playbook_get` (ChatGPT nutzt nach unserem Kenntnisstand nur Werkzeuge).
- **Allgemeine Werkzeuge** für alles andere: `api_search`, `api_describe`, `api_read`, `api_write` (mit Pflichtgrund).
  Die Liste der Endpunkte kommt zur Laufzeit aus dem OpenAPI-Schema der Instanz.

Die Rechte sind die der **Rolle des Besitzers**; der Umfang des Tokens kann sie nur einschränken.

### 14.4 Was ein Agent nie darf

Unabhängig von Rolle und Umfang: Sicherheitsgrenzen und Autonomie-Level ändern (auch über AI-Modus und
Betriebsart), Benutzer, Passwörter und Tokens verwalten, Backups wiederherstellen, Firmware ablegen oder flashen
(`AGENT_BLOCKED` in `backend/api/auth_guard.py`). Stattdessen legt er mit `propose_change` einen **Vorschlag** an:
er wirkt nichts, bis ein `admin` ihn unter Einstellungen → System → **Vorschläge von Agenten** freigibt.
Der Fail-Safe-Aufruf bleibt erlaubt.

**Nachvollziehbar:** jede Änderung über `api_write` steht im Audit Log als Akteur `agent` / `mcp:<Token-Name>`, mit dem
Grund des Agenten und dem Body (Felder mit `pass`, `token`, `secret`, `key` geschwärzt); jede Freigabe eines
Vorschlags als Eintrag des freigebenden Benutzers.

**Prompt-Injection:** Notizen, Namen und Alarmtexte aus der Anlage landen im Kontext des Agenten. Deshalb ist
`nur lesen` der Standard, und der Client sollte `api_write` bestätigen lassen (`destructiveHint`).

### 14.5 Cloud-Proxy

Die nginx-Vorlagen (`docker/proxy/`, `docker/nginx/`) reichen genau `/mcp`, `/oauth/authorize|token|register` und
`/.well-known/oauth-protected-resource|authorization-server` direkt ans Backend (ohne Puffer, mit den Rate-Limits
des jeweiligen `server`-Blocks). Auf einem Host-nginx (wie bei `seed.autoflower.io`) steht derselbe Block in
`/etc/nginx/sites-available/<name>`; nach dem Eintragen `nginx -t` und `systemctl reload nginx`.
