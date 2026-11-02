"""Export-Endpunkte (Spec §64, §75, WP-036a).

§64: **alle Daten gehören dem Benutzer.** Die Formate sind CSV und NDJSON mit
dokumentierten Spalten — kein Werkzeug dieses Projekts ist nötig, um sie zu lesen.

**Die wichtigste Eigenschaft dieser Datei ist eine, die man nicht sieht: der Generator
öffnet seine eigene Session.** Eine `StreamingResponse` wird **nach** der Endpunktfunktion
abgearbeitet; die per Dependency gelieferte Session ist zu diesem Zeitpunkt geschlossen.
Wer sie trotzdem benutzt, bekommt einen Fehler mitten im Antwortstrom — nach einem `200 OK`
und mitten in der Datei. Das ist die hässlichste Form eines Fehlers, die dieses Projekt
kennt: der Empfänger hat eine Datei, die aussieht wie ein Export, und sie ist abgeschnitten.

Darum bekommt jeder Strom eine Session aus `context.database.session_factory` und schliesst
sie selbst.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse

from analytics.export import (
    BY_NAME,
    DATASETS,
    PARQUET_MISSING,
    as_csv,
    as_ndjson,
    as_parquet,
    as_zip,
    counts,
    manifest,
    parquet_available,
    sanity,
)
from analytics.report import build as build_report
from analytics.report_pdf import render_pdf
from api.deps import ContextDep, ImageStoreDep, SessionDep
from api.v1.grows import report_to_out
from core.logging import get_logger
from grow.models import Grow
from media.models import Image

log = get_logger(__name__)

router = APIRouter(prefix="/export", tags=["export"])

MEDIA_TYPES = {
    "csv": "text/csv; charset=utf-8",
    # NDJSON hat einen eigenen Medientyp. `application/json` wäre falsch: der Inhalt ist
    # kein JSON-Dokument, sondern eine Folge davon, und ein Werkzeug, das ihn als JSON
    # liest, scheitert an der zweiten Zeile.
    "ndjson": "application/x-ndjson; charset=utf-8",
}


@router.get("/{grow_id}/manifest", summary="Was der Export enthaelt")
async def export_manifest(
    grow_id: str,
    session: SessionDep,
    context: ContextDep,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
) -> dict[str, Any]:
    """Das Begleitpapier (§64).

    Es sagt **vor** dem Download, was drin ist und wie viel — und was **nicht** drin ist.
    Ein Datensatz ohne Begleitpapier lässt genau diese Fragen offen, und ein Export mit
    „0 Zeilen" ohne Erklärung sieht aus wie ein Fehler.

    Der **Report** (§41) ist Teil des Manifests, und das ist der Grund, warum es ihn hier
    gibt: der Report wird bei jedem Aufruf gerechnet und nicht eingefroren (WP-030a) — der
    Export ist der feste Stand.
    """
    grow = await _require_grow(session, grow_id)
    document, _ = await _manifest_and_images(session, context, grow, since=since, until=until)
    return document


async def _manifest_and_images(
    session: SessionDep,
    context: ContextDep,
    grow: Grow,
    *,
    since: datetime | None,
    until: datetime | None,
) -> tuple[dict[str, Any], list[str]]:
    """Baut das Manifest und die Liste der Bildpfade.

    Eine Funktion für beide Aufrufer: das Manifest steht **im** Archiv und ist gleichzeitig
    ein eigener Endpunkt. Zwei Wege zu demselben Papier wären zwei Wahrheiten, und die im
    Archiv würde als erste veralten.

    Die Pfade sind der Grund für den zweiten Rückgabewert — sie gehören nicht ins
    Manifest (der Ablageort ist Sache des Backends, ADR-0009), aber das Archiv braucht sie.
    """
    from sqlalchemy import select

    row_counts = await counts(session, grow_id=grow.id, since=since, until=until)
    image_paths = list(
        (
            await session.scalars(
                select(Image.path).where(Image.grow_id == grow.id).order_by(Image.captured_at)
            )
        ).all()
    )

    report = await build_report(session, grow, now=context.clock.now(), zone=context.settings.zone)
    document = manifest(
        grow,
        generated_at=context.clock.now(),
        row_counts=row_counts,
        since=since,
        until=until,
        # Dieselbe Form wie `GET /grows/{id}/report` — die Umwandlung steckt dort,
        # damit es nicht zwei Wahrheiten über denselben Report gibt.
        report=report_to_out(report, currency=context.settings.currency).model_dump(mode="json"),
        image_count=len(image_paths),
    )
    document["notes"] = list(sanity(row_counts))
    document["archive"] = f"/api/v1/export/{grow.id}/archive.zip"
    document["parquet"] = {
        "available": parquet_available(),
        "reason": None if parquet_available() else PARQUET_MISSING,
    }
    return document, image_paths


@router.get("/{grow_id}/archive.zip", summary="Grow als Archiv")
async def export_archive(
    grow_id: str,
    session: SessionDep,
    context: ContextDep,
    store: ImageStoreDep,
    fmt: Literal["csv", "ndjson"] = Query(default="csv", alias="format"),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
) -> StreamingResponse:
    """**Der komplette Grow als eine Datei** (Spec §75).

    Enthalten sind das Manifest, je Tabelle eine Datei und **die Bilder**. Bisher waren das
    sechs Downloads und die Bilder gar nicht.

    Das Archiv entsteht über einen nicht rückspulbaren Strom: bei 4-9 GB Bildern je Grow
    (ADR-0009) darf nichts erst vollständig im Speicher oder auf der Platte stehen. Bilder
    werden dabei **nicht** komprimiert — PNG und JPEG sind es schon.
    """
    grow = await _require_grow(session, grow_id)
    document, image_paths = await _manifest_and_images(
        session, context, grow, since=since, until=until
    )

    async def produce() -> AsyncIterator[bytes]:
        async with context.database.session_factory() as own_session:
            async for chunk in as_zip(
                own_session,
                grow=grow,
                manifest_document=document,
                media_root=store.root,
                image_paths=image_paths,
                fmt=fmt,
                since=since,
                until=until,
            ):
                yield chunk
        log.info("Archiv ausgeliefert", extra={"grow": grow.id, "bilder": len(image_paths)})

    filename = f"grow-{grow.number}-{grow.name}".replace(" ", "-").replace("/", "-")
    return StreamingResponse(
        produce(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}.zip"'},
    )


@router.get("/{grow_id}/report.pdf", summary="Grow-Report als PDF")
async def export_report_pdf(grow_id: str, session: SessionDep, context: ContextDep) -> Response:
    """Der Report aus Spec §41 als PDF (§64, WP-036c) — **ein fester Stand**, anders als
    `GET /grows/{id}/report`, der bei jedem Aufruf neu gerechnet wird (WP-030a). Wer eine
    Momentaufnahme archivieren oder verschicken will, braucht genau das.
    """
    grow = await _require_grow(session, grow_id)
    report = await build_report(session, grow, now=context.clock.now(), zone=context.settings.zone)
    pdf_bytes = render_pdf(report, currency=context.settings.currency)
    filename = f"grow-{grow.number}-report".replace(" ", "-")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
    )


@router.get("/{grow_id}/{dataset}.parquet", summary="Tabelle als Parquet")
async def export_parquet(
    grow_id: str,
    dataset: str,
    session: SessionDep,
    context: ContextDep,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
) -> Response:
    """Eine Tabelle als Parquet — **wenn `pyarrow` da ist**.

    Ist es nicht da: **503 mit dem Grund und dem Weg dorthin**, wie beim Videoexport
    (ADR-0010). `pyarrow` kostet 197 MB im Image, und CSV und NDJSON gibt es ohne.

    Anders als CSV und NDJSON wird hier **nicht gestreamt**: Parquet schreibt Fusszeilen mit
    Spaltenstatistiken und braucht ein rückspulbares Ziel. Die Datei entsteht temporär und
    wird danach ausgeliefert — der Preis des Formats. Genau deshalb bleiben CSV und NDJSON
    die Standardwege für grosse Zeiträume.
    """
    grow = await _require_grow(session, grow_id)
    _require_dataset(dataset)
    if not parquet_available():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=PARQUET_MISSING)

    import tempfile

    with tempfile.TemporaryDirectory() as work:
        target = Path(work) / f"{dataset}.parquet"
        await as_parquet(session, dataset, target, grow_id=grow_id, since=since, until=until)
        data = target.read_bytes()

    filename = f"grow-{grow.number}-{dataset}.parquet"
    return Response(
        content=data,
        media_type="application/vnd.apache.parquet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{grow_id}/{dataset}.csv", summary="Tabelle als CSV")
async def export_csv(
    grow_id: str,
    dataset: str,
    session: SessionDep,
    context: ContextDep,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
) -> StreamingResponse:
    """Eine Tabelle als CSV, streamend.

    Der Dateiname enthält Grow-Nummer und Tabelle: ein Download namens `measurements.csv`
    ist nach dem dritten Grow nicht mehr zuzuordnen.
    """
    grow = await _require_grow(session, grow_id)
    _require_dataset(dataset)
    return _stream(grow, dataset, "csv", context, since, until)


@router.get("/{grow_id}/{dataset}.ndjson", summary="Tabelle als NDJSON")
async def export_ndjson(
    grow_id: str,
    dataset: str,
    session: SessionDep,
    context: ContextDep,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
) -> StreamingResponse:
    """Eine Tabelle als NDJSON — eine Zeile je Datensatz.

    Kein JSON-Array: das müsste der Empfänger ganz im Speicher halten, und dann wäre das
    Streaming auf der Serverseite umsonst.
    """
    grow = await _require_grow(session, grow_id)
    _require_dataset(dataset)
    return _stream(grow, dataset, "ndjson", context, since, until)


def _stream(
    grow: Grow,
    dataset: str,
    fmt: str,
    context: ContextDep,
    since: datetime | None,
    until: datetime | None,
) -> StreamingResponse:
    """Baut die streamende Antwort — mit **eigener** Session.

    Siehe Modulkopf: die Session der Dependency ist geschlossen, wenn dieser Generator
    läuft.
    """

    async def produce() -> AsyncIterator[str]:
        writer = as_csv if fmt == "csv" else as_ndjson
        async with context.database.session_factory() as own_session:
            async for chunk in writer(
                own_session, dataset, grow_id=grow.id, since=since, until=until
            ):
                yield chunk
        log.info(
            "Export ausgeliefert",
            extra={"grow": grow.id, "tabelle": dataset, "format": fmt},
        )

    filename = f"grow-{grow.number}-{dataset}.{fmt}"
    return StreamingResponse(
        produce(),
        media_type=MEDIA_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _require_grow(session: SessionDep, grow_id: str) -> Grow:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    return grow


def _require_dataset(name: str) -> None:
    if name not in BY_NAME:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Unbekannte Tabelle '{name}'. Vorhanden: "
                f"{', '.join(dataset.name for dataset in DATASETS)}."
            ),
        )
