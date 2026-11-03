"""ORM-Modelle für Automation, Audit Log und Alerts (Spec §18, §38, §55, §56)."""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import HasMetadata, JsonDict, Timestamped, UUIDPrimaryKey


class Priority(enum.StrEnum):
    """Priorität einer Regel (Spec §18). Bei Konflikt auf einem Gerät gewinnt die
    höhere Priorität."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class Automation(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Eine deterministische Regel (Spec §18).

    Trigger, Conditions, Action und Constraints liegen als JSON: die Regelsprache
    entwickelt sich weiter (§17 einfach, später mit Trends), und Regeln sollen sich
    exportieren und in Profile packen lassen, ohne Migration.

    Die Regel wird **nie** direkt auf ein Gerät angewendet — sie erzeugt einen
    Vorschlag, den das Actuation Gateway hinter der Safety Policy Engine ausführt
    (ADR-0004).
    """

    __tablename__ = "automation"
    __table_args__ = (
        CheckConstraint("cooldown_s >= 0", name="cooldown_non_negative"),
        Index("ix_automation_grow_enabled", "grow_id", "enabled"),
    )

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)

    trigger: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """z. B. `{"sensor_type": "humidity", "above": 62}` (Spec §18)."""

    conditions: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """z. B. `{"phase": "flowering", "lights": "off"}` (Spec §17, §18)."""

    action: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """z. B. `{"device": "exhaust-main", "output": 70}` oder relativ `{"delta": 10}`."""

    constraints: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)

    hysteresis: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Getrennte Ein-/Ausschaltschwellen, z. B. `{"on_below": 52, "off_above": 57}`.
    Für Schaltgeräte Pflicht — eine einzige Schwelle lässt das Gerät flattern
    (Spec §19)."""

    cooldown_s: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    priority: Mapped[Priority] = mapped_column(
        Enum(Priority, name="automation_priority"), default=Priority.NORMAL, nullable=False
    )

    controller_state: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Zustand eines stetigen Reglers (Spec §20): Integrator, letzter Messwert,
    verstrichene Zeit. Struktur in `automation.pid.PidState`.

    Muss persistent sein: ohne den Integrator fängt ein PID-Regler nach jedem
    Neustart bei null an und der Ausgang springt — genau das, was ein Integralanteil
    verhindern soll. Als JSON, damit ein zweiter Reglertyp keine Migration braucht.
    """

    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    trigger_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ActorType(enum.StrEnum):
    """WHO aus Spec §56.

    **Der Simulationsmodus (WP-474b) steht bewusst *nicht* hier.** Seine Ergebnisse sind
    keine Vorgänge, sondern Hypothesen („das wäre passiert") und liegen in einer eigenen
    Tabelle (`SimulatedAction`, weiter unten) — die Begründung steht dort.
    """

    USER = "user"
    AUTOMATION = "automation"
    AI = "ai"
    SYSTEM = "system"
    AGENT = "agent"
    """Ein externer KI-Agent über MCP (ADR-0037). `actor_id` ist `mcp:<Token-Name>`."""


class SubjectType(enum.StrEnum):
    """WHAT aus Spec §56."""

    DEVICE = "device"
    CONFIGURATION = "configuration"
    TARGET = "target"
    AUTOMATION = "automation"
    GROW = "grow"
    SENSOR = "sensor"


class ActionOutcome(enum.StrEnum):
    APPLIED = "applied"
    CLAMPED = "clamped"
    """Die Safety Policy hat den Wert begrenzt, aber die Aktion zugelassen."""

    BLOCKED = "blocked"
    """Die Safety Policy hat die Aktion abgelehnt (Spec §34)."""

    FAILED = "failed"
    PENDING_APPROVAL = "pending_approval"
    """Autonomie-Level 3: wartet auf Approve/Reject (Spec §3)."""

    REJECTED = "rejected"


class AuditEntry(Base, UUIDPrimaryKey):
    """Audit Log und Explainability in einer Tabelle (Spec §2, §51, §56).

    Spec §56 verlangt WHO, WHAT, WHEN, WHY für jede Änderung — "nichts darf
    stillschweigend passieren". Spec §2 verlangt zusätzlich die Zahlen, die zur
    Entscheidung geführt haben, und Spec §51 die gemessene Wirkung danach.

    Deshalb ein Eintrag mit drei Teilen:
    * Entscheidung: Auslöser, Grund, Confidence, Prognose
    * Ausführung: vorher/nachher, Ergebnis
    * Wirkung: Messwerte nach Ablauf des Bewertungsfensters (nachträglich gefüllt)
    """

    __tablename__ = "audit_entry"
    __table_args__ = (
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_in_range",
        ),
        Index("ix_audit_entry_time", "occurred_at"),
        Index("ix_audit_entry_grow_time", "grow_id", "occurred_at"),
        Index("ix_audit_entry_subject", "subject_type", "subject_id", "occurred_at"),
    )

    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # ── WHO ────────────────────────────────────────────────────────────────────
    actor_type: Mapped[ActorType] = mapped_column(
        Enum(ActorType, name="actor_type"), nullable=False
    )
    actor_id: Mapped[str | None] = mapped_column(String(120), default=None)
    """Benutzername, Automations-ID oder Name des AI-Moduls."""

    # ── WHAT ───────────────────────────────────────────────────────────────────
    subject_type: Mapped[SubjectType] = mapped_column(
        Enum(SubjectType, name="subject_type"), nullable=False
    )
    subject_id: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    """Was getan wurde, z. B. `set_output`, `enable`, `change_target`."""

    grow_id: Mapped[str | None] = mapped_column(String(36), default=None)

    value_before: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    value_after: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    outcome: Mapped[ActionOutcome] = mapped_column(
        Enum(ActionOutcome, name="action_outcome"),
        default=ActionOutcome.APPLIED,
        nullable=False,
    )

    # ── WHY (Spec §2) ──────────────────────────────────────────────────────────
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    """Klartext-Begründung. Pflichtfeld: eine Änderung ohne Grund ist nicht
    erklärbar und damit nicht erlaubt."""

    automation_name: Mapped[str | None] = mapped_column(String(120), default=None)
    confidence: Mapped[float | None] = mapped_column(Float, default=None)
    observations: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Messwerte zum Entscheidungszeitpunkt, z. B.
    `{"rh": 62.4, "target_rh": 58, "rate_per_10min": 1.8}`."""

    prediction: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Prognose, die die Entscheidung getragen hat, z. B. `{"rh_in_30min": 66.1}`."""

    blocked_reason: Mapped[str | None] = mapped_column(Text, default=None)
    """Warum die Safety Policy blockiert oder begrenzt hat. Blockierte Aktionen
    werden protokolliert, nie still verworfen (Spec §34)."""

    correlation_id: Mapped[str | None] = mapped_column(String(64), default=None)

    # ── Wiederholung (WP-042) ──────────────────────────────────────────────────
    repeat_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    """Wie oft dieselbe Aktion unmittelbar hintereinander gewünscht wurde.

    Vorher stand jede Wiederholung als eigene Zeile: gemessen 108 identische
    `CLAMPED`-Einträge in 20 Minuten, weil eine Regel 100 % wollte und die Grenze
    85 % erlaubte. Das begräbt die Einträge, die etwas sagen.

    `1` heisst: einmal, keine Wiederholung. Wie `Alert.duration_s` beschreibt dieses
    Feld das **Ausmass** eines anhaltenden Zustands, nicht ein zweites Ereignis.
    """

    last_repeated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Wann die letzte Wiederholung war. `None`, solange es keine gab.

    `occurred_at` bleibt der Zeitpunkt der **ersten** — und damit der Zeitpunkt, an dem
    sich wirklich etwas geändert hat. Die Wirkungsmessung (§51) rechnet ab dort, und
    das ist richtig: die Wiederholungen haben nichts bewegt.
    """

    # ── Wirkung (Spec §51) ─────────────────────────────────────────────────────
    effect_window_s: Mapped[int | None] = mapped_column(Integer, default=None)
    effect: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Gemessene Wirkung nach dem Fenster, z. B.
    `{"rh_before": 63.1, "rh_after": 59.8, "delta": -3.3}`."""

    effectiveness: Mapped[str | None] = mapped_column(String(24), default=None)
    """Bewertung: `high`, `medium`, `low`, `none`, `adverse` (Spec §51)."""


class Severity(enum.StrEnum):
    """Spec §38."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Alert(Base, UUIDPrimaryKey, Timestamped):
    """Eine Benachrichtigung (Spec §38).

    `duration_s` hält fest, wie lange die Bedingung bereits anlag — eine kurze
    Spitze ist kein Alarm, acht Minuten über dem Limit schon.
    """

    __tablename__ = "alert"
    __table_args__ = (
        Index("ix_alert_grow_severity_time", "grow_id", "severity", "raised_at"),
        Index("ix_alert_open", "resolved_at"),
    )

    grow_id: Mapped[str | None] = mapped_column(String(36), default=None)
    severity: Mapped[Severity] = mapped_column(
        Enum(Severity, name="alert_severity"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    """Stabiler Bezeichner wie `canopy_temperature_high` — Clients reagieren darauf,
    nicht auf den Meldungstext."""

    message: Mapped[str] = mapped_column(Text, nullable=False)
    subject_type: Mapped[str | None] = mapped_column(String(40), default=None)
    subject_id: Mapped[str | None] = mapped_column(String(120), default=None)

    value: Mapped[float | None] = mapped_column(Float, default=None)
    limit_value: Mapped[float | None] = mapped_column(Float, default=None)
    duration_s: Mapped[int | None] = mapped_column(Integer, default=None)

    raised_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    notified_channels: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Welcher Kanal wann zugestellt hat — damit ein Ausfall der Zustellung sichtbar
    ist und nicht als "kein Alarm" durchgeht."""

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None


class OutputHold(Base, UUIDPrimaryKey, Timestamped):
    """Befristete Reservierung eines Geräteausgangs (WP-374a/c).

    Eine Aktion mit `duration_s` von einem Menschen oder der KI ist **befristet**: bis
    `until` gehört der Ausgang ihr. In dieser Zeit schalten Regeln das Gerät nicht (sonst
    überschreibt der nächste Regelzyklus die Aktion), und danach stellt der Scheduler den
    Ausgang auf `restore_output` zurück — den Wert, den er vor der ersten Befristung hatte.

    Höchstens eine Zeile je Gerät (`device_id` ist eindeutig): eine neue befristete Aktion
    ersetzt die laufende und behält deren `restore_output`, damit „zurückstellen“ immer
    „auf den Zustand vor dem Eingriff“ heisst und nicht auf den vorigen Eingriff.

    **`quantity` grenzt die Reservierung auf ihre eigene Messgrösse ein (WP-472).** Der
    Vorfall, der das zeigte: eine Feuchte-Empfehlung reservierte die Abluft für eine Stunde;
    kurz danach kippte die Temperatur 4 K unter ihr Ziel, und der Temperatur-PID desselben
    Geräts wurde eine Stunde lang mit „blockiert (output_hold)“ abgewiesen — obwohl er mit
    der Feuchte-Empfehlung, die die Sperre gesetzt hatte, nichts zu tun hatte. Der
    ursprüngliche Zweck (siehe oben, WP-374c) war, dass **dieselbe** Regelschleife die
    eigene befristete Entscheidung nicht sofort wieder rückgängig macht — nicht, dass eine
    fachlich fremde Messgrösse mitgesperrt wird, nur weil sie zufällig dasselbe Gerät
    benutzt. `None` (unbekannte Herkunft, z. B. eine manuelle Aktion ohne Messgrösse) sperrt
    weiterhin **alles** — die alte, vorsichtigere Regel gilt, wo die Herkunft nicht bekannt
    ist."""

    __tablename__ = "output_hold"

    device_id: Mapped[str] = mapped_column(
        ForeignKey("device.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None, index=True
    )
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    restore_output: Mapped[float] = mapped_column(Float, nullable=False)
    actor: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(120), default=None)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[str | None] = mapped_column(String(40), default=None)


class SimulatedAction(Base, UUIDPrimaryKey):
    """Was die Klima-Automatik getan **hätte** — Simulationsmodus (WP-474b).

    Der Betreiber will sehen, wie unser Regelsatz entscheiden würde, während die Anlage
    noch von einem Referenzgerät (AC Infinity) gefahren wird. `automation.backtest`
    rechnet das aus echten Messwerten aus, `automation.simulation` legt das Ergebnis
    hier ab. Es gibt von hier **keinen** Weg zur Hardware — kein Gateway, keine Safety
    Policy, kein Treiber ist beteiligt.

    ## Warum eine eigene Tabelle und kein `AuditEntry` mit neuem `ActorType`

    Der erste Entwurf war ein `ActorType.SIMULATION` im Audit Log — die Timeline liest
    ohnehin von dort (ARCHITECTURE.md), das hätte Anzeige und Persistenz gratis gegeben.
    Der Blick auf die **Leser** des Audit Logs hat das widerlegt: `ai/digital_twin.py`
    lernt Gerätewirkungen daraus, `automation/effects.py` misst die Wirkung jeder Aktion
    nach, `analytics/report.py` zählt Aktionen je Akteur in den Grow-Report, und
    `alerts/engine.py` zählt Schaltvorgänge je Gerät. Jede dieser Stellen müsste den
    neuen Akteur kennen und ausschliessen — und jede künftige auch. Ein Leser, der es
    vergisst, rechnet stillschweigend mit Vorgängen, die nie stattgefunden haben.

    **Dieselbe Entscheidung hat das Projekt schon einmal getroffen** (ADR-0019,
    `ImageObservation` statt `Insight`): „einer Modellaussage die Genauigkeit einer
    Messung zu leihen" ist genau der Fehler, den eine gemeinsame Tabelle erzwingt. Hier
    wäre es „einer Hypothese die Verbindlichkeit eines Protokolleintrags leihen".

    Der Preis ist benannt und wird bezahlt: die Timeline muss zwei Quellen mischen
    (`api/v1/events.py`), statt eine zu lesen. Das ist Arbeit an **einer** Stelle,
    sichtbar und mit Test — gegenüber einer Ausschlussbedingung, die an fünf Stellen
    richtig sein muss und an der sechsten, künftigen, fehlt.

    ## Was hier *nicht* steht

    Nur tatsächliche Änderungen, nicht jeder Rechenzyklus: `RuleEngine.evaluate_rules`
    verwirft Vorschläge, die den geltenden Ausgang nur bestätigen (`asserted_only`), und
    genauso zählt die Wiedergabe. Sonst stünden hier alle zehn Sekunden „Abluft bleibt
    auf 40 %", und die echte Aussage ginge darin unter.
    """

    __tablename__ = "simulated_action"
    __table_args__ = (Index("ix_simulated_action_grow_time", "grow_id", "occurred_at"),)

    grow_id: Mapped[str] = mapped_column(ForeignKey("grow.id", ondelete="CASCADE"), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    """Der Zeitpunkt des Messwerts, auf dem die Entscheidung beruht — **nicht** der
    Zeitpunkt der Rechnung. Der Simulationslauf holt Messwerte nach; stünde hier seine
    eigene Uhr, läge jede Entscheidung um bis zu ein Laufintervall daneben."""

    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    """Ohne Fremdschlüssel, wie `DeviceOutput` (WP-446): ein gelöschtes Gerät soll die
    Aufzeichnung nicht mitreissen — sie erklärt einen vergangenen Verlauf."""

    device_name: Mapped[str] = mapped_column(String(120), nullable=False)
    """Mitgeschrieben, nicht nachgeschlagen — aus demselben Grund wie oben: nach einer
    Umbenennung soll die alte Zeile zeigen, was damals dort stand."""

    from_output: Mapped[float] = mapped_column(Float, nullable=False)
    output: Mapped[float] = mapped_column(Float, nullable=False)
    power: Mapped[bool] = mapped_column(nullable=False)

    automation_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    """Die Begründung der Regel, wörtlich wie im Audit Log (Spec §2) — inklusive der
    P-/I-/D-Anteile bei einem Regler. Ohne sie wäre die Zeile eine Behauptung."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    """Wann der Simulationslauf das ausgerechnet hat. Neben `occurred_at`, weil die
    beiden auseinanderliegen und die Differenz die Frage „warum sehe ich das erst jetzt?"
    beantwortet."""
