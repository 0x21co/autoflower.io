"""Der AI-Modus als Betriebsart (WP-085, Spec §3, §12, §16, §49).

Hier greift zusammen, was WP-082 bis WP-084 gebaut haben. Der Schwerpunkt liegt auf den
Stellen, an denen ein Fehler etwas kostet:

* **Der Start verweigert vollständig**, statt loszulaufen und später festzustellen, dass
  es nichts zu regeln gab.
* **Von Hand angelegte Regeln überleben** das Ein-, Aus- und Neubauen.
* **Der Trockenlauf schaltet wirklich nichts.**
* **Der Phasenwechsel baut neu** und wirft den Reglerzustand weg.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from automation import ai_mode
from automation.models import Automation
from automation.models import Priority as RowPriority
from automation.rules import Action, Priority, Rule, Trigger, rule_to_columns
from devices.models import ControlMode, Device, DeviceRole, DeviceState
from grow.models import Grow, GrowEvent, GrowPhase, GrowStatus
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)

FLOWER_TARGETS: dict[str, Any] = {
    "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
    "temperature_night": {"min": 19.0, "target": 21.0, "max": 23.0},
    "humidity": {"min": 45.0, "target": 52.0, "max": 60.0},
    "vpd": {"min": 1.2, "target": 1.3, "max": 1.4},
}
SAFETY = {"max_temperature": 32.0, "min_temperature": 12.0, "max_humidity": 75.0}


# ── Aufbau ──────────────────────────────────────────────────────────────────────


async def _tent(
    session: AsyncSession,
    *,
    autonomy_level: int = 4,
    with_sensors: bool = True,
    with_phase: bool = True,
    roles: tuple[DeviceRole, ...] = (
        DeviceRole.EXHAUST,
        DeviceRole.CIRCULATION,
        DeviceRole.LIGHT,
    ),
    safety: dict[str, Any] | None = None,
) -> Grow:
    """Ein vollständiges Zelt — alles daran ist einzeln abschaltbar.

    Die Tests unterscheiden sich genau in dem, was fehlt; deshalb ist der Aufbau **eine**
    Funktion mit Schaltern und nicht fünf ähnliche Fixtures, die auseinanderlaufen.
    """
    await ensure_sensor_types(session)
    # Die laufende Nummer wird abgefragt statt gesetzt: `uq_grow_number` ist eindeutig,
    # und ein Rest aus einem abgebrochenen Lauf würde den Aufbau sonst umbringen — an
    # einer Stelle, die mit dem geprüften Verhalten nichts zu tun hat.
    highest = await session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1,
        name="Testgrow",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 6, 1),
        autonomy_level=autonomy_level,
        safety_limits=SAFETY if safety is None else safety,
    )
    session.add(grow)
    await session.flush()

    if with_phase:
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name="Blüte",
                ordinal=0,
                planned_days=21,
                started_at=NOW - timedelta(days=3),
                targets=FLOWER_TARGETS,
                light_schedule={"on": "08:00", "off": "20:00", "ramp_min": 15},
                template_key="flowering",
            )
        )

    for role in roles:
        device = Device(
            id=role.value,
            grow_id=grow.id,
            name=role.value,
            type=role.value,
            role=role,
            driver_type="simulation",
            control_mode=ControlMode.PERCENT,
        )
        session.add(device)
        await session.flush()
        session.add(DeviceState(device_id=device.id))

    if with_sensors:
        for sensor_type in ("temperature", "humidity"):
            session.add(
                Sensor(
                    id=f"sensor-{sensor_type}",
                    grow_id=grow.id,
                    sensor_type_id=sensor_type,
                    name=sensor_type,
                    last_seen_at=NOW,
                    last_value=24.0,
                )
            )
    await session.flush()
    return grow


async def _rules(session: AsyncSession, grow_id: str) -> list[Automation]:
    return list(
        (await session.scalars(select(Automation).where(Automation.grow_id == grow_id))).all()
    )


# ── Prüfung vor dem Start ───────────────────────────────────────────────────────


async def test_a_ready_tent_passes_the_preflight(session: AsyncSession) -> None:
    grow = await _tent(session)
    check = await ai_mode.preflight(session, grow)
    assert check.ok, check.problems


async def test_every_problem_is_reported_at_once(session: AsyncSession) -> None:
    """Wer eine Anlage einrichtet, will alle offenen Punkte auf einmal sehen und nicht
    fünfmal auf „Einschalten" drücken."""
    grow = await _tent(session, with_phase=False, with_sensors=False, roles=(), safety={})
    check = await ai_mode.preflight(session, grow)
    assert not check.ok
    assert len(check.problems) >= 5
    # **Auf Klartext geprueft, nicht auf Code-Bezeichner** (WP-110): die Meldungen gehen
    # an jemanden, der die Anlage benutzt, nicht an einen Entwickler — kein "exhaust",
    # kein Paragraf, kein API-Pfad.
    assert any("Wachstumsstadium" in problem for problem in check.problems)
    assert any("Abluft" in problem for problem in check.problems)
    assert any("temperature" in problem for problem in check.problems)
    assert any("Sicherheitsgrenzen" in problem for problem in check.problems)


async def test_a_sensor_that_never_delivered_does_not_count(session: AsyncSession) -> None:
    """**Der Fall, den man sonst erst bemerkt, wenn nichts geregelt wird.**

    Ein eingetragener, nie verbundener Sensor sieht in jeder Liste richtig aus.
    """
    grow = await _tent(session, with_sensors=False)
    await ensure_sensor_types(session)
    for sensor_type in ("temperature", "humidity"):
        session.add(
            Sensor(
                id=f"tot-{sensor_type}",
                grow_id=grow.id,
                sensor_type_id=sensor_type,
                name=sensor_type,
            )
        )
    await session.flush()

    check = await ai_mode.preflight(session, grow)
    assert not check.ok
    assert any("temperature" in problem for problem in check.problems)


async def test_a_missing_heater_is_a_warning_not_a_problem(session: AsyncSession) -> None:
    """Viele Zelte haben keine. Ohne sie regelt der Modus nur in eine Richtung — eine
    Einbusse, kein Fehler."""
    grow = await _tent(session)
    check = await ai_mode.preflight(session, grow)
    assert check.ok
    assert any("nur in eine Richtung" in warning for warning in check.warnings)


async def test_the_manual_irrigation_is_stated_not_hidden(session: AsyncSession) -> None:
    """Der Modus fasst die Pumpe nicht an, und er sagt es beim Einschalten."""
    grow = await _tent(session)
    check = await ai_mode.preflight(session, grow)
    assert any("Bewässerung bleibt in Ihrer Hand" in warning for warning in check.warnings)


# ── Einschalten ─────────────────────────────────────────────────────────────────


async def test_enabling_creates_the_rule_set(session: AsyncSession) -> None:
    grow = await _tent(session)
    report = await ai_mode.enable(session, grow, NOW)
    assert report.ok, report.problems
    assert grow.ai_mode_enabled

    names = sorted(rule.name for rule in await _rules(session, grow.id))
    assert names == [
        "ai:circulation:grundlast",
        "ai:exhaust:feuchte",
        "ai:exhaust:temperatur",
        "ai:exhaust:temperatur-nacht",
        "ai:light:plan",
    ]


async def test_enabling_is_refused_with_a_report_not_a_half_start(
    session: AsyncSession,
) -> None:
    """**Ein Modus, der startet und erst hinterher merkt, dass es nichts zu regeln gab,
    ist schlimmer als einer, der nicht startet — er sieht aus, als täte er etwas.**"""
    grow = await _tent(session, roles=())
    report = await ai_mode.enable(session, grow, NOW)
    assert not report.ok
    assert not grow.ai_mode_enabled
    assert await _rules(session, grow.id) == []


async def test_enabling_writes_the_whole_rule_set_into_the_timeline(
    session: AsyncSession,
) -> None:
    """„Was hat die Anlage am 14. Juli getan" lässt sich sonst nicht mehr beantworten,
    wenn die Regeln inzwischen dreimal neu gebaut wurden (§16, §56)."""
    grow = await _tent(session)
    await ai_mode.enable(session, grow, NOW)

    event = (
        await session.scalars(select(GrowEvent).where(GrowEvent.type == "ai_mode_enabled"))
    ).one()
    assert event.payload["phase"] == "Blüte"
    assert len(event.payload["rules"]) == 5
    assert event.payload["autonomy_level"] == 4


# ── Trockenlauf ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("level", [0, 1, 2])
async def test_below_level_three_the_rules_are_stored_disabled(
    session: AsyncSession, level: int
) -> None:
    """**Der vorgesehene Weg hinein** (§3, Progressive Autonomy).

    Man will sehen, was die Anlage täte, bevor man ihr die Geräte gibt. Die Regeln sind
    deshalb vollständig da und ändern nichts.
    """
    grow = await _tent(session, autonomy_level=level)
    report = await ai_mode.enable(session, grow, NOW)
    assert report.ok and report.dry_run

    rules = await _rules(session, grow.id)
    assert rules, "im Trockenlauf entsteht trotzdem ein vollständiger Regelsatz"
    assert all(not rule.enabled for rule in rules)
    assert all(dict(rule.extra)["dry_run"] for rule in rules)


@pytest.mark.parametrize("level", [3, 4, 5])
async def test_from_level_three_the_rules_are_active(session: AsyncSession, level: int) -> None:
    grow = await _tent(session, autonomy_level=level)
    report = await ai_mode.enable(session, grow, NOW)
    assert report.ok and not report.dry_run
    assert all(rule.enabled for rule in await _rules(session, grow.id))


# ── Fremde Regeln ───────────────────────────────────────────────────────────────


async def test_hand_written_rules_survive_everything(session: AsyncSession) -> None:
    """**Wer sich die Mühe gemacht hat, eine Regel zu schreiben, soll sie nicht dadurch
    verlieren, dass jemand einen Modus einschaltet.**"""
    grow = await _tent(session)
    session.add(
        Automation(
            grow_id=grow.id,
            name="meine-eigene-regel",
            trigger={"key": "humidity", "threshold": {"above": 70.0}},
            action={"device": "exhaust", "output": 100.0},
            priority=RowPriority.NORMAL,
        )
    )
    await session.flush()

    await ai_mode.enable(session, grow, NOW)
    await ai_mode.rebuild(session, grow, NOW)
    await ai_mode.disable(session, grow, NOW)

    remaining = [rule.name for rule in await _rules(session, grow.id)]
    assert remaining == ["meine-eigene-regel"]


async def test_rebuilding_replaces_only_its_own_rules(session: AsyncSession) -> None:
    grow = await _tent(session)
    await ai_mode.enable(session, grow, NOW)
    first = {rule.id for rule in await _rules(session, grow.id)}

    report = await ai_mode.rebuild(session, grow, NOW)
    assert report.removed == len(first)
    second = {rule.id for rule in await _rules(session, grow.id)}
    assert first.isdisjoint(second), "neu angelegt, nicht aktualisiert"


async def test_the_controller_state_is_dropped_on_rebuild(session: AsyncSession) -> None:
    """**Ein Integralanteil, der noch den Sollwert der alten Phase trägt, schiebt den
    neuen minutenlang daneben.**"""
    grow = await _tent(session)
    await ai_mode.enable(session, grow, NOW)

    pid = next(
        rule for rule in await _rules(session, grow.id) if rule.name == "ai:exhaust:temperatur"
    )
    pid.controller_state = {"integral": 42.0}
    await session.flush()

    await ai_mode.rebuild(session, grow, NOW)
    fresh = next(
        rule for rule in await _rules(session, grow.id) if rule.name == "ai:exhaust:temperatur"
    )
    assert fresh.controller_state == {}


async def test_a_leftover_manual_rule_on_the_same_device_is_a_warning_not_a_deletion(
    session: AsyncSession,
) -> None:
    """WP-391, live auf `site-001` gefunden: eine `vorschlag:`-Regel aus dem
    Automatisierungs-Assistenten blieb unbemerkt neben der frisch gebauten
    `ai:`-Regel für dasselbe Gerät liegen (`ai:ventidimmer:grundlast` +
    `vorschlag:ventidimmer:grundlast`, identischer Ausgang). `_drop_synthesized`
    löscht bewusst nur die eigenen Regeln — das bleibt richtig so —, aber der
    Rebuild soll das jetzt wenigstens melden, statt es unbemerkt zu lassen."""
    grow = await _tent(session)
    manuell = Rule(
        name="vorschlag:circulation:grundlast",
        trigger=Trigger(key="temperature", continuous=True),
        action=Action(device="circulation", output=50.0),
        priority=Priority.LOW,
        cooldown_s=0,
    )
    session.add(Automation(grow_id=grow.id, priority=RowPriority.LOW, **rule_to_columns(manuell)))
    await session.flush()

    report = await ai_mode.enable(session, grow, NOW)

    assert report.ok
    assert any(
        "circulation" in warnung and "vorschlag:circulation:grundlast" in warnung
        for warnung in report.warnings
    )
    # **Nicht gelöscht.** Von Hand angelegte Regeln bleiben unangetastet — auch wenn
    # sie ein Gerät mit einer frischen `ai:`-Regel teilen.
    names = {rule.name for rule in await _rules(session, grow.id)}
    assert "vorschlag:circulation:grundlast" in names
    assert "ai:circulation:grundlast" in names


# ── Ausschalten ─────────────────────────────────────────────────────────────────


async def test_disabling_removes_the_rules_but_not_the_device_state(
    session: AsyncSession,
) -> None:
    """**Die Geräte bleiben, wie sie sind.**

    Sie beim Ausschalten auf einen Ruhewert zu fahren wäre ein Schaltvorgang, den
    niemand angeordnet hat — ausgerechnet in dem Moment, in dem der Benutzer die
    Kontrolle zurücknimmt.
    """
    grow = await _tent(session)
    await ai_mode.enable(session, grow, NOW)
    report = await ai_mode.disable(session, grow, NOW)

    assert report.ok and not grow.ai_mode_enabled
    assert report.removed == 5
    assert await _rules(session, grow.id) == []
    assert any("letzten Stand" in note for note in report.notes)


async def test_rebuilding_a_disabled_mode_does_nothing(session: AsyncSession) -> None:
    """Ein Phasenwechsel soll den Modus nicht einschalten."""
    grow = await _tent(session)
    report = await ai_mode.rebuild(session, grow, NOW)
    assert report.ok and not report.enabled
    assert await _rules(session, grow.id) == []


# ── Zustand und Phasenfortschritt ───────────────────────────────────────────────


async def test_the_state_shows_the_interpolated_targets(session: AsyncSession) -> None:
    """Nicht die rohen aus der Phase — geregelt wird nach den interpolierten."""
    grow = await _tent(session)
    phase = (await session.scalars(select(GrowPhase))).one()
    phase.ramps = {"temperature": [{"day": 0, "target": 26.0}, {"day": 21, "target": 23.0}]}
    await session.flush()

    state = await ai_mode.state(session, grow, NOW)
    assert state.phase_day == 4, "Tag 4 in der Anzeige, Tag 3 in der Rampe"
    assert state.targets["temperature"]["target"] == pytest.approx(26.0 - 3.0 * 3.0 / 21.0)


async def test_the_phase_advance_is_a_suggestion_not_a_fact(session: AsyncSession) -> None:
    """**Eine Pflanze ist kein Kalender.**

    Der Wechsel in die Blüte hängt an ihrer Grösse, das Ende an den Trichomen.
    """
    grow = await _tent(session)
    phase = (await session.scalars(select(GrowPhase))).one()
    phase.started_at = NOW - timedelta(days=21)
    await session.flush()

    state = await ai_mode.state(session, grow, NOW)
    assert state.advance_due
    assert state.advance_hint is not None
    assert "sagt die Pflanze, nicht der Kalender" in state.advance_hint


async def test_before_the_planned_day_no_advance_is_suggested(session: AsyncSession) -> None:
    grow = await _tent(session)
    state = await ai_mode.state(session, grow, NOW)
    assert not state.advance_due


async def test_an_unknown_config_key_does_not_block_the_mode(session: AsyncSession) -> None:
    """Eine Konfiguration aus einer älteren Fassung ist eine Einstellung, keine
    Sicherheitsangabe."""
    grow = await _tent(session)
    grow.ai_mode_config = {"leading_metric": "vpd", "gibt_es_nicht_mehr": 7}
    await session.flush()
    report = await ai_mode.enable(session, grow, NOW)
    assert report.ok


# ── Rückweg durch die Datenbank ─────────────────────────────────────────────────


async def test_every_stored_rule_can_be_read_back_by_the_engine(
    session: AsyncSession,
) -> None:
    """**Die Lücke, die sonst still bliebe.**

    `RuleEngine.load_rules` fängt eine unlesbare Regel ab, meldet sie im Log und
    überspringt sie. Das ist dort richtig — aber es heisst, dass ein Regelsatz, der den
    Weg durch die Spalten nicht übersteht, im Betrieb einfach fehlt. Der Modus meldet
    Erfolg, die Regeln stehen in der Liste, und geregelt wird nichts.

    Deshalb wird hier jede abgelegte Zeile durch `rule_from_row` zurückgelesen und mit
    dem verglichen, was die Synthese erzeugt hat.
    """
    from automation.rules import rule_from_row

    grow = await _tent(session)
    result = await ai_mode.build(session, grow, NOW)
    await ai_mode.enable(session, grow, NOW)

    erzeugt = {rule.name: rule.describe() for rule in result.rules}
    assert erzeugt

    for row in await _rules(session, grow.id):
        wieder = rule_from_row(row)
        assert wieder.describe() == erzeugt[row.name], f"{row.name} kommt anders zurück"
        assert wieder.priority.value == row.priority.value


async def test_the_pid_rules_keep_their_zero_cooldown_through_the_database(
    session: AsyncSession,
) -> None:
    """Ein PID mit Cooldown wird von `Rule` abgelehnt (§20) — die Zeile fiele beim
    Zurücklesen aus dem Regelsatz, ohne dass es jemand merkt.

    Die Spalte hat den Vorgabewert 300; ohne ausdrückliches Setzen wäre genau das
    passiert.
    """
    grow = await _tent(session)
    await ai_mode.enable(session, grow, NOW)
    pid = next(row for row in await _rules(session, grow.id) if row.name == "ai:exhaust:temperatur")
    assert pid.cooldown_s == 0


async def test_the_engine_reads_the_ramped_target_not_the_raw_one(
    session: AsyncSession,
) -> None:
    """**Der Fund beim Nachlesen des fertigen Pakets.**

    Die Regelsynthese rechnet die Rampe selbst aus und setzt die Hysterese-Schwellen
    danach. Der Sollwert eines PID-Reglers kommt aber **nicht** aus der Regel, sondern
    aus dem Zielbereich der laufenden Phase, den die Engine liest (§12) — und sie las
    ihn roh.

    Damit liefen beide Hälften auseinander: in der späten Blüte hätten die Schaltgeräte
    25 °C gehalten, während der Regler auf 22 °C zog. Kein Fehler, den ein Test der
    Synthese finden kann, und keiner, der eine Fehlermeldung erzeugt — die Anlage hätte
    einfach dauernd gegen sich selbst gearbeitet.
    """
    from automation.engine import RuleEngine
    from core.clock import FrozenClock
    from sensors.metrics import DerivedMetricsEngine

    class _KeineGeraete:
        """Nur so viel Gerätecache, wie `collect_state` anfasst.

        Ein echter `DeviceManager` bräuchte Treiber-Registry und Session-Factory — für
        eine Frage, die mit Geräten nichts zu tun hat.
        """

        async def ensure_loaded(self) -> None:
            return None

        def snapshots(self) -> list[object]:
            return []

    grow = await _tent(session)
    phase = (await session.scalars(select(GrowPhase))).one()
    phase.started_at = NOW - timedelta(days=10)
    phase.planned_days = 20
    phase.ramps = {"temperature": [{"day": 0, "target": 26.0}, {"day": 20, "target": 22.0}]}
    # NOW ist 12:00 und der Lichtplan der Phase läuft 08:00–20:00 — es gilt der Tagbereich.
    # Ohne Lichtgerät fragt die Engine den Lichtplan (WP-088); stünde hier nichts, gälten
    # rund um die Uhr die Nachtwerte, und der Test prüfte die falsche Rampe.
    await session.flush()

    clock = FrozenClock(NOW)
    engine = RuleEngine(
        session,
        clock,
        _KeineGeraete(),  # type: ignore[arg-type]
        DerivedMetricsEngine(session, clock),
    )
    state = await engine.collect_state(grow.id)
    assert state.targets["temperature"].target == pytest.approx(
        24.0
    ), "Tag 10 von 20: genau in der Mitte zwischen 26 und 22"
    assert state.targets["temperature"].minimum == 22.0, "min/max wandern nicht mit"


# ── Stufenwechsel gleicht die Regeln an (WP-374b) ───────────────────────────────


async def test_lowering_the_level_below_three_disables_the_stored_rules(
    session: AsyncSession,
) -> None:
    grow = await _tent(session, autonomy_level=4)
    assert (await ai_mode.enable(session, grow, NOW)).ok
    assert all(rule.enabled for rule in await _rules(session, grow.id))

    previous, grow.autonomy_level = grow.autonomy_level, 2
    assert ai_mode.crosses_dry_run_boundary(previous, 2)
    await session.flush()
    await ai_mode.sync_level(session, grow, NOW)

    rules = await _rules(session, grow.id)
    assert rules and all(not rule.enabled for rule in rules)
    assert all(dict(rule.extra)["dry_run"] for rule in rules)
    assert (await ai_mode.state(session, grow, NOW)).dry_run is True


async def test_raising_the_level_to_three_enables_the_stored_rules(session: AsyncSession) -> None:
    grow = await _tent(session, autonomy_level=2)
    assert (await ai_mode.enable(session, grow, NOW)).ok
    assert all(not rule.enabled for rule in await _rules(session, grow.id))

    grow.autonomy_level = 4
    await session.flush()
    await ai_mode.sync_level(session, grow, NOW)

    assert all(rule.enabled for rule in await _rules(session, grow.id))


async def test_a_level_change_that_stays_on_one_side_needs_no_sync() -> None:
    assert not ai_mode.crosses_dry_run_boundary(1, 2)
    assert not ai_mode.crosses_dry_run_boundary(3, 5)
    assert ai_mode.crosses_dry_run_boundary(2, 3)


async def test_sync_does_nothing_while_the_mode_is_off(session: AsyncSession) -> None:
    grow = await _tent(session, autonomy_level=4)
    grow.autonomy_level = 1
    await ai_mode.sync_level(session, grow, NOW)
    assert await _rules(session, grow.id) == []
