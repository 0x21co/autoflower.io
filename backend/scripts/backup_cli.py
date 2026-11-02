"""Backup-Kommandos (Spec §65, ADR-0012, WP-037a).

Läuft **im Container**, weil dort die Datenbankverbindung und das Medien-Volume sind. Vom
Host aus wird `scripts/backup.sh` aufgerufen, das diese Kommandos in der richtigen
Reihenfolge ausführt.

Drei Kommandos, und das dritte ist das, auf das es ankommt:

    dump     --target DIR         Daten und Bilder schreiben (--no-media: ohne Bilder)
    check    --target DIR         Prüfsummen gegen das Manifest (ohne Datenbank)
    verify   --target DIR         in eine Wegwerf-Datenbank laden und vergleichen
    restore  --target DIR         in die **laufende** Installation laden (fragt nach)
    fetch-s3 --key K --target P   ein Backup vom S3-Ziel herunterladen (WP-037c2), danach
                                   `check-encrypted`/`restore` wie bei einem lokalen Backup

`verify` ist der Unterschied zwischen einem Backup und einer Vermutung. Es legt eine eigene
Datenbank an, migriert sie mit Alembic (das Schema kommt aus den Migrationen, ADR-0012),
lädt die Daten, vergleicht die Zeilenzahlen und fragt am Ende nach **Waisen** — Bildzeilen
ohne Datei. Genau dieser Fall ist in WP-028a einmal eingetreten.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

import core.registry  # noqa: F401 — registriert alle ORM-Modelle
from core.backup import created_at_of, dump, restore, row_counts, verify_files
from core.backup_remote import S3Target
from core.config import get_settings
from core.database import Database
from core.encryption import Recipe, check, encrypt
from core.logging import configure_logging, get_logger

log = get_logger("backup")

VERIFY_DATABASE = "motherplant_verify"


def _with_database(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{name}"))


async def command_dump(target: Path, *, encrypt_it: bool = True, with_media: bool = True) -> int:
    settings = get_settings()
    database = Database(settings)
    try:
        async with database.session_factory() as session:
            media_root = settings.media_root if with_media else None
            result = await dump(session, target, media_root=media_root)
    finally:
        await database.close()

    log.info(
        "%d Zeilen in %d Tabellen, %d Bilder, %.1f MB",
        result.row_total,
        len(result.tables),
        result.images,
        result.bytes_total / 1024 / 1024,
    )
    log.info("Schema-Version: %s", result.schema_version)

    recipe = Recipe.from_settings(settings)
    if not recipe.enabled:
        log.info(
            "Unverschluesselt. Ein Backup enthaelt Passwort-Hashes (WP-031a) — "
            "MOTHERPLANT_BACKUP_GPG_RECIPIENT oder _PASSPHRASE setzen."
        )
        return 0
    if not encrypt_it:
        # **Der Grund für diesen Schalter:** `scripts/backup.sh` prüft durch
        # Zurückspielen, und das braucht die Klartextdateien. Erst prüfen, dann
        # verschlüsseln — andersherum wäre die Prüfung wertlos.
        log.info("Verschluesselung aufgeschoben (%s) — erst pruefen.", recipe.describe)
        return 0

    datei = await encrypt(target, recipe, rows=result.row_total, images=result.images)
    log.info("%s: %s", recipe.describe, datei.name)
    return 0


async def command_encrypt(target: Path) -> int:
    """Verschlüsselt ein bereits geschriebenes und geprüftes Backup.

    Getrennt von `dump`, damit die Reihenfolge stimmen kann: schreiben, prüfen (das braucht
    die Klartextdateien), **dann** verschlüsseln. Ein Backup, das verschlüsselt und
    beschädigt ist, fällt sonst erst beim Restore auf — im schlechtesten Moment.
    """
    settings = get_settings()
    recipe = Recipe.from_settings(settings)
    if not recipe.enabled:
        log.info("Keine Verschluesselung konfiguriert — nichts zu tun.")
        return 0
    if not target.is_dir():
        log.error("%s ist kein Verzeichnis — schon verschluesselt?", target)
        return 1

    import json

    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    rows = sum(int(entry.get("rows", 0)) for entry in manifest.get("tables", []))
    datei = await encrypt(target, recipe, rows=rows, images=int(manifest.get("images", 0)))
    log.info("%s: %s", recipe.describe, datei.name)

    ergebnis = await check(datei, recipe)
    for problem in ergebnis.problems:
        log.error("%s", problem)
    log.info("%s", ergebnis.note)
    return 0 if ergebnis.no_problems_found else 1


async def command_check_encrypted(target: Path) -> int:
    """Prüft ein verschlüsseltes Backup — so weit es hier geht.

    Ohne Schlüssel: die Prüfsumme aus dem Manifest daneben, also Beschädigung. Mit
    Passphrase auch der Inhalt. Im Empfänger-Betrieb sagt die Ausgabe ausdrücklich, was
    **nicht** geprüft wurde — „in Ordnung" wäre dort die gefährlichere Antwort.
    """
    recipe = Recipe.from_settings(get_settings())
    ergebnis = await check(target, recipe)
    for problem in ergebnis.problems:
        log.error("%s", problem)
    log.info("%s", ergebnis.note)
    if ergebnis.fully_checked:
        log.info("Vollstaendig geprueft: Datei und Inhalt.")
    elif ergebnis.no_problems_found:
        log.warning("Kein Problem gefunden — aber **nicht** vollstaendig geprueft.")
    return 0 if ergebnis.no_problems_found else 1


async def command_fetch_s3(key: str, target: Path) -> int:
    """Lädt ein Backup vom S3-Ziel herunter (WP-037c2, Gegenstück zum automatischen Upload).

    Speichert nur die Datei — `check-encrypted`/`restore` funktionieren danach unverändert
    auf dem lokalen Pfad, dieselben Kommandos wie bei einem lokal geschriebenen Backup.
    Kein neuer Restore-Weg, nur ein neuer Weg, an die Datei zu kommen.
    """
    target_config = S3Target.from_settings(get_settings())
    if target_config is None:
        log.error(
            "Kein S3-Ziel konfiguriert (MOTHERPLANT_BACKUP_S3_BUCKET fehlt) — es gibt nichts, "
            "von dem geladen werden könnte."
        )
        return 1
    client = target_config.client()
    target.parent.mkdir(parents=True, exist_ok=True)
    await client.get_object(key, target)
    log.info("Heruntergeladen: s3://%s/%s -> %s", target_config.bucket, key, target)
    return 0


def command_check(target: Path) -> int:
    problems = verify_files(target)
    if problems:
        for problem in problems:
            log.error("%s", problem)
        return 1
    log.info("Dateien und Pruefsummen in Ordnung.")
    return 0


async def command_verify(target: Path) -> int:
    """Spielt das Backup in eine Wegwerf-Datenbank zurück und vergleicht.

    **Der teure Teil der Prüfung, und der einzige, der etwas beweist.** Er fällt auf,
    wenn eine Tabelle fehlt, eine Fremdschlüssel-Reihenfolge nicht stimmt oder ein Wert
    beim Schreiben verlorenging — Dinge, die eine Prüfsumme nicht sieht, weil die Datei ja
    zu sich selbst passt.
    """
    settings = get_settings()
    problems = verify_files(target)
    if problems:
        for problem in problems:
            log.error("%s", problem)
        return 1

    source_url = str(settings.database_url)
    admin_url = _with_database(source_url, "postgres")
    verify_url = _with_database(source_url, VERIFY_DATABASE)

    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{VERIFY_DATABASE}"'))
            await connection.execute(text(f'CREATE DATABASE "{VERIFY_DATABASE}"'))
    finally:
        await admin.dispose()

    # Das Schema kommt aus den Migrationen (ADR-0012) — inklusive Hypertables und
    # Continuous Aggregates, die kein INSERT wiederherstellen würde.
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        "upgrade",
        "head",
        cwd="/app",
        env={**_environment(), "MOTHERPLANT_DATABASE_URL": verify_url},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    if process.returncode != 0:
        log.error("Migration der Pruefdatenbank fehlgeschlagen: %s", stderr.decode()[-800:])
        return 1

    expected = await _counts_of_manifest(target)
    engine_settings = get_settings().model_copy(update={"database_url": verify_url})
    database = Database(engine_settings)
    try:
        async with database.session_factory() as session:
            loaded = await restore(session, target, media_root=None)
            actual = await row_counts(session)
            orphans = await _orphans(session, target)
    finally:
        await database.close()

    failures = []
    for name, rows in expected.items():
        if actual.get(name, 0) != rows:
            failures.append(f"{name}: {actual.get(name, 0)} geladen, {rows} erwartet")
    if orphans:
        failures.append(
            f"{orphans} Bildzeilen ohne Datei — ein Restore ergaebe kaputte Bilder " f"(ADR-0009)."
        )

    if failures:
        for failure in failures:
            log.error("%s", failure)
        return 1

    log.info(
        "Zurueckgespielt und geprueft: %d Zeilen in %d Tabellen stimmen.",
        sum(actual.values()),
        len(loaded),
    )
    log.info("Pruefdatenbank '%s' bleibt zum Nachsehen stehen.", VERIFY_DATABASE)
    return 0


def _environment() -> dict[str, str]:
    import os

    return dict(os.environ)


async def _counts_of_manifest(target: Path) -> dict[str, int]:
    import json

    document = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    return {entry["name"]: entry["rows"] for entry in document["tables"]}


async def _orphans(session: object, target: Path) -> int:
    """Bildzeilen, deren Datei im Backup fehlt.

    Gefragt wird gegen den **Backup-Ordner** und nicht gegen das laufende Volume: geprüft
    wird, ob dieses Backup vollständig ist, nicht ob die Anlage gerade in Ordnung ist.
    """
    from sqlalchemy import select

    from media.models import Image

    rows = list((await session.scalars(select(Image.path))).all())  # type: ignore[attr-defined]
    media = target / "media"
    return sum(1 for path in rows if not (media / path).exists())


async def command_restore(target: Path, force: bool) -> int:
    """Spielt ein Backup in die **laufende** Installation zurück.

    **Ohne `--force` passiert nichts** — die Antwort nennt stattdessen, was verloren ginge:
    die Zeilen, die jetzt da sind, und alles, was nach dem Backup entstanden ist. Dieselbe
    Haltung wie beim Löschen mit Historie (WP-043): eine Warnung ohne Zahl liest man weg.

    Ein Restore **ersetzt**, er führt nicht zusammen. Wer glaubt, er ergänze nur
    Fehlendes, verliert alles, was danach entstand — und zwar in dem Moment, in dem er Daten
    retten will.
    """
    settings = get_settings()
    problems = verify_files(target)
    if problems:
        for problem in problems:
            log.error("%s", problem)
        log.error("Kein Restore aus einem fehlerhaften Backup.")
        return 1

    created = created_at_of(target)
    database = Database(settings)
    try:
        async with database.session_factory() as session:
            current = await row_counts(session)
            newer = await _rows_after(session, created) if created is not None else 0

            if not force:
                total = sum(current.values())
                log.warning(
                    "Dieses Backup wuerde %d Zeilen in der laufenden Installation " "ersetzen.",
                    total,
                )
                if created is not None:
                    log.warning("Backup vom %s.", created.isoformat())
                if newer:
                    log.warning(
                        "Davon sind %d Zeilen **nach** dem Backup entstanden — sie sind "
                        "danach weg.",
                        newer,
                    )
                log.warning(
                    "Ein Restore ersetzt, er fuehrt nicht zusammen. Mit --force ausfuehren."
                )
                return 2

            loaded = await restore(session, target, media_root=settings.media_root)
    finally:
        await database.close()

    log.info("Zurueckgespielt: %d Zeilen in %d Tabellen.", sum(loaded.values()), len(loaded))
    log.info(
        "Continuous Aggregates sind jetzt leer und fuellen sich ueber ihre Refresh-Policy; "
        "lesend faellt das nicht auf (WP-045)."
    )
    return 0


async def _rows_after(session: object, moment: object) -> int:
    """Zeilen, die nach dem Backup entstanden sind — soweit sie einen Zeitstempel haben.

    Nur eine Näherung, und als solche benannt: nicht jede Tabelle hat `created_at`. Sie
    beantwortet die Frage, die zählt („verliere ich etwas Neues?"), und niemand soll sie
    für eine Bilanz halten.
    """
    from sqlalchemy import func, select

    from grow.models import GrowEvent
    from sensors.models import Measurement

    total = 0
    for column in (GrowEvent.occurred_at, Measurement.time):
        found = await session.scalar(  # type: ignore[attr-defined]
            select(func.count()).select_from(column.parent.class_).where(column > moment)
        )
        total += int(found or 0)
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=("dump", "check", "verify", "restore", "encrypt", "check-encrypted", "fetch-s3"),
    )
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument(
        "--force",
        action="store_true",
        help="beim Restore: wirklich ausfuehren und die jetzigen Daten ersetzen",
    )
    parser.add_argument(
        "--defer-encryption",
        action="store_true",
        help=(
            "beim Dump: noch nicht verschluesseln. Fuer den Ablauf schreiben -> pruefen -> "
            "verschluesseln, weil die Pruefung die Klartextdateien braucht."
        ),
    )
    parser.add_argument(
        "--key",
        help="bei fetch-s3: Schluessel im Bucket, z. B. motherplant/2026-08/20260828.tar.gpg",
    )
    parser.add_argument(
        "--no-media",
        action="store_true",
        help=(
            "beim Dump: Bilder auslassen, nur Datenbanktabellen sichern. Fuer ein kleines, "
            "schnelles Offsite-Ziel wie Google Drive (WP-462) — Bilder bleiben lokal."
        ),
    )
    arguments = parser.parse_args()

    configure_logging(level="INFO", fmt="text")
    if arguments.command == "dump":
        return asyncio.run(
            command_dump(
                arguments.target,
                encrypt_it=not arguments.defer_encryption,
                with_media=not arguments.no_media,
            )
        )
    if arguments.command == "check":
        return command_check(arguments.target)
    if arguments.command == "encrypt":
        return asyncio.run(command_encrypt(arguments.target))
    if arguments.command == "check-encrypted":
        return asyncio.run(command_check_encrypted(arguments.target))
    if arguments.command == "restore":
        return asyncio.run(command_restore(arguments.target, arguments.force))
    if arguments.command == "fetch-s3":
        if not arguments.key:
            parser.error("fetch-s3 braucht --key")
        return asyncio.run(command_fetch_s3(arguments.key, arguments.target))
    return asyncio.run(command_verify(arguments.target))


if __name__ == "__main__":
    raise SystemExit(main())
