"""Psychrometrie (Spec §21).

Die Referenzwerte stammen aus Tabellenwerken zur Magnus-Formel. Sie sind hier
festgeschrieben, weil auch die Derived Metrics Engine (WP-009) mit diesen Funktionen
rechnet — ein Vorzeichenfehler wäre sonst erst am Chart zu sehen.
"""

from __future__ import annotations

import pytest

from core.psychrometrics import (
    absolute_humidity,
    air_density,
    dew_point,
    leaf_vpd,
    relative_humidity,
    saturation_vapor_pressure,
    vapor_pressure,
    vpd,
)


@pytest.mark.parametrize(
    ("temperature", "expected_kpa"),
    [
        (0.0, 0.611),
        (10.0, 1.228),
        (20.0, 2.339),
        (25.0, 3.169),
        (30.0, 4.243),
        (40.0, 7.376),
    ],
)
def test_saturation_vapor_pressure_matches_the_table(
    temperature: float, expected_kpa: float
) -> None:
    assert saturation_vapor_pressure(temperature) == pytest.approx(expected_kpa, rel=0.01)


def test_vapor_pressure_scales_with_relative_humidity() -> None:
    assert vapor_pressure(25.0, 100.0) == pytest.approx(saturation_vapor_pressure(25.0))
    assert vapor_pressure(25.0, 50.0) == pytest.approx(saturation_vapor_pressure(25.0) / 2)
    assert vapor_pressure(25.0, 0.0) == 0.0


@pytest.mark.parametrize(
    ("temperature", "humidity", "expected_g_m3"),
    [
        (20.0, 100.0, 17.3),
        (20.0, 50.0, 8.65),
        (25.0, 60.0, 13.8),
        (30.0, 40.0, 12.1),
    ],
)
def test_absolute_humidity_matches_the_table(
    temperature: float, humidity: float, expected_g_m3: float
) -> None:
    assert absolute_humidity(temperature, humidity) == pytest.approx(expected_g_m3, rel=0.02)


@pytest.mark.parametrize("temperature", [15.0, 20.0, 25.0, 30.0])
@pytest.mark.parametrize("humidity", [20.0, 45.0, 70.0, 95.0])
def test_absolute_and_relative_humidity_are_inverse(temperature: float, humidity: float) -> None:
    absolute = absolute_humidity(temperature, humidity)
    assert relative_humidity(temperature, absolute) == pytest.approx(humidity, rel=1e-6)


def test_cooling_air_raises_relative_humidity_without_added_water() -> None:
    """Der Kern des Effekts aus Spec §31.

    Die absolute Feuchte bleibt gleich, die Luft kühlt ab — und die relative Feuchte
    steigt. Deshalb rechnet das Modell intern mit der absoluten Feuchte.
    """
    absolute = absolute_humidity(27.0, 55.0)
    assert relative_humidity(22.0, absolute) > 70.0
    assert relative_humidity(19.0, absolute) > 85.0


def test_relative_humidity_is_capped_at_one_hundred() -> None:
    """Übersättigte Luft kondensiert; ein Sensor meldet nie 120 %."""
    assert relative_humidity(15.0, absolute_humidity(30.0, 100.0)) == 100.0


def test_relative_humidity_of_dry_air_is_zero() -> None:
    assert relative_humidity(25.0, 0.0) == 0.0


@pytest.mark.parametrize(
    ("temperature", "humidity", "expected"),
    [
        (25.0, 50.0, 1.585),
        (25.0, 60.0, 1.268),
        (22.0, 55.0, 1.190),
        (28.0, 65.0, 1.325),
    ],
)
def test_vpd_matches_the_table(temperature: float, humidity: float, expected: float) -> None:
    assert vpd(temperature, humidity) == pytest.approx(expected, rel=0.02)


def test_vpd_is_zero_at_saturation() -> None:
    assert vpd(25.0, 100.0) == pytest.approx(0.0)


def test_leaf_vpd_exceeds_air_vpd_when_the_leaf_is_warmer() -> None:
    """Unter Licht ist das Blatt wärmer — die Pflanze verliert mehr Wasser, als die
    Raumwerte vermuten lassen (Spec §21)."""
    air = vpd(25.0, 60.0)
    leaf = leaf_vpd(25.0, 60.0, 27.0)
    assert leaf > air


def test_leaf_vpd_falls_below_air_vpd_when_the_leaf_is_cooler() -> None:
    """Starke Transpiration kann das Blatt unter die Lufttemperatur kühlen."""
    assert leaf_vpd(25.0, 60.0, 23.0) < vpd(25.0, 60.0)


def test_leaf_vpd_equals_air_vpd_at_the_same_temperature() -> None:
    assert leaf_vpd(25.0, 60.0, 25.0) == pytest.approx(vpd(25.0, 60.0))


@pytest.mark.parametrize(
    ("temperature", "humidity", "expected"),
    [
        (25.0, 100.0, 25.0),
        (25.0, 60.0, 16.7),
        (20.0, 50.0, 9.3),
    ],
)
def test_dew_point_matches_the_table(temperature: float, humidity: float, expected: float) -> None:
    assert dew_point(temperature, humidity) == pytest.approx(expected, abs=0.3)


def test_dew_point_of_absolutely_dry_air_is_minus_infinity() -> None:
    assert dew_point(25.0, 0.0) == float("-inf")


def test_air_density_falls_with_temperature() -> None:
    assert air_density(0.0) == pytest.approx(1.293, rel=0.01)
    assert air_density(20.0) == pytest.approx(1.204, rel=0.01)
    assert air_density(40.0) < air_density(20.0)
