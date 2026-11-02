#!/usr/bin/env bash
# Den Firmware-Katalog einer Instanz fuellen (WP-186b, ADR-0026).
#
#   sudo bash scripts/firmware_seed.sh site-001
#
# **Warum das zum Anlegen gehoert und nicht zur Handarbeit.** Seit der Erstflash im Browser
# laeuft, ist der Firmware-Katalog kein Zubehoer mehr: ein Kunde mit leerem Katalog kann
# seinen ersten Node **nicht** in Betrieb nehmen. Die Oberflaeche sagt dann korrekt „keine
# Firmware mit Factory-Image" — und das ist kein Zustand, in dem eine Instanz uebergeben
# werden darf. Am 2026-09-06 auf <VPS-IP> genau so passiert.
#
# Drei Schritte, jeder fuer sich idempotent:
#
#   1. Signierschluessel der Maschine (scripts/firmware_key.sh). Ohne Signatur entsteht kein
#      Release — ADR-0018, und dafuer gibt es keinen Ausnahme-Schalter.
#   2. Firmware bauen, falls die Artefakte fehlen. Gebaut wird in einem Container mit
#      gepinntem PlatformIO; der Toolchain-Cache liegt im Volume `gm_pio_cache`, ein zweiter
#      Lauf dauert Sekunden statt Minuten.
#   3. Factory-Image zusammenfuegen und in den Katalog der Instanz legen.
#
# **Der Schluessel gilt fuer die Maschine, nicht je Instanz.** Das ist eine Entscheidung mit
# Folgen: die Nodes aller Kunden dieser Maschine vertrauen demselben Schluessel. Fuer eine
# Maschine, die mehreren Kunden gehoert, gehoert das noch einmal angesehen (WP-192) — ein
# Schluessel je Instanz waere sauberer, kostet aber je Instanz einen eigenen Vertrauensanker
# auf jedem Node.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
WURZEL="$(pwd -P)"
INSTANZ="${1:-}"

rot()  { printf '\033[31m%s\033[0m\n' "$*"; }
gruen(){ printf '\033[32m%s\033[0m\n' "$*"; }
info() { printf '\n\033[1m── %s\033[0m\n' "$*"; }

# **Alle Ziele, nicht eines** (vom Benutzer verlangt am 2026-09-07: „mach das mal
# standardmaessig, dass die immer verfuegbar ist. Ich will das jetzt nicht nur auf dem
# einen Livehost in der Datenbank haben").
#
# Hier stand `ZIEL="${ZIEL:-esp32dev}"`. Ein Kunde mit einem M5Stack Atom Lite fand in
# seinem Katalog nichts fuer sein Board — und die Oberflaeche sagte korrekt „keine Firmware
# mit Factory-Image", also war der Node nicht in Betrieb zu nehmen. Nachgeholfen wurde von
# Hand auf einer Maschine, und damit war es genau **dort** in der Datenbank und nirgends
# sonst.
#
# **Die Liste kommt aus `platformio.ini`**, nicht aus einer Aufzaehlung hier. Eine zweite
# Liste ist die, die man beim Hinzufuegen eines Ziels vergisst — und WP-166b1 hat schon
# einmal gezeigt, was eine Pruefung an einem festen Zielnamen anrichtet: sie faellt bei
# einem neuen Ziel **stillschweigend** aus.
#
# `ZIEL=m5stack-atom firmware_seed.sh site-001` bleibt moeglich, fuer genau ein Ziel.
if [[ -n "${ZIEL:-}" ]]; then
  ZIELE=("${ZIEL}")
else
  mapfile -t ZIELE < <(sed -n 's/^\[env:\(.*\)\]$/\1/p' "${WURZEL}/firmware/esp32/platformio.ini")
fi
[[ ${#ZIELE[@]} -gt 0 ]] || { rot "Keine [env:...] in platformio.ini gefunden."; exit 1; }
PIO_IMAGE="${PIO_IMAGE:-python:3.12-slim}"
PIO_CACHE="${PIO_CACHE:-gm_pio_cache}"


[[ -n "${INSTANZ}" ]] || { rot "Aufruf: firmware_seed.sh <instanz>"; exit 1; }
[[ -d "${WURZEL}/instanzen/${INSTANZ}" ]] || { rot "Instanz '${INSTANZ}' gibt es nicht."; exit 1; }

# ── 1. Signierschluessel ────────────────────────────────────────────────────────
info "Signierschluessel"
bash "${WURZEL}/scripts/firmware_key.sh" >/dev/null

# **Der Eigentuemer muss stimmen, nicht die Rechte aufgemacht werden.**
# `firmware_key.sh` legt den Schluessel als `root` mit `0600` an; das Backend laeuft im
# Container als `motherplant` (UID 10001, docker/Dockerfile.backend) und bekam
# `PermissionError: /certs/firmware-signing.key`. Dieselbe Falle wie bei der
# Mosquitto-Passwortdatei (docker/mosquitto/entrypoint.sh) — und der naheliegende Griff,
# `chmod 0644`, waere der falsche: ein privater Schluessel, den auf dieser Maschine jeder
# Prozess lesen kann, waere kein privater Schluessel mehr. Hier laufen fremde Anwendungen.
BACKEND_UID="${BACKEND_UID:-10001}"
chown "${BACKEND_UID}:${BACKEND_UID}" "${WURZEL}/certs/firmware-signing.key"
chmod 0600 "${WURZEL}/certs/firmware-signing.key"
gruen "certs/firmware-signing.key (UID ${BACKEND_UID}, 0600)"

# ── 2. Version und Build ────────────────────────────────────────────────────────
#
# **Die Version kommt aus der Firmware, nicht aus einem Argument** — genau die Zahl, die der
# Node in seiner Statusmeldung nennt. Sie vergleicht die Anlage, wenn sie entscheidet, ob ein
# Release ein Update ist; eine beim Aufruf getippte Nummer waere eine zweite Wahrheit.
#
# **Seit WP-193 steht sie an einer Stelle:** `firmware/esp32/core/version.h`. Vorher war sie
# ein Literal mitten in `PublishStatus()`, und hier standen zwei verkettete `grep`, weil der
# Aufruf ueber zwei Zeilen geht und selbst Klammern enthaelt. Das hielt, solange niemand die
# Zeilen umbrach — ein Muster, das einen Umbruch nicht mitmacht, ist eine Falle mit Termin.
VERSION="${VERSION:-$(sed -n 's/^inline constexpr const char\* kFirmwareVersion = "\([0-9.]*\)";$/\1/p' \
  "${WURZEL}/firmware/esp32/core/version.h" 2>/dev/null | head -1 || true)}"
if [[ -z "${VERSION}" ]]; then
  rot "Keine Firmware-Version in firmware/esp32/core/version.h gefunden (kFirmwareVersion)."
  rot "Ohne sie entstuende ein Release, dessen Nummer nichts ueber das Board aussagt."
  exit 1
fi

# **Die Kante entscheidet, welches Overlay gilt** — dieselbe Datei wie in
# `instance.sh`. Hier stand das Host-Overlay fest verdrahtet (`docs/BETRIEB.md` hat es als
# Einschraenkung vermerkt): auf einer Maschine mit Container-Kante haette `docker compose`
# eine andere Zusammenstellung gesehen als beim Anlegen, und `exec backend` waere in einen
# Container gelaufen, den es unter diesem Namen nicht gibt.
KANTE="$(cat "${WURZEL}/instanzen/EDGE" 2>/dev/null || echo host)"
COMPOSE=(docker compose -p "${INSTANZ}" --env-file "${WURZEL}/instanzen/${INSTANZ}/.env"
  -f "${WURZEL}/docker/docker-compose.yml"
  -f "${WURZEL}/docker/docker-compose.prod.yml"
  -f "${WURZEL}/docker/docker-compose.instance.yml"
  -f "${WURZEL}/docker/docker-compose.edge-${KANTE}.yml")

# ── Je Ziel: bauen, zusammenfuegen, in den Katalog ──────────────────────────────
#
# **Alle Ziele in einem Lauf**, damit ein Kunde nicht davon abhaengt, welches Board der
# Betreiber beim Anlegen im Kopf hatte. Ein zweiter Lauf ist billig: vorhandene Artefakte
# werden nicht neu gebaut, und `firmware_publish` ist idempotent.
for ZIEL in "${ZIELE[@]}"; do
  BUILD="${WURZEL}/firmware/esp32/.pio/build/${ZIEL}"

  # **Vorhandene Artefakte gelten nur fuer die Version, mit der sie gebaut wurden.**
  #
  # Hier stand nur „firmware.bin und factory.bin sind da". Nach einem Versionswechsel in
  # `core/version.h` haette das die **alten** Binaerdateien unter der **neuen** Nummer in den
  # Katalog gelegt — genau die zweite Wahrheit, gegen die WP-193 die Version an eine Stelle
  # geholt hat. Ein Node haette dann eine Version gemeldet, die es als Binary nie gab.
  #
  # Darum liegt die gebaute Nummer neben den Artefakten. Fehlt die Datei (aelterer Baum),
  # gilt das als „unbekannt" und es wird gebaut — lieber zwei Minuten warten als ein
  # Release, dessen Nummer nichts bedeutet.
  GEBAUT="${BUILD}/gm_version"
  if [[ -f "${BUILD}/firmware.bin" && -f "${BUILD}/factory.bin" ]] \
     && [[ "$(cat "${GEBAUT}" 2>/dev/null || true)" == "${VERSION}" ]]; then
    info "Firmware ${VERSION} (${ZIEL})"
    gruen "Artefakte vorhanden — nicht neu gebaut"
  else
    info "Firmware ${VERSION} (${ZIEL}) bauen"
    # `secrets.h`/`node_config.h` aus den Vorlagen ableiten, falls sie fehlen. **Eine alte
    # Kopie aus der Zeit vor WP-166a bricht den Build** — darum nur anlegen, nie ueberschreiben.
    for datei in secrets node_config; do
      [[ -f "${WURZEL}/firmware/esp32/include/${datei}.h" ]] \
        || cp "${WURZEL}/firmware/esp32/include/${datei}.h.example" \
              "${WURZEL}/firmware/esp32/include/${datei}.h"
    done
    docker volume create "${PIO_CACHE}" >/dev/null
    docker run --rm -v "${WURZEL}/firmware/esp32:/w" -w /w -v "${PIO_CACHE}:/root/.platformio" \
      "${PIO_IMAGE}" sh -c "pip install -q platformio && pio run -e ${ZIEL}"
    gruen "gebaut"

    info "Factory-Image zusammenfuegen (${ZIEL})"
    # **Ab Offset 0, sonst ist es keines.** Der Katalog prueft die drei Marken
    # (devices/firmware_images.py); ein bei 0x1000 beginnendes Image faellt dort auf.
    #
    # **Der Chip kommt aus dem Board-Manifest, nicht aus einer eigenen Liste hier** —
    # dieselbe Begruendung wie bei ZIELE oben (WP-166b1: eine zweite Liste ist die, die man
    # beim naechsten Ziel vergisst). `pio run` hat das Manifest gerade erst installiert; es
    # liegt im selben `PIO_CACHE`-Volume, unter dem Board-Namen (`${ZIEL}.json`), und traegt
    # `build.mcu` genau in der Schreibweise, die `esptool --chip` erwartet (`esp32`,
    # `esp32s3`, …).
    #
    # **Der Bootloader-Offset ist chipabhaengig, der Rest der Tabelle nicht** (WP-207,
    # Espressif-Bootloader-Doku): beim klassischen ESP32 (und ESP32-S2) liegt er bei
    # `0x1000`, bei jeder neueren Chipgeneration (S3, C3, …) bei `0x0` — Partitionstabelle
    # (`0x8000`), OTA-Datenblock (`0xe000`) und App (`0x10000`) bleiben fuer alle gleich,
    # solange die Boards die Standard-Partitionsgroessen ihres jeweiligen Flashs nutzen.
    docker run --rm -v "${WURZEL}/firmware/esp32:/w" -w /w -v "${PIO_CACHE}:/root/.platformio" \
      "${PIO_IMAGE}" sh -c "
        pip install -q 'esptool==4.5.1' &&
        CHIP=\$(python3 -c \"import json; print(json.load(open('/root/.platformio/platforms/espressif32/boards/${ZIEL}.json'))['build']['mcu'])\") &&
        case \"\${CHIP}\" in
          esp32|esp32s2) BOOTLOADER_OFFSET=0x1000 ;;
          *) BOOTLOADER_OFFSET=0x0 ;;
        esac &&
        B=/root/.platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin &&
        esptool.py --chip \"\${CHIP}\" merge_bin --target-offset 0x0 -o .pio/build/${ZIEL}/factory.bin \
          \"\${BOOTLOADER_OFFSET}\" .pio/build/${ZIEL}/bootloader.bin \
          0x8000 .pio/build/${ZIEL}/partitions.bin \
          0xe000 \$B \
          0x10000 .pio/build/${ZIEL}/firmware.bin"
    gruen "factory.bin"
    printf '%s\n' "${VERSION}" > "${GEBAUT}"
  fi

  info "In den Katalog von ${INSTANZ} (${ZIEL})"
  "${COMPOSE[@]}" cp "${BUILD}/firmware.bin" backend:/tmp/firmware.bin
  "${COMPOSE[@]}" cp "${BUILD}/factory.bin" backend:/tmp/factory.bin
  "${COMPOSE[@]}" exec -T backend python -m devices.firmware_publish \
    --target "${ZIEL}" --version "${VERSION}" \
    --app /tmp/firmware.bin --factory /tmp/factory.bin \
    --notes "Beim Anlegen der Instanz eingespielt (scripts/firmware_seed.sh)."
  # **Aufraeumen — als root, denn so sind die Dateien angekommen.** `docker compose cp` legt
  # sie mit `root` an, das Backend laeuft als `motherplant`: ein `rm` unter dem Dienstbenutzer
  # scheitert mit „Operation not permitted". Das waere folgenlos und trotzdem schaedlich —
  # eine Fehlermeldung bei jedem erfolgreichen Lauf ist eine, die niemand mehr liest.
  "${COMPOSE[@]}" exec -T --user root backend rm -f /tmp/firmware.bin /tmp/factory.bin
done

gruen "✓ ${#ZIELE[@]} Ziel(e) im Katalog von ${INSTANZ}: ${ZIELE[*]}"
