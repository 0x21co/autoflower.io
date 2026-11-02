"""PID-Regler (Spec §20).

Für stetig regelbare Geräte. Eine Schwellwertregel mit Hysterese (§19) kennt nur
„zu hoch" und „zu niedrig"; ein PID-Regler kennt **wie weit daneben** und **wohin es
sich bewegt** und kann den Ausgang entsprechend dosieren.

Der Regler hier ist bewusst eine reine Rechnung: kein Datenbankzugriff, keine Uhr,
kein Treiber. Er bekommt Messwert, Zielwert und die verstrichene Zeit und gibt Ausgang
und neuen Zustand zurück. Damit ist er ohne Hardware nachrechenbar — und das muss er
sein, denn ein falsch parametrierter Regler ist an der Hardware nur schwer von einem
falsch programmierten zu unterscheiden.

Vier Entscheidungen, die nicht offensichtlich sind:

**Regelrichtung ist Pflicht, nicht ableitbar.** Bei einer Abluft senkt ein höherer
Ausgang die Temperatur, bei einer Heizung hebt er sie. Ohne Vorzeichen regelt der
Regler mit voller Kraft in die falsche Richtung. Aus `Device.type` erraten wäre
falsch: dieselbe Geräteart kann je nach Aufbau in beide Richtungen wirken (ein
Umluftventilator gegen eine warme Wand kühlt, in einem warmen Raum nicht).

**D-Anteil auf den Messwert, nicht auf die Regelabweichung.** Beim Phasenwechsel
springt der Zielwert (§12). Rechnet man den D-Anteil aus der Abweichung, erzeugt
dieser Sprung eine Ableitung von fast unendlich — der Ausgang schlägt einmal voll
aus („derivative kick"). Auf dem Messwert gerechnet passiert das nicht, weil sich der
Messwert nicht sprunghaft ändert.

**Anti-Windup durch bedingtes Integrieren.** Steht der Ausgang an der Grenze, wird
der I-Anteil nur noch in die Richtung verändert, die aus der Begrenzung herausführt.
Sonst lädt sich der Integrator während jeder Sättigung weiter auf, und beim
Zurückkommen hängt der Ausgang minutenlang am Anschlag — der klassische Fehler.

**Grosse Zeitlücken werden nicht integriert.** Nach einem Neustart oder einem Ausfall
kann `dt` Stunden betragen. Diese Zeit in den Integrator zu geben wäre eine
Behauptung über einen Zeitraum, in dem niemand gemessen hat. `dt` wird darum auf ein
Vielfaches des Sample-Intervalls begrenzt (`MAX_DT_FACTOR`).

**Geregelt wird auf den Rand des Toleranzbands, nicht auf den Zielpunkt.** Ein Zielwert
ist ein Wunsch, kein physikalisch erreichbarer Zustand. Eine Abluft kann ein Zelt nie
unter „Raumtemperatur + Lampenlast" kühlen; liegt der Zielwert darunter, bleibt die
Abweichung **für immer** positiv, der Regler sättigt und fährt auf Anschlag — für ein
Zehntel Grad, das er nie gewinnt (WP-466, belegt an der Anlage: 100 % Abluft hielten
25,15 °C, 40 % hielten 25,32 °C; die letzten 0,17 K kosteten 60 Prozentpunkte
Lüfterleistung). Der Regler kennt die Grenze nicht und kann sie nicht kennen.

Darum regelt er nicht auf den Zielwert, sondern auf den Rand eines Toleranzbands um ihn
herum — bei einem kühlenden Gerät auf die **obere** Kante (`target + tolerance`), bei
einem heizenden auf die **untere**. Liegt der Messwert auf der guten Seite dieser Kante,
wird die Abweichung negativ, der Integrator baut ab und der Ausgang **sinkt von selbst**,
bis das Gleichgewicht gerade noch am Rand steht: der kleinste Ausgang, der das Band hält.
Das ist gewöhnliche Reglermechanik, kein Suchverfahren.

`tolerance=0` (Vorgabe) ist das alte Verhalten: regeln auf den Punkt.

**Die Totzone hält nur den *Befehl* zurück, nicht die *Rechnung* (WP-482).** Bis
einschliesslich WP-480 lieferte ein Zyklus in der Totzone gar keinen Ausgang und liess
auch den I-Anteil unangetastet stehen — `output=None`, Zustand eingefroren. Genau das
verlängerte den Zustand, den das Toleranzband eigentlich auflösen sollte: geriet der
Regler aus der Sättigung direkt in die Totzone (an der Anlage beobachtet, WP-482 — eine
Abluft mit einem aufgelaufenen I-Anteil von 258 sprang von „läuft mit voller Kraft" auf
„Messwert nah genug" und blieb dort auf 100 % stehen, obwohl die Temperatur längst
wieder am Ziel war), bekam der I-Anteil nie die Chance abzubauen, die ihm ausserhalb der
Totzone zusteht. Seither rechnet `step()` **immer weiter** — Integral, Ausgang, alles,
mit demselben Anti-Windup wie sonst auch. Die Totzone ist nur noch ein Status
(`Hold.IN_DEADBAND`) am fertig gerechneten Ergebnis: „diese Abweichung ist nah genug,
dass ein neuer Befehl es vermutlich nicht wert ist." Ob er es tatsächlich nicht wert
ist, entscheidet der Aufrufer — an der Schrittweite des Geräts, nicht an dieser
Messgrösse (`Skip.NO_CHANGE`, `automation/engine.py`): der Verschleissschutz, den die
Totzone vorher allein trug, liegt jetzt dort, wo er hingehört.

**Anti-Windup auch von aussen.** Der Ausgang des Reglers ist ein *Vorschlag*: die
Safety Policy kann ihn begrenzen oder ganz blocken (§34), und bei Autonomie-Level 0
kommt gar nichts an der Hardware an (§3). Ohne Rückmeldung lädt sich der Integrator
in dieser Zeit weiter auf — und in dem Moment, in dem der Weg wieder frei ist,
springt der Ausgang. Das ist derselbe Fehler wie die innere Sättigung, nur mit einer
Ursache ausserhalb des Reglers. `step()` nimmt darum `applied` entgegen: den Ausgang,
den das Gerät tatsächlich führt. Weicht er vom zuletzt befohlenen ab, wird nicht
weiter integriert.

**Ein Ausgang, der nichts mehr bringt, wird gehalten statt gefahren (WP-538).** Das
Toleranzband löst nur den Fall, dass der Zielpunkt knapp unerreichbar ist. Liegt der
Messwert dauerhaft *weit* über der Bandkante (Lampenwärme grösser als das, was die Abluft
abführen kann), sitzt der Regler auf hohem Ausgang und holt nichts mehr heraus: am
2026-10-01 stand die Abluft elf Stunden auf 80 % bei 26,5 °C, danach lief derselbe Raum mit
Stufe 2 bei 26,6–27,0 °C — 60 Prozentpunkte weniger Abluft für etwa 0,1–0,5 K. Der
Scheduler meldet das seit WP-467 nur („Ziel unerreichbar“). Mit `futile_after_s > 0`
handelt der Regler selbst: war der Ausgang `futile_after_s` lang bei mindestens
`futile_trigger_output`, ohne dass die Abweichung um `futile_min_gain` kleiner wurde,
hält er den Ausgang bei `futile_output`. Freigegeben wird, sobald der Messwert die
Bandkante erreicht, sich die Abweichung um `futile_release_error` verschlechtert oder
`futile_max_hold_s` um ist (dann wird neu geprüft, ob mehr Ausgang inzwischen wieder etwas
bringt). Vorgabe `futile_after_s = 0`: aus, wie bisher.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, replace
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_DT_FACTOR = 5.0
"""Wie viele Sample-Intervalle eine einzelne Zeitlücke höchstens beitragen darf.

Fünf, damit ein einzelner ausgefallener Zyklus noch normal weiterläuft, eine
Betriebspause aber nicht als Regelabweichung verbucht wird.
"""


FOLLOW_TOLERANCE = 0.5
"""Ab welcher Abweichung zwischen befohlenem und tatsächlichem Ausgang der Regler
annimmt, dass sein Befehl nicht ankommt (in Prozentpunkten).

Nicht null: Treiber runden, und ein Gerät meldet 54,99 statt 55,0 zurück. Eine
Toleranz von null hätte den Integrator dauerhaft angehalten — der Regler hätte dann
gar keinen I-Anteil mehr.

**Das ist die Toleranz für Rundungsrauschen, nicht für Gerätestufen.** Ein Gerät mit
grober Schrittweite (z. B. eine AC-Infinity-Abluft mit zehn Stufen à 10 Prozentpunkte,
WP-348) weicht *systembedingt* um bis zu einer halben Stufe vom befohlenen Wert ab —
das ist kein „Befehl kommt nicht an", sondern erwartetes Runden auf die nächste Stufe.
Ohne Anpassung hielte `step()` bei jedem Zyklus fälschlich an: der Integrator käme nie
über eine bleibende Regelabweichung hinweg. Aufrufer mit einem gestuften Gerät müssen
darum `follow_tolerance` auf mindestens die halbe Schrittweite setzen.
"""


class Direction(enum.StrEnum):
    """Wie der Geräteausgang auf die Messgröße wirkt."""

    DIRECT = "direct"
    """Mehr Ausgang hebt den Messwert — Heizung, Befeuchter, CO2-Ventil."""

    INVERSE = "inverse"
    """Mehr Ausgang senkt den Messwert — Abluft, Klimagerät, Entfeuchter."""


class PidConfig(BaseModel):
    """Parameter eines Reglers (Spec §20: Kp, Ki, Kd, minimum, maximum, sample interval).

    **Welche** Größe geregelt wird, steht hier nicht: das sagt der Trigger der Regel
    (`trigger.key`, `trigger.zone`), und der Zielwert kommt aus der laufenden Phase
    (Spec §12 — Zielwerte nie hardcoden). Beides hier zu wiederholen hiesse, zwei
    Wahrheiten zu pflegen, die auseinanderlaufen können.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    direction: Direction
    """Ohne Standardwert: siehe Modul-Docstring. Wer sich hier vertut, merkt es an der
    Hardware — die Angabe wird darum erzwungen."""

    kp: float = Field(ge=0.0)
    ki: float = Field(default=0.0, ge=0.0)
    kd: float = Field(default=0.0, ge=0.0)

    sample_interval_s: float = Field(default=60.0, gt=0.0)
    """Früher als das rechnet der Regler nicht neu. Der Scheduler darf häufiger
    laufen — der Regler hält sein eigenes Intervall ein, damit der D-Anteil nicht von
    der Taktrate des Schedulers abhängt."""

    minimum: float = Field(default=0.0, ge=0.0, le=100.0)
    maximum: float = Field(default=100.0, ge=0.0, le=100.0)

    deadband: float = Field(default=0.0, ge=0.0)
    """Abweichung, innerhalb der der Regler sich als „am Ziel" betrachtet
    (`Hold.IN_DEADBAND`, siehe Modul-Docstring) — reine Statusmeldung für Anzeige und
    Erklärung.

    **Entscheidet seit WP-482 nicht mehr, ob ein Befehl verschickt wird.** Bis WP-480
    hielt dieser Wert sowohl die Rechnung als auch den Versand an; genau das liess den
    I-Anteil in der Totzone einfrieren, auch wenn er sich eigentlich hätte abbauen
    müssen. Ob ein neu berechneter Ausgang tatsächlich verschickt wird, entscheidet
    allein `Skip.NO_CHANGE` im Aufrufer, anhand der tatsächlichen Schrittweite des
    Geräts (`automation/engine.py`) — dort gehört der Verschleissschutz hin, nicht in
    diese Messgrössen-Abweichung."""

    tolerance: float = Field(default=0.0, ge=0.0)
    """Wie weit der Messwert vom Zielwert abweichen darf, ohne dass das als Fehler gilt
    (in der Einheit der Messgrösse) — und damit der Punkt, auf den tatsächlich geregelt
    wird (siehe Modul-Docstring).

    **Nicht mit `deadband` verwechseln.** Die Totzone sagt „nah genug, nichts ändern" und
    hält den Ausgang fest. Das Toleranzband verschiebt den Sollwert und lässt den Ausgang
    auf der guten Seite aktiv sinken. Wer hier null lässt, regelt auf den Zielpunkt — und
    fährt auf Anschlag, sobald der Punkt physikalisch nicht erreichbar ist."""

    confirm_cycles: int = Field(default=0, ge=0)
    """Wie viele **aufeinanderfolgende** Zyklen eine Ausgangsänderung übereinstimmend
    anfordern müssen, bevor sie tatsächlich verschickt wird (WP-500). `0` (Vorgabe):
    keine Änderung am bisherigen Verhalten, jede über `no_change_threshold`
    (`automation/engine.py`) hinausgehende Änderung geht sofort raus.

    **Für welchen Fall gedacht:** ein Gerät mit grober Schrittweite
    (`DeviceCapabilities.output_step`, z. B. 10 Prozentpunkte bei AC-Infinity-Controllern)
    kann einen einzelnen Messwert so weit über das Ziel hinausschiessen lassen, dass der
    nächste Zyklus sofort wieder zurückschaltet — ein Grenzzyklus, der `deadband`/
    `tolerance` nicht auflösen (an der Anlage belegt, WP-480/500: 261 Schaltungen in 30
    Stunden trotz auf das Zehnfache angehobener Totzone). Ein Wert > 0 verlangt, dass
    dieselbe Änderung mehrmals hintereinander gefordert wird, bevor sie zählt — ein
    einzelner Ausreisser reicht dann nicht mehr, ein anhaltender Bedarf schon.

    **Verzögert nur den Versand, nicht die Rechnung** (dieselbe Trennung wie bei
    `deadband`, siehe dort): der Regler integriert weiter, der Zähler lebt ausserhalb
    von `PidState`, in `automation/engine.py` (`_read_confirm_state`/
    `_write_controller_state`) — dieselbe Stelle, die auch `no_change_threshold` schon
    an der Geräteschrittweite bemisst, nicht an der Messgrösse."""

    futile_after_s: float = Field(default=0.0, ge=0.0)
    """Wie lange der Regler hoch fahren darf, ohne dass es etwas bringt, bevor er den
    Ausgang auf `futile_output` hält (WP-538, siehe Modul-Docstring). `0`: aus."""

    futile_trigger_output: float = Field(default=80.0, ge=0.0, le=100.0)
    """Ab welchem **geforderten** Ausgang (Prozent) der Regler als „am Anschlag“ zählt.
    Bewusst nicht `maximum`: Geräte-/Regelgrenzen (`Device.max_output`, `Constraints`)
    können tiefer liegen als `maximum`, dann würde ein Regler, der real auf der Grenze
    steht, nie erkannt."""

    futile_min_gain: float = Field(default=0.2, ge=0.0)
    """Um wie viel die Abweichung (in der Einheit der Messgrösse) in `futile_after_s` kleiner
    werden muss, damit der hohe Ausgang als wirksam gilt."""

    futile_output: float = Field(default=50.0, ge=0.0, le=100.0)
    """Ausgang in Prozent, auf dem gehalten wird, solange mehr nichts bringt."""

    futile_release_error: float = Field(default=1.5, gt=0.0)
    """Verschlechtert sich die Abweichung während des Haltens um so viel, wird sofort
    freigegeben und wieder voll geregelt."""

    futile_max_hold_s: float = Field(default=10800.0, gt=0.0)
    """Längstens so lange wird gehalten, danach wird neu geprüft."""

    @model_validator(mode="after")
    def _range_is_usable(self) -> Self:
        if self.minimum >= self.maximum:
            raise ValueError("minimum muss kleiner als maximum sein")
        if self.kp == 0.0 and self.ki == 0.0 and self.kd == 0.0:
            raise ValueError(
                "kp, ki und kd sind alle 0 — der Regler wuerde den Ausgang nie aendern"
            )
        if self.futile_after_s > 0.0 and not (
            self.minimum <= self.futile_output < self.futile_trigger_output
        ):
            raise ValueError(
                "futile_output muss im Ausgangsbereich und unter futile_trigger_output liegen"
            )
        return self

    def effective_target(self, target: float) -> float:
        """Der Punkt, auf den tatsächlich geregelt wird (siehe Modul-Docstring).

        Ein kühlendes Gerät (`INVERSE`) darf den Messwert bis zur oberen Kante steigen
        lassen, ein heizendes (`DIRECT`) bis zur unteren fallen — beide Male lautet die
        Regel „so wenig wie nötig, um gerade noch im Band zu bleiben"."""
        if self.tolerance == 0.0:
            return target
        if self.direction is Direction.INVERSE:
            return target + self.tolerance
        return target - self.tolerance

    def describe(self) -> str:
        band = f", Toleranz ±{self.tolerance:g}" if self.tolerance > 0.0 else ""
        return (
            f"PID {self.direction}, Kp={self.kp:g} Ki={self.ki:g} Kd={self.kd:g}, "
            f"{self.minimum:g}–{self.maximum:g} %{band}"
        )


@dataclass(frozen=True)
class PidState:
    """Was der Regler über Zyklen hinweg mitführen muss.

    Wird persistiert (`automation.controller_state`): ohne den Integrator fängt der
    Regler nach jedem Neustart bei null an, und der Ausgang springt. Genau das soll ein
    Integralanteil verhindern.
    """

    integral: float = 0.0
    last_measurement: float | None = None
    last_output: float | None = None
    elapsed_s: float = 0.0
    """Zeit seit der letzten Neuberechnung. Sammelt sich auf, wenn der Scheduler
    häufiger läuft als `sample_interval_s`."""

    pegged_s: float = 0.0
    """Wie lange der geforderte Ausgang ununterbrochen über `futile_trigger_output` lag,
    bei positiver Abweichung (WP-538)."""
    pegged_error: float | None = None
    """Abweichung zu Beginn des aktuellen Prüffensters (WP-538)."""
    futile_s: float | None = None
    """Seit wann gehalten wird; `None` = nicht im Haltezustand (WP-538)."""
    futile_error: float | None = None
    """Abweichung beim Eintritt in den Haltezustand (WP-538)."""

    def as_json(self) -> dict[str, float | None]:
        return {
            "integral": self.integral,
            "last_measurement": self.last_measurement,
            "last_output": self.last_output,
            "elapsed_s": self.elapsed_s,
            "pegged_s": self.pegged_s,
            "pegged_error": self.pegged_error,
            "futile_s": self.futile_s,
            "futile_error": self.futile_error,
        }

    @classmethod
    def from_json(cls, data: object) -> PidState:
        """Toleriert alles, was nicht passt.

        Der Zustand ist eine Optimierung, keine Wahrheit: ein unlesbarer Zustand darf
        die Regelung nicht anhalten. Der Regler fängt dann eben von vorn an — mit
        einem Sprung, aber laufend.
        """
        if not isinstance(data, dict):
            return cls()
        return cls(
            integral=_number(data.get("integral")) or 0.0,
            last_measurement=_number(data.get("last_measurement")),
            last_output=_number(data.get("last_output")),
            elapsed_s=_number(data.get("elapsed_s")) or 0.0,
            pegged_s=_number(data.get("pegged_s")) or 0.0,
            pegged_error=_number(data.get("pegged_error")),
            futile_s=_number(data.get("futile_s")),
            futile_error=_number(data.get("futile_error")),
        )


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


class Hold(enum.StrEnum):
    """Warum der Zyklus nichts an die Hardware geschickt hat."""

    TOO_SOON = "too_soon"
    """Das Sample-Intervall ist noch nicht um — es wurde gar nicht gerechnet,
    `output` ist deshalb `None`."""

    IN_DEADBAND = "in_deadband"
    """Die Abweichung liegt innerhalb der Totzone — reiner Status, kein früher
    Ausstieg mehr (WP-482). `output` ist trotzdem der echte, weitergerechnete Wert;
    ob er ans Gerät geht, entscheidet `Skip.NO_CHANGE` im Aufrufer anhand der
    tatsächlichen Schrittweite des Geräts, nicht dieser Regler."""


@dataclass(frozen=True)
class PidResult:
    """Ergebnis eines Zyklus."""

    output: float | None
    """Neuer Ausgang in Prozent. `None` **nur** bei `Hold.TOO_SOON` — bei
    `Hold.IN_DEADBAND` ist er der real weitergerechnete Wert (siehe dort)."""

    state: PidState
    """Immer der neue Zustand — auch bei `output is None`, denn die verstrichene Zeit
    und der Messwert wollen trotzdem gemerkt werden."""

    hold: Hold | None = None
    error: float = 0.0
    effective_target: float = 0.0
    """Der Punkt, auf den tatsächlich geregelt wurde — bei gesetzter Toleranz nicht der
    Zielwert der Phase, sondern die Bandkante. Die Begründung muss das sagen können,
    sonst steht in der Erklärung ein Zielwert, gegen den gar nicht geregelt wurde."""

    proportional: float = 0.0
    integral_term: float = 0.0
    derivative_term: float = 0.0
    saturated: bool = False

    futile: bool = False
    """Mehr Ausgang hat nichts gebracht, der Regler hält `futile_output` (WP-538).
    Zählt für den Wächter weiter als `saturated` — das Ziel ist unerreichbar."""
    futile_after_s: float = 0.0
    futile_min_gain: float = 0.0
    futile_output: float = 0.0

    not_following: bool = False
    """Das Gerät führt nicht, was befohlen wurde — begrenzt, blockiert oder defekt.
    Getrennt von `saturated`, weil die Ursache ausserhalb des Reglers liegt und die
    Erklärung das sagen muss."""

    def describe(self) -> str:
        """Erklärung im Format aus Spec §2 — ein PID-Ausgang ohne Aufschlüsselung ist
        eine Zahl, die niemand nachvollziehen kann."""
        if self.hold is Hold.TOO_SOON:
            return "Sample-Intervall noch nicht erreicht"
        parts = (
            f"Abweichung {self.error:+.2f} · "
            f"P {self.proportional:+.1f} I {self.integral_term:+.1f} "
            f"D {self.derivative_term:+.1f}"
        )
        if self.hold is Hold.IN_DEADBAND:
            parts += " · in der Totzone, Ausgang nur bei spürbarer Änderung geschickt"
        if self.futile:
            parts += (
                f" · Mehr Ausgang bringt nichts (unter {self.futile_min_gain:g} Besserung "
                f"in {self.futile_after_s / 60:.0f} min) — gehalten bei {self.futile_output:g} %"
            )
        elif self.not_following:
            parts += " · Gerät folgt dem Befehl nicht, Integrator angehalten"
        elif self.saturated:
            parts += " · Ausgang an der Grenze, Integrator angehalten"
        return parts


def step(
    config: PidConfig,
    state: PidState,
    *,
    measurement: float,
    target: float,
    dt_s: float,
    applied: float | None = None,
    follow_tolerance: float = FOLLOW_TOLERANCE,
) -> PidResult:
    """Einen Reglerzyklus rechnen.

    `dt_s` ist die Zeit seit dem letzten Aufruf — nicht seit der letzten
    Neuberechnung. Der Regler sammelt sie selbst auf, bis `sample_interval_s` erreicht
    ist; so darf der Scheduler in seinem eigenen Takt laufen (Spec §20).

    `applied` ist der Ausgang, den das Gerät gerade tatsächlich führt. Weicht er vom
    zuletzt befohlenen ab, integriert der Regler nicht weiter (siehe Modul-Docstring).
    Ohne Angabe verhält er sich wie bisher — für Aufrufer, die keine Rückmeldung
    haben.

    `follow_tolerance` ersetzt `FOLLOW_TOLERANCE` für Aufrufer, deren Gerät in
    Stufen statt stufenlos regelt (`DeviceCapabilities.output_step`) — siehe die
    Erklärung bei `FOLLOW_TOLERANCE`.
    """
    if dt_s < 0.0:
        # Rückwärts laufende Zeit gibt es nur bei Zeitumstellung oder falscher Uhr.
        # Den Zyklus dann zu überspringen ist harmlos; ihn zu rechnen nicht.
        return PidResult(output=None, state=state, hold=Hold.TOO_SOON)

    elapsed = state.elapsed_s + dt_s
    if elapsed < config.sample_interval_s:
        # `last_measurement` bleibt absichtlich stehen. Würde es hier mitlaufen,
        # rechnete der D-Anteil beim nächsten Zyklus die Änderung **eines** Ticks auf
        # die Zeit eines ganzen Sample-Intervalls — und fällt damit um den Faktor
        # aus, um den der Scheduler häufiger läuft als der Regler.
        return PidResult(output=None, state=replace(state, elapsed_s=elapsed), hold=Hold.TOO_SOON)

    # Siehe Modul-Docstring: eine lange Lücke darf nicht als Regelabweichung zählen.
    dt = min(elapsed, config.sample_interval_s * MAX_DT_FACTOR)

    # Geregelt wird auf die Bandkante, nicht auf den Zielpunkt (siehe Modul-Docstring).
    # Ohne Toleranz ist das derselbe Wert wie `target`.
    setpoint = config.effective_target(target)

    error = setpoint - measurement
    if config.direction is Direction.INVERSE:
        error = -error

    # `in_deadband` ist ab hier nur noch ein **Status**, kein früher Ausstieg mehr
    # (WP-482, Nachtrag zum Vorfall vom 22.09.: ein früher Ausstieg fror auch den
    # I-Anteil ein — stand er gerade an der Sättigungsgrenze, blieb der Ausgang dort
    # stehen, selbst wenn der Messwert längst zurückgekommen war und der I-Anteil sich
    # eigentlich hätte abbauen müssen. Weiterrechnen ist ungefährlich: der Ausgang
    # unten wird trotzdem nur verschickt, wenn er sich für das Gerät spürbar ändert
    # (`Skip.NO_CHANGE` in `automation/engine.py`, an der tatsächlichen Schrittweite
    # des Geräts orientiert) — der Verschleissschutz, den die Totzone bisher allein
    # trug, liegt jetzt dort. `> 0.0` bleibt wesentlich: ohne die Bedingung griffe der
    # Status auch bei `deadband=0`, sobald der Messwert genau auf dem Ziel liegt.
    in_deadband = config.deadband > 0.0 and abs(setpoint - measurement) <= config.deadband

    proportional = config.kp * error

    # D-Anteil auf den Messwert (siehe Modul-Docstring). Das Vorzeichen dreht sich
    # dadurch mit: steigt der Messwert, wirkt das wie eine sinkende Abweichung.
    derivative = 0.0
    if config.kd > 0.0 and state.last_measurement is not None:
        change = (measurement - state.last_measurement) / dt
        if config.direction is Direction.INVERSE:
            change = -change
        derivative = -config.kd * change

    # Erst ohne neuen I-Anteil rechnen, um zu sehen, ob der Ausgang sättigt.
    integral = state.integral
    candidate = proportional + config.ki * integral + derivative

    would_saturate_high = candidate >= config.maximum and error > 0.0
    would_saturate_low = candidate <= config.minimum and error < 0.0
    saturated = would_saturate_high or would_saturate_low

    # Der Befehl kommt nicht an: begrenzt, blockiert (Autonomie-Level 0) oder das
    # Gerät kann nicht. Weiterzuintegrieren hiesse, Abweichung zu sammeln, die dieser
    # Regler gerade gar nicht abbauen kann.
    not_following = (
        state.last_output is not None
        and applied is not None
        and abs(applied - state.last_output) > follow_tolerance
    )

    # Mehr Ausgang bringt nichts (WP-538, siehe Modul-Docstring). Gerechnet wird mit dem
    # **geforderten** Ausgang, nicht mit `applied`: Geräte- und Regelgrenzen können tiefer
    # liegen als `maximum`, ohne dass der Regler sie kennt.
    pegged_s = state.pegged_s
    pegged_error = state.pegged_error
    futile_s = state.futile_s
    futile_error = state.futile_error
    futile = False
    if config.futile_after_s > 0.0:
        demanded = min(max(candidate, config.minimum), config.maximum)
        if futile_s is not None and futile_error is not None:
            futile_s += dt
            if (
                error <= 0.0
                or error - futile_error >= config.futile_release_error
                or futile_s >= config.futile_max_hold_s
            ):
                futile_s = futile_error = pegged_error = None
                pegged_s = 0.0
            else:
                futile = True
        if not futile:
            if error > 0.0 and demanded >= config.futile_trigger_output:
                if pegged_error is None:
                    pegged_error, pegged_s = error, 0.0
                else:
                    pegged_s += dt
                if pegged_s >= config.futile_after_s:
                    if pegged_error - error < config.futile_min_gain:
                        futile, futile_s, futile_error = True, 0.0, error
                    else:  # es wirkt: Fenster neu beginnen
                        pegged_error, pegged_s = error, 0.0
            else:
                pegged_s, pegged_error = 0.0, None

    if not saturated and not not_following and not futile:
        integral += error * dt

    output = proportional + config.ki * integral + derivative
    clamped = min(max(output, config.minimum), config.maximum)
    if futile:
        clamped = min(clamped, config.futile_output)

    return PidResult(
        output=clamped,
        state=PidState(
            integral=integral,
            last_measurement=measurement,
            last_output=clamped,
            elapsed_s=0.0,
            pegged_s=pegged_s,
            pegged_error=pegged_error,
            futile_s=futile_s,
            futile_error=futile_error,
        ),
        hold=Hold.IN_DEADBAND if in_deadband else None,
        error=error,
        effective_target=setpoint,
        proportional=proportional,
        integral_term=config.ki * integral,
        derivative_term=derivative,
        saturated=saturated or futile,
        futile=futile,
        futile_after_s=config.futile_after_s,
        futile_min_gain=config.futile_min_gain,
        futile_output=config.futile_output,
        not_following=not_following,
    )
