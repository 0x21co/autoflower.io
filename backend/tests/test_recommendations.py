"""Empfehlungen (Spec §55, §3 — WP-023a).

Drei Dinge stehen im Mittelpunkt, und keins davon ist „es kommt ein Text heraus":

* **Der Statusfluss wird durchgesetzt.** §55 will messen, wie gut die Empfehlungen waren —
  diese Messung ist nur so viel wert wie die Wege, auf denen ein Status entsteht.
* **Wann keine Empfehlung entsteht.** Kein Zielbereich, Anstieg im Zielbereich, Level 0: in
  allen drei Fällen wäre ein Vorschlag ein Eingriff ohne Anlass.
* **Eine Empfehlung nennt eine Handlung.** Sonst ist sie ein Insight mit anderem Etikett, und
  dann pflegt man zwei Listen für dieselbe Sache.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.insights import Insight, InsightKind
from ai.recommendations import (
    ALLOWED_TRANSITIONS,
    EXECUTE_MIN_LEVEL,
    MIN_AUTONOMY_LEVEL,
    Proposal,
    Recommendation,
    Source,
    Status,
    change_status,
    execute,
    from_adjustable_devices,
    from_insights,
    from_missing_rules,
    generate,
    record,
    user_transitions,
)
from automation.models import Automation
from core.errors import ConflictError
from devices.models import ControlMode, Device, DeviceRole, DeviceState
from grow.models import Grow, GrowPhase
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types

NOW = datetime(2026, 8, 20, 12, tzinfo=UTC)


# ── Der Statusfluss (§55) ─────────────────────────────────────────────────────


def a_row(status: Status = Status.NEW) -> Recommendation:
    """Eine Zeile ohne Datenbank — für die Regel reicht das Feld."""
    return Recommendation(
        grow_id="g",
        key="k",
        source=Source.INEFFECTIVE_DEVICE,
        title="t",
        observation="o",
        reasoning="r",
        expected_result="e",
        risk="risk",
        confidence=0.5,
        relevant_data={},
        status=status,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )


def test_a_success_without_execution_is_refused() -> None:
    """**Der Grund für die ganze Tabelle.**

    §55 begründet die Statuswerte damit, dass sich später messen lässt, wie gut die
    Empfehlungen waren. Ein Sprung von `new` auf `successful` wäre ein Erfolg ohne Ausführung
    — in einer Statistik nicht mehr von einem echten zu unterscheiden.
    """
    row = a_row(Status.NEW)
    with pytest.raises(ConflictError) as error:
        change_status(row, target=Status.SUCCESSFUL, now=NOW)
    assert "successful" in str(error.value)
    assert "accepted" in str(error.value), "die möglichen Ziele stehen im Text"
    assert row.status is Status.NEW


def test_an_accepted_recommendation_may_still_be_withdrawn() -> None:
    """Eine Zusage zurückzunehmen, solange nichts ausgeführt ist, ist ein normaler Vorgang."""
    row = a_row(Status.ACCEPTED)
    change_status(row, target=Status.REJECTED, now=NOW, note="doch nicht")
    assert row.status is Status.REJECTED
    assert row.status_note == "doch nicht"


def test_a_no_stays_a_no() -> None:
    """Umgekehrt nicht: wer es sich anders überlegt, bekommt beim nächsten Lauf eine neue
    Empfehlung — der Schlüssel wird nicht gesperrt."""
    row = a_row(Status.REJECTED)
    with pytest.raises(ConflictError) as error:
        change_status(row, target=Status.ACCEPTED, now=NOW)
    assert "endgültig" in str(error.value)


def test_only_the_autopilot_may_skip_the_approval() -> None:
    """**Zwei Fragen, zwei Antworten:** was ist möglich, und was darf ein Mensch wählen.

    `new` → `executed` gibt es, weil auf Autonomie-Level 4 niemand zugestimmt hat (§3). Als
    Knopf angeboten wäre es ein 409, denn `execute` verlangt `accepted` — deshalb liefert die
    API `user_transitions` und nicht die volle Tabelle.
    """
    assert Status.EXECUTED in ALLOWED_TRANSITIONS[Status.NEW]
    assert user_transitions(Status.NEW) == [Status.ACCEPTED, Status.REJECTED]
    assert user_transitions(Status.ACCEPTED) == [Status.EXECUTED, Status.REJECTED]


def test_the_end_states_are_final() -> None:
    """Sie zu verlassen hiesse, die Geschichte des Grows umzuschreiben (§41)."""
    for final in (Status.REJECTED, Status.SUCCESSFUL, Status.UNSUCCESSFUL):
        assert ALLOWED_TRANSITIONS[final] == frozenset(), final


def test_setting_the_same_status_twice_is_not_an_error() -> None:
    """Zweimal auf „annehmen" zu drücken ist kein Konflikt, sondern ein Doppelklick."""
    row = a_row(Status.ACCEPTED)
    change_status(row, target=Status.ACCEPTED, now=NOW)
    assert row.status is Status.ACCEPTED


def test_every_status_appears_in_the_table() -> None:
    """Hält die Tabelle vollständig: ein neuer Statuswert ohne Eintrag würde beim ersten
    Übergang mit einem `KeyError` auffallen — also in Produktion und nicht hier."""
    assert set(ALLOWED_TRANSITIONS) == set(Status)


async def make_grow(
    session: AsyncSession,
    number: int = 980,
    *,
    level: int = MIN_AUTONOMY_LEVEL,
    humidity_max: float | None = 72.0,
    now: datetime = NOW,
) -> Grow:
    """Ein Grow mit Zielbereich und Lichtplan.

    **`now` ist ein Parameter, und das ist wichtiger als es aussieht.** Die Tests am Modul
    rechnen mit der festen Uhr `NOW`; die Tests über HTTP müssen mit der **echten** Uhr
    rechnen, weil die App ihre eigene benutzt — ein Test, der vom Kalender abhängt, ist
    keine Aussage über den Code.
    """
    await ensure_sensor_types(session)
    grow = Grow(
        number=number,
        name="Empfehlung",
        started_at=(now - timedelta(days=20)).date(),
        autonomy_level=level,
    )
    session.add(grow)
    await session.flush()

    targets: dict[str, object] = {}
    if humidity_max is not None:
        targets["humidity"] = {"min": 55.0, "max": humidity_max, "target": 62.0}
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=1,
            started_at=now - timedelta(days=10),
            targets=targets,
            light_schedule={"on": "06:00", "off": "22:00", "ramp_min": 0},
        )
    )
    await session.flush()
    return grow


# ── Insights als Quelle (§29 → §55) ───────────────────────────────────────────


async def add_insight(
    session: AsyncSession,
    grow: Grow,
    kind: InsightKind,
    *,
    subject: str = "exhaust-main",
    evidence: dict[str, object] | None = None,
    age: timedelta = timedelta(hours=1),
) -> Insight:
    insight = Insight(
        grow_id=grow.id,
        kind=kind,
        subject=subject,
        message="Beobachtung mit Zahlen",
        evidence=evidence or {},
        first_seen_at=NOW - age,
        last_seen_at=NOW - age,
    )
    session.add(insight)
    await session.flush()
    return insight


async def test_a_device_without_effect_becomes_an_action(session: AsyncSession) -> None:
    grow = await make_grow(session, 987)
    await add_insight(
        session,
        grow,
        InsightKind.NO_EFFECT,
        evidence={"judged_actions": 9, "share": 0.78, "counterproductive": 2, "rules": ["rh"]},
    )

    found = await from_insights(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    assert found[0].source is Source.INEFFECTIVE_DEVICE
    assert "überprüfen" in found[0].title
    assert "falsche Richtung" in found[0].reasoning, "der kontraproduktive Fall wird genannt"


async def test_the_patterns_without_an_obvious_action_are_left_alone(
    session: AsyncSession,
) -> None:
    """**Nicht aus allen Insights wird eine Empfehlung.**

    „RH steigt ungewöhnlich schnell" kann zehn Ursachen haben, „zwei Sensoren laufen
    auseinander" verlangt eine Prüfung vor Ort. Eine Empfehlung, die „bitte nachsehen" sagt,
    ist der Insight mit anderem Etikett — und dann zwei Listen für dieselbe Sache.
    """
    grow = await make_grow(session, 988)
    await add_insight(session, grow, InsightKind.RATE, subject="humidity")
    await add_insight(session, grow, InsightKind.SENSOR_DISAGREEMENT, subject="humidity:a|b")

    assert await from_insights(session, grow_id=grow.id, now=NOW) == []


async def test_an_old_insight_no_longer_produces_a_recommendation(
    session: AsyncSession,
) -> None:
    """Ein Befund von vor zwei Wochen hat entweder keine Folgen oder niemand sieht ihn an."""
    grow = await make_grow(session, 989)
    await add_insight(
        session, grow, InsightKind.ENERGY_DRIFT, age=timedelta(days=5), evidence={"factor": 2.0}
    )

    assert await from_insights(session, grow_id=grow.id, now=NOW) == []


async def test_a_resolved_insight_produces_nothing(session: AsyncSession) -> None:
    grow = await make_grow(session, 990)
    insight = await add_insight(session, grow, InsightKind.ENERGY_DRIFT, evidence={"factor": 2.0})
    insight.resolved_at = NOW
    await session.flush()

    assert await from_insights(session, grow_id=grow.id, now=NOW) == []


# ── Entprellung und Autonomie-Level ───────────────────────────────────────────


async def test_the_same_thing_twice_stays_one_recommendation(session: AsyncSession) -> None:
    """Eine Empfehlung, die alle zehn Minuten neu entsteht, ist Rauschen."""
    grow = await _zelt_mit_feuchte(session, humidity=70.0, stale_after_s=7200)

    first = await generate(session, grow_id=grow.id, now=NOW)
    second = await generate(session, grow_id=grow.id, now=NOW + timedelta(minutes=10))
    assert len(first) == len(second) == 1
    assert first[0].id == second[0].id
    assert second[0].occurrences == 2
    assert second[0].first_seen_at == NOW, "der Beginn bleibt stehen"


async def test_a_decided_recommendation_is_not_overwritten(session: AsyncSession) -> None:
    """Wer angenommen hat, soll nicht plötzlich einen anderen Titel vor sich haben — und eine
    abgelehnte wieder auf `new` zu setzen würde die Ablehnung überschreiben."""
    grow = await _zelt_mit_feuchte(session, humidity=70.0, stale_after_s=7200)

    erste = (await generate(session, grow_id=grow.id, now=NOW))[0]
    change_status(erste, target=Status.REJECTED, now=NOW, note="Zelt steht offen")
    await session.flush()

    zweite = (await generate(session, grow_id=grow.id, now=NOW + timedelta(hours=1)))[0]
    assert zweite.id != erste.id, "eine neue Zeile, nicht die alte"
    assert erste.status is Status.REJECTED
    assert erste.status_note == "Zelt steht offen"


async def test_level_zero_produces_no_recommendations(session: AsyncSession) -> None:
    """**§3 wörtlich:** „nur messen und speichern; keine Empfehlungen".

    Eine Bedingung an der Quelle, kein Filter in der Oberfläche: sie im Hintergrund zu
    erzeugen und nur nicht anzuzeigen wäre eine andere Anlage als die eingestellte.
    """
    grow = await make_grow(session, 993, level=0)

    assert await generate(session, grow_id=grow.id, now=NOW) == []
    assert (await session.scalars(select(Recommendation))).all() == []


async def test_level_one_describes_but_does_not_propose(session: AsyncSession) -> None:
    """Level 1 ist „AI analysiert Daten, beschreibt Muster" — Insights, keine Vorschläge."""
    grow = await make_grow(session, 994, level=1)

    assert await generate(session, grow_id=grow.id, now=NOW) == []


async def test_record_keeps_the_first_seen_time(session: AsyncSession) -> None:
    grow = await make_grow(session, 995)
    proposal = Proposal(
        key="k",
        source=Source.ENERGY_DRIFT,
        title="t",
        observation="o",
        reasoning="r",
        expected_result="e",
        risk="risk",
        confidence=0.5,
    )
    first = await record(session, grow_id=grow.id, proposal=proposal, now=NOW)
    again = await record(session, grow_id=grow.id, proposal=proposal, now=NOW + timedelta(hours=2))
    assert first.id == again.id
    assert again.first_seen_at == NOW
    assert again.last_seen_at == NOW + timedelta(hours=2)


# ── Die Endpunkte ─────────────────────────────────────────────────────────────


async def test_the_flow_over_http(client: AsyncClient, session: AsyncSession) -> None:
    """Der ganze Weg: erzeugen, annehmen, ausgeführt, erfolgreich."""
    jetzt = datetime.now(UTC)
    grow = await _zelt_mit_feuchte(session, humidity=70.0, now=jetzt)
    await session.commit()

    created = await client.post(f"/api/v1/recommendations/generate?grow_id={grow.id}")
    assert created.status_code == 200, created.text
    rows = created.json()
    assert len(rows) == 1
    assert rows[0]["next_states"] == ["accepted", "rejected"]
    recommendation_id = rows[0]["id"]

    accepted = await client.post(
        f"/api/v1/recommendations/{recommendation_id}/accept",
        json={"note": "Vorlauf gesetzt"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    executed = await client.post(
        f"/api/v1/recommendations/{recommendation_id}/outcome", json={"status": "executed"}
    )
    assert executed.status_code == 200

    done = await client.post(
        f"/api/v1/recommendations/{recommendation_id}/outcome",
        json={"status": "successful", "note": "Peak blieb bei 70,8 %"},
    )
    assert done.status_code == 200
    assert done.json()["status"] == "successful"
    assert done.json()["next_states"] == []


async def test_can_execute_now_needs_autonomy_level_three(
    client: AsyncClient, session: AsyncSession
) -> None:
    """WP-328: „Freigeben & ausführen" darf sich nur anbieten, wo eine Ausführung auch
    tatsächlich möglich wäre — sonst liefe ein Klick in den 409 aus `execute()`."""
    grow = await _tent(session, level=MIN_AUTONOMY_LEVEL)
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    await session.commit()

    below = await client.get(f"/api/v1/recommendations?grow_id={grow.id}")
    assert below.json()[0]["can_execute_now"] is False

    grow.autonomy_level = EXECUTE_MIN_LEVEL
    await session.commit()

    above = await client.get(f"/api/v1/recommendations?grow_id={grow.id}")
    assert above.json()[0]["id"] == row.id
    assert above.json()[0]["can_execute_now"] is True


async def test_can_execute_now_is_false_without_a_switching_action(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Ein reiner Hinweis (kein `proposed_action`/`proposed_rule`) bleibt auch auf hohem
    Autonomie-Level ein Zwei-Knopf-Fall — „Ausführen" hätte hier ohnehin nichts zu
    schalten, `execute()` lehnt das mit einem eigenen Fehler ab."""
    grow = await make_grow(session, 995, level=EXECUTE_MIN_LEVEL)
    await add_insight(
        session,
        grow,
        InsightKind.NO_EFFECT,
        evidence={"judged_actions": 9, "share": 0.78, "counterproductive": 2, "rules": ["rh"]},
    )
    await session.commit()

    hinweise = await from_insights(session, grow_id=grow.id, now=NOW)
    await record(session, grow_id=grow.id, proposal=hinweise[0], now=NOW)
    await session.commit()

    response = await client.get(f"/api/v1/recommendations?grow_id={grow.id}")
    row = response.json()[0]
    assert row["proposed_action"] is None
    assert row["proposed_rule"] is None
    assert row["can_execute_now"] is False


async def test_can_execute_now_is_false_once_accepted(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Der Ein-Klick-Weg gilt nur ab `new` — einmal angenommen, ist „Ausführen" bereits
    der einzige verbleibende Schritt, kein zweiter Knopf nötig."""
    grow = await _tent(session, level=EXECUTE_MIN_LEVEL)
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    await session.commit()

    accepted = await client.post(f"/api/v1/recommendations/{row.id}/accept", json={})
    assert accepted.json()["can_execute_now"] is False
    assert accepted.json()["next_states"] == ["executed", "rejected"]


async def test_an_illegal_transition_is_a_409_with_a_reason(
    client: AsyncClient, session: AsyncSession
) -> None:
    """**Und zugleich die Probe auf den Fehlerbehandler.**

    Dieser Endpunkt ist der erste, der einen `AutoFlowerError` durch die HTTP-Schicht wirft —
    und dabei kam heraus, dass der Behandler in `api/main.py` seit seiner Entstehung defekt
    war: er gab `exc.to_dict()` als `extra` an den Logger, und `message` ist ein reservierter
    Name in `LogRecord`. Ergebnis war ein 500 ohne Text **im Fehlerbehandler**. Dieser Test
    hält beides fest: den Statuscode und die Begründung im Rumpf.
    """
    jetzt = datetime.now(UTC)
    grow = await _zelt_mit_feuchte(session, humidity=70.0, now=jetzt)
    await session.commit()

    rows = (await client.post(f"/api/v1/recommendations/generate?grow_id={grow.id}")).json()
    recommendation_id = rows[0]["id"]

    response = await client.post(
        f"/api/v1/recommendations/{recommendation_id}/outcome", json={"status": "successful"}
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "conflict"
    assert "successful" in body["message"]
    assert "accepted" in body["message"], "die möglichen Ziele stehen im Text"


async def test_accept_and_reject_are_not_outcomes(
    client: AsyncClient, session: AsyncSession
) -> None:
    """„Angenommen" ist keine Wirkung, sondern eine Entscheidung — dafür gibt es eigene
    Endpunkte, und der Ergebnis-Endpunkt sagt das."""
    jetzt = datetime.now(UTC)
    grow = await _zelt_mit_feuchte(session, humidity=70.0, now=jetzt)
    await session.commit()

    rows = (await client.post(f"/api/v1/recommendations/generate?grow_id={grow.id}")).json()
    response = await client.post(
        f"/api/v1/recommendations/{rows[0]['id']}/outcome", json={"status": "accepted"}
    )
    assert response.status_code == 422
    assert "eigene Endpunkte" in response.json()["detail"]


async def test_the_level_endpoint_says_why_nothing_is_proposed(
    client: AsyncClient, session: AsyncSession
) -> None:
    """**Wegen einer stillen Antwort.** Auf Level 0 liefert `generate` eine leere Liste, und
    das sieht genauso aus wie „nichts zu empfehlen"."""
    grow = await make_grow(session, 999, level=0)
    await session.commit()

    response = await client.get(f"/api/v1/recommendations/levels?grow_id={grow.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["recommendations_enabled"] is False
    assert body["minimum_for_recommendations"] == MIN_AUTONOMY_LEVEL
    assert "§3" in body["explanation"]


async def test_rejected_recommendations_stay_readable(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Eine Ablehnung mit Grund ist eine Information (§41) — sie wird nicht gelöscht."""
    jetzt = datetime.now(UTC)
    grow = await _zelt_mit_feuchte(session, humidity=70.0, now=jetzt)
    await session.commit()

    rows = (await client.post(f"/api/v1/recommendations/generate?grow_id={grow.id}")).json()
    await client.post(
        f"/api/v1/recommendations/{rows[0]['id']}/reject", json={"note": "Fenster war offen"}
    )

    offen = (await client.get(f"/api/v1/recommendations?grow_id={grow.id}")).json()
    assert offen == []

    alle = (await client.get(f"/api/v1/recommendations?grow_id={grow.id}&open_only=false")).json()
    assert len(alle) == 1
    assert alle[0]["status"] == "rejected"
    assert alle[0]["status_note"] == "Fenster war offen"


# ── Regel-Vorschläge (WP-265) ─────────────────────────────────────────────────────

FLOWER_TARGETS: dict[str, object] = {
    "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
    # Nur die Nacht erzeugt eine Hysterese-Regel (`_temperature_rules`) — tagsüber
    # regelt ein PID (`continuous`), das `from_missing_rules` bewusst ausklammert
    # (Einrichtungsentscheidung, kein „Muster erkannt"). Genau das Beispiel aus
    # WP-265: „Temperatur überschreitet nachts regelmässig den Zielbereich".
    "temperature_night": {"min": 18.0, "target": 20.0, "max": 23.0},
}


async def _tent(
    session: AsyncSession,
    *,
    level: int = MIN_AUTONOMY_LEVEL,
    roles: tuple[DeviceRole, ...] = (DeviceRole.EXHAUST,),
    now: datetime = NOW,
    targets: dict[str, object] | None = None,
) -> Grow:
    """Ein Zelt mit laufender Phase und Geräten je Rolle — genug für
    `automation.ai_mode.build()`, das `from_missing_rules` durchrechnet."""
    await ensure_sensor_types(session)
    highest = await session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1,
        name="Regel-Vorschlag",
        started_at=(now - timedelta(days=20)).date(),
        autonomy_level=level,
    )
    session.add(grow)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=1,
            started_at=now - timedelta(days=10),
            targets=targets if targets is not None else FLOWER_TARGETS,
            light_schedule={"on": "06:00", "off": "22:00", "ramp_min": 0},
        )
    )
    for role in roles:
        device = Device(
            id=f"{role.value}-{grow.number}",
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
    await session.flush()
    return grow


async def test_a_missing_exhaust_rule_is_proposed(session: AsyncSession) -> None:
    grow = await _tent(session)
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)

    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal.source is Source.RULE_SUGGESTION
    assert proposal.rule is not None
    assert proposal.rule.action.device == f"exhaust-{grow.number}"


async def test_an_existing_enabled_rule_for_the_device_suppresses_the_proposal(
    session: AsyncSession,
) -> None:
    grow = await _tent(session)
    session.add(
        Automation(
            grow_id=grow.id,
            name="Abluft von Hand",
            trigger={"key": "temperature", "hysteresis": {"on_above": 28.0, "off_below": 26.0}},
            conditions={},
            action={"device": f"exhaust-{grow.number}", "power": True},
            constraints={},
            hysteresis={},
            enabled=True,
        )
    )
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)

    assert proposals == []


async def test_a_disabled_existing_rule_does_not_suppress_the_proposal(
    session: AsyncSession,
) -> None:
    """Eine deaktivierte Regel regelt nichts — der Vorschlag bleibt sinnvoll."""
    grow = await _tent(session)
    session.add(
        Automation(
            grow_id=grow.id,
            name="Abluft, aber aus",
            trigger={"key": "temperature", "hysteresis": {"on_above": 28.0, "off_below": 26.0}},
            conditions={},
            action={"device": f"exhaust-{grow.number}", "power": True},
            constraints={},
            hysteresis={},
            enabled=False,
        )
    )
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)

    assert len(proposals) == 1


async def test_a_role_covered_by_an_existing_rule_suppresses_the_proposal(
    session: AsyncSession,
) -> None:
    """Ein zweites Abluftgerät derselben Rolle zählt als „schon geregelt" (WP-267)."""
    grow = await _tent(session, roles=(DeviceRole.EXHAUST,))
    session.add(
        Automation(
            grow_id=grow.id,
            name="Abluft-Rolle",
            trigger={"key": "temperature", "hysteresis": {"on_above": 28.0, "off_below": 26.0}},
            conditions={},
            action={"role": "exhaust", "power": True},
            constraints={},
            hysteresis={},
            enabled=True,
        )
    )
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)

    assert proposals == []


async def test_an_existing_enabled_humidifier_rule_suppresses_the_proposal(
    session: AsyncSession,
) -> None:
    """WP-330: Reproduktionsversuch für einen gemeldeten Fall — eine bestehende, aktive
    Luftfeuchte-Regel für ein konkretes Gerät hätte einen neuen Vorschlag für dasselbe
    Gerät unterdrücken müssen, tat es beim Benutzer aber nicht. Anders als die
    Abluft-Tests oben (`test_an_existing_enabled_rule_for_the_device_suppresses_the_
    proposal`) läuft Feuchte-Synthese standardmässig über
    `SynthesisConfig.leading_metric == "vpd"` (`humidity_band_for_vpd`), nicht über
    `_plain_humidity_band` — ein eigener Codepfad, den die bestehenden Tests nicht
    abdeckten."""
    targets = {**FLOWER_TARGETS, "humidity": {"min": 55.0, "max": 65.0, "target": 60.0}}
    grow = await _tent(session, roles=(DeviceRole.HUMIDIFIER,), targets=targets)
    device_id = f"humidifier-{grow.number}"
    # WP-480-Nachbesserung: siehe Kommentar in
    # test_a_stale_rule_suggestion_is_superseded_once_the_rule_exists — ohne diese
    # Umstellung gäbe es seit WP-477 gar keinen Vorschlagskandidaten mehr, und die
    # Unterdrückung, die dieser Test belegen soll, würde nie geprüft.
    device = await session.get(Device, device_id)
    assert device is not None
    device.control_mode = ControlMode.ON_OFF
    await session.flush()
    session.add(
        Automation(
            grow_id=grow.id,
            name="Luftbefeuchter von Hand",
            trigger={"key": "humidity", "hysteresis": {"on_below": 55.0, "off_above": 60.0}},
            conditions={},
            action={"device": device_id, "power": True},
            constraints={},
            hysteresis={},
            enabled=True,
        )
    )
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)

    assert proposals == [], (
        "eine aktive Geräte-Regel für die Luftfeuchte haette den Vorschlag fuer "
        f"dasselbe Geraet ({device_id}) unterdruecken muessen"
    )


async def test_a_stale_rule_suggestion_is_superseded_once_the_rule_exists(
    session: AsyncSession,
) -> None:
    """WP-330, Variante A: eine gespeicherte, offene Regel-Vorschlags-Empfehlung wird beim
    nächsten Lauf zurückgezogen, sobald ihr Schlüssel nicht mehr unter den aktuellen
    Vorschlägen ist — hier, weil der Benutzer die fehlende Regel inzwischen von Hand
    angelegt hat."""
    targets = {**FLOWER_TARGETS, "humidity": {"min": 55.0, "max": 65.0, "target": 60.0}}
    grow = await _tent(session, roles=(DeviceRole.HUMIDIFIER,), targets=targets)
    device_id = f"humidifier-{grow.number}"
    # WP-480-Nachbesserung: seit WP-477 regelt ein **dimmbarer** (PERCENT) Be-/Entfeuchter
    # stufenlos per PID (`continuous`) — genau wie die Tagtemperatur klammert
    # `from_missing_rules` das bewusst aus (siehe FLOWER_TARGETS-Kommentar oben). Ohne diese
    # Umstellung auf ein An/Aus-Gerät gäbe es hier gar keinen Vorschlagskandidaten mehr, und
    # der Test prüfte nichts mehr von dem, was er verspricht (Variante A, WP-330).
    device = await session.get(Device, device_id)
    assert device is not None
    device.control_mode = ControlMode.ON_OFF
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    assert len(proposals) == 1
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    assert row.status is Status.NEW

    session.add(
        Automation(
            grow_id=grow.id,
            name="Luftbefeuchter von Hand",
            trigger={"key": "humidity", "hysteresis": {"on_below": 55.0, "off_above": 60.0}},
            conditions={},
            action={"device": device_id, "power": True},
            constraints={},
            hysteresis={},
            enabled=True,
        )
    )
    await session.flush()

    later = NOW + timedelta(minutes=5)
    proposals_after = await from_missing_rules(session, grow_id=grow.id, now=later)

    assert proposals_after == []
    # `assert row.status is Status.NEW` oben verengt den Typ für mypy; der Lauf ändert ihn.
    assert cast(Status, row.status) is Status.SUPERSEDED
    assert row.status_changed_at == later
    assert row.status_note is not None


async def test_a_rule_suggestion_that_is_still_needed_stays_open(session: AsyncSession) -> None:
    """Gegenprobe: ohne einen Grund zum Zurückziehen bleibt die Empfehlung `new` — die
    Entprellung (`record()`) und der neue Abgleich dürfen sich nicht gegenseitig stören."""
    grow = await _tent(session)
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    assert len(proposals) == 1
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)

    later = NOW + timedelta(minutes=5)
    proposals_again = await from_missing_rules(session, grow_id=grow.id, now=later)

    assert len(proposals_again) == 1
    assert row.status is Status.NEW


async def test_superseded_is_a_terminal_autopilot_only_status() -> None:
    """`superseded` verhält sich wie die anderen Endzustände (§55) und ist kein Knopf, den
    ein Mensch in der Oberfläche bekommt (WP-330)."""
    assert ALLOWED_TRANSITIONS[Status.SUPERSEDED] == frozenset()
    assert Status.SUPERSEDED not in user_transitions(Status.NEW)
    assert Status.SUPERSEDED in ALLOWED_TRANSITIONS[Status.NEW]


async def test_a_grow_without_a_phase_proposes_nothing(session: AsyncSession) -> None:
    await ensure_sensor_types(session)
    highest = await session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1, name="Ohne Phase", started_at=(NOW - timedelta(days=1)).date()
    )
    session.add(grow)
    await session.flush()
    session.add(
        Device(
            id="exhaust",
            grow_id=grow.id,
            name="exhaust",
            type="exhaust",
            role=DeviceRole.EXHAUST,
            driver_type="simulation",
            control_mode=ControlMode.PERCENT,
        )
    )
    await session.flush()

    assert await from_missing_rules(session, grow_id=grow.id, now=NOW) == []


async def test_executing_a_rule_suggestion_creates_a_disabled_automation(
    session: AsyncSession,
) -> None:
    grow = await _tent(session)
    await session.flush()

    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    change_status(row, target=Status.ACCEPTED, now=NOW)
    await session.flush()

    done = await execute(session, row=row, gateway=None, now=NOW, level=3)

    assert done.blocked_reason is None
    assert row.status is Status.EXECUTED
    automation = await session.scalar(
        select(Automation).where(Automation.grow_id == grow.id, Automation.name == row.title)
    )
    # Der Regelname kommt aus der Regel, nicht aus dem Empfehlungstitel — hier reicht der
    # Nachweis, dass genau eine, deaktivierte Automation entstanden ist.
    created = (await session.scalars(select(Automation).where(Automation.grow_id == grow.id))).all()
    assert len(created) == 1
    assert created[0].enabled is False
    assert automation is None or automation.enabled is False


async def test_a_rule_suggestion_is_never_touched_by_the_autopilot(session: AsyncSession) -> None:
    """`autopilot()` filtert auf `proposed_action` — eine Regel-Empfehlung hat keins."""
    from ai.recommendations import autopilot

    grow = await _tent(session, level=5)
    await session.flush()
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    await session.flush()

    result = await autopilot(
        session, grow_id=grow.id, gateway=None, now=NOW, level=5, safety_limits={}
    )

    assert row not in result.executed
    assert row.status is Status.NEW


async def test_an_accepted_rule_suggestion_is_not_proposed_again(session: AsyncSession) -> None:
    """WP-345: der gemeldete Fehler — eine noch nicht ausgeführte, aber bereits
    angenommene Empfehlung darf beim nächsten Zehn-Minuten-Lauf nicht ein zweites Mal
    entstehen. Die bisherige Unterdrückung zählte nur *aktive* Regeln und griff hier
    nicht."""
    grow = await _tent(session)
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    assert len(proposals) == 1
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    change_status(row, target=Status.ACCEPTED, now=NOW)
    await session.flush()

    later = NOW + timedelta(minutes=10)
    proposals_again = await from_missing_rules(session, grow_id=grow.id, now=later)

    assert proposals_again == []


async def test_an_executed_rule_suggestion_is_not_proposed_again(session: AsyncSession) -> None:
    """Derselbe Fehler, einen Schritt weiter: auch nach dem Ausführen bleibt die neu
    angelegte Regel deaktiviert (Absicht), zählt darum nicht als `covered_devices` — ohne
    diesen zweiten Filter schlug jeder folgende Lauf dieselbe Regel erneut vor, wurde
    erneut angenommen und legte eine weitere Automation an (vom Benutzer gemeldet: „fünf
    gleiche Regeln")."""
    grow = await _tent(session)
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    row = await record(session, grow_id=grow.id, proposal=proposals[0], now=NOW)
    change_status(row, target=Status.ACCEPTED, now=NOW)
    await session.flush()
    await execute(session, row=row, gateway=None, now=NOW, level=3)

    later = NOW + timedelta(minutes=10)
    proposals_again = await from_missing_rules(session, grow_id=grow.id, now=later)

    assert proposals_again == []


async def test_executing_the_same_rule_suggestion_twice_does_not_duplicate_the_automation(
    session: AsyncSession,
) -> None:
    """Zweite Verteidigungslinie, unabhängig von der Unterdrückung oben: selbst wenn zwei
    Empfehlungen mit demselben Schlüssel bis `accepted` kommen (Rennen zwischen zwei
    Läufen, oder Altbestand von vor diesem Fix), legt `execute()` nie eine zweite
    Automation für dasselbe Gerät/Ereignis an."""
    grow = await _tent(session)
    proposals = await from_missing_rules(session, grow_id=grow.id, now=NOW)
    proposal = proposals[0]
    row1 = await record(session, grow_id=grow.id, proposal=proposal, now=NOW)
    change_status(row1, target=Status.ACCEPTED, now=NOW)
    await session.flush()
    await execute(session, row=row1, gateway=None, now=NOW, level=3)

    assert proposal.rule is not None
    row2 = Recommendation(
        grow_id=grow.id,
        key=proposal.key,
        source=Source.RULE_SUGGESTION,
        title=proposal.title,
        observation=proposal.observation,
        reasoning=proposal.reasoning,
        expected_result=proposal.expected_result,
        risk=proposal.risk,
        confidence=proposal.confidence,
        relevant_data=proposal.relevant_data,
        proposed_rule=proposal.rule.model_dump(mode="json", exclude_none=True),
        status=Status.ACCEPTED,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    session.add(row2)
    await session.flush()

    await execute(session, row=row2, gateway=None, now=NOW, level=3)

    created = (await session.scalars(select(Automation).where(Automation.grow_id == grow.id))).all()
    assert len(created) == 1
    assert row2.status is Status.EXECUTED
    assert row2.status_note is not None and "bereits" in row2.status_note


# ── Justierbare Geräte (WP-335) ─────────────────────────────────────────────────

ADJUSTABLE_TARGETS: dict[str, object] = {
    "humidity": {"min": 55.0, "max": 65.0, "target": 60.0},
}


async def _zelt_mit_feuchte(
    session: AsyncSession,
    *,
    humidity: float,
    role: DeviceRole = DeviceRole.EXHAUST,
    control_mode: ControlMode = ControlMode.PERCENT,
    output: float = 0.0,
    targets: dict[str, object] | None = None,
    now: datetime = NOW,
    reading_age_s: float = 30.0,
    stale_after_s: int = 120,
) -> Grow:
    """Ein Zelt mit laufender Phase, einem Gerät einer Rolle und einem frischen
    Feuchtewert — die Grundlage für `from_adjustable_devices`."""
    verwendete_targets = targets if targets is not None else ADJUSTABLE_TARGETS
    grow = await _tent(session, roles=(role,), now=now, targets=verwendete_targets)
    device = await session.scalar(select(Device).where(Device.grow_id == grow.id))
    assert device is not None
    device.control_mode = control_mode
    state = await session.scalar(select(DeviceState).where(DeviceState.device_id == device.id))
    assert state is not None
    state.output = output
    state.power = output > 0.0
    session.add(
        Sensor(
            grow_id=grow.id,
            sensor_type_id="humidity",
            name="RH",
            external_key=f"{grow.number}-rh",
            last_value=humidity,
            last_seen_at=now - timedelta(seconds=reading_age_s),
            stale_after_s=stale_after_s,
        )
    )
    await session.flush()
    return grow


async def test_humidity_above_the_band_proposes_raising_the_exhaust(
    session: AsyncSession,
) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=70.0, role=DeviceRole.EXHAUST)

    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)

    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal.source is Source.ADJUSTABLE_DEVICE
    assert proposal.action is not None
    assert proposal.action.device_id == f"exhaust-{grow.number}"
    # 70.0 - 65.0 (Band-Obergrenze) = 5.0 Punkte Abweichung * 3.0 = 15.0 %-Schritt.
    assert proposal.action.output == pytest.approx(15.0)
    assert proposal.action.from_output == 0.0
    assert (
        proposal.action.quantity == "humidity"
    ), "WP-472: bestimmt, ob eine OutputHold daraus eine andere Messgrösse mitsperrt"
    for text in (
        proposal.title,
        proposal.observation,
        proposal.reasoning,
        proposal.expected_result,
        proposal.risk,
    ):
        assert "**" not in text, text


async def test_humidity_below_the_band_proposes_raising_the_humidifier(
    session: AsyncSession,
) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=50.0, role=DeviceRole.HUMIDIFIER)

    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)

    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal.action is not None
    assert proposal.action.device_id == f"humidifier-{grow.number}"
    # 55.0 (Band-Untergrenze) - 50.0 = 5.0 Punkte Abweichung * 3.0 = 15.0 %-Schritt.
    assert proposal.action.output == pytest.approx(15.0)


async def test_at_night_the_night_band_decides_not_the_raw_day_band(
    session: AsyncSession,
) -> None:
    """WP-374d: 52 % liegen unter dem Tagband (55–65), aber im Nachtband (45–60). Nachts
    ist das kein Anlass — der rohe Phasenwert würde hier fälschlich nachjustieren."""
    night = datetime(2026, 8, 20, 23, tzinfo=UTC)
    targets = {
        **ADJUSTABLE_TARGETS,
        "humidity_night": {"min": 45.0, "max": 60.0, "target": 52.0},
    }
    grow = await _zelt_mit_feuchte(
        session, humidity=52.0, role=DeviceRole.HUMIDIFIER, targets=targets, now=night
    )

    assert await from_adjustable_devices(session, grow_id=grow.id, now=night) == []

    # Am Tag gilt dasselbe Zelt mit dem Tagband: derselbe Wert ist zu trocken.
    day = datetime(2026, 8, 20, 12, tzinfo=UTC)
    sensor = await session.scalar(select(Sensor).where(Sensor.grow_id == grow.id))
    assert sensor is not None
    sensor.last_seen_at = day - timedelta(seconds=30)
    await session.flush()
    assert len(await from_adjustable_devices(session, grow_id=grow.id, now=day)) == 1


async def test_a_ramp_moves_the_target_used_for_the_adjustment_step(
    session: AsyncSession,
) -> None:
    """Nur `target` wandert mit der Rampe, `min`/`max` bleiben — die Rampe darf aber nie
    einen anderen Bereich ergeben als den, den Alarme und Score sehen."""
    from grow.models import GrowPhase

    grow = await _zelt_mit_feuchte(session, humidity=70.0, role=DeviceRole.EXHAUST)
    phase = await session.scalar(select(GrowPhase).where(GrowPhase.grow_id == grow.id))
    assert phase is not None
    phase.ramps = {"humidity": [{"day": 0, "value": 60.0}, {"day": 20, "value": 58.0}]}
    await session.flush()

    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)

    # Band-Obergrenze bleibt 65 %: 70 - 65 = 5 Punkte * 3.0 = 15 %.
    assert proposals and proposals[0].action is not None
    assert proposals[0].action.output == pytest.approx(15.0)


async def test_humidity_inside_the_band_is_no_reason(session: AsyncSession) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=60.0)
    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)
    assert proposals == []


async def test_an_on_off_only_device_is_not_a_candidate(session: AsyncSession) -> None:
    """Kernanforderung aus WP-335: nur wirklich justierbare Geräte kommen infrage."""
    grow = await _zelt_mit_feuchte(
        session, humidity=70.0, role=DeviceRole.EXHAUST, control_mode=ControlMode.ON_OFF
    )
    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)
    assert proposals == []


async def test_a_device_already_at_its_limit_is_a_hint_without_an_action(
    session: AsyncSession,
) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=70.0, output=100.0)
    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)
    assert len(proposals) == 1
    assert proposals[0].action is None


async def test_a_stale_reading_proposes_nothing(session: AsyncSession) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=70.0, reading_age_s=999.0, stale_after_s=120)
    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)
    assert proposals == []


async def test_without_a_target_range_nothing_is_proposed(session: AsyncSession) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=90.0, targets={})
    proposals = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)
    assert proposals == []


async def test_a_larger_deviation_means_a_larger_step_and_more_confidence(
    session: AsyncSession,
) -> None:
    knapp = await _zelt_mit_feuchte(session, humidity=66.0)
    weit = await _zelt_mit_feuchte(session, humidity=80.0)

    [nah] = await from_adjustable_devices(session, grow_id=knapp.id, now=NOW)
    [fern] = await from_adjustable_devices(session, grow_id=weit.id, now=NOW)

    assert nah.action is not None
    assert fern.action is not None
    assert fern.action.output > nah.action.output
    assert fern.confidence > nah.confidence


async def test_the_step_is_clamped_to_the_device_limits(session: AsyncSession) -> None:
    """Eine sehr grosse Abweichung darf das Gerät nicht über sein erlaubtes Maximum
    heben (`Device.clamp`, dieselbe Grenze wie bei jeder anderen Aktion)."""
    # 95.0 - 65.0 = 30.0 Punkte Abweichung -> Schritt bereits an STEP_MAX_PERCENT (30.0)
    # gedeckelt. Das enge Gerätelimit (20.0) muss trotzdem gewinnen.
    grow = await _zelt_mit_feuchte(session, humidity=95.0)
    device = await session.scalar(select(Device).where(Device.grow_id == grow.id))
    assert device is not None
    device.max_output = 20.0
    await session.flush()

    [proposal] = await from_adjustable_devices(session, grow_id=grow.id, now=NOW)
    assert proposal.action is not None
    assert proposal.action.output == 20.0


async def test_generate_includes_adjustable_device_proposals(session: AsyncSession) -> None:
    grow = await _zelt_mit_feuchte(session, humidity=70.0)
    created = await generate(session, grow_id=grow.id, now=NOW)
    assert any(row.source is Source.ADJUSTABLE_DEVICE for row in created)
