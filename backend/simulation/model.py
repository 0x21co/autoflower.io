"""Physikalisches Modell einer Growbox (Spec §49, §50).

Das Modell ist bewusst einfach gehalten — es soll nicht die Realität vorhersagen,
sondern sich **wie** die Realität verhalten: Abluft senkt die Feuchte, Licht hebt die
Temperatur, nach Lights-Off steigt die relative Feuchte, obwohl kein Wasser dazukommt.
Wenn eine Regel im Simulator vernünftig arbeitet, arbeitet sie auch am echten Grow
vernünftig.

## Zustandsgrößen

| Größe | Einheit | Warum diese |
|---------|---------|-------------|
| `air_temperature` | °C | |
| `absolute_humidity` | g/m³ | Erhaltungsgröße — relative Feuchte wird berechnet |
| `co2` | ppm | |
| `mass_temperature` | °C | Töpfe, Substrat, Wände: sorgt für Trägheit |
| `substrate_moisture` | % | |
| `water_temperature` | °C | |

Die relative Feuchte ist **kein** Zustand, sondern Ergebnis. Sonst würde das Modell
den Effekt verschenken, um den es in Spec §31 geht: Luft kühlt nach Lights-Off ab,
die relative Feuchte steigt, ohne dass ein Gramm Wasser dazugekommen ist.

## Bilanzen pro Zeitschritt

1. **Luftaustausch** durch die Abluft — Temperatur, Feuchte und CO2 nähern sich der
   Aussenluft an, exponentiell nach Luftwechselrate.
2. **Wärmeeinträge** aus Licht, Heizung, Geräten; Kühlung durch Klimaanlage.
3. **Wärmeaustausch** zwischen Luft und thermischer Masse — dadurch reagiert die Box
   träge, nicht sprunghaft.
4. **Wärmeverlust** durch die Hülle an den Raum.
5. **Feuchtequellen**: Transpiration der Pflanzen, Verdunstung aus dem Substrat,
   Luftbefeuchter. **Senken**: Entfeuchter, Kondensation an der Klimaanlage.
6. **CO2**: Photosynthese verbraucht, Injektion und Aussenluft führen zu.
7. **Substrat**: Bewässerung füllt, Transpiration und Verdunstung entleeren.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from core.psychrometrics import (
    absolute_humidity,
    air_density,
    leaf_vpd,
    relative_humidity,
    saturation_vapor_pressure,
    vpd,
)
from core.psychrometrics import vapor_pressure as vapor_pressure_of

AIR_HEAT_CAPACITY = 1005.0
"""Spezifische Wärmekapazität von Luft in J/(kg·K)."""

WATER_LATENT_HEAT = 2_450_000.0
"""Verdampfungsenthalpie von Wasser in J/kg bei 20 °C — Transpiration kühlt."""

SUBSTRATE_EVAPORATION_CONDUCTANCE = 120.0
"""Verdunstung aus dem Substrat in g/(m²·h·kPa).

Getrennt von der Transpiration, weil sie **nicht** am Licht hängt, sondern an der
Temperatur des Substrats und am Dampfdruckdefizit der Luft. Genau daraus entsteht der
Feuchtigkeitsanstieg nach Lights-Off (Spec §31): die Luft kühlt schnell ab, das
feuchte Substrat bleibt warm und verdunstet weiter.
"""


@dataclass(slots=True)
class BoxGeometry:
    """Abmessungen und bauliche Eigenschaften."""

    width_m: float = 0.6
    depth_m: float = 0.6
    height_m: float = 1.8
    """Standardmass einer 60x60-Box (Spec §13)."""

    thermal_mass_kg: float = 25.0
    """Töpfe, Substrat, Traggestell. Bestimmt, wie träge die Box reagiert."""

    thermal_mass_capacity: float = 2000.0
    """Spezifische Wärmekapazität der Masse in J/(kg·K); feuchtes Substrat liegt
    zwischen Wasser (4180) und Erde (800)."""

    envelope_conductance: float = 3.5
    """Wärmedurchgang der Hülle in W/K. Eine Stoffbox verliert deutlich mehr als
    ein gedämmter Raum."""

    mass_coupling: float = 12.0
    """Wärmeübergang Luft/Masse in W/K."""

    substrate_capacity_ml: float = 8000.0
    """Wasserspeicher des Substrats zwischen 0 und 100 % Feuchte, in ml.

    Vier 11-Liter-Töpfe halten mehrere Liter nutzbares Wasser. Ein zu klein
    angesetzter Speicher lässt die Box binnen eines Tages austrocknen und
    verschenkt damit genau den Effekt, den das Modell zeigen soll.
    """

    @property
    def volume_m3(self) -> float:
        return self.width_m * self.depth_m * self.height_m

    @property
    def floor_area_m2(self) -> float:
        return self.width_m * self.depth_m


@dataclass(slots=True)
class PlantModel:
    """Vereinfachtes Pflanzenmodell."""

    leaf_area_m2: float = 0.8
    """Blattfläche. Wächst im echten Grow; hier konstant je Szenario."""

    stomatal_conductance: float = 0.006
    """Leitwert in g/(m²·s·kPa). Bestimmt, wie viel Wasser bei gegebenem VPD
    transpiriert wird."""

    night_factor: float = 0.15
    """Anteil der Transpiration bei geschlossenen Stomata. Nicht null: auch nachts
    verliert die Pflanze etwas Wasser."""

    co2_uptake_max: float = 0.9
    """Maximale CO2-Aufnahme in g/h bei voller Beleuchtung."""

    respiration: float = 0.08
    """CO2-Abgabe durch Atmung in g/h, auch im Dunkeln."""


@dataclass(slots=True)
class Environment:
    """Bedingungen ausserhalb der Box."""

    temperature_c: float = 21.0
    relative_humidity: float = 45.0
    co2_ppm: float = 420.0

    def absolute_humidity(self) -> float:
        return absolute_humidity(self.temperature_c, self.relative_humidity)


@dataclass(slots=True)
class DeviceSpec:
    """Physikalische Wirkung eines Geräts bei 100 % Ausgang.

    Der Simulator kennt keine Gerätetypen als Sonderfälle — er kennt Wirkungen.
    Ein neues Gerät ist ein neuer Eintrag, keine neue Verzweigung im Code.
    """

    kind: str
    """Freier Bezeichner, entspricht `Device.type`."""

    heat_w: float = 0.0
    """Wärmeeintrag in W. Negativ für Kühlung."""

    airflow_m3_h: float = 0.0
    """Luftaustausch mit der Umgebung in m³/h."""

    mixing: float = 0.0
    """Durchmischung, 0..1 bei vollem Ausgang. Erhöht den Wärmeübergang zwischen
    Luft und Masse und die Transpiration."""

    humidify_g_h: float = 0.0
    """Wasser in die Luft in g/h. Negativ für Entfeuchtung."""

    co2_g_h: float = 0.0
    """CO2-Zufuhr in g/h."""

    water_ml_h: float = 0.0
    """Bewässerung in ml/h."""

    power_w: float = 0.0
    """Elektrische Leistungsaufnahme bei 100 % (Spec §39). Nicht identisch mit
    `heat_w`: eine Abluft nimmt Leistung auf, heizt die Box aber kaum."""

    light_fraction: float = 0.0
    """Anteil am Lichtangebot, 0..1. Steuert Photosynthese und Blatterwärmung."""


@dataclass(slots=True)
class BoxState:
    """Momentanzustand der Box."""

    air_temperature: float = 22.0
    absolute_humidity_g_m3: float = 10.0
    co2_ppm: float = 420.0
    mass_temperature: float = 22.0
    substrate_moisture: float = 60.0
    water_temperature: float = 20.0
    elapsed_s: float = 0.0

    # ── Abgeleitete Größen (Spec §21) ────────────────────────────────────────

    @property
    def relative_humidity(self) -> float:
        return relative_humidity(self.air_temperature, self.absolute_humidity_g_m3)

    @property
    def vpd(self) -> float:
        return vpd(self.air_temperature, self.relative_humidity)

    def leaf_temperature(self, light_fraction: float, mixing: float) -> float:
        """Blatttemperatur.

        Unter Licht sind Blätter wärmer als die Luft; Durchmischung und
        Transpiration kühlen sie. Der Aufschlag von bis zu 2 K bei voller
        Beleuchtung entspricht dem, was man mit einer IR-Kamera im Zelt sieht.
        """
        warming = 2.0 * light_fraction * (1.0 - 0.5 * min(1.0, mixing))
        return self.air_temperature + warming

    def leaf_vpd(self, light_fraction: float, mixing: float) -> float:
        return leaf_vpd(
            self.air_temperature,
            self.relative_humidity,
            self.leaf_temperature(light_fraction, mixing),
        )

    @property
    def dew_point_reached(self) -> bool:
        """Ob die Luft gesättigt ist — Kondensation, Vorstufe von Schimmel."""
        return self.relative_humidity >= 99.5


@dataclass(slots=True)
class StepResult:
    """Was ein Zeitschritt bewirkt hat.

    Der Simulator gibt nicht nur den neuen Zustand zurück, sondern auch die
    Einzelbeiträge. Damit ist nachvollziehbar, warum die Feuchte gestiegen ist —
    dieselbe Anforderung wie an die Automation selbst (Spec §2).
    """

    state: BoxState
    light_fraction: float = 0.0
    air_changes_per_hour: float = 0.0
    heat_in_w: float = 0.0
    heat_out_w: float = 0.0
    transpiration_g_h: float = 0.0
    evaporation_g_h: float = 0.0
    humidifier_g_h: float = 0.0
    exchange_moisture_g_h: float = 0.0
    condensation_g: float = 0.0
    power_w: float = 0.0
    energy_wh: float = 0.0


class GrowBox:
    """Simulierte Growbox.

    Benutzung:

        box = GrowBox(devices={"light-main": DeviceSpec(kind="light", ...)})
        result = box.step({"light-main": 82.0}, dt_s=10.0)
        result.state.relative_humidity

    Die Ausgangswerte sind Prozent (0..100) je Gerät — genau das, was das Actuation
    Gateway später an die Treiber gibt.
    """

    def __init__(
        self,
        devices: dict[str, DeviceSpec],
        geometry: BoxGeometry | None = None,
        plants: PlantModel | None = None,
        outside: Environment | None = None,
        state: BoxState | None = None,
        seed: int = 42,
        noise: float = 1.0,
    ) -> None:
        self.devices = devices
        self.geometry = geometry or BoxGeometry()
        self.plants = plants or PlantModel()
        self.outside = outside or Environment()
        self.state = state or BoxState()
        self.noise = noise
        """Rauschstärke als Faktor. 1.0 entspricht dem, was ein handelsüblicher
        Sensor liefert; 0.0 schaltet das Rauschen ab (für Modelltests)."""

        # Eigener Zufallsgenerator: gleicher Seed, gleiche Kurve — unabhängig davon,
        # was sonst im Prozess `random` benutzt (Spec §49, Reproduzierbarkeit).
        self._random = random.Random(seed)

    # ── Ein Zeitschritt ────────────────────────────────────────────────────────

    def step(self, outputs: dict[str, float], dt_s: float) -> StepResult:
        """Rechnet einen Zeitschritt.

        `outputs` sind Geräteausgänge in Prozent. Fehlende Geräte gelten als aus.
        """
        if dt_s <= 0:
            raise ValueError("dt_s muss positiv sein")

        geometry = self.geometry
        volume = geometry.volume_m3
        state = self.state

        light_fraction = self._light_fraction(outputs)
        mixing = self.sum_effect(outputs, "mixing")
        airflow = self.sum_effect(outputs, "airflow_m3_h")

        result = StepResult(state=state, light_fraction=light_fraction)

        # 1. Luftaustausch. Exponentielle Annäherung statt linearer Mischung: bei
        #    grossem Zeitschritt würde linear über das Ziel hinausschiessen.
        ach = airflow / volume if volume > 0 else 0.0
        exchanged = 1.0 - math.exp(-ach * dt_s / 3600.0)
        result.air_changes_per_hour = ach

        outside_ah = self.outside.absolute_humidity()
        moisture_before = state.absolute_humidity_g_m3

        state.air_temperature += exchanged * (self.outside.temperature_c - state.air_temperature)
        state.absolute_humidity_g_m3 += exchanged * (outside_ah - state.absolute_humidity_g_m3)
        state.co2_ppm += exchanged * (self.outside.co2_ppm - state.co2_ppm)

        result.exchange_moisture_g_h = (
            (state.absolute_humidity_g_m3 - moisture_before) * volume * 3600.0 / dt_s
        )

        # 2./3./4. Wärmebilanz der Luft.
        air_mass = volume * air_density(state.air_temperature)
        air_capacity = air_mass * AIR_HEAT_CAPACITY

        heat_in = self.sum_effect(outputs, "heat_w")
        result.heat_in_w = heat_in

        mass_coupling = geometry.mass_coupling * (1.0 + mixing)
        mass_flow = mass_coupling * (state.mass_temperature - state.air_temperature)
        envelope_flow = geometry.envelope_conductance * (
            self.outside.temperature_c - state.air_temperature
        )
        result.heat_out_w = -envelope_flow

        # 5. Feuchtequellen und -senken.
        transpiration = self._transpiration(light_fraction, mixing)
        evaporation = self._substrate_evaporation(mixing)
        humidifier = self.sum_effect(outputs, "humidify_g_h")
        result.transpiration_g_h = transpiration
        result.evaporation_g_h = evaporation
        result.humidifier_g_h = humidifier

        # Verdampfen kostet Energie: beides kühlt die Luft.
        evaporated_g_h = transpiration + evaporation
        evaporative_cooling = -(evaporated_g_h / 3600.0 / 1000.0) * WATER_LATENT_HEAT

        net_heat = heat_in + mass_flow + envelope_flow + evaporative_cooling
        state.air_temperature += net_heat * dt_s / air_capacity

        # Thermische Masse gegenläufig. Die Verdunstung aus dem Substrat entzieht
        # ihr Wärme — deshalb bleibt das Medium kühler als die Luft unter Licht.
        mass_capacity = geometry.thermal_mass_kg * geometry.thermal_mass_capacity
        substrate_cooling = (evaporation / 3600.0 / 1000.0) * WATER_LATENT_HEAT
        state.mass_temperature -= (mass_flow + substrate_cooling) * dt_s / mass_capacity

        moisture_g = (transpiration + evaporation + humidifier) * dt_s / 3600.0
        state.absolute_humidity_g_m3 = max(0.0, state.absolute_humidity_g_m3 + moisture_g / volume)

        # Kondensation: übersättigte Luft gibt Wasser ab, statt 120 % zu melden.
        result.condensation_g = self._condense(volume)

        # 6. CO2.
        self._update_co2(outputs, light_fraction, dt_s, volume)

        # 7. Substrat und Wasser.
        self._update_substrate(outputs, transpiration + evaporation, dt_s)
        state.water_temperature += (
            0.05 * (state.air_temperature - state.water_temperature) * dt_s / 60.0
        )

        # Leistung und Energie (Spec §39).
        result.power_w = self.sum_effect(outputs, "power_w")
        result.energy_wh = result.power_w * dt_s / 3600.0

        state.elapsed_s += dt_s
        result.state = state
        return result

    # ── Teilmodelle ────────────────────────────────────────────────────────────

    def sum_effect(self, outputs: dict[str, float], attribute: str) -> float:
        """Summiert eine Wirkung über alle Geräte, gewichtet mit dem Ausgang.

        Öffentlich, weil auch der Runner sie braucht — etwa für die Wassermenge
        oder den Durchmischungsgrad eines Zeitschritts.
        """
        total = 0.0
        for device_id, spec in self.devices.items():
            output = outputs.get(device_id, 0.0)
            if output <= 0.0:
                continue
            total += getattr(spec, attribute) * output / 100.0
        return total

    def _light_fraction(self, outputs: dict[str, float]) -> float:
        """Lichtangebot als Anteil des Maximums, 0..1."""
        total = sum(spec.light_fraction for spec in self.devices.values())
        if total <= 0.0:
            return 0.0
        return min(1.0, self.sum_effect(outputs, "light_fraction") / total)

    def _transpiration(self, light_fraction: float, mixing: float) -> float:
        """Transpiration in g/h.

        Proportional zum Blatt-VPD, zur Blattfläche und zur Stomataöffnung. Nachts
        läuft sie nicht auf null, sondern auf `night_factor` — Pflanzen verlieren auch
        im Dunkeln Wasser. Durchmischung erhöht den Austausch an der Blattoberfläche.
        """
        plants = self.plants
        openness = plants.night_factor + (1.0 - plants.night_factor) * light_fraction
        boundary = 1.0 + 0.6 * min(1.0, mixing)
        driving_vpd = self.state.leaf_vpd(light_fraction, mixing)
        return (
            plants.stomatal_conductance
            * plants.leaf_area_m2
            * driving_vpd
            * openness
            * boundary
            * 3600.0
        )

    def _substrate_evaporation(self, mixing: float) -> float:
        """Verdunstung aus dem Substrat in g/h.

        Angetrieben vom Dampfdruckunterschied zwischen der Substratoberfläche (auf
        Temperatur der thermischen Masse) und der Luft — nicht vom Licht. Deshalb
        läuft sie nach Lights-Off weiter, während die Transpiration einbricht.
        """
        state = self.state
        driving = saturation_vapor_pressure(state.mass_temperature) - vapor_pressure_of(
            state.air_temperature, state.relative_humidity
        )
        if driving <= 0.0:
            return 0.0
        return (
            SUBSTRATE_EVAPORATION_CONDUCTANCE
            * self.geometry.floor_area_m2
            * driving
            * (state.substrate_moisture / 100.0)
            * (1.0 + 0.5 * min(1.0, mixing))
        )

    def _condense(self, volume: float) -> float:
        """Führt übersättigte Luft auf 100 % zurück und meldet das Kondensat."""
        state = self.state
        maximum = absolute_humidity(state.air_temperature, 100.0)
        if state.absolute_humidity_g_m3 <= maximum:
            return 0.0
        condensed = (state.absolute_humidity_g_m3 - maximum) * volume
        state.absolute_humidity_g_m3 = maximum
        return condensed

    def _update_co2(
        self, outputs: dict[str, float], light_fraction: float, dt_s: float, volume: float
    ) -> None:
        """CO2-Bilanz.

        Photosynthese verbraucht CO2 proportional zum Licht und — mit Sättigung — zur
        Konzentration. Atmung gibt auch im Dunkeln CO2 ab.
        """
        plants = self.plants
        state = self.state
        saturation = state.co2_ppm / (state.co2_ppm + 300.0)
        uptake = plants.co2_uptake_max * light_fraction * saturation
        net_g_h = self.sum_effect(outputs, "co2_g_h") + plants.respiration - uptake
        # 1 g CO2 entspricht bei Normalbedingungen etwa 556 ml, also 556/volume ppm.
        state.co2_ppm = max(
            0.0, state.co2_ppm + net_g_h * dt_s / 3600.0 * 556.0 / max(volume, 0.001)
        )

    def _update_substrate(
        self, outputs: dict[str, float], water_loss_g_h: float, dt_s: float
    ) -> None:
        """Substratfeuchte in Prozent.

        Bewässerung füllt, Transpiration und Oberflächenverdunstung entleeren. Die
        Kapazität ergibt sich aus der Grundfläche — 1 % entspricht hier 40 ml je m².
        """
        state = self.state
        capacity_ml = max(self.geometry.substrate_capacity_ml, 1.0)
        added = self.sum_effect(outputs, "water_ml_h") * dt_s / 3600.0
        removed = water_loss_g_h * dt_s / 3600.0
        state.substrate_moisture = max(
            0.0, min(100.0, state.substrate_moisture + (added - removed) / capacity_ml * 100.0)
        )

    # ── Messwerte ──────────────────────────────────────────────────────────────

    def read(self, quantity: str, light_fraction: float = 0.0, mixing: float = 0.0) -> float:
        """Liefert einen Messwert mit Rauschen.

        Ein echter Sensor liefert keine glatte Kurve. Ohne Rauschen würden
        Trendberechnung (§21) und Anomalieerkennung (§29) im Simulator besser
        funktionieren als im Betrieb — und genau das wäre irreführend.
        """
        state = self.state
        values: dict[str, float] = {
            "temperature": state.air_temperature,
            "humidity": state.relative_humidity,
            "co2": state.co2_ppm,
            "vpd": state.vpd,
            "leaf_temperature": state.leaf_temperature(light_fraction, mixing),
            "substrate_moisture": state.substrate_moisture,
            "water_temperature": state.water_temperature,
            "light": 60_000.0 * light_fraction,
            "ppfd": 900.0 * light_fraction,
        }
        if quantity not in values:
            raise KeyError(quantity)
        value = values[quantity]
        if self.noise <= 0.0:
            return value
        # Rauschen relativ zum Messbereich, nicht zum Wert: sonst rauscht 900 ppm CO2
        # absurd viel stärker als 25 °C.
        # Standardabweichung je Größe, in der Einheit der Größe.
        scale = {
            "temperature": 0.15,
            "humidity": 0.4,
            "co2": 8.0,
            "vpd": 0.01,
            "leaf_temperature": 0.2,
            "substrate_moisture": 0.5,
            "water_temperature": 0.1,
            "light": 400.0,
            "ppfd": 6.0,
        }[quantity]
        return value + self._random.gauss(0.0, scale * self.noise)

    @property
    def saturation_pressure(self) -> float:
        """Sättigungsdampfdruck bei aktueller Lufttemperatur, in kPa."""
        return saturation_vapor_pressure(self.state.air_temperature)


def default_devices() -> dict[str, DeviceSpec]:
    """Gerätesatz, der zum Seed-Grow passt (`core.seed`).

    Die Zahlen sind für eine 60x60-Box mit 200-W-LED plausibel gewählt: die Lampe
    setzt fast ihre gesamte Leistung in Wärme um, die Abluft schafft etwa 25
    Luftwechsel pro Stunde bei Vollgas.
    """
    return {
        "light-main": DeviceSpec(kind="light", heat_w=190.0, power_w=200.0, light_fraction=1.0),
        "exhaust-main": DeviceSpec(kind="exhaust", airflow_m3_h=50.0, power_w=85.0, mixing=0.3),
        "circulation-main": DeviceSpec(kind="circulation", mixing=1.0, power_w=25.0, heat_w=20.0),
        "humidifier-main": DeviceSpec(
            kind="humidifier", humidify_g_h=300.0, power_w=45.0, heat_w=10.0
        ),
    }
