"""Regelsprache der Automationsengine (Spec §17, §18, §19).

Eine Regel besteht aus Trigger, Conditions, Action, Constraints, Cooldown und Priority
— genau die Bestandteile aus §18. Sie ist **deterministisch** und kennt keine AI (§17).

Die zentrale Entscheidung dieses Moduls: **Hysterese ist für Schaltgeräte Pflicht.**
Spec §19 nennt ausdrücklich das Gegenbeispiel `ON < 55 / OFF > 55` — eine einzige
Schwelle lässt ein Gerät um den Grenzwert flattern, und jeder Schaltvorgang kostet
Lebensdauer. Das Schema lehnt eine solche Regel ab, statt sie zu erlauben und auf
Disziplin zu hoffen.

Eine Regel erzeugt nie eine Aktion an der Hardware, sondern einen **Vorschlag**. Den
führt das Actuation Gateway hinter der Safety Policy Engine aus (ADR-0004).
"""

from __future__ import annotations

import enum
from datetime import time
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from automation.pid import PidConfig
from devices.models import DeviceRole

MIN_HYSTERESIS_GAP = 1.0
"""Kleinster erlaubter Abstand zwischen Ein- und Ausschaltschwelle.

Ohne einen Mindestabstand liesse sich die Pflicht umgehen, indem man
`on_below=55.0, off_above=55.001` schreibt — formal zwei Schwellen, praktisch die
eine, die Spec §19 verbietet. Der Abstand ist in der Einheit der Messgröße.
"""


class Priority(enum.StrEnum):
    """Priorität einer Regel (Spec §18). Spiegelt `automation.models.Priority`."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return {
            Priority.LOW: 0,
            Priority.NORMAL: 1,
            Priority.HIGH: 2,
            Priority.CRITICAL: 3,
        }[self]


class Source(enum.StrEnum):
    """Woraus ein Trigger seinen Wert nimmt."""

    SENSOR = "sensor"
    """Ein Sensor-Typ, etwa `humidity` — der Rohwert."""

    METRIC = "metric"
    """Eine abgeleitete Kennzahl, etwa `vpd` oder `humidity_trend` (Spec §21)."""

    CLOCK = "clock"
    """Kein Messwert — die Uhr. Zwei Verwendungen: für den Lichtplan (Spec §12, mit
    `continuous`) steht, was zu tun ist, im Plan der Phase und nicht in einer
    Messung; für ein Uhrzeitfenster (mit `window`) ist die Uhrzeit selbst die
    Bedingung — „an von 22:00 bis 06:00". Ein `key` ist in beiden Fällen sinnlos
    und verboten; ein erfundener („`clock`") wäre eine Größe, die es nicht gibt."""


class Threshold(BaseModel):
    """Eine Schwelle.

    `above` und `below` sind **unabhängige** Bedingungen. Sind beide gesetzt, gilt die
    Schwelle als erfüllt, wenn der Wert über der einen **oder** unter der anderen
    liegt — also ausserhalb des Bereichs. Das ist die naheliegende Lesart der
    Feldnamen (`above: 62` heisst "über 62") und liefert die
    Ausserhalb-des-Bereichs-Bedingung gratis, die Alerting nach Spec §38 braucht.

    Für „innerhalb eines Bandes" wird die Bedingung umgekehrt formuliert oder eine
    zweite Regel geschrieben. Ein `between` mit derselben Feldbedeutung wäre
    verwirrend.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    above: float | None = None
    below: float | None = None

    release: float | None = None
    """Ab wann eine schon ausgelöste Regel loslässt (WP-433, „Halten“).

    Ohne `release` gilt die Regel nur, **solange** der Wert jenseits der Schwelle liegt. Bei
    einer Abluft, die die Feuchte um zwei Punkte drückt, ist das nach einer Minute vorbei —
    die Regel verstummt, ein kontinuierlicher Regler (PID) auf demselben Gerät setzt seinen
    eigenen Wert durch, die Feuchte steigt wieder, und der Ausgang pendelt.

    Mit `release` hält die Regel ihren Ausgang, solange er **anliegt** und der Wert noch
    nicht bis `release` zurückgekehrt ist: bei `above` bis der Wert **unter** `release`
    fällt (`release < above`), bei `below` bis er **über** `release` steigt (`release >
    below`). Nur mit genau einer Richtung — bei „ausserhalb eines Bandes“ wäre unklar,
    welche Seite gemeint ist.
    """

    @model_validator(mode="after")
    def _needs_a_direction(self) -> Self:
        if self.above is None and self.below is None:
            raise ValueError("above oder below angeben")
        if self.release is not None:
            if (self.above is None) == (self.below is None):
                raise ValueError("release braucht genau eine Richtung: above oder below")
            if self.above is not None and self.release >= self.above:
                raise ValueError("release muss unter above liegen")
            if self.below is not None and self.release <= self.below:
                raise ValueError("release muss über below liegen")
        return self

    def matches(self, value: float) -> bool:
        if self.above is not None and value > self.above:
            return True
        return self.below is not None and value < self.below

    def holds(self, value: float) -> bool:
        """Ist der Wert noch nicht bis `release` zurückgekehrt? Ohne `release`: nie."""
        if self.release is None:
            return False
        if self.above is not None:
            return value > self.release
        return value < self.release

    def describe(self) -> str:
        if self.above is not None and self.below is not None:
            return f"über {self.above:g} oder unter {self.below:g}"
        hold = ""
        if self.release is not None:
            hold = (
                f", gehalten bis {'unter' if self.above is not None else 'über'} {self.release:g}"
            )
        if self.above is not None:
            return f"über {self.above:g}{hold}"
        return f"unter {self.below:g}{hold}"


class Hysteresis(BaseModel):
    """Getrennte Ein- und Ausschaltschwellen (Spec §19).

    Zwei gültige Formen:

    * **Einschalten bei zu niedrig** — Luftbefeuchter: `on_below=52, off_above=57`.
      Das Beispiel aus §19.
    * **Einschalten bei zu hoch** — Entfeuchter oder Abluft: `on_above=65, off_below=60`.

    Ungültig ist alles, was auf eine gemeinsame Schwelle hinausläuft.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    on_below: float | None = None
    off_above: float | None = None
    on_above: float | None = None
    off_below: float | None = None

    min_gap: float = Field(default=MIN_HYSTERESIS_GAP, ge=0.01, le=MIN_HYSTERESIS_GAP)
    """Kleinster Abstand der beiden Schwellen. Die Vorgabe passt zu Prozent und Kelvin; für
    Messgrössen mit kleinem Wertebereich (VPD in kPa, Band 0,9–1,5) darf die Regel einen
    kleineren Abstand nennen — nie einen grösseren als die Vorgabe (WP-546c)."""

    @model_validator(mode="after")
    def _must_be_a_consistent_pair_with_a_gap(self) -> Self:
        low_form = self.on_below is not None and self.off_above is not None
        high_form = self.on_above is not None and self.off_below is not None

        if low_form and high_form:
            raise ValueError("nur eine der beiden Formen angeben")
        if not low_form and not high_form:
            raise ValueError(
                "Hysterese braucht ein Paar: on_below mit off_above, " "oder on_above mit off_below"
            )

        if low_form:
            assert self.on_below is not None and self.off_above is not None
            gap = self.off_above - self.on_below
        else:
            assert self.on_above is not None and self.off_below is not None
            gap = self.on_above - self.off_below

        if gap < self.min_gap:
            raise ValueError(
                f"Abstand zwischen Ein- und Ausschaltschwelle ist {gap:g}, "
                f"mindestens {self.min_gap:g} nötig — sonst flattert das Gerät "
                f"(Spec §19)"
            )
        return self

    @property
    def switches_on_when_low(self) -> bool:
        return self.on_below is not None

    def should_be_on(self, value: float, currently_on: bool) -> bool:
        """Ob das Gerät bei diesem Wert laufen soll.

        Der aktuelle Zustand entscheidet, welche Schwelle gilt — das ist der Kern der
        Hysterese. Er wird aus dem Gerät gelesen, nicht in der Regel gespeichert: so
        korrigiert sich die Entscheidung selbst, wenn jemand von Hand geschaltet hat.
        """
        if self.switches_on_when_low:
            assert self.on_below is not None and self.off_above is not None
            if currently_on:
                return value <= self.off_above
            return value < self.on_below

        assert self.on_above is not None and self.off_below is not None
        if currently_on:
            return value >= self.off_below
        return value > self.on_above

    def release_point(self) -> float | None:
        """Der Messwert, bei dem das laufende Gerät wieder ausschalten darf (WP-468).

        Für den Wächter aus WP-467: Liegt dieser Punkt ausserhalb dessen, was die Umgebung
        zulässt, läuft das Gerät für immer — der Befeuchter aus WP-466 sollte über 68,4 %
        abschalten, gegen die auf Anschlag laufende Abluft kam die Luft aber nie über 65 %.
        """
        return self.off_above if self.switches_on_when_low else self.off_below

    def describe(self) -> str:
        if self.switches_on_when_low:
            return f"an unter {self.on_below:g}, aus über {self.off_above:g}"
        return f"an über {self.on_above:g}, aus unter {self.off_below:g}"


class Combine(enum.StrEnum):
    """Wie eine zweite Bedingung mit dem Haupttrigger verknüpft wird (WP-296, WP-297).

    Beide Werte nutzen denselben Baustein (`Hysteresis.should_be_on()` je Bedingung,
    mit demselben `currently_on`) — nur die Verknüpfung der beiden Ergebnisse
    unterscheidet sich, und jede Richtung ergibt die andere gratis mit:
    """

    AND_ON_OR_OFF = "and_on_or_off"
    """**UND fürs Einschalten, ODER fürs Ausschalten** (WP-296) — beide Bedingungen
    müssen "an" verlangen, damit das Gerät läuft; eine reicht zum Abschalten.
    Anlass: ein Ablüfter, der nur läuft, wenn Feuchte UND Temperatur zu hoch sind."""

    OR_ON_AND_OFF = "or_on_and_off"
    """**ODER fürs Einschalten, UND fürs Ausschalten** (WP-297) — eine der beiden
    Bedingungen reicht, damit das Gerät läuft; beide müssen "aus" verlangen, damit
    es abschaltet. Anlass: derselbe Ablüfter soll auch bei reiner Hitze ohne hohe
    Feuchte kühlen — mit `AND_ON_OR_OFF` bliebe er dafür stumm, weil die
    UND-Bedingung Feuchte immer mitverlangt."""


class SecondaryCondition(BaseModel):
    """Zweite, unabhängige Hysterese-Bedingung, per `combine` mit dem Haupttrigger
    verknüpft (WP-296, WP-297).

    **Warum das eine eigene Bedingung im selben Trigger ist, statt zweier Regeln
    auf demselben Gerät.** Eine Hysterese-Regel schlägt nur in dem Zyklus etwas vor,
    in dem sich ihr gewünschter Zustand vom aktuellen unterscheidet
    (`Hysteresis.should_be_on`, ausgewertet in
    `RuleEngine._evaluate_for_device`) — bleibt eine Bedingung unverändert erfüllt,
    meldet sich die Regel in diesem Zyklus gar nicht. Zwei getrennte Regeln auf
    demselben Gerät können sich deshalb nicht zuverlässig zu einer gemeinsamen
    Ein-/Ausschaltlogik zusammensetzen: fällt eine Bedingung weg, während die andere
    unverändert "an" sagt, schlägt nur die wegfallende Regel etwas vor — und ohne
    konkurrierenden Vorschlag gewinnt sie per Default, auch wenn sie eigentlich
    verlieren müsste. Das gilt in **beiden** Richtungen und war der Anlass für
    beide Arbeitspakete:

    * **WP-296, `AND_ON_OR_OFF`:** Ablüfter läuft nur, wenn Feuchte UND Temperatur
      zu hoch sind. Zwei Regeln hätten das Gerät fälschlich an hängen lassen, wenn
      eine Bedingung wegfällt, während die andere weiter "an" sagt.
    * **WP-297, `OR_ON_AND_OFF`:** derselbe Ablüfter soll zusätzlich bei reiner
      Hitze ohne hohe Feuchte kühlen. Zwei getrennte Regeln (eine je Messgröße)
      hätten das Gerät fälschlich **aus**geschaltet, sobald die Feuchte-Regel für
      sich allein "aus" verlangt, während die Temperatur-Regel unverändert "an"
      sagt — exakt der Fehler, den ein direkter Versuch mit zwei Automationen auf
      demselben Gerät live gezeigt hat.

    Die Lösung bleibt in beiden Fällen bei `Hysteresis.should_be_on()` je
    Bedingung, mit demselben `currently_on` aufgerufen — nur die Verknüpfung der
    beiden Ergebnisse wechselt mit `combine` zwischen UND und ODER (siehe `Combine`).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Source = Source.SENSOR
    key: str = Field(min_length=1)
    zone: str | None = None
    hysteresis: Hysteresis
    combine: Combine = Combine.AND_ON_OR_OFF

    def describe(self) -> str:
        where = f" in {self.zone}" if self.zone else ""
        return f"{self.key}{where} {self.hysteresis.describe()}"


class Trigger(BaseModel):
    """Was eine Regel auslöst (Spec §18)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Source = Source.SENSOR
    key: str | None = Field(default=None, min_length=1)
    """Sensor-Typ (`humidity`) oder Kennzahl (`vpd`, `humidity_trend`).

    Nur bei `source: clock` weggelassen — dort gibt es keinen Messwert."""

    zone: str | None = None
    """Zonen-Schlüssel. Ohne Angabe gilt der erste gefundene Wert dieser Größe."""

    threshold: Threshold | None = None
    hysteresis: Hysteresis | None = None

    secondary: SecondaryCondition | None = None
    """Zweite Bedingung, UND-verknüpft fürs Einschalten, ODER fürs Ausschalten
    (WP-296) — siehe `SecondaryCondition`. Nur zusammen mit `hysteresis` erlaubt,
    nie mit `threshold`/`continuous`/`window` (die kennen kein "aus", mit dem sich
    ein ODER überhaupt verknüpfen liesse)."""

    window: tuple[time, time] | None = None
    """Uhrzeitfenster, darf über Mitternacht gehen. Nur mit `source: clock`.

    Anders als `Conditions.time_between`, das einen bestehenden Trigger nur
    **einschränkt**, ist dies der Trigger selbst: innerhalb des Fensters ist die
    Bedingung erfüllt, ausserhalb nicht — mit einer schaltenden Aktion (`power`)
    ergibt das „an von X bis Y, sonst aus" ohne Messwert und ohne Lichtplan.

    Keine Hysterese nötig: Spec §19 begründet die Pflichtschwelle damit, dass ein
    Messwert um eine einzelne Schwelle **flattern** kann. Ein Uhrzeitfenster hat
    zwei feste Grenzen und genau zwei Übergänge am Tag — es gibt nichts, das
    flattern könnte.
    """

    continuous: bool = False
    """Keine Schwelle — die Regel greift, sobald ein Wert vorliegt.

    Zwei Verwendungen:

    * **Stetige Regler** (Spec §20): ein PID-Regler **ist** die Entscheidung, wann und
      wie weit gestellt wird. Ihn hinter eine Schwelle zu setzen würde ihn genau auf
      der Seite abschalten, auf der er die Abweichung gerade abbaut.
    * **Grundlast** — ein fester Ausgang, den eine Phase vorschreibt. Der Anlass ist die
      Umluft (WP-084): sie regelt nichts, sondern hält die Grenzschicht am Blatt in
      Bewegung, und dafür muss sie **laufen**, nicht auf einen Messwert warten. Eine
      Schwelle dafür zu erfinden („über -273 °C") wäre eine Lüge im Protokoll.

    Wiederholung ist dabei kein Problem: die Engine meldet `NO_CHANGE`, sobald der
    Ausgang schon stimmt. **Nicht** erlaubt ist `continuous` mit `delta` — das würde
    bei jedem Zyklus erneut aufschlagen und den Ausgang unbegrenzt hochtreiben.
    """

    @model_validator(mode="after")
    def _exactly_one_form(self) -> Self:
        given = [
            self.threshold is not None,
            self.hysteresis is not None,
            self.continuous,
            self.window is not None,
        ]
        if sum(given) != 1:
            raise ValueError(
                "genau eines von threshold, hysteresis, continuous oder window angeben"
            )
        if self.source is Source.CLOCK:
            if self.key is not None:
                raise ValueError("source 'clock' hat keinen key — es gibt keinen Messwert")
            if not self.continuous and self.window is None:
                raise ValueError(
                    "source 'clock' braucht continuous oder window — eine Schwelle auf "
                    "der Uhr gibt es nicht"
                )
        elif self.window is not None:
            raise ValueError("window ergibt nur mit source 'clock' Sinn")
        elif self.key is None:
            raise ValueError(f"source '{self.source}' braucht einen key")
        if self.secondary is not None and self.hysteresis is None:
            raise ValueError(
                "secondary ergibt nur zusammen mit hysteresis Sinn — threshold, "
                "continuous und window kennen kein 'aus', mit dem sich ein ODER "
                "überhaupt verknüpfen liesse (WP-296)"
            )
        return self

    def describe(self) -> str:
        where = f" in {self.zone}" if self.zone else ""
        if self.source is Source.CLOCK:
            if self.window is not None:
                start, end = self.window
                return f"die Uhr zwischen {start:%H:%M} und {end:%H:%M} steht"
            return "die Uhr läuft"
        if self.continuous:
            return f"{self.key}{where} vorliegt"
        what = self.threshold or self.hysteresis
        assert what is not None
        text = f"{self.key}{where} {what.describe()}"
        if self.secondary is not None:
            joiner = "ODER" if self.secondary.combine is Combine.OR_ON_AND_OFF else "UND"
            text += f" {joiner} {self.secondary.describe()}"
        return text


class LightState(enum.StrEnum):
    ON = "on"
    OFF = "off"


class TrendCondition(BaseModel):
    """Bedingung auf einen Trend (Spec §17: `humidity_trend > +1 % / 10min`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(min_length=1)
    zone: str | None = None
    threshold: Threshold


class Conditions(BaseModel):
    """Zusätzliche Bedingungen (Spec §17, §18).

    Alle gesetzten Bedingungen müssen zutreffen. Eine nicht gesetzte Bedingung
    schränkt nicht ein — ein leeres Objekt heißt „immer".
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    phase: str | None = None
    lights: LightState | None = None
    time_between: tuple[time, time] | None = None
    """Uhrzeitfenster, darf über Mitternacht gehen."""

    trend: TrendCondition | None = None
    metric: TrendCondition | None = None
    """Bedingung auf eine abgeleitete Kennzahl — dieselbe Form wie `trend`."""

    def describe(self) -> str:
        parts: list[str] = []
        if self.phase:
            parts.append(f"Phase {self.phase}")
        if self.lights:
            parts.append(f"Licht {self.lights.value}")
        if self.time_between:
            start, end = self.time_between
            parts.append(f"{start:%H:%M}–{end:%H:%M}")
        for label, condition in (("Trend", self.trend), ("Kennzahl", self.metric)):
            if condition is not None:
                parts.append(f"{label} {condition.key} {condition.threshold.describe()}")
        return ", ".join(parts) if parts else "immer"


class LightAction(BaseModel):
    """Dem Lichtplan der laufenden Phase folgen (Spec §12, §20).

    Der Plan selbst steht **nicht** hier, sondern in `GrowPhase.light_schedule`. Die
    Regel sagt nur, welches Gerät ihm folgt — das kann die Phase nicht wissen, sie
    kennt keine Geräte-IDs. Denselben Schnitt hat die PID-Aktion: Parameter in der
    Regel, Zielwert in der Phase.

    Warum überhaupt eine Regel und nicht automatisch jedes Licht-Gerät? Weil ein
    Gerät, das ohne Regel geschaltet wird, im Protokoll nicht erklärbar ist. Jede
    Aktion soll auf etwas zurückführbar sein, das jemand angelegt hat (Spec §2).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    maximum: float = Field(default=100.0, gt=0.0, le=100.0)
    """Obergrenze für diesen Ausgang, als Anteil des Plans.

    Damit lässt sich ein Gerät dimmen, ohne den Plan der Phase zu ändern — etwa
    wenn zwei Lampen an einem Plan hängen und eine kleiner ist. Ohne die Angabe gilt
    der Plan unverändert.
    """

    def describe(self) -> str:
        cap = f", höchstens {self.maximum:g} %" if self.maximum < 100.0 else ""
        return f"dem Lichtplan der Phase{cap}"


class Action(BaseModel):
    """Was die Regel bewirken soll (Spec §18)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device: str | None = Field(default=None, min_length=1)
    """Genau eines von `device` oder `role` (WP-267)."""

    role: DeviceRole | None = None
    """Wirkt auf **jedes** Gerät dieser Rolle im Grow, unabhängig voneinander — die
    „Gruppe von Geräten" aus dem Benutzerauftrag ist hier keine neue Struktur, sondern
    dieselbe Rolle, die `Device.role` (WP-083) ohnehin schon mehreren Geräten geben
    darf (zwei Umluftventilatoren). Nur mit `power` oder `output` kombinierbar — ein
    Regler (`pid`) hält seinen Zustand je Regel, nicht je Gerät, und bräuchte dafür
    eine eigene, hier bewusst nicht gebaute Erweiterung."""

    output: float | None = Field(default=None, ge=0.0, le=100.0)
    """Absoluter Ausgang in Prozent."""

    delta: float | None = Field(default=None, ge=-100.0, le=100.0)
    """Relative Änderung in Prozentpunkten (Spec §17: `exhaust += 10 %`)."""

    power: bool | None = None
    """Nur schalten, ohne Ausgang zu setzen — für ON/OFF-Geräte mit Hysterese."""

    pid: PidConfig | None = None
    """Stetige Regelung (Spec §20). Der Ausgang ergibt sich aus der Abweichung zum
    Zielwert der laufenden **Phase** — die Regel nennt ihn nicht, sonst stünde ein
    Zielwert im Code statt in der Konfiguration (Spec §12)."""

    light: LightAction | None = None
    """Dem Lichtplan der laufenden Phase folgen (Spec §12)."""

    duration_s: int | None = Field(default=None, ge=1)
    """Wie lange die Aktion gelten soll (Spec §3, Level 3: „Duration 30 minutes").
    Danach fällt das Gerät auf den Zustand vor der Aktion zurück. Das Zurückfallen
    setzt das Actuation Gateway um (WP-012)."""

    @model_validator(mode="after")
    def _exactly_one_effect(self) -> Self:
        if (self.device is not None) == (self.role is not None):
            raise ValueError("genau eines von device oder role angeben")
        if self.role is not None and (self.pid is not None or self.light is not None):
            raise ValueError(
                "role ist nur mit power oder output kombinierbar — ein Regler (pid) "
                "hält seinen Zustand je Regel, nicht je Gerät, und ein Lichtplan "
                "(light) meldet sein Ziel-Gerät nach aussen; beides bräuchte für ein "
                "Rollen-Ziel eine eigene, hier bewusst nicht gebaute Erweiterung "
                "(WP-267)"
            )
        given = [
            self.output is not None,
            self.delta is not None,
            self.power is not None,
            self.pid is not None,
            self.light is not None,
        ]
        if sum(given) != 1:
            raise ValueError("genau eines von output, delta, power, pid oder light angeben")
        if self.light is not None and self.duration_s is not None:
            raise ValueError(
                "ein Lichtplan und duration_s passen nicht zusammen — der Plan gilt "
                "fortlaufend, ein Rückfall auf den Zustand davor würde ihn im nächsten "
                "Zyklus wieder aufheben"
            )
        if self.pid is not None and self.duration_s is not None:
            raise ValueError(
                "ein PID-Regler und duration_s passen nicht zusammen — der Regler "
                "stellt fortlaufend nach, ein Rückfall auf den Zustand davor würde "
                "ihn im nächsten Zyklus wieder aufheben"
            )
        return self

    def describe(self) -> str:
        if self.device is not None:
            target = self.device
        else:
            assert self.role is not None  # das Schema erzwingt genau eines von beiden
            target = f"Rolle '{self.role.value}'"
        if self.output is not None:
            text = f"{target} auf {self.output:g} %"
        elif self.delta is not None:
            text = f"{target} um {self.delta:+g} Prozentpunkte"
        elif self.pid is not None:
            text = f"{target} nach {self.pid.describe()}"
        elif self.light is not None:
            text = f"{target} folgt {self.light.describe()}"
        else:
            text = f"{target} {'ein' if self.power else 'aus'}"
        if self.duration_s:
            text += f" für {self.duration_s // 60} min"
        return text


class Constraints(BaseModel):
    """Grenzen, die die Regel selbst einhält (Spec §18).

    Nicht zu verwechseln mit der Safety Policy (§34/§35): diese hier gehören zur
    Regel, jene gelten für **jede** Aktion und stehen an der Hardware-Grenze.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    min_output: float | None = Field(default=None, ge=0.0, le=100.0)
    max_output: float | None = Field(default=None, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if (
            self.min_output is not None
            and self.max_output is not None
            and self.min_output > self.max_output
        ):
            raise ValueError("min_output darf nicht größer als max_output sein")
        return self

    def clamp(self, output: float) -> float:
        if self.min_output is not None:
            output = max(output, self.min_output)
        if self.max_output is not None:
            output = min(output, self.max_output)
        return output


class Rule(BaseModel):
    """Eine vollständige Regel (Spec §18)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    enabled: bool = True

    trigger: Trigger
    conditions: Conditions = Field(default_factory=Conditions)
    action: Action
    constraints: Constraints = Field(default_factory=Constraints)

    cooldown_s: int = Field(default=300, ge=0)
    priority: Priority = Priority.NORMAL

    @model_validator(mode="after")
    def _switching_actions_need_hysteresis(self) -> Self:
        """Erzwingt Spec §19.

        Eine Regel, die ein Gerät ein- oder ausschaltet, braucht getrennte Schwellen.
        Mit einer einzigen Schwelle flattert das Gerät um den Grenzwert, und jeder
        Schaltvorgang kostet Lebensdauer.

        Ein absoluter oder relativer Ausgang ist davon nicht betroffen: dort führt eine
        Schwelle zu einem stetigen Stellwert, nicht zu einem Schaltspiel.
        """
        if (
            self.action.power is not None
            and self.trigger.hysteresis is None
            and self.trigger.window is None
        ):
            raise ValueError(
                "eine schaltende Aktion (power) braucht eine Hysterese oder ein "
                "Zeitfenster im Trigger — eine einzige Schwelle laesst das Gerät "
                "flattern (Spec §19)"
            )
        if self.trigger.window is not None and self.action.power is None:
            raise ValueError(
                "ein Zeitfenster-Trigger ergibt nur mit einer schaltenden Aktion "
                "(power) Sinn — ausserhalb des Fensters gibt es sonst keinen "
                "definierten Zustand, auf den die Regel zurückfällt"
            )
        if self.action.pid is not None and not self.trigger.continuous:
            raise ValueError(
                "ein PID-Regler braucht einen Trigger mit continuous — hinter einer "
                "Schwelle würde er genau dann abschalten, wenn er die Abweichung "
                "gerade abbaut (Spec §20)"
            )
        if self.action.pid is not None and self.cooldown_s != 0:
            raise ValueError(
                "ein PID-Regler braucht cooldown_s = 0 — er hat sein eigenes "
                "sample_interval_s, und zwei Zeitschranken übereinander machen die "
                "wirksame unlesbar (Spec §20)"
            )
        if self.action.light is not None and self.trigger.source is not Source.CLOCK:
            raise ValueError(
                "eine Lichtplan-Aktion braucht einen Trigger mit source 'clock' — der "
                "Plan haengt an der Uhrzeit, nicht an einem Messwert (Spec §12)"
            )
        if (
            self.action.light is None
            and self.trigger.source is Source.CLOCK
            and self.trigger.window is None
        ):
            raise ValueError(
                "source 'clock' ohne window ergibt nur mit einer Lichtplan-Aktion "
                "Sinn — sonst würde die Regel bei jedem Zyklus dasselbe tun, "
                "unabhängig von allem"
            )
        if self.action.light is not None and self.cooldown_s != 0:
            raise ValueError(
                "eine Lichtplan-Aktion braucht cooldown_s = 0 — ein Cooldown würde die "
                "Rampe in Stufen zerlegen"
            )
        if self.trigger.continuous and self.action.delta is not None:
            raise ValueError(
                "ein Trigger ohne Schwelle (continuous) und eine relative Änderung "
                "(delta) passen nicht zusammen — die Regel würde bei jedem Zyklus "
                "erneut aufschlagen und den Ausgang unbegrenzt hochtreiben"
            )
        return self

    def describe(self) -> str:
        """Einzeiler für Protokoll und Oberfläche."""
        return (
            f"{self.name}: wenn {self.trigger.describe()} "
            f"({self.conditions.describe()}) dann {self.action.describe()}"
        )


def rule_from_row(row: Any) -> Rule:
    """Baut eine `Rule` aus einer `automation`-Zeile.

    Die Spalten liegen als JSON, damit sich die Regelsprache ohne Migration
    weiterentwickeln kann (siehe `automation.models.Automation`).
    """
    trigger = dict(row.trigger)
    if row.hysteresis:
        # Historisch liegt die Hysterese in einer eigenen Spalte; im Schema gehört
        # sie zum Trigger, weil sie eine Schwellenform ist.
        trigger = {**trigger, "hysteresis": dict(row.hysteresis)}
    return Rule(
        name=row.name,
        description=row.description,
        enabled=row.enabled,
        trigger=Trigger.model_validate(trigger),
        conditions=Conditions.model_validate(dict(row.conditions)),
        action=Action.model_validate(dict(row.action)),
        constraints=Constraints.model_validate(dict(row.constraints)),
        cooldown_s=row.cooldown_s,
        priority=Priority(row.priority.value),
    )


def rule_to_columns(rule: Rule) -> dict[str, Any]:
    """Zerlegt eine `Rule` in die Spalten der Tabelle `automation`."""
    trigger = rule.trigger.model_dump(mode="json", exclude_none=True)
    hysteresis = trigger.pop("hysteresis", {})
    return {
        "name": rule.name,
        "description": rule.description,
        "enabled": rule.enabled,
        "trigger": trigger,
        "conditions": rule.conditions.model_dump(mode="json", exclude_none=True),
        "action": rule.action.model_dump(mode="json", exclude_none=True),
        "constraints": rule.constraints.model_dump(mode="json", exclude_none=True),
        "hysteresis": hysteresis,
        "cooldown_s": rule.cooldown_s,
    }
