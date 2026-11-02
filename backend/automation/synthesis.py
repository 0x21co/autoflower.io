"""Regelsynthese: aus Phase, Rollen und Geräten wird ein Regelsatz (WP-084, Spec §12, §17–§20).

**Der AI-Modus erzeugt keine Schaltbefehle. Er erzeugt Regeln.** Das ist die tragende
Entscheidung des ganzen Entwurfs
(`https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md` §2), und
dieses Modul ist die Stelle, an der sie eingelöst wird. Was hier herauskommt, sind ganz gewöhnliche
`Rule`-Objekte; ausgeführt werden sie von der vorhandenen Rule Engine hinter der Safety
Policy Engine. **Es entsteht kein zweiter Pfad zur Hardware.**

Drei Eigenschaften folgen daraus, und alle drei sind der Grund für den Aufbau:

* **Nachrechenbar.** `synthesize` ist eine reine Funktion — keine Datenbank, keine Uhr,
  kein Zufall. Dieselbe Phase am selben Tag mit denselben Geräten ergibt immer denselben
  Regelsatz. §17 verlangt genau das von der Automation, und ein Modus, der sich davon
  ausnimmt, wäre keine Automation mehr.
* **Lesbar.** Jede erzeugte Regel hat einen Klartext (`Rule.describe()`), und jede
  Schwelle ist bis zu ihrer Herkunft rückverfolgbar. „Warum lief die Abluft?" hat damit
  eine Antwort, die man aufschreiben kann (§2).
* **Prüfbar ohne Hardware** (§49).

## Was hier *nicht* passiert

Nichts wird gespeichert und nichts geschaltet. Das Anlegen der `Automation`-Zeilen und
das Ein- und Ausschalten des Modus sind WP-085.

## Nicht geregelt, mit Absicht

`PUMP` und `CO2` (Entwurf §6.4). Bewässerung bleibt von Hand, solange WP-079 offen ist —
die Höchstlaufzeit blockiert dort nur den nächsten Wunsch und schaltet eine laufende
Pumpe nicht ab. CO2 wird überwacht statt dosiert; ohne Messung dosieren ist bei CO2 eine
Personengefahr. `pH` und `EC` stehen aus demselben Grund nur in den Zielbereichen: ein
Zielbereich, der beobachtet wird, ist ehrlich; einer, der halb geregelt wird, gefährlich.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time
from typing import Any

from automation.lighting import schedule_from
from automation.pid import Direction, PidConfig
from automation.rules import (
    MIN_HYSTERESIS_GAP,
    Action,
    Conditions,
    Constraints,
    Hysteresis,
    LightAction,
    LightState,
    Priority,
    Rule,
    Source,
    Threshold,
    Trigger,
)
from core.psychrometrics import leaf_vpd as leaf_vpd_kpa
from core.psychrometrics import saturation_vapor_pressure
from core.psychrometrics import temperature_for_air_vpd as air_temperature_for_vpd
from devices.models import ControlMode, Device, DeviceRole
from grow.phase_templates import targets_for_day

RULE_PREFIX = "ai"
"""Namenspräfix jeder synthetisierten Regel.

Damit ist in jeder Liste und in jedem Protokolleintrag auf einen Blick zu sehen, welche
Regeln der Modus gemacht hat und welche ein Mensch. WP-085 löscht beim Neuaufbau **nur**
diese — von Hand angelegte Regeln bleiben unangetastet.
"""

ALL_DAY_WINDOW = (time(0, 0), time(23, 59, 59))
"""Uhrzeitfenster für eine schaltende Grundlast, die durchgehend laufen soll.

Spec §19 verlangt für jede schaltende Aktion (`power`) eine Hysterese oder ein
Fenster — eine einzige Schwelle liesse das Gerät um sie herum flattern. Eine
Grundlast hat aber gar keinen Messwert, um den sie flattern könnte (`continuous`
ist deshalb bei einem stetigen Ausgang erlaubt, siehe `Trigger.continuous`); für
ein Ein/Aus-Gerät bleibt als gültige Form nur ein Zeitfenster, das den ganzen Tag
abdeckt — durchgehend an, ohne einen Messwert zu behaupten, den es nicht gibt.
"""

LEADING_METRICS = ("vpd", "temperature+humidity", "vpd_all_actuators")

PID_TUNING_FIELDS = (
    "temperature_kp",
    "temperature_ki",
    "temperature_kd",
    "temperature_deadband",
    "temperature_tolerance",
    "humidity_kp",
    "humidity_ki",
    "humidity_kd",
    "humidity_deadband",
    "humidity_tolerance",
    "humidity_confirm_cycles",
)
"""Die `SynthesisConfig`-Felder, die ein Regler-Feintuning-Formular bearbeiten darf
(WP-479). Absichtlich eine eigene, kleine Liste statt `__dataclass_fields__` — die
Formularfelder eines Benutzers sollen nicht heimlich mitwachsen, nur weil jemand der
Konfiguration ein neues, unrelated Feld hinzufügt (z. B. `humidity_boost_output`)."""
"""Gültige Werte für `SynthesisConfig.leading_metric` — eine Stelle, die sowohl die
Synthese als auch die Eingabevalidierung (`api.v1.ai_mode`) kennt, statt die beiden
Zeichenketten an zwei Stellen zu wiederholen."""

DEFAULT_LEAF_OFFSET_K = 2.0
"""Wieviel kühler ein Blatt unter LED ist als die Luft, wenn es niemand misst.

Die Literatur nennt 1–3 K (2–5 °F). **Ein geschätzter Offset wird gemeldet** (siehe
`SynthesisResult.notes`): eine VPD aus einer geratenen Blatttemperatur ist eine
Schätzung und soll nicht aussehen wie eine Messung.
"""


@dataclass(frozen=True)
class SynthesisConfig:
    """Was der Benutzer je Anlage einstellt — nicht je Rezept.

    Die Reglerbeiwerte stehen hier und nicht in einer Konstante im Regelcode: sie hängen
    an der Box (Volumen, Lüftergrösse), nicht an der Pflanze. Sie sind **keine
    Zielwerte** — die kommen aus der Phase (§12) — aber einstellbar gehören sie trotzdem.
    """

    leading_metric: str = "vpd"
    """`vpd` (Standard, beschlossen), `temperature+humidity` oder `vpd_all_actuators`
    (siehe `LEADING_METRICS`).

    Bei `vpd` wird das Feuchte-Sollband aus dem VPD-Ziel zurückgerechnet (siehe
    `humidity_band_for_vpd`). Temperatur und Feuchte sind bei fester VPD nicht
    unabhängig — wer beide getrennt regelt, bekommt zwei Regler, die gegeneinander
    arbeiten. Ein Betreiber, der ein Referenzgerät (z. B. AC Infinity) mit fester
    Feuchte-Zielgrösse gewohnt ist, bekommt mit `vpd` einen anderen effektiven
    Zielwert als den eingetragenen — siehe `automation.ai_mode.set_leading_metric`
    für die je-Grow-Einstellung (WP-471).

    `vpd_all_actuators` (WP-497) geht einen Schritt weiter, wie AC Infinitys eigener
    VPD-gesteuerter Heizer ("ThermoForge"): zusätzlich zur Feuchte wird auch das
    Temperaturband aus demselben VPD-Ziel zurückgerechnet (`temperature_band_for_vpd`),
    mit dem Feuchte-**Ziel** der Phase als festem Anker statt umgekehrt — beide Seiten
    unabhängig, kein Zirkelschluss. Das abgeleitete Temperaturband wird immer mit dem
    Temperaturband der Phase geschnitten; harte Grenzen (`SafetyLimits`) greifen wie bei
    jedem anderen Temperaturpfad zusätzlich und unverändert."""

    leaf_offset_k: float | None = None
    """Luft minus Blatt, in Kelvin. `None` heisst „nicht gemessen" — dann gilt
    `DEFAULT_LEAF_OFFSET_K`, und das steht als Hinweis im Ergebnis."""

    night_control: bool = True
    """Nachts eigene Sollwerte fahren, sofern die Phase `temperature_night` nennt."""

    circulation_output: float = 40.0
    """Grundlast der Umluft in Prozent. Sie regelt nichts — sie hält die Grenzschicht am
    Blatt in Bewegung, und dafür muss sie laufen."""

    intake_output: float = 30.0
    """Grundlast der Zuluft."""

    exhaust_base_output: float = 40.0
    """Grundlast der Abluft in Prozent, solange der Temperaturregler läuft (WP-469).

    Anders als Umluft/Zuluft hat die Abluft eine eigene Regel — sie tauscht trotzdem
    Frischluft (CO₂) und führt Feuchte ab, auch wenn die Temperatur schon passt. Ohne
    Grundlast pendelt der PID zwischen 0 % und 100 %, statt sich wie ein Referenzgerät
    auf einer mittleren Stufe einzupendeln.

    **Live-Beobachtung `site-001` (2026-09-21):** Die AC Infinity AI+ derselben Box hielt
    bei 25,2 °C (Zielband 21–27 °C) durchgehend Stufe 4 (≈ 40 %) statt herunterzufahren —
    und wies dabei auch die Feuchte (dort ideal bei 50–70 %) als Grund aus. Unser PID ohne
    Grundlast fuhr im selben Zustand auf 0 % herunter. Ein kurzer Test mit voller Abluft
    zeigte den Schaden: 8 Minuten bei 100 % senkten die Temperatur nicht (26,28 → 26,37 °C,
    die Abluft war an ihrer Wirkgrenze — WP-466/467), bliesen aber die Feuchte von 61,4 auf
    54,9 % weg, unter das Minimum der Phase.

    **Wirkt als `Constraints.min_output`, nicht als `PidConfig.minimum`.** Der PID-eigene
    `minimum`-Wert fliesst in `PidResult.saturated` ein (WP-467/468) — ein Regler, der
    diesen Wert als Grundlast bekäme, wäre ständig „gesättigt", sobald er komfortabel
    darunter regeln möchte, und der Wächter würde ständig „Ziel unerreichbar" melden,
    obwohl gerade alles passt. `Constraints.min_output` hebt nur den tatsächlich an die
    Hardware gesendeten Ausgang an, nachdem der PID (und seine Sättigungserkennung) fertig
    gerechnet hat — die Grundlast ist eine Frage der Aktuierung, nicht der Regelschleife."""

    temperature_kp: float = 20.0
    temperature_ki: float = 0.4
    temperature_kd: float = 0.0
    temperature_deadband: float = 0.2
    """Beiwerte für die Temperaturregler. `kd = 0`: ein D-Anteil auf einem verrauschten
    Temperatursensor stellt hauptsächlich das Rauschen nach."""

    temperature_tolerance: float = 0.3
    """Wie weit die Temperatur vom Zielwert abweichen darf, bevor nachgeregelt wird — in
    Kelvin (WP-466).

    Der Regler regelt damit auf die Kante dieses Bands statt auf den Zielpunkt und findet
    von selbst den kleinsten Ausgang, der das Band hält (siehe `automation.pid`). Ohne das
    fährt eine Abluft auf Anschlag, sobald der Zielwert unter dem physikalisch
    Erreichbaren liegt — an der Anlage gemessen: 100 % hielten 25,15 °C, 40 % hielten
    25,32 °C, Zielwert 25,0 °C.

    **Die Vorgabe ist geeicht, nicht geraten.** An der Kennlinie derselben Anlage
    (`tests/test_pid.py::_zelt`) schwingt sich der Regler ein auf:

    | Toleranz | Ausgang | Temperatur |
    |----------|---------|------------|
    | 0,0 K    | 100 %   | 25,15 °C   |
    | 0,3 K    | 43 %    | 25,30 °C   |
    | 0,5 K    | 25 %    | 25,50 °C   |
    | 1,0 K    | 12 %    | 26,00 °C   |

    0,3 K trifft damit genau das Verhalten, das der AC-Infinity-Regler derselben Box von
    sich aus fährt (Stufe 4–5, 25,3 °C) und das der Betreiber als richtig bewertet hat.

    **Nicht das Zielband der Phase.** Dessen Ränder sind die Grenze des Zulässigen (darüber
    schlägt die Überwachung an); bis dorthin zu regeln hiesse, dauerhaft am Rand des
    Alarms zu fahren."""

    temperature_futile_after_s: float = 1800.0
    """Wie lange eine **kühlende** Temperaturregelung (Abluft) auf hohem Ausgang stehen darf,
    ohne dass die Abweichung merklich kleiner wird, bevor sie auf `temperature_futile_output`
    zurückgeht (WP-538, siehe `automation.pid`). `0`: aus.

    Anlass (2026-10-01, `acabluft`): elf Stunden 80 % bei 26,5 °C, danach Stufe 2 bei
    26,6–27,0 °C — die Lampenwärme war grösser als das, was die Abluft abführen konnte.
    Eine halbe Stunde entspricht `scheduler.CONTROLLER_SATURATION_S`: derselbe Zeitpunkt, an
    dem der Wächter „Ziel unerreichbar“ meldet. Nur für `INVERSE`-Regler: bei einer Heizung
    ist langsames Aufwärmen häufiger, und ein zu früh gedrosseltes Heizgerät gefährdet die
    Pflanze eher als eine zu laute Abluft."""

    temperature_futile_trigger_output: float = 80.0
    """Ab welchem geforderten Ausgang (Prozent) die Abluft als „am Anschlag“ zählt."""

    temperature_futile_output: float = 50.0
    """Ausgang in Prozent, auf dem die Abluft gehalten wird, solange mehr nichts bringt."""

    humidity_kp: float = 5.0
    humidity_ki: float = 0.1
    humidity_kd: float = 0.0
    humidity_deadband: float = 2.0
    """Beiwerte für den Feuchteregler eines **dimmbaren** Be-/Entfeuchters (WP-477).
    `kp` niedriger als `temperature_kp` (20,0), weil eine Feuchteabweichung typischerweise in
    Prozentpunkten im zweistelligen Bereich liegt statt in Kelvin im einstelligen — derselbe
    Ausschlag am Ausgang bräuchte sonst einen viel kleineren Regelbereich. `kd = 0`: derselbe
    Grund wie bei der Temperatur, verrauschte Feuchtesensoren stellen sonst hauptsächlich das
    Rauschen nach.

    **`deadband` von 1,0 auf 2,0 angehoben (WP-480), nach einem Backtest an echten Messwerten**
    (30 gemessene Stunden, Live-Vorfall: derselbe dimmbare Befeuchter, der WP-477 den Anlass
    gab, hat 261-mal geschaltet — alle ein bis zwei Minuten). `kp` war dabei **nicht** der
    Hebel: eine Probe mit `kp` geviertelt änderte die Schalthäufigkeit kaum (261 → 260). Der
    Grund liegt am Gerät: es hängt am selben AC-Infinity-Controller wie die Abluft und rundet
    auf 10-%-Schritte — schon die kleinste mögliche Einschaltstufe (10 %) reicht in dieser Box,
    um die Feuchte binnen einer Minute übers Ziel zu schiessen, worauf der Regler sofort wieder
    abschaltet. Eine engere Toleranz/Totzone lässt ihn auf jedes solche Wackeln reagieren; eine
    weitere lässt ihn es aussitzen."""

    humidity_tolerance: float = 3.0
    """Wie weit die Feuchte vom Zielwert abweichen darf, bevor nachgeregelt wird — in
    Prozentpunkten (WP-477). Dieselbe Idee wie `temperature_tolerance`: der Regler regelt auf
    die Kante dieses Bands statt auf den Zielpunkt und findet von selbst den kleinsten Ausgang,
    der ihn hält, statt bei jeder kleinsten Abweichung auf Anschlag zu fahren.

    **Von 1,0 auf 3,0 angehoben (WP-480)** — siehe Begründung bei `humidity_deadband`: derselbe
    Backtest zeigte 261 Schaltungen in 30 Stunden bei 1,0 (mit einer zwischenzeitlich von Hand
    auf 2,0 erhöhten Toleranz, die allein nicht reichte), gegenüber 25 Schaltungen bei 3,0 —
    zehnmal seltener, bei einem Regelband von 57–63 % innerhalb eines erlaubten Bands von
    typischerweise 55–70 %. **Anders als `temperature_tolerance` (WP-466, an einer Kennlinie
    geeicht) ist auch dieser Wert eine Abwägung, kein hergeleiteter Betrag** — der Backtest
    rechnet gegen den tatsächlich gemessenen Verlauf (der selbst schon unter der alten, engeren
    Toleranz entstand) und kann nicht sagen, wie weit die Feuchte mit einer noch weiteren
    Toleranz driften würde (siehe Modul-Docstring von `automation.backtest`)."""

    humidity_confirm_cycles: int = 0
    """`PidConfig.confirm_cycles` für den Feuchteregler (WP-500) — siehe dort für die
    Begründung. Vorgabe `0`: WP-480 hat `deadband`/`tolerance` bereits angehoben, ohne
    den am selben Gerät weiterhin beobachteten Grenzzyklus (Takt alle 1–3 Minuten, siehe
    `humidity_deadband`-Docstring) aufzulösen — dieses Feld ist der ergänzende Hebel, der
    dort fehlte. Bewusst kein neuer Code-Standard: die Wirkung eines höheren Werts auf
    andere Anlagen (andere Gerätegrösse, anderer Raum) ist nicht durch denselben Backtest
    belegt, den WP-480 für `deadband`/`tolerance` gemacht hat — pro Grow einstellen, nicht
    global anheben."""

    sample_interval_s: float = 60.0
    humidity_release_margin: float = 3.0
    """Um wie viele Feuchtepunkte unter der Obergrenze die Abluft-Feuchteregel loslässt (WP-433).

    Ohne Rand hielte die Regel nur, solange die Feuchte über der Grenze liegt — sinkt sie durch
    die laufende Abluft knapp darunter, verstummt sie, und der Temperaturregler auf demselben
    Gerät dreht die Abluft zurück. Mit Rand bleibt sie an, bis die Luft sichtbar trockener ist.
    Der Zielwert der Phase ist die untere Grenze dieses Randes: darunter zu lüften wäre zu viel.
    """

    humidity_boost_output: float = 50.0
    """Auf welchen Ausgang die Abluft geht, wenn die Feuchte über das Band läuft.

    Der Vorrang der Feuchte vor der Temperatur ist keine Willkür: 70 % in der späten
    Blüte sind ein Schimmelrisiko, zwei Grad zu warm sind es nicht.

    **Von 90 auf 50 gesenkt (WP-475), nach einem Backtest an echten Messwerten.** Der
    Betreiber verglich mit einem Referenzgerät (AC Infinity AI+) an derselben Box: dort
    pendelt die Abluft praktisch durchgehend zwischen Stufe 4 und 5. Der Regel-Backtest
    (`automation.backtest`, WP-474a) über 48 gemessene Stunden derselben Anlage zeigte,
    woher der Unterschied kommt: die Temperaturregelung traf die Referenz bereits gut
    (84,9 % der Zeit Stufe 4, 0,7 % Stufe 5), **diese Regel** aber hob die Abluft in
    14,4 % der Zeit (6,8 von 47,4 Stunden) auf Stufe 9 — ein harter Sprung von der
    Grundlast (40 %) auf 90 %, ohne Zwischenstufe.

    **Was die Absenkung ändert und was nicht.** Sie ändert nur die Höhe des Ausschlags,
    nicht seine Häufigkeit: die Regel löst weiterhin genauso oft aus (im Testfenster
    dreimal), sie fährt dabei nur noch eine Stufe über die Grundlast statt fünf.

    **Die Grenze der Messung wird hier ausdrücklich genannt**, weil sie den Wert
    einordnet: der Backtest rechnet gegen den *tatsächlich gemessenen* Klimaverlauf und
    kann deshalb nicht sagen, wie lange die Feuchte mit dem kleineren Ausgang oben
    bliebe (siehe Modul-Docstring von `automation.backtest`). Der Wert ist also eine
    Abwägung des Betreibers zwischen Lärm/Energie und Rückholgeschwindigkeit, kein aus
    der Regelstrecke hergeleiteter Betrag — anders als `temperature_tolerance` (WP-466),
    die an einer gemessenen Kennlinie geeicht ist. Wer mehr Durchgriff braucht, hebt ihn
    je Anlage über `Grow.ai_mode_config` wieder an.
    """

    vpd_boost_output: float = 0.0
    """Abluft-Ausgang in Prozent, wenn der **VPD unter das Band** fällt (WP-546b). `0`: aus.

    Wie der AC-Infinity-KI-Modus (Verlaufsprotokoll 10.10., „Abluftventilator … erhöht, um den
    VPD zu erhöhen“): zu feuchte Luft bei zu niedrigem VPD wird durch mehr Abluft verdünnt — auch
    nachts, wo der Temperaturregler nichts tut. Anders als der Controller (Stufe für Stufe)
    springt diese Regel auf **einen** festen Ausgang und hält ihn bis `vpd_release_margin` über
    der Untergrenze (Halten, WP-433)."""

    vpd_release_margin: float = 0.1
    """Um wie viel kPa der VPD über die Untergrenze steigen muss, bevor `vpd_boost_output` loslässt
    (höchstens bis zum VPD-Ziel)."""

    humidifier_mode: str = "pid"
    """`pid` (Vorgabe): dimmbarer Befeuchter wird stufenlos nachgeregelt (WP-477).
    `vpd_stage` (WP-546c): wie `stage`, schaltet aber nach dem **VPD** statt nach der Feuchte — an
    über dem VPD-Maximum, aus bei `vpd_release_fraction` zwischen Ziel und Maximum. Folgt der Wärme:
    ein Feuchteband, das für die Zieltemperatur gerechnet wurde, übersieht einen zu hohen VPD bei
    27 °C (live 10.10.: VPD 1,6 kPa bei Feuchte im Band).
    `stage` (WP-546): Schalter mit Hysterese und fester Stufe `humidifier_stage_output` —
    so fährt ihn der AC-Infinity-KI-Modus derselben Box (Stufe 3–6 fest, ein/aus pulsend,
    Verlaufsprotokoll vom 10.10.). Weniger Stufenwechsel, kein Nachregeln um 10-%-Schritte."""

    vpd_release_fraction: float = 0.5
    """Für `humidifier_mode = "vpd_stage"`: wo der Befeuchter ausschaltet, als Anteil des Wegs vom
    VPD-Ziel (0) zum VPD-Maximum (1)."""

    humidifier_stage_output: float = 50.0
    """Ausgang in Prozent für `humidifier_mode = "stage"` (50 % = AC-Stufe 5)."""

    excluded_roles: tuple[DeviceRole, ...] = (DeviceRole.PUMP, DeviceRole.CO2)


@dataclass
class SynthesisResult:
    """Der Regelsatz — und alles, was dabei geschätzt oder ausgelassen wurde.

    **Die Hinweise sind kein Beiwerk.** Ein Regelsatz, der eine geratene Blatttemperatur
    oder einen leeren Bandschnitt verschweigt, sieht aus wie eine Messung und ist eine
    Annahme. Wer ihn später erklären soll, braucht genau diese Zeilen.
    """

    rules: list[Rule] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)

    def describe(self) -> str:
        parts = [f"{len(self.rules)} Regeln"]
        if self.notes:
            parts.append(f"{len(self.notes)} Hinweise")
        if self.skipped:
            parts.append(f"{len(self.skipped)} Geräte ohne Regel")
        return ", ".join(parts)


# ── VPD-Kaskade (Entwurf §6.2.1) ────────────────────────────────────────────────


def humidity_for_vpd(vpd_kpa: float, air_temperature_c: float, leaf_temperature_c: float) -> float:
    """Die relative Feuchte, bei der sich das gewünschte Blatt-VPD einstellt.

    Die Umkehrung von `core.psychrometrics.leaf_vpd`:

    ```
    vpd  = svp(T_blatt) - svp(T_luft) · rF/100
    rF   = 100 · (svp(T_blatt) - vpd) / svp(T_luft)
    ```

    Die Formel wird **umgestellt, nicht neu erfunden** — sie steht schon in
    `core/psychrometrics.py`, und zwei Fassungen derselben Rechnung laufen auseinander.

    Auf 0–100 begrenzt: ein VPD-Ziel, das bei dieser Temperatur nur mit übersättigter
    Luft erreichbar wäre, ergibt keinen negativen Sollwert, sondern den Rand.
    """
    saturation_air = saturation_vapor_pressure(air_temperature_c)
    if saturation_air <= 0.0:
        return 0.0
    share = (saturation_vapor_pressure(leaf_temperature_c) - vpd_kpa) / saturation_air
    return max(0.0, min(100.0, share * 100.0))


@dataclass(frozen=True)
class HumidityBand:
    """Das Feuchteband, auf das tatsächlich geregelt wird — samt seiner Herkunft."""

    minimum: float
    target: float
    maximum: float
    origin: str
    """Klartext, wie dieses Band entstanden ist. Geht in `Rule.description` und damit ins
    Protokoll: **jede Schwelle bleibt bis zu ihrer Herkunft rückverfolgbar.**"""


def humidity_band_for_vpd(
    targets: dict[str, dict[str, float]],
    *,
    leaf_offset_k: float,
    notes: list[str],
) -> HumidityBand | None:
    """Rechnet das VPD-Ziel in ein Feuchteband um und **schneidet** es mit dem der Phase.

    Warum der Schnitt und nicht einfach der VPD-Wert: das rF-Band des Templates ist keine
    Bequemlichkeit, sondern eine Grenze aus anderen Gründen. 70 % in der späten Blüte
    sind ein Schimmelrisiko, auch wenn die VPD bei der gerade herrschenden Temperatur
    rechnerisch passt. **Die Randbedingung gewinnt.**

    **Ist der Schnitt leer, wird nicht geraten.** Dann sind VPD-Ziel und rF-Ziel bei
    dieser Temperatur unvereinbar; es gilt das Band der Phase, und der Konflikt steht in
    den Hinweisen. Ein Regler, der sich in so einem Fall einen Zwischenwert ausdenkt,
    produziert eine Zahl, die niemand erklären kann.
    """
    humidity = targets.get("humidity")
    if humidity is None:
        return None

    phase_min = humidity.get("min")
    phase_max = humidity.get("max")
    phase_target = humidity.get("target")
    if phase_min is None or phase_max is None:
        return None
    if phase_target is None:
        phase_target = (phase_min + phase_max) / 2.0

    # **Welche VPD ist gemeint? (WP-445)** Das Ziel `vpd` ist die **Luft**-VPD — dieselbe Grösse,
    # die Dashboard, Überwachung und Warnung an `vpd` messen. Früher wurde es hier mit einer
    # geschätzten Blatttemperatur (Luft minus 2 K) zurückgerechnet: der Regler hielt dann 62 %
    # Feuchte für „VPD 0,85", während die Warnung dieselben 62 % bei 1,2 kPa als zu trocken
    # meldete — Regelung und Warnung sprachen von zwei verschiedenen Grössen.
    # Ein Blatt-Offset gilt nur noch für ein ausdrückliches Ziel `leaf_vpd`.
    leaf_vpd_target = targets.get("leaf_vpd")
    use_leaf = leaf_vpd_target is not None and leaf_vpd_target.get("max") is not None
    vpd = leaf_vpd_target if use_leaf else targets.get("vpd")
    temperature = targets.get("temperature")
    if vpd is None or temperature is None or temperature.get("target") is None:
        return HumidityBand(phase_min, phase_target, phase_max, "Zielband der Phase")

    air = temperature["target"]
    leaf = air - leaf_offset_k if use_leaf else air

    # Höhere VPD heisst trockener — deshalb liefert `vpd.max` die **untere** Feuchtegrenze.
    vpd_min, vpd_max = vpd.get("min"), vpd.get("max")
    vpd_target = vpd.get("target")
    if vpd_min is None or vpd_max is None:
        return HumidityBand(phase_min, phase_target, phase_max, "Zielband der Phase")

    from_vpd_max = humidity_for_vpd(vpd_max, air, leaf)
    from_vpd_min = humidity_for_vpd(vpd_min, air, leaf)
    low, high = min(from_vpd_max, from_vpd_min), max(from_vpd_max, from_vpd_min)

    cut_min, cut_max = max(low, phase_min), min(high, phase_max)
    if cut_min >= cut_max:
        notes.append(
            f"VPD-Ziel und Feuchteband der Phase sind bei {air:g} °C unvereinbar "
            f"(VPD verlangt rF {low:.0f}–{high:.0f} %, die Phase erlaubt "
            f"{phase_min:g}–{phase_max:g} %). Geregelt wird auf das Band der Phase."
        )
        return HumidityBand(
            phase_min,
            phase_target,
            phase_max,
            "Zielband der Phase — das über das Verdunstungsklima (VPD) berechnete "
            "Feuchteband passt bei der aktuellen Temperatur nicht in den von der Phase "
            "erlaubten Bereich, darum gilt hier nur die Phase.",
        )

    # **Zwei Zahlen, nicht eine.** `low`/`high` ist das aus dem Verdunstungsklima
    # (VPD) errechnete Wunschband, `cut_min`/`cut_max` das Ergebnis nach dem
    # Abschneiden am erlaubten Bereich der Phase — und genau das ist die Zahl, auf die
    # tatsächlich geregelt wird. Beide standen hier frueher nur nebeneinander, ohne dass
    # das tatsaechliche Ergebnis genannt wurde (gefunden nach einer Benutzermeldung: die
    # Erklaerung war fuer niemanden ohne VPD-Vorwissen lesbar, und verschwieg ausserdem
    # das Ergebnis der eigenen Rechnung).
    origin = (
        f"Für ein gesundes Verdunstungsklima der Pflanze (Fachbegriff VPD) läge die "
        f"Luftfeuchte bei aktuell {air:g} °C zwischen {low:.0f} und {high:.0f} %. Diese "
        f"Phase erlaubt {phase_min:g}–{phase_max:g} %, darum wird tatsächlich auf "
        f"{cut_min:.0f}–{cut_max:.0f} % geregelt."
    )

    target = vpd_target and humidity_for_vpd(vpd_target, air, leaf)
    if target is None or not (cut_min <= target <= cut_max):
        target = (cut_min + cut_max) / 2.0
    return HumidityBand(cut_min, target, cut_max, origin)


# `HumidityBand` ist strukturell generisch (min/target/max/Herkunft) — dieser Alias macht die
# Absicht an der Temperaturseite lesbar, ohne eine zweite, identische Klasse anzulegen.
TemperatureBand = HumidityBand


def _air_temperature_for_leaf_vpd(
    vpd_kpa: float, humidity_pct: float, leaf_offset_k: float
) -> float | None:
    """Lufttemperatur, bei der `humidity_pct` Luftfeuchte und ein Blatt `leaf_offset_k` Grad
    kühler das gegebene Blatt-VPD ergeben würden. Bisektion wie `temperature_for_air_vpd`
    (`core/psychrometrics.py`) — dieselbe Grösse ist dort nicht für ein Blatt-Offset lösbar,
    weil sie nur Luft-VPD kennt."""
    low, high = -10.0, 60.0

    def value(air_temperature: float) -> float:
        return leaf_vpd_kpa(air_temperature, humidity_pct, air_temperature - leaf_offset_k)

    if not value(low) <= vpd_kpa <= value(high):
        return None
    for _ in range(60):
        middle = (low + high) / 2.0
        if value(middle) < vpd_kpa:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def temperature_band_for_vpd(
    targets: dict[str, dict[str, float]],
    *,
    leaf_offset_k: float,
    notes: list[str],
) -> TemperatureBand | None:
    """Rechnet das VPD-Ziel in ein Temperaturband um und **schneidet** es mit dem der Phase.

    Spiegelbild zu `humidity_band_for_vpd` (WP-497): dort ist die Temperatur der feste Anker
    und die Feuchte wird aus dem VPD-Ziel hergeleitet; hier ist das Feuchte-**Ziel** der Phase
    der feste Anker und die Temperatur wird hergeleitet. Beide Seiten rechnen unabhängig
    voneinander auf demselben VPD-Ziel — keine wechselseitige Abhängigkeit, kein Zirkelschluss.

    Dieselbe Randbedingung wie bei der Feuchte: das Temperaturband der Phase ist keine
    Bequemlichkeit, sondern eine Grenze aus anderen Gründen (Hitzestress, Kälteschock) —
    **die Randbedingung gewinnt**, zusätzlich zu den harten Grenzen der Safety Policy Engine,
    die diese Funktion nicht kennt und nicht kennen muss (sie clamped ohnehin danach).
    """
    temperature = targets.get("temperature")
    if temperature is None:
        return None

    phase_min = temperature.get("min")
    phase_max = temperature.get("max")
    phase_target = temperature.get("target")
    if phase_min is None or phase_max is None:
        return None
    if phase_target is None:
        phase_target = (phase_min + phase_max) / 2.0

    leaf_vpd_target = targets.get("leaf_vpd")
    use_leaf = leaf_vpd_target is not None and leaf_vpd_target.get("max") is not None
    vpd = leaf_vpd_target if use_leaf else targets.get("vpd")
    humidity = targets.get("humidity")
    if vpd is None or humidity is None or humidity.get("target") is None:
        return TemperatureBand(phase_min, phase_target, phase_max, "Zielband der Phase")

    rh = humidity["target"]
    vpd_min, vpd_max = vpd.get("min"), vpd.get("max")
    vpd_target = vpd.get("target")
    if vpd_min is None or vpd_max is None:
        return TemperatureBand(phase_min, phase_target, phase_max, "Zielband der Phase")

    def temperature_for(target_vpd: float) -> float | None:
        if use_leaf:
            return _air_temperature_for_leaf_vpd(target_vpd, rh, leaf_offset_k)
        return air_temperature_for_vpd(target_vpd, rh)

    from_vpd_max = temperature_for(vpd_max)
    from_vpd_min = temperature_for(vpd_min)
    if from_vpd_max is None or from_vpd_min is None:
        notes.append(
            f"VPD-Ziel lässt sich bei {rh:g} % Feuchte in keine Temperatur zwischen -10 und "
            "60 °C auflösen. Geregelt wird auf das Temperaturband der Phase."
        )
        return TemperatureBand(
            phase_min,
            phase_target,
            phase_max,
            "Zielband der Phase — das über das Verdunstungsklima (VPD) berechnete "
            "Temperaturband hat bei der aktuellen Feuchte keine Lösung, darum gilt hier nur "
            "die Phase.",
        )

    low, high = min(from_vpd_max, from_vpd_min), max(from_vpd_max, from_vpd_min)

    cut_min, cut_max = max(low, phase_min), min(high, phase_max)
    if cut_min >= cut_max:
        notes.append(
            f"VPD-Ziel und Temperaturband der Phase sind bei {rh:g} % Feuchte unvereinbar "
            f"(VPD verlangt {low:.1f}–{high:.1f} °C, die Phase erlaubt "
            f"{phase_min:g}–{phase_max:g} °C). Geregelt wird auf das Band der Phase."
        )
        return TemperatureBand(
            phase_min,
            phase_target,
            phase_max,
            "Zielband der Phase — das über das Verdunstungsklima (VPD) berechnete "
            "Temperaturband passt bei der aktuellen Feuchte nicht in den von der Phase "
            "erlaubten Bereich, darum gilt hier nur die Phase.",
        )

    origin = (
        f"Für ein gesundes Verdunstungsklima der Pflanze (Fachbegriff VPD) läge die "
        f"Temperatur bei aktuell {rh:g} % Feuchte zwischen {low:.1f} und {high:.1f} °C. "
        f"Diese Phase erlaubt {phase_min:g}–{phase_max:g} °C, darum wird tatsächlich auf "
        f"{cut_min:.1f}–{cut_max:.1f} °C geregelt."
    )

    target = vpd_target and temperature_for(vpd_target)
    if target is None or not (cut_min <= target <= cut_max):
        target = (cut_min + cut_max) / 2.0
    return TemperatureBand(cut_min, target, cut_max, origin)


# ── Synthese ────────────────────────────────────────────────────────────────────


def synthesize(
    *,
    phase_name: str,
    targets: dict[str, Any],
    ramps: dict[str, Any],
    light_schedule: dict[str, Any],
    day: int,
    devices: dict[DeviceRole, list[Device]],
    config: SynthesisConfig | None = None,
    priority_order: list[str] | None = None,
) -> SynthesisResult:
    """`(Phase, Phasentag, Geräte, Konfiguration) → Regelsatz`. Rein, ohne Datenbank.

    **Der Sollwert kommt aus dem Zielband der Phase, nicht aus dem Messwert von gerade.**
    Das ist die zweite Hälfte der Kaskade: die Temperatur wird auf ihr Phasenziel
    geregelt, und das Feuchteband wird bei **dieser** Temperatur zurückgerechnet. Mit dem
    momentanen Messwert zu rechnen hiesse, den Feuchte-Sollwert dem Temperaturfehler
    hinterherlaufen zu lassen — also wieder zwei Regler, die gegeneinander arbeiten,
    genau das, was die Kaskade vermeidet.
    """
    config = config or SynthesisConfig()
    result = SynthesisResult()

    effective = targets_for_day(dict(targets), dict(ramps), day)
    if "leaf_vpd" not in effective:
        offset = 0.0  # Luft-VPD (Ziel `vpd`): keine Blatttemperatur im Spiel (WP-445)
    elif config.leaf_offset_k is None:
        offset = DEFAULT_LEAF_OFFSET_K
        result.notes.append(
            f"Blatttemperatur ist geschätzt: Luft minus {offset:g} K. Mit einem "
            f"`leaf_temperature`-Sensor wird daraus eine Messung."
        )
    else:
        offset = config.leaf_offset_k

    ranking = priority_order or ["humidity", "temperature", "vpd"]

    for role in config.excluded_roles:
        for device in devices.get(role, []):
            result.skipped.append(
                (
                    device.id,
                    f"Rolle '{role.value}' wird im AI-Modus nicht geregelt (siehe "
                    f"https://github.com/0x21co/autoflower.io/blob/main/docs/design/"
                    f"AI-MODUS-PHASEN.md §6.4)",
                )
            )

    _light_rules(result, devices, light_schedule, phase_name)
    _base_load_rules(result, devices, config, phase_name)
    _temperature_rules(result, devices, effective, config, phase_name)
    _humidity_rules(result, devices, effective, config, ranking, phase_name)
    return result


def _name(role: DeviceRole, device: Device, what: str) -> str:
    return f"{RULE_PREFIX}:{device.id}:{what}"


def _conditions(phase_name: str, lights: LightState | None = None) -> Conditions:
    """Jede synthetisierte Regel ist an ihre Phase gebunden.

    Bliebe sie es nicht, würde eine Regel aus der Blüte im Trocknungsraum weiterlaufen,
    falls beim Phasenwechsel etwas schiefgeht. Die Bindung ist billig und macht den
    Fehlerfall harmlos.
    """
    return Conditions(phase=phase_name, lights=lights)


def _light_rules(
    result: SynthesisResult,
    devices: dict[DeviceRole, list[Device]],
    light_schedule: dict[str, Any],
    phase_name: str,
) -> None:
    """Licht folgt dem Plan der Phase — oder bleibt aus.

    Eine Phase ohne Lichtplan (Keimung, Trocknung, Fermentation) ist **dunkel**, nicht
    „unverändert". Der Unterschied ist ein ganzer Ertrag: bliebe das Licht beim Wechsel
    in die Trocknung an, würde die Ernte gebleicht. Deshalb erzeugt eine Phase ohne Plan
    eine Regel, die auf 0 % stellt — und zwar mit hoher Priorität.
    """
    for device in devices.get(DeviceRole.LIGHT, []):
        try:
            schedule = schedule_from(light_schedule)
        except (ValueError, TypeError) as error:
            result.skipped.append((device.id, f"Lichtplan der Phase unlesbar: {error}"))
            continue

        if schedule is None:
            result.rules.append(
                Rule(
                    name=_name(DeviceRole.LIGHT, device, "dunkel"),
                    description=f"Phase '{phase_name}' hat keinen Lichtplan — dunkel.",
                    trigger=Trigger(key="temperature", continuous=True),
                    conditions=_conditions(phase_name),
                    action=Action(device=device.id, output=0.0),
                    priority=Priority.HIGH,
                    cooldown_s=0,
                )
            )
            continue

        result.rules.append(
            Rule(
                name=_name(DeviceRole.LIGHT, device, "plan"),
                description=f"Lichtplan der Phase '{phase_name}': {schedule.describe()}",
                trigger=Trigger(source=Source.CLOCK, continuous=True),
                conditions=_conditions(phase_name),
                action=Action(device=device.id, light=LightAction()),
                priority=Priority.NORMAL,
                cooldown_s=0,
            )
        )


def _base_load_rules(
    result: SynthesisResult,
    devices: dict[DeviceRole, list[Device]],
    config: SynthesisConfig,
    phase_name: str,
) -> None:
    """Umluft und Zuluft laufen, sie regeln nicht.

    Die Umluft wirkt nicht auf einen Messwert, sondern auf die Grenzschicht am Blatt.
    Ohne sie ist die gemessene Feuchte nicht die, die die Pflanze erlebt — und die ganze
    VPD-Rechnung steht auf Sand. Priorität **niedrig**: wenn eine Feuchte- oder
    Temperaturregel dasselbe Gerät will, soll sie gewinnen.

    **Ein `ControlMode.ON_OFF`-Gerät bekommt `power=True` statt eines Prozent-Ausgangs**
    (Live-Vorfall `site-001`, 2026-09-18): ein Relais kennt kein „40 %" — die Grundlast
    kann für ein solches Gerät nur „läuft" oder „läuft nicht" heissen, kein reduzierter
    Zwischenwert. Dieselbe Unterscheidung trifft `_one_temperature_device` bereits für
    Heizung/Kühlung/Abluft; dieser Funktion fehlte sie bislang, weil Umluft/Zuluft in der
    Praxis meist Dimmer waren — bis ein Benutzer eine reine An/Aus-Steckdose als
    Umluft-Rolle zuwies und `output: 40.0` als sinnlose Regel für ein Relais erhielt.
    """
    for role, output, what in (
        (DeviceRole.CIRCULATION, config.circulation_output, "Umluft"),
        (DeviceRole.INTAKE, config.intake_output, "Zuluft"),
    ):
        for device in devices.get(role, []):
            if device.control_mode is ControlMode.ON_OFF:
                action: Action = Action(device=device.id, power=True)
                # Spec §19: eine schaltende Aktion braucht eine Hysterese oder ein
                # Fenster, keine blosse Schwelle/„continuous" — siehe ALL_DAY_WINDOW.
                trigger = Trigger(source=Source.CLOCK, window=ALL_DAY_WINDOW)
            else:
                action = Action(device=device.id, output=device.clamp(output))
                trigger = Trigger(key="temperature", continuous=True)
            result.rules.append(
                Rule(
                    name=_name(role, device, "grundlast"),
                    description=f"{what} als Grundlast der Phase '{phase_name}'.",
                    trigger=trigger,
                    conditions=_conditions(phase_name),
                    action=action,
                    priority=Priority.LOW,
                    cooldown_s=0,
                )
            )


def _temperature_rules(
    result: SynthesisResult,
    devices: dict[DeviceRole, list[Device]],
    targets: dict[str, dict[str, float]],
    config: SynthesisConfig,
    phase_name: str,
) -> None:
    """Tags wird geregelt, nachts werden die Ränder gehalten.

    **Warum nicht auch nachts ein PID.** Der Sollwert eines PID-Reglers kommt aus dem
    Zielbereich der laufenden Phase (`GrowPhase.targets['temperature']`) — die Engine
    liest ihn dort und nicht aus der Regel, damit kein Zielwert im Code steht (§12). Eine
    zweite Nachttemperatur ist über diesen Weg nicht ausdrückbar, ohne einen Messwert
    `temperature_night` zu erfinden, den kein Sensor liefert.

    Das ist kein Verlust, sondern die richtige Regelung: nachts kühlt man ein Zelt nicht
    auf einen Sollwert, man verhindert die Extreme. Also PID solange das Licht an ist,
    und für die Nacht eine Hysterese auf dem Nachtband — Heizung unter `min`, Abluft
    über `max`.
    """
    if config.leading_metric == "vpd_all_actuators":
        offset = config.leaf_offset_k if config.leaf_offset_k is not None else DEFAULT_LEAF_OFFSET_K
        derived = temperature_band_for_vpd(targets, leaf_offset_k=offset, notes=result.notes)
        band = (
            {"min": derived.minimum, "target": derived.target, "max": derived.maximum}
            if derived is not None
            else targets.get("temperature")
        )
        origin = derived.origin if derived is not None else None
    else:
        band = targets.get("temperature")
        origin = None
    if band is None or band.get("target") is None:
        result.notes.append("kein Temperatur-Zielwert in dieser Phase — nicht geregelt")
        return

    night = targets.get("temperature_night") if config.night_control else None
    day_lights = LightState.ON if night else None

    for role, direction in (
        (DeviceRole.EXHAUST, Direction.INVERSE),
        (DeviceRole.COOLER, Direction.INVERSE),
        (DeviceRole.HEATER, Direction.DIRECT),
    ):
        for device in devices.get(role, []):
            _one_temperature_device(
                result, device, role, direction, band, config, phase_name, day_lights, origin
            )
            if night is not None:
                _night_guard(result, device, role, direction, night, config, phase_name)


def _one_temperature_device(
    result: SynthesisResult,
    device: Device,
    role: DeviceRole,
    direction: Direction,
    band: dict[str, float],
    config: SynthesisConfig,
    phase_name: str,
    lights: LightState | None,
    origin: str | None = None,
) -> None:
    target = band["target"]
    if device.control_mode is ControlMode.ON_OFF:
        hysteresis = _band_hysteresis(direction, band, result, device.id, "Temperatur")
        if hysteresis is None:
            return
        result.rules.append(
            Rule(
                name=_name(role, device, "temperatur"),
                description=(
                    f"Temperatur der Phase '{phase_name}': Ziel {target:g} °C, "
                    f"Band {band.get('min', float('nan')):g}–{band.get('max', float('nan')):g} °C"
                ),
                trigger=Trigger(key="temperature", hysteresis=hysteresis),
                conditions=_conditions(phase_name, lights),
                action=Action(device=device.id, power=True),
                priority=Priority.NORMAL,
            )
        )
        return

    base_load = config.exhaust_base_output if role is DeviceRole.EXHAUST else None
    description = (
        f"Hält die Temperatur bei {target:g} °C "
        f"(±{config.temperature_tolerance:g} K) — das Gerät wird dafür stufenlos "
        f"nachgeregelt statt nur ein- und ausgeschaltet."
    )
    if base_load is not None:
        description += (
            f" Grundlast {base_load:g} % für Luftaustausch, auch wenn die Temperatur passt."
        )
    if origin is not None:
        description += f" {origin}"
    result.rules.append(
        Rule(
            name=_name(role, device, "temperatur"),
            description=description,
            trigger=Trigger(key="temperature", continuous=True),
            conditions=_conditions(phase_name, lights),
            action=Action(
                device=device.id,
                pid=PidConfig(
                    direction=direction,
                    kp=config.temperature_kp,
                    ki=config.temperature_ki,
                    kd=config.temperature_kd,
                    deadband=config.temperature_deadband,
                    tolerance=config.temperature_tolerance,
                    sample_interval_s=config.sample_interval_s,
                    minimum=device.min_output,
                    maximum=device.max_output,
                    **_futile_settings(direction, device, config),
                ),
            ),
            constraints=Constraints(
                min_output=(max(device.min_output, base_load) if base_load is not None else None),
                max_output=device.max_output,
            ),
            priority=Priority.NORMAL,
            cooldown_s=0,
        )
    )


def _futile_settings(
    direction: Direction, device: Device, config: SynthesisConfig
) -> dict[str, float]:
    """Die „mehr bringt nichts“-Einstellungen (WP-538) — nur für kühlende Regler und nur,
    wenn sie zum Ausgangsbereich des Geräts passen (sonst bliebe die Funktion aus, statt die
    Regelerzeugung an einer ungültigen Kombination scheitern zu lassen)."""
    if direction is not Direction.INVERSE or config.temperature_futile_after_s <= 0.0:
        return {}
    hold = max(config.temperature_futile_output, device.min_output)
    if hold >= config.temperature_futile_trigger_output:
        return {}
    return {
        "futile_after_s": config.temperature_futile_after_s,
        "futile_trigger_output": config.temperature_futile_trigger_output,
        "futile_output": hold,
    }


def _night_guard(
    result: SynthesisResult,
    device: Device,
    role: DeviceRole,
    direction: Direction,
    night: dict[str, float],
    config: SynthesisConfig,
    phase_name: str,
) -> None:
    """Nachts nur die Ränder halten — siehe `_temperature_rules`."""
    hysteresis = _band_hysteresis(direction, night, result, device.id, "Nachttemperatur")
    if hysteresis is None:
        return
    result.rules.append(
        Rule(
            name=_name(role, device, "temperatur-nacht"),
            description=(
                f"Nachtband der Phase '{phase_name}': "
                f"{night.get('min', float('nan')):g}–{night.get('max', float('nan')):g} °C. "
                f"Nachts wird nicht auf einen Sollwert geregelt, sondern das Band gehalten."
            ),
            trigger=Trigger(key="temperature", hysteresis=hysteresis),
            conditions=_conditions(phase_name, LightState.OFF),
            action=Action(device=device.id, power=True),
            priority=Priority.NORMAL,
        )
    )


def _band_hysteresis(
    direction: Direction,
    band: dict[str, float],
    result: SynthesisResult,
    device_id: str,
    quantity: str,
) -> Hysteresis | None:
    """Ein- und Ausschaltschwelle aus einem Zielband (Spec §19).

    Das Gerät geht am **Rand** an und am **Zielwert** aus. Das ist die natürliche Lesart
    eines Zielbands und braucht in aller Regel keine Nachhilfe.

    **Der Zielwert reicht als Ausschaltschwelle aber nicht immer.** Aufgefallen ist das
    beim Befeuchter in der Blüte: die VPD-Kaskade schneidet dort ein Band von 45–48 % und
    setzt den Zielwert auf 45,04 % — vier Hundertstel über der Einschaltschwelle. Formal
    zwei Schwellen, praktisch die eine, die §19 verbietet. Der Zielwert wird deshalb um
    mindestens `MIN_HYSTERESIS_GAP` vom Rand weggeschoben, und **das wird gemeldet**: die
    Regel tut dann etwas anderes, als im Template steht.

    Ist das Band **selbst** schmaler als der Mindestabstand, wird keine Regel erzeugt.
    Das lässt sich nicht durch Verschieben retten — die Ausschaltschwelle läge dann
    ausserhalb des Bands, und das Gerät würde über das Ziel hinausfahren.
    """
    low, high, target = band.get("min"), band.get("max"), band.get("target")
    if target is None:
        return None
    if low is not None and high is not None and high - low < MIN_HYSTERESIS_GAP:
        result.skipped.append(
            (
                device_id,
                f"Zielband {quantity} ist mit {high - low:g} schmaler als der "
                f"Mindestabstand {MIN_HYSTERESIS_GAP:g} zwischen Ein- und "
                f"Ausschaltschwelle — sonst flattert das Gerät (§19)",
            )
        )
        return None

    if direction is Direction.DIRECT:
        if low is None:
            return None
        off_above = max(target, low + MIN_HYSTERESIS_GAP)
        if off_above > target:
            result.notes.append(
                f"{device_id}: Ausschaltschwelle für {quantity} von {target:g} auf "
                f"{off_above:g} angehoben — der Zielwert lag zu dicht an der "
                f"Einschaltschwelle {low:g} (§19)"
            )
        return Hysteresis(on_below=low, off_above=off_above)

    if high is None:
        return None
    off_below = min(target, high - MIN_HYSTERESIS_GAP)
    if off_below < target:
        result.notes.append(
            f"{device_id}: Ausschaltschwelle für {quantity} von {target:g} auf "
            f"{off_below:g} abgesenkt — der Zielwert lag zu dicht an der "
            f"Einschaltschwelle {high:g} (§19)"
        )
    return Hysteresis(on_above=high, off_below=off_below)


def _vpd_humidifier_rule(
    result: SynthesisResult,
    device: Device,
    targets: dict[str, dict[str, float]],
    config: SynthesisConfig,
    phase_name: str,
    priority: Priority,
) -> bool:
    """Befeuchter nach dem VPD schalten (WP-546c). `False`, wenn die Phase kein VPD-Band hat —
    dann gilt der Feuchteweg."""
    vpd_target = targets.get("vpd")
    if vpd_target is None or vpd_target.get("max") is None or vpd_target.get("target") is None:
        return False
    high, target = vpd_target["max"], vpd_target["target"]
    off_below = target + (high - target) * config.vpd_release_fraction
    if high - off_below < 0.01:
        return False
    result.rules.append(
        Rule(
            name=_name(DeviceRole.HUMIDIFIER, device, "feuchte"),
            description=(
                f"VPD über {high:g} kPa (Phase '{phase_name}') — Befeuchter auf feste Stufe "
                f"{config.humidifier_stage_output:g} %, aus unter {off_below:.2f} kPa."
            ),
            trigger=Trigger(
                key="vpd",
                source=Source.METRIC,
                hysteresis=Hysteresis(on_above=high, off_below=off_below, min_gap=0.01),
            ),
            conditions=_conditions(phase_name),
            action=Action(device=device.id, output=config.humidifier_stage_output),
            priority=priority,
        )
    )
    return True


def _one_humidity_device(
    result: SynthesisResult,
    device: Device,
    role: DeviceRole,
    direction: Direction,
    band: HumidityBand,
    config: SynthesisConfig,
    phase_name: str,
    priority: Priority,
    targets: dict[str, dict[str, float]],
) -> None:
    """Ein Be-/Entfeuchter auf dem Feuchteband — dieselbe Unterscheidung wie
    `_one_temperature_device` (WP-477, Benutzeranfrage 2026-09-22).

    **Zwei Geräte-Varianten, zwei Regelwege — kein Mittelweg.** Ein Relais (`ControlMode.ON_OFF`,
    z. B. eine Steckdose) kennt nur an/aus: Hysterese, feste Schwelle, `power=True` (Spec §19).
    Ein dimmbares Gerät (z. B. der AC-Infinity-Luftbefeuchter, Stufen 0–10) wird **stufenlos**
    nachgeregelt wie die Temperatur — kein Sprung auf einen festen Prozentwert mehr (das war
    WP-476, nur ein Zwischenschritt: fixierte 80 % statt fixierter 100 %, aber immer noch ein
    reiner Zwei-Zustands-Schalter mit Hysterese). Ein Dimmer, der nur zwischen 0 % und einem
    festen Wert hin- und herspringt, nutzt seine eigentliche Fähigkeit nicht.
    """
    target = band.target
    if (
        role is DeviceRole.HUMIDIFIER
        and device.control_mode is ControlMode.PERCENT
        and config.humidifier_mode == "vpd_stage"
        and _vpd_humidifier_rule(result, device, targets, config, phase_name, priority)
    ):
        return
    staged = device.control_mode is ControlMode.PERCENT and config.humidifier_mode in (
        "stage",
        "vpd_stage",
    )
    if device.control_mode is ControlMode.ON_OFF or staged:
        hysteresis = _band_hysteresis(
            direction,
            {"min": band.minimum, "max": band.maximum, "target": target},
            result,
            device.id,
            "Feuchte",
        )
        if hysteresis is None:
            return
        result.rules.append(
            Rule(
                name=_name(role, device, "feuchte"),
                description=(
                    f"Feuchte der Phase '{phase_name}': {band.origin}"
                    + (f" — feste Stufe {config.humidifier_stage_output:g} %" if staged else "")
                ),
                trigger=Trigger(key="humidity", hysteresis=hysteresis),
                conditions=_conditions(phase_name),
                action=(
                    Action(device=device.id, output=config.humidifier_stage_output)
                    if staged
                    else Action(device=device.id, power=True)
                ),
                priority=priority,
            )
        )
        return

    result.rules.append(
        Rule(
            name=_name(role, device, "feuchte"),
            description=(
                f"Hält die Feuchte bei {target:g} % (±{config.humidity_tolerance:g} Punkte) — "
                f"das Gerät wird dafür stufenlos nachgeregelt statt nur ein- und ausgeschaltet. "
                f"{band.origin}"
            ),
            trigger=Trigger(key="humidity", continuous=True),
            conditions=_conditions(phase_name),
            action=Action(
                device=device.id,
                pid=PidConfig(
                    direction=direction,
                    kp=config.humidity_kp,
                    ki=config.humidity_ki,
                    kd=config.humidity_kd,
                    deadband=config.humidity_deadband,
                    tolerance=config.humidity_tolerance,
                    confirm_cycles=config.humidity_confirm_cycles,
                    sample_interval_s=config.sample_interval_s,
                    minimum=device.min_output,
                    maximum=device.max_output,
                ),
            ),
            constraints=Constraints(max_output=device.max_output),
            priority=priority,
            cooldown_s=0,
        )
    )


def _humidity_rules(
    result: SynthesisResult,
    devices: dict[DeviceRole, list[Device]],
    targets: dict[str, dict[str, float]],
    config: SynthesisConfig,
    ranking: list[str],
    phase_name: str,
) -> None:
    """Be- und Entfeuchter auf dem Band aus der Kaskade — und die Abluft als Rückfall.

    **Die Abluft bekommt eine zweite Regel.** Sie regelt sonst die Temperatur; läuft die
    Feuchte über das Band, soll sie die Feuchte senken. Welche der beiden Regeln gewinnt,
    entscheidet die Prioritätenliste des Templates über `Rule.priority` und damit die
    vorhandene Konfliktauflösung der Engine. In der späten Blüte steht `humidity` vorn:
    70 % sind dort ein Schimmelrisiko, zwei Grad zu warm sind es nicht.

    Ohne Entfeuchter ist diese Regel das **einzige** Mittel gegen zu hohe Feuchte. Sie
    wird deshalb auch dann erzeugt, wenn ein Entfeuchter da ist — zwei Wege sind hier
    besser als einer.
    """
    offset = config.leaf_offset_k if config.leaf_offset_k is not None else DEFAULT_LEAF_OFFSET_K
    band = (
        humidity_band_for_vpd(targets, leaf_offset_k=offset, notes=result.notes)
        if config.leading_metric in ("vpd", "vpd_all_actuators")
        else _plain_humidity_band(targets)
    )
    if band is None:
        result.notes.append("kein Feuchte-Zielband in dieser Phase — nicht geregelt")
        return

    humidity_first = (
        ranking.index("humidity") < ranking.index("temperature")
        if ("humidity" in ranking and "temperature" in ranking)
        else True
    )
    priority = Priority.HIGH if humidity_first else Priority.NORMAL

    for role, direction in (
        (DeviceRole.DEHUMIDIFIER, Direction.INVERSE),
        (DeviceRole.HUMIDIFIER, Direction.DIRECT),
    ):
        for device in devices.get(role, []):
            _one_humidity_device(
                result, device, role, direction, band, config, phase_name, priority, targets
            )

    _vpd_exhaust_rules(result, devices, targets, config, phase_name, priority)

    for device in devices.get(DeviceRole.EXHAUST, []):
        if device.control_mode is ControlMode.ON_OFF:
            # Dieselbe Unterscheidung wie in `_base_load_rules` (Live-Vorfall
            # `site-001`, 2026-09-18): ein Relais kennt kein „90 %" — die Abluft
            # als Feuchte-Rückfall kann für ein solches Gerät nur an/aus heissen. Eine
            # einzelne Schwelle (wie im stetigen Fall) verstiesse gegen Spec §19 —
            # dieselbe Ein-/Ausschaltschwelle wie beim Entfeuchter (`_band_hysteresis`,
            # INVERSE: an über dem Band, aus am Zielwert).
            hysteresis = _band_hysteresis(
                Direction.INVERSE,
                {"min": band.minimum, "max": band.maximum, "target": band.target},
                result,
                device.id,
                "Feuchte (Abluft-Rückfall)",
            )
            if hysteresis is None:
                continue
            result.rules.append(
                Rule(
                    name=_name(DeviceRole.EXHAUST, device, "feuchte"),
                    description=(
                        f"Feuchte über dem Band der Phase '{phase_name}' — Abluft an. {band.origin}"
                    ),
                    trigger=Trigger(key="humidity", hysteresis=hysteresis),
                    conditions=_conditions(phase_name),
                    action=Action(device=device.id, power=True),
                    priority=priority,
                )
            )
            continue
        if device.clamp(config.humidity_boost_output) <= config.exhaust_base_output:
            # Ein „Boost“ auf oder unter der Grundlast ändert nichts — die Regel würde aber
            # (Priorität HIGH, Halten bis `release`) den Temperaturregler verdrängen, sobald die
            # Abluft zufällig auf der Grundlast steht (live 2026-10-10: 27,2 °C, Abluft blieb auf
            # 30 %). Dann gar nicht erst erzeugen: die Feuchte wirkt so nicht auf die Abluft.
            result.notes.append(
                f"{device.id}: Feuchte-Boost {config.humidity_boost_output:g} % liegt nicht über "
                f"der Grundlast {config.exhaust_base_output:g} % — keine Abluft-Feuchteregel"
            )
            continue
        result.rules.append(
            Rule(
                name=_name(DeviceRole.EXHAUST, device, "feuchte"),
                description=(
                    f"Feuchte über dem Band der Phase '{phase_name}' — Abluft hoch. {band.origin}"
                ),
                trigger=Trigger(
                    key="humidity",
                    threshold=Threshold(above=band.maximum, release=_release_for(band, config)),
                ),
                conditions=_conditions(phase_name),
                action=Action(device=device.id, output=device.clamp(config.humidity_boost_output)),
                constraints=Constraints(max_output=device.max_output),
                priority=priority,
            )
        )


def _vpd_exhaust_rules(
    result: SynthesisResult,
    devices: dict[DeviceRole, list[Device]],
    targets: dict[str, dict[str, float]],
    config: SynthesisConfig,
    phase_name: str,
    priority: Priority,
) -> None:
    """Abluft hoch bei zu niedrigem VPD (WP-546b) — das Gegenstück zur Feuchteregel.

    Nur für dimmbare Abluft und nur, wenn `vpd_boost_output` > 0 und die Phase eine VPD-Untergrenze
    kennt. Der Wert kommt als abgeleitete Kennzahl `vpd` (Spec §21) aus Temperatur und Feuchte."""
    vpd_target = targets.get("vpd")
    if config.vpd_boost_output <= 0.0 or vpd_target is None:
        return
    low = vpd_target.get("min")
    if low is None:
        return
    target = vpd_target.get("target", low)
    release = min(low + config.vpd_release_margin, target) if target > low else None
    for device in devices.get(DeviceRole.EXHAUST, []):
        if device.control_mode is ControlMode.ON_OFF:
            continue
        result.rules.append(
            Rule(
                name=_name(DeviceRole.EXHAUST, device, "vpd"),
                description=(
                    f"VPD unter {low:g} kPa (Phase '{phase_name}') — Luft zu feucht, Abluft hoch "
                    f"auf {config.vpd_boost_output:g} %."
                ),
                trigger=Trigger(
                    key="vpd",
                    source=Source.METRIC,
                    threshold=Threshold(below=low, release=release),
                ),
                conditions=_conditions(phase_name),
                action=Action(device=device.id, output=device.clamp(config.vpd_boost_output)),
                constraints=Constraints(max_output=device.max_output),
                priority=priority,
            )
        )


def _release_for(band: HumidityBand, config: SynthesisConfig) -> float | None:
    """Wo die Abluft-Feuchteregel loslässt: `humidity_release_margin` unter der Obergrenze,
    aber nie unter dem Zielwert der Phase. `None`, wenn der Rand nicht sinnvoll passt."""
    release = band.maximum - config.humidity_release_margin
    if band.target < band.maximum:
        release = max(release, band.target)
    return release if 0.0 < release < band.maximum else None


def _plain_humidity_band(targets: dict[str, dict[str, float]]) -> HumidityBand | None:
    """Das Feuchteband ohne Kaskade — für `leading_metric: temperature+humidity`."""
    humidity = targets.get("humidity")
    if humidity is None:
        return None
    low, high = humidity.get("min"), humidity.get("max")
    if low is None or high is None:
        return None
    target = humidity.get("target", (low + high) / 2.0)
    return HumidityBand(low, target, high, "Zielband der Phase")


__all__ = [
    "DEFAULT_LEAF_OFFSET_K",
    "MIN_HYSTERESIS_GAP",
    "PID_TUNING_FIELDS",
    "RULE_PREFIX",
    "HumidityBand",
    "SynthesisConfig",
    "SynthesisResult",
    "humidity_band_for_vpd",
    "humidity_for_vpd",
    "synthesize",
]
