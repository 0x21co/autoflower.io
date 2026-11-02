"""Datenbankzugriff.

Eine Datenbank hält relationale Daten, Time-Series, JSON und Events (ADR-0002).
Hypertables und Aggregate werden in Migrationen angelegt, nicht hier.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import Pool

from core.config import Settings

# Feste Benennungskonvention: sonst erzeugt Alembic Constraint-Namen, die sich
# zwischen Migrationen nicht wiederfinden lassen.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Base(DeclarativeBase):
    """Basisklasse aller ORM-Modelle."""

    metadata = metadata

    def __repr__(self) -> str:
        pk = getattr(self, "id", None)
        return f"<{type(self).__name__} id={pk!r}>"


def create_engine(settings: Settings, *, poolclass: type[Pool] | None = None) -> AsyncEngine:
    """Die Engine der Anlage.

    `poolclass` ist für **einen** Aufrufer da: die Testreihe (WP-142). Sie baut die Engine
    einmal für alle Tests statt einmal je Test und braucht dafür `NullPool` — jeder Test
    läuft in seinem eigenen Event-Loop, und eine im Pool gehaltene Verbindung gehört immer
    dem Loop, der sie geöffnet hat. Ohne Pool gibt es nichts, was einen geschlossenen Loop
    überdauert. Im Betrieb bleibt der Pool, denn dort läuft genau ein Loop.
    """
    if poolclass is not None:
        return create_async_engine(
            str(settings.database_url), echo=settings.database_echo, poolclass=poolclass
        )
    return create_async_engine(
        str(settings.database_url),
        echo=settings.database_echo,
        pool_size=settings.database_pool_size,
        pool_pre_ping=True,
        # Der Hub läuft lange; abgestandene Verbindungen recyceln.
        pool_recycle=1800,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        engine,
        expire_on_commit=False,
        autoflush=False,
    )


class Database:
    """Hält Engine und Session-Factory und räumt beim Herunterfahren auf."""

    def __init__(self, settings: Settings, *, engine: AsyncEngine | None = None) -> None:
        """`engine` übergibt eine schon gebaute Engine, statt eine neue zu erzeugen.

        Auch das ist für die Testreihe (WP-142): dort teilen sich alle Tests **eine**
        Engine, und die App darf sich nicht daneben eine zweite bauen — sonst hat der Test
        seine Zeilen in der einen Verbindung und die App sucht sie in der anderen.
        """
        self._engine = engine if engine is not None else create_engine(settings)
        self._session_factory = create_session_factory(self._engine)

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        """Für Fälle ausserhalb des Request-Zyklus: Hintergrundtasks, Tests, Seed."""
        return self._session_factory

    async def session(self) -> AsyncIterator[AsyncSession]:
        """Session pro Request. Commit beim Erfolg, Rollback beim Fehler."""
        async with self._session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def ping(self) -> bool:
        """Verbindungstest für `/health`."""
        try:
            async with self._engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 — eine Health-Prüfung darf nie werfen
            return False
        return True

    async def close(self) -> None:
        await self._engine.dispose()


__all__ = [
    "Base",
    "Database",
    "create_engine",
    "create_session_factory",
    "metadata",
]
