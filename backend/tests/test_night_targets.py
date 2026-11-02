"""Tag- und Nacht-Zielbereiche in der ganzen Auswertung (WP-088, Spec §12, §21, §38).

**Der Fehler, um den es hier geht, war in beide Richtungen falsch.** Die Alarmprüfung
vergleicht einen Messwert mit dem Zielbereich seiner Messgrösse — und die Messgrösse
heisst `temperature`. Ein Eintrag `temperature_night` fand nie einen Messwert und wurde
stillschweigend übersprungen, während der **Tagbereich rund um die Uhr** galt.

In der Blüte (Tag 22–27 °C, Nacht 19–23 °C) hiess das nachts:

| gemessen | richtig | vorher |
|---|---|---|
| 20 °C | in Ordnung | Alarm „zu kalt" |
| 21 °C — der Nacht-**Zielwert** | in Ordnung | Alarm |
| 26 °C | Alarm, zu warm | kein Alarm |

Der angestrebte Wert löste einen Alarm aus, und echte nächtliche Wärme blieb unbemerkt.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, GrowPhase, GrowStatus
from grow.phase_templates import merge_night_targets
from grow.queries import active_targets, light_state
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types

# 12:00 UTC — mitten im Lichtfenster 08:00–20:00.
TAG = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
NACHT = datetime(2026, 7, 1, 23, 0, tzinfo=UTC)

BLUETE: dict[str, Any] = {
    "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
    "temperature_night": {"min": 19.0, "target": 21.0, "max": 23.0},
    "humidity": {"min": 45.0, "target": 52.0, "max": 60.0},
}
LICHT_12_12 = {"on": "08:00", "off": "20:00", "ramp_min": 15}


# ── Die reine Regel ─────────────────────────────────────────────────────────────


def test_by_day_the_night_entry_disappears() -> None:
    """Er ist eine Schreibweise im Template, keine Messgrösse.

    Bliebe er stehen, gäbe es wieder einen Eintrag, zu dem es nie einen Messwert gibt —
    genau die stille Lücke, die den Fehler ausgemacht hat.
    """
    result = merge_night_targets(BLUETE, lights_on=True)
    assert set(result) == {"temperature", "humidity"}
    assert result["temperature"]["min"] == 22.0


def test_by_night_the_night_entry_replaces_the_day_one() -> None:
    result = merge_night_targets(BLUETE, lights_on=False)
    assert set(result) == {"temperature", "humidity"}
    assert result["temperature"] == {"min": 19.0, "target": 21.0, "max": 23.0}
    assert result["humidity"]["min"] == 45.0, "ohne eigenen Nachtwert gilt der Tagwert"


def test_a_quantity_with_only_a_night_range_is_taken_seriously() -> None:
    """Ein Template, das nur einen Nachtbereich nennt, meint ihn."""
    result = merge_night_targets({"humidity_night": {"min": 40.0, "max": 55.0}}, lights_on=False)
    assert result == {"humidity": {"min": 40.0, "max": 55.0}}
    assert merge_night_targets({"humidity_night": {"min": 40.0}}, lights_on=True) == {}


@pytest.mark.parametrize(
    ("wert", "nachts_in_ordnung", "tags_in_ordnung"),
    [
        (20.0, True, False),
        (21.0, True, False),
        (26.0, False, True),
        (24.0, False, True),  # der Tag-Zielwert ist nachts schon zu warm
        (22.5, True, True),  # der einzige Wert, der in beiden Bereichen liegt
    ],
)
def test_the_three_cases_from_the_bug_report(
    wert: float, nachts_in_ordnung: bool, tags_in_ordnung: bool
) -> None:
    """Die Tabelle aus dem Modul-Docstring, als Test."""
    from sensors.metrics import parse_targets

    nacht = parse_targets(merge_night_targets(BLUETE, lights_on=False))["temperature"]
    tag = parse_targets(merge_night_targets(BLUETE, lights_on=True))["temperature"]
    assert nacht.contains(wert) is nachts_in_ordnung
    assert tag.contains(wert) is tags_in_ordnung


# ── Woher „hell" kommt ──────────────────────────────────────────────────────────


async def _grow(session: AsyncSession, **over: Any) -> Grow:
    await ensure_sensor_types(session)
    highest = await session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1,
        name="Testgrow",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 6, 1),
        **over,
    )
    session.add(grow)
    await session.flush()
    return grow


async def _phase(session: AsyncSession, grow: Grow, **over: Any) -> GrowPhase:
    phase = GrowPhase(
        grow_id=grow.id,
        name="Blüte",
        ordinal=0,
        planned_days=21,
        started_at=TAG - timedelta(days=3),
        targets=BLUETE,
        light_schedule=over.pop("light_schedule", LICHT_12_12),
        **over,
    )
    session.add(phase)
    await session.flush()
    return phase


async def test_the_schedule_decides_when_no_light_sensor_exists(
    session: AsyncSession,
) -> None:
    """**Der Normalfall in einer Anlage, die das Licht nicht selbst schaltet.**

    Die Zeitschaltuhr gehört dem Benutzer; der Lichtplan der Phase sagt, wie sie
    gestellt sein soll.
    """
    grow = await _grow(session)
    phase = await _phase(session, grow)

    assert (await light_state(session, grow.id, phase, TAG)).lights_on
    assert not (await light_state(session, grow.id, phase, NACHT)).lights_on


async def test_the_schedule_is_read_in_local_time_not_utc(session: AsyncSession) -> None:
    """**Der Fund, der WP-310 ausgelöst hat.** Ein Lichtplan „08:00–20:00" ist Ortszeit
    gemeint (Spec-Begründung in `Settings.timezone`), nicht UTC — sonst läuft er in
    Mitteleuropa im Sommer zwei Stunden falsch, wie auf `site-001` am 2026-09-13
    tatsächlich geschehen: die Anlage hielt das Licht für aus, obwohl vor Ort schon
    18:00 war.

    19:30 UTC liegt **innerhalb** des UTC-gelesenen Fensters 08:00–20:00 (also fälschlich
    „an"), aber in Mitteleuropa ist es zu dem Zeitpunkt bereits 21:30 Uhr Ortszeit (Sommer,
    UTC+2) — **ausserhalb** des Fensters, also zu Recht „aus". Ohne `zone` (Vorgabe UTC)
    bleibt das unbemerkt; erst mit der Ortszeit der Anlage kommt die richtige Antwort.
    """
    from zoneinfo import ZoneInfo

    grow = await _grow(session)
    phase = await _phase(session, grow)
    moment = datetime(2026, 7, 1, 19, 30, tzinfo=UTC)

    assert (await light_state(session, grow.id, phase, moment)).lights_on
    berlin = ZoneInfo("Europe/Berlin")
    assert not (await light_state(session, grow.id, phase, moment, berlin)).lights_on


async def test_a_measured_value_beats_the_schedule(session: AsyncSession) -> None:
    """Wer eine Zeitschaltuhr anders stellt, als im Plan steht, soll trotzdem richtig
    bewertet werden."""
    grow = await _grow(session)
    phase = await _phase(session, grow)
    session.add(
        Sensor(
            id="ppfd-1",
            grow_id=grow.id,
            sensor_type_id="ppfd",
            name="PPFD",
            last_value=800.0,
            last_seen_at=NACHT,
        )
    )
    await session.flush()

    state = await light_state(session, grow.id, phase, NACHT)
    assert state.lights_on, "gemessen schlägt geplant"
    assert state.source == "sensor"


async def test_residual_light_at_night_is_not_daylight(session: AsyncSession) -> None:
    """Ein Lichtsensor sieht auch nachts etwas — eine Kontroll-LED, einen Spalt in der
    Zeltnaht. Ohne Schwelle wäre jede Nacht ein Tag."""
    grow = await _grow(session)
    phase = await _phase(session, grow)
    session.add(
        Sensor(
            id="ppfd-1",
            grow_id=grow.id,
            sensor_type_id="ppfd",
            name="PPFD",
            last_value=3.0,
            last_seen_at=NACHT,
        )
    )
    await session.flush()
    assert not (await light_state(session, grow.id, phase, NACHT)).lights_on


async def test_a_stale_sensor_falls_back_to_the_schedule(session: AsyncSession) -> None:
    """Ein veralteter Wert ist keine Messung mehr — eine Stunde alte Helligkeit für die
    jetzige auszugeben wäre schlechter als der Plan."""
    grow = await _grow(session)
    phase = await _phase(session, grow)
    session.add(
        Sensor(
            id="ppfd-1",
            grow_id=grow.id,
            sensor_type_id="ppfd",
            name="PPFD",
            last_value=800.0,
            last_seen_at=NACHT - timedelta(hours=5),
            stale_after_s=120,
        )
    )
    await session.flush()

    state = await light_state(session, grow.id, phase, NACHT)
    assert not state.lights_on
    assert state.source == "schedule"


async def test_a_phase_without_a_light_plan_is_dark(session: AsyncSession) -> None:
    """Trocknung und Fermentation — dieselbe Lesart wie in der Regelsynthese."""
    grow = await _grow(session)
    phase = await _phase(session, grow, light_schedule={})
    state = await light_state(session, grow.id, phase, TAG)
    assert not state.lights_on
    assert state.source == "dark"


async def test_the_origin_is_reported_not_hidden(session: AsyncSession) -> None:
    """„Hell" aus einem Sensor ist eine Messung, „hell" aus dem Plan eine Annahme.

    Wer einen nächtlichen Alarm erklären soll, muss den Unterschied sehen.
    """
    grow = await _grow(session)
    phase = await _phase(session, grow)
    assert "Lichtplan" in (await light_state(session, grow.id, phase, TAG)).describe()


# ── Die gemeinsame Auskunft ─────────────────────────────────────────────────────


async def test_active_targets_switch_with_the_light(session: AsyncSession) -> None:
    grow = await _grow(session)
    await _phase(session, grow)

    tags = await active_targets(session, grow.id, TAG)
    nachts = await active_targets(session, grow.id, NACHT)

    assert tags.ranges["temperature"].minimum == 22.0
    assert nachts.ranges["temperature"].minimum == 19.0
    assert "temperature_night" not in nachts.ranges


async def test_active_targets_apply_the_ramp_as_well(session: AsyncSession) -> None:
    """Rampe **und** Tag/Nacht — beide waren einzeln vergessen worden."""
    grow = await _grow(session)
    phase = await _phase(session, grow)
    phase.started_at = TAG - timedelta(days=10)
    phase.planned_days = 20
    phase.ramps = {"temperature": [{"day": 0, "target": 26.0}, {"day": 20, "target": 23.0}]}
    await session.flush()

    tags = await active_targets(session, grow.id, TAG)
    assert tags.ranges["temperature"].target == pytest.approx(24.5)
    assert tags.day == 10


async def test_without_a_phase_there_are_no_targets(session: AsyncSession) -> None:
    """Ohne Phase wird nicht gegen erfundene Werte gemessen (§12)."""
    grow = await _grow(session)
    result = await active_targets(session, grow.id, TAG)
    assert result.ranges == {}
    assert result.phase is None


# ── „Kein Lichtgerät" ist nicht „Licht aus" (WP-088) ────────────────────────────


async def test_without_a_light_device_the_engine_asks_the_schedule(
    session: AsyncSession,
) -> None:
    """**Der Fall aus Spec §77**, und der Fehler, den das Gate gefunden hat.

    `automation.engine.lights_from` liest den Gerätezustand und liefert `OFF`, wenn gar
    keine Lampe angelegt ist — es kann „keine Lampe" und „Lampe aus" nicht
    unterscheiden. Solange die Anlage ihr Licht selbst schaltet, ist das folgenlos.

    Gehört die Lampe einem Hersteller-Controller und hängen nur Abluft und Entfeuchter an
    der Plattform, wäre es das nicht: es gälten **rund um die Uhr die Nacht-Zielbereiche**,
    und eine Regel mit `lights: on` würde nie greifen. Beides still.
    """
    from automation.engine import RuleEngine
    from automation.rules import LightState as RuleLightState
    from core.clock import FrozenClock
    from sensors.metrics import DerivedMetricsEngine

    class _KeineGeraete:
        async def ensure_loaded(self) -> None:
            return None

        def snapshots(self) -> list[object]:
            return []

    grow = await _grow(session)
    await _phase(session, grow)  # Lichtplan 08:00–20:00

    clock = FrozenClock(TAG)
    engine = RuleEngine(
        session,
        clock,
        _KeineGeraete(),  # type: ignore[arg-type]
        DerivedMetricsEngine(session, clock),
    )
    state = await engine.collect_state(grow.id)
    assert state.lights is RuleLightState.ON, "12:00 liegt im Lichtfenster"
    assert state.targets["temperature"].minimum == 22.0, "Tagbereich, nicht Nachtbereich"
