"""Phasen-Templates: Rampen, Prüfung, Sicherheitsgrenzen, mitgelieferte Dateien (WP-082).

Der Schwerpunkt liegt auf den drei Stellen, an denen ein Fehler etwas kostet:

* **Die Interpolation** — sie erzeugt den Sollwert, nach dem später geregelt wird. Ein
  Test nur auf den Stützstellen bestünde auch eine Sprungfunktion.
* **Die Prüfung der Sicherheitsgrenzen** — sie ist der Grund, aus dem ein importiertes
  Template §35 nicht aushebeln kann.
* **Die mitgelieferten Dateien** — sie sind die Startausstattung. Sind sie kaputt,
  merkt es niemand, bis jemand einen Grow damit anlegt.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, GrowPhase, GrowStatus, PhaseTemplate
from grow.phase_templates import (
    apply,
    from_yaml,
    interpolate,
    load_bundled,
    narrowing_problems,
    normalize_light_schedule,
    targets_for_day,
    to_yaml,
    validate,
)

# ── Rampen: Interpolation ───────────────────────────────────────────────────────

RAMP = [{"day": 0, "target": 25.0}, {"day": 14, "target": 22.0}, {"day": 21, "target": 20.0}]


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (0, 25.0),
        (14, 22.0),
        (21, 20.0),
        (7, 23.5),  # Mitte des ersten Abschnitts
        (17, 22.0 - 2.0 * 3.0 / 7.0),  # 3 von 7 Tagen des zweiten Abschnitts
    ],
)
def test_the_ramp_is_linear_between_the_points(day: int, expected: float) -> None:
    """Auch **zwischen** den Stützstellen — sonst bestünde eine Sprungfunktion den Test."""
    value = interpolate(RAMP, day)
    assert value is not None
    assert value == pytest.approx(expected, abs=1e-9)


def test_the_ramp_holds_outside_its_points_instead_of_extrapolating() -> None:
    """Eine Phase dauert regelmässig länger als geplant.

    Der Phasenwechsel steht auf `confirm` — er wartet auf einen Menschen. Eine
    fortgesetzte Gerade führte in der späten Blüte nach zwei Zusatzwochen auf unter
    18 °C, also in einen Kälteschaden hinein, den niemand angeordnet hat.
    """
    assert interpolate(RAMP, -5) == 25.0
    assert interpolate(RAMP, 35) == 20.0


def test_unsorted_points_are_still_read_in_order() -> None:
    """Die Reihenfolge in der Datei ist die des Schreibers, nicht die der Tage."""
    shuffled = [{"day": 21, "target": 20.0}, {"day": 0, "target": 25.0}]
    assert interpolate(shuffled, 0) == 25.0
    assert interpolate(shuffled, 21) == 20.0


def test_a_ramp_without_usable_points_is_none_not_zero() -> None:
    """`None` heisst „keine Aussage" und lässt den Aufrufer auf `targets` zurückfallen.

    `0.0` wäre ein Zielwert — und zwar einer, auf den geregelt würde.
    """
    assert interpolate([], 3) is None
    assert interpolate([{"day": "drei", "target": 20.0}], 3) is None


# ── Rampen: Wirkung auf die Zielbereiche ────────────────────────────────────────


def test_a_ramp_moves_only_the_target_not_the_band() -> None:
    """`min`/`max` gehören der ganzen Phase.

    Würden sie mitwandern, wanderte der Alert-Rand mit — und ein Ausreisser fiele nicht
    mehr auf, weil sich die Grenze um ihn herum verschoben hat.
    """
    result = targets_for_day(
        {"temperature": {"min": 20.0, "target": 22.0, "max": 25.0}},
        {"temperature": RAMP},
        day=0,
    )
    assert result["temperature"] == {"min": 20.0, "target": 25.0, "max": 25.0}


def test_a_ramp_running_out_of_its_band_is_clamped_not_executed() -> None:
    """Ein Sollwert ausserhalb des eigenen Zielbands wäre ein Regler, der seinen eigenen
    Alarm auslöst. `validate` meldet den Fehler; hier wird er nicht auch ausgeführt."""
    result = targets_for_day(
        {"temperature": {"min": 20.0, "max": 24.0}},
        {"temperature": [{"day": 0, "target": 30.0}, {"day": 10, "target": 30.0}]},
        day=5,
    )
    assert result["temperature"]["target"] == 24.0


def test_quantities_without_a_ramp_keep_their_target() -> None:
    result = targets_for_day({"humidity": {"min": 40.0, "target": 45.0, "max": 52.0}}, {}, day=9)
    assert result["humidity"]["target"] == 45.0


# ── Sicherheitsgrenzen ──────────────────────────────────────────────────────────


def test_a_template_may_tighten_a_limit() -> None:
    assert narrowing_problems({"max_temperature": 28.0}, {"max_temperature": 32.0}) == []


def test_a_template_may_not_loosen_a_limit() -> None:
    """Ohne diese Prüfung wäre eine mitgebrachte Datei ein Weg, §35 auszuhebeln."""
    problems = narrowing_problems({"max_temperature": 40.0}, {"max_temperature": 32.0})
    assert len(problems) == 1
    assert "nur enger" in problems[0]


def test_a_higher_minimum_is_the_tighter_one() -> None:
    """Der Fall, an dem eine naive Prüfung („neu <= alt") scheitert.

    Bei `min_temperature` ist der **höhere** Wert die strengere Grenze. Deshalb steht die
    Richtung je Schlüssel in einer Tabelle und wird nicht aus dem Namen geraten.
    """
    assert narrowing_problems({"min_temperature": 16.0}, {"min_temperature": 12.0}) == []
    assert narrowing_problems({"min_temperature": 8.0}, {"min_temperature": 12.0}) != []


def test_an_unset_limit_accepts_any_value() -> None:
    """Von „unbegrenzt" aus ist jede Zahl eine Verschärfung."""
    assert narrowing_problems({"max_temperature": 40.0}, {}) == []


def test_device_bound_limits_do_not_belong_in_a_template() -> None:
    """Sie nennen Geräte-IDs und sind je Anlage andere Geräte."""
    problems = narrowing_problems({"device_ranges": {}}, {})
    assert problems and "gehört nicht in ein Template" in problems[0]


# ── Prüfung ─────────────────────────────────────────────────────────────────────


def _phase(**overrides: Any) -> dict[str, Any]:
    return {"key": "seedling", "name": "Keimling", "ordinal": 0, **overrides}


def test_a_template_without_phases_says_nothing() -> None:
    problems = validate({"phases": []})
    assert problems and "ohne Phasen sagt nichts" in problems[0]


def test_two_phases_at_the_same_position_are_rejected() -> None:
    """`grow_phase` hat einen Unique-Index darauf — sonst schlägt erst das Speichern fehl."""
    data = {"phases": [_phase(ordinal=1), _phase(key="veg", name="Wachstum", ordinal=1)]}
    assert "zwei Phasen haben dieselbe 'ordinal'" in validate(data)


def test_a_contradictory_target_band_is_rejected() -> None:
    data = {"phases": [_phase(targets={"temperature": {"min": 28.0, "max": 22.0}})]}
    assert any("liegt über max" in problem for problem in validate(data))


def test_a_target_outside_its_own_band_is_rejected() -> None:
    data = {"phases": [_phase(targets={"temperature": {"min": 20.0, "target": 30.0, "max": 25.0}})]}
    assert any("target 30 liegt über max 25" in problem for problem in validate(data))


def test_a_ramp_leaving_its_band_is_reported() -> None:
    """Im Betrieb wird der Wert eingepasst — aber das ist Schadensbegrenzung.

    Gemeldet gehört er trotzdem, denn in der Datei steht eine Absicht, die so nicht
    umgesetzt wird.
    """
    data = {
        "phases": [
            _phase(
                targets={"temperature": {"min": 20.0, "max": 25.0}},
                ramps={"temperature": [{"day": 0, "target": 30.0}, {"day": 5, "target": 24.0}]},
            )
        ]
    }
    assert any("liegt damit über max" in problem for problem in validate(data))


def test_a_ramp_needs_at_least_two_points() -> None:
    data = {"phases": [_phase(ramps={"temperature": [{"day": 0, "target": 22.0}]})]}
    assert any("mindestens zwei Stützstellen" in problem for problem in validate(data))


def test_a_ramp_point_beyond_the_planned_days_is_reported() -> None:
    data = {
        "phases": [
            _phase(
                planned_days=10,
                ramps={"temperature": [{"day": 0, "target": 22.0}, {"day": 40, "target": 20.0}]},
            )
        ]
    }
    assert any("dauert aber nur 10 Tage" in problem for problem in validate(data))


def test_an_unreadable_light_schedule_is_reported_with_its_reason() -> None:
    data = {"phases": [_phase(light_schedule={"on": "06:00", "off": "06:00"})]}
    problems = validate(data)
    assert problems and "Lichtplan" in problems[0]


# ── YAML ────────────────────────────────────────────────────────────────────────

MINIMAL = """
format_version: 1
kind: phase_template
key: test-template
name: Test
phases:
  - key: seedling
    name: Keimling
    ordinal: 0
    light_schedule: {'on': '06:00', 'off': '00:00', ramp_min: 15}
"""


def test_a_profile_file_is_not_accepted_as_a_template() -> None:
    """Beide sind YAML mit Phasen darin.

    Ohne die `kind`-Prüfung landete eine Profil-Datei im Template-Importer, und die
    Hälfte, die dort keine Entsprechung hat (Zonen), ginge still verloren.
    """
    _, _, problems = from_yaml("profile:\n  name: Irgendwas\nphases: []\n")
    assert problems and "'kind' muss 'phase_template' sein" in problems[0]


def test_unquoted_on_and_off_keys_survive_the_import() -> None:
    """YAML 1.1 liest `on:` als `True` und `off:` als `False` — als **Schlüssel**.

    Ungerettet käme der Lichtplan als `{True: "06:00"}` an, würde als JSONB zu
    `{"true": …}` und wäre endgültig kaputt: `LightSchedule` kennt die Boolean-Schlüssel,
    die Zeichenkette `"true"` aber nicht mehr.
    """
    document = MINIMAL.replace(
        "    light_schedule: {'on': '06:00', 'off': '00:00', ramp_min: 15}\n",
        "    light_schedule:\n      on: '06:00'\n      off: '00:00'\n      ramp_min: 15\n",
    )
    _, data, problems = from_yaml(document)
    assert problems == []
    assert data["phases"][0]["light_schedule"] == {"on": "06:00", "off": "00:00", "ramp_min": 15}


def test_the_normalizer_maps_boolean_keys_back() -> None:
    assert normalize_light_schedule({True: "06:00", False: "00:00"}) == {
        "on": "06:00",
        "off": "00:00",
    }


def test_an_unknown_medium_is_reported_but_not_a_showstopper() -> None:
    """Medium und Sortenart beschreiben, sie steuern nichts.

    Eine harte Liste hiesse, für jedes neue Substrat eine Migration zu fahren.
    """
    _, _, problems = from_yaml(MINIMAL + "medium: steinwolle\n")
    assert any("unbekanntes Medium" in problem for problem in problems)


def test_the_export_survives_a_round_trip() -> None:
    """Der Grund für den quotierenden Schreiber: `off: 18:00` wird sonst zu **1080**."""
    template = PhaseTemplate(
        key="round-trip",
        version=2,
        name="Hin und zurück",
        medium="coco",
        cultivar_type="autoflower",
        data={
            "phases": [
                {
                    "key": "flowering",
                    "name": "Blüte",
                    "ordinal": 0,
                    "light_schedule": {"on": "18:00", "off": "06:00", "ramp_min": 15},
                }
            ]
        },
    )
    header, data, problems = from_yaml(to_yaml(template))
    assert problems == []
    assert header["key"] == "round-trip"
    assert header["version"] == 2
    assert header["cultivar_type"] == "autoflower"
    assert data["phases"][0]["light_schedule"]["off"] == "06:00"


# ── Mitgelieferte Templates ─────────────────────────────────────────────────────


def test_the_bundled_templates_are_valid() -> None:
    """Sie sind die Startausstattung. Ist eine kaputt, merkt es niemand, bis jemand einen
    Grow damit anlegt — und dann steht er ohne Zielwerte da."""
    loaded = load_bundled()
    assert len(loaded) == 2
    for header, _, problems in loaded:
        assert problems == [], f"{header.get('key')}: {problems}"


def test_the_bundled_templates_carry_their_source() -> None:
    """Bei Zielwerten, nach denen eine Anlage steuert, ist „woher weiss das jemand" keine
    Formalie."""
    for header, _, _ in load_bundled():
        assert header.get("source"), f"{header.get('key')} nennt keine Herkunft"


def test_the_autoflower_template_never_switches_to_twelve_twelve() -> None:
    """**Der eine Fehler, der dieses Template ruinieren würde.**

    Eine Automatiksorte wechselt nach Alter, nicht nach Lichtlänge. Ein Lichtplan, der in
    der Blüte auf 12/12 geht, kostet Ertrag — und der Fehler fällt erst bei der Ernte
    auf, also viel zu spät.
    """
    by_key = {header["key"]: data for header, data, _ in load_bundled()}
    schedules = [
        phase["light_schedule"]
        for phase in by_key["autoflower-standard"]["phases"]
        if phase.get("light_schedule")
    ]
    assert schedules, "das Template hat gar keinen Lichtplan"
    assert all(
        schedule["on"] == "06:00" and schedule["off"] == "00:00" for schedule in schedules
    ), f"18/6 erwartet, gefunden: {schedules}"


def test_the_photoperiod_template_switches_at_the_stretch() -> None:
    by_key = {header["key"]: data for header, data, _ in load_bundled()}
    phases = {
        phase["key"]: phase.get("light_schedule") or {}
        for phase in by_key["photoperiod-soil-standard"]["phases"]
    }
    assert phases["vegetative_late"]["off"] == "00:00", "Wachstum läuft 18/6"
    assert phases["stretch"] == {"on": "08:00", "off": "20:00", "ramp_min": 15}, "Blüte 12/12"


def test_the_late_flowering_phase_ramps_down() -> None:
    """Die fachliche Erkenntnis, wegen der es Rampen überhaupt gibt."""
    by_key = {header["key"]: data for header, data, _ in load_bundled()}
    late = next(
        phase
        for phase in by_key["photoperiod-soil-standard"]["phases"]
        if phase["key"] == "late_flowering"
    )
    first = interpolate(late["ramps"]["temperature"], 0)
    last = interpolate(late["ramps"]["temperature"], late["planned_days"])
    assert first is not None and last is not None and first > last


# ── Anwenden ────────────────────────────────────────────────────────────────────


async def _grow(session: AsyncSession, **overrides: Any) -> Grow:
    grow = Grow(
        number=1,
        name="Testgrow",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 1, 1),
        **overrides,
    )
    session.add(grow)
    await session.flush()
    return grow


def _template(**overrides: Any) -> PhaseTemplate:
    header, data, _ = from_yaml(MINIMAL)
    return PhaseTemplate(
        key=str(header["key"]), version=1, name=str(header["name"]), data=data, **overrides
    )


async def test_applying_a_template_creates_the_phases(session: AsyncSession) -> None:
    grow = await _grow(session)
    template = _template()
    session.add(template)
    await session.flush()

    report = await apply(session, template, grow)
    assert report.ok
    assert report.phases == ["Keimling"]
    assert len((await session.scalars(select(GrowPhase))).all()) == 1


async def test_the_created_phases_remember_where_they_came_from(session: AsyncSession) -> None:
    """Herkunft, kein Fremdschlüssel: die Phasen sind Kopien, damit ein laufender Grow
    sich nicht ändert, weil jemand das Template bearbeitet."""
    grow = await _grow(session)
    template = _template()
    session.add(template)
    await session.flush()
    await apply(session, template, grow)

    phase = (await session.scalars(select(GrowPhase))).one()
    assert phase.template_key == "seedling"
    assert phase.light_schedule == {"on": "06:00", "off": "00:00", "ramp_min": 15}


async def test_applying_to_a_grow_that_has_phases_is_refused(session: AsyncSession) -> None:
    """Zielbereiche mitten im Betrieb auszutauschen soll jemand ausdrücklich verlangen."""
    grow = await _grow(session)
    session.add(GrowPhase(grow_id=grow.id, name="Vorhanden", ordinal=0))
    template = _template()
    session.add(template)
    await session.flush()

    report = await apply(session, template, grow)
    assert not report.ok
    assert "replace" in report.skipped[0][1]

    replaced = await apply(session, template, grow, replace=True)
    assert replaced.ok


async def test_a_template_that_loosens_a_limit_is_refused_entirely(session: AsyncSession) -> None:
    """**Nicht nur die eine Grenze überspringen.**

    Ein Template, dessen Zielwerte zu Grenzen gehören, die es nicht bekommt, ist als
    Rezept nicht mehr stimmig — und ein halb angewandtes Rezept ist schlechter als ein
    abgelehntes.
    """
    grow = await _grow(session, safety_limits={"max_temperature": 30.0})
    _, data, _ = from_yaml(MINIMAL)
    data["safety"] = {"max_temperature": 45.0}
    template = PhaseTemplate(key="loose", version=1, name="Weit", data=data)
    session.add(template)
    await session.flush()

    report = await apply(session, template, grow)
    assert not report.ok
    assert report.phases == []
    assert grow.safety_limits == {"max_temperature": 30.0}
