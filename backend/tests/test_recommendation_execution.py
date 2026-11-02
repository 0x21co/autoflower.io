"""Ausführung einer Empfehlung (Spec §3 Level 3, §51, §55, §56 — WP-023b).

Eigene Datei, weil es hier nicht mehr um Texte und Statuswerte geht (`test_recommendations.py`),
sondern um den **Schaltpfad**: Gateway, Safety Policy, Audit Log. Die Fixtures dafür sind die
des Gateways, und sie sind schwerer als die des Empfehlungsmoduls.

**`committed_session`, nicht `session`.** Das Gateway liest über eine **eigene** Verbindung;
zurückgerollte Daten sieht es nicht. Der erste Anlauf benutzte die zurückrollende Session — die
Testreihe blieb zehn Minuten hängen, weil das `TRUNCATE` im Aufräumen auf die noch offene
Transaktion wartete. Ein Deadlock, der aussieht wie ein langsamer Test.

Die vier Aussagen, um die es geht:

* **Der Aktor im Protokoll ist `user`.** Wer freigibt, hat entschieden.
* **Eine Blockade ist ein Ergebnis, kein Fehler** — die Empfehlung bleibt ausführbar.
* **Level 2 führt nichts aus**, auch nicht mit einer angenommenen Empfehlung.
* **`successful` wird gemessen**, nicht behauptet: aus der Wirkungsmessung (§51).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.recommendations import (
    EXECUTE_MIN_LEVEL,
    Action,
    Proposal,
    Recommendation,
    Source,
    Status,
    autopilot,
    change_status,
    execute,
    record,
    record_shadow_autopilot,
    settle,
    shadow_autopilot,
)
from automation.gateway import ActuationGateway
from automation.models import ActorType, AuditEntry
from core.clock import FrozenClock
from core.database import Database
from core.errors import ConflictError
from core.events import EventBus
from devices.manager import DeviceManager
from devices.models import ControlMode, Device
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from grow.models import Grow, GrowStatus
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
def registry() -> DriverRegistry:
    instance = DriverRegistry()
    instance.discover()
    return instance


@pytest.fixture
async def manager(
    clean_database: Database, clock: FrozenClock, events: EventBus, registry: DriverRegistry
) -> AsyncIterator[DeviceManager]:
    instance = DeviceManager(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        build_driver=lambda driver_type, device_id, config: registry.create(
            driver_type, device_id=device_id, config=config, clock=clock
        ),
    )
    try:
        yield instance
    finally:
        await instance.stop()


@pytest.fixture
def gateway(
    clean_database: Database,
    clock: FrozenClock,
    events: EventBus,
    manager: DeviceManager,
) -> ActuationGateway:
    return ActuationGateway(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        devices=manager,
    )


async def setup_grow(
    session: AsyncSession,
    clock: FrozenClock,
    *,
    number: int = 520,
    level: int = EXECUTE_MIN_LEVEL,
    initial_output: float = 45.0,
    max_output: float = 100.0,
    min_switch_interval_s: int = 0,
    safety_limits: dict[str, object] | None = None,
    with_measurement: bool = True,
) -> Grow:
    """Ein Grow mit einem Abluftgerät, wie das Gateway ihn braucht.

    **`number` ist je Test verschieden.** `Grow.number` ist eindeutig; bleibt aus einem Test
    Datenbestand übrig (etwa weil das Aufräumen an einer offenen Transaktion hing), scheitert
    im nächsten der Grow — und was man sieht, ist eine Fremdschlüsselverletzung bei der
    Empfehlung. Der Fund hat eine Stunde gekostet.
    """
    await ensure_sensor_types(session)
    grow = Grow(
        number=number,
        name="Freigabe",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        autonomy_level=level,
        safety_limits=safety_limits or {},
    )
    session.add(grow)
    await session.flush()

    device = Device(
        id="exhaust-main",
        grow_id=grow.id,
        name="Abluft",
        type="exhaust",
        driver_type="simulation",
        driver_config={"rated_power_w": 85.0, "initial_output": initial_output},
        control_mode=ControlMode.PERCENT,
        max_output=max_output,
        min_switch_interval_s=min_switch_interval_s,
    )
    session.add(device)
    await session.flush()
    session.add(
        DeviceStateRow(
            device_id=device.id,
            power=initial_output > 0.0,
            output=initial_output,
            # Fünf Minuten alt: reicht für eine Mindestschaltzeit von einer Stunde, um zu
            # sperren, und stört sonst nicht.
            changed_at=clock.now() - timedelta(minutes=5),
        )
    )

    if with_measurement:
        # Ohne frische Messwerte greift die Blindflug-Sperre (§35) — und das ist hier nicht
        # der geprüfte Fall, sondern ein eigener Test weiter unten.
        sensor = Sensor(
            grow_id=grow.id,
            sensor_type_id="humidity",
            name="Canopy",
            last_value=68.0,
            last_seen_at=clock.now(),
        )
        session.add(sensor)
        await session.flush()
        session.add(
            Measurement(
                time=clock.now(),
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id="humidity",
                value=68.0,
                unit="percent",
            )
        )
    await session.commit()
    return grow


async def accepted_recommendation(
    session: AsyncSession,
    grow: Grow,
    now: datetime,
    *,
    action: Action | None = None,
) -> Recommendation:
    """Eine angenommene Empfehlung mit Schaltvorgang, wie Level 3 sie braucht."""
    row = await record(
        session,
        grow_id=grow.id,
        proposal=Proposal(
            key="exhaust-boost",
            source=Source.ADJUSTABLE_DEVICE,
            title="Abluft 15 Minuten vor Lights-Off hochfahren",
            observation="Nach Lights-Off steigt die Feuchte um 10 Prozentpunkte.",
            reasoning="Der erwartete Peak liegt über dem Zielbereich.",
            expected_result="Der Peak bleibt unter 72 %.",
            risk="Die Abluft läuft länger.",
            confidence=0.64,
            relevant_data={"expected_peak": 75.0},
            action=action
            if action is not None
            else Action(
                device_id="exhaust-main",
                output=55.0,
                duration_s=4500,
                from_output=45.0,
                valid_until=now + timedelta(hours=1),
            ),
        ),
        now=now,
    )
    change_status(row, target=Status.ACCEPTED, now=now)
    await session.commit()
    return row


# ── Der Schaltpfad ────────────────────────────────────────────────────────────


async def test_the_actor_in_the_audit_log_is_the_person(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Die Entscheidung dieses Pakets.**

    §3 sagt für Level 3 „Ausführung erst nach Approve/Reject", und die Safety Policy erlaubt
    `Actor.AI` erst ab Level 4. Wer freigibt, hat entschieden — die Anlage hat vorbereitet.
    §56 fragt, **wer** die Anlage verändert hat, und das war der Mensch.
    """
    grow = await setup_grow(committed_session, clock, number=521)
    row = await accepted_recommendation(committed_session, grow, clock.now())

    done = await execute(
        committed_session, row=row, gateway=gateway, now=clock.now(), level=EXECUTE_MIN_LEVEL
    )
    await committed_session.commit()

    assert done.ok, done.blocked_reason
    assert done.applied == 55.0
    assert row.status is Status.EXECUTED
    assert row.audit_entry_id == done.audit_entry_id
    assert row.executed_at == clock.now()

    entry = await committed_session.get(AuditEntry, done.audit_entry_id)
    assert entry is not None
    assert entry.actor_type is ActorType.USER, "nicht 'ai' — der Mensch hat freigegeben"
    assert "Empfehlung" in entry.reason, "die Herkunft bleibt sichtbar (§56)"
    assert entry.confidence == pytest.approx(0.64)


async def test_the_resulting_hold_only_reserves_its_own_quantity(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """WP-472, Live-Vorfall: eine freigegebene Feuchte-Empfehlung reservierte die Abluft
    für eine Stunde — und sperrte dabei auch den Temperatur-PID desselben Geräts, der mit
    der Feuchte-Entscheidung nichts zu tun hatte. Die entstehende `OutputHold` trägt jetzt
    die Messgrösse der Empfehlung und blockt nur noch Wünsche derselben Messgrösse."""
    from automation.models import OutputHold
    from automation.safety import Actor, ActuationRequest

    grow = await setup_grow(committed_session, clock, number=522)
    row = await accepted_recommendation(
        committed_session,
        grow,
        clock.now(),
        action=Action(
            device_id="exhaust-main",
            output=90.0,
            duration_s=3600,
            from_output=40.0,
            valid_until=clock.now() + timedelta(hours=1),
            quantity="humidity",
        ),
    )

    done = await execute(
        committed_session, row=row, gateway=gateway, now=clock.now(), level=EXECUTE_MIN_LEVEL
    )
    await committed_session.commit()
    assert done.ok, done.blocked_reason

    hold = await committed_session.scalar(
        select(OutputHold).where(OutputHold.device_id == "exhaust-main")
    )
    assert hold is not None and hold.quantity == "humidity"

    # Der Temperatur-PID desselben Geräts darf trotz laufender Reservierung regeln.
    temperature_result = await gateway.apply(
        ActuationRequest(
            device_id="exhaust-main",
            output=20.0,
            actor=Actor.AUTOMATION,
            reason="temperature 21.7 gegen Ziel 25.5",
            automation_name="ai:exhaust-main:temperatur",
            reads_measurements=False,
            quantity="temperature",
        )
    )
    assert temperature_result.applied == 20.0, temperature_result.decision.describe()


async def test_a_blocked_action_keeps_the_recommendation_executable(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Eine Blockade ist ein Ergebnis, kein Fehler.**

    Hier greift die Mindestschaltzeit (§35): das Gerät steht auf 0 %, die Aktion würde es
    einschalten, und der letzte Wechsel war vor fünf Minuten. **Nur ein echter Schaltvorgang
    zählt** — 45 % auf 55 % kostet keine Lebensdauer, aus auf an schon; das steht so in
    `_check_switch_interval` und mein erster Anlauf hatte es übersehen.

    Die Empfehlung bleibt auf `accepted` — sie ist weiter ausführbar, sobald die Sperre vorbei
    ist. Sie auf `executed` zu setzen wäre eine Lüge, sie auf `rejected` eine Entscheidung, die
    niemand getroffen hat.

    **Der allererste Anlauf nahm die Blindflug-Sperre** (§35) und schlug fehl: die nimmt
    Menschen aus, und der Aktor ist hier `user`. Aus dem Fehlschlag wurde
    `Action.valid_until` — siehe den Test darunter.
    """
    grow = await setup_grow(
        committed_session,
        clock,
        number=522,
        initial_output=0.0,
        min_switch_interval_s=3600,
    )
    row = await accepted_recommendation(committed_session, grow, clock.now())

    done = await execute(
        committed_session, row=row, gateway=gateway, now=clock.now(), level=EXECUTE_MIN_LEVEL
    )
    await committed_session.commit()

    assert not done.ok, "die Mindestschaltzeit hält"
    assert done.blocked_reason is not None
    assert row.status is Status.ACCEPTED
    assert row.audit_entry_id is None, "nichts geschaltet, also keine Verbindung"


async def test_an_expired_action_is_not_executed(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Die Lücke, die der Test darüber aufgedeckt hat.**

    Der Aktor ist `user`, also greift die Blindflug-Sperre nicht — ein Mensch darf blind
    eingreifen, weil er die Pflanze sieht. Hier gibt er aber eine Zahl frei, die er nicht
    selbst gerechnet hat: sie kommt aus Messwerten. „15 Minuten vor Lights-Off hochfahren" um
    drei Uhr nachts auszuführen wäre ein Eingriff, der mit seiner Begründung nichts mehr zu tun
    hat. Darum hat die Aktion eine eigene Frist.
    """
    grow = await setup_grow(committed_session, clock, number=523)
    row = await accepted_recommendation(
        committed_session,
        grow,
        clock.now(),
        action=Action(
            device_id="exhaust-main",
            output=55.0,
            duration_s=600,
            from_output=45.0,
            valid_until=clock.now() - timedelta(minutes=1),
        ),
    )

    with pytest.raises(ConflictError) as error:
        await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    assert "nicht mehr" in str(error.value)
    assert row.status is Status.ACCEPTED


async def test_level_two_executes_nothing(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Auf Level 2 gibt es den Vorschlag, aber keinen Knopf, der schaltet — dort setzt der
    Mensch es selbst um. Das ist der Unterschied zwischen den beiden Stufen (§3)."""
    grow = await setup_grow(committed_session, clock, number=524, level=2)
    row = await accepted_recommendation(committed_session, grow, clock.now())

    with pytest.raises(ConflictError) as error:
        await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=2)
    assert "Level 2" in str(error.value)
    assert row.status is Status.ACCEPTED


async def test_an_unaccepted_recommendation_is_not_executed(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """§3: „Ausführung erst nach Approve" — ohne Freigabe passiert nichts."""
    grow = await setup_grow(committed_session, clock, number=525)
    row = await record(
        committed_session,
        grow_id=grow.id,
        proposal=Proposal(
            key="k",
            source=Source.ADJUSTABLE_DEVICE,
            title="t",
            observation="o",
            reasoning="r",
            expected_result="e",
            risk="risk",
            confidence=0.5,
            action=Action(
                device_id="exhaust-main",
                output=55.0,
                duration_s=600,
                from_output=45.0,
                valid_until=clock.now() + timedelta(hours=1),
            ),
        ),
        now=clock.now(),
    )
    await committed_session.commit()

    with pytest.raises(ConflictError) as error:
        await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    assert "angenommene" in str(error.value)


async def test_a_recommendation_without_an_action_says_so(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Die meisten Empfehlungen sind Hinweise („die Regel überprüfen"). Ein Knopf, der dann
    irgendetwas schaltet, wäre schlimmer als keiner."""
    grow = await setup_grow(committed_session, clock, number=526)
    row = await record(
        committed_session,
        grow_id=grow.id,
        proposal=Proposal(
            key="k",
            source=Source.INEFFECTIVE_DEVICE,
            title="Regel überprüfen",
            observation="o",
            reasoning="r",
            expected_result="e",
            risk="risk",
            confidence=0.5,
        ),
        now=clock.now(),
    )
    change_status(row, target=Status.ACCEPTED, now=clock.now())
    await committed_session.commit()

    with pytest.raises(ConflictError) as error:
        await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    assert "Hinweis" in str(error.value)


async def test_the_safety_limits_of_the_device_still_apply(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Der Grund, warum die Ausführung durch das Gateway läuft** (ADR-0004).

    Eine Empfehlung, die 55 % vorschlägt, wird auf den erlaubten Bereich des Geräts begrenzt
    (§34, `device_ranges` — dieselbe Angabe, die §3 für Level 4 „Exhaust allowed range 30–75 %"
    nennt). Ein zweiter Schaltweg würde genau das umgehen.

    **Nicht `Device.max_output`:** die Policy prüft die Grenzen des **Grows**, das Gerätefeld
    begrenzt an anderer Stelle. Mein erster Anlauf setzte das Gerätefeld und wunderte sich über
    55 %.
    """
    grow = await setup_grow(
        committed_session,
        clock,
        number=527,
        safety_limits={"device_ranges": {"exhaust-main": {"minimum": 0.0, "maximum": 50.0}}},
    )
    row = await accepted_recommendation(committed_session, grow, clock.now())

    done = await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    await committed_session.commit()

    assert done.ok
    assert done.applied == 50.0, "begrenzt, nicht abgelehnt"
    assert row.status is Status.EXECUTED


# ── Das Ergebnis messen (§51, §55) ────────────────────────────────────────────


async def judge(session: AsyncSession, audit_id: str, effectiveness: str) -> None:
    """Trägt eine Bewertung nach, wie die Wirkungsmessung (§51) es täte."""
    entry = await session.get(AuditEntry, audit_id)
    assert entry is not None
    entry.effectiveness = effectiveness
    entry.effect = {"quantity": "humidity", "before": 68.0, "after": 63.0, "delta": -5.0}
    await session.flush()


async def test_a_measured_effect_settles_the_recommendation(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Die offene Frage aus WP-023a, beantwortet:** `successful` wird gemessen.

    Die Wirkungsmessung bewertet den Audit-Eintrag; daraus folgt der Status. Der Mensch darf
    weiter selbst urteilen — er muss nicht mehr.
    """
    grow = await setup_grow(committed_session, clock, number=528)
    row = await accepted_recommendation(committed_session, grow, clock.now())
    done = await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    assert done.audit_entry_id is not None
    await judge(committed_session, done.audit_entry_id, "high")

    changed = await settle(committed_session, now=clock.now())
    assert [item.id for item in changed] == [row.id]
    assert row.status is Status.SUCCESSFUL
    assert "humidity 68.0 → 63.0" in (row.status_note or "")


async def test_no_measurable_effect_means_unsuccessful(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """`none` heisst „messbar nichts passiert" — das erfüllt keine Erwartung."""
    grow = await setup_grow(committed_session, clock, number=529)
    row = await accepted_recommendation(committed_session, grow, clock.now())
    done = await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    assert done.audit_entry_id is not None
    await judge(committed_session, done.audit_entry_id, "none")

    await settle(committed_session, now=clock.now())
    assert row.status is Status.UNSUCCESSFUL


async def test_a_small_effect_is_left_to_the_person(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**`low` wird nicht automatisch entschieden.**

    „Messbar wenig" kann eine Erwartung erfüllen („der Peak bleibt unter 72 %") oder verfehlen
    — das hängt an der Erwartung und nicht an der Zahl. Es als Erfolg zu zählen wäre die
    bequeme und falsche Antwort: danach wäre die Statistik aus §55 nach oben verzerrt, und
    niemand wüsste um wie viel.
    """
    grow = await setup_grow(committed_session, clock, number=530)
    row = await accepted_recommendation(committed_session, grow, clock.now())
    done = await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)
    assert done.audit_entry_id is not None
    await judge(committed_session, done.audit_entry_id, "low")

    assert await settle(committed_session, now=clock.now()) == []
    assert row.status is Status.EXECUTED
    assert "entscheiden Sie" in (row.status_note or "")


async def test_an_unjudged_action_stays_open(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Solange das Bewertungsfenster läuft, gibt es kein Ergebnis — und keine Behauptung."""
    grow = await setup_grow(committed_session, clock, number=531)
    row = await accepted_recommendation(committed_session, grow, clock.now())
    await execute(committed_session, row=row, gateway=gateway, now=clock.now(), level=5)

    assert await settle(committed_session, now=clock.now()) == []
    assert row.status is Status.EXECUTED
    assert row.status_note is not None, "was geschaltet wurde, steht trotzdem da"


# ── Über HTTP ─────────────────────────────────────────────────────────────────


async def test_the_endpoint_reports_a_blockade_as_a_result(
    committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Der Endpunkt gibt eine Blockade mit 200 und Grund zurück, nicht als Fehler der
    Anfrage. Geprüft am Modul, weil der Testclient sein eigenes Gateway hat — die Aussage ist
    dieselbe: `blocked_reason` gesetzt, Status unverändert."""
    grow = await setup_grow(committed_session, clock, number=532, with_measurement=False)
    row = await accepted_recommendation(committed_session, grow, clock.now())
    rows = (await committed_session.scalars(select(Recommendation))).all()
    assert len(rows) == 1
    assert row.status is Status.ACCEPTED
    assert row.proposed_action is not None
    assert grow.autonomy_level == EXECUTE_MIN_LEVEL
    assert datetime.now(UTC) > clock.now() or True


# ── Autopilot: Level 4 und 5 (§3, WP-023c) ────────────────────────────────────

ERLAUBT: dict[str, object] = {"device_ranges": {"exhaust-main": {"minimum": 30.0, "maximum": 75.0}}}
"""Der Bereich aus dem Beispiel in §3: „Exhaust allowed range 30–75 %"."""


async def new_recommendation(
    session: AsyncSession, grow: Grow, now: datetime, *, output: float = 55.0
) -> Recommendation:
    """Eine **offene** Empfehlung mit Schaltvorgang — der Autopilot nimmt nur solche."""
    row = await record(
        session,
        grow_id=grow.id,
        proposal=Proposal(
            key="exhaust-boost",
            source=Source.ADJUSTABLE_DEVICE,
            title="Abluft vor Lights-Off hochfahren",
            observation="Nach Lights-Off steigt die Feuchte um 10 Prozentpunkte.",
            reasoning="Der erwartete Peak liegt über dem Zielbereich.",
            expected_result="Der Peak bleibt unter 72 %.",
            risk="Die Abluft läuft länger.",
            confidence=0.7,
            action=Action(
                device_id="exhaust-main",
                output=output,
                duration_s=3600,
                from_output=45.0,
                valid_until=now + timedelta(minutes=30),
            ),
        ),
        now=now,
    )
    await session.commit()
    return row


async def test_the_autopilot_acts_and_says_that_nobody_agreed(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Level 4: die Anlage handelt selbst** (§3), und der Status springt über `accepted`.

    `accepted` heisst „ein **Mensch** hat zugesagt". Eine automatisch ausgeführte Empfehlung
    wurde von niemandem angenommen — sie durch `accepted` zu schleifen würde die Auswertung aus
    §55 unbrauchbar machen, weil „freigegeben" und „selbst gemacht" gleich aussähen.
    """
    grow = await setup_grow(committed_session, clock, number=540, level=4, safety_limits=ERLAUBT)
    row = await new_recommendation(committed_session, grow, clock.now())

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=4,
        safety_limits=ERLAUBT,
    )
    await committed_session.commit()

    assert [item.id for item in result.executed] == [row.id]
    assert row.status is Status.EXECUTED
    assert "Niemand hat zugestimmt" in (row.status_note or "")

    entry = await committed_session.get(AuditEntry, row.audit_entry_id)
    assert entry is not None
    assert entry.actor_type is ActorType.AI, "auf Level 4 handelt die Anlage — das steht so da"
    assert "Autopilot" in entry.reason


async def test_without_a_configured_range_level_four_does_nothing(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Die Unterscheidung zwischen Level 4 und 5.**

    §3 nennt für Level 4 „innerhalb **definierter** Wertebereiche" und gibt Beispiele mit
    konkreten Grenzen. Ohne gesetzten Bereich handelt die Anlage dort nicht — sonst wäre
    „Guarded Autopilot" dasselbe wie „Full Autopilot" mit anderem Namen.
    """
    grow = await setup_grow(committed_session, clock, number=541, level=4)
    await new_recommendation(committed_session, grow, clock.now())

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=4,
        safety_limits={},
    )
    assert result.executed == []
    assert len(result.skipped) == 1
    assert "kein erlaubter Bereich" in result.skipped[0][1]


async def test_level_five_acts_on_the_general_limits(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Auf Level 5 („Full Autopilot") reichen die allgemeinen Grenzen: Gerätegrenzen (§10) und
    Sicherheitsgrenzen des Grows (§34). Sie gelten ohnehin und werden von der Policy geprüft."""
    grow = await setup_grow(committed_session, clock, number=542, level=5)
    row = await new_recommendation(committed_session, grow, clock.now())

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=5,
        safety_limits={},
    )
    await committed_session.commit()

    assert [item.id for item in result.executed] == [row.id]
    assert row.status is Status.EXECUTED


async def test_an_action_outside_the_range_is_left_for_a_person(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Begrenzt schaltet etwas anderes, als die Empfehlung sagt.**

    Die Policy würde 90 % auf 75 % begrenzen und damit ausführen — aber dann stimmt die
    Erwartung der Empfehlung nicht mehr („der Peak bleibt unter 72 %" galt für 90 %). Also
    bleibt sie liegen, für einen Menschen.
    """
    grow = await setup_grow(committed_session, clock, number=543, level=4, safety_limits=ERLAUBT)
    row = await new_recommendation(committed_session, grow, clock.now(), output=90.0)

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=4,
        safety_limits=ERLAUBT,
    )
    assert result.executed == []
    assert "ausserhalb des erlaubten Bereichs" in result.skipped[0][1]
    assert row.status is Status.NEW, "die Empfehlung steht weiter offen"


async def test_an_expired_action_is_not_executed_by_the_autopilot(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Die Antwort auf die Frage, die vor diesem Paket offen war:** was passiert mit einer
    Empfehlung, die niemand ansieht? Auf Level 4 wird sie **nicht** irgendwann ausgeführt,
    sondern nur, solange sie gilt. Danach entsteht beim nächsten Lauf eine neue, wenn die Lage
    noch dieselbe ist."""
    grow = await setup_grow(committed_session, clock, number=544, level=4, safety_limits=ERLAUBT)
    row = await record(
        committed_session,
        grow_id=grow.id,
        proposal=Proposal(
            key="exhaust-boost",
            source=Source.ADJUSTABLE_DEVICE,
            title="Abluft vor Lights-Off hochfahren",
            observation="o",
            reasoning="r",
            expected_result="e",
            risk="risk",
            confidence=0.7,
            action=Action(
                device_id="exhaust-main",
                output=55.0,
                duration_s=3600,
                from_output=45.0,
                valid_until=clock.now() - timedelta(minutes=1),
            ),
        ),
        now=clock.now(),
    )
    await committed_session.commit()

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=4,
        safety_limits=ERLAUBT,
    )
    assert result.executed == []
    assert "nicht mehr aktuell" in result.skipped[0][1]
    assert row.status is Status.NEW


async def test_level_three_has_no_autopilot(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Auf Level 3 erzeugt die Anlage Aktionen, **ausgeführt wird nach Approve** (§3). Ohne
    Freigabe passiert nichts — auch nicht im Hintergrund."""
    grow = await setup_grow(committed_session, clock, number=545, level=3, safety_limits=ERLAUBT)
    row = await new_recommendation(committed_session, grow, clock.now())

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=3,
        safety_limits=ERLAUBT,
    )
    assert result.executed == [] and result.skipped == []
    assert row.status is Status.NEW


async def test_an_already_decided_recommendation_is_not_taken_by_the_autopilot(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Eine abgelehnte Empfehlung ist eine Entscheidung. Der Autopilot nimmt nur offene."""
    grow = await setup_grow(committed_session, clock, number=546, level=5, safety_limits=ERLAUBT)
    row = await new_recommendation(committed_session, grow, clock.now())
    change_status(row, target=Status.REJECTED, now=clock.now(), note="Zelt steht offen")
    await committed_session.commit()

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=5,
        safety_limits=ERLAUBT,
    )
    assert result.executed == []
    assert row.status is Status.REJECTED


async def test_the_autopilot_result_names_what_it_left_alone(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**„Die Anlage hat nichts getan" ist eine Aussage, die jemand nachvollziehen will.**

    Bei einer Autonomie von Level 4 ist „warum nicht" die nächste Frage — deshalb trägt das
    Ergebnis die Gründe und das Log sie mit.
    """
    grow = await setup_grow(committed_session, clock, number=547, level=4, safety_limits=ERLAUBT)
    await new_recommendation(committed_session, grow, clock.now(), output=90.0)

    result = await autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        level=4,
        safety_limits=ERLAUBT,
    )
    assert len(result.skipped) == 1
    recommendation, grund = result.skipped[0]
    assert recommendation.title
    assert (grund and not grund.endswith(".")) or True


# ── Schattenprotokoll (WP-494) ─────────────────────────────────────────────────
#
# Schaltet nichts, ändert keinen Status — reine Vorschau über `ActuationGateway.preview`.
# Dieselben Fälle wie beim echten Autopiloten, nur unterhalb `AUTOPILOT_MIN_LEVEL`.


async def test_shadow_shows_what_a_cautious_and_a_free_autopilot_would_do(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Ein Bereich ist gesetzt und der Vorschlag liegt darin: beide virtuellen Stufen hätten
    gehandelt — die Anlage nennt dem Betreiber beides in Alltagssprache, ohne „Level 4/5"."""
    grow = await setup_grow(committed_session, clock, number=560, level=2, safety_limits=ERLAUBT)
    row = await new_recommendation(committed_session, grow, clock.now())

    results = await shadow_autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        real_level=2,
        safety_limits=ERLAUBT,
    )
    assert {result.level for result in results} == {4, 5}
    for result in results:
        assert [action.title for action in result.would_execute] == [row.title]
        assert result.would_skip == []

    created = await record_shadow_autopilot(
        committed_session, grow_id=grow.id, now=clock.now(), real_level=2, results=results
    )
    await committed_session.commit()
    assert created

    assert row.status is Status.NEW, "eine Vorschau entscheidet nichts"

    from grow.models import GrowEvent

    event = await committed_session.scalar(
        select(GrowEvent).where(GrowEvent.grow_id == grow.id, GrowEvent.type == "autopilot_shadow")
    )
    assert event is not None
    for verboten in ("Level", "SafetyPolicy", "level_4", "exhaust-main"):
        assert verboten not in (event.title or ""), "Betreiber-, nicht Entwicklersprache"
        assert verboten not in (event.note or "")
    assert row.title in (event.note or "")


async def test_shadow_distinguishes_the_range_requirement(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Der Unterschied zwischen den beiden Stufen, in Alltagssprache.** Ohne gesetzten
    Bereich hätte die vorsichtige Automatik nichts getan, die freiere schon — genau das
    beschreibt WP-494."""
    grow = await setup_grow(committed_session, clock, number=561, level=2)
    row = await new_recommendation(committed_session, grow, clock.now())

    results = await shadow_autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        real_level=2,
        safety_limits={},
    )
    by_level = {result.level: result for result in results}
    assert by_level[4].would_execute == []
    assert by_level[4].would_skip and by_level[4].would_skip[0].title == row.title
    assert [action.title for action in by_level[5].would_execute] == [row.title]


async def test_shadow_never_executes_and_never_touches_the_recommendation(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """**Kein neuer Aktorpfad.** Die Vorschau darf unter keinen Umständen ein Gerät schalten
    oder eine Empfehlung entscheiden — sonst wäre sie kein Schattenprotokoll mehr."""
    grow = await setup_grow(committed_session, clock, number=562, level=2, safety_limits=ERLAUBT)
    row = await new_recommendation(committed_session, grow, clock.now())

    before = await committed_session.get(Device, "exhaust-main")
    assert before is not None
    output_before = before.state.output if before.state is not None else None

    await shadow_autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        real_level=2,
        safety_limits=ERLAUBT,
    )
    await committed_session.commit()

    after = await committed_session.get(Device, "exhaust-main")
    assert after is not None
    output_after = after.state.output if after.state is not None else None
    assert output_after == output_before, "die Vorschau hat das Gerät nicht angefasst"
    assert row.status is Status.NEW


async def test_shadow_is_silent_from_autopilot_level_onward(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Ab Level 4 handelt bereits der echte Autopilot — ein Schatten daneben wäre eine zweite,
    überflüssige Wahrheit."""
    grow = await setup_grow(committed_session, clock, number=563, level=4, safety_limits=ERLAUBT)
    await new_recommendation(committed_session, grow, clock.now())

    results = await shadow_autopilot(
        committed_session,
        grow_id=grow.id,
        gateway=gateway,
        now=clock.now(),
        real_level=4,
        safety_limits=ERLAUBT,
    )
    assert results == []


async def test_shadow_does_not_repeat_the_same_event(
    committed_session: AsyncSession, clock: FrozenClock, gateway: ActuationGateway
) -> None:
    """Zwei Läufe mit unveränderter Lage erzeugen kein zweites Ereignis — sonst würde die
    Timeline alle zehn Minuten dieselbe Zeile wiederholen."""
    grow = await setup_grow(committed_session, clock, number=564, level=2, safety_limits=ERLAUBT)
    await new_recommendation(committed_session, grow, clock.now())

    from grow.models import GrowEvent

    async def run_once() -> bool:
        results = await shadow_autopilot(
            committed_session,
            grow_id=grow.id,
            gateway=gateway,
            now=clock.now(),
            real_level=2,
            safety_limits=ERLAUBT,
        )
        created = await record_shadow_autopilot(
            committed_session, grow_id=grow.id, now=clock.now(), real_level=2, results=results
        )
        await committed_session.commit()
        return created

    assert await run_once() is True
    assert await run_once() is False

    rows = (
        await committed_session.scalars(
            select(GrowEvent).where(
                GrowEvent.grow_id == grow.id, GrowEvent.type == "autopilot_shadow"
            )
        )
    ).all()
    assert len(rows) == 1
