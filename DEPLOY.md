# Deployment

Diese Datei ist der kurze Einstieg. Die vollständige, geprüfte Anleitung steht in
[`docs/BETRIEB.md`](docs/BETRIEB.md): Voraussetzungen, Installation, Backups, Updates,
Rollback und Wiederherstellung.

## Installieren

Eine einzelne lokale Anlage (Hub) auf einem Linux-Rechner mit Docker:

```bash
git clone https://github.com/0x21co/autoflower.io.git
cd autoflower.io
sudo bash scripts/install.sh
```

Der Installer legt die `.env` an und startet den Stack mit dem Produktions-Overlay
(`docker/docker-compose.yml` + `docker/docker-compose.prod.yml`). Einzelheiten, Optionen
und die Wahl der Betriebsform: `docs/BETRIEB.md`, Abschnitt 2.

Zum Ausprobieren ohne Hardware reicht der Simulationsmodus (`MOTHERPLANT_MODE=SIMULATION`,
Vorgabe in `.env.example`).

## Aktualisieren

Auf dem Server, im Checkout:

```bash
sudo bash scripts/update.sh --check   # zeigt nur, was kommen würde
sudo bash scripts/update.sh           # sichert die Datenbank, holt, baut, startet, prüft HTTP
```

Vor jedem Update ein Backup anlegen und prüfen (`docs/BETRIEB.md`, Abschnitt 7 und 8). Was
`update.sh` genau tut und wo seine Grenzen liegen, steht in Abschnitt 8.3.

## Von einem anderen Rechner aus: `scripts/deploy.sh`

`deploy.sh` ruft `update.sh` per SSH auf dem Server auf. Es prüft vorher, dass du auf
`main` bist, nichts uncommittet ist, `main` mit `origin/main` übereinstimmt und der laufende
Stack aus dem angegebenen Verzeichnis stammt. Ziel und Verzeichnis kommen aus der Umgebung,
es gibt keine Vorgabe:

```bash
export DEPLOY_HOST=benutzer@server
export DEPLOY_DIR=/pfad/zum/checkout
scripts/deploy.sh --check   # nur prüfen
scripts/deploy.sh           # fragt nach und deployt
```

## Rollback

Einen fehlerhaften Commit auf `main` mit `git revert` zurücknehmen, pushen und erneut
deployen. `update.sh` scheitert an einem losgelösten HEAD, es gibt also kein
`git checkout <hash>` auf dem Server. Wiederherstellung aus Sicherungen:
`docs/BETRIEB.md`, Abschnitte 9 und 10.

## Mehrere Instanzen (Cloud)

Der Betrieb mehrerer getrennter Instanzen auf einem Host (`scripts/instance.sh`, Overlay
`docker/docker-compose.instance.yml`) ist in `docs/BETRIEB.md`, Abschnitt 5, und
`docs/CLOUD.md` beschrieben.
