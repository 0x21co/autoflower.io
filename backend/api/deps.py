"""FastAPI-Dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, WebSocket, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.context import AppContext
from core.clock import Clock
from core.config import Settings
from core.events import EventBus
from devices.registry import DriverRegistry
from media.storage import ImageStore, build_store
from sensors.ingest import IngestService
from sensors.repository import MeasurementRepository


def get_context(request: Request) -> AppContext:
    context: AppContext = request.app.state.context
    return context


ContextDep = Annotated[AppContext, Depends(get_context)]


def get_ws_context(websocket: WebSocket) -> AppContext:
    """Kontext für WebSocket-Routen.

    Eigene Funktion, weil FastAPI dort **kein** `Request` übergibt, sondern ein
    `WebSocket`. `ContextDep` an einer WebSocket-Route ergibt darum zur Laufzeit
    `TypeError: get_context() missing 1 required positional argument: 'request'` — und
    zwar erst beim Verbinden, nicht beim Start.
    """
    context: AppContext = websocket.app.state.context
    return context


WsContextDep = Annotated[AppContext, Depends(get_ws_context)]


def get_settings_dep(context: ContextDep) -> Settings:
    return context.settings


def get_image_store(context: ContextDep) -> ImageStore:
    """Die Bildablage, gebunden an die Konfiguration **dieser** Anwendung.

    Über die Dependency und nicht als Modulzustand: sonst zeigte die Ablage in Tests auf
    das echte Medien-Verzeichnis, und das fällt nicht auf, weil der Test grün bleibt.

    **Kein stilles Ausweichen** (WP-515): ist USB als Ziel gewählt und der Stick gerade
    nicht bereit, gibt es hier keine Ablage — 503, nicht eine Kopie an einem Ort, den
    niemand erwartet.
    """
    store, problem = build_store(context.settings, context.clock.now())
    if store is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, problem)
    return store


def get_clock(context: ContextDep) -> Clock:
    return context.clock


def get_events(context: ContextDep) -> EventBus:
    return context.events


def get_drivers(context: ContextDep) -> DriverRegistry:
    return context.drivers


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ImageStoreDep = Annotated[ImageStore, Depends(get_image_store)]
ClockDep = Annotated[Clock, Depends(get_clock)]
EventsDep = Annotated[EventBus, Depends(get_events)]
DriversDep = Annotated[DriverRegistry, Depends(get_drivers)]


async def get_session(context: ContextDep) -> AsyncIterator[AsyncSession]:
    """Datenbank-Session pro Request."""
    async for session in context.database.session():
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_ingest_service(session: SessionDep, context: ContextDep) -> IngestService:
    return IngestService(session=session, clock=context.clock, events=context.events)


def get_measurement_repository(session: SessionDep, context: ContextDep) -> MeasurementRepository:
    return MeasurementRepository(session=session, clock=context.clock)


IngestDep = Annotated[IngestService, Depends(get_ingest_service)]
MeasurementsDep = Annotated[MeasurementRepository, Depends(get_measurement_repository)]


def require_admin(request: Request, was: str) -> None:
    """Verlangt mindestens `admin` — **aber nur, wenn überhaupt jemand angemeldet ist**.

    Ohne Anmeldepflicht (`MOTHERPLANT_REQUIRE_AUTH=false`, der Standard nach §57) gibt es
    keinen Benutzer, und dann gilt hier nichts: eine Anlage, die niemanden kennt, kann
    niemanden einordnen. Sobald eine Anmeldung verlangt ist, hat jeder Aufruf einen
    Benutzer, und die Prüfung greift.

    Zentral hier statt je Endpunkt dupliziert (zürst nur in `grows.py` für den
    Autonomie-Level, WP-031b) — ein zweiter, leicht abweichender Nachbau hätte irgendwann
    eine andere Fehlermeldung oder eine vergessene Prüfung ergeben.
    """
    from auth.models import Role, User, may

    user = getattr(request.state, "user", None)
    if user is None:
        return
    if isinstance(user, User) and not may(user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Um {was} zu dürfen, braucht es die Rolle 'admin'. "
                f"Ihre Rolle ist '{user.role.value}'."
            ),
        )


def refuse_agent(request: Request, was: str) -> None:
    """Verweigert einem Agenten (API-Token oder MCP) eine Änderung, die nur ein Mensch macht.

    Für Fälle, in denen der **Pfad** nicht sagt, was die Anfrage tut — der Autonomie-Level
    steckt im Body von `PATCH /grows/{id}` (ADR-0037, Entscheidung 3). Die Sperre hängt am
    Anmeldeweg, nicht an der Rolle: auch der Token eines `owner` darf es nicht.
    """
    if getattr(request.state, "agent", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Agenten dürfen {was} nicht. Das ändert nur ein Mensch in der Oberfläche.",
        )
