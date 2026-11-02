"""Zeitplan im Cron-Format (WP-463a, `core/cron.py`)."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from core.cron import CronError, next_slot, parse, previous_slot

BERLIN = ZoneInfo("Europe/Berlin")


def test_daily_at_three_looks_back_to_todays_slot_or_yesterdays() -> None:
    cron = parse("0 3 * * *")
    # 2026-09-20 10:00 Ortszeit -> der letzte Termin war heute 03:00
    now = datetime(2026, 9, 20, 8, 0, tzinfo=UTC)  # 10:00 MESZ
    assert previous_slot(cron, now, BERLIN) == datetime(2026, 9, 20, 3, 0, tzinfo=BERLIN)
    # 02:00 Ortszeit -> der letzte war gestern
    early = datetime(2026, 9, 20, 0, 0, tzinfo=UTC)  # 02:00 MESZ
    assert previous_slot(cron, early, BERLIN) == datetime(2026, 9, 19, 3, 0, tzinfo=BERLIN)


def test_the_slot_itself_counts() -> None:
    cron = parse("30 4 * * *")
    now = datetime(2026, 9, 20, 2, 30, tzinfo=UTC)  # 04:30 MESZ
    assert previous_slot(cron, now, BERLIN) == datetime(2026, 9, 20, 4, 30, tzinfo=BERLIN)


def test_steps_lists_and_ranges() -> None:
    cron = parse("*/15 8-10,20 * * *")
    assert cron.minutes == frozenset({0, 15, 30, 45})
    assert cron.hours == frozenset({8, 9, 10, 20})


def test_weekdays_sunday_is_zero_and_seven() -> None:
    assert parse("0 3 * * 7").weekdays == frozenset({0})
    assert parse("0 3 * * 0").weekdays == frozenset({0})
    # 2026-09-20 ist ein Sonntag
    now = datetime(2026, 9, 20, 12, 0, tzinfo=UTC)
    assert previous_slot(parse("0 3 * * 0"), now, BERLIN) == datetime(
        2026, 9, 20, 3, 0, tzinfo=BERLIN
    )
    assert previous_slot(parse("0 3 * * 1-5"), now, BERLIN) == datetime(
        2026, 9, 18, 3, 0, tzinfo=BERLIN
    )  # Freitag


def test_day_of_month_and_weekday_are_or() -> None:
    cron = parse("0 3 1 * 1")  # am 1. **oder** montags
    assert cron.day_matches(datetime(2026, 9, 21, tzinfo=UTC).date())  # Montag
    assert cron.day_matches(datetime(2026, 10, 1, tzinfo=UTC).date())  # der 1.
    assert not cron.day_matches(datetime(2026, 9, 22, tzinfo=UTC).date())


def test_next_slot() -> None:
    cron = parse("0 3 * * *")
    now = datetime(2026, 9, 20, 8, 0, tzinfo=UTC)
    assert next_slot(cron, now, BERLIN) == datetime(2026, 9, 21, 3, 0, tzinfo=BERLIN)


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "* * * *",
        "* * * * * *",
        "60 * * * *",
        "* 24 * * *",
        "*/0 * * * *",
        "a * * * *",
        "5-1 * * * *",
    ],
)
def test_invalid_expressions_are_rejected(expression: str) -> None:
    with pytest.raises(CronError):
        parse(expression)
