"""HTTP-Middleware: Korrelations-ID und Zugriffsprotokoll."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from core.clock import Clock
from core.logging import get_logger, set_correlation_id

log = get_logger(__name__)

CORRELATION_HEADER = "X-Correlation-ID"


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Übernimmt eine mitgelieferte Korrelations-ID oder erzeugt eine neue.

    Die ID landet in jeder Logzeile des Requests und im Antwort-Header, damit sich
    eine spätere Automationsentscheidung bis zum Auslöser zurückverfolgen lässt.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        correlation_id = request.headers.get(CORRELATION_HEADER) or uuid.uuid4().hex
        set_correlation_id(correlation_id)
        # Hier stand ein `try: … finally: pass`. Der `finally`-Block tat nichts, und ein
        # `try`, das nichts aufräumt, liest sich wie eine vergessene Absicht (Review P3).
        response = await call_next(request)
        response.headers[CORRELATION_HEADER] = correlation_id
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Protokolliert Methode, Pfad, Status und Dauer."""

    def __init__(self, app: object, clock: Clock) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._clock = clock

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = self._clock.monotonic()
        response = await call_next(request)
        log.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((self._clock.monotonic() - started) * 1000, 2),
            },
        )
        return response
