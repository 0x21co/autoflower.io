#!/usr/bin/env bash
# Entfernt den Camera Edge Node (CAMERA_EDGE_NODE.md §19).
#
#   sudo edge/camera-node/scripts/uninstall.sh          Programm und Dienst
#   sudo edge/camera-node/scripts/uninstall.sh --alles  auch Konfiguration und Bilder
#
# **Ohne `--alles` bleiben Konfiguration, Token und die Warteschlange liegen.** Wer
# deinstalliert, will meist neu installieren — und noch nicht hochgeladene Aufnahmen sind
# Bilder, die es sonst nirgends gibt (§11.2: geloescht wird erst, wenn die Cloud
# bestaetigt hat). Sie ungefragt mitzunehmen waere ein Datenverlust auf Zuruf.
set -euo pipefail

DIENST=motherplant-camera-edge
BENUTZER=motherplant-edge
ZIEL=/opt/${DIENST}
ETC=/etc/${DIENST}
STATE=/var/lib/${DIENST}

alles=no
[[ "${1:-}" == "--alles" ]] && alles=yes

if [[ "${EUID}" -ne 0 ]]; then
  echo "Bitte mit sudo starten: sudo ${BASH_SOURCE[0]}" >&2
  exit 1
fi

systemctl disable --now "${DIENST}.service" 2>/dev/null || true
rm -f "/etc/systemd/system/${DIENST}.service"
systemctl daemon-reload
rm -rf "$ZIEL"
echo "Dienst und Programm entfernt."

if [[ "$alles" == yes ]]; then
  offen=0
  [[ -d "${STATE}/spool" ]] && offen=$(find "${STATE}/spool" -name '*.json' | wc -l)
  if [[ "$offen" -gt 0 ]]; then
    echo
    echo "**${offen} Aufnahmen sind noch nicht hochgeladen.** Sie werden jetzt geloescht;"
    echo "diese Bilder gibt es danach nirgends. Abbrechen mit Strg-C, 5 Sekunden:"
    sleep 5
  fi
  rm -rf "$ETC" "$STATE"
  userdel "$BENUTZER" 2>/dev/null || true
  echo "Konfiguration, Token, Warteschlange und Benutzer entfernt."
else
  echo
  echo "Behalten:"
  echo "  ${ETC}      Konfiguration und Token"
  echo "  ${STATE}    Warteschlange (noch nicht hochgeladene Aufnahmen)"
  echo "  Benutzer ${BENUTZER}"
  echo
  echo "Alles entfernen: sudo ${BASH_SOURCE[0]} --alles"
fi
