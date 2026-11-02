#!/usr/bin/env bash
# Live-Update: bringt den Live-Server auf den Stand von origin/main.
#
#   scripts/deploy.sh          # prueft Voraussetzungen, fragt nach, deployt
#   scripts/deploy.sh --check  # nur pruefen und zeigen, was kaeme (update.sh --check)
#
# Es gibt keinen eigenen Deploy-Mechanismus: der Live-Server ist ein normaler Checkout
# unter /home/<user>/motherplant.io auf <user>@<cloud-host>, und `scripts/update.sh` dort (OHNE --cloud —
# das waere das Kundeninstanz-Multi-Tenant-Modell, hier laeuft nur eine einzelne Anlage,
# Compose-Projekt "motherplant") holt, baut und startet den Stack neu und prueft danach
# HTTP (docs/BETRIEB.md 8.3). Dieses Skript ruft nur genau das per SSH auf und bricht bei
# jedem Fehler ab (Exit-Code wird durchgereicht).
#
# Unter /opt/motherplant liegt noch ein alter Checkout. Der laufende Compose-Stack
# stammt laut Container-Label aus /home/<user>/motherplant.io/docker (2026-09-29).
# Vor jedem Update pruefen wir dieses Label, damit kein anderer Checkout getroffen wird.
#
# Konfiguration (siehe DEPLOY.md): DEPLOY_HOST, DEPLOY_DIR (Pfad des Checkouts auf dem Server).
# Rollback: Fehlerhaften Commit auf main mit `git revert` zuruecknehmen, pushen, erneut
# deployen. (update.sh scheitert an Detached HEAD — kein `git checkout <hash>` auf Live.)
set -euo pipefail
cd "$(dirname "$0")/.."

DEPLOY_HOST="${DEPLOY_HOST:?DEPLOY_HOST setzen, z. B. user@host}"
DEPLOY_DIR="${DEPLOY_DIR:?DEPLOY_DIR setzen (Pfad des laufenden Checkouts auf dem Server)}"
MODE="${1:-}"

[ "$MODE" = "" ] || [ "$MODE" = "--check" ] || { echo "Nutzung: $0 [--check]" >&2; exit 1; }

[ "$(git rev-parse --abbrev-ref HEAD)" = "main" ] || { echo "FEHLER: nur von main deployen." >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "FEHLER: uncommittete Aenderungen — erst committen." >&2; exit 1; }
git fetch origin main --quiet
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "FEHLER: main und origin/main unterscheiden sich — erst pushen/pullen." >&2; exit 1; }

echo "Commit: $(git log -1 --format='%h %s')"
echo "Ziel:   $DEPLOY_HOST:$DEPLOY_DIR"
ssh -n -o ConnectTimeout=5 "$DEPLOY_HOST" true || { echo "FEHLER: $DEPLOY_HOST nicht erreichbar." >&2; exit 1; }
running_compose_dir=$(ssh "$DEPLOY_HOST" \
  "docker inspect motherplant-backend-1 --format='{{index .Config.Labels \"com.docker.compose.project.working_dir\"}}'") || {
  echo "FEHLER: laufender Backend-Container nicht ermittelbar." >&2
  exit 1
}
[ "$running_compose_dir" = "$DEPLOY_DIR/docker" ] || {
  echo "FEHLER: laufender Stack liegt unter $running_compose_dir, nicht $DEPLOY_DIR/docker." >&2
  exit 1
}

if [ "$MODE" = "--check" ]; then
  ssh "$DEPLOY_HOST" "cd '$DEPLOY_DIR' && sudo bash scripts/update.sh --check"
  exit $?
fi

read -r -p "Live-Server aktualisieren? [j/N] " antwort
[ "$antwort" = "j" ] || { echo "Abgebrochen."; exit 1; }

ssh "$DEPLOY_HOST" "cd '$DEPLOY_DIR' && sudo bash scripts/update.sh"
echo "Deployment abgeschlossen. In docs/CHANGELOG.md vermerken: deployed $(git rev-parse --short HEAD)."
