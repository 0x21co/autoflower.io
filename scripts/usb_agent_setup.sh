#!/usr/bin/env bash
# Richtet den USB-Dienst auf einer **bestehenden** lokalen Anlage ein (WP-463b).
#
# Bei einer Neuinstallation macht das `scripts/install.sh` mit. Hier fuer den Nachruest-Fall:
#
#   sudo bash scripts/usb_agent_setup.sh
#
# Danach erscheint in der Oberflaeche unter Mehr → System → Backup die USB-Verwaltung.
# Der Compose-Stack muss neu erzeugt werden, damit der Container die beiden Ordner sieht:
#   docker compose -p motherplant ... up -d --force-recreate backend
# (`scripts/update.sh` macht das ohnehin beim naechsten Update.)
set -euo pipefail
[[ "$(id -u)" == 0 ]] || { echo "Bitte mit sudo ausfuehren." >&2; exit 1; }
ZIEL="$(cd "$(dirname "$0")/.." && pwd)"
source "${ZIEL}/scripts/lib/systemd_unit.sh"
motherplant_usb_agent_einrichten "${ZIEL}"
echo "motherplant-usb-agent.service eingerichtet und aktiviert."
systemctl --no-pager --lines=5 status motherplant-usb-agent.service || true
