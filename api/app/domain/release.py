"""Release-time math: turn a release rule into concrete, time-zone-correct answers.

Two questions, both answered in the venue's own IANA time zone (DST handled by zoneinfo):

* ``booking_window(rule, tz, now)``: which dining dates can be booked *right now*, and when does the
  next batch of dates open?
* ``opens_at(rule, tz, dining_date)``: when do tables for one specific dining date open?

A rolling rule of "59 days ahead at 16:30" means every date up to 59 days out is already bookable,
and one more date opens each day at 16:30. It does NOT mean "the next table is 59 days away".
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

MIDNIGHT = time(0, 0)


@dataclass(frozen=True)
class BookingWindow:
    bookable_through: date  # last dining date that can be booked now (inclusive)
    next_release_at: datetime | None  # when the next batch opens (aware, venue tz); None if unknown
    next_release_through: date | None  # last dining date bookable once that batch opens
    time_known: bool  # False when the rule has no release time (midnight assumed)


def _time(rule: dict[str, Any]) -> tuple[time, bool]:
    raw = rule.get("time_local")
    if raw is None:
        return MIDNIGHT, False
    if isinstance(raw, time):
        return raw, True
    return time.fromisoformat(str(raw)), True


def _add_months(year: int, month: int, n: int) -> tuple[int, int]:
    idx = year * 12 + (month - 1) + n
    return idx // 12, idx % 12 + 1


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _release_day(rule: dict[str, Any], year: int, month: int) -> date:
    """Day in (year, month) on which a monthly or nth-weekday rule releases."""
    if rule["type"] == "monthly":
        # "31st of each month" falls back to the month's last day.
        return date(
            year, month, min(int(rule["day_of_month"]), calendar.monthrange(year, month)[1])
        )
    weekday, n = int(rule["weekday"]), int(rule["n"])
    first = date(year, month, 1)
    d = first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    if d.month != month:  # a 5th weekday that doesn't exist: use the last one
        d -= timedelta(days=7)
    return d


def booking_window(rule: dict[str, Any], tz_name: str, now: datetime) -> BookingWindow | None:
    """What can be booked at ``now`` (an aware datetime) under ``rule``. None for unknown rules."""
    kind = rule.get("type")
    if kind not in ("rolling", "monthly", "nth_weekday"):
        return None
    tz = ZoneInfo(tz_name)
    local = now.astimezone(tz)
    today = local.date()
    t, known = _time(rule)

    if kind == "rolling":
        days = int(rule["days_ahead"])
        if not known:
            # We know the horizon but not the hour: today's date has opened at some point today.
            return BookingWindow(today + timedelta(days=days), None, None, False)
        released_today = local.time() >= t
        through = today + timedelta(days=days if released_today else days - 1)
        nxt_day = today + timedelta(days=1) if released_today else today
        nxt = datetime.combine(nxt_day, t, tzinfo=tz)
        return BookingWindow(through, nxt, through + timedelta(days=1), True)

    months_ahead = int(rule["months_ahead"])
    # Find the most recent release at or before now and the next one after it.
    y, m = today.year, today.month
    this = datetime.combine(_release_day(rule, y, m), t, tzinfo=tz)
    if local >= this:
        last_y, last_m = y, m
        ny, nm = _add_months(y, m, 1)
    else:
        last_y, last_m = _add_months(y, m, -1)
        ny, nm = y, m
    through = _month_end(*_add_months(last_y, last_m, months_ahead))
    nxt = datetime.combine(_release_day(rule, ny, nm), t, tzinfo=tz)
    next_through = _month_end(*_add_months(ny, nm, months_ahead))
    return BookingWindow(through, nxt, next_through, known)


def opens_at(rule: dict[str, Any], tz_name: str, dining_date: date) -> datetime | None:
    """When tables for ``dining_date`` open (aware, venue tz). None for unknown rules."""
    kind = rule.get("type")
    tz = ZoneInfo(tz_name)
    t, _ = _time(rule)
    if kind == "rolling":
        return datetime.combine(dining_date - timedelta(days=int(rule["days_ahead"])), t, tzinfo=tz)
    if kind in ("monthly", "nth_weekday"):
        y, m = _add_months(dining_date.year, dining_date.month, -int(rule["months_ahead"]))
        return datetime.combine(_release_day(rule, y, m), t, tzinfo=tz)
    return None
