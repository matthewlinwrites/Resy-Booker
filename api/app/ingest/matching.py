"""Venue entity matching: is this incoming (name, city) a venue we already know?

Candidates are blocked by city, then scored on normalized names with RapidFuzz. The decision
thresholds come from settings and should be tuned with scripts/eval_matching.py against
hand-labeled pairs.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeVar

from rapidfuzz import fuzz

from app.settings import settings

_STOPWORDS = {"the", "restaurant", "ristorante", "and", "at", "by", "nyc"}
_CITY_ALIASES = {
    "nyc": "new york city",
    "new york": "new york city",
    "manhattan": "new york city",
    "la": "los angeles",
    "sf": "san francisco",
    "washington": "washington dc",
    "washington, d.c.": "washington dc",
}


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower().replace("\u2019", "'").replace("\u2018", "'")


def normalize_name(name: str) -> str:
    text = _fold(name)
    text = re.sub(r"'s\b", "s", text)  # Wilde's -> wildes
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    tokens = [t for t in text.split() if t not in _STOPWORDS]
    return " ".join(tokens) or text.strip()


def normalize_city(city: str) -> str:
    text = re.sub(r"\s+", " ", _fold(city)).strip()
    return _CITY_ALIASES.get(text, text)


def name_score(a: str, b: str) -> float:
    """0-100 similarity of two venue names after normalization.

    token_sort_ratio handles reordering; token_set_ratio (subset match) is only trusted when the
    shorter name has 2+ tokens, so "Lucia" does not auto-match "Lucia Osteria Italiana".
    """
    na, nb = normalize_name(a), normalize_name(b)
    if na == nb:
        return 100.0
    score = fuzz.token_sort_ratio(na, nb)
    if min(len(na.split()), len(nb.split())) >= 2:
        score = max(score, fuzz.token_set_ratio(na, nb) - 2)  # small penalty for subset-only
    return float(score)


class Decision(StrEnum):
    AUTO = "auto"  # same venue, link automatically
    REVIEW = "review"  # plausible; create separately and flag for a human
    NEW = "new"  # different venue


T = TypeVar("T")


@dataclass(frozen=True)
class Candidate[T]:
    ref: T
    name: str
    city: str


@dataclass(frozen=True)
class MatchResult[T]:
    decision: Decision
    score: float
    candidate: Candidate[T] | None


def best_match[T](
    name: str,
    city: str,
    candidates: Sequence[Candidate[T]],
    *,
    auto_threshold: float | None = None,
    review_threshold: float | None = None,
) -> MatchResult[T]:
    auto_t = settings.match_auto_threshold if auto_threshold is None else auto_threshold
    review_t = settings.match_review_threshold if review_threshold is None else review_threshold
    city_key = normalize_city(city)
    best: tuple[float, Candidate[T]] | None = None
    for cand in candidates:
        if normalize_city(cand.city) != city_key:
            continue
        score = name_score(name, cand.name)
        if best is None or score > best[0]:
            best = (score, cand)
    if best is None:
        return MatchResult(Decision.NEW, 0.0, None)
    score, cand = best
    if score >= auto_t:
        return MatchResult(Decision.AUTO, score, cand)
    if score >= review_t:
        return MatchResult(Decision.REVIEW, score, cand)
    return MatchResult(Decision.NEW, score, cand)
