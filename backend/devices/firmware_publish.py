"""Ein Firmware-Release in den Katalog legen — **ohne Anmeldung, von der Maschine aus**.

    python -m devices.firmware_publish --target esp32dev --version 1.7.0 \\
        --app /tmp/firmware.bin --factory /tmp/factory.bin [--notes "…"]

**Wozu es das neben dem Endpunkt gibt** (WP-186b): eine frisch angelegte Kundeninstanz hat
einen leeren Katalog, und ein leerer Katalog heisst — seit der Erstflash im Browser läuft
(ADR-0026) —, dass der Kunde seinen ersten Node **nicht in Betrieb nehmen kann**. Die Seite
sagt dann korrekt „keine Firmware mit Factory-Image", und das ist kein Zustand, in dem eine
Instanz ausgeliefert werden darf.

Über den Endpunkt ginge es nicht: der verlangt eine Anmeldung als Admin, und beim Anlegen
einer Instanz gibt es noch keine Sitzung — es gibt nur den Einmalschlüssel in der `.env`, und
den in ein Skript zu legen hiesse, ihn zu benutzen, bevor der Kunde ihn gewechselt hat.

**Dieselben Prüfungen wie der Endpunkt** (`devices/firmware_images.py`) und dieselbe
Signierung (`core/firmware_signing.py`). Der Unterschied ist allein, wer aufruft — nicht,
was geprüft wird. Zwei Wege mit verschiedener Strenge wären ein Weg und eine Lücke.

**Idempotent:** ein Release, das es unter `(target, version)` schon gibt, wird gemeldet und
nicht ersetzt. Ein zweiter Lauf von `instance.sh anlegen` darf keine Dublette erzeugen, und
ein bestehendes Release zu überschreiben hiesse, Nodes im Feld eine andere Binärdatei unter
derselben Versionsnummer unterzuschieben (ADR-0018).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from pathlib import Path

from sqlalchemy import select

# **Alle Modellmodule laden, nicht nur das eigene.** SQLAlchemy loest die Beziehungen
# zwischen den Modellen (`Node.sensors` → `Sensor`, `Grow.seed_identity` →
# `SeedIdentity`) erst beim ersten Mapper-Zugriff auf; fehlt eines der Module, scheitert
# das mit „failed to locate a name '…'" — an einer Stelle, die mit einem
# Firmware-Release nichts zu tun hat, und darum schwer zu lesen. `core/seed.py` hatte
# genau diesen Fehler (WP-259, `tests/test_seed.py`) mit einer eigenen, von Hand
# gepflegten Liste, die beim Hinzufuegen von `seed_knowledge.models` (WP-256) nicht
# mitgezogen wurde — an dieser Stelle traf es dieselbe Liste ein zweites Mal. Behoben
# wie dort: `core.registry` importiert bereits jedes Modellmodul.
import core.registry  # noqa: F401
from core.config import get_settings
from core.database import Database
from core.firmware_signing import SigningKeyError, load_private_key, sign_digest
from core.logging import get_logger
from core.models import new_id
from devices.firmware import parse_version
from devices.firmware_images import (
    FirmwareImageError,
    check_app_image,
    check_factory_image,
    check_size,
)
from devices.models import FirmwareRelease

log = get_logger(__name__)


async def publish(
    *, target: str, version: str, app: Path, factory: Path | None, notes: str | None
) -> int:
    settings = get_settings()
    if settings.firmware_signing_key is None:
        log.error(
            "Kein Signierschluessel konfiguriert (MOTHERPLANT_FIRMWARE_SIGNING_KEY). "
            "scripts/firmware_key.sh erzeugt einen. Ohne Signatur nimmt kein Node ein "
            "Update an — dafuer gibt es keinen Ausnahme-Schalter."
        )
        return 2
    try:
        signing_key = load_private_key(settings.firmware_signing_key)
    except SigningKeyError as fehler:
        log.error("Signierschluessel unbrauchbar", extra={"grund": str(fehler)})
        return 2

    if parse_version(version) is None:
        log.error(
            "Version ist nicht rein numerisch punktgetrennt (z. B. '1.5.0') — ohne dieses "
            "Format kann kein Node je erfahren, ob es ein Update ist",
            extra={"version": version},
        )
        return 2

    app_data = app.read_bytes()
    factory_data = None if factory is None else factory.read_bytes()
    try:
        check_size(app_data, "OTA-Image")
        check_app_image(app_data, target)
        if factory_data is not None:
            check_size(factory_data, "Factory-Image")
            check_factory_image(factory_data, target)
    except FirmwareImageError as fehler:
        log.error("Image abgelehnt", extra={"grund": str(fehler)})
        return 2

    database = Database(settings)
    async with database.session_factory() as session:
        vorhanden = await session.scalar(
            select(FirmwareRelease).where(
                FirmwareRelease.target == target, FirmwareRelease.version == version
            )
        )
        if vorhanden is not None:
            log.info(
                "Release ist bereits im Katalog — unveraendert gelassen",
                extra={"target": target, "version": version},
            )
            return 0

        digest = hashlib.sha256(app_data).digest()
        session.add(
            FirmwareRelease(
                id=new_id(),
                target=target,
                version=version,
                notes=notes,
                filename=app.name,
                binary=app_data,
                size_bytes=len(app_data),
                checksum_sha256=digest.hex(),
                signature=sign_digest(signing_key, digest).hex(),
                factory_binary=factory_data,
                factory_size_bytes=None if factory_data is None else len(factory_data),
                factory_checksum_sha256=(
                    None if factory_data is None else hashlib.sha256(factory_data).hexdigest()
                ),
            )
        )
        await session.commit()

    log.info(
        "Firmware-Release registriert und signiert",
        extra={
            "target": target,
            "version": version,
            "groesse": len(app_data),
            "factory_groesse": None if factory_data is None else len(factory_data),
        },
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--factory", type=Path, default=None)
    parser.add_argument("--notes", default=None)
    args = parser.parse_args()
    return asyncio.run(
        publish(
            target=args.target,
            version=args.version,
            app=args.app,
            factory=args.factory,
            notes=args.notes,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
