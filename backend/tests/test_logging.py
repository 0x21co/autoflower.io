"""Logging: Korrelations-ID und Redaktion sensibler Werte."""

from __future__ import annotations

import json
import logging

import pytest

from core.logging import (
    REDACTED,
    configure_logging,
    get_correlation_id,
    get_logger,
    redact,
    redact_text,
    set_correlation_id,
)


def test_correlation_id_roundtrip() -> None:
    set_correlation_id("xyz")
    assert get_correlation_id() == "xyz"
    set_correlation_id(None)
    assert get_correlation_id() is None


def test_redact_hides_sensitive_keys() -> None:
    """Keine Passwörter oder Tokens im Log (Spec §58)."""
    result = redact({"user": "tom", "password": "hunter2", "api_key": "k"})
    assert result == {"user": "tom", "password": REDACTED, "api_key": REDACTED}


def test_redact_is_recursive() -> None:
    result = redact({"mqtt": {"host": "mqtt", "password": "geheim"}})
    assert result["mqtt"]["password"] == REDACTED
    assert result["mqtt"]["host"] == "mqtt"


def test_redact_is_case_insensitive() -> None:
    assert redact({"Authorization": "Bearer x"})["Authorization"] == REDACTED


def test_json_logging_emits_parseable_lines(capsys) -> None:  # type: ignore[no-untyped-def]
    configure_logging(level="INFO", fmt="json")
    set_correlation_id("corr-1")
    logging.getLogger("test").info("hallo", extra={"device": "exhaust-main"})

    line = capsys.readouterr().out.strip().splitlines()[-1]
    record = json.loads(line)
    assert record["message"] == "hallo"
    assert record["correlation_id"] == "corr-1"
    assert record["device"] == "exhaust-main"
    set_correlation_id(None)


def test_json_logging_redacts_extra_fields(capsys) -> None:  # type: ignore[no-untyped-def]
    configure_logging(level="INFO", fmt="json")
    logging.getLogger("test").info("login", extra={"token": "supersecret"})

    record = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert record["token"] == REDACTED


def test_configure_logging_is_idempotent() -> None:
    configure_logging(level="INFO", fmt="text")
    configure_logging(level="INFO", fmt="text")
    assert len(logging.getLogger().handlers) == 1


def test_safe_extra_renames_reserved_field_names() -> None:
    """`extra={"module": ...}` lässt `logger.info()` sonst mit KeyError scheitern —
    und zwar erst zur Laufzeit an der Logstelle."""
    from core.logging import safe_extra

    result = safe_extra(module="drivers.mqtt", device="exhaust-main")
    assert result == {"ctx_module": "drivers.mqtt", "device": "exhaust-main"}


def test_safe_extra_also_redacts() -> None:
    from core.logging import safe_extra

    assert safe_extra(token="geheim")["token"] == REDACTED


def test_reserved_fields_are_actually_reserved() -> None:
    """Sicherung gegen ein Auseinanderlaufen der Liste und der Python-Version.

    Geprüft am **unveränderten** `logging.Logger`: seit WP-033b fängt der Logger dieses
    Projekts reservierte Namen ab (`_SafeLogger`), und ein Test gegen ihn würde nur noch den
    Riegel prüfen, nicht mehr die Liste. Gefragt ist hier aber, ob Python diese Namen
    tatsächlich belegt — sonst schleppt die Liste irgendwann Einträge mit, die es nicht mehr
    gibt, oder es fehlt einer, den eine neue Python-Version dazugenommen hat.
    """
    from core.logging import RESERVED_LOG_FIELDS

    plain = logging.Logger("test.plain")
    for field in RESERVED_LOG_FIELDS:
        with pytest.raises(KeyError):
            plain.makeRecord("test.plain", logging.INFO, "f", 1, "x", (), None, extra={field: "y"})


def test_safe_extra_renames_reserved_fields(capsys) -> None:  # type: ignore[no-untyped-def]
    """`safe_extra` bleibt gültig — es benennt ausdrücklich um, statt sich auf den Riegel im
    Logger zu verlassen. Beides zu haben ist kein Widerspruch: der Riegel rettet den
    Vergesslichen, `safe_extra` macht die Absicht sichtbar."""
    from core.logging import RESERVED_LOG_FIELDS, safe_extra

    configure_logging(level="INFO", fmt="text")
    for field in RESERVED_LOG_FIELDS:
        prepared = safe_extra(**{field: "y"})
        assert field not in prepared
        assert prepared[f"ctx_{field}"] == "y"
        logging.getLogger("test").info("x", extra=prepared)
    capsys.readouterr()


# ── Redaktion, verschärft (WP-038a, Spec §58) ───────────────────────────────────
#
# Vorher wurde nur die **oberste Ebene** geprüft und nur auf **Gleichheit** des Namens.
# Damit ging `node_token` durch, und `extra={"config": {"token": …}}` auch — und genau
# so wird eine Treiberkonfiguration geloggt.


def test_a_name_containing_a_sensitive_word_is_redacted() -> None:
    """`node_token`, `mqtt_password`, `access_token` — Namen, die genau so entstehen,
    wenn jemand ein Feld benennt."""
    result = redact({"node_token": "geheim", "mqtt_password": "p", "access_token": "a"})
    assert set(result.values()) == {REDACTED}


def test_a_harmless_key_stays_readable() -> None:
    """Ein generisches `key` steht absichtlich nicht in der Liste: es käme in
    `zone_key`, `external_key` und `grow_key` vor und würde die Fehlersuche behindern,
    ohne etwas zu schützen."""
    result = redact({"zone_key": "canopy", "external_key": "temperature", "grow_key": "9004"})
    assert result == {"zone_key": "canopy", "external_key": "temperature", "grow_key": "9004"}


def test_nested_dicts_are_redacted() -> None:
    result = redact({"config": {"host": "mqtt", "password": "p"}})
    assert result == {"config": {"host": "mqtt", "password": REDACTED}}


def test_lists_of_dicts_are_redacted() -> None:
    """Eine Geräteliste mit Treiberkonfigurationen ist genau die Form, in der
    Zugangsdaten auftauchen."""
    result = redact({"devices": [{"id": "a", "token": "t"}, {"id": "b", "token": "u"}]})
    assert result == {"devices": [{"id": "a", "token": REDACTED}, {"id": "b", "token": REDACTED}]}


def test_a_url_with_a_path_loses_the_path() -> None:
    """Bei einem Slack- oder Discord-Webhook **ist der Pfad das Geheimnis**. Schema und
    Host bleiben: „welcher Kanal" ist die Information, die man braucht."""
    text = "Client error '404 Not Found' for url 'https://hooks.slack.com/services/T0/B1/xyz'"
    result = redact_text(text)
    assert "xyz" not in result
    assert "hooks.slack.com" in result
    assert REDACTED in result


def test_a_url_with_credentials_loses_them() -> None:
    assert "geheim" not in redact_text("verbinde zu https://nutzer:geheim@example.com/api")


def test_a_bare_host_is_left_alone() -> None:
    """Ohne Pfad gibt es kein Geheimnis — und `mqtt://broker` unlesbar zu machen würde
    nur die Fehlersuche behindern."""
    assert redact_text("verbunden mit mqtt://broker:1883") == "verbunden mit mqtt://broker:1883"


def test_the_formatter_redacts_nested_values(capsys) -> None:  # type: ignore[no-untyped-def]
    """Der Kern von WP-038a: die Redaktion sitzt im Formatter — der **einzigen** Stelle,
    durch die jede Logzeile geht. `safe_extra` wird zweimal benutzt, `extra=`
    hundertmal; eine Schutzmassnahme, an die man sich erinnern muss, ist keine.
    """
    configure_logging(level="INFO", fmt="json")
    get_logger("test").info("Treiber", extra={"driver_config": {"node_token": "geheim"}})
    written = capsys.readouterr().out
    assert "geheim" not in written
    assert REDACTED in written


def test_the_formatter_redacts_urls_in_error_text(capsys) -> None:  # type: ignore[no-untyped-def]
    """Der konkrete Anlass: `httpx` schreibt die volle URL in die Fehlermeldung."""
    configure_logging(level="INFO", fmt="json")
    get_logger("test").warning(
        "Zustellung fehlgeschlagen",
        extra={"error": "404 for url 'https://hooks.slack.com/services/geheim'"},
    )
    written = capsys.readouterr().out
    assert "geheim" not in written


def test_a_reserved_field_name_does_not_break_the_log_line() -> None:
    """**Der Riegel, der zweimal gefehlt hat** (WP-033b).

    `logging.makeRecord` wirft `KeyError: Attempt to overwrite 'message' in LogRecord`, wenn
    `extra` einen Namen benutzt, den `logging` selbst belegt. Das ist eine Ausnahme **an der
    Logzeile** — und sie trifft immer die Stelle, an der gerade etwas Bemerkenswertes
    passiert: den Fehlerbehandler (WP-023a, jeder 409 wurde ein 500) und den lokalen
    Alarmkanal (seit WP-014 scheiterte jede Zustellung still).

    `safe_extra()` gab es damals schon. Es hat nichts genützt, weil man daran denken muss.
    """
    import logging as stdlib_logging

    from core.logging import get_logger

    log = get_logger("test.reserved")
    records: list[stdlib_logging.LogRecord] = []

    class Collector(stdlib_logging.Handler):
        def emit(self, record: stdlib_logging.LogRecord) -> None:
            records.append(record)

    handler = Collector()
    log.addHandler(handler)
    log.setLevel(stdlib_logging.INFO)
    try:
        # Ohne den Riegel wirft diese Zeile.
        log.info("Alert", extra={"message": "Temperatur zu hoch", "code": "temperature_high"})
    finally:
        log.removeHandler(handler)

    assert len(records) == 1
    assert records[0].getMessage() == "Alert", "die eigentliche Meldung bleibt"
    assert records[0].ctx_message == "Temperatur zu hoch"  # type: ignore[attr-defined]
    assert records[0].code == "temperature_high"  # type: ignore[attr-defined]


def test_the_guard_is_in_place_before_the_application_configures_logging() -> None:
    """**`setLoggerClass` wirkt nur auf Logger, die danach entstehen.**

    Fast jedes Modul ruft `get_logger(__name__)` beim Import auf — der Riegel muss also
    liegen, sobald `core.logging` geladen ist, und nicht erst beim Start der Anwendung.
    """
    import logging as stdlib_logging

    from core.logging import _SafeLogger

    assert stdlib_logging.getLoggerClass() is _SafeLogger
