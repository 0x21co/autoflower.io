"""Akzeptierte Probleme in Insights (WP-380a).

**Nicht dasselbe wie das in WP-372 entfernte `acknowledged_at`.** Jenes Feld war reine
Dokumentation ohne jede Wirkung — Engine und Analyse haben nie darauf geschaut, ein
quittierter Alarm blieb genauso offen wie ein unquittierter. Dieses Modul ändert nichts
am Alarm-/Insight-/Empfehlungs-/Prognosevertrag selbst: ein Alarm bleibt offen, bis die
Anlage den Zustand als vorbei erkennt. Es speichert nur eine zusätzliche, unabhängige
Nutzerentscheidung — „ich habe das gesehen, zeig es mir nicht mehr dramatisch an" —, die
aktiv abgefragt wird, um die Übersichtsseiten zu entlasten, statt nur zur Anzeige zu
stehen.

**Generisch statt vier ähnlicher Felder.** Alarm, Empfehlung, Prognose und Insight
bekommen dieselbe kleine Tabelle (`subject_kind` unterscheidet sie), damit ein künftiger
Verwendungszweck mit derselben Form (z. B. „So lassen" bei optionalen Hinweisen aus
`REGELBETRIEB_UX_KONZEPT.md` Abschnitt 4.3, WP-376) dieselbe Tabelle mitnutzen kann statt
eine zweite, fast identische Struktur anzulegen.

**Kein serverseitiger Ablauf-Job.** Ob eine Akzeptanz noch gilt, wird beim Lesen
entschieden, nicht durch einen Hintergrundlauf, der Zeilen aufräumt — dieselbe
Zurückhaltung wie beim reinen Speichern ohne Bewertung in `ai/insights.py`. Für Alarm,
Empfehlung und Prognose reicht dafür die Existenz der Zeile: eine neue Alarmauslösung,
eine neue Empfehlung oder eine neue Prognose bekommt ohnehin eine neue Kennung, gegen die
keine Akzeptanz besteht — „wesentliche Änderung" ist damit bereits durch die Kennung
abgebildet. Nur ein Insight ist ein **anhaltender** Zustand mit derselben Kennung über
viele Ereignisse hinweg (`ai/insights.py::Insight`, „ein anhaltender Zustand ist ein
Insight, nicht einer je Zyklus"); dafür merkt sich `state_snapshot` die `occurrences` zum
Zeitpunkt der Akzeptanz, und die Übersichtsseite vergleicht das beim Lesen selbst.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, UniqueConstraint, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import JsonDict, Timestamped, UUIDPrimaryKey


class AcknowledgementSubject(enum.StrEnum):
    """Welche Problemart akzeptiert wurde — dieselben vier wie `ResolutionKind` im
    Frontend (`frontend/lib/insight-resolution.ts`)."""

    ALERT = "alert"
    RECOMMENDATION = "recommendation"
    FORECAST = "forecast"
    INSIGHT = "insight"


class UserAcknowledgement(Base, UUIDPrimaryKey, Timestamped):
    """Eine akzeptierte Problem-Kennung innerhalb eines Grows."""

    __tablename__ = "user_acknowledgement"
    __table_args__ = (
        UniqueConstraint(
            "grow_id", "subject_kind", "subject_id", name="uq_user_acknowledgement_subject"
        ),
    )

    grow_id: Mapped[str] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_kind: Mapped[AcknowledgementSubject] = mapped_column(
        Enum(AcknowledgementSubject, name="acknowledgement_subject"), nullable=False
    )
    subject_id: Mapped[str] = mapped_column(String(64), nullable=False)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state_snapshot: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Ein kleiner Fingerabdruck des Zustands zum Zeitpunkt der Akzeptanz — bisher nur für
    `insight` befüllt (`{"occurrences": <int>}`), bei den anderen drei Arten leer, weil
    dort schon die Kennung selbst eine wesentliche Änderung anzeigt."""


async def acknowledge(
    session: AsyncSession,
    *,
    grow_id: str,
    subject_kind: AcknowledgementSubject,
    subject_id: str,
    now: datetime,
    state_snapshot: JsonDict | None = None,
) -> UserAcknowledgement:
    """Akzeptiert ein Problem — erneuter Aufruf erneuert nur den Zeitstempel/Snapshot."""
    existing = await session.scalar(
        select(UserAcknowledgement).where(
            UserAcknowledgement.grow_id == grow_id,
            UserAcknowledgement.subject_kind == subject_kind,
            UserAcknowledgement.subject_id == subject_id,
        )
    )
    if existing is not None:
        existing.acknowledged_at = now
        existing.state_snapshot = state_snapshot or {}
        await session.flush()
        return existing
    row = UserAcknowledgement(
        grow_id=grow_id,
        subject_kind=subject_kind,
        subject_id=subject_id,
        acknowledged_at=now,
        state_snapshot=state_snapshot or {},
    )
    session.add(row)
    await session.flush()
    return row


async def unacknowledge(
    session: AsyncSession,
    *,
    grow_id: str,
    subject_kind: AcknowledgementSubject,
    subject_id: str,
) -> bool:
    """Nimmt eine Akzeptanz zurück. Gibt zurück, ob es überhaupt eine gab."""
    existing = await session.scalar(
        select(UserAcknowledgement).where(
            UserAcknowledgement.grow_id == grow_id,
            UserAcknowledgement.subject_kind == subject_kind,
            UserAcknowledgement.subject_id == subject_id,
        )
    )
    if existing is None:
        return False
    await session.delete(existing)
    await session.flush()
    return True


async def list_for_grow(session: AsyncSession, grow_id: str) -> list[UserAcknowledgement]:
    """Alle akzeptierten Probleme dieses Grows — die Übersichtsseite entscheidet selbst,
    ob eine Akzeptanz angesichts der aktuellen Daten (z. B. gestiegene `occurrences`
    eines Insights) noch gilt."""
    return list(
        (
            await session.scalars(
                select(UserAcknowledgement).where(UserAcknowledgement.grow_id == grow_id)
            )
        ).all()
    )
