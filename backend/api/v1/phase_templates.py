"""Phasen-Template-Endpunkte (Spec §12, WP-082).

Ein Template ist der Startpunkt eines Grows: *„ich habe den Samen eingesetzt"* — und
danach steht fest, welche Werte in welcher Phase gelten. Zwei Templates werden
mitgeliefert (`is_system`), weitere kommen als Datei dazu.

Die Entscheidung, **was** in ein Template gehört und was nicht, steht in
`grow/phase_templates.py`. Der Unterschied zum Grow-Profil (`api/v1/profiles.py`) in
einem Satz: ein Profil beschreibt eine **Anlage** samt Zonen und Grenzen, ein Template
nur den **Verlauf** — und wird deshalb beim Anlegen eines Grows ausgewählt, nicht beim
Einrichten der Box.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import SessionDep
from core.logging import get_logger
from grow.models import Grow, PhaseTemplate
from grow.phase_templates import apply, from_yaml, to_yaml, validate

log = get_logger(__name__)

router = APIRouter(prefix="/phase-templates", tags=["phase-templates"])


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    key: str
    version: int
    name: str
    description: str | None
    medium: str | None
    cultivar_type: str | None
    is_system: bool
    source: str | None
    data: dict[str, Any]
    created_at: datetime


class TemplateIn(BaseModel):
    """Ein Template von Hand anlegen. Der übliche Weg ist der Import einer Datei."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    medium: str | None = Field(default=None, max_length=32)
    cultivar_type: str | None = Field(default=None, max_length=32)
    source: str | None = Field(default=None, max_length=200)
    data: dict[str, Any] = Field(default_factory=dict)


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replace: bool = False
    """Vorhandene Phasen ersetzen. Ohne dies wird ein Grow mit Phasen abgelehnt —
    Zielbereiche im Betrieb auszutauschen soll jemand ausdrücklich verlangen."""


class ApplyOut(BaseModel):
    ok: bool
    summary: str
    phases: list[str]
    safety: list[str]
    skipped: list[dict[str, str]]


async def _next_version(session: AsyncSession, key: str) -> int:
    """Die nächste freie Version eines Schlüssels.

    Ein zweites Template mit demselben `key` überschreibt nicht, sondern wird Version 2.
    Das ist der Grund, aus dem die Tabelle überhaupt versioniert ist: ein Grow zieht
    Kopien, und für einen abgeschlossenen Grow muss sich später noch sagen lassen, mit
    welchen Werten er gefahren wurde.
    """
    highest = await session.scalar(
        select(func.max(PhaseTemplate.version)).where(PhaseTemplate.key == key)
    )
    return int(highest or 0) + 1


async def _newest(session: AsyncSession, key: str) -> PhaseTemplate:
    template = await session.scalar(
        select(PhaseTemplate)
        .where(PhaseTemplate.key == key)
        .order_by(PhaseTemplate.version.desc())
        .limit(1)
    )
    if template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"kein Template '{key}'")
    return template


@router.get("", response_model=list[TemplateOut], summary="Phasen-Templates auflisten")
async def list_templates(
    session: SessionDep,
    medium: str | None = Query(default=None),
    cultivar_type: str | None = Query(default=None),
    all_versions: bool = Query(default=False),
) -> list[PhaseTemplate]:
    """Templates, neueste Version je Schlüssel zuerst.

    `all_versions=false` (Standard) zeigt je Schlüssel nur die neueste. Ältere Fassungen
    sind für die Nachvollziehbarkeit da, nicht für die Auswahl — wer einen Grow anlegt,
    soll nicht zwischen fünf Versionen desselben Rezepts raten.
    """
    query = select(PhaseTemplate).order_by(PhaseTemplate.key, PhaseTemplate.version.desc())
    if medium is not None:
        query = query.where(PhaseTemplate.medium == medium)
    if cultivar_type is not None:
        query = query.where(PhaseTemplate.cultivar_type == cultivar_type)

    rows = list((await session.scalars(query)).all())
    if all_versions:
        return rows

    seen: set[str] = set()
    newest: list[PhaseTemplate] = []
    for row in rows:
        if row.key not in seen:
            seen.add(row.key)
            newest.append(row)
    return newest


@router.get("/{key}", response_model=TemplateOut, summary="Ein Template")
async def get_template(key: str, session: SessionDep) -> PhaseTemplate:
    return await _newest(session, key)


@router.get("/{key}/export", response_class=Response, summary="Template als YAML")
async def export_template(key: str, session: SessionDep) -> Response:
    template = await _newest(session, key)
    return Response(
        content=to_yaml(template),
        media_type="application/yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{template.key}-v{template.version}.yaml"'
        },
    )


@router.post("", response_model=TemplateOut, status_code=status.HTTP_201_CREATED, summary="Anlegen")
async def create_template(payload: TemplateIn, session: SessionDep) -> PhaseTemplate:
    problems = validate(payload.data)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"probleme": problems})

    template = PhaseTemplate(
        **payload.model_dump(exclude={"data"}),
        data=payload.data,
        version=await _next_version(session, payload.key),
        is_system=False,
    )
    session.add(template)
    await session.flush()
    return template


@router.post(
    "/import",
    response_model=TemplateOut,
    status_code=status.HTTP_201_CREATED,
    summary="Template aus YAML einspielen",
)
async def import_template(
    session: SessionDep,
    document: Annotated[str, Body(media_type="application/yaml")],
    source: str | None = Query(default=None),
) -> PhaseTemplate:
    """Spielt eine Template-Datei ein.

    Alle Probleme kommen **auf einmal** zurück, nicht das erste: wer eine Datei
    korrigiert, will sie einmal korrigieren und nicht fünfmal einspielen.
    """
    header, data, problems = from_yaml(document)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"probleme": problems})

    key = str(header["key"])
    template = PhaseTemplate(
        key=key,
        version=await _next_version(session, key),
        name=str(header["name"]),
        description=header.get("description"),
        medium=header.get("medium"),
        cultivar_type=header.get("cultivar_type"),
        # Die eingespielte Datei ist nie `is_system`: die Startausstattung soll sich
        # nicht durch einen Import ersetzen lassen.
        is_system=False,
        source=source or header.get("source"),
        data=data,
    )
    session.add(template)
    await session.flush()
    log.info("Phasen-Template eingespielt", extra={"template": key, "version": template.version})
    return template


@router.delete(
    "/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Löschen",
)
async def delete_template(key: str, session: SessionDep) -> Response:
    """Löscht alle Versionen eines Schlüssels.

    Mitgelieferte Templates bleiben: sie sind die Startausstattung, und ein Fehlgriff
    liesse sich sonst nur über einen erneuten Seed rückgängig machen. Wer sie ändern
    will, legt eine Kopie unter eigenem Schlüssel an.
    """
    rows = list(
        (await session.scalars(select(PhaseTemplate).where(PhaseTemplate.key == key))).all()
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"kein Template '{key}'")
    if any(row.is_system for row in rows):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"'{key}' ist mitgeliefert und wird nicht gelöscht — für eigene Änderungen "
            f"eine Kopie unter neuem Schlüssel anlegen",
        )
    for row in rows:
        await session.delete(row)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{key}/apply/{grow_id}", response_model=ApplyOut, summary="Auf einen Grow anwenden")
async def apply_template(
    key: str, grow_id: str, session: SessionDep, payload: ApplyIn | None = None
) -> ApplyOut:
    """Legt die Phasen des Templates am Grow an — als **Kopien**.

    Der Grow verweist danach nicht auf das Template: er darf sich nicht ändern, weil
    jemand das Template bearbeitet. Woher eine Phase stammt, steht an ihr selbst
    (`template_key`).
    """
    template = await _newest(session, key)
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"kein Grow '{grow_id}'")

    report = await apply(session, template, grow, replace=(payload or ApplyIn()).replace)
    return ApplyOut(
        ok=report.ok,
        summary=report.describe(),
        phases=report.phases,
        safety=report.safety,
        skipped=[{"was": what, "grund": why} for what, why in report.skipped],
    )
