#!/usr/bin/env bash
# Datenbank-Backup zu Google Drive (WP-462, Benutzerauftrag: Notfall-Kopie ausser Haus).
#
# Nutzt scripts/backup.sh --no-media --no-verify (siehe dort, warum --no-media
# --no-verify erzwingt) fuer ein kleines, verschluesseltes, reines Datenbank-Backup —
# **keine Bilder**. Danach Upload mit `rclone` zu einem vorher eingerichteten
# Google-Drive-Remote und Aufraeumen alter Kopien dort.
#
# Voraussetzung: `rclone config` einmalig auf diesem Host mit einem Remote fuer
# Google Drive eingerichtet (siehe docs/BETRIEB.md Abschnitt 7.3). Name per
# GDRIVE_REMOTE (Vorgabe: "gdrive").
#
# Voraussetzung: Verschluesselung konfiguriert (MOTHERPLANT_BACKUP_GPG_RECIPIENT
# oder _PASSPHRASE) — scripts/backup.sh verschluesselt automatisch, wenn eingerichtet;
# ohne Verschluesselung bricht dieses Skript ab, weil ein Backup, das das Haus
# verlaesst, verschluesselt sein muss (dieselbe Regel wie beim S3-Ziel,
# core/backup_remote.py).
#
#   scripts/backup_gdrive.sh
#   GDRIVE_REMOTE=mein-remote GDRIVE_ORDNER=motherplant GDRIVE_KEEP=14 scripts/backup_gdrive.sh
set -euo pipefail
cd "$(dirname "$0")/.."

GDRIVE_REMOTE="${GDRIVE_REMOTE:-gdrive}"
GDRIVE_ORDNER="${GDRIVE_ORDNER:-motherplant-backups}"
GDRIVE_KEEP="${GDRIVE_KEEP:-14}"
BACKUP_DIR="${BACKUP_DIR:-/backups}"

if ! command -v rclone >/dev/null 2>&1; then
  echo "rclone ist nicht installiert. Einrichtung: docs/BETRIEB.md Abschnitt 7.3." >&2
  exit 1
fi

if ! rclone listremotes | grep -qx "${GDRIVE_REMOTE}:"; then
  echo "Kein rclone-Remote '${GDRIVE_REMOTE}' konfiguriert. 'rclone config' zuerst" >&2
  echo "ausfuehren (docs/BETRIEB.md Abschnitt 7.3)." >&2
  exit 1
fi

printf '\033[1m── Datenbank-Backup ohne Bilder\033[0m\n'
VOR="$(find "$BACKUP_DIR" -maxdepth 1 -mindepth 1 2>/dev/null | sort)"
scripts/backup.sh --no-media --no-verify
NACH="$(find "$BACKUP_DIR" -maxdepth 1 -mindepth 1 2>/dev/null | sort)"

# Das neu entstandene Element ist entweder ein Verzeichnis (unverschluesselt, keine
# Verschluesselung konfiguriert) oder eine .tar.gpg-Datei daneben (encrypt.py loescht
# das Klartext-Verzeichnis nach dem Verschluesseln, core/encryption.py).
NEU="$(comm -13 <(echo "$VOR") <(echo "$NACH") | head -1)"
if [[ -z "$NEU" ]]; then
  echo "Kein neues Backup gefunden — scripts/backup.sh ist vermutlich fehlgeschlagen." >&2
  exit 1
fi

if [[ -d "$NEU" ]]; then
  echo "Backup ist unverschluesselt (${NEU}). Ein Backup, das nach Google Drive geht, muss" >&2
  echo "verschluesselt sein — MOTHERPLANT_BACKUP_GPG_RECIPIENT oder _PASSPHRASE setzen." >&2
  exit 1
fi

MANIFEST="${NEU%.tar.gpg}.manifest.json"
printf '\n\033[1m── Hochladen zu %s:%s\033[0m\n' "$GDRIVE_REMOTE" "$GDRIVE_ORDNER"
rclone copy "$NEU" "${GDRIVE_REMOTE}:${GDRIVE_ORDNER}/" --progress
[[ -f "$MANIFEST" ]] && rclone copy "$MANIFEST" "${GDRIVE_REMOTE}:${GDRIVE_ORDNER}/" --progress

printf '\n\033[1m── Alte Kopien aufraeumen (behalte %s)\033[0m\n' "$GDRIVE_KEEP"
ALT="$(rclone lsf "${GDRIVE_REMOTE}:${GDRIVE_ORDNER}/" --files-only | grep '\.tar\.gpg$' | sort | head -n "-${GDRIVE_KEEP}" || true)"
for DATEI in $ALT; do
  echo "Loesche ${DATEI} und zugehoeriges Manifest"
  rclone delete "${GDRIVE_REMOTE}:${GDRIVE_ORDNER}/${DATEI}"
  rclone delete "${GDRIVE_REMOTE}:${GDRIVE_ORDNER}/${DATEI%.tar.gpg}.manifest.json" 2>/dev/null || true
done

printf '\n\033[32mFertig: %s bei Google Drive.\033[0m\n' "$(basename "$NEU")"
