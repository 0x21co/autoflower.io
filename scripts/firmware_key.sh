#!/usr/bin/env bash
# Erzeugt das Schlüsselpaar für signierte Firmware-Updates (Spec §59, WP-039b, ADR-0018).
#
# **Ein eigenes Schlüsselpaar, keine Wiederverwendung der TLS-CA aus scripts/certs.sh.**
# Die CA beglaubigt, mit welchem Server ein Client spricht — hier geht es darum, ob eine
# Firmware-Datei tatsächlich vom Hub-Betreiber stammt, unabhängig vom Transportweg. Zwei
# verschiedene Fragen, zwei verschiedene Schlüssel; ein gemeinsamer Schlüssel hätte
# bedeutet, dass ein TLS-Zertifikatswechsel plötzlich auch alte Firmware-Signaturen
# entwertet.
#
#   scripts/firmware_key.sh
#
# Ergebnis in certs/ (per .gitignore ausgeschlossen — ein privater Schlüssel im
# Repository wäre ein Verstoß gegen §58, genau wie bei der TLS-CA):
#
#   firmware-signing.key   Bleibt auf dem Hub. Wer ihn hat, kann Firmware signieren, die
#                           jeder Node dieser Anlage annimmt.
#   firmware-signing.pub   Öffentlicher Schlüssel — gehört in jeden Node dieser Anlage
#                           (seriell: SET ota.public_key <hex>, SAVE; als Vorbelegung
#                           GM_FIRMWARE_PUBLIC_KEY_HEX in node_config.h.example) und darf
#                           öffentlich bekannt sein.
set -euo pipefail
cd "$(dirname "$0")/.."

CERT_DIR="${CERT_DIR:-certs}"
mkdir -p "$CERT_DIR"
cd "$CERT_DIR"

if [[ -f firmware-signing.key ]]; then
  echo "firmware-signing.key vorhanden — wird weiterbenutzt (Nodes behalten ihr Vertrauen)."
else
  echo "── Schlüsselpaar erzeugen (ECDSA, P-256/prime256v1)"
  openssl ecparam -name prime256v1 -genkey -noout -out firmware-signing.key
  chmod 0600 firmware-signing.key
fi

openssl ec -in firmware-signing.key -pubout -out firmware-signing.pub 2>/dev/null

echo
echo "Privater Schlüssel: $CERT_DIR/firmware-signing.key — bleibt auf dem Hub."
echo "Öffentlicher Schlüssel: $CERT_DIR/firmware-signing.pub"
echo
echo "Für die Nodes den rohen Punkt abrufen (danach je Node: SET ota.public_key <hex>, SAVE):"
echo "  curl localhost:8000/api/v1/firmware/signing-key"
