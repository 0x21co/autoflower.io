"""Firmware-Release-Katalog und signiertes Ausrollen (Spec §59, WP-039a/b, ADR-0018).

Der Katalog macht `Node.available_firmware` erst wahr — sie stand vorher als Spalte in der
Datenbank, aber nichts hat sie je gesetzt (siehe `devices/models.py`). Registrieren macht ein
Update nur **sichtbar** (`GET /nodes` zeigt `available_firmware`); das tatsächliche Ausrollen
(`POST /nodes/{id}/ota`) stösst es per MQTT an — ein Node verifiziert die Signatur, bevor er
auch nur ein Byte der eigentlichen Datei lädt (`firmware/esp32/src/ota.cpp`).

**Jedes Release wird beim Registrieren signiert, nicht erst beim Ausrollen.** Ohne
konfigurierten Schlüssel (`MOTHERPLANT_FIRMWARE_SIGNING_KEY`) entsteht kein Release — dieselbe
Haltung wie bei der Verschlüsselungspflicht für S3-Backups (WP-037c2): kein Ausnahme-Schalter.

**Seit WP-166b1 trägt ein Release zwei Bilder, und sie sind nicht austauschbar.** Das
OTA-Image (`binary`) ist ein reines Anwendungs-Image für einen Node, der schon läuft; das
Factory-Image (`factory_binary`) beginnt bei Offset 0 und bringt Bootloader,
Partitionstabelle und `boot_app0` mit, weil ein fabrikneuer ESP32 nichts davon hat. Beide
sind `.bin`, beide tragen dasselbe Magic-Byte — die Verwechslung ist deshalb nicht nur
möglich, sondern wahrscheinlich, und sie endet in einem Board, das nicht mehr startet.
Darum prüft `devices/firmware_images.py` beide Richtungen am Inhalt (`check_app_image`,
`check_factory_image`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from typing import Annotated

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import defer

from api.deps import ContextDep, SessionDep, require_admin
from core.firmware_signing import (
    SigningKeyError,
    load_private_key,
    public_key_raw_point,
    sign_digest,
)
from core.logging import get_logger
from core.models import new_id
from devices.firmware import parse_version
from devices.firmware_images import (
    MAX_FIRMWARE_BYTES,
    FirmwareImageError,
    check_app_image,
    check_factory_image,
    check_size,
)
from devices.models import FirmwareRelease

log = get_logger(__name__)

router = APIRouter(prefix="/firmware", tags=["firmware"])

# Ein Endpunkt ohne Grenze ist ein Ausfall mit Ankündigung (dieselbe Haltung wie
# `ImageStore.check_size`) — ein ESP32-Image liegt unter 2 MB, 8 MB lässt reichlich Luft
# für größere Zielhardware, ohne dass ein falscher Upload die Datenbank flutet.
_MAX_FIRMWARE_BYTES = MAX_FIRMWARE_BYTES
"""Beibehalten als Name. **Die Wahrheit steht in `devices/firmware_images.py`** — dort auch
die Begruendung, warum die Pruefungen kein HTTP mehr kennen (WP-186b)."""


def _reject(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _pruefe(pruefung: Callable[[], None]) -> None:
    """Fuehrt eine Bildpruefung aus und uebersetzt ihren Fehler in 422.

    **Spezifisch gefangen, nicht `except Exception`:** ein `FirmwareImageError` ist eine
    Aussage ueber die hochgeladene Datei, alles andere ist ein Fehler dieses Programms und
    gehoert in den Traceback, nicht in eine 422 an den Benutzer.
    """
    try:
        pruefung()
    except FirmwareImageError as fehler:
        raise _reject(str(fehler)) from fehler


class FirmwareReleaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    target: str
    version: str
    notes: str | None
    filename: str
    size_bytes: int
    checksum_sha256: str
    signature: str
    created_at: datetime

    has_factory_image: bool
    """Ob dieses Release zur **Erstinbetriebnahme** taugt (WP-166b1). Ein Release ohne
    Factory-Image ist ein gültiges Update-Release — es lässt sich nur nicht auf ein leeres
    Board schreiben, und die Oberfläche muss das sagen können, bevor jemand ein Kabel
    ansteckt."""

    factory_size_bytes: int | None
    factory_checksum_sha256: str | None


@router.get("/releases", response_model=list[FirmwareReleaseOut], summary="Releases auflisten")
async def list_releases(session: SessionDep, target: str | None = None) -> list[FirmwareReleaseOut]:
    # **Ohne die beiden Binärdateien.** Sie liegen als Blob in derselben Zeile (rund ein
    # Megabyte je Release, seit WP-166b1 zwei davon) und werden hier nie gebraucht — ein
    # `SELECT *` über zehn Releases zöge zwanzig Megabyte durch die Verbindung, um eine
    # Liste mit Versionsnummern zu bauen. `defer` lässt sie in der Datenbank.
    query = (
        select(FirmwareRelease)
        .options(defer(FirmwareRelease.binary), defer(FirmwareRelease.factory_binary))
        .order_by(FirmwareRelease.target, FirmwareRelease.version)
    )
    if target is not None:
        query = query.where(FirmwareRelease.target == target)
    releases = (await session.scalars(query)).all()
    return [FirmwareReleaseOut.model_validate(release) for release in releases]


@router.post(
    "/releases",
    response_model=FirmwareReleaseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Release registrieren",
)
async def create_release(
    request: Request,
    session: SessionDep,
    context: ContextDep,
    file: Annotated[UploadFile, File(description="OTA-Image (firmware.bin)")],
    target: Annotated[str, Form()],
    version: Annotated[str, Form()],
    notes: Annotated[str | None, Form()] = None,
    factory_file: Annotated[
        UploadFile | None,
        File(description="Factory-Image ab Offset 0 (factory.bin), optional"),
    ] = None,
) -> FirmwareReleaseOut:
    # Wer ein Release verteilt, bestimmt, was auf jedem passenden Node landet — dieselbe
    # Tragweite wie ein geänderter Autonomie-Level, darum dieselbe Rolle.
    require_admin(request, "ein Firmware-Release registrieren")

    if context.settings.firmware_signing_key is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Kein Signierschlüssel konfiguriert (MOTHERPLANT_FIRMWARE_SIGNING_KEY). "
                "scripts/firmware_key.sh erzeugt einen. Ohne Signatur nimmt kein Node ein "
                "Update an — dafür gibt es keinen Ausnahme-Schalter."
            ),
        )
    try:
        signing_key = load_private_key(context.settings.firmware_signing_key)
    except SigningKeyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    if not target.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="target fehlt")
    if parse_version(version) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Version '{version}' ist nicht rein numerisch punktgetrennt (z. B. '1.5.0'). "
                "Ohne dieses Format kann kein Node je erfahren, ob es ein Update ist."
            ),
        )

    # Geprüft wird am Inhalt, nicht am Dateinamen, aus demselben Grund wie bei Bildern
    # (`media/storage.py`): eine Endung ist eine Behauptung des Absenders, die ersten Bytes
    # sind es nicht.
    data = await file.read()
    _pruefe(lambda: check_size(data, "OTA-Image"))
    _pruefe(lambda: check_app_image(data, target))

    factory_data: bytes | None = None
    if factory_file is not None:
        factory_data = await factory_file.read()
        _pruefe(lambda: check_size(factory_data, "Factory-Image"))
        _pruefe(lambda: check_factory_image(factory_data, target))

    existing = await session.scalar(
        select(FirmwareRelease).where(
            FirmwareRelease.target == target, FirmwareRelease.version == version
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Release {target} {version} ist bereits registriert.",
        )

    digest = hashlib.sha256(data).digest()
    signature = sign_digest(signing_key, digest).hex()

    release = FirmwareRelease(
        id=new_id(),
        target=target,
        version=version,
        notes=notes,
        filename=file.filename or "firmware.bin",
        binary=data,
        size_bytes=len(data),
        checksum_sha256=digest.hex(),
        signature=signature,
        factory_binary=factory_data,
        factory_size_bytes=None if factory_data is None else len(factory_data),
        factory_checksum_sha256=(
            None if factory_data is None else hashlib.sha256(factory_data).hexdigest()
        ),
    )
    session.add(release)
    await session.commit()
    log.info(
        "Firmware-Release registriert und signiert",
        extra={
            "target": target,
            "version": version,
            "groesse": len(data),
            "factory_groesse": None if factory_data is None else len(factory_data),
        },
    )
    return FirmwareReleaseOut.model_validate(release)


@router.put(
    "/releases/{release_id}/factory",
    response_model=FirmwareReleaseOut,
    summary="Factory-Image nachtragen oder ersetzen",
)
async def upload_factory_image(
    release_id: str,
    request: Request,
    session: SessionDep,
    file: Annotated[UploadFile, File(description="Factory-Image ab Offset 0 (factory.bin)")],
) -> FirmwareReleaseOut:
    """Das Bild, das auf ein **leeres** Board geht (WP-166b1, ADR-0024).

    **Ein eigener Endpunkt, weil das Factory-Image später entsteht als das Release.** Es
    wird aus dem OTA-Image plus Bootloader, Partitionstabelle und `boot_app0`
    zusammengefügt (`esptool merge-bin`, docs/DEVELOPMENT.md); wer ein Release registriert
    hat und danach merkt, dass er die Erstinbetriebnahme braucht, soll es nicht löschen und
    neu anlegen müssen — beim Löschen fiele die Signatur des OTA-Images mit weg, und
    Nodes, denen es schon angeboten wurde, sähen es verschwinden.

    Dieselbe Rolle wie beim Registrieren: wer das Factory-Image bestimmt, bestimmt, was auf
    einem frisch angesteckten Board landet.
    """
    require_admin(request, "ein Factory-Image hinterlegen")
    release = await session.get(FirmwareRelease, release_id)
    if release is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release unbekannt")

    data = await file.read()
    check_size(data, "Factory-Image")
    check_factory_image(data, release.target)

    release.factory_binary = data
    release.factory_size_bytes = len(data)
    release.factory_checksum_sha256 = hashlib.sha256(data).hexdigest()
    await session.commit()
    log.info(
        "Factory-Image hinterlegt",
        extra={"target": release.target, "version": release.version, "groesse": len(data)},
    )
    return FirmwareReleaseOut.model_validate(release)


@router.get("/releases/{release_id}/factory", summary="Factory-Image herunterladen")
async def download_factory_image(release_id: str, session: SessionDep) -> Response:
    """Das Factory-Image als rohe Datei.

    **Anders als beim OTA-Image ist hier kein Node der Empfänger, sondern der Hub selbst**
    (WP-166b2, ADR-0024): er schreibt es über USB auf ein angestecktes Board. Der Endpunkt
    existiert trotzdem — er ist der Weg, ein Image von einer Anlage auf eine andere zu
    bringen, und er macht nachprüfbar, was tatsächlich im Katalog liegt.
    """
    release = await session.get(FirmwareRelease, release_id)
    if release is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release unbekannt")
    if release.factory_binary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Release {release.target} {release.version} hat kein Factory-Image. Es taugt "
                "damit fuer ein Update, aber nicht zur Erstinbetriebnahme eines leeren Boards."
            ),
        )
    return Response(content=release.factory_binary, media_type="application/octet-stream")


@router.get("/releases/{release_id}/binary", summary="Release-Binärdatei herunterladen")
async def download_release(release_id: str, session: SessionDep) -> Response:
    """Die rohe Binärdatei — das, was ein Node über `HTTPUpdate` lädt, nachdem seine
    eigene Signaturprüfung bestanden hat (`firmware/esp32/src/ota.cpp`).

    **Bewusst ohne Zugriffsschutz.** Die Sicherheitsgarantie hier ist die Signatur, nicht
    der Transportweg (ADR-0018): der Node prüft sie über den behaupteten Digest, **bevor er
    ein Byte anfragt**, und ein Image ohne gültige Signatur wird verworfen, egal woher es
    kam. Die Datei enthält kein Geheimnis — sie ist für jede Anlage dieselbe.

    **Und das gilt seit WP-224 auch mit Anmeldepflicht.** Der Satz oben stand hier von
    Anfang an, aber `AuthGuardMiddleware` hat den Endpunkt geschlossen: auf einer
    öffentlichen Instanz bekam der Node `401` und brach nach bestandener Signaturprüfung
    ab. Der Pfad steht darum jetzt in `OPEN_PATH_PATTERNS` — die Ausnahme ist dort
    begründet, samt der Mengenbegrenzung, die dazugehört und an die Kante gehört (WP-191).
    """
    release = await session.get(FirmwareRelease, release_id)
    if release is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release unbekannt")
    return Response(content=release.binary, media_type="application/octet-stream")


@router.get("/signing-key", summary="Öffentlicher Firmware-Signierschlüssel")
async def signing_key(context: ContextDep) -> dict[str, str | None]:
    """Der öffentliche Schlüssel, gegen den jeder Node Signaturen prüft.

    **Er gehört seit WP-166a in den NVS des Nodes**, nicht in eine Kopfdatei: serielle
    Konsole, `SET ota.public_key <public_key_hex>`, `SAVE`. Er ist pro Anlage verschieden —
    ein generisch gebautes Binary kann ihn nicht mitbringen, und ein Node ohne ihn lehnt
    jedes Update dieser Anlage ab.

    **Er wäre öffentlich unbedenklich** — seine Aufgabe ist, dass ihn jeder kennen darf,
    ohne dass sich daraus etwas signieren lässt. Erreichbar ist er trotzdem nur angemeldet:
    `AuthGuardMiddleware` lässt nur die Pfade in `OPEN_PATHS`/`OPEN_PATH_PATTERNS` durch,
    und ein Grund, ihn dort einzutragen, ist bisher nicht aufgetreten — der
    Einrichtungsweg holt ihn über `/provisioning/node-transport` (WP-221), und der ist
    ohnehin `admin`. **Hier stand „kein Zugriffsschutz", und das war falsch** (korrigiert
    mit WP-224, als derselbe Widerspruch beim Binär-Download wirklich zugeschlagen hat).
    """
    if context.settings.firmware_signing_key is None:
        return {"configured": "false", "public_key_hex": None, "public_key_pem": None}
    try:
        key = load_private_key(context.settings.firmware_signing_key)
    except SigningKeyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    pem = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    return {
        "configured": "true",
        "public_key_hex": public_key_raw_point(key).hex(),
        "public_key_pem": pem,
    }


@router.delete(
    "/releases/{release_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Release entfernen"
)
async def delete_release(release_id: str, request: Request, session: SessionDep) -> Response:
    require_admin(request, "ein Firmware-Release entfernen")
    release = await session.get(FirmwareRelease, release_id)
    if release is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release unbekannt")
    await session.delete(release)
    await session.commit()
    log.info(
        "Firmware-Release entfernt", extra={"target": release.target, "version": release.version}
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
