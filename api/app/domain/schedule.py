"""Turn free-text release schedules into structured ReleaseRule values.

Deliberately rule-based (no LLM): the inputs are short, the patterns are few, and a wrong parse
is worse than an honest `unknown`. Anything unrecognized becomes UnknownRule with the raw text,
which the reconciler surfaces as an `unverifiable` discrepancy for a human.
"""

from __future__ import annotations

import re
from datetime import time

from app.domain.fields import MonthlyRule, NthWeekdayRule, RollingRule, UnknownRule

ReleaseRuleT = RollingRule | MonthlyRule | NthWeekdayRule | UnknownRule

_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_NUM = r"(\d+|" + "|".join(_NUMBER_WORDS) + r")"


def _num(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBER_WORDS[token]


def _caveat(text: str) -> str | None:
    """Keep hedges like 'subject to change' or 'typically 2-3 months' as a note."""
    hedges = ("subject to change", "typically", "not disclosed", "approximately", "about")
    return text if any(h in text for h in hedges) else None


def parse_schedule(raw: str | None, time_local: time | None = None) -> ReleaseRuleT:
    if not raw or not raw.strip():
        return UnknownRule(note=None)
    text = raw.strip().lower().replace("\u2013", "-").replace("\u2014", "-")
    note = _caveat(text)
    if "clock time not disclosed" in text:
        time_local = None

    # "Rolling 6 weeks (42 calendar days)" -> prefer the explicit day count
    if m := re.search(r"(\d+)\s+calendar\s+days", text):
        return RollingRule(days_ahead=int(m.group(1)), time_local=time_local, note=note)
    if m := re.search(rf"rolling\s+{_NUM}\s+days?", text):
        return RollingRule(days_ahead=_num(m.group(1)), time_local=time_local, note=note)
    if m := re.search(rf"rolling\s+{_NUM}\s+weeks?", text):
        return RollingRule(days_ahead=7 * _num(m.group(1)), time_local=time_local, note=note)
    if m := re.search(rf"{_NUM}\s+days?\s+(?:in\s+advance|ahead)", text):
        return RollingRule(days_ahead=_num(m.group(1)), time_local=time_local, note=note)
    if m := re.search(rf"{_NUM}\s+weeks?\s+(?:in\s+advance|ahead)", text):
        return RollingRule(days_ahead=7 * _num(m.group(1)), time_local=time_local, note=note)

    # "15th of each month for the following month" / "... for the month two months ahead"
    if m := re.search(
        rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+of\s+(?:each|every)\s+month\s+for\s+the\s+"
        rf"(following\s+month|next\s+month|month\s+{_NUM}\s+months?\s+ahead)",
        text,
    ):
        target = m.group(2)
        months = 1 if target.startswith(("following", "next")) else _num(m.group(3))
        return MonthlyRule(
            day_of_month=int(m.group(1)), months_ahead=months, time_local=time_local, note=note
        )

    # "First Tuesday of each month, typically 2-3 months ahead"
    ordinals = "|".join(_ORDINALS)
    weekdays = "|".join(_WEEKDAYS)
    if m := re.search(
        rf"({ordinals})\s+({weekdays})\s+of\s+(?:each|every)\s+month"
        rf"(?:.*?{_NUM}(?:\s*-\s*{_NUM})?\s+months?\s+ahead)?",
        text,
    ):
        months = _num(m.group(3)) if m.group(3) else 1
        return NthWeekdayRule(
            n=_ORDINALS[m.group(1)],
            weekday=_WEEKDAYS[m.group(2)],
            months_ahead=months,
            time_local=time_local,
            note=note,
        )

    return UnknownRule(note=raw.strip())
