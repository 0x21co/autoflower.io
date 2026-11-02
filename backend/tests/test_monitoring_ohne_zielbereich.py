"""Gemessene Grössen ohne Zielbereich (WP-161).

**Der Fehler, den diese Datei festhält:** die Liste unter „Alle Messwerte" lief allein über
die Zielbereiche der aktiven Phase. Ein Sensor, der sauber liefert, war damit unsichtbar,
solange für seine Messgrösse kein Zielbereich hinterlegt war — und das ist genau der
Moment, in dem jemand nachsehen will, ob sein neuer Sensor funktioniert.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import ModuleType

from api.v1.monitoring import LABELS, QuantityStatus


def _status(quantity: str, state: str, **abweichungen: object) -> QuantityStatus:
    grund: dict[str, object] = {
        "quantity": quantity,
        "label": LABELS.get(quantity, quantity),
        "unit": "percent",
        "value": 42.0,
        "measured_at": datetime(2026, 9, 4, 12, 0, tzinfo=UTC),
        "target_min": None,
        "target": None,
        "target_max": None,
        "state": state,
        "deviation": None,
        "position": None,
        "share_in_range": None,
        "trend": None,
        "sensor_id": "sensor-1",
        "node_id": "node-1",
    }
    return QuantityStatus(**(grund | abweichungen))


class TestZustand:
    def test_measured_ist_ein_eigener_zustand(self) -> None:
        """Nicht `ok`: „in Ordnung" wäre ein Urteil, das niemand gefällt hat."""
        status = _status("substrate_moisture", "measured")
        assert status.state == "measured"
        assert status.target_min is None
        assert status.target_max is None

    def test_ohne_zielbereich_gibt_es_keine_abweichung(self) -> None:
        """Eine Abweichung setzt eine Grenze voraus, von der sie abweicht."""
        status = _status("substrate_moisture", "measured")
        assert status.deviation is None
        assert status.position is None

    def test_die_substratfeuchte_hat_einen_klartextnamen(self) -> None:
        """Sonst stünde in der Liste der Feldname."""
        assert LABELS["substrate_moisture"] == "Substratfeuchte"


class TestVorlagen:
    """WP-162 hat den Phasenvorlagen eine Substratfeuchte mitgegeben. WP-301 hat sie wieder
    entfernt: auf dem Dashboard sollen standardmässig nur Luftfeuchtigkeit, Temperatur und
    VPD als Zielwert stehen — die Grössen, die praktisch jede Anlage misst. Substratfeuchte
    (und PPFD, CO2, EC, pH) bleiben möglich, aber der Benutzer legt sie bei Bedarf selbst
    unter "Zielbereiche bearbeiten" an, statt dass jede Vorlage sie mitbringt."""

    def test_die_wachstumsphasen_haben_kein_substratfeuchte_band_mehr(self) -> None:
        from grow.phase_templates import load_bundled

        for kopf, koerper, _ in load_bundled():
            for phase in koerper["phases"]:
                assert (
                    "substrate_moisture" not in phase["targets"]
                ), f"{kopf['key']}/{phase['key']} hat noch Substratfeuchte im Standard"

    def test_nur_die_drei_kerngroessen_stehen_standardmaessig_im_ziel(self) -> None:
        """Luftfeuchtigkeit, Temperatur (Tag und Nacht) und VPD — sonst nichts."""
        from grow.phase_templates import load_bundled

        erlaubt = {"humidity", "temperature", "temperature_night", "vpd"}
        for kopf, koerper, _ in load_bundled():
            for phase in koerper["phases"]:
                unerwartet = set(phase["targets"]) - erlaubt
                assert not unerwartet, f"{kopf['key']}/{phase['key']}: {unerwartet}"

    def test_trocknung_und_fermentation_haben_keine_substratfeuchte(self) -> None:
        """Dort steht keine Pflanze im Topf — ein Zielbereich ohne Gegenstand wäre ein
        Alarm ohne Anlass."""
        from grow.phase_templates import load_bundled

        for _kopf, koerper, _ in load_bundled():
            for phase in koerper["phases"]:
                if phase["key"] in ("drying", "curing"):
                    assert "substrate_moisture" not in phase["targets"]

    def test_das_vpd_band_steigt_zur_bluete_hin(self) -> None:
        """Die fachliche Aussage der Vorlage: niedriges VPD am Anfang, hoeheres in der
        späten Blüte (WP-301-Tabelle aus dem Benutzerauftrag)."""
        from grow.phase_templates import load_bundled

        for kopf, koerper, _ in load_bundled():
            keimung = next(p for p in koerper["phases"] if p["key"] == "germination")
            spaet = next(p for p in koerper["phases"] if p["key"] == "late_flowering")
            assert keimung["targets"]["vpd"]["target"] < spaet["targets"]["vpd"]["target"], kopf[
                "key"
            ]


class TestNachtragen:
    """WP-165: die Bänder aus WP-162 haben keine laufende Anlage erreicht.

    Der Seed ist idempotent über `key` **und** `version` — die geänderte Vorlage behielt
    Version 1, also übersprang er sie bei jedem Update weiter. Seit WP-165 tragen die
    Vorlagen Version 2, und eine Migration trägt die Bänder in Phasen nach, die in einem
    bestehenden Grow schon liegen.
    """

    @staticmethod
    def _migration() -> ModuleType:
        """Die Migration als Modul. Ihr Dateiname beginnt mit einer Ziffer und ist
        deshalb nicht importierbar — sie wird über ihren Pfad geladen."""
        import importlib.util
        from pathlib import Path

        pfad = Path(__file__).resolve().parents[1] / (
            "migrations/versions/0039_substratfeuchte_baender.py"
        )
        spec = importlib.util.spec_from_file_location("migration_0039", pfad)
        assert spec is not None and spec.loader is not None
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
        return modul

    def test_die_vorlagen_tragen_eine_neue_version(self) -> None:
        """Wer die Datei ändert, hebt die Version — sonst ändert er nur die Datei."""
        from grow.phase_templates import load_bundled

        for kopf, _koerper, _ in load_bundled():
            assert int(kopf["version"]) >= 2, kopf["key"]

    def test_die_migration_traegt_dieselben_baender_wie_die_vorlage(self) -> None:
        """Zwei Quellen für dieselbe Zahl driften auseinander. Diese hier nicht."""
        from grow.phase_templates import load_bundled

        baender: dict[str, dict[str, float]] = self._migration().BAENDER
        for kopf, koerper, _ in load_bundled():
            for phase in koerper["phases"]:
                band = phase["targets"].get("substrate_moisture")
                if band is None:
                    continue
                nachgetragen = baender.get(str(phase["key"]))
                assert nachgetragen is not None, f"{kopf['key']}/{phase['key']} fehlt"
                assert nachgetragen == band, f"{kopf['key']}/{phase['key']} weicht ab"

    def test_trocknung_und_fermentation_werden_nicht_nachgetragen(self) -> None:
        """Dort steht keine Pflanze im Topf."""
        baender: dict[str, dict[str, float]] = self._migration().BAENDER
        assert "drying" not in baender
        assert "curing" not in baender
