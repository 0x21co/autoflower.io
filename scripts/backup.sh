#!/usr/bin/env bash
# Backup erstellen und **durch Zurueckspielen pruefen** (Spec §65, ADR-0012, WP-037a).
#
# Ein Backup gilt erst als Backup, wenn es zurueckgespielt wurde. Dieses Skript macht
# beides in einem Lauf:
#
#   1. Daten und Bilder nach BACKUP_DIR schreiben
#   2. Pruefsummen gegen das Manifest pruefen (billig, faengt kaputte Dateien)
#   3. in eine Wegwerf-Datenbank migrieren, laden, Zeilen vergleichen, Bilder pruefen
#
# Schritt 3 ist der Grund, warum dieses Skript existiert. Ohne ihn ist ein Backup eine
# Vermutung — und man merkt es in dem Moment, in dem man es braucht.
#
#   scripts/backup.sh                  Backup nach BACKUP_DIR/<zeitstempel>
#   scripts/backup.sh --no-verify      nur schreiben (schneller, ungeprueft)
#   scripts/backup.sh --no-media       ohne Bilder, nur Datenbanktabellen (WP-462, fuer
#                                       scripts/backup_gdrive.sh)
#   BACKUP_DIR=/mnt/nas scripts/backup.sh
#
# **Ist eine Verschluesselung konfiguriert** (MOTHERPLANT_BACKUP_GPG_RECIPIENT oder
# _PASSPHRASE, WP-037c1), laeuft sie als **letzter** Schritt: schreiben, pruefen — und die
# Pruefung braucht die Klartextdateien —, dann verschluesseln und das Klartext-Verzeichnis
# entfernen.
#
# **Von Hand braucht man das nur zum Pruefen.** Die Anlage sichert sich seit WP-037b
# selbst (alle MOTHERPLANT_BACKUP_INTERVAL_H Stunden, MOTHERPLANT_BACKUP_KEEP behalten), und
# `GET /health` nennt das Alter des letzten Backups. Was der Zeitplan **nicht** macht, ist
# das Zurueckspielen — das kostet eine Wegwerf-Datenbank und gehoert dorthin, wo jemand
# zusieht. Also hierher.
set -euo pipefail
cd "$(dirname "$0")/.."

# **Welche Anlage gesichert wird** (WP-187). Ohne Angabe die des Arbeitsverzeichnisses —
# so, wie dieses Skript seit WP-037a benutzt wird. Mit `MOTHERPLANT_INSTANZ=site-001` die
# Kundeninstanz dieses Namens.
#
# **Die `.env` muss mit.** Ohne sie faellt Compose auf die Vorgaben zurueck, das Backend
# versucht `motherplant`/`motherplant` gegen die Datenbank der Instanz und bekommt
# `asyncpg.InvalidPassword` — was wie ein Fehler im Code aussieht und keiner ist
# (dieselbe Falle wie bei den Worktrees, `docs/STATUS.md`).
INSTANZ="${MOTHERPLANT_INSTANZ:-}"
if [[ -n "${INSTANZ}" ]]; then
  [[ -f "instanzen/${INSTANZ}/.env" ]] || {
    echo "Keine Instanz '${INSTANZ}' — scripts/instance.sh liste zeigt, welche es gibt." >&2
    exit 1
  }
  # **Das Kanten-Overlay muss mit, genau wie in `instance.sh::compose_fuer()`.** Ohne es
  # berechnet Compose fuer denselben Projektnamen eine andere Soll-Konfiguration als der
  # laufende Stack — und ein `run --rm backend` weiter unten zieht dann `mqtt` als
  # Abhaengigkeit auf genau diese unvollstaendige Konfiguration nach, obwohl dieses Skript
  # den Broker gar nicht anfassen will. Am 2026-09-08 hat das site-001s mqtt-Container ohne
  # Kanten-Overlay neu erzeugt und in einen Absturz-Loop geschickt, mitten in einem
  # Backup-Lauf, der nur die Datenbank sichern sollte.
  EDGE_DATEI="instanzen/EDGE"
  [[ -f "${EDGE_DATEI}" ]] || {
    echo "Keine ${EDGE_DATEI} — welche Kante diese Maschine hat, muss vor einem" >&2
    echo "Instanz-Backup feststehen (siehe scripts/instance.sh::kante())." >&2
    exit 1
  }
  KANTE="$(cat "${EDGE_DATEI}")"
  COMPOSE=(docker compose -p "${INSTANZ}" --env-file "instanzen/${INSTANZ}/.env"
           -f docker/docker-compose.yml
           -f docker/docker-compose.prod.yml
           -f docker/docker-compose.instance.yml
           -f "docker/docker-compose.edge-${KANTE}.yml")
else
  COMPOSE=(docker compose -f docker/docker-compose.yml)
fi
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
TARGET="${BACKUP_DIR}/${STAMP}"
VERIFY=1
MEDIA=1
for ARG in "$@"; do
  case "$ARG" in
    --no-verify) VERIFY=0 ;;
    --no-media) MEDIA=0 ;;
    *)
      echo "Unbekannte Option: $ARG (erlaubt: --no-verify, --no-media)" >&2
      exit 1
      ;;
  esac
done
# **--no-media schliesst --no-verify ein.** `verify` prueft ueber die Bilddateien im
# Backup-Ordner, ob es zu jeder Bildzeile eine Datei gibt (Waisen-Pruefung, WP-028a) — ohne
# Bilder waere jede Bildzeile eine Waise, und die Pruefung wuerde etwas melden, das gar kein
# Fehler ist. Die Datenbank-Wiederherstellung selbst prueft `verify` trotzdem nicht — das
# uebernimmt der reguläre, vollstaendige Lauf.
if [[ "$MEDIA" == "0" ]]; then
  VERIFY=0
fi

if ! docker info >/dev/null 2>&1; then
  echo "Docker laeuft nicht. AutoFlower wird im Container entwickelt (ADR-0006)." >&2
  exit 1
fi

# **Ein eigener Wegwerf-Container, kein `exec` in den laufenden** (WP-126). Bis dahin
# stieg dieses Skript mit `docker compose exec` in den Backend-Container ein. Das ging
# jahrelang gut und scheiterte in dem Moment, in dem es darauf ankam: waehrend eines
# Updates, direkt nach `git pull`.
#
#   OCI runtime exec failed: current working directory is outside of container
#   mount namespace root -- possible container breakout detected
#
# Das Arbeitsverzeichnis des Containers ist im dev-Ziel ein Bind-Mount auf `backend/`.
# Schreibt jemand darin um, kann runc das Verzeichnis im Namespace nicht mehr aufloesen
# und verweigert den Einstieg. Die Meldung klingt nach einem Angriff und ist eine
# Buchhaltungsfrage.
#
# **Der Fehler war die Abhaengigkeit, nicht der Zufall.** Eine Sicherung soll gerade dann
# gelingen, wenn an der Anlage gearbeitet wird — sie an den langlebigen Container zu
# haengen macht sie vom unzuverlaessigsten Teil des Systems abhaengig. `run --rm` startet
# einen frischen Container aus demselben Image, mit denselben Volumes und einem sauberen
# Namespace; `scripts/check.sh` macht es seit jeher so.
RUN=("${COMPOSE[@]}" run --rm -T backend)

# **Reihenfolge: schreiben, pruefen, verschluesseln** (WP-037c1). Die Pruefung liest die
# Klartextdateien — andersherum waere sie wertlos, und ein verschluesseltes, beschaedigtes
# Backup faellt erst beim Restore auf.
DUMP_ARGS=(dump --target "$TARGET" --defer-encryption)
[[ "$MEDIA" == "0" ]] && DUMP_ARGS+=(--no-media)

printf '\033[1m── Backup nach %s\033[0m\n' "$TARGET"
"${RUN[@]}" python /app/scripts/backup_cli.py "${DUMP_ARGS[@]}"

printf '\n\033[1m── Dateien pruefen\033[0m\n'
"${RUN[@]}" python /app/scripts/backup_cli.py check --target "$TARGET"

if [[ "$VERIFY" == "1" ]]; then
  printf '\n\033[1m── Zurueckspielen in eine Wegwerf-Datenbank\033[0m\n'
  "${RUN[@]}" python /app/scripts/backup_cli.py verify --target "$TARGET"
else
  printf '\n\033[33mUngepruefft: --no-verify war gesetzt. Ein ungetestetes Backup ist keins.\033[0m\n'
fi

printf '\n\033[1m── Verschluesseln (falls konfiguriert)\033[0m\n'
"${RUN[@]}" python /app/scripts/backup_cli.py encrypt --target "$TARGET"
