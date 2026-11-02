"""Benutzer, Passwörter, Sitzungen (Spec §57, §58, ADR-0013, WP-031a).

Die Tests prüfen vor allem, **was nicht passieren darf**:

* dass eine Anmeldung verrät, ob es den Namen gibt;
* dass der letzte Owner sich selbst aussperren kann;
* dass ein Passwortwechsel Sitzungen offen lässt;
* dass eine Ablehnung ohne Begründung zurückkommt.

Die Rechenzeit steht dabei absichtlich im Weg: 600 000 Runden PBKDF2 kosten je Hash rund
57 ms (gemessen, ADR-0013). Ein Test, der zwanzig Passwörter setzt, dauert eine Sekunde — das
ist der Preis dafür, dass ein Angreifer sie nicht durchprobieren kann, und er gehört gezahlt.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import create_app
from auth.models import Role, Session, may
from auth.service import (
    COOKIE_NAME,
    SESSION_LIFETIME,
    change_password,
    count_users,
    create_user,
    login,
    logout,
    logout_everywhere,
    prune_sessions,
    resolve,
    set_enabled,
    set_role,
)
from core.config import Settings
from core.database import Database
from core.errors import ConflictError, ValidationError
from core.secrets import (
    MIN_PASSWORD_LENGTH,
    PASSWORD_ALGORITHM,
    PASSWORD_ROUNDS,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)

NOW = datetime(2026, 8, 20, 12, tzinfo=UTC)
GUT = "ein-langes-passwort"


# ── Passwörter (ADR-0013) ─────────────────────────────────────────────────────


def test_a_password_verifies_against_its_own_hash() -> None:
    stored = hash_password(GUT)
    assert verify_password(GUT, stored)
    assert not verify_password(GUT + "x", stored)
    assert stored.startswith("pbkdf2_sha256$600000$"), stored


def test_two_hashes_of_one_password_differ() -> None:
    """Salt je Passwort: sonst verrät die Gleichheit zweier Hashes, dass zwei Benutzer
    dasselbe Passwort haben."""
    assert hash_password(GUT) != hash_password(GUT)


def test_an_unreadable_hash_is_never_a_match() -> None:
    """Ein Fehler beim Lesen darf nie zu „stimmt" führen."""
    for stored in (None, "", "kaputt", "pbkdf2_sha256$abc$salt$hash", "sha256$salt$hash"):
        assert not verify_password(GUT, stored), stored


def test_the_rounds_come_from_the_stored_value() -> None:
    """**Sonst würde ein Erhöhen der Konstante alle Passwörter entwerten.**

    Die Rundenzahl steht im Wert (ADR-0013), also lässt sie sich anheben, ohne dass sich
    jemand aussperrt — und `needs_rehash` sagt, welche beim nächsten Login neu zu hashen sind.
    """
    schwach = hash_password(GUT).replace(f"${PASSWORD_ROUNDS}$", "$1000$", 1)
    # Der Hash passt jetzt nicht mehr zum Wert; geprüft wird nur, dass die Runden gelesen
    # werden und nicht aus der Konstante kommen.
    assert needs_rehash(schwach)
    assert not needs_rehash(hash_password(GUT))
    assert needs_rehash("kaputt"), "unlesbar heisst: neu hashen"


def test_a_node_token_hash_is_not_a_password_hash() -> None:
    """**Die beiden Fälle zu verwechseln ist teuer und fällt nicht auf** — die Zeichenketten
    sehen ähnlich aus. Ein Node-Token hat 256 Bit Zufall und braucht keinen langsamen Hash,
    ein Passwort schon (ADR-0008, ADR-0013)."""
    assert not verify_password(GUT, hash_token(GUT)), "sha256-Form gilt nicht als Passwort"


# ── Benutzer anlegen ──────────────────────────────────────────────────────────


async def test_the_login_name_is_stored_lowercase(session: AsyncSession) -> None:
    """`Thomas` und `thomas` sind eine Person, und zwei Konten mit demselben Namen sind eine
    Falle, die man erst im Log sieht."""
    user = await create_user(session, name="  Thomas ", password=GUT, role=Role.OWNER, now=NOW)
    assert user.name == "thomas"

    with pytest.raises(ConflictError):
        await create_user(session, name="THOMAS", password=GUT, role=Role.VIEWER, now=NOW)


async def test_a_short_password_is_refused_and_the_reason_is_length(
    session: AsyncSession,
) -> None:
    """Keine Zeichenklassen-Regeln: „mindestens ein Sonderzeichen" erzeugt `Passwort1!`."""
    with pytest.raises(ValidationError) as error:
        await create_user(
            session,
            name="kurz",
            password="x" * (MIN_PASSWORD_LENGTH - 1),
            role=Role.VIEWER,
            now=NOW,
        )
    assert str(MIN_PASSWORD_LENGTH) in str(error.value)
    assert "Sonderzeichen" in str(error.value), "die Regel wird ausdrücklich verneint"


# ── Anmelden ──────────────────────────────────────────────────────────────────


async def test_an_unknown_name_and_a_wrong_password_look_the_same(
    session: AsyncSession,
) -> None:
    """**„Diesen Namen gibt es nicht" ist die halbe Anmeldung.**

    Wer Namen durchprobieren kann, weiss danach, welche Konten es gibt — und braucht nur noch
    das Passwort.
    """
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)

    with pytest.raises(ValidationError) as falscher_name:
        await login(session, name="niemand", password=GUT, now=NOW)
    with pytest.raises(ValidationError) as falsches_passwort:
        await login(session, name="thomas", password="etwas-anderes", now=NOW)

    assert str(falscher_name.value) == str(falsches_passwort.value)


async def test_an_unknown_name_costs_the_same_hash(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**Dieselbe Meldung genügt nicht — die Laufzeit muss auch dieselbe sein.**

    PBKDF2 mit 600 000 Runden kostet gemessen 57 ms im Container und 0,3–0,5 s auf einem
    Raspberry Pi (ADR-0013). Wer für einen erfundenen Namen sofort eine Antwort bekommt,
    weiss, dass es ihn nicht gibt: die Antwortzeit sagt, was der Text verschweigt.

    Geprüft wird die **Zahl der Hash-Rechnungen**, nicht die Uhr — eine Testreihe, die
    Millisekunden vergleicht, ist auf einem ausgelasteten Rechner unzuverlässig.
    """
    import auth.service as service

    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    service._absent_user_hash()  # noqa: SLF001 — einmal vorwärmen, das ist der lru_cache

    laeufe: list[str] = []

    # **Die asynchrone Fassung**: seit Review P1-7 rechnet die Anmeldung im Thread-Pool
    # (600 000 Runden blockieren sonst den Event-Loop). Gezaehlt wird trotzdem dasselbe —
    # ob fuer einen unbekannten Namen ueberhaupt gerechnet wird.
    async def mitgezaehlt(passwort: str, gespeichert: str | None) -> bool:
        laeufe.append(gespeichert or "")
        return verify_password(passwort, gespeichert)

    monkeypatch.setattr(service, "verify_password_async", mitgezaehlt)

    with pytest.raises(ValidationError):
        await login(session, name="niemand", password=GUT, now=NOW)
    with pytest.raises(ValidationError):
        await login(session, name="thomas", password="etwas-anderes", now=NOW)

    assert len(laeufe) == 2, "auch der unbekannte Name muss einen Hash rechnen"
    assert all(eintrag.startswith(PASSWORD_ALGORITHM) for eintrag in laeufe)


async def test_a_disabled_account_gets_its_own_message(session: AsyncSession) -> None:
    """Hier ist die Auskunft kein Schaden: wer das richtige Passwort hat, **ist** der
    Benutzer, und ihm zu sagen „gesperrt" statt „Passwort falsch" erspart eine halbe Stunde
    Suche."""
    user = await create_user(session, name="alt", password=GUT, role=Role.VIEWER, now=NOW)
    user.enabled = False
    await session.flush()

    with pytest.raises(ValidationError) as error:
        await login(session, name="alt", password=GUT, now=NOW)
    assert "abgeschaltet" in str(error.value)


async def test_a_login_rehashes_a_weak_hash(session: AsyncSession) -> None:
    """**Der einzige Moment, in dem das Passwort im Klartext vorliegt** — also der einzige, in
    dem es mit neuen Parametern neu gehasht werden kann (ADR-0013)."""
    user = await create_user(session, name="alt", password=GUT, role=Role.VIEWER, now=NOW)
    # So, wie ein Hash aussähe, der mit weniger Runden entstanden ist.
    import hashlib

    salt = "0123456789abcdef0123456789abcdef"
    digest = hashlib.pbkdf2_hmac("sha256", GUT.encode(), salt.encode(), 1000).hex()
    user.password_hash = f"pbkdf2_sha256$1000${salt}${digest}"
    await session.flush()
    assert needs_rehash(user.password_hash)

    await login(session, name="alt", password=GUT, now=NOW)
    assert not needs_rehash(user.password_hash), "beim Login neu gehasht"
    assert verify_password(GUT, user.password_hash)


async def test_a_session_resolves_to_its_user(session: AsyncSession) -> None:
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    found = await resolve(session, token=result.token, now=NOW + timedelta(hours=1))
    assert found is not None and found.name == "thomas"
    assert found.last_login_at == NOW


async def test_only_the_hash_of_the_token_is_stored(session: AsyncSession) -> None:
    """**Wer die Datenbank liest, kann sich damit nicht anmelden.**

    Die Aussage ist dieselbe geblieben, das Verfahren hat sich geändert: `sha256d` statt
    `sha256` — deterministisch statt gesalzen (Review P1-6). Der Schutz hing nie am Salz,
    sondern daran, dass ein SHA-256 über 256 Bit Zufall nicht umkehrbar ist; das Salz machte
    die Zeile nur unauffindbar und den vorhandenen Index nutzlos. Die Begründung im Ganzen
    steht bei `core.secrets.LOOKUP_ALGORITHM`.
    """
    from core.secrets import LOOKUP_ALGORITHM

    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    rows = (await session.scalars(select(Session))).all()
    assert len(rows) == 1
    assert result.token not in rows[0].token_hash
    assert rows[0].token_hash.startswith(f"{LOOKUP_ALGORITHM}$")


async def test_an_expired_session_resolves_to_nothing(session: AsyncSession) -> None:
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    assert await resolve(session, token=result.token, now=NOW + SESSION_LIFETIME) is None


# ── Leerlauf-Ablauf, gleitend (WP-202) ─────────────────────────────────────────


IDLE = timedelta(days=7)


async def test_without_an_idle_limit_nothing_changes(session: AsyncSession) -> None:
    """Die Vorgabe ist `0` — eine Anlage im eigenen Netz behält ihre 30 Tage (ADR-0013).

    Der Test, der zuerst grün sein muss: eine Frist, die den Alltag im Heimnetz trifft,
    wird abgeschaltet und nie wieder angesehen.
    """
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    spaet = NOW + timedelta(days=29)
    assert await resolve(session, token=result.token, now=spaet) is not None


async def test_an_untouched_session_ends_after_the_idle_limit(session: AsyncSession) -> None:
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    assert await resolve(session, token=result.token, now=NOW + IDLE, idle_after=IDLE) is None


async def test_using_it_pushes_the_idle_limit_along(session: AsyncSession) -> None:
    """**Gleitend, nicht fest.** Das ist der ganze Unterschied zur absoluten Obergrenze.

    Wer täglich hineinsieht, wird nie abgemeldet — getroffen wird ein Zugang, den seit
    Wochen niemand benutzt. Ein Wandtablett neben dem Zelt fragt ohnehin ständig ab.
    """
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    # Sechs Tage später ein Lebenszeichen — das verschiebt die Frist.
    jetzt = NOW + timedelta(days=6)
    assert await resolve(session, token=result.token, now=jetzt, idle_after=IDLE) is not None

    # Von dort aus reichen sechs weitere Tage nicht, um abzulaufen.
    assert (
        await resolve(session, token=result.token, now=jetzt + timedelta(days=6), idle_after=IDLE)
        is not None
    )


async def test_the_absolute_limit_still_wins(session: AsyncSession) -> None:
    """Das zuerst Ablaufende gewinnt — auch wenn es die absolute Obergrenze ist.

    Ein Wandtablett hält seine Sitzung durch ständiges Abfragen wach. Nach dreissig Tagen
    ist trotzdem Schluss; sonst wäre die Obergrenze aus ADR-0013 eine Bitte.
    """
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    # Alle drei Tage benutzt — der Leerlauf läuft nie ab.
    jetzt = NOW
    for _ in range(11):
        jetzt += timedelta(days=3)
        if jetzt - NOW >= SESSION_LIFETIME:
            break
        assert await resolve(session, token=result.token, now=jetzt, idle_after=IDLE) is not None

    abgelaufen = NOW + SESSION_LIFETIME
    assert await resolve(session, token=result.token, now=abgelaufen, idle_after=IDLE) is None


async def test_a_disabled_user_loses_access_immediately(session: AsyncSession) -> None:
    """Ein Konto abzuschalten muss sofort wirken — sonst arbeitet eine offene Sitzung
    weiter."""
    user = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)
    user.enabled = False
    await session.flush()

    assert await resolve(session, token=result.token, now=NOW) is None


async def test_a_wrong_token_resolves_to_nothing(session: AsyncSession) -> None:
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    await login(session, name="thomas", password=GUT, now=NOW)

    assert await resolve(session, token="erfunden", now=NOW) is None
    assert await resolve(session, token="", now=NOW) is None


# ── Abmelden ──────────────────────────────────────────────────────────────────


async def test_logout_works_immediately(session: AsyncSession) -> None:
    """**Der halbe Grund für serverseitige Sitzungen** (ADR-0013): bei einer Anlage, die
    Lampen und Pumpen schaltet, ist ein Token, der noch acht Stunden gilt, kein Detail."""
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    result = await login(session, name="thomas", password=GUT, now=NOW)

    assert await logout(session, token=result.token)
    assert await resolve(session, token=result.token, now=NOW) is None
    assert not await logout(session, token=result.token), "zweimal abmelden findet nichts"


async def test_logout_everywhere_ends_all_sessions(session: AsyncSession) -> None:
    """Für den Fall, dass ein Gerät verlorengegangen ist."""
    user = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    erste = await login(session, name="thomas", password=GUT, now=NOW)
    zweite = await login(session, name="thomas", password=GUT, now=NOW)

    assert await logout_everywhere(session, user_id=user.id) == 2
    assert await resolve(session, token=erste.token, now=NOW) is None
    assert await resolve(session, token=zweite.token, now=NOW) is None


async def test_a_password_change_ends_every_session(session: AsyncSession) -> None:
    """**Unbequem und richtig:** wer sein Passwort wechselt, tut es oft, weil er jemand
    anderen aussperren will."""
    user = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    alte = await login(session, name="thomas", password=GUT, now=NOW)

    ended = await change_password(session, user=user, current=GUT, new="ein-neues-passwort")
    assert ended == 1
    assert await resolve(session, token=alte.token, now=NOW) is None
    assert verify_password("ein-neues-passwort", user.password_hash)


async def test_a_password_change_needs_the_current_password(session: AsyncSession) -> None:
    """Ein offener Browser an einem geteilten Rechner ist der häufigste Weg zu einem
    gekaperten Konto."""
    user = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    with pytest.raises(ValidationError):
        await change_password(session, user=user, current="falsch", new="ein-neues-passwort")
    assert verify_password(GUT, user.password_hash)


async def test_expired_sessions_are_pruned_deliberately(session: AsyncSession) -> None:
    """Eine Leseoperation, die schreibt, ist eine Überraschung — Aufräumen ist eine eigene
    Funktion."""
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    await login(session, name="thomas", password=GUT, now=NOW)

    assert await prune_sessions(session, now=NOW) == 0
    assert await prune_sessions(session, now=NOW + SESSION_LIFETIME + timedelta(days=1)) == 1


# ── Rollen ────────────────────────────────────────────────────────────────────


def test_the_roles_are_ordered_by_their_rights() -> None:
    assert may(Role.OWNER, Role.ADMIN)
    assert may(Role.ADMIN, Role.OPERATOR)
    assert may(Role.OPERATOR, Role.VIEWER)
    assert not may(Role.OPERATOR, Role.ADMIN)
    assert not may(Role.VIEWER, Role.OPERATOR)
    assert may(Role.VIEWER, Role.VIEWER)


async def test_the_last_owner_cannot_step_down(session: AsyncSession) -> None:
    """**Es gibt an einer Anlage im Heimnetz keinen „Passwort vergessen"-Weg**, und ein
    Eingriff in die Datenbank ist keine Antwort für jemanden, der Tomaten zieht."""
    owner = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)

    with pytest.raises(ConflictError) as error:
        await set_role(session, user=owner, role=Role.ADMIN, actor=owner)
    assert "letzte Owner" in str(error.value)
    assert owner.role is Role.OWNER


async def test_with_a_second_owner_the_first_may_step_down(session: AsyncSession) -> None:
    erster = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    await create_user(session, name="zweiter", password=GUT, role=Role.OWNER, now=NOW)

    await set_role(session, user=erster, role=Role.ADMIN, actor=erster)
    assert erster.role is Role.ADMIN


async def test_nobody_can_disable_their_own_account(session: AsyncSession) -> None:
    """Der eigene Zugang bleibt an: ihn abzuschalten wäre ein Klick, der aussperrt."""
    owner = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)

    with pytest.raises(ValidationError) as error:
        await set_enabled(session, user=owner, enabled=False, actor=owner)
    assert "aussperren" in str(error.value)
    assert owner.enabled


async def test_the_last_owner_cannot_be_disabled_by_another(session: AsyncSession) -> None:
    """Zwei Owner: einer schaltet den anderen ab — das geht. Danach ist er selbst der letzte,
    und dann geht es nicht mehr."""
    erster = await create_user(session, name="eins", password=GUT, role=Role.OWNER, now=NOW)
    zweiter = await create_user(session, name="zwei", password=GUT, role=Role.OWNER, now=NOW)

    await set_enabled(session, user=erster, enabled=False, actor=zweiter)
    assert not erster.enabled

    dritter = await create_user(session, name="drei", password=GUT, role=Role.ADMIN, now=NOW)
    with pytest.raises(ConflictError) as error:
        await set_role(session, user=zweiter, role=Role.ADMIN, actor=zweiter)
    assert "letzte Owner" in str(error.value)
    assert dritter.role is Role.ADMIN


async def test_disabling_a_user_ends_their_sessions(session: AsyncSession) -> None:
    owner = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    andere = await create_user(session, name="gast", password=GUT, role=Role.VIEWER, now=NOW)
    sitzung = await login(session, name="gast", password=GUT, now=NOW)

    await set_enabled(session, user=andere, enabled=False, actor=owner)
    assert await resolve(session, token=sitzung.token, now=NOW) is None


async def test_only_an_owner_changes_roles(session: AsyncSession) -> None:
    admin = await create_user(session, name="admin", password=GUT, role=Role.ADMIN, now=NOW)
    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    gast = await create_user(session, name="gast", password=GUT, role=Role.VIEWER, now=NOW)

    with pytest.raises(ValidationError):
        await set_role(session, user=gast, role=Role.ADMIN, actor=admin)
    assert gast.role is Role.VIEWER


# ── Über HTTP, mit und ohne Pflicht ───────────────────────────────────────────


async def guarded_client(settings: Settings, database: Database) -> AsyncClient:
    """Ein Client gegen eine App **mit** Anmeldepflicht.

    Eigene App statt der Fixture: `require_auth` ist eine Einstellung, und eine Testreihe, die
    sie zur Laufzeit umschaltet, prüft etwas anderes als den Betrieb.
    """
    application = create_app(settings.model_copy(update={"require_auth": True}))
    transport = ASGITransport(app=application)
    client = AsyncClient(transport=transport, base_url="http://test")
    await application.router.lifespan_context(application).__aenter__()
    return client


async def test_the_first_user_may_be_created_without_a_login(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """**Eine frisch aufgesetzte Anlage hat niemanden, der ihn anlegen könnte.**

    Die Alternative wäre ein Standardpasswort im Repository — §58 verbietet das ausdrücklich —
    oder ein Eingriff in die Datenbank. Der erste Benutzer wird `owner`, egal was gefordert war.
    """
    assert await count_users(committed_session) == 0

    response = await client.post(
        "/api/v1/auth/users", json={"name": "thomas", "password": GUT, "role": "viewer"}
    )
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "owner", "der erste ist Owner, nicht Viewer"

    zweiter = await client.post("/api/v1/auth/users", json={"name": "gast", "password": GUT})
    assert zweiter.status_code == 401, "ab jetzt legt nur ein Owner Benutzer an"


async def test_login_sets_an_httponly_cookie(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """**Das Token geht nie in einer Antwort hinaus:** dort landet es in Logs, in der
    Browser-Konsole und in `curl`-Verläufen."""
    await client.post("/api/v1/auth/users", json={"name": "thomas", "password": GUT})

    response = await client.post("/api/v1/auth/login", json={"name": "thomas", "password": GUT})
    assert response.status_code == 200, response.text
    assert COOKIE_NAME in response.cookies
    assert "token" not in response.text.lower()
    cookie_header = response.headers["set-cookie"]
    assert "HttpOnly" in cookie_header
    assert "SameSite=lax" in cookie_header

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["name"] == "thomas"


async def test_a_wrong_password_is_a_validation_error_over_http(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    await client.post("/api/v1/auth/users", json={"name": "thomas", "password": GUT})

    response = await client.post(
        "/api/v1/auth/login", json={"name": "thomas", "password": "falsch-aber-lang"}
    )
    assert response.status_code == 422
    assert "Name oder Passwort falsch" in response.text


async def test_the_status_endpoint_says_whether_a_login_is_required(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """**Der gefährlichste Fall ist nicht eine offene Anlage, sondern eine, die man für
    geschlossen hält.**"""
    response = await client.get("/api/v1/auth/status")
    assert response.status_code == 200
    body = response.json()
    assert body["auth_required"] is False
    assert body["users_exist"] is False

    health = (await client.get("/api/v1/health")).json()
    assert health["require_auth"] is False


async def test_without_a_login_nothing_works_when_it_is_required(
    settings: Settings, clean_database: Database
) -> None:
    """Mit Pflicht: 401 mit einem Satz, nicht nur mit einer Zahl. Wer eine Anlage im eigenen
    Netz bedient, hat keinen Support."""
    client = await guarded_client(settings, clean_database)
    try:
        offen = await client.get("/api/v1/health")
        assert offen.status_code == 200, "die Überwachung darf nicht an der Anmeldung hängen"

        gesperrt = await client.get("/api/v1/grows")
        assert gesperrt.status_code == 401
        assert "Nicht angemeldet" in gesperrt.json()["message"]
        assert "MOTHERPLANT_REQUIRE_AUTH" in gesperrt.json()["details"]["hinweis"]
    finally:
        await client.aclose()


async def test_a_viewer_may_read_but_not_write(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    """**Die Grobregel der Middleware:** lesen darf jeder angemeldete Benutzer, schreiben ab
    `operator`. Feiner wird sie in WP-031b."""
    await create_user(committed_session, name="gast", password=GUT, role=Role.VIEWER, now=NOW)
    await committed_session.commit()

    client = await guarded_client(settings, clean_database)
    try:
        angemeldet = await client.post("/api/v1/auth/login", json={"name": "gast", "password": GUT})
        assert angemeldet.status_code == 200, angemeldet.text

        lesen = await client.get("/api/v1/grows")
        assert lesen.status_code == 200

        schreiben = await client.post(
            "/api/v1/grows", json={"name": "Neu", "started_at": "2026-08-01"}
        )
        assert schreiben.status_code == 403
        assert "operator" in schreiben.json()["message"]
    finally:
        await client.aclose()


async def test_a_wrong_cookie_is_refused_even_without_a_requirement(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """**Ein falsches Geheimnis ist ein Fehler und nie ein „dann eben ohne"** — dieselbe Regel
    wie in ADR-0008. Ohne Pflicht bleibt der Aufruf erlaubt, aber `me` weiss von keinem
    Benutzer, statt einen zu erfinden."""
    await client.post("/api/v1/auth/users", json={"name": "thomas", "password": GUT})
    client.cookies.set(COOKIE_NAME, "erfunden")

    liste = await client.get("/api/v1/grows")
    assert liste.status_code == 200, "ohne Pflicht bleibt die API offen"

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 401, "aber niemand ist angemeldet"


async def test_logout_over_http_clears_the_cookie(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    await client.post("/api/v1/auth/users", json={"name": "thomas", "password": GUT})
    await client.post("/api/v1/auth/login", json={"name": "thomas", "password": GUT})

    response = await client.post("/api/v1/auth/logout")
    assert response.status_code == 200
    assert response.json()["ended"] is True

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 401


async def test_an_owner_lists_and_changes_users(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    await client.post("/api/v1/auth/users", json={"name": "thomas", "password": GUT})
    await client.post("/api/v1/auth/login", json={"name": "thomas", "password": GUT})
    created = await client.post(
        "/api/v1/auth/users", json={"name": "gast", "password": GUT, "role": "viewer"}
    )
    assert created.status_code == 201

    liste = (await client.get("/api/v1/auth/users")).json()
    assert {item["name"] for item in liste} == {"thomas", "gast"}

    geaendert = await client.patch(
        f"/api/v1/auth/users/{created.json()['id']}", json={"role": "operator"}
    )
    assert geaendert.status_code == 200
    assert geaendert.json()["role"] == "operator"


def test_the_node_path_keeps_its_own_check() -> None:
    """**Zwei Authentifizierungsarten für zwei Arten von Aufrufern, und beide gelten.**

    Ein Sensorknoten hat kein Cookie und keine Sitzung — er legt ein Token vor (ADR-0008).
    Würde die Sitzungspflicht auch für ihn gelten, könnte kein Node mehr einspeisen, sobald
    jemand die Anmeldung einschaltet.

    **Der Pfad steht hier so, wie die App ihn ausliefert.** Bis zum Code-Review prüfte
    dieser Test `/api/v1/nodes/abc/measurements` — eine Adresse, die es nie gab. Der
    Ingest-Pfad ist `POST /api/v1/measurements`; er war nicht offen, und jeder Node bekam
    mit eingeschalteter Anmeldepflicht 401. Ein Test, der einen erfundenen Pfad prüft, ist
    schlimmer als keiner: er behauptet Abdeckung.
    """
    from api.auth_guard import AuthGuardMiddleware

    offen = AuthGuardMiddleware._open  # noqa: SLF001
    mit_token = {"X-Node-Token": "irgendwas"}
    assert offen("POST", "/api/v1/measurements", mit_token), "der Ingest-Pfad eines Nodes"
    # **Nur mit mitgeschicktem Token** (Review P0-2). Ohne Token bleibt es bei der
    # Sitzungspflicht — sonst waere der Pfad offen, sobald die Token-Pflicht aus ist,
    # und aus einer Ausnahme fuer Sensorknoten wuerde eine fuer jeden.
    assert not offen("POST", "/api/v1/measurements", {})
    # Dieselbe Adresse lesend ist **nicht** offen: das sind die Messdaten der Anlage.
    assert not offen("GET", "/api/v1/measurements", mit_token)
    assert not offen("GET", "/api/v1/measurements/series", mit_token)
    # Der Verwaltungspfad der Nodes gehört hinter die Anmeldung — `POST /nodes/{id}/token`
    # stellt ein gültiges Ingest-Token aus.
    assert not offen("POST", "/api/v1/nodes/abc/token", mit_token)
    assert not offen("POST", "/api/v1/grows", mit_token)


# ── Rollen je Endpunkt (WP-031b) ──────────────────────────────────────────────


def test_the_role_rules_are_read_in_order() -> None:
    """**Bedienung ist nicht Konfiguration** — `/devices/{id}/actuate` ist Bedienung
    (`operator`), `/devices` ist Verkabelung (`admin`).

    **Die Geräte-ID gehört in den Pfad.** Bis zum Code-Review stand hier
    `/api/v1/devices/actuate` — ohne ID, und damit eine Adresse, die die App nicht
    ausliefert. Die Regel dazu war ein Präfix und griff deshalb nie: jedes Schalten fiel
    auf `/api/v1/devices` zurück und verlangte `admin`. Wer am Zelt steht und die Abluft
    hochdreht, bekam 403.
    """
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    assert needed("POST", "/api/v1/devices/abluft-haupt/actuate") is Role.OPERATOR
    assert needed("POST", "/api/v1/devices") is Role.ADMIN
    assert needed("POST", "/api/v1/devices/abluft-haupt") is Role.ADMIN
    assert needed("PATCH", "/api/v1/devices/abluft-haupt") is Role.ADMIN


async def test_only_health_is_reachable_without_the_prefix(client: AsyncClient) -> None:
    """**Ein zweiter Mountpunkt ist eine zweite Angriffsfläche.**

    `/health` liegt zusätzlich ohne Prefix, weil Container-Healthchecks es dort erwarten.
    Bis zum Code-Review lag dort der **gesamte** Router: jeder Endpunkt war unter zwei
    Adressen erreichbar, und die Rollentabelle prüft Präfixe mit `/api/v1`. Über die kurze
    Adresse verlangte `PUT /safety/{grow}` nur `operator` statt `admin` — wer schalten
    darf, konnte die Grenzen verschieben, innerhalb derer geschaltet wird (§34).

    **Über echte Anfragen geprüft, nicht über `app.routes`** (2026-09-08, Dependency-Upgrade
    aus dem Review vom 2026-09-08 Phase 0). FastAPI 0.141 fasst per `include_router`
    eingehängte Router intern in einem `_IncludedRouter`-Objekt zusammen, statt sie sofort
    in einzelne `Route`-Objekte aufzulösen — `app.routes` zeigt seitdem nicht mehr die
    flache Liste. Das ist eine interne Umstellung ohne Wirkung auf das tatsächliche
    Routing, aber ein Test, der die interne Struktur abfragt, statt das Verhalten zu
    prüfen, bricht bei genau so einer Umstellung, obwohl nichts falsch geworden ist —
    Leitlinie §11: „Tests beschreiben Verhalten, nicht Implementierung."
    """
    antwort = await client.get("/health")
    assert antwort.status_code == 200

    for pfad in ("/safety/irgendein-grow", "/auth/status", "/devices"):
        antwort = await client.get(pfad)
        assert (
            antwort.status_code == 404
        ), f"{pfad} ist ohne Prefix erreichbar: {antwort.status_code}"


def test_changing_safety_limits_needs_an_admin() -> None:
    """**Die wichtigste Zeile der Tabelle.**

    Wer Geräte schalten darf, darf nicht die Grenzen verschieben, innerhalb derer geschaltet
    wird (§34) — sonst ist die Sicherheitsgrenze eine Bitte.
    """
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    assert needed("PUT", "/api/v1/safety/abc") is Role.ADMIN
    assert needed("GET", "/api/v1/safety/abc") is Role.VIEWER, "sehen darf sie jeder"


def test_the_daily_work_stays_with_the_operator() -> None:
    """Grows, Ereignisse, Bilder, Kosten, Empfehlungen: das ist die tägliche Arbeit."""
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    for path in (
        "/api/v1/grows",
        "/api/v1/events",
        "/api/v1/images",
        "/api/v1/costs",
        "/api/v1/recommendations/abc/accept",
    ):
        assert needed("POST", path) is Role.OPERATOR, path


def test_the_user_list_is_owner_only_even_for_reading() -> None:
    """Die Liste der Konten ist die Liste der Angriffsziele."""
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    assert needed("GET", "/api/v1/auth/users") is Role.OWNER


async def test_an_operator_may_not_raise_the_autonomy_level(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    """**Geprüft im Endpunkt, nicht am Pfad.**

    `PATCH /grows/{id}` ändert auch den Namen eines Grows — ein Pfad sagt nicht immer, was
    eine Anfrage tut. Wer Geräte bedienen darf, soll aber nicht die Stufe hochsetzen können,
    auf der die Anlage selbst schaltet (§3).
    """
    from datetime import date

    from grow.models import Grow

    await create_user(committed_session, name="bediener", password=GUT, role=Role.OPERATOR, now=NOW)
    grow = Grow(number=610, name="Rollen", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    await committed_session.commit()

    client = await guarded_client(settings, clean_database)
    try:
        await client.post("/api/v1/auth/login", json={"name": "bediener", "password": GUT})

        umbenannt = await client.patch(f"/api/v1/grows/{grow.id}", json={"name": "Neuer Name"})
        assert umbenannt.status_code == 200, "der Alltag bleibt erlaubt"

        stufe = await client.patch(f"/api/v1/grows/{grow.id}", json={"autonomy_level": 4})
        assert stufe.status_code == 403
        assert "admin" in stufe.json()["detail"]
    finally:
        await client.aclose()


async def test_an_admin_may_raise_the_autonomy_level(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    from datetime import date

    from grow.models import Grow

    await create_user(committed_session, name="einrichter", password=GUT, role=Role.ADMIN, now=NOW)
    grow = Grow(number=611, name="Rollen", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    await committed_session.commit()

    client = await guarded_client(settings, clean_database)
    try:
        await client.post("/api/v1/auth/login", json={"name": "einrichter", "password": GUT})
        stufe = await client.patch(f"/api/v1/grows/{grow.id}", json={"autonomy_level": 4})
        assert stufe.status_code == 200, stufe.text
        assert stufe.json()["autonomy_level"] == 4
    finally:
        await client.aclose()


async def test_without_a_login_requirement_the_level_stays_changeable(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """**Eine Anlage, die niemanden kennt, kann niemanden einordnen.**

    Ohne Anmeldepflicht (der Standard nach §57) gibt es keinen Benutzer und damit keine Rolle
    — die Prüfung greift erst, sobald eine Anmeldung verlangt ist. Alles andere hiesse: die
    Vorgabe sperrt die eigene Anlage aus.
    """
    from datetime import date

    from grow.models import Grow

    grow = Grow(number=612, name="Ohne Anmeldung", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    await committed_session.commit()

    response = await client.patch(f"/api/v1/grows/{grow.id}", json={"autonomy_level": 3})
    assert response.status_code == 200
    assert response.json()["autonomy_level"] == 3


async def test_the_first_user_gets_in_even_with_the_requirement_on(
    settings: Settings, clean_database: Database
) -> None:
    """**Der Fehler, den der Browser gefunden hat.**

    Der Endpunkt lässt den ersten Benutzer ohne Anmeldung anlegen — die Middleware hat ihn
    beim ersten Anlauf trotzdem mit 401 abgewiesen, bevor er dort ankam. Damit war eine frisch
    aufgesetzte Anlage nach dem Einschalten der Anmeldepflicht **nicht mehr erreichbar**: kein
    Benutzer, kein Weg einen anzulegen, und ein Standardpasswort im Repository verbietet §58.

    In der Testreihe fiel es nicht auf, weil die Tests den Endpunkt ohne Pflicht aufriefen.
    Die Bedingung steht seitdem an einer Stelle (`auth.service.first_user_pending`) und wird
    von Middleware und Endpunkt gemeinsam benutzt.
    """
    client = await guarded_client(settings, clean_database)
    try:
        erster = await client.post("/api/v1/auth/users", json={"name": "thomas", "password": GUT})
        assert erster.status_code == 201, erster.text
        assert erster.json()["role"] == "owner"

        zweiter = await client.post("/api/v1/auth/users", json={"name": "gast", "password": GUT})
        assert zweiter.status_code == 401, "ab jetzt ist der Weg wieder zu"

        await client.post("/api/v1/auth/login", json={"name": "thomas", "password": GUT})
        angemeldet = await client.post("/api/v1/auth/users", json={"name": "gast", "password": GUT})
        assert angemeldet.status_code == 201
    finally:
        await client.aclose()


# ── Woran die Rollenprüfung hängt (Review P0-1, P0-2, P0-3, P1-4) ─────────────


async def test_the_api_is_mounted_exactly_once(client: AsyncClient) -> None:
    """**Ein Endpunkt, eine Adresse.**

    Der Router hing zweimal in der App: einmal unter `/api/v1`, einmal ohne Präfix — der
    Kommentar nannte als Grund, dass Container-Healthchecks `/health` dort erwarten.
    Eingehängt wurden aber alle rund 130 Endpunkte, und sämtliche Regeln in `RULES` sind auf
    `/api/v1/...` formuliert. Unter der zweiten Adresse traf keine einzige, und die
    Grobregel `operator` blieb übrig: `PUT /safety/{id}` verlangte `operator` statt `admin`.
    Fünf Zeichen weniger in der URL, eine Rollenstufe weniger verlangt.

    Ohne Präfix bleibt darum nur, was dort gebraucht wird: `/health`.

    **Über echte Anfragen geprüft, nicht über `app.routes`** — dieselbe Begründung wie bei
    `test_only_health_is_reachable_without_the_prefix` direkt darüber.
    """
    antwort = await client.get("/health")
    assert antwort.status_code == 200, "der Container-Healthcheck fragt dort"

    # DELETE ist an dieser Route nicht definiert (nur GET/PUT) — 405 statt 404 beweist,
    # dass das Pfadmuster existiert, ohne dass die Antwort von der Fachlogik abhängt
    # (ein GET/PUT auf einen nicht existierenden Grow wäre ebenfalls 404 und würde
    # „Route fehlt" nicht von „Grow fehlt" unterscheiden).
    antwort = await client.delete("/api/v1/safety/irgendein-grow")
    assert antwort.status_code == 405, "die Route unter dem Prefix muss existieren"

    antwort = await client.put("/safety/irgendein-grow", json={})
    assert antwort.status_code == 404

    antwort = await client.get("/grows")
    assert antwort.status_code == 404

    antwort = await client.post("/nodes/irgendein-node/token")
    assert antwort.status_code == 404


def test_a_path_outside_the_api_is_refused_by_default() -> None:
    """**Was die Tabelle nicht kennt, bekommt die höchste Hürde.**

    Der eigentliche Fehler von P0-1 war nicht der zweite Mount, sondern dass ein
    unbekannter Pfad auf die *schwächste* Regel fiel. Eine Berechtigungstabelle muss in die
    andere Richtung irren.
    """
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    assert needed("PUT", "/safety/abc") is Role.OWNER
    assert needed("GET", "/grows") is Role.OWNER


def test_the_actuation_rule_matches_the_path_that_exists() -> None:
    """**Die Geräte-ID steht zwischen den beiden Segmenten.**

    Die Regel lautete `/api/v1/devices/actuate`, der Endpunkt ist
    `POST /devices/{device_id}/actuate` — `startswith` traf nie, und die Prüfung fiel auf
    `/api/v1/devices` mit `admin`. Ein `operator` konnte damit kein Gerät schalten, also
    genau das nicht, wofür es die Rolle gibt.

    Der Test dazu prüfte `/api/v1/devices/actuate`, einen Pfad, den es nicht gibt: er war
    grün und belegte nichts.
    """
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    assert needed("POST", "/api/v1/devices/exhaust-main/actuate") is Role.OPERATOR
    assert needed("POST", "/api/v1/devices") is Role.ADMIN
    assert needed("PATCH", "/api/v1/devices/exhaust-main") is Role.ADMIN


def test_node_administration_is_not_open() -> None:
    """**Die Ausnahme galt der Verwaltung statt dem Ingest.**

    `OPEN_PREFIXES` nahm jeden Pfad unter `/api/v1/nodes/` von der Sitzungspflicht aus, mit
    der Begründung, ein Sensorknoten habe kein Cookie. Unter `/nodes/` liegt aber kein
    Ingest-Endpunkt, sondern `POST /{node_id}/token` — der ein Token erzeugt und **im
    Klartext zurückgibt**, ohne jede Prüfung. Dazu das Löschen des Tokens und das Auslösen
    eines Firmware-Updates.
    """
    from api.auth_guard import AuthGuardMiddleware

    needed = AuthGuardMiddleware._needed_role  # noqa: SLF001
    assert not AuthGuardMiddleware._open("POST", "/api/v1/nodes/abc/token")  # noqa: SLF001
    assert needed("POST", "/api/v1/nodes/abc/token") is Role.ADMIN
    assert needed("DELETE", "/api/v1/nodes/abc/token") is Role.ADMIN
    assert needed("POST", "/api/v1/nodes/abc/ota") is Role.ADMIN


async def test_a_node_may_ingest_with_its_token_and_without_a_session(
    settings: Settings, clean_database: Database
) -> None:
    """**Der Pfad, den ein Node wirklich benutzt** — `POST /measurements`, nicht `/nodes/`.

    Er stand in keiner Ausnahme. Mit eingeschalteter Anmeldepflicht bekam ein Node mit
    gültigem Token 401, und die Einspeisung über HTTP war tot. Die Ausnahme hängt jetzt am
    mitgeschickten `X-Node-Token`: das Token selbst prüft der Endpunkt (ADR-0008), die
    Middleware entscheidet nur, dass eine Sitzung hier nicht die einzige Antwort ist.
    """
    client = await guarded_client(settings, clean_database)
    try:
        ohne = await client.post("/api/v1/measurements", json={"measurements": []})
        assert ohne.status_code == 401, "ohne alles bleibt es bei der Anmeldepflicht"

        mit = await client.post(
            "/api/v1/measurements",
            json={"measurements": []},
            headers={"X-Node-Token": "falsch"},
        )
        assert (
            mit.status_code != 401 or "Node-Token" in mit.text
        ), "ein mitgeschicktes Token wird vom Endpunkt geprüft, nicht von der Sitzungspflicht"
    finally:
        await client.aclose()


async def test_the_websocket_refuses_without_a_session(
    settings: Settings, clean_database: Database
) -> None:
    """**Starlette reicht alles durch, was kein HTTP ist.**

    Alle drei Middlewares erben von `BaseHTTPMiddleware`, und die gibt jeden Scope, dessen
    `type` nicht `"http"` ist, unverändert weiter. Ein WebSocket-Handshake ist
    `type == "websocket"` — für `/api/v1/ws` lief also weder die Sitzungsprüfung noch das
    Zugriffsprotokoll noch die Korrelations-ID, und der Endpunkt selbst prüfte nichts:
    `await websocket.accept()` war seine erste Zeile.

    Wer den Port erreichte, bekam ohne Anmeldung jeden Messwert, jeden Alarm und jede
    Schalthandlung samt Audit-ID — und tauchte in keinem Protokoll auf (§56).
    """
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from api.main import create_app

    application = create_app(settings.model_copy(update={"require_auth": True}))
    with (
        TestClient(application) as client,
        pytest.raises(WebSocketDisconnect) as abgelehnt,
        client.websocket_connect("/api/v1/ws"),
    ):
        pass
    assert abgelehnt.value.code == 1008, "policy violation — nicht ein stiller Abbruch"


# ── Fehlversuche und Rechenzeit (Review P1-7) ─────────────────────────────────


def test_the_throttle_only_bites_after_a_few_typos() -> None:
    """**Wer sein eigenes Passwort vertippt, soll nicht ausgesperrt werden.**

    Fünf Versuche kosten nichts. Danach wächst die Antwortzeit, gedeckelt auf eine Minute:
    das drückt das Durchprobieren auf einen Versuch je Minute, ohne aus einem Tippfehler
    eine Aussperrung zu machen — einen „Passwort vergessen"-Weg gibt es hier bewusst nicht
    (ADR-0013).
    """
    from auth.service import THROTTLE_FREE_ATTEMPTS, THROTTLE_MAX_S, LoginThrottle
    from core.clock import FrozenClock

    drossel = LoginThrottle(FrozenClock(NOW))

    for _ in range(THROTTLE_FREE_ATTEMPTS):
        assert drossel.delay_for("thomas") == 0.0
        drossel.record_failure("thomas")
    assert drossel.delay_for("thomas") > 0.0

    for _ in range(100):
        drossel.record_failure("thomas")
    assert drossel.delay_for("thomas") == THROTTLE_MAX_S, "gedeckelt, sonst ist es eine Sperre"

    drossel.record_success("thomas")
    assert drossel.delay_for("thomas") == 0.0, "wer hereinkommt, war offenbar der Besitzer"


def test_the_throttle_counts_per_name_not_per_installation() -> None:
    """Ein durchprobierter Name darf nicht die ganze Anlage langsam machen.

    Je Adresse zu zählen wäre hier sinnlos: hinter dem Router haben alle Geräte dieselbe.
    """
    from auth.service import THROTTLE_FREE_ATTEMPTS, LoginThrottle
    from core.clock import FrozenClock

    drossel = LoginThrottle(FrozenClock(NOW))
    for _ in range(THROTTLE_FREE_ATTEMPTS + 3):
        drossel.record_failure("thomas")

    assert drossel.delay_for("thomas") > 0.0
    assert drossel.delay_for("gast") == 0.0
    assert drossel.delay_for("THOMAS") > 0.0, "derselbe Name, gross geschrieben"


async def test_hashing_a_password_does_not_block_the_event_loop() -> None:
    """**Die Rundenzahl, die das Passwort schützt, war der Hebel eines Angreifers.**

    600 000 Runden PBKDF2 kosten je Hash 57 ms im Container und 0,3–0,5 s auf einem
    Raspberry Pi (gemessen, ADR-0013). Synchron gerechnet stand diese Zeit im Anfragepfad,
    und asyncio ist einthreadig: solange sie lief, lief kein Automationszyklus, keine
    Telemetrie-Annahme, keine Alarmprüfung. `/auth/login` ist ohne Anmeldung erreichbar.

    Der Test misst nicht die Dauer — das wäre eine Zusicherung über die Maschine, auf der
    er läuft. Er prüft, dass **nebenher etwas anderes drankommt**: bei einer synchronen
    Rechnung ist der Zähler danach 0.
    """
    import asyncio

    from core.secrets import hash_password_async

    weiter = 0

    async def daneben() -> None:
        nonlocal weiter
        while True:
            await asyncio.sleep(0)
            weiter += 1

    nebenher = asyncio.create_task(daneben())
    try:
        await hash_password_async(GUT)
    finally:
        nebenher.cancel()
        with pytest.raises(asyncio.CancelledError):
            await nebenher

    assert weiter > 0, "der Loop stand still, solange gehasht wurde"


# ── Nachschlagbarer Sitzungs-Hash (Review P1-6) ───────────────────────────────


async def test_a_session_hash_is_looked_up_not_searched(session: AsyncSession) -> None:
    """**Ein gesalzener Hash ist nicht nachschlagbar.**

    Der Sitzungs-Hash war gesalzen, also musste `resolve` alle nicht abgelaufenen Sitzungen
    laden und jede einzeln nachrechnen — bei **jeder** Anfrage mit Cookie. Der Index
    `ix_app_session_token` bestand dabei schon und konnte nie benutzt werden; sein Docstring
    behauptete das Gegenteil.

    Warum das Salz hier weg darf: das Token ist `secrets.token_urlsafe(32)`, also 256 Bit
    Zufall. Genau dieses Argument steht seit ADR-0008 im Modul, dort als Begründung dafür,
    dass ein Token keinen langsamen Hash braucht. Wer die Datenbank liest, kann sich
    weiterhin nicht anmelden — dafür müsste er ein SHA-256 umkehren.
    """
    from core.secrets import lookup_hash

    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    angemeldet = await login(session, name="thomas", password=GUT, now=NOW)
    await session.flush()

    gefunden = await session.scalar(
        select(Session).where(Session.token_hash == lookup_hash(angemeldet.token))
    )
    assert gefunden is not None, "die Zeile muss ueber den Hash direkt zu finden sein"
    assert lookup_hash(angemeldet.token) == lookup_hash(angemeldet.token), "deterministisch"


async def test_an_old_salted_session_keeps_working_and_is_rewritten(
    session: AsyncSession,
) -> None:
    """**Eine Umstellung der Speicherform darf niemanden aussperren.**

    Sitzungen aus der Zeit davor tragen die alte, gesalzene Form. Sie werden weiterhin
    gefunden — ueber einen Scan, aber nur ueber die verbliebenen alten Zeilen — und dabei
    umgeschrieben. Nach der Sitzungsdauer gibt es keine mehr.
    """
    from core.secrets import hash_token, is_salted, lookup_hash, new_token

    user = await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    token = new_token()
    alt = Session(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=NOW + SESSION_LIFETIME,
        last_seen_at=NOW,
    )
    session.add(alt)
    await session.flush()
    assert is_salted(alt.token_hash)

    gefunden = await resolve(session, token=token, now=NOW)
    assert gefunden is not None and gefunden.id == user.id
    assert alt.token_hash == lookup_hash(token), "beim Gebrauch umgeschrieben"


async def test_reading_does_not_write_on_every_request(session: AsyncSession) -> None:
    """**Jede Leseanfrage war eine Schreibtransaktion.**

    `resolve` setzte `last_seen_at` bei jedem Aufruf, und die Middleware committete danach.
    Beim Dashboard, das im Sekundentakt fragt, war das ein `UPDATE` je Sekunde je offenem
    Browser-Tab — fuer einen reinen Lesezugriff.

    `last_seen_at` beantwortet „von diesem Geraet wurde vor zwei Wochen zuletzt
    zugegriffen". Eine Minute Aufloesung genuegt dafuer.
    """
    from auth.service import LAST_SEEN_RESOLUTION_S

    await create_user(session, name="thomas", password=GUT, role=Role.OWNER, now=NOW)
    angemeldet = await login(session, name="thomas", password=GUT, now=NOW)
    await session.flush()
    zeile = await session.scalar(select(Session).where(Session.user_id == angemeldet.user.id))
    assert zeile is not None

    gleich_danach = NOW + timedelta(seconds=1)
    await resolve(session, token=angemeldet.token, now=gleich_danach)
    assert zeile.last_seen_at == NOW, "eine Sekunde spaeter ist kein Schreibgrund"

    spaeter = NOW + timedelta(seconds=LAST_SEEN_RESOLUTION_S + 1)
    await resolve(session, token=angemeldet.token, now=spaeter)
    assert zeile.last_seen_at == spaeter, "eine Minute spaeter schon"


# ── Erzwungener Passwortwechsel (WP-124) ──────────────────────────────────────
#
# Der Zugang, den `scripts/install.sh` anlegt, hat sein Passwort im Klartext in der `.env`
# und im Installationsprotokoll stehen. Er ist ein **Einmalschlüssel**, und der Unterschied
# zu einem Passwort verschwindet, sobald niemand ihn wechseln muss.


async def test_a_freshly_installed_owner_may_only_change_the_password(
    settings: Settings, database: Database, committed_session: AsyncSession
) -> None:
    """**Die Sperre sitzt in der API, nicht im Bildschirm.**

    Ein Wechsel, den nur die Oberfläche verlangt, ist mit einem `curl` erledigt — und dann
    bleibt der Einmalschlüssel ein Dauerpasswort, während alles danach aussieht, als sei er
    gewechselt worden.
    """
    await create_user(
        committed_session,
        name="admin",
        password=GUT,
        role=Role.OWNER,
        now=NOW,
        must_change_password=True,
    )
    await committed_session.commit()

    client = await guarded_client(settings, database)
    angemeldet = await client.post("/api/v1/auth/login", json={"name": "admin", "password": GUT})
    assert angemeldet.status_code == 200, angemeldet.text

    gesperrt = await client.get("/api/v1/grows")
    assert gesperrt.status_code == 403, "die Anlage darf noch nichts beantworten"

    erlaubt = await client.get("/api/v1/auth/status")
    assert erlaubt.status_code == 200
    assert erlaubt.json()["must_change_password"] is True

    gewechselt = await client.post(
        "/api/v1/auth/password", json={"current": GUT, "new": "ein-anderes-langes-passwort"}
    )
    assert gewechselt.status_code == 200, gewechselt.text

    # Der Wechsel zieht alle Sitzungen zurück — auch die eigene, absichtlich.
    neu = await client.post(
        "/api/v1/auth/login", json={"name": "admin", "password": "ein-anderes-langes-passwort"}
    )
    assert neu.status_code == 200, neu.text
    assert (await client.get("/api/v1/auth/status")).json()["must_change_password"] is False
    assert (await client.get("/api/v1/grows")).status_code == 200, "jetzt ist die Anlage offen"


async def test_the_same_password_again_does_not_count_as_a_change(
    committed_session: AsyncSession,
) -> None:
    """Sonst wäre der Zwang mit einem Klick erledigt, ohne dass sich etwas geändert hätte."""
    user = await create_user(
        committed_session,
        name="admin",
        password=GUT,
        role=Role.OWNER,
        now=NOW,
        must_change_password=True,
    )

    with pytest.raises(ValidationError):
        await change_password(committed_session, user=user, current=GUT, new=GUT)

    assert user.must_change_password is True, "der Zwang bleibt bestehen"
