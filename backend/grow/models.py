"""ORM-Modelle des Grow-Domänenmodells (Spec §11, §12, §13, §22, §43)."""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base
from core.models import HasMetadata, JsonDict, Timestamped, UUIDPrimaryKey

if TYPE_CHECKING:
    from devices.models import Device
    from sensors.models import Sensor


class GrowStatus(enum.StrEnum):
    PLANNED = "planned"
    ACTIVE = "active"
    COMPLETED = "completed"
    ABORTED = "aborted"


class Grow(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Ein Grow-Durchlauf.

    Ein Grow ist die Klammer um Pflanzen, Zonen, Sensoren, Geräte, Messwerte,
    Events und Automationen (Spec §11). Mehrere Grows sind vergleichbar (§42) und
    können als Experiment markiert werden (§43).
    """

    __tablename__ = "grow"
    __table_args__ = (
        CheckConstraint("plant_count >= 0", name="plant_count_non_negative"),
        CheckConstraint("ended_at IS NULL OR ended_at >= started_at", name="ended_after_started"),
        Index("ix_grow_status_started", "status", "started_at"),
    )

    number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    """Laufende Nummer für die Anzeige — "GROW #001" aus Spec §23."""

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[GrowStatus] = mapped_column(
        Enum(GrowStatus, name="grow_status"), default=GrowStatus.PLANNED, nullable=False
    )

    started_at: Mapped[date] = mapped_column(Date, nullable=False)
    ended_at: Mapped[date | None] = mapped_column(Date, default=None)

    plant_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    genetics: Mapped[str | None] = mapped_column(String(160), default=None)
    """Genetik/Varietät — optional (Spec §11)."""

    medium: Mapped[str | None] = mapped_column(String(80), default=None)
    container_size_l: Mapped[float | None] = mapped_column(Float, default=None)
    notes: Mapped[str | None] = mapped_column(Text, default=None)

    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow_profile.id", ondelete="SET NULL"), default=None
    )
    """Verwendetes Profil. Zielwerte kommen von dort, nie aus dem Code (Spec §12)."""

    autonomy_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    """Autonomie-Level 0-5 (Spec §3). Default 0: nur Monitoring, keine Steuerung."""

    ai_mode_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Ob die Anlage ihre Zielwerte selbst hält (WP-085).

    **Kein sechstes Autonomie-Level.** `autonomy_level` (§3) beantwortet „wieviel darf
    die Anlage selbst tun", dieses Feld „woher kommen die Sollwerte". Beide zusammen:

    | `ai_mode_enabled` | `autonomy_level` | Verhalten |
    |---|---|---|
    | aus | 0–5 | wie ohne den Modus |
    | an | 0–2 | Regeln werden erzeugt und **angezeigt**, nichts geschaltet (Trockenlauf) |
    | an | 3 | jede Aktion braucht Freigabe |
    | an | 4–5 | die Anlage hält die Phase selbst |

    Der Trockenlauf ist Absicht: man will sehen, was die Anlage *täte*, bevor man ihr
    die Geräte gibt (§2, Progressive Autonomy).
    """

    phase_template_id: Mapped[str | None] = mapped_column(
        ForeignKey("phase_template.id", ondelete="SET NULL"), default=None
    )
    """Aus welchem Template die Phasen stammen — Herkunft für die Anzeige.

    `SET NULL`, nicht `CASCADE`: verschwindet das Template, bleibt der Grow mitsamt
    seinen Phasen bestehen. Sie sind Kopien (ADR-0020).
    """

    ai_mode_config: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Einstellungen des Modus — Aufbau in `automation.synthesis.SynthesisConfig`."""

    simulation_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Simulationsmodus: mitrechnen, was die Klima-Automatik täte, ohne zu schalten
    (WP-474b, `automation/simulation.py`).

    **Unabhängig von `ai_mode_enabled`, und das ist der Zweck.** Der Betreiber fährt seine
    Anlage gerade mit einem Referenzgerät (AC Infinity) und will trotzdem sehen, wie unser
    Regelsatz entscheiden würde — beides gleichzeitig geht nur, wenn der Schalter ein
    eigener ist. Die Simulation berührt keinen Aktorpfad; sie darf deshalb auch dann
    laufen, wenn die Anlage auf „nur beobachten" steht.
    """

    simulation_ran_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    """Bis zu welchem Messwert-Zeitpunkt der Simulationsmodus gerechnet hat.

    Der Lauf holt ab hier nach (siehe `automation.simulation.run_once`) — daraus folgt
    beides, was der Betreiber verlangt hat: **fortlaufend** (jeder Lauf schliesst an den
    vorigen an) und **nicht rückwirkend** (beim Einschalten wird der Stand auf „jetzt"
    gesetzt, alte Historie bleibt unangetastet).
    """

    safety_limits: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Sicherheitsgrenzen dieses Grows (Spec §35).

    Als JSON, aus demselben Grund wie `GrowPhase.targets`: die Menge der Grenzen ist
    offen, und sie sollen sich mit einem Profil exportieren lassen (§13). Struktur und
    Bedeutung stehen in `automation.safety.SafetyLimits`.

    **Nie im Code:** Grenzen gehören hierher oder auf das Gerät, niemals in eine
    Konstante (CLAUDE.md, Abschnitt 6).
    """

    electricity_price_per_kwh: Mapped[float | None] = mapped_column(Float, default=None)
    """Für Kostenrechnung (Spec §39, §40). Währung folgt der Systemeinstellung."""

    # ── Experiment (Spec §43) ──────────────────────────────────────────────────
    is_experiment: Mapped[bool] = mapped_column(default=False, nullable=False)
    experiment_question: Mapped[str | None] = mapped_column(Text, default=None)
    experiment_primary_metric: Mapped[str | None] = mapped_column(String(120), default=None)
    baseline_grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="SET NULL"), default=None
    )

    zones: Mapped[list[Zone]] = relationship(
        back_populates="grow", cascade="all, delete-orphan", lazy="selectin"
    )
    phases: Mapped[list[GrowPhase]] = relationship(
        back_populates="grow",
        cascade="all, delete-orphan",
        order_by="GrowPhase.ordinal",
        lazy="selectin",
    )
    sensors: Mapped[list[Sensor]] = relationship(back_populates="grow", lazy="noload")
    devices: Mapped[list[Device]] = relationship(back_populates="grow", lazy="noload")
    profile: Mapped[GrowProfile | None] = relationship(lazy="joined")

    @property
    def is_running(self) -> bool:
        return self.status is GrowStatus.ACTIVE


class Zone(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Ein Messbereich innerhalb eines Grows.

    Zonen wie Canopy, Root Zone, Intake, Exhaust, Room oder Water Tank machen
    Sensoren vergleichbar (Spec §22). Der Schlüssel ist frei — die Liste in §22 ist
    ein Beispiel, keine Aufzählung.
    """

    __tablename__ = "zone"
    __table_args__ = (UniqueConstraint("grow_id", "key", name="uq_zone_grow_key"),)

    grow_id: Mapped[str] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)

    grow: Mapped[Grow] = relationship(back_populates="zones")


class GrowPhase(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Eine Wachstumsphase mit eigenen Zielbereichen (Spec §12).

    Phasen sind frei konfigurierbar. `targets` hält pro Messgröße min/target/max —
    zum Beispiel `{"temperature": {"min": 22, "target": 25, "max": 28}}`. Als JSON,
    weil die Menge der Messgrößen offen ist (Spec §7).
    """

    __tablename__ = "grow_phase"
    __table_args__ = (
        UniqueConstraint("grow_id", "ordinal", name="uq_grow_phase_ordinal"),
        CheckConstraint("ordinal >= 0", name="ordinal_non_negative"),
    )

    grow_id: Mapped[str] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    planned_days: Mapped[int | None] = mapped_column(Integer, default=None)

    targets: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    light_schedule: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Lichtplan der Phase, z. B. `{"on": "06:00", "off": "24:00", "ramp_min": 15}`.

    **Jede Phase trägt ihn selbst**, statt ihn aus der Phasenart abzuleiten. Der Grund
    sind Automatiksorten: sie wechseln nach Alter, nicht nach Lichtlänge, und eine Logik
    „Blüte heisst 12/12" würde ihnen den Ertrag kosten (WP-082).
    """

    ramps: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Verlauf der Zielwerte **innerhalb** der Phase, über den Phasentag (WP-082).

    Beispiel: `{"temperature": [{"day": 0, "target": 25}, {"day": 21, "target": 20}]}`.
    Zwischen den Stützstellen wird linear interpoliert, ausserhalb gehalten.

    Der Anlass ist fachlich: in der späten Blüte werden Temperatur und Feuchte über die
    Wochen abgesenkt. Ohne Rampe wäre der Übergang ein Sprung beim Phasenwechsel — also
    ein Kälteschock.

    **Eine Rampe verschiebt nur `target`, nie `min`/`max`.** Die Bandgrenzen gehören der
    ganzen Phase; würden sie mitwandern, wanderte der Alert-Rand mit, und ein Ausreisser
    fiele nicht mehr auf.
    """

    template_key: Mapped[str | None] = mapped_column(String(64), default=None)
    """Aus welcher Phase welches Templates diese entstanden ist — reine Herkunft.

    **Kein Fremdschlüssel, und mit Absicht keiner.** Die Phasen eines Grows sind Kopien:
    ein laufender Grow darf sich nicht ändern, weil jemand ein Template bearbeitet oder
    eine neue Version einspielt.
    """

    grow: Mapped[Grow] = relationship(back_populates="phases")

    @property
    def is_current(self) -> bool:
        return self.started_at is not None and self.ended_at is None


class PhaseTemplate(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Ein mitgelieferter oder eingespielter Phasenverlauf (Spec §12, WP-082).

    Ein Template beantwortet die Frage, die am Anfang eines Grows steht: *„ich habe den
    Samen eingesetzt — welche Werte gelten jetzt, und welche danach?"* Es hält die
    Phasenfolge samt Zielbereichen, Lichtplänen und Verläufen, und wird beim Anlegen
    eines Grows ausgewählt.

    **Warum eine eigene Tabelle und nicht `GrowProfile(is_template=True)`** steht in
    ADR-0020. Kurz: ein Profil ist ein Rezept für eine *Anlage* und bringt Zonen und
    Sicherheitsgrenzen mit; ein Phasen-Template ist enger, wird mitgeliefert und anders
    ausgewählt. Beides in `data` zu legen hiesse, dasselbe Feld je nach `kind`
    verschieden zu lesen.

    **Die Werte sind Daten, nicht Code** (CLAUDE.md §6). Die mitgelieferten Templates
    liegen als YAML in `grow/templates/` und werden vom Seed eingelesen — sie stehen an
    keiner Stelle als Konstante im Python.
    """

    __tablename__ = "phase_template"
    __table_args__ = (UniqueConstraint("key", "version", name="uq_phase_template_key_version"),)

    key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    """Sprechender Schlüssel, z. B. `photoperiod-soil-standard`."""

    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    """Versioniert, weil Grows Kopien ziehen.

    Eine neue Fassung darf eine alte nicht überschreiben: sonst liesse sich nicht mehr
    sagen, mit welchen Werten ein abgeschlossener Grow gefahren wurde.
    """

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)

    medium: Mapped[str | None] = mapped_column(String(32), default=None)
    """`soil`, `coco`, `hydro` — oder leer für mediumunabhängig.

    Freier Text wie `Grow.medium`, nicht Enum: der pH-Zielbereich unterscheidet sich je
    Medium, aber die Liste der Medien ist offen (Steinwolle, Living Soil, …), und sie
    steuert keine Logik — sie steht in den Zielwerten schon drin.
    """

    cultivar_type: Mapped[str | None] = mapped_column(String(32), default=None)
    """`photoperiod` oder `autoflower` — beschreibend, nicht steuernd.

    Was eine Automatiksorte ausmacht, steht im Lichtplan **jeder einzelnen Phase**
    (siehe `GrowPhase.light_schedule`). Dieses Feld ist zum Suchen und Anzeigen da; wer
    daraus Verhalten ableitet, baut die Falle wieder ein, die der Lichtplan vermeidet.
    """

    is_system: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Mitgeliefert. Wird nicht gelöscht und nicht überschrieben — wer es ändern will,
    legt eine Kopie an. Sonst wäre die Startausstattung nach einem Fehlgriff weg."""

    source: Mapped[str | None] = mapped_column(String(200), default=None)
    """Herkunft der Zahlen — Dateiname beim Import, Belegstelle bei den mitgelieferten.

    Bei Zielwerten, nach denen eine Anlage steuert, ist „woher weiss das jemand" keine
    Formalie. Die mitgelieferten verweisen auf
    `https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §9.
    """

    data: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Phasenliste und Prioritäten. Format: `grow/phase_templates.py`."""


class ProfileKind(enum.StrEnum):
    """Profilarten aus Spec §13."""

    COMPLETE = "complete"
    ENVIRONMENT = "environment"
    LIGHTING = "lighting"
    CLIMATE = "climate"
    IRRIGATION = "irrigation"


class GrowProfile(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Ein wiederverwendbares Profil (Spec §13).

    Profile sind exportierbar und importierbar und später zwischen Benutzern
    teilbar. `data` hält Phasen, Zielwerte und Gerätevorgaben — bewusst als JSON,
    damit ein Profil aus einer älteren Version lesbar bleibt.
    """

    __tablename__ = "grow_profile"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_grow_profile_name_version"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    kind: Mapped[ProfileKind] = mapped_column(
        Enum(ProfileKind, name="profile_kind"), default=ProfileKind.COMPLETE, nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text, default=None)
    is_template: Mapped[bool] = mapped_column(default=False, nullable=False)
    source: Mapped[str | None] = mapped_column(String(160), default=None)
    """Herkunft bei Import — z. B. Dateiname oder Community-Kennung."""

    data: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)


class EventSource(enum.StrEnum):
    """Woher ein Event kommt."""

    MANUAL = "manual"
    AUTOMATION = "automation"
    AI = "ai"
    SYSTEM = "system"
    SENSOR = "sensor"
    DEVICE = "device"

    SIMULATION = "simulation"
    """Der Simulationsmodus (WP-474b) — **nichts ist passiert.**

    Diese Quelle kommt nicht aus `GrowEvent`, sondern aus `SimulatedAction`: die Timeline
    mischt beide (`api/v1/events.py::timeline`). Der Wert steht trotzdem in diesem Enum
    und in der Datenbank, damit die Timeline **eine** Quellenliste hat — hätte die
    Simulation eine eigene, müsste jede Anzeige und jeder Filter zwei Aufzählungen
    kennen und beide gleich behandeln.

    Sie muss in der Oberfläche unterscheidbar bleiben: „Abluft auf 50 % gestellt" und
    „hätte die Abluft auf 50 % gestellt" sind zwei verschiedene Aussagen, und nur die
    erste ist ein Vorgang.
    """


class GrowEvent(Base, UUIDPrimaryKey):
    """Ein Ereignis im Grow (Spec §16, §25).

    Events sind das Gegenstück zu Messwerten: diskrete Vorkommnisse wie Bewässerung,
    Phasenwechsel, Tür geöffnet, Sensor abgemeldet, Empfehlung erzeugt. Manuelle und
    automatische Ereignisse landen in derselben Tabelle, damit die Timeline sie
    gemeinsam zeigen kann (§25).

    `type` ist Text, kein Enum: die Liste in §16 ist ein Beispiel, und Plugins bringen
    eigene Ereignisarten mit (§60).
    """

    __tablename__ = "grow_event"
    __table_args__ = (
        Index("ix_grow_event_grow_time", "grow_id", "occurred_at"),
        Index("ix_grow_event_type_time", "type", "occurred_at"),
    )

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[EventSource] = mapped_column(
        Enum(EventSource, name="event_source"), default=EventSource.SYSTEM, nullable=False
    )

    title: Mapped[str | None] = mapped_column(String(200), default=None)
    """Kurztext für die Timeline. Fehlt er, wird er aus `type` und `payload` gebildet."""

    note: Mapped[str | None] = mapped_column(Text, default=None)
    zone_id: Mapped[str | None] = mapped_column(String(36), default=None)
    subject_type: Mapped[str | None] = mapped_column(String(40), default=None)
    subject_id: Mapped[str | None] = mapped_column(String(120), default=None)

    payload: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Ereignisspezifische Felder, z. B. `{"amount_ml": 2200}` (Spec §16)."""

    show_on_timeline: Mapped[bool] = mapped_column(default=True, nullable=False)
    """Nicht jedes Systemereignis gehört in die Timeline — sonst ist sie unlesbar."""


class CostCategory(enum.StrEnum):
    """Kostenarten aus Spec §40.

    Eine geschlossene Liste, anders als bei Ereignis- und Gerätearten: eine Auswertung
    (§41, §42) muss Posten zusammenfassen können, und mit freiem Text entstehen
    „Dünger", „Düngemittel" und „Nutrients" als drei Kategorien für dieselbe Sache.

    **`ELECTRICITY` fehlt mit Absicht** — Strom wird gerechnet, nicht eingetragen.
    """

    WATER = "water"
    CONSUMABLE = "consumable"
    """Verbrauchsmaterial: Erde, Dünger, Filter, Substrat."""

    HARDWARE = "hardware"
    """Anlage: Lampe, Zelt, Lüfter. Gehört normalerweise **keinem** Grow (ADR-0011)."""

    OTHER = "other"


class CostEntry(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Ein Kostenposten (Spec §40)."""

    __tablename__ = "cost_entry"
    __table_args__ = (Index("ix_cost_entry_grow_date", "grow_id", "occurred_on"),)

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None
    )
    """`NULL` heisst: gehört der **Anlage**, nicht einem Grow (ADR-0011).

    Für Hardware ist das der Normalfall. `CASCADE`: ein Posten eines gelöschten Grows
    beschreibt einen Verbrauch, den es nicht mehr gibt — anders als Messwerte, die auch
    ohne ihren Sensor eine Aussage haben.
    """

    category: Mapped[CostCategory] = mapped_column(
        Enum(CostCategory, name="cost_category"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    """Betrag in der Währung der Installation (`MOTHERPLANT_CURRENCY`).

    **`Numeric`, nicht `Float`** (Review P2-2). Binäres Gleitkomma kann 0,1 nicht darstellen;
    über eine Summe vieler Posten driftet das Ergebnis. Der Fehler ist klein und wird beim
    Runden auf zwei Stellen unsichtbar — aber diese Beträge stehen im Report (§41), im
    Export (§64) und im Vergleich zweier Grows, und „die Summe der Posten ist nicht die
    angezeigte Summe" ist eine Frage, die niemand beantworten kann.

    Zwölf Stellen, davon zwei nach dem Komma: eine Anlage im Heimnetz rechnet nicht in
    Milliarden, und die Währung hat Cent.

    **`quantity` daneben bleibt `Float`, mit Absicht.** 81,2 l Wasser sind eine Messung,
    kein Betrag; ihr eine kaufmännische Genauigkeit zu geben, wäre eine Behauptung über die
    Waage.

    Nicht je Posten eine Währung: mehrere in einer Summe brauchen Kurse, Kurse brauchen
    einen Zeitpunkt und eine Quelle, und Local First (§1) heisst, dass keine Kernfunktion
    an einem Kursdienst hängt.
    """

    occurred_on: Mapped[date] = mapped_column(Date, nullable=False)
    """Datum, nicht Zeitstempel: bei einer Rechnung zählt der Tag."""

    label: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[float | None] = mapped_column(Float, default=None)
    unit: Mapped[str | None] = mapped_column(String(16), default=None)
    """Menge und Einheit, z. B. `81.2 l` Wasser.

    Spec §41 zeigt „Water 81.2 L" als **Menge**, nicht als Betrag — ohne diese Felder
    liesse sich der Report nicht bauen. Optional, weil „Ersatzfilter 12 EUR" keine Menge
    braucht.
    """

    note: Mapped[str | None] = mapped_column(Text, default=None)
