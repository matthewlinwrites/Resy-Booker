from datetime import time

import pytest

from app.domain.fields import MonthlyRule, NthWeekdayRule, RollingRule, UnknownRule
from app.domain.schedule import parse_schedule

TEN = time(10, 0)


# The schedule strings below are the ones that appear in Pearl's dataset.
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "15th of each month for the following month",
            MonthlyRule(day_of_month=15, months_ahead=1, time_local=TEN),
        ),
        (
            "15th of each month for the month two months ahead (subject to change)",
            MonthlyRule(
                day_of_month=15,
                months_ahead=2,
                time_local=TEN,
                note="15th of each month for the month two months ahead (subject to change)",
            ),
        ),
        (
            "First Tuesday of each month, typically 2\u20133 months ahead",
            NthWeekdayRule(
                n=1,
                weekday=1,
                months_ahead=2,
                time_local=TEN,
                note="first tuesday of each month, typically 2-3 months ahead",
            ),
        ),
        ("Rolling 6 weeks (42 calendar days)", RollingRule(days_ahead=42, time_local=TEN)),
        (
            "Rolling 90 calendar days; clock time not disclosed",
            RollingRule(
                days_ahead=90,
                time_local=None,
                note="rolling 90 calendar days; clock time not disclosed",
            ),
        ),
    ],
)
def test_real_pearl_schedules(raw: str, expected: object) -> None:
    assert parse_schedule(raw, TEN) == expected


@pytest.mark.parametrize(
    ("raw", "days"),
    [
        ("Rolling 30 days", 30),
        ("rolling three weeks", 21),
        ("Reservations open 14 days in advance", 14),
        ("Bookings open four weeks ahead", 28),
    ],
)
def test_rolling_variants(raw: str, days: int) -> None:
    rule = parse_schedule(raw, TEN)
    assert isinstance(rule, RollingRule)
    assert rule.days_ahead == days


def test_unrecognized_text_is_unknown_not_guessed() -> None:
    rule = parse_schedule("Call the restaurant after the full moon", TEN)
    assert rule == UnknownRule(note="Call the restaurant after the full moon")


def test_blank_is_unknown() -> None:
    assert parse_schedule("  ", TEN) == UnknownRule(note=None)
    assert parse_schedule(None, TEN) == UnknownRule(note=None)
