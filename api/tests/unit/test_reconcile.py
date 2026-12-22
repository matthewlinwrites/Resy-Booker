import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.reconcile import ClaimView, VenueContext, reconcile

NOW = datetime(2026, 12, 19, tzinfo=UTC)
CSV = uuid.uuid4()
SITE = uuid.uuid4()
HUMAN = uuid.uuid4()
TZ = VenueContext(time_zone="America/Los_Angeles")

_ids = iter(range(1, 10_000))


def claim(
    field: str,
    value: dict[str, Any],
    *,
    method: str = "import",
    source: uuid.UUID = CSV,
    age_days: int = 3,
    confidence: float = 0.7,
    meta: dict[str, Any] | None = None,
    superseded: bool = False,
) -> ClaimView:
    return ClaimView(
        id=next(_ids),
        field=field,
        value=value,
        method=method,
        confidence=confidence,
        observed_at=NOW - timedelta(days=age_days),
        source_id=source,
        source_kind="x",
        meta=meta or {},
        superseded=superseded,
    )


def rolling(days: int, t: str = "10:00:00") -> dict[str, Any]:
    return {"type": "rolling", "days_ahead": days, "time_local": t, "note": None}


def statuses(claims: list[ClaimView], venue: VenueContext = TZ) -> dict[str, str]:
    resolutions, _ = reconcile(claims, venue, NOW)
    return {r.field: r.status for r in resolutions}


def kinds(claims: list[ClaimView], venue: VenueContext = TZ) -> list[tuple[str, str]]:
    _, findings = reconcile(claims, venue, NOW)
    return sorted((f.field, f.kind) for f in findings)


def test_single_source_is_not_verified() -> None:
    claims = [claim("release_rule", rolling(14), confidence=0.8)]
    assert statuses(claims) == {"release_rule": "single_source"}
    assert kinds(claims) == []


def test_two_independent_sources_agreeing_is_verified() -> None:
    claims = [
        claim("release_rule", rolling(14)),
        claim("release_rule", rolling(14), method="regex", source=SITE),
    ]
    assert statuses(claims) == {"release_rule": "verified"}


def test_disagreement_is_a_conflict() -> None:
    claims = [
        claim("release_rule", rolling(14)),
        claim("release_rule", rolling(21), method="llm", source=SITE),
    ]
    assert statuses(claims) == {"release_rule": "conflict"}
    assert kinds(claims) == [("release_rule", "conflict")]


def test_same_source_contradicting_itself_is_a_conflict() -> None:
    # Pearl's CSV lists Liath twice: sevenrooms vs tock.
    claims = [
        claim("reservation_provider", {"provider": "sevenrooms"}),
        claim("reservation_provider", {"provider": "tock"}),
    ]
    assert statuses(claims) == {"reservation_provider": "conflict"}


def test_human_claim_wins_and_settles_conflict() -> None:
    claims = [
        claim("release_rule", rolling(14)),
        claim("release_rule", rolling(21), method="llm", source=SITE),
        claim("release_rule", rolling(21), method="human", source=HUMAN, age_days=0),
    ]
    resolutions, findings = reconcile(claims, TZ, NOW)
    assert resolutions[0].status == "verified"
    assert resolutions[0].value["days_ahead"] == 21
    assert findings == []


def test_superseded_claims_are_ignored() -> None:
    claims = [
        claim("release_rule", rolling(14), superseded=True),
        claim("release_rule", rolling(21)),
    ]
    assert statuses(claims) == {"release_rule": "single_source"}


def test_stale_claim() -> None:
    claims = [claim("release_rule", rolling(14), age_days=45)]  # TTL 30 days
    assert statuses(claims) == {"release_rule": "stale"}
    assert kinds(claims) == [("release_rule", "stale")]


def test_low_confidence_source_is_unverifiable() -> None:
    claims = [
        claim("release_rule", rolling(14), confidence=0.3, meta={"review_status": "Unresolved"})
    ]
    resolutions, findings = reconcile(claims, TZ, NOW)
    assert resolutions[0].status == "unverifiable"
    assert "Unresolved" in findings[0].detail


def test_unknown_rule_is_unverifiable() -> None:
    claims = [claim("release_rule", {"type": "unknown", "note": "call them"})]
    assert statuses(claims) == {"release_rule": "unverifiable"}


def test_url_issues_become_findings() -> None:
    claims = [
        claim(
            "booking_url",
            {
                "url": "https://resy.com/cities/ny/daniel",
                "provider": "resy",
                "provider_venue_id": "ny/daniel",
            },
            meta={
                "url_issues": [{"code": "noncanonical_path", "detail": "legacy path"}],
                "original_url": "https://resy.com/cities/ny/daniel",
            },
        )
    ]
    assert kinds(claims) == [("booking_url", "noncanonical_url")]


def test_provider_and_booking_link_must_agree() -> None:
    claims = [
        claim("reservation_provider", {"provider": "resy"}),
        claim(
            "booking_url",
            {"url": "https://www.exploretock.com/x", "provider": "tock", "provider_venue_id": "x"},
        ),
    ]
    assert ("reservation_provider", "conflict") in kinds(claims)


def test_missing_time_zone_flags_release_rule() -> None:
    claims = [claim("release_rule", rolling(14))]
    assert kinds(claims, VenueContext(time_zone=None)) == [("release_rule", "invalid")]
