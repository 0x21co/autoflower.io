"""Datenexport (Spec §64, §75, WP-036a).

§64: **alle Daten gehören dem Benutzer**, und keine Vendor-Lock-in-Datenbank. Die Tests
prüfen darum nicht „irgendein Format kommt heraus", sondern dass das Ergebnis von einem
fremden Werkzeug gelesen werden kann: CSV wird mit `csv.reader` zurückgelesen, NDJSON
zeilenweise mit `json.loads`.

Zwei Eigenschaften stehen im Mittelpunkt:

* **Der Strom hat seine eigene Session.** Eine `StreamingResponse` läuft nach der
  Endpunktfunktion; mit der Request-Session bricht sie mitten in der Datei ab — nach einem
  `200 OK`.
* **Texte mit Komma und Zeilenumbruch zerstören die Datei nicht.** Genau solche Texte
  stehen in Notizen.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.export import BY_NAME, DATASETS, counts, parquet_available
from devices.models import Device, DeviceOutput
from grow.models import CostCategory, CostEntry, EventSource, Grow, GrowEvent
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types

NOON = datetime(2026, 8, 5, 12, tzinfo=UTC)


@pytest.fixture
async def grow(client: AsyncClient, committed_session: AsyncSession) -> dict[str, Any]:
    """Ein Grow mit einer Zeile in jeder Tabelle.

    Committed, weil der Export über eine **eigene** Session liest — mit
    zurückgerollten Daten sieht er nichts, und der Test würde die falsche Sache prüfen.
    """
    await ensure_sensor_types(committed_session)
    grow = Grow(
        number=790,
        name="Export",
        started_at=date(2026, 8, 1),
        electricity_price_per_kwh=0.30,
    )
    committed_session.add(grow)
    await committed_session.flush()

    sensor = Sensor(grow_id=grow.id, sensor_type_id="temperature", name="Canopy")
    device = Device(
        id="light-export",
        grow_id=grow.id,
        name="Licht",
        type="light",
        driver_type="simulation",
        rated_power_w=200.0,
    )
    committed_session.add_all([sensor, device])
    await committed_session.flush()

    committed_session.add_all(
        [
            Measurement(
                time=NOON,
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id="temperature",
                unit="celsius",
                value=24.7,
                quality=1.0,
            ),
            DeviceOutput(
                time=NOON,
                device_id=device.id,
                grow_id=grow.id,
                power=True,
                output=100.0,
                power_w=200.0,
                energy_wh=200.0,
                energy_estimated=True,
                on_seconds=3600.0,
            ),
            GrowEvent(
                grow_id=grow.id,
                occurred_at=NOON,
                type="irrigation",
                source=EventSource.MANUAL,
                title="2,5 Liter gegossen",
                note='pH 6.2, EC 1.4\nzweite Zeile mit "Anführungszeichen"',
                payload={"amount_ml": 2500},
            ),
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.WATER,
                label="Gießwasser",
                amount=4.2,
                quantity=81.2,
                unit="l",
                occurred_on=date(2026, 8, 2),
            ),
        ]
    )
    await committed_session.commit()
    return {"id": grow.id, "number": grow.number, "sensor_id": sensor.id}


# ── Manifest ──────────────────────────────────────────────────────────────────


async def test_the_manifest_says_what_is_inside(client: AsyncClient, grow: dict[str, Any]) -> None:
    body = (await client.get(f"/api/v1/export/{grow['id']}/manifest")).json()

    assert body["grow"]["number"] == grow["number"]
    by_name = {item["name"]: item for item in body["datasets"]}
    assert by_name["measurements"]["rows"] == 1
    assert by_name["events"]["rows"] == 1
    assert by_name["costs"]["rows"] == 1
    assert by_name["measurements"]["columns"][0] == "time"
    assert body["timestamps"] == "ISO 8601, UTC"


async def test_the_manifest_says_what_is_not_inside(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**Der wichtigste Teil.** Ein Datensatz ohne Begleitpapier lässt offen, was fehlt."""
    body = (await client.get(f"/api/v1/export/{grow['id']}/manifest")).json()
    text = " ".join(body["not_included"])
    assert "Stromkosten" in text
    assert "ADR-0011" in text


async def test_the_manifest_carries_the_report(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Der Report wird bei jedem Aufruf gerechnet und nicht eingefroren (WP-030a) — der
    Export **ist** der feste Stand."""
    body = (await client.get(f"/api/v1/export/{grow['id']}/manifest")).json()
    assert body["report"]["number"] == grow["number"]
    assert body["report"]["computed_at"]
    assert "summary" in body["report"]


async def test_an_empty_export_explains_itself(client: AsyncClient) -> None:
    """„0 Zeilen" ohne Erklärung sieht aus wie ein Fehler des Exports."""
    empty = (await client.post("/api/v1/grows", json={"name": "Leer"})).json()
    body = (await client.get(f"/api/v1/export/{empty['id']}/manifest")).json()
    assert any("leer" in note for note in body["notes"])


async def test_the_manifest_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/export/gibt-es-nicht/manifest")).status_code == 404


# ── PDF (WP-036c) ─────────────────────────────────────────────────────────────


async def test_the_report_pdf_is_a_real_pdf(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Kein Anspruch an den Inhalt hier — nur, dass eine echte PDF-Datei zurückkommt, am
    Signatur-Byte geprüft, nicht am Content-Type."""
    response = await client.get(f"/api/v1/export/{grow['id']}/report.pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content[:5] == b"%PDF-"


async def test_the_pdf_filename_names_the_grow(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await client.get(f"/api/v1/export/{grow['id']}/report.pdf")
    assert f"grow-{grow['number']}-report.pdf" in response.headers["content-disposition"]


async def test_the_pdf_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/export/gibt-es-nicht/report.pdf")).status_code == 404


async def test_the_pdf_still_renders_for_a_grow_without_any_data(client: AsyncClient) -> None:
    """Ein frischer Grow hat weder Energie noch Wasser noch Stabilität — der Report sagt
    das über `missing`, statt eine Zahl zu erfinden, und das PDF muss trotzdem entstehen."""
    empty = (await client.post("/api/v1/grows", json={"name": "Leer"})).json()
    response = await client.get(f"/api/v1/export/{empty['id']}/report.pdf")
    assert response.status_code == 200
    assert response.content[:5] == b"%PDF-"


# ── CSV ───────────────────────────────────────────────────────────────────────


async def test_csv_is_readable_by_a_csv_reader(client: AsyncClient, grow: dict[str, Any]) -> None:
    """**Der Kern von §64.** Geprüft wird nicht „es kommt Text", sondern dass ein fremdes
    Werkzeug ihn zurückliest."""
    response = await client.get(f"/api/v1/export/{grow['id']}/measurements.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")

    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == list(BY_NAME["measurements"].columns)
    assert len(rows) == 2
    record = dict(zip(rows[0], rows[1], strict=True))
    assert record["value"] == "24.7"
    assert record["unit"] == "celsius", "eine Zahl ohne Einheit ist keine Angabe"
    assert record["time"].startswith("2026-08-05T12:00:00")


async def test_a_note_with_comma_and_newline_survives(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Geschrieben mit `csv.writer` und nicht per `join`: sonst zerstört ein Komma in
    einer Notiz die Datei — und genau solche Texte stehen dort."""
    response = await client.get(f"/api/v1/export/{grow['id']}/events.csv")
    rows = list(csv.reader(io.StringIO(response.text)))
    assert len(rows) == 2, "der Zeilenumbruch in der Notiz darf keine Zeile erzeugen"

    record = dict(zip(rows[0], rows[1], strict=True))
    assert record["title"] == "2,5 Liter gegossen"
    assert "zweite Zeile" in record["note"]
    assert '"Anführungszeichen"' in record["note"]


async def test_json_columns_are_written_as_json(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await client.get(f"/api/v1/export/{grow['id']}/events.csv")
    rows = list(csv.reader(io.StringIO(response.text)))
    record = dict(zip(rows[0], rows[1], strict=True))
    assert json.loads(record["payload"]) == {"amount_ml": 2500}


async def test_empty_values_are_empty_cells(client: AsyncClient, grow: dict[str, Any]) -> None:
    """`None` darf nicht zu „None" werden: ein Tabellenprogramm soll eine leere Zelle
    zeigen und keinen Text."""
    response = await client.get(f"/api/v1/export/{grow['id']}/measurements.csv")
    rows = list(csv.reader(io.StringIO(response.text)))
    record = dict(zip(rows[0], rows[1], strict=True))
    assert record["zone_id"] == ""


async def test_the_filename_names_the_grow(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Ein Download namens `measurements.csv` ist nach dem dritten Grow nicht mehr
    zuzuordnen."""
    response = await client.get(f"/api/v1/export/{grow['id']}/measurements.csv")
    assert f"grow-{grow['number']}-measurements.csv" in response.headers["content-disposition"]


async def test_an_unknown_dataset_names_the_alternatives(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    response = await client.get(f"/api/v1/export/{grow['id']}/quatsch.csv")
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert "measurements" in detail


# ── NDJSON ────────────────────────────────────────────────────────────────────


async def test_ndjson_is_one_json_document_per_line(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Kein Array: das müsste der Empfänger ganz im Speicher halten, und dann wäre das
    Streaming auf der Serverseite umsonst."""
    response = await client.get(f"/api/v1/export/{grow['id']}/events.ndjson")
    assert response.headers["content-type"].startswith("application/x-ndjson")

    lines = [line for line in response.text.split("\n") if line]
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["title"] == "2,5 Liter gegossen"
    assert record["payload"] == {"amount_ml": 2500}
    assert record["zone_id"] is None, "in NDJSON bleibt None ein null"


# ── Zeitraum ──────────────────────────────────────────────────────────────────


async def test_the_window_is_respected(client: AsyncClient, grow: dict[str, Any]) -> None:
    later = (NOON + timedelta(days=1)).isoformat()
    response = await client.get(f"/api/v1/export/{grow['id']}/measurements.csv?since={later}")
    rows = list(csv.reader(io.StringIO(response.text)))
    assert len(rows) == 1, "nur die Kopfzeile"


async def test_the_counts_match_the_window(
    committed_session: AsyncSession, grow: dict[str, Any]
) -> None:
    all_rows = await counts(committed_session, grow_id=grow["id"])
    later = await counts(committed_session, grow_id=grow["id"], since=NOON + timedelta(days=1))
    assert all_rows["measurements"] == 1
    assert later["measurements"] == 0


# ── Streaming ─────────────────────────────────────────────────────────────────


async def test_the_stream_survives_the_request_session(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**Die Eigenschaft, die man nicht sieht.**

    Eine `StreamingResponse` wird nach der Endpunktfunktion abgearbeitet; die Session der
    Dependency ist dann geschlossen. Mit ihr bräche der Export mitten in der Datei ab —
    nach einem `200 OK`, und der Empfänger hätte eine abgeschnittene Datei, die aussieht
    wie ein Export.

    Der Test liest den Strom **ganz** und prüft die letzte Zeile: ein Abbruch fällt sonst
    nicht auf, weil der Anfang stimmt.
    """
    async with client.stream("GET", f"/api/v1/export/{grow['id']}/device_output.csv") as response:
        assert response.status_code == 200
        text = "".join([chunk async for chunk in response.aiter_text()])

    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == list(BY_NAME["device_output"].columns)
    assert len(rows) == 2
    assert rows[-1][1] == "light-export", "die letzte Zeile ist vollständig da"


async def test_every_dataset_can_be_exported(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Jede Tabelle im Manifest muss auch abrufbar sein — sonst verspricht das Begleitpapier
    etwas, das der Download nicht hält."""
    for dataset in DATASETS:
        for suffix in ("csv", "ndjson"):
            response = await client.get(f"/api/v1/export/{grow['id']}/{dataset.name}.{suffix}")
            assert response.status_code == 200, f"{dataset.name}.{suffix}"


async def test_another_grows_rows_are_not_exported(
    client: AsyncClient, committed_session: AsyncSession, grow: dict[str, Any]
) -> None:
    other = Grow(number=791, name="Fremd", started_at=date(2026, 8, 1))
    committed_session.add(other)
    await committed_session.flush()
    committed_session.add(
        GrowEvent(
            grow_id=other.id,
            occurred_at=NOON,
            type="note",
            source=EventSource.MANUAL,
            title="gehört nicht dazu",
        )
    )
    await committed_session.commit()

    response = await client.get(f"/api/v1/export/{grow['id']}/events.csv")
    assert "gehört nicht dazu" not in response.text


# ── Archiv (WP-036b) ──────────────────────────────────────────────────────────


async def test_the_archive_is_a_valid_zip_with_everything(
    client: AsyncClient, committed_session: AsyncSession, settings: Any, grow: dict[str, Any]
) -> None:
    """**Der komplette Grow als eine Datei** (Spec §75).

    Geprüft wird nicht „es kommt ein Download", sondern dass `zipfile` das Ergebnis
    zurückliest — dieselbe Haltung wie beim CSV, das mit `csv.reader` geprüft wird.
    """
    import zipfile

    from media.models import Image, ImageFormat, ImageKind
    from media.storage import ImageStore
    from tests.test_media_storage import png

    store = ImageStore(settings)
    data = png(16, 16)
    relative = store.relative_path("bild", NOON, ImageFormat.PNG)
    store.write(relative, data)
    committed_session.add(
        Image(
            grow_id=grow["id"],
            captured_at=NOON,
            kind=ImageKind.MANUAL,
            image_format=ImageFormat.PNG,
            size_bytes=len(data),
            path=relative,
        )
    )
    await committed_session.commit()

    async with client.stream("GET", f"/api/v1/export/{grow['id']}/archive.zip") as response:
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        payload = b"".join([chunk async for chunk in response.aiter_bytes()])

    archive = zipfile.ZipFile(io.BytesIO(payload))
    assert archive.testzip() is None
    names = archive.namelist()

    assert any(name.endswith("manifest.json") for name in names)
    for dataset in DATASETS:
        assert any(name.endswith(f"data/{dataset.name}.csv") for name in names), dataset.name
    images = [name for name in names if "/images/" in name]
    assert len(images) == 1
    assert archive.read(images[0]) == data, "die Bilddatei kommt unverändert mit"


async def test_the_archive_names_the_grow(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await client.get(f"/api/v1/export/{grow['id']}/archive.zip")
    assert f"grow-{grow['number']}" in response.headers["content-disposition"]


async def test_images_are_not_compressed_twice(
    client: AsyncClient, committed_session: AsyncSession, settings: Any, grow: dict[str, Any]
) -> None:
    """PNG und JPEG sind schon komprimiert; ein zweiter Durchlauf kostet Rechenzeit und
    bringt ein Prozent. Auf einer Box in Raspberry-Pi-Klasse ist das der Unterschied
    zwischen einem Archiv, das läuft, und einem, das die CPU belegt.
    """
    import zipfile

    from media.models import Image, ImageFormat, ImageKind
    from media.storage import ImageStore
    from tests.test_media_storage import png

    store = ImageStore(settings)
    data = png(32, 32)
    relative = store.relative_path("gross", NOON, ImageFormat.PNG)
    store.write(relative, data)
    committed_session.add(
        Image(
            grow_id=grow["id"],
            captured_at=NOON,
            kind=ImageKind.MANUAL,
            image_format=ImageFormat.PNG,
            size_bytes=len(data),
            path=relative,
        )
    )
    await committed_session.commit()

    response = await client.get(f"/api/v1/export/{grow['id']}/archive.zip")
    archive = zipfile.ZipFile(io.BytesIO(response.content))

    for name in archive.namelist():
        info = archive.getinfo(name)
        if "/images/" in name:
            assert info.compress_type == zipfile.ZIP_STORED, name
        else:
            assert info.compress_type == zipfile.ZIP_DEFLATED, name


async def test_the_archive_can_carry_ndjson(client: AsyncClient, grow: dict[str, Any]) -> None:
    import zipfile

    response = await client.get(f"/api/v1/export/{grow['id']}/archive.zip?format=ndjson")
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert any(name.endswith("data/events.ndjson") for name in archive.namelist())


async def test_a_missing_image_file_does_not_break_the_archive(
    client: AsyncClient, committed_session: AsyncSession, grow: dict[str, Any]
) -> None:
    """Eine fehlende Datei ist kein Grund abzubrechen: sie steht im Manifest als Waise, und
    ein halbes Archiv wäre schlechter als ein vollständiges mit benannter Lücke (ADR-0009).
    """
    import zipfile

    from media.models import Image, ImageFormat, ImageKind

    committed_session.add(
        Image(
            grow_id=grow["id"],
            captured_at=NOON,
            kind=ImageKind.MANUAL,
            image_format=ImageFormat.PNG,
            size_bytes=10,
            path="2026/08/05/fehlt.png",
        )
    )
    await committed_session.commit()

    response = await client.get(f"/api/v1/export/{grow['id']}/archive.zip")
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    assert not [name for name in archive.namelist() if "/images/" in name]


async def test_the_stream_buffer_is_not_falsy_when_empty() -> None:
    """**Der Fehler, der das Archiv leer gemacht hat.**

    Mit `__len__` ist ein leeres Objekt *falsy*, und `zipfile` prüft `if not self.fp`. Der
    Puffer galt damit als geschlossene Datei — „Attempt to use ZIP archive that was already
    closed", bevor ein Byte geschrieben war.
    """
    from analytics.export import StreamBuffer

    buffer = StreamBuffer()
    assert bool(buffer) is True, "ein leerer Puffer ist keine geschlossene Datei"
    assert buffer.pending == 0


async def test_the_stream_buffer_counts_all_bytes_ever_written() -> None:
    """**Der zweite Fehler, und der unauffälligere.**

    `zipfile` fragt `tell()`, um sich zu notieren, wo ein Eintrag beginnt. Wer die Grösse
    des Puffers meldet, liefert nach dem ersten `drain()` wieder 0 — das Archiv trägt dann
    Offsets, die alle auf den Anfang zeigen. Die Datei war 38 KB gross, `testzip()` sagte
    „in Ordnung", und `namelist()` war leer.
    """
    from analytics.export import StreamBuffer

    buffer = StreamBuffer()
    buffer.write(b"12345")
    assert buffer.tell() == 5
    buffer.drain()
    assert buffer.tell() == 5, "abgeholte Bytes zählen weiter"
    buffer.write(b"678")
    assert buffer.tell() == 8


# ── Parquet, optional (WP-036b) ───────────────────────────────────────────────

needs_parquet = pytest.mark.skipif(
    not parquet_available(), reason="pyarrow ist nicht installiert (WP-036b)"
)


@pytest.mark.skipif(parquet_available(), reason="hier geht es um den Fall ohne pyarrow")
async def test_without_pyarrow_the_answer_says_why(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Dasselbe Muster wie ffmpeg (ADR-0010): **503 mit Grund und Weg**."""
    response = await client.get(f"/api/v1/export/{grow['id']}/measurements.parquet")
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "pyarrow" in detail
    assert "pip install" in detail


async def test_the_manifest_says_whether_parquet_is_possible(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Damit die Oberfläche den Knopf nur zeigt, wenn er etwas tut."""
    body = (await client.get(f"/api/v1/export/{grow['id']}/manifest")).json()
    assert body["parquet"]["available"] is parquet_available()
    assert (body["parquet"]["reason"] is None) is parquet_available()


@needs_parquet
async def test_parquet_keeps_the_types(
    client: AsyncClient, grow: dict[str, Any], tmp_path: Path
) -> None:
    """**Der Grund für Parquet.** In CSV wird jeder Zeitstempel zu Text und muss beim Lesen
    geparst werden; hier bleibt er ein Zeitstempel.
    """
    import pyarrow.parquet

    response = await client.get(f"/api/v1/export/{grow['id']}/events.parquet")
    assert response.status_code == 200
    assert "parquet" in response.headers["content-type"]

    path = tmp_path / "events.parquet"
    path.write_bytes(response.content)
    table = pyarrow.parquet.read_table(path)

    types = {field.name: str(field.type) for field in table.schema}
    assert types["occurred_at"].startswith("timestamp"), types["occurred_at"]
    assert types["payload"] == "string", "JSON als Text — Arrow hat keinen JSON-Typ"
    assert table.num_rows == 1

    record = table.to_pylist()[0]
    assert record["title"] == "2,5 Liter gegossen"
    assert json.loads(record["payload"])["amount_ml"] == 2500


@needs_parquet
async def test_a_column_that_is_only_null_keeps_its_type(
    client: AsyncClient, grow: dict[str, Any], tmp_path: Path
) -> None:
    """**Die Falle, gegen die das Schema aus den Spaltentypen gebaut ist.**

    Arrow würde eine Spalte, die im ersten Block nur `None` enthält, als `null` ableiten und
    am zweiten Block scheitern. Bei `power_w` ist das der Normalfall.
    """
    import pyarrow.parquet

    response = await client.get(f"/api/v1/export/{grow['id']}/measurements.parquet")
    path = tmp_path / "measurements.parquet"
    path.write_bytes(response.content)
    table = pyarrow.parquet.read_table(path)

    types = {field.name: str(field.type) for field in table.schema}
    assert types["zone_id"] == "string", "leer, aber nicht typlos"
    assert types["value"] == "double"
