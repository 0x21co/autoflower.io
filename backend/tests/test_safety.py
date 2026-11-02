"""Safety Policy Engine (Spec §34, §35, §3).

Reine Prüfung ohne Datenbank und ohne Hardware: die Policy ist so geschnitten, dass ein
Test den Zustand hinbaut und das Urteil prüft.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from automation.safety import (
    ALLOWED_ACTORS_BY_LEVEL,
    Actor,
    ActuationRequest,
    DeviceRange,
    EmergencyHold,
    SafetyContext,
    SafetyLimits,
    SafetyPolicy,
    Verdict,
    fail_safe_outputs,
)

NOW = datetime(2026, 8, 1, 19, 0, tzinfo=UTC)


def _request(
    output: float = 70.0,
    actor: Actor = Actor.AUTOMATION,
    device_id: str = "exhaust-main",
    duration_s: int | None = None,
    reads_measurements: bool = True,
) -> ActuationRequest:
    return ActuationRequest(
        device_id=device_id,
        output=output,
        actor=actor,
        reason="Test",
        duration_s=duration_s,
        reads_measurements=reads_measurements,
    )


def _context(**overrides: object) -> SafetyContext:
    base: dict[str, object] = {
        "now": NOW,
        "autonomy_level": 1,
        "current_output": 40.0,
        "device_type": "exhaust",
        "newest_measurement_at": NOW - timedelta(seconds=5),
    }
    return SafetyContext(**(base | overrides))  # type: ignore[arg-type]


# ── Progressive Autonomy (Spec §3) ──────────────────────────────────────────────


def test_level_zero_allows_no_automation() -> None:
    """Spec §3, Level 0: "Keine Steuerung"."""
    policy = SafetyPolicy(SafetyLimits())
    decision = policy.check(_request(actor=Actor.AUTOMATION), _context(autonomy_level=0))
    assert decision.verdict is Verdict.BLOCK
    assert decision.constraint == "autonomy_level"


def test_level_zero_still_allows_a_person() -> None:
    """Monitoring heisst nicht, dass der Mensch nichts mehr darf."""
    policy = SafetyPolicy(SafetyLimits())
    decision = policy.check(_request(actor=Actor.USER), _context(autonomy_level=0))
    assert decision.verdict is Verdict.ALLOW


def test_ai_may_not_act_below_level_four() -> None:
    """Auf 1 bis 3 schlägt die AI nur vor; ausgeführt wird nach Zustimmung."""
    policy = SafetyPolicy(SafetyLimits())
    for level in (1, 2, 3):
        decision = policy.check(_request(actor=Actor.AI), _context(autonomy_level=level))
        assert decision.verdict is Verdict.BLOCK, level
        assert "ai" in (decision.detail or "")


def test_ai_may_act_from_level_four() -> None:
    policy = SafetyPolicy(SafetyLimits())
    for level in (4, 5):
        decision = policy.check(_request(actor=Actor.AI), _context(autonomy_level=level))
        assert decision.verdict is Verdict.ALLOW, level


def test_fail_safe_is_always_allowed() -> None:
    """Das Fail-Safe darf sich nicht abschalten lassen (Spec §36)."""
    policy = SafetyPolicy(SafetyLimits())
    for level in range(6):
        decision = policy.check(_request(actor=Actor.SYSTEM), _context(autonomy_level=level))
        assert decision.verdict is Verdict.ALLOW, level


def test_out_of_range_levels_are_clamped() -> None:
    """Ein fehlerhafter Wert in der Datenbank darf nicht zu "alles erlaubt" führen."""
    policy = SafetyPolicy(SafetyLimits())
    assert (
        policy.check(_request(actor=Actor.AI), _context(autonomy_level=-3)).verdict is Verdict.BLOCK
    )
    assert (
        policy.check(_request(actor=Actor.AI), _context(autonomy_level=99)).verdict is Verdict.ALLOW
    )


def test_every_level_is_defined() -> None:
    assert set(ALLOWED_ACTORS_BY_LEVEL) == set(range(6))


# ── Ausgangsgrenzen (Spec §34) ──────────────────────────────────────────────────


def test_the_example_from_the_specification() -> None:
    """Spec §34: AI fordert Licht 100 %, erlaubt sind 85 % — Ergebnis: begrenzt."""
    policy = SafetyPolicy(SafetyLimits(max_device_output=85.0))
    decision = policy.check(
        _request(output=100.0, actor=Actor.AI, device_id="light-main"),
        _context(autonomy_level=4, device_type="light"),
    )
    assert decision.verdict is Verdict.CLAMP
    assert decision.output == 85.0
    assert decision.constraint == "max_device_output"
    assert "85" in decision.describe()


def test_device_range_from_the_specification() -> None:
    """Spec §3, Level 4: Exhaust 30–75 %, Humidifier 0–40 %, Light 60–100 %."""
    policy = SafetyPolicy(
        SafetyLimits(
            device_ranges={
                "exhaust-main": DeviceRange(minimum=30.0, maximum=75.0),
                "humidifier-main": DeviceRange(minimum=0.0, maximum=40.0),
            }
        )
    )
    high = policy.check(_request(output=90.0), _context())
    assert high.output == 75.0
    assert high.constraint == "device_ranges"

    low = policy.check(_request(output=10.0), _context())
    assert low.output == 30.0

    humid = policy.check(
        _request(output=80.0, device_id="humidifier-main"),
        _context(device_type="humidifier"),
    )
    assert humid.output == 40.0


def test_switching_off_is_not_raised_to_the_minimum() -> None:
    """Die Untergrenze gilt für den Betrieb, nicht für das Ausschalten."""
    policy = SafetyPolicy(SafetyLimits(device_ranges={"exhaust-main": DeviceRange(minimum=30.0)}))
    decision = policy.check(_request(output=0.0), _context())
    assert decision.output == 0.0
    assert decision.verdict is Verdict.ALLOW


def test_within_the_range_nothing_changes() -> None:
    policy = SafetyPolicy(
        SafetyLimits(device_ranges={"exhaust-main": DeviceRange(minimum=30.0, maximum=75.0)})
    )
    decision = policy.check(_request(output=60.0), _context())
    assert decision.verdict is Verdict.ALLOW
    assert decision.output == 60.0
    assert decision.constraint is None


def test_global_cap_and_device_range_are_combined() -> None:
    policy = SafetyPolicy(
        SafetyLimits(
            max_device_output=60.0,
            device_ranges={"exhaust-main": DeviceRange(minimum=30.0, maximum=90.0)},
        )
    )
    assert policy.check(_request(output=90.0), _context()).output == 60.0


def test_inverted_device_range_is_refused() -> None:
    with pytest.raises(ValueError, match="minimum"):
        DeviceRange(minimum=80.0, maximum=20.0)


# ── Blindflug (Spec §35) ────────────────────────────────────────────────────────


def test_stale_sensors_block_automation() -> None:
    """Wer nichts sieht, soll nicht steuern."""
    policy = SafetyPolicy(SafetyLimits(sensor_stale_timeout_s=60))
    decision = policy.check(
        _request(actor=Actor.AUTOMATION),
        _context(newest_measurement_at=NOW - timedelta(minutes=5)),
    )
    assert decision.verdict is Verdict.BLOCK
    assert decision.constraint == "sensor_stale_timeout_s"


def test_stale_sensors_do_not_block_a_person() -> None:
    """Ein Mensch sieht die Pflanze, eine Regel sieht nur Zahlen — und die fehlen."""
    policy = SafetyPolicy(SafetyLimits(sensor_stale_timeout_s=60))
    decision = policy.check(
        _request(actor=Actor.USER),
        _context(newest_measurement_at=NOW - timedelta(minutes=5)),
    )
    assert decision.verdict is Verdict.ALLOW


def test_missing_measurements_block_automation() -> None:
    policy = SafetyPolicy(SafetyLimits(sensor_stale_timeout_s=60))
    decision = policy.check(_request(), _context(newest_measurement_at=None))
    assert decision.verdict is Verdict.BLOCK
    assert "keine Messwerte" in (decision.detail or "")


def test_a_request_that_reads_no_measurement_is_not_blind() -> None:
    """Der Lichtplan hängt an der Uhr, nicht an einem Sensor (Spec §12).

    Ihn wegen eines stillen Temperaturfühlers zu blocken hiesse, die Pflanze ins
    Dunkel zu stellen — der Schaden wäre größer als das Risiko, gegen das die Sperre
    schützt.
    """
    policy = SafetyPolicy(SafetyLimits(sensor_stale_timeout_s=60))
    decision = policy.check(
        _request(reads_measurements=False),
        _context(newest_measurement_at=None),
    )
    assert decision.verdict is Verdict.ALLOW


def test_the_exemption_only_lifts_the_blind_flight_rule() -> None:
    """Alle anderen Grenzen gelten unverändert — sonst wäre die Ausnahme ein
    Schlupfloch."""
    policy = SafetyPolicy(SafetyLimits(sensor_stale_timeout_s=60, max_device_output=85.0))
    decision = policy.check(
        _request(output=100.0, reads_measurements=False),
        _context(newest_measurement_at=None),
    )
    assert decision.verdict is Verdict.CLAMP
    assert decision.output == 85.0


def test_fresh_sensors_pass() -> None:
    policy = SafetyPolicy(SafetyLimits(sensor_stale_timeout_s=60))
    assert policy.check(_request(), _context()).verdict is Verdict.ALLOW


def test_without_a_configured_timeout_nothing_blocks() -> None:
    """Eine nicht gesetzte Grenze wird nicht geprüft — statt einen erfundenen
    Vorgabewert zu erzwingen."""
    policy = SafetyPolicy(SafetyLimits())
    decision = policy.check(_request(), _context(newest_measurement_at=None))
    assert decision.verdict is Verdict.ALLOW


# ── Schaltsperre (Spec §35) ─────────────────────────────────────────────────────


def test_minimum_switch_interval_blocks_a_quick_toggle() -> None:
    policy = SafetyPolicy(SafetyLimits(min_switch_interval_s=300))
    decision = policy.check(
        _request(output=0.0),
        _context(current_output=60.0, last_changed_at=NOW - timedelta(seconds=100)),
    )
    assert decision.verdict is Verdict.BLOCK
    assert decision.constraint == "min_switch_interval_s"
    assert "300" in (decision.detail or "")


def test_a_change_of_output_is_not_a_switch() -> None:
    """40 % auf 45 % kostet keine Lebensdauer, aus auf an schon."""
    policy = SafetyPolicy(SafetyLimits(min_switch_interval_s=300))
    decision = policy.check(
        _request(output=45.0),
        _context(current_output=40.0, last_changed_at=NOW - timedelta(seconds=10)),
    )
    assert decision.verdict is Verdict.ALLOW


def test_the_larger_of_the_two_intervals_applies() -> None:
    """`Device.min_switch_interval_s` gilt zusätzlich zur globalen Vorgabe."""
    policy = SafetyPolicy(SafetyLimits(min_switch_interval_s=60))
    decision = policy.check(
        _request(output=0.0),
        _context(
            current_output=60.0,
            device_min_switch_interval_s=600,
            last_changed_at=NOW - timedelta(seconds=120),
        ),
    )
    assert decision.verdict is Verdict.BLOCK
    assert "600" in (decision.detail or "")


def test_the_fail_safe_is_not_held_off_by_the_switch_interval() -> None:
    """**Ein Relais ist ersetzbar, ein Zelt bei 40 °C nicht.**

    Die Schaltsperre schützt die Lebensdauer eines Geräts. Das Fail-Safe (§36) schützt den
    Grow und darf sich nicht abschalten lassen. Bis zum Code-Review lehnte ein Gerät, das
    gerade erst geschaltet hatte, den Notlauf für die volle Sperrzeit ab.
    """
    policy = SafetyPolicy(SafetyLimits(min_switch_interval_s=300))
    decision = policy.check(
        _request(output=70.0, actor=Actor.SYSTEM),
        _context(current_output=0.0, last_changed_at=NOW - timedelta(seconds=10)),
    )
    assert decision.verdict is Verdict.ALLOW
    assert decision.output == 70.0


def test_switch_interval_expires() -> None:
    policy = SafetyPolicy(SafetyLimits(min_switch_interval_s=300))
    decision = policy.check(
        _request(output=0.0),
        _context(current_output=60.0, last_changed_at=NOW - timedelta(seconds=400)),
    )
    assert decision.verdict is Verdict.ALLOW


# ── Laufzeit (Spec §35) ─────────────────────────────────────────────────────────


def test_pump_runtime_forces_a_shutdown() -> None:
    """Schutz gegen den überlaufenden Topf, wenn eine Regel klemmt."""
    policy = SafetyPolicy(SafetyLimits(max_pump_runtime_s=120))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump"),
        _context(
            device_type="irrigation",
            current_output=100.0,
            running_since=NOW - timedelta(seconds=300),
        ),
    )
    # **`CLAMP` auf 0, nicht `BLOCK` (WP-079a).** Der Name dieses Tests stimmte schon immer,
    # die Behauptung darunter nicht: `BLOCK` heisst im Gateway *nichts tun*, der Treiber wird
    # nicht gerufen — die Pumpe lief also weiter. Erst `CLAMP` auf 0 schaltet sie wirklich ab.
    assert decision.verdict is Verdict.CLAMP
    assert decision.output == 0.0
    assert decision.allowed, "sonst ruft das Gateway den Treiber nicht und nichts geht aus"
    assert decision.constraint == "max_pump_runtime_s"


def test_pump_runtime_does_not_apply_to_a_fan() -> None:
    policy = SafetyPolicy(SafetyLimits(max_pump_runtime_s=120))
    decision = policy.check(
        _request(output=70.0),
        _context(device_type="exhaust", running_since=NOW - timedelta(hours=8)),
    )
    assert decision.verdict is Verdict.ALLOW


def test_device_runtime_limit_applies_to_any_device() -> None:
    policy = SafetyPolicy(SafetyLimits())
    decision = policy.check(
        _request(output=70.0),
        _context(device_max_runtime_s=60, running_since=NOW - timedelta(seconds=120)),
    )
    assert decision.verdict is Verdict.CLAMP
    assert decision.output == 0.0
    assert decision.constraint == "max_runtime_s"


def test_switching_off_is_never_held_up_by_the_runtime_limit() -> None:
    # Sonst haette die Grenze das Abschalten verhindert, das sie selbst verlangt — und der
    # Waechter aus WP-079a haette gegen eine Wand gearbeitet.
    policy = SafetyPolicy(SafetyLimits(max_pump_runtime_s=120))
    decision = policy.check(
        _request(output=0.0, device_id="irrigation-pump"),
        _context(
            device_type="irrigation",
            current_output=100.0,
            running_since=NOW - timedelta(seconds=300),
        ),
    )
    assert decision.verdict is Verdict.ALLOW
    assert decision.output == 0.0


def test_the_overrun_is_a_property_of_the_state_not_of_a_wish() -> None:
    # Der Waechter fragt ohne Schaltwunsch — er will wissen, ob dieses Geraet zu lange laeuft.
    policy = SafetyPolicy(SafetyLimits(max_pump_runtime_s=120))
    laeuft_zu_lange = _context(
        device_type="irrigation",
        current_output=100.0,
        running_since=NOW - timedelta(seconds=300),
    )
    overrun = policy.runtime_overrun(laeuft_zu_lange)
    assert overrun is not None
    assert overrun.constraint == "max_pump_runtime_s"
    assert overrun.allowed_s == 120
    assert overrun.running_for == pytest.approx(300.0)

    # Ein Geraet, das gar nicht laeuft, hat keine Laufzeit.
    assert policy.runtime_overrun(_context(device_type="irrigation")) is None


def test_the_stricter_runtime_limit_wins() -> None:
    policy = SafetyPolicy(SafetyLimits(max_pump_runtime_s=600))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump"),
        _context(
            device_type="irrigation",
            device_max_runtime_s=60,
            running_since=NOW - timedelta(seconds=120),
        ),
    )
    assert decision.constraint == "max_runtime_s"


def test_switching_off_is_never_blocked_by_a_runtime_limit() -> None:
    policy = SafetyPolicy(SafetyLimits(max_pump_runtime_s=60))
    decision = policy.check(
        _request(output=0.0, device_id="irrigation-pump"),
        _context(
            device_type="irrigation",
            current_output=100.0,
            running_since=NOW - timedelta(seconds=300),
        ),
    )
    assert decision.verdict is Verdict.ALLOW


# ── Wasser (Spec §35) ───────────────────────────────────────────────────────────


def test_daily_watering_limit_blocks() -> None:
    policy = SafetyPolicy(SafetyLimits(max_daily_watering_ml=2000.0))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump"),
        _context(device_type="irrigation", flow_ml_h=3000.0, watering_today_ml=2100.0),
    )
    assert decision.verdict is Verdict.BLOCK
    assert decision.constraint == "max_daily_watering_ml"
    assert "2100" in (decision.detail or "")


def test_per_event_watering_limit_blocks() -> None:
    policy = SafetyPolicy(SafetyLimits(max_watering_ml=1000.0))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump", duration_s=1800),
        _context(device_type="irrigation", flow_ml_h=3000.0),
    )
    # 3000 ml/h über 30 Minuten sind 1500 ml.
    assert decision.verdict is Verdict.BLOCK
    assert "1500" in (decision.detail or "")


def test_a_watering_within_the_limit_passes() -> None:
    policy = SafetyPolicy(SafetyLimits(max_watering_ml=2000.0, max_daily_watering_ml=5000.0))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump", duration_s=1200),
        _context(device_type="irrigation", flow_ml_h=3000.0, watering_today_ml=1000.0),
    )
    assert decision.verdict is Verdict.ALLOW


def test_an_unmeasurable_water_limit_is_reported_as_unchecked() -> None:
    """Eine ungeprüfte Grenze ist keine Grenze — das muss sichtbar sein, statt
    Sicherheit vorzutäuschen."""
    policy = SafetyPolicy(SafetyLimits(max_daily_watering_ml=2000.0))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump"),
        _context(device_type="irrigation", flow_ml_h=None),
    )
    assert decision.verdict is Verdict.ALLOW
    assert any("max_daily_watering_ml" in item for item in decision.unchecked)


def test_watering_without_a_duration_is_reported_as_unchecked() -> None:
    policy = SafetyPolicy(SafetyLimits(max_watering_ml=1000.0))
    decision = policy.check(
        _request(output=100.0, device_id="irrigation-pump"),
        _context(device_type="irrigation", flow_ml_h=3000.0),
    )
    assert any("Aktion ohne Dauer" in item for item in decision.unchecked)


# ── Umgebungsgrenzen und Notfall-Halten (Spec §35, §36) ─────────────────────────


def test_environment_breach_is_reported() -> None:
    policy = SafetyPolicy(SafetyLimits(max_temperature=30.0))
    breach = policy.environment_breach(_context(temperature=31.4))
    assert breach is not None
    assert "31.4" in breach
    assert "30" in breach


def test_no_breach_within_the_limits() -> None:
    policy = SafetyPolicy(SafetyLimits(max_temperature=30.0, max_humidity=70.0))
    assert policy.environment_breach(_context(temperature=25.0, humidity=55.0)) is None


def test_a_breach_holds_the_named_device_up() -> None:
    """Statt aus dem Gerätetyp zu erraten, welches Gerät kühlt, steht es in der
    Konfiguration."""
    policy = SafetyPolicy(
        SafetyLimits(
            max_temperature=30.0,
            emergency=EmergencyHold(hold_at_least={"exhaust-main": 70.0}),
        )
    )
    decision = policy.check(_request(output=20.0), _context(temperature=31.4))
    assert decision.verdict is Verdict.CLAMP
    assert decision.output == 70.0
    assert decision.constraint == "emergency"
    assert "31.4" in (decision.detail or "")


def test_the_hold_beats_the_allowed_range() -> None:
    """Eine überschrittene Temperaturgrenze ist wichtiger als ein
    Optimierungsfenster."""
    policy = SafetyPolicy(
        SafetyLimits(
            max_temperature=30.0,
            device_ranges={"exhaust-main": DeviceRange(maximum=50.0)},
            emergency=EmergencyHold(hold_at_least={"exhaust-main": 80.0}),
        )
    )
    decision = policy.check(_request(output=40.0), _context(temperature=31.4))
    assert decision.output == 80.0


def test_the_hold_only_applies_during_a_breach() -> None:
    policy = SafetyPolicy(
        SafetyLimits(
            max_temperature=30.0,
            emergency=EmergencyHold(hold_at_least={"exhaust-main": 70.0}),
        )
    )
    decision = policy.check(_request(output=20.0), _context(temperature=25.0))
    assert decision.verdict is Verdict.ALLOW
    assert decision.output == 20.0


def test_the_hold_does_not_apply_to_other_devices() -> None:
    policy = SafetyPolicy(
        SafetyLimits(
            max_temperature=30.0,
            emergency=EmergencyHold(hold_at_least={"exhaust-main": 70.0}),
        )
    )
    decision = policy.check(
        _request(output=20.0, device_id="humidifier-main"),
        _context(temperature=31.4, device_type="humidifier"),
    )
    assert decision.output == 20.0


def test_minimum_temperature_also_counts_as_a_breach() -> None:
    policy = SafetyPolicy(SafetyLimits(min_temperature=15.0))
    breach = policy.environment_breach(_context(temperature=12.0))
    assert breach is not None
    assert "unter" in breach


# ── Fail-Safe (Spec §36) ────────────────────────────────────────────────────────


def test_fail_safe_uses_the_emergency_holds() -> None:
    """Was bei einer überschrittenen Grenze gelten muss, ist auch dann richtig, wenn
    der Hub nichts mehr weiss."""
    limits = SafetyLimits(
        emergency=EmergencyHold(hold_at_least={"exhaust-main": 50.0, "circulation-main": 50.0})
    )
    assert fail_safe_outputs(limits) == {"exhaust-main": 50.0, "circulation-main": 50.0}


def test_without_configuration_there_is_no_fail_safe_state() -> None:
    """Der Hub soll nicht raten."""
    assert fail_safe_outputs(SafetyLimits()) == {}


# ── Konfiguration ───────────────────────────────────────────────────────────────


def test_limits_are_read_from_json() -> None:
    policy = SafetyPolicy.from_json(
        {
            "max_temperature": 30.0,
            "max_device_output": 85.0,
            "device_ranges": {"exhaust-main": {"minimum": 30, "maximum": 75}},
            "emergency": {"hold_at_least": {"exhaust-main": 70}},
        }
    )
    assert policy.limits.max_temperature == 30.0
    assert policy.limits.range_for("exhaust-main").maximum == 75.0


def test_empty_configuration_means_no_limits() -> None:
    policy = SafetyPolicy.from_json(None)
    assert policy.check(_request(output=100.0), _context()).verdict is Verdict.ALLOW


def test_an_unreadable_configuration_raises() -> None:
    """Stillschweigend zu "keine Grenzen" zu werden, wäre die gefährlichste
    mögliche Auslegung."""
    with pytest.raises(ValueError, match="quatsch"):
        SafetyPolicy.from_json({"quatsch": 1})


def test_decision_describes_itself() -> None:
    policy = SafetyPolicy(SafetyLimits(max_device_output=85.0))
    clamped = policy.check(_request(output=100.0), _context())
    assert "begrenzt auf 85" in clamped.describe()

    blocked = policy.check(_request(actor=Actor.AI), _context(autonomy_level=0))
    assert blocked.describe().startswith("blockiert")
    assert policy.check(_request(output=50.0), _context()).describe() == "erlaubt"


# ── WP-539: Flattern eines Befeuchters in Stufen ────────────────────────────────


def _flatterlauf(device_min_switch_interval_s: int) -> int:
    """Befeuchter-Regler (Vorgaben der Synthese) gegen eine Feuchte, die ±0,8 Punkte um die
    Bandkante wackelt; Ausgang auf 10-%-Stufen gerundet, Safety Policy dazwischen. Zählt die
    **Ein/Aus-Wechsel** in drei Stunden (der Fall vom 22.09.–02.10.: Minutentakt 0 ↔ 10 %)."""
    from automation.pid import Direction, PidConfig, PidState, step

    config = PidConfig(
        direction=Direction.DIRECT,
        kp=5.0,
        ki=0.1,
        deadband=2.0,
        tolerance=3.0,
        maximum=60.0,
    )
    policy = SafetyPolicy(SafetyLimits())
    state, output, last_change = PidState(), 0.0, None
    wechsel = 0
    for minute in range(180):
        humidity = 64.0 + (0.8 if minute % 2 else -0.8)
        result = step(config, state, measurement=humidity, target=67.0, dt_s=60.0, applied=output)
        state = result.state
        wanted = round((result.output or 0.0) / 10.0) * 10.0
        if abs(wanted - output) < 5.0:
            continue
        now = NOW + timedelta(minutes=minute)
        decision = policy.check(
            _request(output=wanted),
            _context(
                now=now,
                current_output=output,
                device_min_switch_interval_s=device_min_switch_interval_s,
                last_changed_at=last_change,
            ),
        )
        if decision.verdict is not Verdict.ALLOW:
            continue
        if (output > 0.0) != (wanted > 0.0):
            wechsel += 1
        output, last_change = wanted, now
    return wechsel


def test_a_stepped_humidifier_flutters_without_a_switch_interval() -> None:
    assert _flatterlauf(0) >= 20


def test_the_switch_interval_calms_a_stepped_humidifier() -> None:
    mit = _flatterlauf(600)
    assert mit <= 18, "höchstens ein Wechsel je 10 min, also 18 in drei Stunden"
    assert mit < _flatterlauf(0) / 3
