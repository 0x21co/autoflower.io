"""Prüfung der Treiberkonfiguration (Spec §10, §60)."""

from __future__ import annotations

from devices.config_check import check_driver_config

SCHEMA = {
    "grow": {"type": "string", "required": True},
    "channel": {"type": "integer", "required": False},
    "dimming": {"type": "boolean", "default": True},
    "min_output": {"type": "number", "default": 0},
    "extras": {"type": "object", "required": False},
}


def test_valid_configuration_passes() -> None:
    check = check_driver_config({"grow": "001", "channel": 2}, SCHEMA)
    assert check.ok
    assert check.problems == ()


def test_missing_required_field_is_reported() -> None:
    check = check_driver_config({"channel": 2}, SCHEMA)
    assert not check.ok
    assert check.problems[0].field == "grow"
    assert "Pflichtfeld" in check.problems[0].problem


def test_defaults_are_returned_for_missing_optional_fields() -> None:
    """Gespeicherte Geräte sollen vollständig sein, nicht halb ausgefüllt."""
    check = check_driver_config({"grow": "001"}, SCHEMA)
    assert check.ok
    assert check.defaults == {"dimming": True, "min_output": 0}


def test_wrong_type_is_reported() -> None:
    check = check_driver_config({"grow": 1, "channel": 2}, SCHEMA)
    assert not check.ok
    assert "erwartet string" in check.problems[0].problem


def test_boolean_is_not_accepted_as_a_number() -> None:
    """In Python ist `True` ein `int` — ohne Sonderfall wäre das eine gültige Zahl."""
    check = check_driver_config({"grow": "001", "min_output": True}, SCHEMA)
    assert not check.ok
    assert "boolean" in check.problems[0].problem


def test_integer_accepts_int_but_not_float() -> None:
    assert check_driver_config({"grow": "1", "channel": 2}, SCHEMA).ok
    assert not check_driver_config({"grow": "1", "channel": 2.5}, SCHEMA).ok


def test_number_accepts_int_and_float() -> None:
    assert check_driver_config({"grow": "1", "min_output": 20}, SCHEMA).ok
    assert check_driver_config({"grow": "1", "min_output": 20.5}, SCHEMA).ok


def test_unknown_field_is_reported_as_a_likely_typo() -> None:
    """`min_ouput` fiele sonst erst auf, wenn das Gerät nicht so läuft wie gedacht."""
    check = check_driver_config({"grow": "001", "min_ouput": 20}, SCHEMA)
    assert not check.ok
    assert check.problems[0].field == "min_ouput"
    assert "Tippfehler" in check.problems[0].problem
    assert "min_output" in check.problems[0].problem


def test_unknown_fields_can_be_allowed() -> None:
    check = check_driver_config({"grow": "001", "eigenes": 1}, SCHEMA, strict=False)
    assert check.ok


def test_several_problems_are_all_reported() -> None:
    check = check_driver_config({"channel": "zwei", "quatsch": 1}, SCHEMA)
    assert len(check.problems) == 3
    assert "grow" in check.message()
    assert "channel" in check.message()


def test_empty_schema_accepts_nothing_in_strict_mode() -> None:
    assert check_driver_config({}, {}).ok
    assert not check_driver_config({"a": 1}, {}).ok


def test_non_dict_schema_entries_are_ignored() -> None:
    """Ein Treiber mit schlampigem Schema soll nicht die Prüfung sprengen."""
    assert check_driver_config({"a": 1}, {"a": "kein dict"}, strict=False).ok
