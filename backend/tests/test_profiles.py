"""Grow-Profile: erfassen, prüfen, anwenden, lesen und schreiben (Spec §12, §13).

Die Entscheidung, die hier geprüft wird: **ein Profil ist ein Rezept, keine
Anlagenbeschreibung.** Geräte gehen nicht mit, und die gerätebezogenen
Sicherheitsgrenzen auch nicht — sie nennen Installations-IDs.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, GrowPhase, GrowProfile, GrowStatus, ProfileKind, Zone
from grow.profiles import (
    FORMAT_VERSION,
    SHAREABLE_SAFETY_KEYS,
    apply,
    capture,
    from_yaml,
    to_yaml,
    validate,
)


def _grow(**limits: object) -> Grow:
    return Grow(
        number=910,
        name="Profilquelle",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        safety_limits=dict(limits),
    )


def _phases() -> list[GrowPhase]:
    return [
        GrowPhase(
            name="vegetative",
            ordinal=0,
            planned_days=28,
            targets={"temperature": {"min": 22, "target": 25, "max": 28}},
            # **18:00 mit Absicht.** `yaml.safe_dump` schrieb Uhrzeiten unquotiert, und
            # YAML 1.1 liest `18:00` als Sexagesimalzahl 1080. Betroffen ist jede Zeit ab
            # 10:00 — also gerade die Standard-Lichtpläne („18/6"). Mit `06:00` besteht
            # ein Round-Trip-Test aus Glück, weil das Muster eine führende Ziffer 1–9
            # verlangt.
            light_schedule={"on": "18:00", "off": "12:00", "ramp_min": 20},
        ),
        GrowPhase(
            name="flowering",
            ordinal=1,
            planned_days=56,
            targets={"humidity": {"min": 45, "target": 55, "max": 62}},
        ),
    ]


# ── Erfassen ──────────────────────────────────────────────────────────────────


def test_capture_keeps_zones_by_key_not_by_id() -> None:
    """IDs sind je Installation anders — ein Profil mit fremden IDs wäre beim Anwenden
    wirkungslos oder falsch."""
    data = capture(
        _grow(),
        [Zone(id="eine-uuid", key="canopy", name="Canopy")],
        _phases(),
    )
    assert data["zones"] == [{"key": "canopy", "name": "Canopy"}]
    assert "eine-uuid" not in str(data)


def test_capture_keeps_targets_and_light_schedule() -> None:
    """Spec §12: Zielwerte gehören nie in den Code — ein Profil ist ihr Zuhause."""
    data = capture(_grow(), [], _phases())
    assert data["phases"][0]["targets"]["temperature"]["target"] == 25
    assert data["phases"][0]["light_schedule"]["ramp_min"] == 20
    assert data["phases"][0]["light_schedule"]["on"] == "18:00"


def test_capture_sorts_phases_by_ordinal() -> None:
    """Die Reihenfolge ist Teil des Rezepts, und die Datenbank gibt sie nicht sortiert."""
    data = capture(_grow(), [], list(reversed(_phases())))
    assert [phase["name"] for phase in data["phases"]] == ["vegetative", "flowering"]


def test_capture_takes_only_the_device_independent_safety_limits() -> None:
    """**Die zentrale Entscheidung.** `device_ranges` und `emergency.hold_at_least`
    nennen Geräte-IDs. Ein Profil, das sie mitbrächte, würde beim Anwenden Grenzen für
    Geräte setzen, die es dort nicht gibt — oder für gleichnamige, die etwas anderes tun.
    """
    data = capture(
        _grow(
            max_temperature=30.0,
            max_device_output=85.0,
            device_ranges={"exhaust-main": {"maximum": 75}},
            emergency={"hold_at_least": {"exhaust-main": 70}},
        ),
        [],
        _phases(),
    )
    assert data["safety"] == {"max_temperature": 30.0, "max_device_output": 85.0}
    assert "exhaust-main" not in str(data)


def test_capture_omits_limits_that_are_not_set() -> None:
    """Eine nicht gesetzte Grenze gehört nicht als `null` ins Profil — sie würde beim
    Anwenden eine gesetzte überschreiben."""
    data = capture(_grow(max_temperature=30.0), [], _phases())
    assert data["safety"] == {"max_temperature": 30.0}


def test_capture_stamps_the_format_version() -> None:
    """Ohne sie müsste ein späterer Leser raten, ob ein Feld fehlt oder nie existiert
    hat."""
    assert capture(_grow(), [], _phases())["format"] == FORMAT_VERSION


# ── Prüfen ────────────────────────────────────────────────────────────────────


def test_a_good_profile_has_no_problems() -> None:
    assert validate(capture(_grow(max_temperature=30.0), [], _phases())) == []


def test_all_problems_are_reported_at_once() -> None:
    """Wer eine Datei korrigiert, will alle Fehler sehen und nicht fünfmal importieren."""
    problems = validate(
        {
            "zones": [{"name": "ohne Schlüssel"}],
            "phases": [{"ordinal": 0}, {"name": "b", "ordinal": 0}],
            "safety": {"device_ranges": {}},
        }
    )
    assert len(problems) >= 3


def test_device_specific_safety_keys_are_refused_not_ignored() -> None:
    """Still zu ignorieren wäre schlimmer: wer `device_ranges` in ein Profil schreibt,
    glaubt sonst, es würde angewandt."""
    problems = validate({"safety": {"device_ranges": {"exhaust-main": {}}}})
    assert any("device_ranges" in problem for problem in problems)


def test_duplicate_ordinals_are_refused() -> None:
    """Zwei Phasen auf derselben Position ergeben eine Reihenfolge, die niemand
    vorhersagt — und `grow_phase` hat einen Unique-Index darauf."""
    problems = validate({"phases": [{"name": "a", "ordinal": 1}, {"name": "b", "ordinal": 1}]})
    assert any("ordinal" in problem for problem in problems)


def test_a_broken_light_schedule_is_reported_readably() -> None:
    """Ohne Pydantic-Rauschen: „1 validation error for LightSchedule" und ein Link zur
    Doku helfen niemandem, der eine Profildatei korrigiert."""
    problems = validate(
        {"phases": [{"name": "a", "ordinal": 0, "light_schedule": {"on": "6", "off": "6"}}]}
    )
    assert len(problems) == 1
    assert "validation error" not in problems[0]
    assert "errors.pydantic.dev" not in problems[0]


def test_something_that_is_not_an_object_is_refused() -> None:
    assert validate("ein Text") == ["erwartet ein Objekt"]


# ── YAML ──────────────────────────────────────────────────────────────────────


def test_a_profile_survives_the_round_trip() -> None:
    profile = GrowProfile(
        name="Indoor Soil",
        version=3,
        kind=ProfileKind.COMPLETE,
        description="200 W LED",
        data=capture(_grow(max_temperature=30.0), [Zone(key="canopy", name="Canopy")], _phases()),
    )
    header, data, problems = from_yaml(to_yaml(profile))

    assert problems == []
    assert header["name"] == "Indoor Soil"
    assert header["version"] == 3
    assert data["phases"][0]["targets"]["temperature"]["target"] == 25
    assert data["safety"] == {"max_temperature": 30.0}
    # Der eigentliche Punkt dieses Tests: eine Uhrzeit ab 10:00 überlebt den Weg durch
    # eine Datei. Ohne Quotierung käme hier die Zahl 1080 zurück.
    assert data["phases"][0]["light_schedule"]["on"] == "18:00"


def test_yaml_without_a_profile_header_is_refused() -> None:
    _, _, problems = from_yaml("phases: []")
    assert problems == ["'profile' mit 'name' fehlt"]


def test_unreadable_yaml_says_so() -> None:
    _, _, problems = from_yaml("profile: [unbalanced")
    assert problems and "YAML" in problems[0]


def test_an_unknown_kind_is_refused() -> None:
    """`kind` steuert später, welche Teile eines Rezepts gelten (§13) — ein erfundener
    Wert wäre eine stille Fehlkonfiguration."""
    _, _, problems = from_yaml("profile:\n  name: X\n  kind: irgendwas\n")
    assert problems and "irgendwas" in problems[0]


def test_the_export_keeps_the_light_schedule_readable() -> None:
    """YAML und nicht JSON, weil ein Profil von Hand angepasst wird."""
    profile = GrowProfile(
        name="X", version=1, kind=ProfileKind.LIGHTING, data=capture(_grow(), [], _phases())
    )
    document = to_yaml(profile)
    assert "ramp_min: 20" in document
    # `safe_dump` setzt `on` in Anführungszeichen, weil YAML 1.1 es sonst als Boolean
    # liest. Genau deshalb überlebt der Plan den Weg durch eine Datei — der
    # Round-Trip-Test oben prüft das.
    assert "'on': '18:00'" in document


# ── Anwenden ──────────────────────────────────────────────────────────────────


@pytest.fixture
async def target(session: AsyncSession) -> Grow:
    """Ein Grow mit einer Zone, in **derselben** Session wie der Test.

    Nicht `committed_session`: `apply()` bekommt die Session mit, und ein Objekt aus
    einer anderen Session ist dort nicht angehängt — SQLAlchemy meldet das erst beim
    Zugriff, mitten im Test. `session` rollt am Ende zurück und lässt nichts liegen.
    """
    grow = Grow(
        number=911,
        name="Ziel",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
    )
    session.add(grow)
    await session.flush()
    session.add(Zone(grow_id=grow.id, key="canopy", name="Canopy"))
    await session.flush()
    return grow


def _profile() -> GrowProfile:
    return GrowProfile(
        name="Rezept",
        version=1,
        kind=ProfileKind.COMPLETE,
        data=capture(
            _grow(max_temperature=30.0, device_ranges={"x": {}}),
            [Zone(key="canopy", name="Canopy"), Zone(key="room", name="Room")],
            _phases(),
        ),
    )


async def test_applying_creates_phases_and_missing_zones(
    session: AsyncSession, target: Grow
) -> None:
    report = await apply(session, _profile(), target)

    assert report.ok
    assert report.phases == ["vegetative", "flowering"]
    assert report.zones == ["room"], "canopy war schon da"


async def test_an_existing_zone_is_not_replaced(session: AsyncSession, target: Grow) -> None:
    """Sensoren und Geräte hängen an der Zonen-ID — sie zu ersetzen würde sie
    abhängen."""
    from sqlalchemy import select

    before = await session.scalar(
        select(Zone.id).where(Zone.grow_id == target.id, Zone.key == "canopy")
    )
    await apply(session, _profile(), target)
    after = await session.scalar(
        select(Zone.id).where(Zone.grow_id == target.id, Zone.key == "canopy")
    )
    assert before == after


async def test_the_safety_limits_are_merged_not_replaced(
    session: AsyncSession, target: Grow
) -> None:
    """Ein Profil kennt die gerätebezogenen Grenzen dieser Anlage nicht und darf sie
    nicht wegnehmen."""
    target.safety_limits = {"device_ranges": {"exhaust-main": {"maximum": 75}}}
    await apply(session, _profile(), target)

    assert target.safety_limits["max_temperature"] == 30.0
    assert target.safety_limits["device_ranges"] == {"exhaust-main": {"maximum": 75}}


async def test_applying_to_a_grow_with_phases_is_refused(
    session: AsyncSession, target: Grow
) -> None:
    """Ein Profil auf einen laufenden Grow zu legen würde Zielbereiche im Betrieb
    austauschen. Wer das will, soll es sagen."""
    await apply(session, _profile(), target)
    await session.flush()

    report = await apply(session, _profile(), target)
    assert not report.ok
    assert report.skipped[0][0] == "Phasen"
    assert "replace" in report.skipped[0][1]


async def test_replace_exchanges_the_phases(session: AsyncSession, target: Grow) -> None:
    from sqlalchemy import func, select

    await apply(session, _profile(), target)
    await session.flush()
    report = await apply(session, _profile(), target, replace=True)

    assert report.ok
    count = await session.scalar(
        select(func.count()).select_from(GrowPhase).where(GrowPhase.grow_id == target.id)
    )
    assert count == 2, "ersetzt, nicht verdoppelt"


async def test_a_broken_profile_changes_nothing(session: AsyncSession, target: Grow) -> None:
    """Ein Profil, das zur Hälfte greift, ist schwerer zu reparieren als eines, das gar
    nicht greift."""
    from sqlalchemy import func, select

    broken = GrowProfile(
        name="Kaputt",
        version=1,
        kind=ProfileKind.COMPLETE,
        data={"phases": [{"name": "a", "ordinal": 0}, {"name": "b", "ordinal": 0}]},
    )
    report = await apply(session, broken, target)

    assert not report.ok
    count = await session.scalar(
        select(func.count()).select_from(GrowPhase).where(GrowPhase.grow_id == target.id)
    )
    assert count == 0


def test_every_shareable_key_is_actually_a_safety_limit() -> None:
    """Regression: ein Tippfehler in `SHAREABLE_SAFETY_KEYS` würde eine Grenze still
    nicht mitnehmen — und niemandem auffallen."""
    from automation.safety import SafetyLimits

    known = set(SafetyLimits.model_fields)
    assert set(SHAREABLE_SAFETY_KEYS) <= known


def test_no_shareable_key_names_a_device() -> None:
    """Die Umkehrung der zentralen Entscheidung, als Test."""
    assert "device_ranges" not in SHAREABLE_SAFETY_KEYS
    assert "emergency" not in SHAREABLE_SAFETY_KEYS


def test_the_captured_time_is_not_part_of_the_recipe() -> None:
    """Ein Rezept hat kein Datum — sonst unterscheiden sich zwei Exporte desselben
    Grows, und ein Vergleich sagt nichts."""
    first = capture(_grow(), [], _phases())
    second = capture(_grow(), [], _phases())
    assert first == second
    assert str(datetime.now(UTC).year) not in str(first)


# ── YAML 1.1 und Uhrzeiten (der gefährlichste Fund dieses Pakets) ──────────────


@pytest.mark.parametrize("value", ["18:00", "12:00", "23:30", "10:15", "06:00", "00:00"])
def test_every_time_survives_a_round_trip(value: str) -> None:
    """`yaml.safe_dump` schrieb Uhrzeiten unquotiert, und YAML 1.1 liest `18:00` als
    Sexagesimalzahl **1080**.

    Betroffen war jede Zeit ab 10:00 — also gerade die üblichen Lichtpläne. `06:00` und
    `00:00` gingen durch, weil das Muster eine führende Ziffer 1–9 verlangt; ein Test mit
    nur diesen beiden bestand aus Glück.

    Dieselbe Falle hat das Projekt schon zweimal getroffen, dort bei den **Schlüsseln**
    `on:`/`off:`. Hier ging es um die **Werte**.
    """
    profile = GrowProfile(
        name="Zeit",
        version=1,
        kind=ProfileKind.LIGHTING,
        data={
            "phases": [{"name": "a", "ordinal": 0, "light_schedule": {"on": value, "off": "01:00"}}]
        },
    )
    _, data, problems = from_yaml(to_yaml(profile))
    assert problems == []
    assert data["phases"][0]["light_schedule"]["on"] == value


@pytest.mark.parametrize("value", ["yes", "no", "on", "off", "true", "null", "1.5", "007"])
def test_strings_that_yaml_would_misread_are_quoted(value: str) -> None:
    """Die Prüfung im Dumper ist die Frage selbst — „lädt sich dieser Text unquotiert
    wieder als derselbe Text?". Eine Liste gefährlicher Muster wäre immer unvollständig;
    diese Prüfung ist es nicht."""
    profile = GrowProfile(
        name="Grenzfall", version=1, kind=ProfileKind.COMPLETE, data={"zones": [{"key": value}]}
    )
    _, data, _ = from_yaml(to_yaml(profile))
    assert data["zones"][0]["key"] == value
