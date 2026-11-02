"""Lichtplan einer Phase (Spec §12, §20).

`GrowPhase.light_schedule` gibt es seit dem ersten Datenmodell und der Seed füllt ihn
— gelesen hat ihn bisher nichts. Dieses Modul macht daraus einen Sollwert, den die
Automationsengine als Vorschlag ausgibt und das Actuation Gateway ausführt. Ein
zweiter Schaltpfad an der Engine vorbei wäre ein Bruch von ADR-0004, auch wenn er
näher läge: ein Lichtplan sieht aus wie etwas, das ein Cronjob erledigen könnte.

Wie beim PID-Regler (`pid.py`) ist das hier eine **reine Rechnung**: Uhrzeit hinein,
Prozent heraus. Kein Gerät, keine Datenbank, keine Uhr.

**Ramping ist linear.** „Sunrise" heisst hier nicht, dass eine Sonnenkurve nachgebildet
wird — eine LED hat ohnehin kein Spektrum, das sich mit dem Winkel ändert. Der Nutzen
liegt woanders: 190 W schlagartig an- oder abzuschalten ist ein Temperatursprung, den
keine Regelung vorwegnehmen kann (siehe die Szenarien in WP-011b, wo genau diese beiden
Minuten aus dem Bewertungsfenster fallen). Eine Rampe verteilt ihn.

**Die Rampe liegt innerhalb des Lichtfensters.** Um `on` beginnt sie bei 0 und
erreicht nach `ramp_min` den vollen Ausgang; vor `off` fällt sie so, dass sie **bei**
`off` 0 erreicht. Damit stimmt das Fenster mit dem überein, was auf dem Plan steht:
„an 06:00, aus 00:00" heisst, dass um 06:00 das Licht anfängt und um 00:00 aus ist.
Die Alternative — Rampe um den Schaltpunkt zentriert — hätte bedeutet, dass es schon
vor `on` hell wird, und das liest niemand so.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SECONDS_PER_DAY = 86_400


class LightSchedule(BaseModel):
    """Lichtplan einer Phase.

    Form in der Datenbank: `{"on": "06:00", "off": "00:00", "ramp_min": 15}`.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    on: time = Field(alias="on")
    off: time = Field(alias="off")

    ramp_min: float = Field(default=0.0, ge=0.0)
    """Dauer der Auf- und Abblende in Minuten. 0 heisst harter Schaltvorgang."""

    output: float = Field(default=100.0, gt=0.0, le=100.0)
    """Ausgang während der vollen Phase. Kein Grund für 0: ein Lichtplan mit 0 %
    ist ein Plan, der nie Licht macht — dann gehört er nicht in die Phase."""

    @model_validator(mode="before")
    @classmethod
    def _accept_yaml_booleans(cls, data: object) -> object:
        """Nimmt die von YAML 1.1 erzeugten Boolean-Schlüssel an.

        `on:` und `off:` werden dort zu `True`/`False`. Der Lichtplan kommt zwar aus
        JSONB und nicht aus YAML — aber er wird als YAML exportiert und importiert
        (Profile, §13), und ein Plan, der den Weg nach draussen nicht überlebt, ist
        keiner. Dieselbe Falle steht in `simulation/scenario.py`.
        """
        if not isinstance(data, dict):
            return data
        mapped = dict(data)
        for source, target in ((True, "on"), (False, "off"), ("on", "on"), ("off", "off")):
            if source in mapped and target not in mapped:
                mapped[target] = mapped.pop(source)
        return mapped

    @model_validator(mode="after")
    def _window_is_usable(self) -> Self:
        if self.on == self.off:
            # 24 Stunden Licht oder gar keins — beides ist plausibel, und genau darum
            # darf hier nicht geraten werden. Wer 24 Stunden will, schreibt
            # `on: 00:00, off: 23:59`.
            raise ValueError(
                "on und off sind gleich — das hiesse 24 Stunden Licht oder gar keins, "
                "und beides waere geraten. Für Dauerlicht 00:00 bis 23:59 eintragen."
            )
        if self.ramp_min * 60.0 * 2.0 > self.lit_seconds:
            raise ValueError(
                f"die beiden Rampen ({self.ramp_min:g} min je) passen nicht in ein "
                f"Lichtfenster von {self.lit_seconds / 3600.0:.2f} h"
            )
        return self

    # ── Rechnung ───────────────────────────────────────────────────────────────

    @property
    def lit_seconds(self) -> float:
        """Länge des Lichtfensters. Darf über Mitternacht gehen."""
        start = _seconds(self.on)
        end = _seconds(self.off)
        return end - start if end > start else end - start + SECONDS_PER_DAY

    def output_at(self, moment: datetime | time) -> float:
        """Sollausgang in Prozent zu einer Tageszeit."""
        now = _seconds(moment if isinstance(moment, time) else moment.time())
        start = _seconds(self.on)
        since_on = now - start if now >= start else now - start + SECONDS_PER_DAY

        lit = self.lit_seconds
        if since_on >= lit:
            return 0.0

        ramp = self.ramp_min * 60.0
        if ramp <= 0.0:
            return self.output

        if since_on < ramp:
            return self.output * (since_on / ramp)

        remaining = lit - since_on
        if remaining < ramp:
            return self.output * (remaining / ramp)

        return self.output

    def describe(self) -> str:
        ramp = f", {self.ramp_min:g} min Rampe" if self.ramp_min > 0 else ""
        return f"{self.on:%H:%M}–{self.off:%H:%M} auf {self.output:g} %{ramp}"


def _seconds(moment: time) -> float:
    return moment.hour * 3600.0 + moment.minute * 60.0 + moment.second


def schedule_from(raw: object) -> LightSchedule | None:
    """Liest den Lichtplan einer Phase, oder `None`.

    Ein leerer oder unlesbarer Plan ist kein Fehler, sondern der Normalfall: die
    meisten Phasen haben keinen. Eine kaputte Angabe **still** als „kein Plan" zu
    behandeln wäre allerdings schlecht — darum wirft `LightSchedule` selbst, und die
    Engine fängt das und meldet es als übersprungene Regel mit Grund.
    """
    if not isinstance(raw, dict) or not raw:
        return None
    return LightSchedule.model_validate(raw)
