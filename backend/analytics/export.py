"""Datenexport (Spec §64, §75, WP-036a).

§64: **alle Daten gehören dem Benutzer**, und keine Vendor-Lock-in-Datenbank. Dieses Modul
schreibt sie in Formate, die jedes Werkzeug liest — CSV und NDJSON, mit dokumentierten
Spalten.

**Streaming ist die Bedingung, nicht die Optimierung.** Ein Grow über 90 Tage mit drei
Sensoren im 10-Sekunden-Takt sind rund 2,3 Millionen Messwerte, als CSV etwa 150 MB. Wer
das in eine Liste liest, bevor er antwortet, sprengt den Speicher einer Box in
Raspberry-Pi-Klasse (ADR-0001). Darum liefert jeder Exporter einen **asynchronen
Generator**, und die Abfrage läuft mit `stream_results` in Blöcken.

**NDJSON statt JSON-Array.** Eine Zeile je Datensatz lässt sich streamen und zeilenweise
lesen; ein Array müsste der Empfänger ganz im Speicher halten — das Problem wäre nur
verschoben.

**Jede Zeile trägt ihre Einheit.** Eine Spalte `value` ohne `unit` ist eine Zahl ohne
Aussage, und in einem Export, den jemand in einem Jahr öffnet, ist das nicht mehr
rekonstruierbar.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.models import AuditEntry
from core.logging import get_logger
from devices.models import DeviceOutput
from grow.models import CostEntry, Grow, GrowEvent
from sensors.models import Measurement

log = get_logger(__name__)

CHUNK_ROWS = 2_000
"""Wie viele Zeilen je Block aus der Datenbank geholt werden.

Zweitausend ist ein Kompromiss: kleiner heisst mehr Rundreisen zur Datenbank, größer
heisst mehr Speicher je Block. Bei rund 100 Byte je Zeile sind das 200 KB — unabhängig
davon, ob der Export 100 oder 2,3 Millionen Zeilen hat, und das ist der Punkt.
"""


@dataclass(frozen=True, slots=True)
class Dataset:
    """Eine exportierbare Tabelle.

    `description` ist **Benutzertext**: sie steht im Manifest und in der Oberfläche. Darum
    mit Umlauten und ohne Markdown — dieselbe Lehre wie bei den 409-Meldungen in WP-041a,
    wo Entwicklersprache in der Oberfläche stand.

    `columns` steht **hier** und nicht im Endpunkt: die Reihenfolge der Spalten ist Teil des
    Formats, und ein Export, dessen Spalten je nach Aufrufweg wandern, ist nicht
    weiterverarbeitbar.
    """

    name: str
    columns: tuple[str, ...]
    description: str


DATASETS: tuple[Dataset, ...] = (
    Dataset(
        name="measurements",
        columns=(
            "time",
            "sensor_id",
            "sensor_type_id",
            "zone_id",
            "unit",
            "value",
            "quality",
        ),
        description="Messwerte der Sensoren (Spec §14). Die größte Tabelle.",
    ),
    Dataset(
        name="device_output",
        columns=(
            "time",
            "device_id",
            "power",
            "output",
            "power_w",
            "energy_wh",
            "energy_estimated",
            "on_seconds",
        ),
        description=(
            "Gerätezustände und Energie (Spec §39). Die Spalte energy_estimated sagt, ob "
            "die Energie gemessen oder aus der Nennleistung geschätzt ist."
        ),
    ),
    Dataset(
        name="events",
        columns=(
            "occurred_at",
            "type",
            "source",
            "title",
            "note",
            "zone_id",
            "subject_type",
            "subject_id",
            "payload",
        ),
        description="Ereignisse und Notizen (Spec §16, §25), manuelle und automatische.",
    ),
    Dataset(
        name="audit",
        columns=(
            "occurred_at",
            "actor_type",
            "actor_id",
            "subject_type",
            "subject_id",
            "action",
            "value_before",
            "value_after",
            "outcome",
            "reason",
            "automation_name",
            "repeat_count",
        ),
        description=(
            "Protokoll (Spec §56): wer was warum getan hat. Die Spalte repeat_count fasst "
            "anhaltende Zustände zu einem Eintrag zusammen."
        ),
    ),
    Dataset(
        name="costs",
        columns=("occurred_on", "category", "label", "amount", "quantity", "unit", "note"),
        description="Kostenposten (Spec §40). Strom steht nicht darin — er wird gerechnet.",
    ),
)

BY_NAME = {dataset.name: dataset for dataset in DATASETS}


def _query(name: str, grow_id: str, since: datetime | None, until: datetime | None) -> Select[Any]:
    """Die Abfrage einer Tabelle, auf einen Grow und optional einen Zeitraum begrenzt.

    Sortiert wird immer nach Zeit: ein Export ohne verlässliche Reihenfolge zwingt den
    Empfänger, alles zu laden und selbst zu sortieren — womit das Streaming nichts mehr
    wert wäre.
    """
    if name == "measurements":
        measurements = select(
            Measurement.time,
            Measurement.sensor_id,
            Measurement.sensor_type_id,
            Measurement.zone_id,
            Measurement.unit,
            Measurement.value,
            Measurement.quality,
        ).where(Measurement.grow_id == grow_id)
        return _window(measurements, Measurement.time, since, until).order_by(Measurement.time)

    if name == "device_output":
        outputs = select(
            DeviceOutput.time,
            DeviceOutput.device_id,
            DeviceOutput.power,
            DeviceOutput.output,
            DeviceOutput.power_w,
            DeviceOutput.energy_wh,
            DeviceOutput.energy_estimated,
            DeviceOutput.on_seconds,
        ).where(DeviceOutput.grow_id == grow_id)
        return _window(outputs, DeviceOutput.time, since, until).order_by(DeviceOutput.time)

    if name == "events":
        events = select(
            GrowEvent.occurred_at,
            GrowEvent.type,
            GrowEvent.source,
            GrowEvent.title,
            GrowEvent.note,
            GrowEvent.zone_id,
            GrowEvent.subject_type,
            GrowEvent.subject_id,
            GrowEvent.payload,
        ).where(GrowEvent.grow_id == grow_id)
        return _window(events, GrowEvent.occurred_at, since, until).order_by(GrowEvent.occurred_at)

    if name == "audit":
        audit = select(
            AuditEntry.occurred_at,
            AuditEntry.actor_type,
            AuditEntry.actor_id,
            AuditEntry.subject_type,
            AuditEntry.subject_id,
            AuditEntry.action,
            AuditEntry.value_before,
            AuditEntry.value_after,
            AuditEntry.outcome,
            AuditEntry.reason,
            AuditEntry.automation_name,
            AuditEntry.repeat_count,
        ).where(AuditEntry.grow_id == grow_id)
        return _window(audit, AuditEntry.occurred_at, since, until).order_by(AuditEntry.occurred_at)

    if name == "costs":
        costs_query = select(
            CostEntry.occurred_on,
            CostEntry.category,
            CostEntry.label,
            CostEntry.amount,
            CostEntry.quantity,
            CostEntry.unit,
            CostEntry.note,
        ).where(CostEntry.grow_id == grow_id)
        return costs_query.order_by(CostEntry.occurred_on)

    raise KeyError(name)


def _window(
    query: Select[Any], column: Any, since: datetime | None, until: datetime | None
) -> Select[Any]:
    if since is not None:
        query = query.where(column >= since)
    if until is not None:
        query = query.where(column <= until)
    return query


def _cell(value: object) -> str:
    """Ein Wert als Text — für CSV.

    Zeitpunkte in ISO 8601 und **UTC**, wie überall im Projekt. `None` wird zur leeren
    Zelle und nicht zu „None": ein Export, den ein Tabellenprogramm liest, soll dort eine
    leere Zelle zeigen und keinen Text.
    """
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _jsonable(value: object) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        # **Betrag als Text, nicht als JSON-Zahl** (Review P2-2). Dieselbe Entscheidung wie
        # im Backup (`core/backup.py`), und aus demselben Grund: eine JSON-Zahl ist in fast
        # jedem Empfänger ein `double`, und dann wäre die Genauigkeit genau dort wieder weg,
        # wo der Export sie hintragen soll. `"43.40"` ist eindeutig.
        return str(value)
    if isinstance(value, dict | list | str | int | float | bool) or value is None:
        return value
    return str(value)


async def rows(
    session: AsyncSession,
    name: str,
    *,
    grow_id: str,
    since: datetime | None = None,
    until: datetime | None = None,
) -> AsyncIterator[Sequence[Any]]:
    """Liest eine Tabelle in Blöcken.

    `stream_results` hält den Cursor auf der Datenbankseite offen; ohne das lädt der
    Treiber die ganze Ergebnismenge, und der Generator wäre ein Streaming-Etikett auf einem
    Speicherfresser.
    """
    query = _query(name, grow_id, since, until)
    result = await session.stream(query.execution_options(stream_results=True))
    async for block in result.partitions(CHUNK_ROWS):
        for row in block:
            yield tuple(row)


async def as_csv(
    session: AsyncSession,
    name: str,
    *,
    grow_id: str,
    since: datetime | None = None,
    until: datetime | None = None,
) -> AsyncIterator[str]:
    """CSV mit Kopfzeile, blockweise.

    Geschrieben mit `csv.writer` und nicht per `",".join`: ein Notiztext mit Komma,
    Anführungszeichen oder Zeilenumbruch zerstört sonst die Datei, und genau solche Texte
    stehen in `events.note`.
    """
    dataset = BY_NAME[name]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")

    writer.writerow(dataset.columns)
    yield _drain(buffer)

    count = 0
    async for row in rows(session, name, grow_id=grow_id, since=since, until=until):
        writer.writerow([_cell(value) for value in row])
        count += 1
        if count % 500 == 0:
            yield _drain(buffer)
    remainder = _drain(buffer)
    if remainder:
        yield remainder


async def as_ndjson(
    session: AsyncSession,
    name: str,
    *,
    grow_id: str,
    since: datetime | None = None,
    until: datetime | None = None,
) -> AsyncIterator[str]:
    """NDJSON: eine Zeile je Datensatz."""
    dataset = BY_NAME[name]
    async for row in rows(session, name, grow_id=grow_id, since=since, until=until):
        record = {
            column: _jsonable(value) for column, value in zip(dataset.columns, row, strict=True)
        }
        yield json.dumps(record, ensure_ascii=False) + "\n"


def _drain(buffer: io.StringIO) -> str:
    text = buffer.getvalue()
    buffer.seek(0)
    buffer.truncate(0)
    return text


async def counts(
    session: AsyncSession,
    *,
    grow_id: str,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict[str, int]:
    """Zeilenzahl je Tabelle — für das Manifest.

    Eine eigene Abfrage je Tabelle statt eines Blicks in die Exporte: der Empfänger soll
    **vor** dem Download wissen, was ihn erwartet, und danach prüfen können, ob er alles
    hat. Ein Export ohne Erwartungswert ist nicht prüfbar.
    """
    result: dict[str, int] = {}
    for dataset in DATASETS:
        query = _query(dataset.name, grow_id, since, until)
        total = await session.scalar(
            select(func.count()).select_from(query.order_by(None).subquery())
        )
        result[dataset.name] = int(total or 0)
    return result


def manifest(
    grow: Grow,
    *,
    generated_at: datetime,
    row_counts: dict[str, int],
    since: datetime | None,
    until: datetime | None,
    report: dict[str, Any] | None,
    image_count: int,
) -> dict[str, Any]:
    """Das Begleitpapier des Exports (§64).

    Es beantwortet drei Fragen, die ein Datensatz ohne Begleitpapier offenlässt: **was ist
    drin** (Tabellen, Spalten, Zeilenzahlen), **welcher Zeitraum**, und **was ist nicht
    drin**. Der letzte Punkt ist der wichtigste — Bilder liegen als Dateien und sind hier
    nur gezählt (ADR-0009, WP-036b), und Stromkosten sind gerechnet und nicht erfasst.
    """
    return {
        "format_version": 1,
        "generated_at": generated_at.isoformat(),
        "grow": {
            "id": grow.id,
            "number": grow.number,
            "name": grow.name,
            "status": grow.status.value,
            "started_at": grow.started_at.isoformat(),
            "ended_at": grow.ended_at.isoformat() if grow.ended_at is not None else None,
        },
        "window": {
            "since": since.isoformat() if since is not None else None,
            "until": until.isoformat() if until is not None else None,
        },
        "datasets": [
            {
                "name": dataset.name,
                "columns": list(dataset.columns),
                "description": dataset.description,
                "rows": row_counts.get(dataset.name, 0),
                "csv": f"/api/v1/export/{grow.id}/{dataset.name}.csv",
                "ndjson": f"/api/v1/export/{grow.id}/{dataset.name}.ndjson",
            }
            for dataset in DATASETS
        ],
        "report": report,
        "not_included": _not_included(image_count),
        "timestamps": "ISO 8601, UTC",
        "license_note": (
            "Alle Daten gehören dem Benutzer (Spec §64). Die Formate sind CSV und NDJSON "
            "mit dokumentierten Spalten — kein Werkzeug dieses Projekts ist nötig, um sie "
            "zu lesen."
        ),
    }


def _not_included(image_count: int) -> list[str]:
    notes = [
        "Stromkosten: gerechnet, nicht erfasst — sie stehen im Report, nicht in 'costs'.",
        "Kostenposten der Anlage (grow_id = NULL): sie gehören keinem Grow (ADR-0011).",
        "Sensor- und Gerätedefinitionen: im Report und über /sensors bzw. /devices.",
    ]
    if image_count:
        notes.insert(
            0,
            f"{image_count} Bilder: sie liegen als Dateien im Volume (ADR-0009). Ein Archiv "
            f"mit Bildern kommt mit WP-036b; einzeln über /api/v1/images/{{id}}/file.",
        )
    return notes


def sanity(row_counts: dict[str, int]) -> Iterable[str]:
    """Hinweise, die einen leeren Export erklären.

    „0 Zeilen" ohne Erklärung sieht aus wie ein Fehler des Exports, und der nächste
    Schritt ist dann eine Suche an der falschen Stelle.
    """
    if not any(row_counts.values()):
        yield (
            "Der Export ist leer: für diesen Grow (und diesen Zeitraum) liegen keine Daten "
            "vor. Das ist kein Fehler des Exports."
        )
    if row_counts.get("measurements", 0) == 0 and row_counts.get("device_output", 0) > 0:
        yield (
            "Keine Messwerte, aber Geräteschaltungen: dem Grow sind vermutlich keine "
            "Sensoren zugeordnet."
        )


# ── Archiv (WP-036b) ───────────────────────────────────────────────────────────


class StreamBuffer:
    """Ein Schreibziel, das seine Bytes zum Abholen sammelt.

    Gebraucht, weil `zipfile` in ein **Datei-artiges Objekt** schreibt, die HTTP-Antwort aber
    ein Generator ist. Der Puffer nimmt die Schreibvorgänge auf, der Generator holt sie ab
    und gibt sie weiter — so steht nie mehr als ein Block im Speicher.

    `seekable()` meldet **False**, und das ist der wichtige Teil: `zipfile` schreibt dann
    Data-Descriptors statt am Ende zurückzuspringen. Ohne das bräuchte ein ZIP eine Datei,
    die man rückspulen kann — bei 9 GB Bildern (ADR-0009) wäre das eine zweite Kopie auf
    der Platte.
    """

    def __init__(self) -> None:
        self._data = bytearray()
        self._written = 0
        """Alle je geschriebenen Bytes — **auch die schon abgeholten**.

        `zipfile` fragt `tell()`, um sich zu notieren, an welcher Stelle ein Eintrag
        beginnt und wo das Inhaltsverzeichnis anfängt. Wer hier die Größe des Puffers
        meldet, liefert nach dem ersten `drain()` wieder 0 — und das Archiv trägt dann
        Offsets, die alle auf den Anfang zeigen. Live gefunden: die Datei war 38 KB gross,
        `testzip()` sagte „in Ordnung", und `namelist()` war **leer**.
        """

    def write(self, data: bytes, /) -> int:
        self._data += data
        self._written += len(data)
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        """Teil des Vertrags, den `zipfile` erwartet — hier ohne Wirkung.

        Der Puffer hält keine Ressource; geschlossen wird der Antwortstrom, nicht er.
        """
        return None

    def seekable(self) -> bool:
        return False

    def tell(self) -> int:
        """Wie viele Bytes insgesamt geschrieben wurden — nicht, wie viele im Puffer
        liegen. Siehe `_written`."""
        return self._written

    def drain(self) -> bytes:
        out = bytes(self._data)
        self._data.clear()
        return out

    @property
    def pending(self) -> int:
        """Wie viele Bytes gesammelt sind.

        **Eine Eigenschaft und ausdrücklich kein `__len__`.** Mit `__len__` ist ein leeres
        Objekt *falsy* — und `zipfile` prüft intern `if not self.fp: raise ValueError`.
        Der Puffer ist am Anfang leer, also galt er als geschlossene Datei, und das Archiv
        scheiterte mit „Attempt to use ZIP archive that was already closed", bevor ein Byte
        geschrieben war. Live gefunden: die Antwort war 200 mit 0 Bytes.
        """
        return len(self._data)


FLUSH_BYTES = 64 * 1024
"""Ab wie viel gesammelten Bytes ein Block an den Empfänger geht.

64 KB: gross genug, dass der Aufwand je Block nicht auffällt, klein genug, dass der
Speicherbedarf unabhängig von der Größe des Archivs bleibt.
"""


async def as_zip(
    session: AsyncSession,
    *,
    grow: Grow,
    manifest_document: dict[str, Any],
    media_root: Path,
    image_paths: Sequence[str],
    fmt: str = "csv",
    since: datetime | None = None,
    until: datetime | None = None,
) -> AsyncIterator[bytes]:
    """Ein Grow als **eine** Datei (Spec §75).

    Enthalten sind das Manifest, je Tabelle eine Datei und die Bilder. Bisher waren das
    sechs Downloads und die Bilder gar nicht.

    **Textdateien werden komprimiert, Bilder nicht.** PNG und JPEG sind schon komprimiert;
    ein zweiter Durchlauf kostet Rechenzeit und bringt ein Prozent. Auf einer Box in
    Raspberry-Pi-Klasse (ADR-0001) ist das der Unterschied zwischen einem Archiv, das läuft,
    und einem, das die CPU eine Stunde belegt.
    """
    import zipfile

    buffer = StreamBuffer()
    archive = zipfile.ZipFile(buffer, "w", allowZip64=True)

    def entry(name: str, *, compress: bool) -> Any:
        info = zipfile.ZipInfo(name)
        info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        return info

    prefix = f"grow-{grow.number}"

    with archive:
        # Das Manifest zürst: wer das Archiv öffnet, soll als Erstes lesen können, was
        # drin ist — und was nicht.
        with archive.open(entry(f"{prefix}/manifest.json", compress=True), "w") as handle:
            handle.write(
                json.dumps(manifest_document, ensure_ascii=False, indent=2).encode("utf-8")
            )
        if buffer.pending >= FLUSH_BYTES:
            yield buffer.drain()

        writer = as_csv if fmt == "csv" else as_ndjson
        suffix = "csv" if fmt == "csv" else "ndjson"
        for dataset in DATASETS:
            name = f"{prefix}/data/{dataset.name}.{suffix}"
            with archive.open(entry(name, compress=True), "w") as handle:
                async for chunk in writer(
                    session, dataset.name, grow_id=grow.id, since=since, until=until
                ):
                    handle.write(chunk.encode("utf-8"))
                    if buffer.pending >= FLUSH_BYTES:
                        yield buffer.drain()
            if buffer.pending >= FLUSH_BYTES:
                yield buffer.drain()

        for relative in image_paths:
            source = media_root / relative
            if not source.exists():
                # Eine fehlende Datei ist kein Grund, das Archiv abzubrechen: sie steht im
                # Manifest als Waise, und ein halbes Archiv wäre schlechter als ein
                # vollständiges mit benannter Lücke (ADR-0009).
                log.warning("Bilddatei fehlt im Archiv", extra={"pfad": relative})
                continue
            with (
                archive.open(entry(f"{prefix}/images/{relative}", compress=False), "w") as handle,
                source.open("rb") as image,
            ):
                while block := image.read(FLUSH_BYTES):
                    handle.write(block)
                    if buffer.pending >= FLUSH_BYTES:
                        yield buffer.drain()

    remainder = buffer.drain()
    if remainder:
        yield remainder


# ── Parquet, optional (WP-036b) ────────────────────────────────────────────────


def parquet_available() -> bool:
    """Ob `pyarrow` da ist.

    **Dasselbe Muster wie ffmpeg in ADR-0010**, und aus demselben Grund: `pyarrow` kostet
    197 MB im Image (Basis 148 MB). Das Image mehr als zu verdoppeln, damit jede
    Installation ein Format hat, das die meisten nie brauchen, ist der falsche Handel — aber
    wer es braucht, soll es bekommen.

    Warum Parquet überhaupt: bei 2,3 Millionen Messwerten sind es ~150 MB CSV gegen
    ~10-20 MB Parquet, Zeitstempel bleiben Zeitstempel, und ein Werkzeug liest nur die
    Spalten, die es braucht. Genau bei Zeitreihen ist CSV am schwächsten.
    """
    from importlib.util import find_spec

    return find_spec("pyarrow") is not None


PARQUET_MISSING = (
    "Für Parquet fehlt pyarrow. Es liegt nicht im Image, weil es dessen Größe mehr als "
    "verdoppelt — CSV und NDJSON gibt es ohne. Wer Parquet braucht, installiert pyarrow im "
    "Container nach: pip install pyarrow"
)


def _arrow_type(column: Any) -> Any:
    """Der Arrow-Typ einer Spalte — **aus dem Spaltentyp, nicht geraten**.

    Arrow kann Typen aus den Werten ableiten, und genau das ist die Falle: eine Spalte, die
    im ersten Block nur `None` enthält, wird zu `null` und lässt den zweiten Block
    scheitern. Bei `power_w`, das oft leer ist, wäre das der Normalfall.
    """
    import pyarrow
    from sqlalchemy import (
        Boolean,
        Date,
        DateTime,
        Enum,
        Float,
        Integer,
        LargeBinary,
        Numeric,
    )
    from sqlalchemy.dialects.postgresql import JSONB

    kind = column.type
    if isinstance(kind, DateTime):
        return pyarrow.timestamp("us", tz="UTC")
    if isinstance(kind, Date):
        return pyarrow.date32()
    if isinstance(kind, Boolean):
        return pyarrow.bool_()
    if isinstance(kind, Integer):
        return pyarrow.int64()
    if isinstance(kind, Float):
        # **Vor `Numeric`.** SQLAlchemys `Float` erbt von `Numeric`; in der anderen
        # Reihenfolge würde jede Fliesskommaspalte als Dezimalzahl exportiert.
        return pyarrow.float64()
    if isinstance(kind, Numeric):
        # Beträge behalten ihre Genauigkeit auch im Export (Review P2-2). Ohne diesen Zweig
        # fielen sie in den Auffangfall und würden zu Text — in einer Spalte, die der
        # Empfänger summieren will.
        return pyarrow.decimal128(kind.precision or 12, kind.scale or 2)
    if isinstance(kind, LargeBinary):
        return pyarrow.binary()
    if isinstance(kind, JSONB):
        # JSON als Text: Arrow hat keinen JSON-Typ, und ein Struct wäre je Zeile anders.
        return pyarrow.string()
    if isinstance(kind, Enum):
        return pyarrow.string()
    return pyarrow.string()


async def as_parquet(
    session: AsyncSession,
    name: str,
    target: Path,
    *,
    grow_id: str,
    since: datetime | None = None,
    until: datetime | None = None,
) -> int:
    """Schreibt eine Tabelle als Parquet-Datei und liefert die Zeilenzahl.

    In Blöcken über `ParquetWriter` — eine Datei mit 2,3 Millionen Zeilen entsteht so
    ohne sie im Speicher zu halten. Das Schema kommt vorher aus den Spaltentypen, damit alle
    Blöcke dasselbe Schema haben.

    Anders als CSV und NDJSON **streamt** dieser Weg nicht in die Antwort: Parquet schreibt
    Fusszeilen mit Statistiken je Spalte und braucht darum ein rückspulbares Ziel. Die Datei
    entsteht in einem temporären Verzeichnis und wird danach ausgeliefert — der Preis des
    Formats, und der Grund, warum CSV und NDJSON die Standardwege bleiben.
    """
    import pyarrow
    import pyarrow.parquet

    query = _query(name, grow_id, since, until)
    columns = list(query.selected_columns)
    schema = pyarrow.schema([pyarrow.field(column.name, _arrow_type(column)) for column in columns])
    names = [column.name for column in columns]

    written = 0
    with pyarrow.parquet.ParquetWriter(target, schema, compression="zstd") as writer:
        result = await session.stream(query.execution_options(stream_results=True))
        async for block in result.partitions(CHUNK_ROWS):
            data: dict[str, list[Any]] = {column: [] for column in names}
            for row in block:
                for column, value in zip(names, row, strict=True):
                    data[column].append(_arrow_value(value))
            writer.write_table(pyarrow.table(data, schema=schema))
            written += len(block)

    log.info("Parquet geschrieben", extra={"tabelle": name, "zeilen": written})
    return written


def _arrow_value(value: object) -> Any:
    """JSONB und Enums als Text, alles andere unverändert.

    Zeitstempel bleiben `datetime` — das ist der Gewinn gegenüber CSV, wo sie als Text
    landen und beim Lesen geparst werden müssen.
    """
    from enum import Enum as PyEnum

    if isinstance(value, PyEnum):
        return value.value
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return value
