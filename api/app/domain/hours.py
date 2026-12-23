"""Is the restaurant open on a given date (and at a given time)?

Hours are stored in OpenStreetMap ``opening_hours`` syntax, whether they came from OSM itself or
were read off the restaurant's own site, plus explicit closed dates (e.g. "closed Dec 24-26").

Only the common subset of the syntax is understood: day lists and ranges (``Mo-Fr``, ``We-Mo``,
``Mo,We``), time spans (``17:00-22:00``, past midnight allowed), ``off``/``closed``, ``PH off``,
and rules with no days (all week). Later rules override earlier ones for the days they name, as in
OSM. Anything else makes the whole value unparseable: we'd rather say "unknown" than guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, time, timedelta
from typing import Literal

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
Span = tuple[int, int]  # minutes from midnight; close may exceed 1440 (past midnight)
Week = dict[int, list[Span] | None]  # weekday -> spans; [] closed; None open, times unknown

_DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
_DAYSPEC = re.compile(rf"^{_DAY}(?:-{_DAY})?(?:\s*,\s*{_DAY}(?:-{_DAY})?)*$")
_SPAN = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")


@dataclass(frozen=True)
class Hours:
    week: Week
    holidays_closed: bool  # "PH off"


def _days(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        i, j = DAYS.index(a), DAYS.index(b or a)
        k = i
        while True:  # ranges may wrap: We-Mo
            out.append(k)
            if k == j:
                break
            k = (k + 1) % 7
    return out


def _spans(spec: str) -> list[Span] | None:
    out: list[Span] = []
    for part in spec.split(","):
        m = _SPAN.match(part.strip())
        if not m:
            return None
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if end <= start:
            end += 1440
        out.append((start, end))
    return out


def parse(value: str) -> Hours | None:
    week: Week = {}
    ph_off = False
    for raw in value.split(";"):
        rule = raw.strip()
        if not rule:
            continue
        if re.fullmatch(r"PH\s+(off|closed)", rule, re.I):
            ph_off = True
            continue
        # Split "<days> <rest>" where days may contain spaces after commas ("Fr, Sa").
        m = re.match(rf"^({_DAY}(?:-{_DAY})?(?:\s*,\s*{_DAY}(?:-{_DAY})?)*)\s*(.*)$", rule)
        if m and _DAYSPEC.match(m.group(1)):
            days, rest = _days(m.group(1)), m.group(2).strip()
        else:
            days, rest = list(range(7)), rule
        if rest == "":
            spans: list[Span] | None = None  # open those days, times unknown
        elif rest.lower() in ("off", "closed"):
            spans = []
        else:
            spans = _spans(rest)
            if spans is None:
                return None
        for d in days:
            week[d] = spans
    if not week:
        return None
    for d in range(7):
        week.setdefault(d, [])  # a day no rule mentions is closed
    return Hours(week, ph_off)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def holiday(d: date) -> str | None:
    """Days restaurants often close or run special hours."""
    fixed = {
        (1, 1): "New Year's Day",
        (7, 4): "Independence Day",
        (12, 24): "Christmas Eve",
        (12, 25): "Christmas Day",
        (12, 31): "New Year's Eve",
    }
    if (d.month, d.day) in fixed:
        return fixed[(d.month, d.day)]
    if d == _nth_weekday(d.year, 11, 3, 4):
        return "Thanksgiving"
    if d == _nth_weekday(d.year, 9, 0, 1):
        return "Labor Day"
    last_mon = _nth_weekday(d.year, 5, 0, 4)
    if last_mon + timedelta(weeks=1) <= date(d.year, 5, 31):
        last_mon += timedelta(weeks=1)
    if d == last_mon:
        return "Memorial Day"
    return None


def _fmt(m: int) -> str:
    m %= 1440
    h, mm = divmod(m, 60)
    suffix = "AM" if h < 12 else "PM"
    h = h % 12 or 12
    return f"{h}:{mm:02d} {suffix}" if mm else f"{h} {suffix}"


def describe(spans: list[Span]) -> str:
    return ", ".join(f"{_fmt(a)}–{_fmt(b)}" for a, b in spans)


State = Literal["open", "closed", "unknown"]


@dataclass(frozen=True)
class OpenOn:
    state: State  # is it open that day at all
    at_time: bool | None  # open at the requested time; None when unknown or not asked
    hours: str | None  # "11:30 AM–1:45 PM, 5:30 PM–9 PM"
    reason: str  # one line for the diner
    holiday: str | None
    closed_that_date: bool = False  # the restaurant named this very date


def open_on(value: dict[str, object] | None, d: date, at: time | None = None) -> OpenOn:
    hol = holiday(d)
    day = DAY_NAMES[d.weekday()]
    if not value:
        return OpenOn("unknown", None, None, "Hours not known", hol)
    raw = value.get("closed_dates")
    closed_dates = {str(x) for x in raw} if isinstance(raw, list) else set()
    if d.isoformat() in closed_dates:
        return OpenOn("closed", False, None, f"Closed {d:%b} {d.day}", hol, True)
    h = parse(str(value.get("osm") or ""))
    if h is None:
        return OpenOn("unknown", None, None, "Hours not known", hol)
    if hol and h.holidays_closed:
        return OpenOn("closed", False, None, f"Closed on holidays ({hol})", hol, True)
    spans = h.week[d.weekday()]
    # Late-night spans from the previous day spill into this one; they don't make it "open".
    if spans == []:
        return OpenOn("closed", False, None, f"Closed {day}s", hol)
    # A weekly schedule says nothing about holidays: say "usually", not "open".
    state: State = "unknown" if hol else "open"
    lead = f"{hol}: may be closed · usually " if hol else ""
    if spans is None:
        return OpenOn(state, None, None, f"{lead}Open {day}s", hol)
    at_time = None
    if at is not None and not hol:
        m = at.hour * 60 + at.minute
        at_time = any(a <= m < b for a, b in spans)
    return OpenOn(state, at_time, describe(spans), f"{lead}{day} {describe(spans)}", hol)
