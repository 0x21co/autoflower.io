"""Umrechnungen zwischen Temperatur, Feuchte und VPD.

Liegt in `core`, weil zwei Schichten damit rechnen: der Grow-Simulator (Spec §49) und
die Derived Metrics Engine (§21). Einmal, richtig und getestet, statt zweimal
ungefähr — ein Vorzeichenfehler wäre sonst erst am Chart zu sehen.

Grundlage ist die Magnus-Formel in der Fassung von Tetens für Wasser über
flüssiger Oberfläche. Sie ist zwischen 0 und 50 °C auf etwa 0,1 % genau — mehr als
genug für einen Grow, und deutlich einfacher als die Gleichungen der ASHRAE.

Einheiten, durchgängig:

| Größe | Einheit |
|---------|---------|
| Temperatur | °C |
| Dampfdruck | kPa |
| absolute Feuchte | g/m³ |
| relative Feuchte | % |
| VPD | kPa |
"""

from __future__ import annotations

import math

MAGNUS_A = 17.27
MAGNUS_B = 237.3
"""Koeffizienten der Magnus-Tetens-Formel."""

WATER_VAPOR_GAS_CONSTANT = 461.5
"""Spezifische Gaskonstante von Wasserdampf in J/(kg·K)."""

KELVIN = 273.15


def saturation_vapor_pressure(temperature_c: float) -> float:
    """Sättigungsdampfdruck in kPa.

    Das ist der Dampfdruck, den Luft dieser Temperatur bei 100 % relativer Feuchte
    hat. Alles andere in diesem Modul hängt daran.
    """
    return 0.6108 * math.exp(MAGNUS_A * temperature_c / (temperature_c + MAGNUS_B))


def vapor_pressure(temperature_c: float, relative_humidity: float) -> float:
    """Tatsächlicher Dampfdruck in kPa aus Temperatur und relativer Feuchte."""
    return saturation_vapor_pressure(temperature_c) * relative_humidity / 100.0


def absolute_humidity(temperature_c: float, relative_humidity: float) -> float:
    """Absolute Feuchte in g/m³.

    Das Modell rechnet intern mit dieser Größe, nicht mit der relativen Feuchte:
    absolute Feuchte ist eine Erhaltungsgröße. Wenn Luft sich abkühlt, steigt die
    relative Feuchte, ohne dass ein Gramm Wasser dazugekommen ist — genau das erklärt
    den Feuchtigkeitsanstieg nach Lights-Off (Spec §31).
    """
    pressure_pa = vapor_pressure(temperature_c, relative_humidity) * 1000.0
    return pressure_pa / (WATER_VAPOR_GAS_CONSTANT * (temperature_c + KELVIN)) * 1000.0


def relative_humidity(temperature_c: float, absolute_humidity_g_m3: float) -> float:
    """Relative Feuchte in % aus Temperatur und absoluter Feuchte.

    Der Rückweg von `absolute_humidity`. Auf 0..100 begrenzt: übersättigte Luft
    kondensiert in der Realität, und ein Sensor kann nie mehr als 100 % melden.
    """
    pressure_kpa = (
        absolute_humidity_g_m3
        / 1000.0
        * WATER_VAPOR_GAS_CONSTANT
        * (temperature_c + KELVIN)
        / 1000.0
    )
    saturation = saturation_vapor_pressure(temperature_c)
    if saturation <= 0.0:
        return 0.0
    return max(0.0, min(100.0, pressure_kpa / saturation * 100.0))


def vpd(temperature_c: float, relative_humidity_pct: float) -> float:
    """Dampfdruckdefizit der Luft in kPa (Spec §21).

    Differenz zwischen dem Dampfdruck, den die Luft bei dieser Temperatur haben
    könnte, und dem, den sie hat.
    """
    saturation = saturation_vapor_pressure(temperature_c)
    return max(0.0, saturation - saturation * relative_humidity_pct / 100.0)


def leaf_vpd(
    air_temperature_c: float, relative_humidity_pct: float, leaf_temperature_c: float
) -> float:
    """Blatt-VPD in kPa (Spec §21).

    Die für die Pflanze relevante Größe: der Sättigungsdampfdruck wird mit der
    **Blatt**temperatur gebildet, der tatsächliche Dampfdruck mit der Luft. Ein Blatt
    ist unter Licht wärmer als die Luft — dann ist das Blatt-VPD höher als das
    Luft-VPD, und die Pflanze verliert mehr Wasser, als ein Blick auf die
    Raumwerte vermuten lässt.
    """
    return max(
        0.0,
        saturation_vapor_pressure(leaf_temperature_c)
        - vapor_pressure(air_temperature_c, relative_humidity_pct),
    )


def dew_point(temperature_c: float, relative_humidity_pct: float) -> float:
    """Taupunkt in °C.

    Für Kondensationswarnungen: sinkt eine Oberfläche unter den Taupunkt, bildet
    sich Wasser — die Vorstufe von Schimmel.
    """
    if relative_humidity_pct <= 0.0:
        return float("-inf")
    gamma = MAGNUS_A * temperature_c / (MAGNUS_B + temperature_c) + math.log(
        relative_humidity_pct / 100.0
    )
    return MAGNUS_B * gamma / (MAGNUS_A - gamma)


def air_density(temperature_c: float) -> float:
    """Dichte trockener Luft in kg/m³ bei Normaldruck.

    Für die Wärmekapazität der Luft in der Box. Der Feuchteanteil wird
    vernachlässigt — er ändert die Dichte um unter 1 %.
    """
    return 101_325.0 / (287.05 * (temperature_c + KELVIN))


def humidity_for_air_vpd(vpd_kpa: float, temperature_c: float) -> float:
    """Relative Feuchte in %, bei der die Luft bei `temperature_c` das gegebene Luft-VPD hat.

    Die Umkehrung von `vpd`. Auf 0–100 begrenzt.
    """
    saturation = saturation_vapor_pressure(temperature_c)
    if saturation <= 0.0:
        return 0.0
    return max(0.0, min(100.0, 100.0 * (1.0 - vpd_kpa / saturation)))


def temperature_for_air_vpd(vpd_kpa: float, humidity_pct: float) -> float | None:
    """Lufttemperatur in °C, bei der `humidity_pct` das gegebene Luft-VPD ergibt.

    Das VPD steigt bei fester Feuchte mit der Temperatur, deshalb genügt eine Bisektion.
    `None`, wenn es im Bereich -10..60 °C keine Lösung gibt (z. B. bei 100 % Feuchte).
    """
    low, high = -10.0, 60.0
    if not vpd(low, humidity_pct) <= vpd_kpa <= vpd(high, humidity_pct):
        return None
    for _ in range(60):
        middle = (low + high) / 2.0
        if vpd(middle, humidity_pct) < vpd_kpa:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0
