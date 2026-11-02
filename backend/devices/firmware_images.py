"""Was ein Firmware-Image sein muss — **ohne HTTP** (WP-186b, ADR-0018).

Diese Prüfungen standen bis zum 2026-09-06 in `api/v1/firmware.py` und warfen dort
`HTTPException`. Damit waren sie an die HTTP-Schicht geklebt, und der Aufsetzweg einer
Kundeninstanz — der ein Release **ohne** Anmeldung in den Katalog legt (`instance.sh
anlegen`) — hätte eine zweite, eigene Prüfung gebraucht.

**Zwei Prüfungen für dieselbe Sache sind eine Prüfung und eine Lücke.** Die laschere gewinnt
immer, weil sie die ist, die durchlässt. Also stehen sie hier einmal, kennen kein Request und
werfen einen eigenen Fehlertyp; die HTTP-Schicht übersetzt ihn in 422.

Der Fehler, um den es die ganze Zeit geht: **`firmware.bin` statt `factory.bin`.** Beide
beginnen mit `0xE9`, beide heissen `.bin`, und am Dateinamen ist der Unterschied nicht zu
sehen. Ein fabrikneues Board, das ein Anwendungs-Image an die Stelle des Bootloaders bekommt,
läuft danach nicht mehr an — und niemand hat einen Anhaltspunkt, dass es je lief.
"""

from __future__ import annotations

MAX_FIRMWARE_BYTES = 8 * 1024 * 1024

ESP32_TARGETS = frozenset({"esp32", "esp32dev", "m5stack-atom"})
"""Ziele, für die der Aufbau geprüft wird. Ein unbekanntes Ziel wird **nicht** abgelehnt —
Spec §9 (hardware-agnostisch): ein neuer Node-Typ registriert seine Releases, ohne dass
dieses Modul ihn kennen muss."""

# **Der Aufbau eines Factory-Images, gemessen — nicht angenommen.** Am 2026-09-05 mit
# `esptool merge-bin --target-offset 0x0` aus einem `esp32dev`-Build erzeugt und Byte für
# Byte nachgesehen:
#
#   0x00000  ff ff ff ff   Füllbytes bis zum Bootloader
#   0x01000  e9 03 02 20   Bootloader (ESP-Image-Magic 0xE9)
#   0x08000  aa 50 01 02   Partitionstabelle (Magic 0x50AA, little-endian)
#   0x0e000  01 00 00 00   boot_app0
#   0x10000  e9 05 02 20   die Anwendung (dasselbe Magic wie das OTA-Image)
ESP_IMAGE_MAGIC = 0xE9
FACTORY_BOOTLOADER_OFFSET = 0x1000
FACTORY_PARTITIONS_OFFSET = 0x8000
FACTORY_PARTITIONS_MAGIC = b"\xaa\x50"
FACTORY_APP_OFFSET = 0x10000


class FirmwareImageError(ValueError):
    """Das Image taugt nicht für den Zweck, für den es angeboten wurde.

    Ein eigener Typ und kein `ValueError`, damit die HTTP-Schicht ihn von einem
    Programmierfehler unterscheiden kann — `except ValueError` um einen ganzen Block fängt
    auch den, den man sehen wollte.
    """


def check_size(data: bytes, was: str) -> None:
    if not data:
        raise FirmwareImageError(f"{was}: leere Datei.")
    if len(data) > MAX_FIRMWARE_BYTES:
        raise FirmwareImageError(
            f"{was}: Datei ist {len(data) / 1024 / 1024:.1f} MB gross, erlaubt sind "
            f"{MAX_FIRMWARE_BYTES / 1024 / 1024:.0f} MB."
        )


def looks_like_factory_image(data: bytes) -> bool:
    """Alle drei Marken eines ab Offset 0 zusammengefügten Factory-Images an ihrem Platz.

    Nur die dokumentierte Form (`--target-offset 0x0`) wird erkannt. Ein Image, das bei
    0x1000 beginnt, fällt stattdessen in `check_factory_image` auf — und bekommt dort die
    Meldung, die sagt, welches Argument fehlt.
    """
    return (
        len(data) > FACTORY_APP_OFFSET
        and data[FACTORY_BOOTLOADER_OFFSET] == ESP_IMAGE_MAGIC
        and data[FACTORY_PARTITIONS_OFFSET : FACTORY_PARTITIONS_OFFSET + 2]
        == FACTORY_PARTITIONS_MAGIC
        and data[FACTORY_APP_OFFSET] == ESP_IMAGE_MAGIC
    )


def check_app_image(data: bytes, target: str) -> None:
    """Das OTA-Image: ein reines Anwendungs-Image, geprüft am Inhalt statt am Dateinamen."""
    if target not in ESP32_TARGETS:
        return
    # **Der Verwechslungsfall zuerst**, obwohl die Magic-Byte-Prüfung darunter ihn ebenfalls
    # abfangen würde: „Das erste Byte muesste 0xE9 sein" wäre richtig und unbrauchbar — es
    # beschreibt ein Symptom und nicht den Griff daneben.
    if looks_like_factory_image(data):
        raise FirmwareImageError(
            "Das sieht nach einem Factory-Image aus (Bootloader bei 0x1000, "
            "Partitionstabelle bei 0x8000, Anwendung bei 0x10000), nicht nach einem "
            "OTA-Image. Ein Node wuerde es flashen und danach nicht mehr starten. Gemeint "
            "ist `firmware.bin`, nicht `factory.bin` — das Factory-Image gehoert an "
            "`factory_file` bzw. an PUT /firmware/releases/{id}/factory."
        )
    if data[0] != ESP_IMAGE_MAGIC:
        raise FirmwareImageError(
            "Keine gueltige ESP32-Firmware — das erste Byte muesste 0xE9 sein "
            "(esptool-Anwendungs-Image). Falsche Datei?"
        )


def check_factory_image(data: bytes, target: str) -> None:
    """Das Factory-Image: ab Offset 0, mit Bootloader, Partitionstabelle und Anwendung."""
    if target not in ESP32_TARGETS:
        return
    if len(data) <= FACTORY_APP_OFFSET:
        raise FirmwareImageError(
            f"Zu klein fuer ein Factory-Image ({len(data)} Byte). Es beginnt bei Offset 0 "
            f"und traegt die Anwendung ab 0x{FACTORY_APP_OFFSET:x} — allein dafuer braucht "
            "es mehr als 64 KB. Gemeint ist `factory.bin`, nicht `firmware.bin`."
        )
    if data[FACTORY_BOOTLOADER_OFFSET] != ESP_IMAGE_MAGIC:
        raise FirmwareImageError(
            f"Bei 0x{FACTORY_BOOTLOADER_OFFSET:x} steht kein Bootloader (erwartet 0xE9, "
            f"gefunden 0x{data[FACTORY_BOOTLOADER_OFFSET]:02x}). Das Image muss ab Offset 0 "
            "zusammengefuegt sein: `esptool merge-bin --target-offset 0x0 …` "
            "(docs/DEVELOPMENT.md)."
        )
    if data[FACTORY_PARTITIONS_OFFSET : FACTORY_PARTITIONS_OFFSET + 2] != FACTORY_PARTITIONS_MAGIC:
        raise FirmwareImageError(
            f"Bei 0x{FACTORY_PARTITIONS_OFFSET:x} steht keine Partitionstabelle. Ohne sie "
            "findet der Bootloader die Anwendung nicht, und das Board bleibt stumm."
        )
    if data[FACTORY_APP_OFFSET] != ESP_IMAGE_MAGIC:
        raise FirmwareImageError(
            f"Bei 0x{FACTORY_APP_OFFSET:x} steht keine Anwendung (erwartet 0xE9). Die "
            "Partitionstabelle zeigt dorthin — was dort nicht liegt, startet auch nicht."
        )
