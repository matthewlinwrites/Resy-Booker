from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.domain.release import booking_window, opens_at

LA = "America/Los_Angeles"
TZ = ZoneInfo(LA)
CICCIO = {"type": "rolling", "days_ahead": 59, "time_local": "16:30:00"}
LAZY_BEAR = {"type": "monthly", "day_of_month": 15, "months_ahead": 1, "time_local": "10:00:00"}


def at(y: int, m: int, d: int, hh: int = 12, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=TZ)


def test_rolling_before_release_time_tomorrow_is_bookable() -> None:
    # The bug report: "59 days ahead" must not read as "nothing until 59 days out".
    w = booking_window(CICCIO, LA, at(2026, 12, 21, 20, 2))
    assert w is not None
    assert w.bookable_through == date(2027, 2, 18)  # Dec 21 + 59, released at 16:30 today
    assert w.next_release_at == at(2026, 12, 22, 16, 30)
    assert w.next_release_through == date(2027, 2, 19)


def test_rolling_morning_has_not_released_today() -> None:
    w = booking_window(CICCIO, LA, at(2026, 12, 21, 9, 0))
    assert w is not None
    assert w.bookable_through == date(2027, 2, 17)
    assert w.next_release_at == at(2026, 12, 21, 16, 30)


def test_rolling_uses_venue_time_zone_not_utc() -> None:
    # 01:00 UTC on Dec 22 is still 17:00 Dec 21 in LA: today's batch has opened.
    now = datetime(2026, 12, 22, 1, 0, tzinfo=ZoneInfo("UTC"))
    w = booking_window(CICCIO, LA, now)
    assert w is not None and w.bookable_through == date(2027, 2, 18)


def test_rolling_without_time() -> None:
    w = booking_window(
        {"type": "rolling", "days_ahead": 30, "time_local": None}, LA, at(2026, 12, 21)
    )
    assert w is not None
    assert w.bookable_through == date(2027, 1, 20)
    assert w.next_release_at is None and not w.time_known


def test_monthly_before_and_after_release() -> None:
    before = booking_window(LAZY_BEAR, LA, at(2026, 12, 15, 9, 59))
    assert before is not None
    assert before.bookable_through == date(2026, 12, 31)
    assert before.next_release_at == at(2026, 12, 15, 10, 0)
    assert before.next_release_through == date(2027, 1, 31)
    after = booking_window(LAZY_BEAR, LA, at(2026, 12, 15, 10, 0))
    assert after is not None
    assert after.bookable_through == date(2027, 1, 31)
    assert after.next_release_at == at(2027, 1, 15, 10, 0)


def test_nth_weekday_last_friday_style() -> None:
    rule = {
        "type": "nth_weekday",
        "n": 1,
        "weekday": 0,
        "months_ahead": 2,
        "time_local": "12:00:00",
    }
    w = booking_window(rule, LA, at(2026, 12, 21))
    assert w is not None
    # 1st Monday of Dec 2026 is Dec 7 (passed) -> through end of Feb; next is Mon Jan 4.
    assert w.bookable_through == date(2027, 2, 28)
    assert w.next_release_at == at(2027, 1, 4, 12, 0)


def test_opens_at_rolling_across_dst() -> None:
    # Dining Mar 20 2027 (PDT); release 59 days earlier is Jan 20 (PST), still 16:30 local.
    o = opens_at(CICCIO, LA, date(2027, 3, 20))
    assert o == datetime(2027, 1, 20, 16, 30, tzinfo=TZ)
    assert o.utcoffset() is not None and o.utcoffset().total_seconds() == -8 * 3600


def test_opens_at_monthly() -> None:
    assert opens_at(LAZY_BEAR, LA, date(2027, 3, 9)) == at(2027, 2, 15, 10, 0)


def test_unknown_rule() -> None:
    assert booking_window({"type": "unknown"}, LA, at(2026, 12, 21)) is None
    assert opens_at({"type": "unknown"}, LA, date(2027, 1, 1)) is None


def test_rolling_rule_without_a_release_time_gives_no_next_release_hour() -> None:
    # Octavia: "released 30 calendar days in advance", no time given. Today's date has opened at
    # some hour today, so the horizon is known; when tomorrow's batch drops is not, and isn't faked.
    octavia = {"type": "rolling", "days_ahead": 30, "time_local": None}
    w = booking_window(octavia, LA, at(2026, 12, 22, 8, 0))
    assert w is not None and w.time_known is False
    assert w.bookable_through == date(2027, 1, 21)
    assert w.next_release_at is None and w.next_release_through is None
    # A single date's opening uses midnight: the earliest it could have opened.
    assert opens_at(octavia, LA, date(2027, 1, 21)) == at(2026, 12, 22, 0, 0)


def test_rolling_rule_at_stated_midnight_is_a_known_time() -> None:
    # Flour + Water: "released 28 days in advance at midnight".
    fw = {"type": "rolling", "days_ahead": 28, "time_local": "00:00:00"}
    w = booking_window(fw, LA, at(2026, 12, 22, 8, 0))
    assert w is not None and w.time_known is True
    assert w.bookable_through == date(2027, 1, 19)
