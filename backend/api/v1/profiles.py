"""Profil-Endpunkte (Spec §13).

Die Entscheidung, **was** in ein Profil gehört, steht in `grow/profiles.py` — kurz: ein
Profil ist ein Rezept, keine Anlagenbeschreibung. Geräte gehen nicht mit, dafür gibt es
`GET/POST /devices/export|import`.

Der wichtigste Weg, wie ein Profil entsteht, ist `POST /profiles/from-grow/{grow_id}`:
„der lief gut, mach mir daraus ein Rezept". Ein Profil von Hand zu tippen ist die
Ausnahme.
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
from grow.models import Grow, GrowPhase, GrowProfile, ProfileKind, Zone
from grow.profiles import ApplyReport, apply, capture, from_yaml, to_yaml, validate

log = get_logger(__name__)

router = APIRouter(prefix="/profiles", tags=["profiles"])


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    version: int
    kind: ProfileKind
    description: str | None
    is_template: bool
    source: str | None
    data: dict[str, Any]
    created_at: datetime


class ProfileIn(BaseModel):
    """Ein Profil von Hand anlegen."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    kind: ProfileKind = ProfileKind.COMPLETE
    description: str | None = None
    is_template: bool = False
    data: dict[str, Any] = Field(default_factory=dict)


class CaptureIn(BaseModel):
    """Einen Grow als Profil festhalten."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    is_template: bool = False


class ApplyOut(BaseModel):
    """Was das Anwenden getan hat — und was nicht."""

    ok: bool
    summary: str
    zones: list[str]
    phases: list[str]
    safety: list[str]
    skipped: list[dict[str, str]]


def _to_apply_out(report: ApplyReport) -> ApplyOut:
    return ApplyOut(
        ok=report.ok,
        summary=report.describe(),
        zones=report.zones,
        phases=report.phases,
        safety=report.safety,
        skipped=[{"was": what, "grund": why} for what, why in report.skipped],
    )


async def _next_version(session: AsyncSession, name: str) -> int:
    """Die nächste freie Version eines Namens.

    Die Tabelle hat `UniqueConstraint(name, version)` seit WP-003 — Profile sind also von
    Anfang an versioniert gedacht. Ein zweites Profil mit demselben Namen überschreibt
    darum nicht, sondern wird Version 2. Wer eine alte Fassung nicht mehr braucht, löscht
    sie ausdrücklich.
    """
    highest = await session.scalar(
        select(func.max(GrowProfile.version)).where(GrowProfile.name == name)
    )
    return int(highest or 0) + 1


@router.get("", response_model=list[ProfileOut], summary="Profile auflisten")
async def list_profiles(
    session: SessionDep,
    kind: ProfileKind | None = Query(default=None),
    templates_only: bool = Query(default=False),
) -> list[GrowProfile]:
    """Profile, neueste Version je Name zürst."""
    query = select(GrowProfile).order_by(GrowProfile.name, GrowProfile.version.desc())
    if kind is not None:
        query = query.where(GrowProfile.kind == kind)
    if templates_only:
        query = query.where(GrowProfile.is_template.is_(True))
    return list((await session.scalars(query)).all())


@router.post(
    "", response_model=ProfileOut, status_code=status.HTTP_201_CREATED, summary="Profil anlegen"
)
async def create_profile(payload: ProfileIn, session: SessionDep) -> GrowProfile:
    """Legt ein Profil aus mitgegebenen Daten an.

    Prüft `data` sofort und nennt **alle** Probleme: wer ein Profil schreibt, will nicht
    fünfmal senden, um fünf Fehler zu finden.
    """
    problems = validate(payload.data)
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Profil unbrauchbar: " + " · ".join(problems),
        )

    profile = GrowProfile(
        name=payload.name,
        version=await _next_version(session, payload.name),
        kind=payload.kind,
        description=payload.description,
        is_template=payload.is_template,
        data=payload.data,
    )
    session.add(profile)
    await session.commit()
    return profile


@router.post(
    "/from-grow/{grow_id}",
    response_model=ProfileOut,
    status_code=status.HTTP_201_CREATED,
    summary="Grow als Profil festhalten",
)
async def capture_grow(grow_id: str, payload: CaptureIn, session: SessionDep) -> GrowProfile:
    """Macht aus einem Grow ein Profil (Spec §13).

    Der wichtigste Weg, wie ein Profil entsteht. Mitgenommen werden Zonen, Phasen mit
    Zielbereichen und Lichtplan sowie die geräteunabhängigen Sicherheitsgrenzen —
    **keine Geräte** (die Begründung steht in `grow/profiles.py`).
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    zones = list((await session.scalars(select(Zone).where(Zone.grow_id == grow_id))).all())
    phases = list(
        (await session.scalars(select(GrowPhase).where(GrowPhase.grow_id == grow_id))).all()
    )
    if not phases:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Der Grow hat keine Phasen — ein Profil ohne Phasen enthält keine "
                "Zielbereiche und damit kein Rezept (Spec §12)."
            ),
        )

    profile = GrowProfile(
        name=payload.name,
        version=await _next_version(session, payload.name),
        kind=ProfileKind.COMPLETE,
        description=payload.description,
        is_template=payload.is_template,
        source=f"grow:{grow.number}",
        data=capture(grow, zones, phases),
    )
    session.add(profile)
    await session.commit()
    log.info("Profil aus Grow erzeugt", extra={"profil": profile.name, "grow": grow_id})
    return profile


@router.get("/{profile_id}", response_model=ProfileOut, summary="Profil ansehen")
async def get_profile(profile_id: str, session: SessionDep) -> GrowProfile:
    profile = await session.get(GrowProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profil unbekannt")
    return profile


@router.get("/{profile_id}/export", summary="Profil als YAML")
async def export_profile(profile_id: str, session: SessionDep) -> Response:
    """Ein Profil zum Weitergeben (Spec §13).

    YAML und nicht JSON: ein Profil wird gelesen und von Hand angepasst, und die
    Zielbereiche einer Phase sind in YAML ohne Klammern lesbar.
    """
    profile = await session.get(GrowProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profil unbekannt")
    return Response(content=to_yaml(profile), media_type="application/yaml")


@router.post(
    "/import",
    response_model=ProfileOut,
    status_code=status.HTTP_201_CREATED,
    summary="Profil aus YAML einlesen",
)
async def import_profile(
    session: SessionDep,
    document: Annotated[str, Body(media_type="application/yaml")],
    source: str | None = Query(default=None),
) -> GrowProfile:
    """Liest ein Profil aus YAML ein.

    Ein Profil mit bekanntem Namen wird eine neue **Version**, nicht ein Ersatz: die
    Tabelle ist seit WP-003 auf `(name, version)` eindeutig, und ein Import soll nichts
    überschreiben, was jemand behalten wollte.
    """
    header, data, problems = from_yaml(document)
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Profil unbrauchbar: " + " · ".join(problems),
        )

    name = str(header["name"])
    profile = GrowProfile(
        name=name,
        version=await _next_version(session, name),
        kind=ProfileKind(header.get("kind", ProfileKind.COMPLETE.value)),
        description=header.get("description"),
        is_template=bool(header.get("is_template", False)),
        source=source or "import",
        data=data,
    )
    session.add(profile)
    await session.commit()
    log.info("Profil importiert", extra={"profil": name, "version": profile.version})
    return profile


@router.post("/{profile_id}/apply/{grow_id}", response_model=ApplyOut, summary="Profil anwenden")
async def apply_profile(
    profile_id: str,
    grow_id: str,
    session: SessionDep,
    replace: bool = Query(default=False),
) -> ApplyOut:
    """Wendet ein Profil auf einen Grow an (Spec §12, §13).

    **Antwortet mit 200 und einem Bericht, auch wenn nichts gesetzt wurde.** Das ist
    dieselbe Haltung wie beim Ingest und beim Geräte-Import: was nicht passiert ist,
    steht mit Grund in `skipped`, statt als Fehlercode ohne Einzelheiten.

    Ohne `replace` wird abgelehnt, wenn der Grow schon Phasen hat — ein Profil darauf zu
    legen würde Zielbereiche im Betrieb austauschen.
    """
    profile = await session.get(GrowProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profil unbekannt")
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    report = await apply(session, profile, grow, replace=replace)
    if report.ok:
        await session.commit()
    else:
        # Nichts halb anwenden: ein Profil, das zur Hälfte greift, ist schwerer zu
        # reparieren als eines, das gar nicht greift.
        await session.rollback()
    return _to_apply_out(report)


@router.delete(
    "/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Profil loeschen",
)
async def delete_profile(profile_id: str, session: SessionDep) -> Response:
    """Löscht ein Profil.

    Ohne Rückfrage: ein Profil ist ein Rezept, keine Historie. Was daraus entstanden
    ist — Grows, Phasen, Messwerte — bleibt unberührt, und dafür gibt es die Prüfung
    aus WP-043 an den jeweiligen Endpunkten.
    """
    profile = await session.get(GrowProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profil unbekannt")
    await session.delete(profile)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
