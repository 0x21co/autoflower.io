"""Benutzer und Sitzungen (Spec §57, §58, ADR-0013, WP-031a).

**Zwei Tabellen, und die zweite ist eine Entscheidung.** Eine Sitzung könnte ein JWT sein und
gar nicht in der Datenbank stehen. Sie steht hier, weil „abmelden" sofort wirken muss: bei
einer Anlage, die Lampen und Pumpen schaltet, ist ein Token, der noch acht Stunden gilt, kein
Detail. Die Begründung im Ganzen steht in ADR-0013.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import Timestamped, UUIDPrimaryKey


class Role(enum.StrEnum):
    """Die vier Rollen aus §57, in der Reihenfolge ihrer Rechte.

    §57 nennt sie ohne Beschreibung, also steht hier, was dieses Projekt darunter versteht:

    * `viewer` — sehen. Kein Schaltvorgang, keine Änderung.
    * `operator` — bedienen: Geräte schalten, Notizen und Bilder anlegen, Empfehlungen
      annehmen. Der Alltag am Zelt.
    * `admin` — einrichten: Sensoren, Geräte, Regeln, Sicherheitsgrenzen, Autonomie-Level.
    * `owner` — dazu die Benutzerverwaltung. Es gibt immer mindestens einen.

    **Die Grenze zwischen `operator` und `admin` ist die wichtigste**: wer Geräte schalten
    darf, darf nicht die Grenzen verschieben, innerhalb derer geschaltet wird (§34). Sonst ist
    die Sicherheitsgrenze eine Bitte.
    """

    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"
    OWNER = "owner"


ROLE_ORDER: dict[Role, int] = {
    Role.VIEWER: 0,
    Role.OPERATOR: 1,
    Role.ADMIN: 2,
    Role.OWNER: 3,
}
"""Rangfolge. Als eigene Tabelle und nicht als Reihenfolge im Enum, damit ein Vergleich
ausdrücklich dasteht: `ROLE_ORDER[user.role] >= ROLE_ORDER[Role.ADMIN]` liest sich als
Berechtigungsprüfung, `user.role >= Role.ADMIN` liest sich als Zeichenkettenvergleich — und
wäre bei einer StrEnum genau das."""


def may(role: Role, required: Role) -> bool:
    """Ob diese Rolle mindestens so viel darf wie die verlangte."""
    return ROLE_ORDER[role] >= ROLE_ORDER[required]


class User(Base, UUIDPrimaryKey, Timestamped):
    """Ein lokaler Benutzer.

    Kein E-Mail-Feld, keine Profildaten: die Anlage steht im eigenen Netz (§1), und jedes Feld,
    das personenbezogene Daten aufnimmt, muss später geschützt, exportiert und gelöscht
    werden. Was nicht gebraucht wird, wird nicht gespeichert.
    """

    __tablename__ = "app_user"
    __table_args__ = (Index("ix_app_user_name", "name", unique=True),)

    name: Mapped[str] = mapped_column(String(64), nullable=False)
    """Anmeldename. Eindeutig, klein geschrieben — `Thomas` und `thomas` sind eine Person,
    und zwei Konten mit demselben Namen sind eine Falle."""

    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(Enum(Role, name="user_role"), nullable=False)

    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    """Abgeschaltet statt gelöscht: ein Benutzer steht im Audit Log (§56), und ein Eintrag,
    dessen Urheber verschwunden ist, ist eine Lücke in der Geschichte des Grows (§41)."""

    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    """Ob dieses Passwort gewechselt werden muss, bevor die Anlage benutzbar ist (WP-124).

    Gesetzt fuer den Zugang, den `scripts/install.sh` anlegt. Dessen Passwort steht im
    Klartext im Installationsprotokoll und in der `.env` — es ist ein **Einmalschluessel**,
    kein Passwort, und der Unterschied verschwindet, sobald niemand ihn wechseln muss.

    Ein Kennzeichen am Benutzer und nicht ein Zaehler "erste Anmeldung": ein Owner kann das
    Passwort eines anderen zuruecksetzen, und dann gilt derselbe Zwang noch einmal, ohne
    dass irgendwo etwas mitgezaehlt werden muesste.
    """

    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class Session(Base, UUIDPrimaryKey, Timestamped):
    """Eine angemeldete Sitzung.

    Gespeichert wird **nur der Hash** des Tokens. Wer die Datenbank liest, kann sich damit
    nicht anmelden.

    **Nicht dieselbe Form wie bei den Node-Tokens** — das stand hier, und es war der Anlass
    für einen Fehler (Review P1-6). Node-Tokens werden mit `hash_token` gesalzen
    gespeichert; das geht dort, weil ein Node-Token gegen **eine bekannte Zeile** geprüft
    wird. Ein Sitzungstoken muss seine Zeile erst **finden**, und ein gesalzener Hash ist
    nicht nachschlagbar. Darum `lookup_hash` (`sha256d$…`), deterministisch — zulässig, weil
    das Token 256 Bit Zufall trägt. Die Begründung im Ganzen steht bei
    `core.secrets.LOOKUP_ALGORITHM`.
    """

    __tablename__ = "app_session"
    __table_args__ = (
        Index("ix_app_session_user", "user_id", "expires_at"),
        # Der Index für die Prüfung bei **jedem** Aufruf: sie muss ein indizierter Zugriff
        # sein, sonst kostet die Anmeldepflicht bei jeder Abfrage einen Tabellenscan.
        #
        # **Dieser Satz war zwei Monate lang eine Absichtserklärung** (Review P1-6). Der
        # Hash war gesalzen, und ein gesalzener Hash ist nicht nachschlagbar: `resolve`
        # lud alle offenen Sitzungen und rechnete jede einzeln nach. Der Index bestand die
        # ganze Zeit und wurde nie benutzt — er kostete nur Schreibaufwand. Seit die
        # Speicherform deterministisch ist (`core.secrets.lookup_hash`), stimmt der
        # Kommentar.
        Index("ix_app_session_token", "token_hash"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    """Wann diese Sitzung zuletzt benutzt wurde.

    Nicht für eine Statistik, sondern damit jemand eine fremde Sitzung erkennen kann: „von
    diesem Gerät wurde vor zwei Wochen zuletzt zugegriffen" ist die Information, die zählt.
    """


class TokenScope(enum.StrEnum):
    """Was ein API-Token darf — **höchstens** das, was sein Besitzer darf (ADR-0037)."""

    READ = "read"
    """Nur lesen. Der Standard: ein Agent, der nur zusieht, kann nichts verstellen."""

    WRITE = "write"
    """Lesen und schreiben, soweit die Rolle des Besitzers es erlaubt."""


class ApiToken(Base, UUIDPrimaryKey, Timestamped):
    """Ein persönlicher Zugangs-Token für Agenten (MCP) und Skripte (ADR-0037).

    Gespeichert wird **nur der Hash**, in derselben deterministischen Form wie bei Sitzungen
    (`core.secrets.lookup_hash`): ein Token trägt 256 Bit Zufall, und der Aufruf muss die
    Zeile über den Hash finden. **Die Rolle steht nicht hier**, sondern wird bei jedem Aufruf
    aus dem Besitzer gelesen: wer die Rolle verliert oder abgeschaltet wird, verliert damit
    sofort auch seine Tokens, ohne dass jemand sie einzeln widerrufen müsste.
    """

    __tablename__ = "api_token"
    __table_args__ = (
        Index("ix_api_token_hash", "token_hash", unique=True),
        Index("ix_api_token_user", "user_id"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    """Wofür der Token ist („Claude Desktop Laptop“). Steht im Audit Log als `mcp:<name>`."""

    token_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    """Die ersten Zeichen im Klartext, damit sich ein Token in der Liste erkennen lässt. Zu kurz,
    um daraus etwas zu gewinnen."""

    scope: Mapped[TokenScope] = mapped_column(
        Enum(TokenScope, name="token_scope"), default=TokenScope.READ, nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
