"""Safety Policy Engine (Spec §34, §35, §36; ADR-0004).

Zwischen jedem Wunsch und der Hardware liegt diese Prüfung. Sie ist die einzige Stelle,
die eine Aktion begrenzen oder verweigern kann — und sie tut das **sichtbar**: Spec §34
verlangt „Action blocked" als Ergebnis, nicht als stilles Verwerfen. Eine blockierte
Aktion, die niemand sieht, ist schlimmer als eine ausgeführte, denn der Benutzer glaubt,
seine Regel arbeite.

Drei Ergebnisse:

| Ergebnis | Bedeutung |
|----------|-----------|
| `allow` | unverändert erlaubt |
| `clamp` | erlaubt, aber auf einen zulässigen Wert begrenzt |
| `block` | nicht erlaubt |

**Warum getrennt von den Gerätegrenzen:** `Device.min_output`/`max_output` schützen das
Gerät (ein Lüfter, der unter 20 % nicht anläuft). Die Safety Policy schützt den **Grow**
— und sie gilt auch dann, wenn eine Regel oder die AI etwas anderes will. Zwei
Ebenen, zwei Zuständigkeiten.

## Progressive Autonomy (Spec §3)

Der Autonomie-Level des Grows entscheidet, **wer** überhaupt schalten darf:

| Level | `user` | `automation` | `ai` |
|-------|--------|--------------|------|
| 0 | ja | **nein** | **nein** |
| 1–3 | ja | ja | **nein** |
| 4–5 | ja | ja | ja |

Level 0 heisst wörtlich „Keine Steuerung" (§3). Auf 1 bis 3 schlägt die AI nur vor;
ausgeführt wird erst nach Zustimmung, und die kommt als `user`.

`system` ist immer erlaubt: das ist das Fail-Safe-Verhalten (§36), und das darf sich
nicht abschalten lassen.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Actor(enum.StrEnum):
    """WHO aus Spec §56. Spiegelt `automation.models.ActorType`."""

    USER = "user"
    AUTOMATION = "automation"
    AI = "ai"
    SYSTEM = "system"
    """Fail-Safe und interne Korrekturen. Immer erlaubt (§36)."""


class Verdict(enum.StrEnum):
    ALLOW = "allow"
    CLAMP = "clamp"
    BLOCK = "block"


class DeviceRange(BaseModel):
    """Erlaubter Bereich für ein Gerät (Spec §3, Level 4).

    Das Beispiel aus §3: `Exhaust allowed range 30–75 %`, `Humidifier 0–40 %`,
    `Light 60–100 %`. Innerhalb dieses Bereichs darf die AI optimieren.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    minimum: float = Field(default=0.0, ge=0.0, le=100.0)
    maximum: float = Field(default=100.0, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.minimum > self.maximum:
            raise ValueError("minimum darf nicht größer als maximum sein")
        return self


class EmergencyHold(BaseModel):
    """Was gelten muss, während eine Umgebungsgrenze überschritten ist.

    Statt aus dem Gerätetyp zu erraten, welches Gerät kühlt oder trocknet, steht es
    hier ausdrücklich: `{"exhaust-main": 70}` heisst „solange die Grenze reisst, läuft
    die Abluft mindestens auf 70 %, und niemand darf sie darunter stellen".

    Der Grund für diese Bauweise: `Device.type` ist ein freies Textfeld. Eine Tabelle
    „exhaust kühlt, heater heizt" im Code wäre geraten und würde bei einem
    ungewöhnlichen Aufbau falsch entscheiden — genau dort, wo es gefährlich wird.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    hold_at_least: dict[str, float] = Field(default_factory=dict)
    """Geräte-ID → Mindestausgang in Prozent."""


class AlertSettings(BaseModel):
    """Wann und wie gewarnt wird (Spec §38).

    Liegt bei den Sicherheitsgrenzen und nicht in einer eigenen Konfiguration: beides
    beschreibt den zulässigen Betriebsbereich dieses Grows, wird von derselben Logik
    gelesen und soll sich gemeinsam in ein Profil exportieren lassen (§13).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_duration_s: int = Field(default=300, ge=0)
    """Wie lange eine Grenze überschritten sein muss, bevor gewarnt wird.

    Spec §38 nennt im Beispiel „Duration 8 minutes". Ohne Mindestdauer würde ein
    einzelner Ausreisser einen Alarm auslösen — und ein Alarm, der zu oft kommt, wird
    ignoriert. Dieselbe Idee wie die Hysterese bei Regeln (§19).
    """

    critical_min_duration_s: int = Field(default=120, ge=0)
    """Für Verletzungen der **Sicherheitsgrenzen**. Kürzer als bei Zielbereichen: 31 °C
    im Zelt sind nach zwei Minuten ein Problem, nicht erst nach fünf."""

    notify_blocked_actions: bool = True
    """Ob eine von der Safety Policy blockierte Aktion gemeldet wird. Standardmäßig ja:
    wer eine Regel schreibt, die nichts bewirkt, soll das erfahren."""

    max_switches_per_hour: int | None = Field(default=6, ge=1)
    """Ab so vielen automatischen Schaltvorgängen **in der Stunde** meldet der Wächter ein
    Ein/Aus-Gerät als „taktet" (WP-448). 6 heisst: im Schnitt alle 10 Minuten oder öfter.
    `None` schaltet den Wächter ab."""

    check_target_consistency: bool = True
    """Ob der Wächter prüft, dass Temperatur-, Feuchte- und VPD-Ziel der Phase zusammen
    erreichbar sind (WP-448)."""

    check_power_data: bool = True
    """Ob der Wächter Geräte meldet, für die keine Leistung bekannt ist — ihr Strom fehlt
    dann in der Kostenauswertung (WP-448)."""

    notify_target_unreachable: bool = True
    """Ob gemeldet wird, dass ein stetiger Regler dauerhaft am Anschlag steht, ohne sein
    Ziel zu erreichen (WP-467). Standardmässig ja: das ist der Zustand, in dem ein Gerät
    rund um die Uhr auf Volllast läuft, ohne etwas auszurichten — er kostet Strom und
    Verschleiss und fällt sonst niemandem auf."""

    webhook_url: str | None = None
    """Optionaler Webhook. Fällt er aus, bleibt der lokale Alert bestehen — die
    Kernfunktion hängt nicht am Netz (Spec §2)."""


class SafetyLimits(BaseModel):
    """Sicherheitsgrenzen eines Grows (Spec §35).

    Alle Felder sind optional. Eine nicht gesetzte Grenze wird **nicht** geprüft —
    und das ist ehrlicher, als einen erfundenen Vorgabewert zu erzwingen, den niemand
    bewusst gewählt hat.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # ── Umgebung ───────────────────────────────────────────────────────────────
    max_temperature: float | None = None
    min_temperature: float | None = None
    max_humidity: float | None = None
    min_humidity: float | None = None

    emergency: EmergencyHold = Field(default_factory=EmergencyHold)
    """Gilt, solange eine der Umgebungsgrenzen überschritten ist."""

    # ── Geräte ─────────────────────────────────────────────────────────────────
    max_device_output: float | None = Field(default=None, ge=0.0, le=100.0)
    """Obergrenze für **alle** Geräte. Das Beispiel aus §34: AI fordert Licht 100 %,
    erlaubt sind 85 % — Ergebnis: begrenzt."""

    device_ranges: dict[str, DeviceRange] = Field(default_factory=dict)
    """Erlaubte Bereiche je Gerät (§3, Level 4)."""

    min_switch_interval_s: int | None = Field(default=None, ge=0)
    """Mindestzeit zwischen zwei Schaltvorgängen, als Vorgabe für alle Geräte.
    `Device.min_switch_interval_s` gilt zusätzlich; es zählt der größere Wert."""

    max_pump_runtime_s: int | None = Field(default=None, ge=1)
    """Höchstlaufzeit einer Pumpe in einem Zug. Schutz gegen den überlaufenden Topf,
    wenn eine Regel klemmt."""

    # ── Wasser ─────────────────────────────────────────────────────────────────
    max_watering_ml: float | None = Field(default=None, gt=0.0)
    max_daily_watering_ml: float | None = Field(default=None, gt=0.0)

    # ── Sensoren ───────────────────────────────────────────────────────────────
    alerts: AlertSettings = Field(default_factory=AlertSettings)
    """Warnschwellen und Zustellung (Spec §38)."""

    sensor_stale_timeout_s: int | None = Field(default=None, ge=1)
    """Sind **alle** Sensoren des Grows älter als das, wird automatisch nicht mehr
    geschaltet: wer nichts sieht, soll nicht steuern. Eingriffe durch `user` und
    `system` bleiben erlaubt — ein Mensch darf im Blindflug handeln, eine Regel nicht.
    """

    def range_for(self, device_id: str) -> DeviceRange:
        """Erlaubter Bereich eines Geräts, inklusive globaler Obergrenze."""
        configured = self.device_ranges.get(device_id, DeviceRange())
        if self.max_device_output is None:
            return configured
        return DeviceRange(
            minimum=min(configured.minimum, self.max_device_output),
            maximum=min(configured.maximum, self.max_device_output),
        )


@dataclass(frozen=True, slots=True)
class RuntimeOverrun:
    """Ein Gerät läuft über seine Grenze hinaus — wie lange schon und welche Grenze."""

    running_for: float
    allowed_s: int
    constraint: str


@dataclass(frozen=True, slots=True)
class ActuationRequest:
    """Ein Schaltwunsch, wie er die Safety Policy erreicht."""

    device_id: str
    output: float
    actor: Actor
    reason: str
    actor_id: str | None = None
    automation_name: str | None = None
    duration_s: int | None = None
    observations: dict[str, Any] = field(default_factory=dict)
    prediction: dict[str, Any] = field(default_factory=dict)
    confidence: float | None = None

    reads_measurements: bool = True
    """Ob dieser Wunsch aus einem **Messwert** hergeleitet ist.

    Nur davon hängt die Blindflug-Sperre ab (§35) — siehe `_check_blind_flight`. Alle
    anderen Grenzen gelten unverändert. Standard ist `True`: wer es nicht setzt,
    bekommt die strengere Behandlung.
    """

    quantity: str | None = None
    """Welche Messgrösse diesen Wunsch begründet (z. B. `"temperature"`, `"humidity"`),
    falls bekannt. Bestimmt, ob eine `OutputHold` diesen Wunsch sperrt (WP-472, siehe
    `automation.models.OutputHold.quantity`) — nicht Teil der Safety Policy selbst,
    sondern nur bis zum Gateway durchgereicht."""

    @property
    def power(self) -> bool:
        return self.output > 0.0


@dataclass(frozen=True, slots=True)
class SafetyContext:
    """Was die Prüfung über den aktuellen Zustand wissen muss.

    Als eigenes Objekt, damit die Policy ohne Datenbank und ohne Hardware prüfbar ist:
    ein Test baut den Zustand hin und prüft das Urteil.
    """

    now: datetime
    autonomy_level: int = 0
    current_output: float = 0.0
    device_type: str = ""
    device_min_output: float = 0.0
    device_max_output: float = 100.0
    device_min_switch_interval_s: int = 0
    device_max_runtime_s: int | None = None
    last_changed_at: datetime | None = None
    running_since: datetime | None = None
    """Seit wann das Gerät ununterbrochen läuft — für die Pumpenlaufzeit."""

    temperature: float | None = None
    humidity: float | None = None
    newest_measurement_at: datetime | None = None
    watering_today_ml: float = 0.0
    flow_ml_h: float | None = None
    """Durchfluss des Geräts, falls bekannt. Ohne diese Angabe lässt sich keine
    Wassermenge prüfen — dann sagt das Urteil das auch."""


@dataclass(frozen=True, slots=True)
class Decision:
    """Urteil der Safety Policy."""

    verdict: Verdict
    output: float
    requested: float
    constraint: str | None = None
    """Welche Grenze gegriffen hat — der Name, nicht nur die Zahl."""

    detail: str | None = None
    unchecked: tuple[str, ...] = ()
    """Grenzen, die gesetzt sind, aber nicht geprüft werden konnten. Wird
    mitgeliefert, statt Sicherheit vorzutäuschen."""

    @property
    def allowed(self) -> bool:
        return self.verdict is not Verdict.BLOCK

    @property
    def changed(self) -> bool:
        return abs(self.output - self.requested) > 0.01

    def describe(self) -> str:
        if self.verdict is Verdict.BLOCK:
            return f"blockiert ({self.constraint}): {self.detail}"
        if self.verdict is Verdict.CLAMP:
            return (
                f"begrenzt auf {self.output:g} % statt {self.requested:g} % "
                f"({self.constraint}): {self.detail}"
            )
        return "erlaubt"


ALLOWED_ACTORS_BY_LEVEL: dict[int, frozenset[Actor]] = {
    0: frozenset({Actor.USER, Actor.SYSTEM}),
    1: frozenset({Actor.USER, Actor.SYSTEM, Actor.AUTOMATION}),
    2: frozenset({Actor.USER, Actor.SYSTEM, Actor.AUTOMATION}),
    3: frozenset({Actor.USER, Actor.SYSTEM, Actor.AUTOMATION}),
    4: frozenset({Actor.USER, Actor.SYSTEM, Actor.AUTOMATION, Actor.AI}),
    5: frozenset({Actor.USER, Actor.SYSTEM, Actor.AUTOMATION, Actor.AI}),
}
"""Wer auf welchem Autonomie-Level schalten darf (Spec §3). Tabelle im Kopf des Moduls."""

IRRIGATION_TYPES = frozenset({"irrigation", "pump", "valve"})
"""Gerätearten, für die die Wassergrenzen gelten.

Eine Liste von Bezeichnern, nicht eine Verhaltensannahme: sie sagt „hier fliesst
Wasser", nicht „so wirkt das Gerät". Sie ist erweiterbar, ohne dass Logik dazukommt.
"""


class SafetyPolicy:
    """Prüft Schaltwünsche gegen die Grenzen eines Grows."""

    def __init__(self, limits: SafetyLimits) -> None:
        self.limits = limits

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> SafetyPolicy:
        """Baut die Policy aus der Spalte `grow.safety_limits`.

        Eine unlesbare Konfiguration wird **nicht** stillschweigend zu „keine Grenzen":
        das wäre die gefährlichste mögliche Auslegung. Sie wirft.
        """
        return cls(SafetyLimits.model_validate(data or {}))

    # ── Prüfung ────────────────────────────────────────────────────────────────

    def check(self, request: ActuationRequest, context: SafetyContext) -> Decision:
        """Prüft einen Wunsch. Die Reihenfolge ist bedeutsam.

        Erst die Fragen, die zum Blockieren führen (Berechtigung, Blindflug,
        Schaltsperre, Wasser), dann die Begrenzungen. So bekommt der Aufrufer den
        gewichtigsten Grund zurück und nicht die zufällig erste Grenze.
        """
        unchecked: list[str] = []

        blocked = (
            self._check_autonomy(request, context)
            or self._check_blind_flight(request, context)
            or self._check_switch_interval(request, context)
            or self._check_runtime(request, context)
            or self._check_water(request, context, unchecked)
        )
        if blocked is not None:
            return blocked

        return self._clamp(request, context, tuple(unchecked))

    # ── Sperren ────────────────────────────────────────────────────────────────

    def _check_autonomy(self, request: ActuationRequest, context: SafetyContext) -> Decision | None:
        """Progressive Autonomy (Spec §3). Tabelle im Kopf des Moduls."""
        level = max(0, min(5, context.autonomy_level))
        allowed = ALLOWED_ACTORS_BY_LEVEL[level]
        if request.actor in allowed:
            return None
        return Decision(
            verdict=Verdict.BLOCK,
            output=context.current_output,
            requested=request.output,
            constraint="autonomy_level",
            detail=(
                f"Autonomie-Level {level} erlaubt keine Aktion von "
                f"'{request.actor.value}' (erlaubt: "
                f"{', '.join(sorted(actor.value for actor in allowed))})"
            ),
        )

    def _check_blind_flight(
        self, request: ActuationRequest, context: SafetyContext
    ) -> Decision | None:
        """Kein automatisches Schalten ohne aktuelle Messwerte (Spec §35).

        Ein Mensch darf im Blindflug eingreifen, eine Regel nicht: der Mensch sieht die
        Pflanze, die Regel sieht nur Zahlen — und die hat sie gerade nicht.

        **Ausgenommen sind Wünsche, die keinen Messwert lesen** (`reads_measurements`).
        Der Lichtplan einer Phase (Spec §12) hängt an der Uhr, nicht an einem Sensor:
        die Uhr ist auch dann bekannt, wenn der Temperaturfühler schweigt. Ihn zu
        blocken hiesse, die Pflanze wegen eines stillen Sensors in die Dunkelheit zu
        stellen — der Schaden wäre größer als das Risiko, gegen das die Sperre
        schützt. Alle anderen Grenzen (Ausgangsgrenzen, Mindestschaltzeit,
        Notfall-Halten, Autonomie-Level) gelten für diese Wünsche unverändert.
        """
        timeout = self.limits.sensor_stale_timeout_s
        if timeout is None or request.actor in (Actor.USER, Actor.SYSTEM):
            return None
        if not request.reads_measurements:
            return None

        newest = context.newest_measurement_at
        if newest is None:
            age_text = "keine Messwerte vorhanden"
        else:
            age = (context.now - newest).total_seconds()
            if age <= timeout:
                return None
            age_text = f"letzter Messwert vor {age:.0f} s"

        return Decision(
            verdict=Verdict.BLOCK,
            output=context.current_output,
            requested=request.output,
            constraint="sensor_stale_timeout_s",
            detail=f"{age_text}, erlaubt sind {timeout} s",
        )

    def _check_switch_interval(
        self, request: ActuationRequest, context: SafetyContext
    ) -> Decision | None:
        """Mindestzeit zwischen Schaltvorgängen (Spec §35).

        Greift nur bei einem **Schaltvorgang** (aus↔an), nicht bei einer Änderung des
        Stellwerts: 40 % auf 45 % kostet keine Lebensdauer, aus auf an schon.

        **Nicht für `system`.** Die Schaltsperre schützt ein Relais; das Fail-Safe (§36)
        schützt den Grow, und §36 darf sich nicht abschalten lassen — dieselbe Aussage wie
        im Kopf des Moduls. Bis zum Code-Review konnte ein Gerät, das gerade erst
        geschaltet hatte, den Notlauf für die volle Sperrzeit ablehnen: `enter_fail_safe`
        bekam `BLOCK`, und die Abluft blieb aus, während die Temperaturgrenze riss. Ein
        Relais ist ersetzbar, ein Zelt bei 40 °C nicht.
        """
        if request.actor is Actor.SYSTEM:
            return None
        interval = max(self.limits.min_switch_interval_s or 0, context.device_min_switch_interval_s)
        if interval <= 0 or context.last_changed_at is None:
            return None

        was_on = context.current_output > 0.0
        will_be_on = request.output > 0.0
        if was_on == will_be_on:
            return None

        elapsed = (context.now - context.last_changed_at).total_seconds()
        if elapsed >= interval:
            return None
        return Decision(
            verdict=Verdict.BLOCK,
            output=context.current_output,
            requested=request.output,
            constraint="min_switch_interval_s",
            # **Ohne die verstrichene Zeit:** der Text ist der Identitätsvergleich der
            # Protokoll-Entprellung (`gateway._same_as_last`). Mit laufender Sekundenzahl war
            # jeder Versuch der Automatik (alle 10 s) ein neuer Eintrag statt einer
            # zählenden Wiederholung — auf site-001 sechs Einträge pro Minute.
            detail=f"nach einem Schaltvorgang müssen {interval} s vergehen",
        )

    def runtime_overrun(self, context: SafetyContext) -> RuntimeOverrun | None:
        """Läuft dieses Gerät länger, als es darf? (Spec §35)

        **Eine Eigenschaft des Zustands, nicht eines Wunsches** — deshalb steht sie hier und
        nicht in `_check_runtime`. Zwei Aufrufer brauchen dieselbe Antwort: die Prüfung eines
        neuen Schaltwunsches, und der Wächter, der von sich aus abschaltet (WP-079a). Zwei
        Kopien dieser Rechnung wären zwei Grenzen, die auseinanderlaufen können.
        """
        limits: list[tuple[int, str]] = []
        if context.device_max_runtime_s is not None:
            limits.append((context.device_max_runtime_s, "max_runtime_s"))
        if self.limits.max_pump_runtime_s is not None and context.device_type in IRRIGATION_TYPES:
            limits.append((self.limits.max_pump_runtime_s, "max_pump_runtime_s"))
        if not limits or context.running_since is None:
            return None
        running_for = (context.now - context.running_since).total_seconds()
        allowed, name = min(limits, key=lambda item: item[0])
        if running_for < allowed:
            return None
        return RuntimeOverrun(running_for=running_for, allowed_s=allowed, constraint=name)

    def _check_runtime(self, request: ActuationRequest, context: SafetyContext) -> Decision | None:
        """Höchstlaufzeit in einem Zug (Spec §35).

        Schutz gegen den überlaufenden Topf, wenn eine Regel klemmt. Gilt für Pumpen
        über `max_pump_runtime_s` und für jedes Gerät über `Device.max_runtime_s`.

        **`CLAMP` auf 0, nicht `BLOCK` (WP-079a).** Vorher stand hier ein `BLOCK` mit
        `output=0.0` und dem Text „muss abgeschaltet werden" — aber `BLOCK` heisst im Gateway
        *nichts tun*: der Treiber wurde gar nicht erst gerufen. Das Urteil forderte also die
        Abschaltung und verhinderte sie im selben Atemzug. **Eine einmal eingeschaltete Pumpe
        lief unbegrenzt weiter**, und jeder folgende Zyklus wurde ebenfalls „blockiert" — die
        Oberfläche meldete dabei Sicherheit, die es nicht gab.

        `CLAMP` auf 0 lässt den Wunsch durch und begrenzt ihn auf aus. Urteil und ausgeführte
        Aktion sagen damit dasselbe. **Das allein genügt aber nicht:** greift nur, wenn
        überhaupt jemand etwas will. Wer nach dem Einschalten nichts mehr fragt, bekäme
        weiterhin eine dauerlaufende Pumpe — dafür gibt es den Wächter
        (`ActuationGateway.switch_off_overruns`).
        """
        if request.output <= 0.0:
            return None
        overrun = self.runtime_overrun(context)
        if overrun is None:
            return None
        return Decision(
            verdict=Verdict.CLAMP,
            output=0.0,
            requested=request.output,
            constraint=overrun.constraint,
            detail=(
                f"läuft seit {overrun.running_for:.0f} s, erlaubt sind "
                f"{overrun.allowed_s} s — wird abgeschaltet"
            ),
        )

    def _check_water(
        self,
        request: ActuationRequest,
        context: SafetyContext,
        unchecked: list[str],
    ) -> Decision | None:
        """Wassermengen je Vorgang und je Tag (Spec §35)."""
        if context.device_type not in IRRIGATION_TYPES or request.output <= 0.0:
            return None
        if self.limits.max_watering_ml is None and self.limits.max_daily_watering_ml is None:
            return None

        if context.flow_ml_h is None:
            # Ohne Durchfluss lässt sich keine Menge rechnen. Das wird gemeldet, statt
            # Sicherheit vorzutäuschen — eine ungeprüfte Grenze ist keine Grenze.
            for name in ("max_watering_ml", "max_daily_watering_ml"):
                if getattr(self.limits, name) is not None:
                    unchecked.append(f"{name} (Durchfluss des Geräts unbekannt)")
            return None

        if self.limits.max_daily_watering_ml is not None and (
            context.watering_today_ml >= self.limits.max_daily_watering_ml
        ):
            return Decision(
                verdict=Verdict.BLOCK,
                output=0.0,
                requested=request.output,
                constraint="max_daily_watering_ml",
                detail=(
                    f"heute schon {context.watering_today_ml:.0f} ml, "
                    f"erlaubt sind {self.limits.max_daily_watering_ml:.0f} ml"
                ),
            )

        if self.limits.max_watering_ml is not None and request.duration_s:
            planned = context.flow_ml_h * request.output / 100.0 * request.duration_s / 3600.0
            if planned > self.limits.max_watering_ml:
                return Decision(
                    verdict=Verdict.BLOCK,
                    output=0.0,
                    requested=request.output,
                    constraint="max_watering_ml",
                    detail=(
                        f"geplant {planned:.0f} ml, erlaubt sind "
                        f"{self.limits.max_watering_ml:.0f} ml"
                    ),
                )
        elif self.limits.max_watering_ml is not None:
            # Ohne Dauer ist die Menge offen. Das ist ein Konfigurationsfehler in der
            # Regel, kein Grund zu blockieren — aber es muss sichtbar sein.
            unchecked.append("max_watering_ml (Aktion ohne Dauer)")

        return None

    # ── Begrenzung ─────────────────────────────────────────────────────────────

    def _clamp(
        self, request: ActuationRequest, context: SafetyContext, unchecked: tuple[str, ...]
    ) -> Decision:
        """Begrenzt den Wert auf den erlaubten Bereich.

        Der Notfall-Mindestwert hat Vorrang vor dem erlaubten Bereich: eine
        überschrittene Temperaturgrenze ist wichtiger als ein Optimierungsfenster.
        """
        allowed = self.limits.range_for(request.device_id)
        output = request.output
        constraint: str | None = None
        detail: str | None = None

        if output > allowed.maximum:
            output = allowed.maximum
            constraint = (
                "max_device_output"
                if request.device_id not in self.limits.device_ranges
                else "device_ranges"
            )
            detail = f"Obergrenze {allowed.maximum:g} %"
        elif output > 0.0 and output < allowed.minimum:
            output = allowed.minimum
            constraint = "device_ranges"
            detail = f"Untergrenze {allowed.minimum:g} %"

        breach = self._environment_breach(context)
        if breach is not None:
            hold = self.limits.emergency.hold_at_least.get(request.device_id)
            if hold is not None and output < hold:
                output = hold
                constraint = "emergency"
                detail = f"{breach} — Gerät wird auf mindestens {hold:g} % gehalten"

        verdict = Verdict.CLAMP if abs(output - request.output) > 0.01 else Verdict.ALLOW
        return Decision(
            verdict=verdict,
            output=round(output, 2),
            requested=request.output,
            constraint=constraint if verdict is Verdict.CLAMP else None,
            detail=detail if verdict is Verdict.CLAMP else None,
            unchecked=unchecked,
        )

    def _environment_breach(self, context: SafetyContext) -> str | None:
        """Beschreibt eine überschrittene Umgebungsgrenze, oder `None`."""
        checks = (
            (self.limits.max_temperature, context.temperature, "Temperatur", "über", True),
            (self.limits.min_temperature, context.temperature, "Temperatur", "unter", False),
            (self.limits.max_humidity, context.humidity, "Feuchte", "über", True),
            (self.limits.min_humidity, context.humidity, "Feuchte", "unter", False),
        )
        for limit, value, label, word, is_maximum in checks:
            if limit is None or value is None:
                continue
            if (is_maximum and value > limit) or (not is_maximum and value < limit):
                return f"{label} {value:g} {word} Grenze {limit:g}"
        return None

    def environment_breach(self, context: SafetyContext) -> str | None:
        """Öffentliche Fassung — für Alerting (Spec §38) und Fail-Safe (§36)."""
        return self._environment_breach(context)


def fail_safe_outputs(limits: SafetyLimits) -> dict[str, float]:
    """Zustand, in den Geräte beim Ausfall zentraler Komponenten gehen (Spec §36).

    Genommen wird der Notfall-Mindestwert: was bei einer überschrittenen Grenze gelten
    muss, ist auch dann das Richtige, wenn der Hub nichts mehr weiss. Für Geräte ohne
    Eintrag gibt es **keine** Vorgabe — der Hub soll nicht raten.

    Wichtig und dokumentiert: der Hub kann das nur für Geräte erzwingen, die er noch
    erreicht. Fällt er selbst aus, greift das lokale Fallback des Nodes (§37) — und das
    ist der einzige Schutz, der einen Ausfall des Hubs übersteht.
    """
    return dict(limits.emergency.hold_at_least)
