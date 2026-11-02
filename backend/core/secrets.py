"""Erzeugen und Prüfen von Geheimnissen (Spec §58).

Klein und eigenständig, weil es an zwei Stellen gebraucht wird — Node-Tokens jetzt,
Benutzerpasswörter später (WP-031) — und weil eine Verwechslung der beiden Fälle
teuer ist. Die Begründung für die Wahl des Verfahrens steht in ADR-0008.

**Für Benutzerpasswörter ist das hier nicht geeignet.** Ein Passwort wird von einem
Menschen gewählt, hat wenige Bit Entropie und braucht darum einen absichtlich langsamen
Hash (argon2, bcrypt). Ein Node-Token ist ein Zufallswert mit 256 Bit — da gibt es
nichts zu erraten, und ein langsamer Hash würde nur den Ingest-Pfad bremsen, den ein
Node im Sekundentakt benutzt.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets

TOKEN_BYTES = 32
"""Länge des Zufallsanteils. 32 Byte sind 256 Bit — nicht erratbar, und als
URL-sichere Zeichenkette noch handhabbar (43 Zeichen)."""

SALT_BYTES = 16
_ALGORITHM = "sha256"
_SEPARATOR = "$"


def new_token() -> str:
    """Ein neues Geheimnis im Klartext.

    `secrets.token_urlsafe` und nicht `random`: Letzteres ist vorhersagbar, sobald man
    genug Ausgaben gesehen hat, und der Unterschied ist an der Zeichenkette nicht zu
    erkennen.
    """
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """Speicherform: `sha256$<salt>$<hash>`.

    Salt je Token, obwohl bei 256 Bit Entropie keine zwei Tokens gleich sind: es hält
    die Speicherform gleich zu der, die Benutzerpasswörter später brauchen, und
    kostet nichts. Das Verfahren steht **im Wert**, damit ein Wechsel möglich ist,
    ohne alle Tokens zu entwerten.
    """
    salt = secrets.token_hex(SALT_BYTES)
    digest = _digest(token, salt)
    return f"{_ALGORITHM}{_SEPARATOR}{salt}{_SEPARATOR}{digest}"


def verify_token(token: str, stored: str | None) -> bool:
    """Prüft ein Geheimnis gegen die Speicherform.

    `False` bei allem, was nicht passt — auch bei `None` und bei unlesbarer Speicherform.
    Ein Fehler beim Lesen des Hashes darf nie zu „stimmt" führen.

    `hmac.compare_digest` und nicht `==`: ein Vergleich, der beim ersten falschen
    Zeichen abbricht, verrät über die Laufzeit, wie viele Zeichen stimmten.
    """
    if not token or not stored:
        return False
    parts = stored.split(_SEPARATOR)
    if len(parts) != 3:
        return False
    algorithm, salt, expected = parts
    if algorithm != _ALGORITHM:
        return False
    return hmac.compare_digest(_digest(token, salt), expected)


def _digest(token: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}{token}".encode()).hexdigest()


# ── Benutzerpasswörter (ADR-0013, Spec §57, §58) ─────────────────────────────

PASSWORD_ALGORITHM = "pbkdf2_sha256"
PASSWORD_ROUNDS = 600_000
"""Rundenzahl für PBKDF2-HMAC-SHA256 (ADR-0013).

Die Zahl, die OWASP nennt. **Gemessen** im Container dieses Projekts: 57 ms; auf einem
Raspberry Pi ist mit dem Fünf- bis Achtfachen zu rechnen, also 0,3–0,5 s je Anmeldung.

Sie steht **im gespeicherten Wert** und lässt sich darum erhöhen, ohne bestehende
Passwörter zu entwerten — `needs_rehash` sagt, welche beim nächsten erfolgreichen Login neu
zu hashen sind.
"""

MIN_PASSWORD_LENGTH = 10
"""Untergrenze für die Länge.

Zehn Zeichen, keine Zeichenklassen-Regeln. „Mindestens ein Sonderzeichen" erzeugt
`Passwort1!` — eine Regel, die zu vorhersagbaren Passwörtern führt, macht die Sache
schlechter und fühlt sich sicherer an. Länge ist die Größe, die zählt.
"""


def hash_password(password: str) -> str:
    """Speicherform: `pbkdf2_sha256$<runden>$<salt>$<hash>`.

    **Nicht `hash_token`.** Ein Passwort wird von einem Menschen gewählt, hat wenige Bit
    Entropie und braucht darum einen absichtlich langsamen Hash; ein Node-Token hat 256 Bit
    Zufall und braucht das nicht (ADR-0008, ADR-0013). Die beiden Fälle zu verwechseln ist
    teuer und fällt nicht auf: die Zeichenketten sehen ähnlich aus.
    """
    salt = secrets.token_hex(SALT_BYTES)
    digest = _password_digest(password, salt, PASSWORD_ROUNDS)
    return (
        f"{PASSWORD_ALGORITHM}{_SEPARATOR}{PASSWORD_ROUNDS}{_SEPARATOR}{salt}{_SEPARATOR}{digest}"
    )


def verify_password(password: str, stored: str | None) -> bool:
    """Prüft ein Passwort gegen die Speicherform.

    `False` bei allem, was nicht passt — auch bei `None`, bei unlesbarer Speicherform und bei
    einem unbekannten Verfahren. Ein Fehler beim Lesen darf nie zu „stimmt" führen.

    **Die Rundenzahl kommt aus dem Wert**, nicht aus der Konstante: sonst würde ein Erhöhen
    der Konstante alle bestehenden Passwörter ungültig machen.
    """
    parsed = _parse_password(stored)
    if parsed is None:
        return False
    rounds, salt, expected = parsed
    return hmac.compare_digest(_password_digest(password, salt, rounds), expected)


def needs_rehash(stored: str | None) -> bool:
    """Ob dieses Passwort mit weniger Runden gehasht wurde als heute vorgesehen.

    Gebraucht beim Login: wer sich erfolgreich anmeldet, hat sein Passwort im Klartext
    geliefert — der einzige Moment, in dem es sich mit neuen Parametern neu hashen lässt.
    """
    parsed = _parse_password(stored)
    if parsed is None:
        return True
    return parsed[0] < PASSWORD_ROUNDS


def _parse_password(stored: str | None) -> tuple[int, str, str] | None:
    if not stored:
        return None
    parts = stored.split(_SEPARATOR)
    if len(parts) != 4 or parts[0] != PASSWORD_ALGORITHM:
        return None
    try:
        rounds = int(parts[1])
    except ValueError:
        return None
    if rounds <= 0:
        return None
    return rounds, parts[2], parts[3]


def _password_digest(password: str, salt: str, rounds: int) -> str:
    return hashlib.pbkdf2_hmac(_ALGORITHM, password.encode(), salt.encode(), rounds).hex()


# ── Passwörter ausserhalb des Event-Loops (Review P1-7) ───────────────────────


async def hash_password_async(password: str) -> str:
    """`hash_password` in einem Arbeitsthread.

    **Die Rundenzahl, die das Passwort schützt, ist sonst der Hebel eines Angreifers.**
    `hashlib.pbkdf2_hmac` rechnet 600 000 Runden am Stück; der Docstring von
    `PASSWORD_ROUNDS` nennt die gemessenen Kosten selbst: 57 ms im Container, „auf einem
    Raspberry Pi ist mit dem Fünf- bis Achtfachen zu rechnen, also 0,3–0,5 s je Anmeldung".

    asyncio ist einthreadig. Diese halbe Sekunde stand vorher **im Anfragepfad**, und
    solange sie lief, lief nichts anderes: kein Automationszyklus, keine Annahme von
    Telemetrie, keine Alarmprüfung. `/auth/login` ist ohne Anmeldung erreichbar — zehn
    Versuche pro Sekunde von einem einzigen Client genügten, um die Regelung einer
    laufenden Anlage anzuhalten. Bei einem System, das Lampen, Heizung und Pumpen schaltet,
    ist ein stehender Regelkreis kein Verfügbarkeitsproblem, sondern ein Sachschaden.

    Das Muster ist im Projekt vorhanden (`core/encryption.py`) und hier dasselbe: die
    Rechnung wandert in einen Thread, der Loop bleibt frei. **Der Preis ist eine Grenze in
    die andere Richtung** — der Thread-Pool ist endlich, und vier gleichzeitige Hashes
    sättigen vier Kerne. Dagegen hilft kein Thread, sondern die Fehlversuchszählung in
    `auth.service.LoginThrottle`.
    """
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, stored: str | None) -> bool:
    """`verify_password` in einem Arbeitsthread — aus demselben Grund wie oben.

    Die **Prüfung** ist der Aufruf, der zählt: sie steht am offenen Anmelde-Endpunkt, das
    Hashen nur hinter einer bestehenden Anmeldung.
    """
    return await asyncio.to_thread(verify_password, password, stored)


# ── Nachschlagbare Geheimnisse (Review P1-6) ──────────────────────────────────

LOOKUP_ALGORITHM = "sha256d"
"""Speicherform für Geheimnisse, die **gesucht** werden müssen: `sha256d$<hash>`.

Das `d` steht für deterministisch — kein Salz, und das ist hier kein Versehen.

**Warum ohne Salz.** Ein Salz schützt gegen vorberechnete Tabellen und gegen das
Wiedererkennen gleicher Eingaben. Beides setzt voraus, dass die Eingabe erratbar ist. Ein
Sitzungstoken ist `secrets.token_urlsafe(32)`, also 256 Bit Zufall — es gibt nichts zu
erraten und keine zwei gleichen. Genau dieses Argument steht seit ADR-0008 in diesem
Modul, dort als Begründung dafür, dass ein Token **keinen langsamen** Hash braucht. Es
trägt genauso für das Salz.

**Warum es sein muss.** Ein gesalzener Hash ist nicht nachschlagbar: zu einem gegebenen
Token lässt sich die Zeile nur finden, indem man **jede** Zeile einzeln nachrechnet. Genau
das tat `auth.service.resolve` — bei jeder Anfrage, die ein Cookie trägt. Der Index
`ix_app_session_token` war dabei nie benutzbar; sein eigener Docstring behauptete das
Gegenteil („sie muss ein indizierter Zugriff sein"). Ein Index, der nur Schreibaufwand
kostet, ist schlimmer als keiner.

**Was sich nicht ändert.** Wer die Datenbank liest, kann sich damit nicht anmelden — dafür
müsste er das Urbild eines SHA-256 über 256 Bit Zufall finden. Das ist der Schutz, um den
es ging, und er hing nie am Salz.

Für **Passwörter** gilt das alles nicht: sie werden von Menschen gewählt, haben wenige Bit
Entropie und brauchen Salz **und** einen langsamen Hash. Dafür ist `hash_password` da, und
die beiden Fälle zu verwechseln ist teuer.
"""


def lookup_hash(token: str) -> str:
    """Speicherform eines nachschlagbaren Geheimnisses."""
    return f"{LOOKUP_ALGORITHM}{_SEPARATOR}{hashlib.sha256(token.encode()).hexdigest()}"


def is_salted(stored: str | None) -> bool:
    """Ob dieser Wert noch die alte, gesalzene Form hat.

    Gebraucht für den Übergang: bestehende Sitzungen sollen nicht ungültig werden, nur weil
    die Speicherform sich ändert. Sie werden beim nächsten Gebrauch umgeschrieben und sind
    spätestens nach der Sitzungsdauer verschwunden.
    """
    return bool(stored) and stored is not None and stored.startswith(f"{_ALGORITHM}{_SEPARATOR}")
