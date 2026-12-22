import pytest
from pydantic import ValidationError

from app.domain.fields import (
    ClaimRejected,
    FieldName,
    Method,
    comparable,
    validate_claim_value,
)


def test_release_rule_discriminated_union_roundtrip() -> None:
    v = validate_claim_value(
        FieldName.RELEASE_RULE,
        {"type": "rolling", "days_ahead": 14, "time_local": "09:00"},
        Method.IMPORT,
    )
    assert v == {"type": "rolling", "days_ahead": 14, "time_local": "09:00:00", "note": None}


def test_release_rule_rejects_out_of_range() -> None:
    with pytest.raises(ValidationError):
        validate_claim_value(
            FieldName.RELEASE_RULE, {"type": "rolling", "days_ahead": 999}, Method.IMPORT
        )


def test_party_size_min_le_max() -> None:
    with pytest.raises(ValidationError):
        validate_claim_value(FieldName.PARTY_SIZE, {"min": 10, "max": 4}, Method.HUMAN)


def test_extra_keys_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_claim_value(FieldName.WALK_INS, {"accepted": True, "vibes": "good"}, Method.HUMAN)


def test_resy_credit_is_human_only() -> None:
    with pytest.raises(ClaimRejected):
        validate_claim_value(FieldName.RESY_CREDIT, {"status": "eligible"}, Method.LLM)
    assert validate_claim_value(FieldName.RESY_CREDIT, {"status": "eligible"}, Method.HUMAN) == {
        "status": "eligible",
        "note": None,
    }


def test_comparable_ignores_notes_and_url_case() -> None:
    a = {"type": "rolling", "days_ahead": 14, "time_local": "09:00:00", "note": "x"}
    b = {"type": "rolling", "days_ahead": 14, "time_local": "09:00:00", "note": None}
    assert comparable(FieldName.RELEASE_RULE, a) == comparable(FieldName.RELEASE_RULE, b)
    u1 = {
        "url": "https://resy.com/cities/x/venues/Y/",
        "provider": "resy",
        "provider_venue_id": "x/Y",
    }
    u2 = {
        "url": "https://resy.com/cities/x/venues/y",
        "provider": "resy",
        "provider_venue_id": None,
    }
    assert comparable(FieldName.BOOKING_URL, u1) == comparable(FieldName.BOOKING_URL, u2)


def test_cuisine_comparable_is_hashable_and_ignores_raw_tags() -> None:
    from app.domain.fields import comparable

    a = comparable("cuisine", {"groups": ["Japanese"], "tags": ["sushi"]})
    b = comparable("cuisine", {"groups": ["Japanese"], "tags": ["japanese", "yakitori"]})
    assert a == b and hash(a) == hash(b)


def test_resy_sf_short_code_is_the_same_page() -> None:
    long = {"url": "https://resy.com/cities/san-francisco-ca/venues/pearl", "provider": "resy"}
    legacy = {"url": "https://resy.com/cities/sf/pearl", "provider": "resy"}
    short = {"url": "https://resy.com/cities/sf/venues/pearl/", "provider": "resy"}
    key = comparable(FieldName.BOOKING_URL, long)
    assert comparable(FieldName.BOOKING_URL, legacy) == key
    assert comparable(FieldName.BOOKING_URL, short) == key
    other = {"url": "https://resy.com/cities/sf/fw-pizzeria-north-beach", "provider": "resy"}
    assert comparable(FieldName.BOOKING_URL, other) != key
