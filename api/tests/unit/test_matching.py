import pytest

from app.ingest.matching import (
    Candidate,
    Decision,
    best_match,
    name_score,
    normalize_city,
    normalize_name,
)


def test_normalize_name() -> None:
    assert normalize_name("Wilde\u2019s") == "wildes"
    assert normalize_name("The Big Four") == "big four"
    assert normalize_name("Café Boulud") == "cafe boulud"
    assert normalize_name("Corgi Jianbing 可吉煎饼") == "corgi jianbing"


def test_normalize_city_aliases() -> None:
    assert normalize_city("NYC") == normalize_city("New York City")
    assert normalize_city("Montréal") == "montreal"


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Wilde's", "Wildes"),
        ("The Big Four", "Big Four"),
        ("Café Boulud", "Cafe Boulud"),
        ("Le Bernardin", "le bernardin"),
    ],
)
def test_same_venue_variants_auto_match(a: str, b: str) -> None:
    assert name_score(a, b) >= 92


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Lucia", "Lucia Osteria Italiana"),  # single-token name must not subset-match
        ("Sushi Nakazawa", "Sushi Yasuda"),
        ("Atomix", "Atoboy"),  # same owners, different restaurants
    ],
)
def test_different_venues_do_not_auto_match(a: str, b: str) -> None:
    assert name_score(a, b) < 92


def test_best_match_blocks_by_city() -> None:
    cands = [
        Candidate(1, "Sushi Nakazawa", "New York City"),
        Candidate(2, "Sushi Nakazawa", "Washington DC"),
    ]
    result = best_match("Sushi Nakazawa", "Washington DC", cands)
    assert result.decision is Decision.AUTO
    assert result.candidate is not None and result.candidate.ref == 2


def test_best_match_review_band() -> None:
    cands = [Candidate(1, "Liholiho Yacht Club", "San Francisco")]
    result = best_match("Liholiho", "San Francisco", cands, auto_threshold=92, review_threshold=50)
    assert result.decision is Decision.REVIEW


def test_no_candidates_in_city_is_new() -> None:
    result = best_match("Kono", "New York City", [Candidate(1, "Kono", "Chicago")])
    assert result.decision is Decision.NEW
    assert result.candidate is None
