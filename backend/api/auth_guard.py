"""Anmeldepflicht für die API (Spec §57, §58, ADR-0013, WP-031a).

**Eine Stelle, an der entschieden wird, ob ein Aufruf zulässig ist** — dieselbe Haltung wie
bei `api/node_auth.py` für den Ingest-Pfad. Wer einen weiteren Weg in die API baut, hängt ihn
hier an; sonst gibt es zwei Antworten auf dieselbe Frage.

**Warum eine Middleware und keine Abhängigkeit an jedem Endpunkt:** es gibt über hundert
Endpunkte. Eine Pflicht, die an jedem einzeln hängt, fehlt irgendwann an einem — und zwar an
dem, der neu dazukommt. Die Ausnahmen stehen dafür ausdrücklich in einer Liste, die man lesen
kann.

**Die Regel:** lesen darf jeder angemeldete Benutzer, schreiben ab `operator` — ausser bei den
Pfaden in `RULES`, wo es `admin` braucht (Sicherheitsgrenzen, Einrichtung), und der
Benutzerverwaltung, die dem `owner` gehört. Die Begründung je Zeile steht dort.

**Der Autonomie-Level wird nicht hier geprüft**, sondern in `api/v1/grows.py`: er hängt an
`PATCH /grows/{id}`, und derselbe Pfad ändert auch den Namen eines Grows. Ein Pfad sagt nicht
immer, was eine Anfrage tut — und eine Berechtigungsprüfung, die das behauptet, ist entweder
zu streng oder zu lasch.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from auth.models import ApiToken, Role, TokenScope, User, may
from auth.service import (
    COOKIE_NAME,
    first_user_pending,
    resolve,
    resolve_api_token,
)
from core.clock import Clock
from core.database import Database
from core.logging import get_logger

log = get_logger(__name__)

OPEN_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/health",
        "/api/v1/auth/login",
        "/api/v1/auth/status",
        "/health",
        "/docs",
        "/openapi.json",
        "/redoc",
    }
)
"""Pfade, die ohne Anmeldung erreichbar bleiben — **und warum jeder einzelne**.

* `health` — eine Überwachung, die sich anmelden muss, überwacht die Anmeldung mit.
* `auth/login` — sonst könnte sich niemand anmelden.
* `auth/status` — damit die Oberfläche weiss, ob sie eine Anmeldemaske zeigen muss. Sie
  verrät nichts ausser „Anmeldung ist verlangt: ja/nein" und ob es überhaupt Benutzer gibt.
* `docs`, `openapi.json`, `redoc` — die Schnittstellenbeschreibung. Sie enthält keine Daten
  der Anlage; wer sie schützen will, stellt die Anlage nicht ins Internet.
"""

OPEN_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GET", re.compile(r"^/api/v1/firmware/releases/[^/]+/binary$")),
    # **OAuth (ADR-0038): die Anmeldung für MCP-Clients — sie kann nicht selbst eine Anmeldung
    # verlangen.** Metadaten sind öffentlich, die Registrierung legt nur einen Client an (der
    # ohne Benutzer-Freigabe nichts kann), `authorize` prüft Name und Passwort selbst, `token`
    # verlangt Code und PKCE-Beleg. Feste Pfade, an beiden Enden verankert.
    (
        "GET",
        re.compile(r"^/\.well-known/oauth-(protected-resource|authorization-server)(/mcp)?$"),
    ),
    ("GET", re.compile(r"^/oauth/authorize$")),
    ("POST", re.compile(r"^/oauth/(authorize|register|token)$")),
    ("OPTIONS", re.compile(r"^/oauth/(register|token)$")),
)
"""Wie `OPEN_PATHS`, nur mit einer Kennung **im** Pfad — und **ohne** Tokenpflicht (WP-224).

Bisher genau ein Eintrag: die Binärdatei eines Release, die ein Node beim OTA-Update lädt.

**Warum ohne Schutz, und warum das kein Widerspruch ist.** Die Garantie dieses Weges ist
die **Signatur**, nicht der Transport (ADR-0018): der Node prüft sie über den behaupteten
Digest, **bevor er ein Byte anfragt** (`firmware/esp32/src/ota.cpp`), und ein Image ohne
gültige Signatur wird verworfen, egal woher es kam. Die Datei selbst enthält kein
Geheimnis — sie ist für jede Anlage dieselbe, und der öffentliche Signierschlüssel darf
ohnehin jeder kennen.

**Der Endpunkt war immer so gedacht** („Bewusst ohne Zugriffsschutz", `api/v1/firmware.py`)
— nur hat die Middleware ihn geschlossen, und das fiel nicht auf, weil OTA auf einer
öffentlichen Instanz noch nie gelaufen ist. Am 2026-09-07 nachgemessen: der Node bekommt
`401` und bricht nach bestandener Signaturprüfung ab.

**Was daran offen bleibt und wohin es gehört:** eine ~1 MB grosse Datei, die jeder ohne
Anmeldung ziehen kann, ist ein Missbrauchspfad (§5 — „Missbrauchspfade brauchen Grenzen").
Die Grenze gehört an die Kante, nicht in diesen Endpunkt: **ein** `limit_req` für die
Instanz statt einer Zählung je Route. Das ist WP-191, ausdrücklich als Akzeptanzpunkt.

**Kein Präfix, ein Segment, an beiden Enden verankert** — dieselbe Disziplin wie bei
`OPEN_ENDPOINT_PATTERNS`, und aus demselben Grund (ADR-0022 P0-2): `[^/]+` und `^…$`,
sonst öffnet `…/binary/../../nodes/x/token` einen Verwaltungspfad.
"""

OPEN_ENDPOINTS: frozenset[tuple[str, str]] = frozenset({("POST", "/api/v1/measurements")})

OPEN_ENDPOINT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("POST", re.compile(r"^/api/v1/ingest/cameras/[^/]+/images$")),
    ("POST", re.compile(r"^/api/v1/ingest/nodes/[^/]+/heartbeat$")),
    # Der Rueckweg (WP-233, ADR-0029): der Node holt die Einstellungen seiner Kamera.
    # **Lesend und trotzdem hier** — ohne diesen Eintrag bekaeme ein Node 401, und die
    # Einstellungen aus der Oberflaeche erreichten ihn nie. Geprueft wird wie ueberall im
    # Ingest-Pfad das `X-Node-Token`, und der Endpunkt laesst nur die eigene Kamera durch.
    ("GET", re.compile(r"^/api/v1/ingest/cameras/[^/]+/config$")),
    # Live-Ansicht (WP-261, ADR-0030) — dieselbe Ausnahme wie beim Bild-Ingest, mit dem
    # dortselben Grund: ein Node hat kein `X-Node-Token`-Problem geloest, nur weil das
    # Bild nicht abgelegt wird. Ohne diesen Eintrag bekaeme jeder Live-Frame 401, bevor
    # `require_node` die eigentliche Pruefung je macht — genau die Fehlerklasse aus
    # WP-219/WP-252.
    ("POST", re.compile(r"^/api/v1/ingest/cameras/[^/]+/stream-frame$")),
    # Weckruf der Live-Ansicht (WP-450, ADR-0034): der Node haelt eine kurze Anfrage
    # offen und erfaehrt so binnen einer Sekunde, dass jemand zusieht. Dieselbe Pruefung
    # wie bei `config`, dieselbe Ausnahme aus demselben Grund.
    ("GET", re.compile(r"^/api/v1/ingest/cameras/[^/]+/stream-wait$")),
)
"""Dieselbe Ausnahme, aber mit einer Kennung **im** Pfad (WP-216).

Ein Camera Edge Node lädt unter `…/ingest/cameras/{camera_id}/images` hoch; als exakte
Zeichenkette ist das nicht aufzuschreiben, und `OPEN_ENDPOINTS` kann nur exakte.

**Als Muster mit einem Segment, nicht als Präfix** — der Fehler aus ADR-0022 P0-2 ist
genau dieser, und er ist hier zweimal möglich:

* `[^/]+` und nicht `.+`: sonst öffnete `…/cameras/x/images/../../nodes/y/token` denselben
  Verwaltungspfad, den der Review damals geschlossen hat. Ein Segment ist ein Segment.
* Verankert an beiden Enden (`^…$`): ein Muster ohne `$` öffnet jeden Pfad, der so
  **anfängt**, und das ist ein Präfix mit mehr Schritten.

Wie bei `OPEN_ENDPOINTS` gilt auch hier: durchgelassen wird nur, wer ein `X-Node-Token`
mitschickt, und geprüft wird es weiterhin im Endpunkt (`api/node_auth.require_node`).
"""

PASSWORD_CHANGE_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/auth/password",
        "/api/v1/auth/me",
        "/api/v1/auth/status",
        "/api/v1/auth/logout",
    }
)
"""Was ein Benutzer mit `must_change_password` noch erreicht (WP-124).

Genau das, was den Zwang aufloest, und das Abmelden. **Nicht `/health`** — das steht schon
in `OPEN_PATHS` und braucht ohnehin keine Sitzung.

Der Zwang muss an dieser Stelle sitzen und nicht in der Oberflaeche: der Zugang aus
`scripts/install.sh` hat sein Passwort im Klartext in einer Datei stehen. Ein Wechsel, den
nur ein Bildschirm verlangt, ist mit einem `curl` erledigt — und dann bleibt der
Einmalschluessel ein Dauerpasswort, waehrend alles danach aussieht, als sei es gewechselt.
"""
"""Einzelne **Methode-Pfad-Paare** ohne Sitzungspflicht.

Nur der Ingest-Pfad eines Nodes: er hat seine **eigene** Prüfung (`api/node_auth.py`,
ADR-0008). Ein Sensorknoten hat kein Cookie und keine Sitzung — er legt ein Token vor.
Zwei Authentifizierungsarten für zwei verschiedene Arten von Aufrufern, und beide gelten.

**Methode und Pfad zusammen, nicht ein Präfix.** Hier stand bis zum Code-Review
`OPEN_PREFIXES = ("/api/v1/nodes/",)` — und das war an beiden Enden falsch:

* Es öffnete den **Verwaltungspfad** der Nodes. `POST /api/v1/nodes/{id}/token` erzeugt ein
  gültiges Node-Token und hatte keine weitere Prüfung; wer das Netz erreichte, konnte sich
  eines ausstellen und danach Messwerte einspeisen.
* Es öffnete **nicht** den Pfad, um den es ging. Ein Node speist über
  `POST /api/v1/measurements` ein, nicht unter `/nodes/`. Mit eingeschalteter
  Anmeldepflicht bekam jeder Node 401 — genau der Fall, den der Test
  `test_the_node_path_keeps_its_own_check` beschreibt und wegen des erfundenen Pfades
  nicht geprüft hat.

`GET /api/v1/measurements/...` bleibt darum bewusst geschlossen: das sind die Messdaten
der Anlage, und die gehören hinter die Anmeldung.
"""

WRITE_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})

PATTERN_RULES: tuple[tuple[re.Pattern[str], Role], ...] = (
    # **Der Bedienpfad eines Geräts trägt die Geräte-ID in der Mitte.** Als Präfix ist er
    # darum nicht ausdrückbar: `/api/v1/devices/abluft/actuate` fängt nicht mit
    # `/api/v1/devices/actuate` an. Genau diese Zeile stand bis zum Code-Review in
    # `RULES` und hat nie gegriffen — jedes Schalten fiel auf `/api/v1/devices` zurück
    # und verlangte `admin`. Wer am Zelt steht und die Abluft hochdreht, bekam 403,
    # obwohl §57 dafür `operator` vorsieht. Der Test dazu prüfte den erfundenen Pfad
    # ohne Geräte-ID und war deshalb grün.
    (re.compile(r"^/api/v1/devices/[^/]+/actuate/?$"), Role.OPERATOR),
    # Einen Vorschlag anlegen darf ein Operator (auch ein Agent mit dessen Rolle); über ihn
    # entscheidet erst ein Admin (ADR-0038).
    (re.compile(r"^/api/v1/agent-proposals/[^/]+/(approve|reject)/?$"), Role.ADMIN),
)
"""Regeln, die eine Kennung **im** Pfad haben. Werden vor `RULES` geprüft."""

RULES: tuple[tuple[str, Role], ...] = (
    # **Reihenfolge zählt: der erste passende Präfix gewinnt.**
    ("/api/v1/auth/users", Role.OWNER),
    # Eigene API-Tokens anlegen darf jeder, auch ein `viewer` (ADR-0037): der Token erbt nur
    # die Rolle seines Besitzers und kann sie nie überschreiten.
    ("/api/v1/auth/tokens", Role.VIEWER),
    ("/api/v1/safety", Role.ADMIN),
    ("/api/v1/nodes", Role.ADMIN),
    ("/api/v1/sensors", Role.ADMIN),
    ("/api/v1/devices", Role.ADMIN),
    ("/api/v1/cameras", Role.ADMIN),
    # Einen Camera Edge Node einzurichten heisst, ein Node-Token auszustellen — dieselbe
    # Stufe wie die Kameras selbst. **Eigene Zeile, weil der Praefix oben nicht passt:**
    # "/api/v1/edge-cameras" faengt nicht mit "/api/v1/cameras" an, und ohne diese Zeile
    # fiele der Pfad auf die Grobregel `operator` zurueck (WP-218).
    ("/api/v1/edge-cameras", Role.ADMIN),
    ("/api/v1/automations", Role.ADMIN),
    ("/api/v1/profiles", Role.ADMIN),
    # Phasen-Templates sind Einrichtung, wie die Profile: sie setzen die Zielbereiche,
    # nach denen später geregelt wird, und dürfen Sicherheitsgrenzen verschärfen. Das
    # Anwenden liegt bewusst in derselben Zeile — es tauscht die Zielwerte eines Grows
    # aus und ist damit keine tägliche Arbeit.
    ("/api/v1/phase-templates", Role.ADMIN),
    # Den AI-Modus ein- und auszuschalten heisst zu entscheiden, ob die Anlage selbst
    # schaltet. Das ist Einrichtung, nicht Alltag — dieselbe Erwägung wie bei den
    # Sicherheitsgrenzen: wer am Zelt steht und die Abluft hochdreht, muss nicht die
    # Betriebsart umstellen können.
    ("/api/v1/ai-mode", Role.ADMIN),
)
"""Wo die Grobregel zu grob ist — **Schreibzugriffe je Pfad** (§57, WP-031b).

Die Grobregel lautet „schreiben ab `operator`". An zwei Stellen ist das falsch:

* **Sicherheitsgrenzen** (`/safety`). Wer Geräte schalten darf, darf nicht die Grenzen
  verschieben, innerhalb derer geschaltet wird (§34) — sonst ist die Sicherheitsgrenze eine
  Bitte. Das ist die wichtigste Zeile dieser Tabelle.
* **Einrichtung** (Sensoren, Geräte, Kameras, Regeln, Profile, Nodes). Wer am Zelt steht und
  die Abluft hochdreht, muss nicht die Verkabelung ändern können.

**Nicht in dieser Tabelle, mit Absicht:** Grows, Ereignisse, Bilder, Kosten, Notizen,
Empfehlungen. Das ist die tägliche Arbeit — sie gehört `operator`.

Der Autonomie-Level steckt an `PATCH /grows/{id}` und damit in einem Pfad, der sonst Alltag
ist; er wird darum **im Endpunkt** geprüft und nicht hier. Ein Pfad sagt nicht immer, was
eine Anfrage tut.
"""


AGENT_HEADER = "X-Motherplant-Agent"
"""Marke, die der MCP-Server an seine **internen** Aufrufe hängt (ADR-0037).

**Sie kann nur einschränken.** Ein externer Aufrufer, der sie mitschickt, bekommt die
Agenten-Sperren — mehr nicht; sie öffnet nichts. Darum darf sie ungeprüft gelten."""

BEARER_PREFIX = "bearer "

MCP_PATH = "/mcp"
"""Der MCP-Endpunkt (ADR-0037). Verlangt **immer** einen gültigen API-Token, auch wenn die
Anlage sonst ohne Anmeldung läuft: ein Agent soll nie anonym und unbegrenzt zugreifen."""

AGENT_BLOCKED: tuple[tuple[re.Pattern[str], frozenset[str] | None, str], ...] = (
    (
        re.compile(r"^/api/v1/auth(?!/(me|status)/?$)(/|$)"),
        None,
        "Anmeldung, Benutzer, Passwörter und Tokens verwaltet nur ein Mensch in der Oberfläche.",
    ),
    (
        re.compile(r"^/api/v1/safety(?!/[^/]+/fail-safe/?$)(/|$)"),
        WRITE_METHODS,
        "Sicherheitsgrenzen ändert nur ein Mensch in der Oberfläche (ADR-0037).",
    ),
    (
        re.compile(r"^/api/v1/ai-mode(/|$)"),
        WRITE_METHODS,
        "Der AI-Modus verschiebt den Autonomie-Level; den ändert nur ein Mensch (ADR-0037).",
    ),
    (
        re.compile(r"^/api/v1/settings/betriebsart(/|$)"),
        WRITE_METHODS,
        "Die Betriebsart setzt Autonomie-Level; die ändert nur ein Mensch (ADR-0037).",
    ),
    (
        re.compile(r"^/api/v1/settings/backup/(restore|upload)(/|$)"),
        WRITE_METHODS,
        "Eine Wiederherstellung überschreibt die ganze Anlage; die löst nur ein Mensch aus.",
    ),
    (
        re.compile(r"^/api/v1/agent-proposals/[^/]+/(approve|reject)/?$"),
        None,
        "Über einen Vorschlag entscheidet nur ein Mensch — sonst gäbe ein Agent sich selbst frei.",
    ),
    (
        re.compile(r"^/api/v1/(firmware|provisioning)(/|$)"),
        WRITE_METHODS,
        "Firmware und Erstflash fasst nur ein Mensch an, der am Gerät steht.",
    ),
)
"""Pfade, die ein Agent **nie** erreicht — unabhängig von Rolle und Token-Scope (ADR-0037,
Entscheidung 3 und 4). Je Zeile: Muster, betroffene Methoden (`None` = alle), Begründung.

Wie überall hier: Muster mit `^` und `(/|$)`, nicht als Präfix (ADR-0022 P0-2). Der
Autonomie-Level im Body von `PATCH /grows/{id}` steht **nicht** hier, sondern im Handler
(`api/deps.refuse_agent`): derselbe Pfad ändert auch den Namen."""


def agent_refusal(method: str, path: str) -> str | None:
    """Begründung, wenn ein Agent diesen Aufruf **nie** machen darf, sonst `None`."""
    normal = path if path == "/" else path.rstrip("/")
    for pattern, methods, reason in AGENT_BLOCKED:
        if pattern.match(normal) and (methods is None or method.upper() in methods):
            return reason
    return None


class AuthGuardMiddleware(BaseHTTPMiddleware):
    """Prüft Sitzung und Rolle.

    Hält den Benutzer in `request.state.user` — auch dann, wenn keine Anmeldung verlangt ist.
    So kann ein Endpunkt „wer war das" beantworten, ohne die Pflicht vorauszusetzen: das Audit
    Log (§56) will den Namen, und wenn er da ist, soll er drinstehen.
    """

    def __init__(
        self,
        app: object,
        database: Database,
        clock: Clock,
        required: bool,
        idle_after: timedelta | None = None,
        mcp_enabled: bool = True,
    ) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._database = database
        self._clock = clock
        self._required = required
        self._idle_after = idle_after
        self._mcp_enabled = mcp_enabled

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.user = None
        request.state.api_token = None
        request.state.agent = AGENT_HEADER.lower() in request.headers
        path = request.url.path

        bearer = request.headers.get("authorization", "")
        if bearer.lower().startswith(BEARER_PREFIX):
            # **Ein API-Token gilt vor dem Cookie** (ADR-0037) und wird immer geprüft.
            resolved = await self._api_token(bearer[len(BEARER_PREFIX) :].strip())
            if resolved is not None:
                request.state.user, request.state.api_token = resolved
                request.state.agent = True
        elif token := request.cookies.get(COOKIE_NAME):
            # **Ein mitgeschicktes Token wird immer geprüft**, auch ohne Pflicht (ADR-0008).
            request.state.user = await authenticate(
                self._database, self._clock, token, self._idle_after
            )

        if self._mcp_enabled and (path == MCP_PATH or path.startswith(MCP_PATH + "/")):
            if request.state.api_token is None:
                return _refused(
                    401,
                    "Für MCP braucht es einen API-Token.",
                    "Einen Token legen Sie in der Oberfläche an (Profil → Agenten-Zugang) und "
                    "senden ihn als 'Authorization: Bearer afl_…' — oder melden sich per OAuth an.",
                    headers={
                        "WWW-Authenticate": (
                            f'Bearer resource_metadata="{self._metadata_url(request)}"'
                        )
                    },
                )
            return await call_next(request)

        if request.state.agent:
            refusal = self._agent_refusal(request.method, path, request.state.api_token)
            if refusal is not None:
                return _refused(403, "Das ist für Agenten gesperrt.", refusal)

        # **Ein gültiger API-Token wird auch ohne Anmeldepflicht nach seiner Rolle behandelt**
        # (ADR-0037): wer einen Agenten zulässt, bekommt keine Rechte, die sein Besitzer nicht hat.
        if self._open(request.method, path, request.headers) or (
            not self._required and request.state.api_token is None
        ):
            return await call_next(request)

        user = request.state.user
        if user is None and await self._first_user(request.method, path):
            # **Der einzige Weg in eine frisch aufgesetzte Anlage.** Solange es keinen Benutzer
            # gibt, kann ihn auch niemand anlegen — und ein Standardpasswort im Repository
            # verbietet §58. Sobald einer existiert, gilt wieder: nur ein Owner.
            return await call_next(request)

        if user is None:
            return _refused(
                401,
                "Nicht angemeldet.",
                "Diese Anlage verlangt eine Anmeldung (MOTHERPLANT_REQUIRE_AUTH).",
            )

        if user.must_change_password and path not in PASSWORD_CHANGE_PATHS:
            return _refused(
                403,
                "Bitte vergeben Sie zuerst ein eigenes Passwort.",
                "Dieser Zugang wurde beim Einrichten angelegt; sein Passwort steht im "
                "Klartext in der Installationsdatei und gilt nur bis zum ersten Wechsel.",
            )

        needed = self._needed_role(request.method, path)
        if not may(user.role, needed):
            log.warning(
                "Zugriff abgelehnt",
                extra={
                    "benutzer": user.name,
                    "rolle": user.role.value,
                    "benoetigt": needed.value,
                    "pfad": path,
                },
            )
            return _refused(
                403,
                f"Dafür braucht es die Rolle '{needed.value}'.",
                f"Ihre Rolle ist '{user.role.value}'.",
            )

        return await call_next(request)

    @staticmethod
    def _metadata_url(request: Request) -> str:
        from api.oauth import metadata_url  # erst hier: oauth.py hängt selbst an `api.deps`

        return metadata_url(request)

    async def _api_token(self, plain: str) -> tuple[User, ApiToken] | None:
        async with self._database.session_factory() as session:
            resolved = await resolve_api_token(session, token=plain, now=self._clock.now())
            await session.commit()
        return resolved

    @staticmethod
    def _agent_refusal(method: str, path: str, token: ApiToken | None) -> str | None:
        """Warum ein Agent diesen Aufruf nicht machen darf — Scope zuerst, dann die Sperrliste."""
        if token is not None and token.scope is TokenScope.READ and method.upper() in WRITE_METHODS:
            return "Dieser Token darf nur lesen. Für Änderungen braucht es einen Token mit 'write'."
        return agent_refusal(method, path)

    async def _first_user(self, method: str, path: str) -> bool:
        """Ob dies der Aufruf ist, der den **ersten** Benutzer anlegt.

        Die Bedingung selbst steht in `auth.service.first_user_pending` — sie gilt an zwei
        Stellen (hier und im Endpunkt), und zwei Fassungen derselben Bedingung wären eine zu
        viel.
        """
        if method != "POST" or path.rstrip("/") != "/api/v1/auth/users":
            return False
        async with self._database.session_factory() as session:
            return await first_user_pending(session)

    @staticmethod
    def _open(method: str, path: str, headers: Mapping[str, str] | None = None) -> bool:
        """Ob dieser Aufruf ohne Sitzung durchgeht.

        **Mit Methode**, nicht nur mit Pfad: `POST /measurements` ist der Ingest-Pfad eines
        Nodes und hat seine eigene Prüfung, `GET /measurements/series` liefert die Messdaten
        der Anlage. Derselbe Präfix, zwei verschiedene Fragen.

        **Und der Ingest-Pfad nur, wenn auch ein Token mitkommt** (Review P0-2). Sonst wäre
        er offen, sobald `MOTHERPLANT_REQUIRE_NODE_TOKEN` aus ist — aus einer Ausnahme für
        Sensorknoten würde eine Ausnahme für jeden. Geprüft wird das Token weiterhin im
        Endpunkt (`api/node_auth.require_node`): hier durchzulassen heisst nicht, es zu
        glauben, sondern nur, dass eine Sitzung an dieser Stelle nicht die einzige mögliche
        Antwort ist.
        """
        if path in OPEN_PATHS:
            return True
        if any(
            verb == method.upper() and muster.match(path.rstrip("/") or "/")
            for verb, muster in OPEN_PATH_PATTERNS
        ):
            return True
        aufruf = (method.upper(), path.rstrip("/") or "/")
        offen = aufruf in OPEN_ENDPOINTS or any(
            verb == aufruf[0] and muster.match(aufruf[1]) for verb, muster in OPEN_ENDPOINT_PATTERNS
        )
        if not offen:
            return False
        return bool(headers is not None and headers.get("X-Node-Token"))

    @staticmethod
    def _needed_role(method: str, path: str) -> Role:
        """Welche Rolle dieser Aufruf braucht.

        **Lesen darf jeder angemeldete Benutzer** — auch die Sicherheitsgrenzen: sie zu sehen
        ist kein Risiko, und wer sie nicht sieht, kann nicht beurteilen, warum eine Aktion
        blockiert wurde.

        Beim Schreiben entscheiden zuerst die `PATTERN_RULES` (Pfade mit einer Kennung in der
        Mitte), dann die erste passende Zeile in `RULES`, sonst gilt die Grobregel `operator`
        — **aber nur innerhalb von `/api/v1`.**

        **Ein unbekannter Pfad ausserhalb davon bekommt `owner`** (Review P0-1). Der
        eigentliche Fehler damals war nicht der zweite Mount-Punkt, sondern die Richtung, in
        die die Tabelle irrte: `PUT /safety/{id}` traf ohne Präfix keine einzige Regel und
        fiel auf `operator` — fünf Zeichen weniger in der URL, eine Rollenstufe weniger
        verlangt, und das an der Grenze, die §34 die wichtigste nennt. Eine
        Berechtigungstabelle muss zur strengen Seite irren. Wer einen Router ausserhalb von
        `/api/v1` anhängt und 403 bekommt, sucht hier und nicht am Endpunkt.
        """
        if path.startswith("/api/v1/auth/users"):
            # Benutzerverwaltung auch beim **Lesen** nur für den Owner: die Liste der Konten
            # ist die Liste der Angriffsziele.
            return Role.OWNER
        if not path.startswith("/api/v1/"):
            # **Auch beim Lesen.** Was die Tabelle nicht kennt, ist nicht harmlos, sondern
            # unbekannt — und `_open` hat die wirklich offenen Pfade (`/health`, `/docs`)
            # vorher schon durchgelassen.
            return Role.OWNER
        if method not in WRITE_METHODS:
            return Role.VIEWER
        for pattern, role in PATTERN_RULES:
            if pattern.match(path):
                return role
        for prefix, role in RULES:
            if path.startswith(prefix):
                return role
        return Role.OPERATOR


async def authenticate(
    database: Database, clock: Clock, token: str, idle_after: timedelta | None = None
) -> User | None:
    """Der Benutzer zu einem Sitzungstoken, oder `None`.

    **Eine Funktion für zwei Aufrufer.** Die Middleware benutzt sie für HTTP, der
    WebSocket-Endpunkt für den Handshake — den die Middleware nicht sieht (Review P0-3).
    Zwei Fassungen davon wären zwei Antworten auf dieselbe Frage, und die zweite wäre die,
    die man beim Ändern vergisst.
    """
    async with database.session_factory() as session:
        user = await resolve(session, token=token, now=clock.now(), idle_after=idle_after)
        await session.commit()
    return user


def _refused(
    status_code: int, message: str, detail: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    """Eine Ablehnung, die sagt, was zu tun ist.

    Nicht nur „401": wer eine Anlage im eigenen Netz bedient, hat keinen Support, und ein
    Statuscode ohne Satz ist eine Sackgasse.
    """
    return JSONResponse(
        status_code=status_code,
        content={
            "code": "unauthorized" if status_code == 401 else "forbidden",
            "message": message,
            "details": {"hinweis": detail},
        },
        headers=headers,
    )
