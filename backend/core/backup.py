"""Backup und Wiederherstellung (Spec §65, ADR-0012, WP-037a).

**Die Anlage sichert sich selbst, ohne `pg_dump`.** Die Abwägung steht in ADR-0012; kurz:
`postgresql-client` kostet 85 MB im Image und liefert eine Version, die nicht zum Server
passt, und das passende `pg_dump` im Datenbank-Container wäre nur über den Docker-Socket
erreichbar.

Ein Backup besteht aus drei Teilen:

1. `manifest.json` — Zeilenzahlen, Schema-Version, Zeitpunkt, Prüfsummen
2. `data/<tabelle>.ndjson` — je Tabelle eine Zeile je Datensatz
3. `media/` — die Bilddateien (ADR-0009)

**Das Schema kommt aus den Migrationen, nicht aus dem Backup.** Alembic ist die Wahrheit
über die Struktur — inklusive Hypertables, Continuous Aggregates und Policies, die kein
`INSERT` wiederherstellen würde. Ein Restore heisst darum: leere Datenbank,
`alembic upgrade head`, Daten laden.

**Die Tabellenliste kommt aus `Base.metadata.sorted_tables`.** Damit ist jede neue Tabelle
automatisch dabei, und die Reihenfolge stimmt (topologisch nach Fremdschlüsseln). Eine
handgeschriebene Liste hätte irgendwann eine Tabelle vergessen — und man merkt es beim
Restore, also im schlechtesten Moment.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Table, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import core.registry  # noqa: F401 — registriert alle ORM-Modelle
from core.database import Base
from core.logging import get_logger

log = get_logger(__name__)

FORMAT_VERSION = 1
CHUNK_ROWS = 2_000
"""Wie viele Zeilen je Block geschrieben oder geladen werden.

Dieselbe Größe wie im Export: der Speicherbedarf hängt nicht an der Zahl der Zeilen, und
das ist bei 2,3 Millionen Messwerten je Grow der ganze Punkt.
"""


SKIPPED_TABLES: frozenset[str] = frozenset({"app_session"})
"""Tabellen, die **nicht** ins Backup gehen — und warum.

* `app_session` — angemeldete Sitzungen (WP-031a). Ein zurückgespieltes Sitzungstoken ist
  entweder abgelaufen oder gehört zu einem Browser, der längst weg ist; im besten Fall
  nutzlos, im schlechtesten eine Sitzung, die nach einem Restore wieder gilt, obwohl jemand
  sich abgemeldet hatte.

**`app_user` bleibt drin, mit Absicht** — ein Restore ohne Benutzer sperrt aus, und das ist
bei einer Anlage im Heimnetz eine Sackgasse. Das heisst aber: **ein Backup enthält
Passwort-Hashes.** Sie sind mit 600 000 Runden PBKDF2 gehasht (ADR-0013) und damit kein
Klartext, aber eine Backupdatei ist trotzdem etwas, das nicht offen herumliegen sollte —
Verschlüsselung ist WP-037c.
"""


def tables() -> tuple[Table, ...]:
    """Alle Tabellen in Abhängigkeitsreihenfolge, ausser den übersprungenen.

    `sorted_tables` sortiert topologisch nach Fremdschlüsseln — beim Laden muss `grow` vor
    `zone` kommen, sonst schlägt der Fremdschlüssel fehl. Beim Leeren umgekehrt.
    """
    return tuple(table for table in Base.metadata.sorted_tables if table.name not in SKIPPED_TABLES)


@dataclass(frozen=True, slots=True)
class TableResult:
    name: str
    rows: int
    sha256: str


@dataclass(slots=True)
class BackupResult:
    """Was ein Backup enthält."""

    path: Path
    created_at: datetime
    schema_version: str | None
    tables: list[TableResult] = field(default_factory=list)
    images: int = 0
    bytes_total: int = 0

    @property
    def row_total(self) -> int:
        return sum(table.rows for table in self.tables)


def _jsonable(value: object) -> Any:
    """Ein Wert in etwas, das JSON trägt — **ohne Informationsverlust**.

    Zeitpunkte als ISO 8601 (mit Zeitzone), `date` als Datum, `Decimal` als Text. Alles
    andere wäre ein Backup, das beim Laden rät.
    """
    from datetime import date, time
    from decimal import Decimal
    from enum import Enum
    from uuid import UUID

    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        import base64

        return {"__bytes__": base64.b64encode(value).decode("ascii")}
    return value


def _loader(column: Any) -> Any:
    """Die Umkehrfunktion zu `_jsonable` — **hergeleitet aus dem Spaltentyp**.

    Ohne sie ist das Backup unbrauchbar, und zwar auf die unauffälligste Weise: die Dateien
    sind vollständig, die Prüfsummen stimmen, und der Restore scheitert an
    „invalid input for query argument: '2026-08-26T16:09:05+00:00' (expected a datetime)".
    Genau das ist beim ersten Lauf passiert — der Dump sah perfekt aus.

    Der Typ steht in `table.columns`, also wird er dort gelesen und nicht geraten.
    """
    from datetime import date, time

    from sqlalchemy import Date, DateTime, Enum, LargeBinary, Time

    kind = column.type

    if isinstance(kind, DateTime):
        return lambda value: None if value is None else datetime.fromisoformat(value)
    if isinstance(kind, Date):
        return lambda value: None if value is None else date.fromisoformat(value)
    if isinstance(kind, Time):
        return lambda value: None if value is None else time.fromisoformat(value)
    if isinstance(kind, Enum) and getattr(kind, "enum_class", None) is not None:
        enum_class = kind.enum_class

        # Gespeichert wird der **Wert** (`manual`), nicht der Name (`MANUAL`): so ist die
        # Datei lesbar. Zurück geht es über den Enum-Konstruktor, der genau das nimmt.
        return lambda value: None if value is None else enum_class(value)
    if isinstance(kind, LargeBinary):
        import base64

        return lambda value: (None if value is None else base64.b64decode(value["__bytes__"]))
    return lambda value: value


async def dump(
    session: AsyncSession,
    target: Path,
    *,
    media_root: Path | None = None,
    now: datetime | None = None,
) -> BackupResult:
    """Schreibt ein Backup nach `target`.

    Blockweise: eine Tabelle mit 2,3 Millionen Zeilen wird nie ganz in den Speicher geholt.

    Die **Prüfsumme je Tabelle** ist keine Zierde: sie ist der einzige Weg, ein
    beschädigtes Backup zu erkennen, **bevor** man es braucht. Gerechnet wird sie über die
    geschriebenen Bytes, also über genau das, was auf der Platte liegt.
    """
    created = now or datetime.now(UTC)
    target.mkdir(parents=True, exist_ok=True)
    data = target / "data"
    data.mkdir(exist_ok=True)

    results: list[TableResult] = []
    total_bytes = 0
    for table in tables():
        digest = hashlib.sha256()
        rows = 0
        path = data / f"{table.name}.ndjson"
        with path.open("w", encoding="utf-8") as handle:
            result = await session.stream(select(table).execution_options(stream_results=True))
            async for block in result.partitions(CHUNK_ROWS):
                for row in block:
                    record = {
                        column.name: _jsonable(value)
                        for column, value in zip(table.columns, row, strict=True)
                    }
                    line = json.dumps(record, ensure_ascii=False) + "\n"
                    handle.write(line)
                    digest.update(line.encode("utf-8"))
                    rows += 1
        total_bytes += path.stat().st_size
        results.append(TableResult(name=table.name, rows=rows, sha256=digest.hexdigest()))

    images = 0
    if media_root is not None and media_root.exists():
        media_target = target / "media"
        if media_target.exists():
            shutil.rmtree(media_target)
        shutil.copytree(media_root, media_target)
        images = sum(1 for path in media_target.rglob("*") if path.is_file())
        total_bytes += sum(
            path.stat().st_size for path in media_target.rglob("*") if path.is_file()
        )

    schema_version = await session.scalar(text("SELECT version_num FROM alembic_version"))
    backup = BackupResult(
        path=target,
        created_at=created,
        schema_version=str(schema_version) if schema_version is not None else None,
        tables=results,
        images=images,
        bytes_total=total_bytes,
    )
    (target / "manifest.json").write_text(
        json.dumps(manifest(backup), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info(
        "Backup geschrieben",
        extra={
            "pfad": str(target),
            "zeilen": backup.row_total,
            "bilder": images,
            "bytes": total_bytes,
        },
    )
    return backup


def manifest(backup: BackupResult) -> dict[str, Any]:
    """Das Begleitpapier eines Backups.

    Es nennt die **Schema-Version**, und das ist der wichtigste Eintrag: die Daten passen
    nur zu einer Datenbank, die auf denselben Stand migriert ist. Ein Backup ohne diese
    Angabe lässt genau die Frage offen, die beim Restore zählt.
    """
    return {
        "format_version": FORMAT_VERSION,
        "created_at": backup.created_at.isoformat(),
        "schema_version": backup.schema_version,
        "tables": [
            {"name": table.name, "rows": table.rows, "sha256": table.sha256}
            for table in backup.tables
        ],
        "row_total": backup.row_total,
        "images": backup.images,
        "bytes_total": backup.bytes_total,
        "restore": (
            "Reihenfolge: leere Datenbank anlegen, 'alembic upgrade head' auf die unten "
            "genannte Schema-Version, dann die Daten laden. Das Schema kommt aus den "
            "Migrationen und nicht aus diesem Backup (ADR-0012)."
        ),
        "media_note": (
            "Der Ordner 'media' gehört dazu: Bilder liegen als Dateien, die Datenbank hält "
            "nur ihre Metadaten (ADR-0009). Wer nur die Daten zurückspielt, bekommt einen "
            "Grow mit lauter kaputten Bildern."
        ),
    }


def verify_files(target: Path) -> list[str]:
    """Prüft ein Backup gegen sein eigenes Manifest — **ohne Datenbank**.

    Der billige Teil der Prüfung: sind alle Dateien da, stimmen die Prüfsummen. Er läuft
    in Sekunden und fängt den häufigsten Fall (halb kopiert, abgebrochen, kaputte Platte).
    Der teure Teil ist `restore` in eine Wegwerf-Datenbank.
    """
    problems: list[str] = []
    manifest_path = target / "manifest.json"
    if not manifest_path.exists():
        return [f"Kein Manifest in {target} — das ist kein Backup dieses Formats."]

    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    if document.get("format_version") != FORMAT_VERSION:
        problems.append(
            f"Format {document.get('format_version')} statt {FORMAT_VERSION} — "
            f"dieses Backup stammt aus einer anderen Fassung."
        )

    for entry in document.get("tables", []):
        path = target / "data" / f"{entry['name']}.ndjson"
        if not path.exists():
            problems.append(f"{entry['name']}: Datei fehlt")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            problems.append(
                f"{entry['name']}: Prüfsumme weicht ab — die Datei ist beschädigt oder "
                f"wurde verändert."
            )

    if document.get("images"):
        found = sum(1 for path in (target / "media").rglob("*") if path.is_file())
        if found != document["images"]:
            problems.append(
                f"Bilder: {found} Dateien gefunden, {document['images']} erwartet. "
                f"Ein Restore ergäbe kaputte Bilder (ADR-0009)."
            )
    return problems


async def restore(
    session: AsyncSession,
    source: Path,
    *,
    media_root: Path | None = None,
) -> dict[str, int]:
    """Lädt ein Backup in eine **migrierte** Datenbank.

    Setzt voraus, dass das Schema steht (`alembic upgrade head`) — das Backup enthält
    keines (ADR-0012).

    Geleert wird in umgekehrter Abhängigkeitsreihenfolge, geladen in der richtigen. Ein
    `TRUNCATE ... CASCADE` wäre kürzer und würde stillschweigend mehr löschen, als hier
    steht.

    **Diese Funktion löscht Daten.** Sie ist für eine leere oder eine Wegwerf-Datenbank
    gedacht; der Weg in eine laufende Installation gehört zu WP-037b und braucht eine
    Rückfrage, die den Verlust benennt.
    """
    loaded: dict[str, int] = {}

    for table in reversed(tables()):
        await session.execute(table.delete())

    for table in tables():
        path = source / "data" / f"{table.name}.ndjson"
        if not path.exists():
            loaded[table.name] = 0
            continue
        loaders = {column.name: _loader(column) for column in table.columns}
        block: list[dict[str, Any]] = []
        count = 0
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = json.loads(line)
                block.append(
                    {
                        key: loaders.get(key, lambda value: value)(value)
                        for key, value in record.items()
                    }
                )
                if len(block) >= CHUNK_ROWS:
                    await session.execute(insert(table), block)
                    count += len(block)
                    block = []
        if block:
            await session.execute(insert(table), block)
            count += len(block)
        loaded[table.name] = count

    await session.commit()

    if media_root is not None:
        media_source = source / "media"
        if media_source.exists():
            media_root.mkdir(parents=True, exist_ok=True)
            for path in media_source.rglob("*"):
                if not path.is_file():
                    continue
                relative = path.relative_to(media_source)
                destination = media_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)

    log.info("Backup geladen", extra={"pfad": str(source), "zeilen": sum(loaded.values())})
    return loaded


async def row_counts(session: AsyncSession) -> dict[str, int]:
    """Zeilen je Tabelle — für den Vergleich vor und nach einem Restore."""
    counts: dict[str, int] = {}
    for table in tables():
        counts[table.name] = int(await session.scalar(select(func.count()).select_from(table)) or 0)
    return counts


# ── Zeitplan und Aufbewahrung (WP-037b) ────────────────────────────────────────

STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
"""Namensformat eines Backup-Ordners.

Sortierbar als Text und in UTC — damit ist „das neueste" eine Sortierung und keine
Interpretation. Ein Ordner mit Ortszeit im Namen wäre zweimal im Jahr nicht eindeutig.
"""


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(STAMP_FORMAT)


ENCRYPTED_SUFFIX = ".tar.gpg"
ENCRYPTED_MANIFEST_SUFFIX = ".manifest.json"
"""Wie `core/encryption.py` ein verschlüsseltes Backup benennt (`SUFFIX`, `MANIFEST_SUFFIX`).

Hier wiederholt statt importiert: `core/encryption.py` ist ein Blatt ohne Rückverweis auf
dieses Modul, und ein Import in die andere Richtung würde einen Kreis erzeugen."""


def _encrypted_manifest(path: Path) -> Path:
    return path.with_name(path.name.removesuffix(ENCRYPTED_SUFFIX) + ENCRYPTED_MANIFEST_SUFFIX)


def existing(directory: Path) -> list[Path]:
    """Alle Backups in `directory`, ältestes zuerst — unverschlüsselte **und** verschlüsselte.

    Erkannt wird ein Backup an seinem Manifest, nicht am Namen: ein halb kopierter Ordner
    ohne Manifest ist kein Backup und darf beim Aufräumen nicht als eines zählen. Ein
    verschlüsseltes Backup ist die Datei `<zeitstempel>.tar.gpg` **mit** ihrem
    `<zeitstempel>.manifest.json` daneben (WP-037c1).

    **Bis WP-463a kannte diese Funktion nur Verzeichnisse.** Mit eingeschalteter
    Verschlüsselung gab es dadurch nie ein „neuestes Backup" (der Zeitplan hielt jedes
    Mal ein Backup für fällig) und `prune()` löschte nie etwas.
    """
    if not directory.exists():
        return []

    def ist_backup(path: Path) -> bool:
        # **Ein Eintrag ohne Leserechte ist kein Backup, sondern fremd.** `/backups` teilt
        # sich mit anderem, das dort nichts mit dieser Funktion zu tun hat (etwa ein
        # `.gnupg`-Home ohne Zugriffsrechte fuer diesen Container) — ein `PermissionError`
        # beim Nachsehen darf darum nicht die ganze `/health`-Antwort zu Fall bringen,
        # sondern heisst nur: dieser Eintrag zaehlt hier nicht.
        try:
            if path.is_dir():
                return (path / "manifest.json").exists()
            return (
                path.is_file()
                and path.name.endswith(ENCRYPTED_SUFFIX)
                and _encrypted_manifest(path).exists()
            )
        except OSError:
            return False

    found = [path for path in directory.iterdir() if ist_backup(path)]
    return sorted(found, key=lambda path: path.name)


SCHEDULED_NAME = re.compile(r"^\d{8}T\d{6}Z(\.tar\.gpg)?$")
"""Der Name eines Backups, das der Zeitplan selbst angelegt hat: `20261103T214010Z`.

Alles andere in `/backups` — etwa `migration-20261010T064828Z` — hat ein Mensch angelegt und
gehört ihm. Es bleibt zur Wiederherstellung sichtbar (`existing`), zählt aber **weder für den
Zeitplan noch fürs Aufräumen**."""


def scheduled(directory: Path) -> list[Path]:
    """Die Backups des Zeitplans, ältestes zuerst.

    **Der Anlass:** `existing()` sortiert nach dem Namen, und `migration-…` steht alphabetisch
    hinter jeder Ziffernfolge. Damit hielt `newest()` ein Migrations-Backup vom Oktober für das
    neueste, der Zeitplan fand es „älter als der letzte Termin" und sicherte **alle fünf
    Minuten** — 385 MB je Lauf, mit Druck auf Platte und Arbeitsspeicher der Anlage.
    """
    return [path for path in existing(directory) if SCHEDULED_NAME.match(path.name)]


def newest(directory: Path) -> Path | None:
    found = scheduled(directory)
    return found[-1] if found else None


def created_at_of(path: Path) -> datetime | None:
    """Zeitpunkt eines Backups — aus dem **Manifest**, nicht aus dem Namen.

    Der Name ist bequem, das Manifest ist die Wahrheit: ein umbenannter Ordner soll den
    Zeitplan nicht durcheinanderbringen.
    """
    manifest_path = _encrypted_manifest(path) if path.is_file() else path / "manifest.json"
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
        return datetime.fromisoformat(document["created_at"])
    except (OSError, KeyError, ValueError):
        return None


def size_of(path: Path) -> int:
    """Grösse eines Backups in Bytes (Verzeichnis: Summe aller Dateien; sonst Datei + Manifest)."""
    try:
        if path.is_dir():
            return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
        manifest = _encrypted_manifest(path)
        return path.stat().st_size + (manifest.stat().st_size if manifest.exists() else 0)
    except OSError:
        return 0


def encrypted(path: Path) -> bool:
    return path.is_file()


def free_gb(directory: Path) -> float:
    """Freier Platz am Ziel, in Gigabyte."""
    probe = directory if directory.exists() else directory.parent
    return shutil.disk_usage(probe).free / 1024**3


def prune(directory: Path, keep: int) -> list[str]:
    """Löscht die ältesten Backups, bis nur `keep` übrig sind.

    **Nie das letzte.** `keep` unter 1 wird als 1 behandelt: eine Konfiguration, die aus
    Versehen alle Backups löscht, wäre schlimmer als eine volle Platte — die volle Platte
    merkt man.

    Zurück kommen die Namen der gelöschten Backups. Sie werden geloggt, denn ein
    stillschweigend gelöschtes Backup ist von einem nie erstellten nicht zu unterscheiden.
    """
    keep = max(1, keep)
    found = scheduled(directory)
    removed: list[str] = []
    for path in found[: max(0, len(found) - keep)]:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            _encrypted_manifest(path).unlink(missing_ok=True)
            path.unlink(missing_ok=True)
        removed.append(path.name)
    if removed:
        log.info("Alte Backups entfernt", extra={"entfernt": removed, "behalten": keep})
    return removed
