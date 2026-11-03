"""Anmelden, Abmelden, Benutzer verwalten (Spec §57, §58, ADR-0013, WP-031a).

Die Regeln, die nicht in der Schnittstelle stehen dürfen, stehen hier — es gibt mehr als
einen Aufrufer (Endpunkte, Seed, später ein Kommandozeilenwerkzeug), und eine Bedingung, die
an jedem davon einzeln hängt, ist irgendwann an einem vergessen.

**Drei Regeln, die diesem Modul seine Form geben:**

1. **Ein falsches Passwort ist ein Fehler und nie ein „dann eben ohne"** — dieselbe Regel wie
   bei den Node-Tokens (ADR-0008). Auch wenn Anmeldung nicht verlangt ist.
2. **Die Antwort verrät nicht, ob es den Benutzer gibt.** „Name oder Passwort falsch" ist
   keine Höflichkeitsfloskel: „diesen Namen gibt es nicht" ist die halbe Anmeldung.
3. **Es gibt immer mindestens einen `owner`.** Wer sich selbst herabstuft oder abschaltet,
   sperrt die Anlage aus, und niemand kann es zurückdrehen.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.models import ApiToken, Role, Session, TokenScope, User, may
from core.clock import Clock
from core.errors import ConflictError, ValidationError
from core.logging import get_logger
from core.secrets import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    hash_password_async,
    is_salted,
    lookup_hash,
    needs_rehash,
    new_token,
    verify_password_async,
    verify_token,
)

log = get_logger(__name__)

SESSION_LIFETIME = timedelta(days=30)
"""Wie lange eine Sitzung gilt.

Dreissig Tage. Die Anlage steht im eigenen Netz (§1) und wird oft vom Handy neben dem Zelt
bedient; eine Sitzung, die nach acht Stunden abläuft, führt dort zu einem gespeicherten
Passwort im Browser — und das ist schlechter als eine lange Sitzung, die sich **sofort**
zurückziehen lässt (ADR-0013).
"""

COOKIE_NAME = "motherplant_session"


@dataclass(frozen=True, slots=True)
class LoggedIn:
    """Ergebnis einer Anmeldung: der Benutzer und das Token im Klartext.

    Das Klartext-Token gibt es **nur hier** — gespeichert wird der Hash. Wer es verliert, kann
    es nicht nachlesen, sondern bekommt ein neues.
    """

    user: User
    token: str
    expires_at: datetime


async def count_users(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(User)) or 0)


async def first_user_pending(session: AsyncSession) -> bool:
    """Ob noch **kein** Benutzer existiert — die einzige Lage, in der jemand ohne Anmeldung
    ein Konto anlegen darf.

    **Steht hier und nicht an zwei Stellen.** Die Bedingung gilt an zweien: die Middleware
    muss den Aufruf durchlassen, und der Endpunkt muss ihn zum `owner` machen. Beim ersten
    Anlauf hatte nur der Endpunkt sie — die Middleware antwortete mit 401, und die Anlage war
    nach dem Einschalten der Anmeldepflicht nicht mehr erreichbar. Im Browser sofort zu sehen,
    in keinem Test: die Testreihe rief den Endpunkt ohne Pflicht auf.
    """
    return await count_users(session) == 0


async def create_user(
    session: AsyncSession,
    *,
    name: str,
    password: str,
    role: Role,
    now: datetime,
    must_change_password: bool = False,
) -> User:
    """Legt einen Benutzer an.

    Der Name wird klein geschrieben gespeichert: `Thomas` und `thomas` sind eine Person, und
    zwei Konten mit demselben Namen sind eine Falle, die man erst im Log sieht.
    """
    login = name.strip().lower()
    if not login:
        raise ValidationError("Ein Anmeldename ist nötig.")
    _check_password(password)

    existing = await session.scalar(select(User).where(User.name == login))
    if existing is not None:
        raise ConflictError(f"Der Anmeldename '{login}' ist schon belegt.")

    user = User(
        name=login,
        password_hash=await hash_password_async(password),
        role=role,
        enabled=True,
        must_change_password=must_change_password,
    )
    session.add(user)
    await session.flush()
    log.info("Benutzer angelegt", extra={"benutzer": login, "rolle": role.value})
    return user


def _check_password(password: str) -> None:
    """Prüft die Länge — und nur die.

    Zeichenklassen-Regeln („mindestens ein Sonderzeichen") erzeugen `Passwort1!`. Eine Regel,
    die zu vorhersagbaren Passwörtern führt, macht die Sache schlechter und fühlt sich
    sicherer an. Die Begründung steht bei `MIN_PASSWORD_LENGTH`.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f"Das Passwort braucht mindestens {MIN_PASSWORD_LENGTH} Zeichen. Länge ist die "
            f"Größe, die zählt — Sonderzeichen sind nicht verlangt."
        )


@lru_cache(maxsize=1)
def _absent_user_hash() -> str:
    """Ein Hash, gegen den geprüft wird, wenn es den Benutzer **nicht** gibt.

    Über ein Zufallstoken gebildet, nicht über ein festes Passwort: er soll zu nichts
    passen, was jemand eingeben kann. Einmal gerechnet und gemerkt — der Zweck ist die
    gleiche **Laufzeit**, nicht ein zweiter Kontostand.
    """
    return hash_password(new_token())


async def login(session: AsyncSession, *, name: str, password: str, now: datetime) -> LoggedIn:
    """Prüft Name und Passwort und legt eine Sitzung an.

    **Dieselbe Fehlermeldung für beide Fälle.** „Diesen Namen gibt es nicht" ist die halbe
    Anmeldung: wer Namen durchprobieren kann, weiss danach, welche Konten es gibt.

    **Ein abgeschaltetes Konto bekommt eine eigene Meldung.** Hier ist die Auskunft kein
    Schaden: wer das richtige Passwort hat, ist der Benutzer, und ihm zu sagen „Ihr Zugang ist
    gesperrt" statt „Passwort falsch" erspart eine halbe Stunde Suche.

    **Erfolgreiche Anmeldung ist der einzige Moment, in dem das Passwort im Klartext
    vorliegt** — also der einzige, in dem es mit neuen Parametern neu gehasht werden kann
    (`needs_rehash`, ADR-0013).
    """
    login_name = name.strip().lower()
    user = await session.scalar(select(User).where(User.name == login_name))
    # **Auch für einen Namen, den es nicht gibt, wird ein Hash gerechnet.** Dieselbe
    # Meldung zurückzugeben genügt nicht: PBKDF2 mit 600 000 Runden kostet gemessen 57 ms
    # im Container und 0,3–0,5 s auf einem Raspberry Pi (ADR-0013). Wer diesen Aufruf
    # sofort beantwortet bekommt, weiss, dass es den Namen nicht gibt — die Laufzeit ist
    # dann die Auskunft, die der Text verweigert. Beim Code-Review aufgefallen.
    #
    # **Und zwar im Thread-Pool** (Review P1-7): 600 000 Runden blockieren sonst den
    # Event-Loop, und eine Anmeldung haelt die ganze Anlage an. Beide Befunde treffen
    # dieselbe Zeile — der eine sagt, dass immer gerechnet wird, der andere, wo.
    passt = await verify_password_async(
        password, user.password_hash if user else _absent_user_hash()
    )
    if user is None or not passt:
        log.warning("Anmeldung fehlgeschlagen", extra={"benutzer": login_name})
        raise ValidationError("Name oder Passwort falsch.")
    if not user.enabled:
        raise ValidationError(
            "Dieser Zugang ist abgeschaltet. Ein Owner kann ihn wieder freigeben."
        )

    if needs_rehash(user.password_hash):
        user.password_hash = await hash_password_async(password)
        log.info("Passwort neu gehasht", extra={"benutzer": login_name})

    token = new_token()
    expires_at = now + SESSION_LIFETIME
    session.add(
        Session(
            user_id=user.id,
            token_hash=lookup_hash(token),
            expires_at=expires_at,
            last_seen_at=now,
        )
    )
    user.last_login_at = now
    await session.flush()
    log.info("Angemeldet", extra={"benutzer": login_name, "rolle": user.role.value})
    return LoggedIn(user=user, token=token, expires_at=expires_at)


LAST_SEEN_RESOLUTION_S = 60.0
"""Ab welchem Abstand `last_seen_at` neu geschrieben wird.

`last_seen_at` beantwortet „von diesem Gerät wurde vor zwei Wochen zuletzt zugegriffen".
Für diese Frage ist eine Minute Auflösung mehr als genug — sekundengenau zu schreiben
machte aus **jeder Leseanfrage** eine Schreibtransaktion. Beim Dashboard, das im
Sekundentakt fragt, war das ein `UPDATE` je Sekunde je offenem Browser-Tab, für einen
reinen Lesezugriff (Review P1-6).
"""


async def resolve(
    session: AsyncSession,
    *,
    token: str,
    now: datetime,
    idle_after: timedelta | None = None,
) -> User | None:
    """Findet den Benutzer zu einem Sitzungstoken, oder `None`.

    **Ein Punkt-Zugriff über `ix_app_session_token`.** Das war er lange nicht: der Hash war
    gesalzen, und ein gesalzener Hash ist nicht nachschlagbar — die Suche lief über **alle**
    nicht abgelaufenen Sitzungen und rechnete jede einzeln nach, bei jeder Anfrage mit
    Cookie. Der Index bestand dabei schon, konnte aber nie benutzt werden; sein Docstring
    behauptete das Gegenteil. Warum das Salz hier weg darf und bei Passwörtern nicht, steht
    bei `core.secrets.LOOKUP_ALGORITHM`.

    **Der Übergang steht mit drin.** Sitzungen aus der Zeit vor der Umstellung tragen die
    alte Form; sie werden weiterhin gefunden — über einen Scan, aber nur über die
    verbliebenen alten Zeilen — und dabei auf die neue Form umgeschrieben. Nach der
    Sitzungsdauer (30 Tage) gibt es keine mehr, und der Zweig läuft leer.

    Abgelaufene Sitzungen werden hier **nicht** gelöscht: das gehört in ein Aufräumen
    (`prune_sessions`, gerufen aus der Aufräumschleife in `api/main.py`), und eine
    Leseoperation, die schreibt, ist eine Überraschung im Anfragepfad.
    """
    if not token:
        return None

    row = await session.scalar(
        select(Session).where(Session.token_hash == lookup_hash(token), Session.expires_at > now)
    )
    if row is None:
        row = await _resolve_legacy(session, token=token, now=now)
    if row is None:
        return None

    # **Leerlauf-Ablauf, gleitend** (WP-202). `expires_at` ist die absolute Obergrenze aus
    # ADR-0013 und wird oben geprueft; dies ist die zweite, weichere Grenze daneben — das
    # zuerst Ablaufende gewinnt.
    #
    # **Die Sitzung wird nicht geloescht, nur abgewiesen.** Eine Leseoperation, die
    # schreibt, ist eine Ueberraschung im Anfragepfad; das Aufraeumen macht
    # `prune_sessions`. Der Benutzer merkt keinen Unterschied — er ist abgemeldet.
    if idle_after is not None and now - row.last_seen_at >= idle_after:
        return None

    user = await session.get(User, row.user_id)
    if user is None or not user.enabled:
        return None
    if (now - row.last_seen_at).total_seconds() >= LAST_SEEN_RESOLUTION_S:
        row.last_seen_at = now
    return user


async def _resolve_legacy(session: AsyncSession, *, token: str, now: datetime) -> Session | None:
    """Sucht eine Sitzung in der **alten**, gesalzenen Speicherform und schreibt sie um.

    Eingegrenzt auf Zeilen, die diese Form tragen: sobald keine mehr da sind, ist das eine
    Abfrage, die nichts zurückgibt, und der teure Weg von früher ist endgültig zu.
    """
    rows = (
        await session.scalars(
            select(Session).where(Session.expires_at > now, Session.token_hash.like("sha256$%"))
        )
    ).all()
    for row in rows:
        if is_salted(row.token_hash) and verify_token(token, row.token_hash):
            row.token_hash = lookup_hash(token)
            return row
    return None


async def logout(session: AsyncSession, *, token: str) -> bool:
    """Zieht **diese** Sitzung zurück. `True`, wenn eine gefunden wurde.

    Sofort wirksam — der Grund, warum Sitzungen in der Datenbank stehen und kein JWT sind
    (ADR-0013).
    """
    row = await session.scalar(select(Session).where(Session.token_hash == lookup_hash(token)))
    if row is None:
        # Alte Speicherform: nur die Zeilen, die sie noch tragen (siehe `resolve`). Hier
        # ohne Ablauffilter — eine abgelaufene Sitzung abzumelden ist kein Fehler, und der
        # Aufrufer will sein Cookie loswerden.
        rows = (
            await session.scalars(select(Session).where(Session.token_hash.like("sha256$%")))
        ).all()
        row = next((item for item in rows if verify_token(token, item.token_hash)), None)
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True


async def logout_everywhere(session: AsyncSession, *, user_id: str) -> int:
    """Zieht alle Sitzungen eines Benutzers zurück. Liefert die Zahl.

    Gebraucht nach einem Passwortwechsel und wenn jemand ein Gerät verloren hat. Dass es das
    gibt, ist der halbe Grund für serverseitige Sitzungen.
    """
    rows = (await session.scalars(select(Session).where(Session.user_id == user_id))).all()
    for row in rows:
        await session.delete(row)
    await session.flush()
    return len(rows)


async def change_password(session: AsyncSession, *, user: User, current: str, new: str) -> int:
    """Wechselt das Passwort und zieht **alle** Sitzungen zurück.

    Das aktuelle Passwort wird verlangt, auch wenn der Benutzer angemeldet ist: ein offener
    Browser an einem geteilten Rechner ist der häufigste Weg zu einem gekaperten Konto.

    Alle Sitzungen zurückzuziehen ist der Sinn der Sache — wer sein Passwort wechselt, tut es
    oft, weil er jemand anderen aussperren will. Auch die eigene Sitzung endet dabei; das ist
    unbequem und richtig.
    """
    if not await verify_password_async(current, user.password_hash):
        raise ValidationError("Das aktuelle Passwort stimmt nicht.")
    if new == current:
        # Sonst waere der Zwang aus `must_change_password` mit einem Klick erledigt, ohne
        # dass sich etwas geaendert haette — und der Einmalschluessel aus der `.env` bliebe
        # gueltig, waehrend die Anlage meldet, alles sei in Ordnung.
        raise ValidationError("Das neue Passwort ist dasselbe wie das alte.")
    _check_password(new)
    user.password_hash = await hash_password_async(new)
    user.must_change_password = False
    await session.flush()
    return await logout_everywhere(session, user_id=user.id)


async def set_role(session: AsyncSession, *, user: User, role: Role, actor: User) -> User:
    """Ändert die Rolle — mit der Sperre gegen das Aussperren.

    **Der letzte `owner` bleibt einer.** Ohne diese Prüfung könnte sich der einzige Owner
    selbst herabstufen, und danach kann niemand mehr Benutzer verwalten: es gibt keinen
    „Passwort vergessen"-Weg an einer Anlage im Heimnetz, und ein Eingriff in die Datenbank
    ist keine Antwort für jemanden, der Tomaten zieht.
    """
    # **Berechtigung zuerst.** Umgekehrt beantwortete diese Funktion einem Aufrufer, der
    # gar nichts ändern darf, zuerst die Frage „gibt es einen zweiten Owner?" — eine
    # Auskunft über die Kontenlage an jemanden, der sie nicht bekommen soll. Und die
    # Meldung war die falsche: „das ist der letzte Owner" statt „das dürfen Sie nicht".
    if not may(actor.role, Role.OWNER):
        raise ValidationError("Rollen ändern darf nur ein Owner.")
    if user.role is Role.OWNER and role is not Role.OWNER:
        await _require_another_owner(session, user_id=user.id)
    user.role = role
    await session.flush()
    return user


async def set_enabled(session: AsyncSession, *, user: User, enabled: bool, actor: User) -> User:
    """Schaltet einen Zugang ab oder frei.

    Abgeschaltet **statt gelöscht**: ein Benutzer steht im Audit Log (§56), und ein Eintrag,
    dessen Urheber verschwunden ist, ist eine Lücke in der Geschichte des Grows (§41).
    """
    if not may(actor.role, Role.OWNER):
        raise ValidationError("Zugänge abschalten darf nur ein Owner.")
    if not enabled:
        if user.id == actor.id:
            raise ValidationError("Den eigenen Zugang abzuschalten würde Sie aussperren.")
        if user.role is Role.OWNER:
            await _require_another_owner(session, user_id=user.id)
    user.enabled = enabled
    if not enabled:
        await logout_everywhere(session, user_id=user.id)
    await session.flush()
    return user


async def _require_another_owner(session: AsyncSession, *, user_id: str) -> None:
    other = await session.scalar(
        select(func.count())
        .select_from(User)
        .where(User.role == Role.OWNER, User.enabled.is_(True), User.id != user_id)
    )
    if not other:
        raise ConflictError(
            "Das ist der letzte Owner. Legen Sie zuerst einen zweiten an — sonst kann danach "
            "niemand mehr Benutzer verwalten, und an einer Anlage im Heimnetz gibt es keinen "
            "Weg zurück."
        )


async def prune_sessions(session: AsyncSession, *, now: datetime) -> int:
    """Löscht abgelaufene Sitzungen. Liefert die Zahl.

    Eigene Funktion und nicht im Anfragepfad: eine Leseoperation, die schreibt, ist eine
    Überraschung — und beim Anmelden ist der falsche Moment, um aufzuräumen.
    """
    rows = (await session.scalars(select(Session).where(Session.expires_at <= now))).all()
    for row in rows:
        await session.delete(row)
    await session.flush()
    return len(rows)


# ── API-Tokens (ADR-0037) ────────────────────────────────────────────────────

API_TOKEN_PREFIX = "afl_"
"""Kennung vor dem Zufallsanteil. Damit erkennt der Anmeldepfad ein API-Token am Kopf
(`Authorization: Bearer afl_…`) und Secret-Scanner erkennen ein verlorenes Token im Quelltext."""

API_TOKEN_MAX_PER_USER = 20
API_TOKEN_MAX_LIFETIME = timedelta(days=365)


@dataclass(frozen=True, slots=True)
class CreatedToken:
    """Ein neu angelegter Token. Der Klartext steht **nur hier** und wird nie wieder gezeigt."""

    token: ApiToken
    plain: str


async def create_api_token(
    session: AsyncSession,
    *,
    user: User,
    name: str,
    scope: TokenScope,
    now: datetime,
    expires_in: timedelta | None,
) -> CreatedToken:
    """Legt einen Token für `user` an.

    Ein Ablauf ist **Pflicht** (höchstens ein Jahr): ein Zugang, der nie endet, wird vergessen.
    """
    name = name.strip()
    if not name:
        raise ValidationError("Ein Token braucht einen Namen.")
    if expires_in is None or expires_in <= timedelta(0) or expires_in > API_TOKEN_MAX_LIFETIME:
        raise ValidationError("Die Laufzeit eines Tokens liegt zwischen einem Tag und einem Jahr.")
    active = await session.scalar(
        select(func.count())
        .select_from(ApiToken)
        .where(
            ApiToken.user_id == user.id,
            ApiToken.revoked_at.is_(None),
            (ApiToken.expires_at.is_(None)) | (ApiToken.expires_at > now),
        )
    )
    if (active or 0) >= API_TOKEN_MAX_PER_USER:
        raise ConflictError(
            f"Es gibt schon {API_TOKEN_MAX_PER_USER} aktive Tokens. Bitte zuerst eines widerrufen."
        )
    plain = API_TOKEN_PREFIX + new_token()
    row = ApiToken(
        user_id=user.id,
        name=name,
        token_hash=lookup_hash(plain),
        token_prefix=plain[: len(API_TOKEN_PREFIX) + 4],
        scope=scope,
        expires_at=now + expires_in,
    )
    session.add(row)
    await session.flush()
    return CreatedToken(token=row, plain=plain)


async def resolve_api_token(
    session: AsyncSession, *, token: str, now: datetime
) -> tuple[User, ApiToken] | None:
    """Benutzer und Token zu einem Klartext-Token, oder `None`.

    Ein Punktzugriff über `ix_api_token_hash`. Abgelaufen, widerrufen oder ein abgeschalteter
    Besitzer heisst: nicht gefunden — und das sofort, weil die Rolle nicht am Token steht.
    """
    if not token.startswith(API_TOKEN_PREFIX):
        return None
    row = await session.scalar(select(ApiToken).where(ApiToken.token_hash == lookup_hash(token)))
    if row is None or row.revoked_at is not None:
        return None
    if row.expires_at is not None and row.expires_at <= now:
        return None
    user = await session.get(User, row.user_id)
    if user is None or not user.enabled:
        return None
    if (
        row.last_used_at is None
        or (now - row.last_used_at).total_seconds() >= LAST_SEEN_RESOLUTION_S
    ):
        row.last_used_at = now
    return user, row


async def list_api_tokens(session: AsyncSession, *, user: User) -> list[ApiToken]:
    rows = await session.scalars(
        select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc())
    )
    return list(rows)


async def revoke_api_token(
    session: AsyncSession, *, user: User, token_id: str, now: datetime
) -> bool:
    """Widerruft einen **eigenen** Token. Fremde Tokens gibt es hier nicht: `False`."""
    row = await session.get(ApiToken, token_id)
    if row is None or row.user_id != user.id:
        return False
    if row.revoked_at is None:
        row.revoked_at = now
    await session.flush()
    return True


# ── Fehlversuche (Review P1-7) ────────────────────────────────────────────────

THROTTLE_FREE_ATTEMPTS = 5
"""Wie viele Fehlversuche ohne Verzögerung durchgehen.

Fünf. Wer sein eigenes Passwort vertippt, merkt es vorher; wer durchprobiert, merkt ab
hier, dass es nicht geht. Eine Anlage im Heimnetz mit einer Handvoll Benutzern braucht
keine Sperre nach drei Versuchen — die sperrt vor allem den Besitzer aus, und ein
„Passwort vergessen"-Weg existiert hier bewusst nicht (ADR-0013).
"""

THROTTLE_STEP_S = 2.0
"""Zuwachs je weiterem Fehlversuch, in Sekunden."""

THROTTLE_MAX_S = 60.0
"""Obergrenze der Verzögerung.

Gedeckelt, weil eine unbegrenzt wachsende Sperre aus einem vertippten Passwort eine
Aussperrung macht. Eine Minute genügt: sie drückt das Durchprobieren von zwei bis drei
Versuchen je Sekunde auf einen je Minute, und das ist der Unterschied, auf den es ankommt.
"""

THROTTLE_FORGET_S = 900.0
"""Nach welcher Ruhezeit die Zählung eines Namens vergessen wird (15 Minuten)."""


class LoginThrottle:
    """Zählt Fehlversuche je Anmeldename und verzögert wachsend.

    **Warum eine Klasse und kein Modulzustand:** derselbe Grund wie bei `ImageStore` und
    `Clock` — ein Modul, das seinen Zustand selbst hält, teilt ihn zwischen allen Tests, und
    das fällt nicht auf, weil der Test trotzdem grün ist. Die Instanz hängt am `AppContext`.

    **Warum im Speicher und nicht in der Datenbank:** es ist ein Prozess (ADR-0001, ein
    modularer Monolith). Ein Neustart vergisst die Zählung — das ist der Preis, und er ist
    klein: ein Angreifer, der den Hub neu starten kann, braucht kein Passwort mehr.

    **Warum je Name und nicht je Adresse:** die Anlage steht hinter einem Router im eigenen
    Netz, und dahinter haben alle Geräte dieselbe Adresse. Eine Sperre je Adresse würde dort
    entweder alle treffen oder niemanden. Der Name ist die Größe, die der Angreifer nicht
    beliebig variieren kann, ohne das Ziel zu wechseln.

    **Was das nicht ist:** eine Sperre. Der Zugang bleibt offen, er wird nur langsam. Eine
    echte Sperre bräuchte einen Weg zurück, und den gibt es an dieser Anlage nicht.
    """

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._failures: dict[str, tuple[int, float]] = {}

    def delay_for(self, name: str) -> float:
        """Wie lange dieser Name jetzt warten muss, in Sekunden."""
        entry = self._failures.get(_login_name(name))
        if entry is None:
            return 0.0
        count, last = entry
        if self._clock.monotonic() - last > THROTTLE_FORGET_S:
            return 0.0
        # `count` sind die **bisherigen** Fehlversuche, gefragt wird nach dem nächsten.
        # Sind fünf frei, muss der sechste warten — also ab `count == 5`, nicht ab sechs.
        over = count - (THROTTLE_FREE_ATTEMPTS - 1)
        if over <= 0:
            return 0.0
        return min(over * THROTTLE_STEP_S, THROTTLE_MAX_S)

    def record_failure(self, name: str) -> None:
        key = _login_name(name)
        now = self._clock.monotonic()
        count, last = self._failures.get(key, (0, now))
        if now - last > THROTTLE_FORGET_S:
            count = 0
        self._failures[key] = (count + 1, now)

    def record_success(self, name: str) -> None:
        """Eine gelungene Anmeldung löscht die Zählung — sie war offenbar der Besitzer."""
        self._failures.pop(_login_name(name), None)

    async def wait(self, name: str) -> float:
        """Wartet die fällige Verzögerung ab und gibt sie zurück.

        **Warten und nicht ablehnen.** Eine Ablehnung mit eigener Meldung verrät, dass es
        diesen Namen gibt und dass jemand daran arbeitet; eine langsame Antwort verrät
        nichts und kostet den Angreifer dasselbe. Das Warten liegt im Aufrufer-Task und
        blockiert nichts anderes.
        """
        delay = self.delay_for(name)
        if delay > 0.0:
            log.warning(
                "Anmeldung verzoegert", extra={"benutzer": _login_name(name), "sekunden": delay}
            )
            await asyncio.sleep(delay)
        return delay


def _login_name(name: str) -> str:
    return name.strip().lower()
