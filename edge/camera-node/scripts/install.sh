#!/usr/bin/env bash
# Installiert den Camera Edge Node auf einem Raspberry Pi (CAMERA_EDGE_NODE.md §19, §25).
#
#   sudo edge/camera-node/scripts/install.sh
#
# Kann beliebig oft laufen: eine bestehende Konfiguration und ein bestehender Token
# werden **nie** ueberschrieben, und der Dienst wird nur neu gestartet, wenn er schon
# lief. Damit ist dasselbe Skript auch das Update (§25: „Update manuell ueber
# Installer/Paket").
#
# **Kein Container**, anders als beim Backend (ADR-0006): der Dienst braucht das
# Videogeraet des Hosts und seine `video`-Gruppe. Ein Container darum herum kostete
# Speicher und machte `--device`-Handarbeit noetig — genau das, was die stabile
# Kameraerkennung (§8) vermeiden soll.
set -euo pipefail

DIENST=motherplant-camera-edge
BENUTZER=motherplant-edge
ZIEL=/opt/${DIENST}
ETC=/etc/${DIENST}
STATE=/var/lib/${DIENST}

hier="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
paket="$(dirname "$hier")"        # edge/camera-node
wurzel="$(dirname "$(dirname "$paket")")"  # Wurzel des Repositories
kern="${wurzel}/libs/motherplant-camera"

titel() { printf '\n\033[1m── %s\033[0m\n' "$1"; }

if [[ "${EUID}" -ne 0 ]]; then
  echo "Bitte mit sudo starten: sudo ${BASH_SOURCE[0]}" >&2
  exit 1
fi
if [[ ! -d "$kern" ]]; then
  echo "Der gemeinsame Kern fehlt: ${kern}" >&2
  echo "Das Skript will aus einem vollstaendigen Checkout des Repositories laufen." >&2
  exit 1
fi

# ── Systempakete ────────────────────────────────────────────────────────────────
#
# §19 nennt v4l-utils, ca-certificates und python3. Dazu `python3-yaml` und
# `python3-setuptools` **als Systempakete**: damit braucht die Installation kein pip
# gegen PyPI und keinen Compiler (§25), und auf Raspberry Pi OS Lite ist beides ohnehin
# schneller aus dem Paketindex.
titel "Systempakete"
export DEBIAN_FRONTEND=noninteractive
apt-get install -y -q \
  v4l-utils ca-certificates python3 python3-venv python3-yaml python3-setuptools

# ── Benutzer ────────────────────────────────────────────────────────────────────
#
# Ein eigener Systembenutzer ohne Anmeldung (§19, §24: „laeuft als eigener
# unprivilegierter Benutzer", „kein Root-Betrieb im Normalfall").
titel "Benutzer ${BENUTZER}"
if id "$BENUTZER" >/dev/null 2>&1; then
  echo "gibt es schon"
else
  useradd --system --no-create-home --shell /usr/sbin/nologin "$BENUTZER"
  echo "angelegt"
fi
# `video` ist die Gruppe, die /dev/video* lesen und schreiben darf — ohne sie kein Bild.
usermod -aG video "$BENUTZER"

# ── Verzeichnisse ───────────────────────────────────────────────────────────────
titel "Verzeichnisse"
install -d -m 0755 -o root -g root "$ETC"
install -d -m 0750 -o "$BENUTZER" -g "$BENUTZER" "$STATE" "$STATE/spool" "$STATE/state"
echo "$ETC, $STATE"

# ── Das Programm ────────────────────────────────────────────────────────────────
#
# `--system-site-packages`, damit das PyYAML aus dem Systempaket sichtbar ist;
# `--no-deps --no-build-isolation`, damit die Installation ohne Netz und ohne Compiler
# durchlaeuft.
titel "Programm nach ${ZIEL}"
python3 -m venv --system-site-packages "${ZIEL}/venv"

# **Gebaut wird aus einer Kopie, nicht im Checkout.** setuptools legt `build/` und
# `*.egg-info/` neben der `pyproject.toml` ab — hier als Root, weil der Installer mit
# `sudo` laeuft. Diese Ordner bleiben liegen, und der naechste Aufruf ohne `sudo`
# (`pytest`, `pip install -e`) scheitert dann an ihnen mit „Cannot update time stamp of
# directory". Ein Checkout, den man einmal installiert hat, waere fuer die Entwicklung
# unbrauchbar — auf dem Pi ist das derselbe Ordner.
bau="$(mktemp -d)"
# shellcheck disable=SC2064  # der Pfad soll jetzt aufgeloest werden, nicht beim Beenden
trap "rm -rf '${bau}'" EXIT
cp -r "$kern" "${bau}/kern"
cp -r "$paket" "${bau}/paket"
rm -rf "${bau}/kern/build" "${bau}/kern"/*.egg-info \
       "${bau}/paket/build" "${bau}/paket"/*.egg-info
"${ZIEL}/venv/bin/pip" install --quiet --upgrade --no-deps --no-build-isolation \
  "${bau}/kern" "${bau}/paket"
"${ZIEL}/venv/bin/${DIENST}" --version

# ── Konfiguration ───────────────────────────────────────────────────────────────
titel "Konfiguration"
if [[ -f "${ETC}/config.yaml" ]]; then
  echo "${ETC}/config.yaml bleibt unberuehrt"
else
  install -m 0644 -o root -g root "${paket}/config.example.yaml" "${ETC}/config.yaml"
  echo "${ETC}/config.yaml angelegt — **muss noch angepasst werden**"
fi

# Der Token: eine leere Datei mit 0600, falls noch keine da ist. Angelegt und nicht
# offen gelassen, damit `--check` einen klaren Fehler nennt („ist leer") statt einen
# Pfadfehler.
if [[ -f "${ETC}/node-token" ]]; then
  echo "${ETC}/node-token bleibt unberuehrt"
else
  install -m 0600 -o "$BENUTZER" -g "$BENUTZER" /dev/null "${ETC}/node-token"
  echo "${ETC}/node-token angelegt (leer)"
fi
# Auch bei einer bestehenden Datei: §24 verlangt 0600, und ein zu offener Token laesst
# den Dienst beim Start abbrechen.
chmod 0600 "${ETC}/node-token"
chown "${BENUTZER}:${BENUTZER}" "${ETC}/node-token"

# ── Der Dienst ──────────────────────────────────────────────────────────────────
titel "systemd"
lief=no
systemctl is-active --quiet "${DIENST}.service" && lief=yes
install -m 0644 -o root -g root "${paket}/systemd/${DIENST}.service" \
  "/etc/systemd/system/${DIENST}.service"
systemctl daemon-reload
systemctl enable --quiet "${DIENST}.service"
if [[ "$lief" == yes ]]; then
  systemctl restart "${DIENST}.service"
  echo "neu gestartet"
else
  echo "eingerichtet, noch nicht gestartet"
fi

# ── Was jetzt zu tun ist ────────────────────────────────────────────────────────
cat <<ENDE

$(printf '\033[1m')Fertig.$(printf '\033[0m')

Noch offen (§18 Phase 1 — in AutoFlower anlegen: Node, Node-Token, Kamera,
Zuordnung Kamera -> Node):

  1. Kamera-Kennung ablesen:
       ${ZIEL}/venv/bin/${DIENST} --cameras

  2. ${ETC}/config.yaml anpassen — cloud.url, cloud.node_id, camera.id,
     camera.device_key.

  3. Token eintragen (er darf nirgends sonst stehen):
       sudo install -m 0600 -o ${BENUTZER} -g ${BENUTZER} /dev/stdin ${ETC}/node-token

  4. Pruefen, ohne aufzunehmen:
       sudo -u ${BENUTZER} ${ZIEL}/venv/bin/${DIENST} --check

  5. Ein Testbild und ein Upload:
       sudo -u ${BENUTZER} ${ZIEL}/venv/bin/${DIENST} --once

  6. Starten und zusehen:
       sudo systemctl start ${DIENST}
       journalctl -u ${DIENST} -f

ENDE
