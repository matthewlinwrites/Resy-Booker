"""Resolution and discrepancy detection over a venue's claims. Pure: no I/O.

Resolution picks, per field, the active claim with the highest (method rank, observed_at,
confidence). Status vocabulary:

* verified       a human recorded it, or two independent sources agree
* single_source  one source, not contradicted (a dataset's own "Verified" label is still one source)
* conflict       fresh claims from different sources disagree and no human has ruled
* stale          the winning claim is older than the field's TTL
* unverifiable   the value is unknown, or the source itself rated it low confidence

Findings become rows in `discrepancies` for the review queue.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import datetime
from typing import Any

from app.domain.fields import METHOD_RANK, REGISTRY, FieldName, Method, comparable

LOW_CONFIDENCE = 0.5


@dataclass(frozen=True)
class ClaimView:
    id: int
    field: str
    value: dict[str, Any]
    method: str
    confidence: float
    observed_at: datetime
    source_id: uuid.UUID
    source_kind: str
    meta: dict[str, Any] = dc_field(default_factory=dict)
    superseded: bool = False


@dataclass(frozen=True)
class VenueContext:
    time_zone: str | None


@dataclass(frozen=True)
class Resolution:
    field: str
    claim_id: int
    value: dict[str, Any]
    status: str


@dataclass(frozen=True)
class Finding:
    field: str
    kind: str  # conflict|stale|unverifiable|invalid|noncanonical_url
    claim_ids: tuple[int, ...]
    detail: str


def _rank(c: ClaimView) -> tuple[int, datetime, float]:
    return (METHOD_RANK.get(Method(c.method), 0), c.observed_at, c.confidence)


def _describe(field_name: str, value: dict[str, Any]) -> str:
    if field_name == FieldName.RELEASE_RULE:
        t = value.get("type")
        if t == "rolling":
            return f"{value.get('days_ahead')} days ahead at {value.get('time_local') or '?'}"
        if t == "monthly":
            return (
                f"day {value.get('day_of_month')} of each month, "
                f"{value.get('months_ahead')} month(s) ahead"
            )
        if t == "nth_weekday":
            return f"weekday #{value.get('n')}/{value.get('weekday')} each month"
        return "unknown"
    if field_name == FieldName.BOOKING_URL:
        return str(value.get("url"))
    return ", ".join(f"{k}={v}" for k, v in value.items() if k != "note")


def _resolve_field(
    field_name: str, claims: list[ClaimView], now: datetime
) -> tuple[Resolution, list[Finding]]:
    spec = REGISTRY[FieldName(field_name)]
    winner = max(claims, key=_rank)
    findings: list[Finding] = []

    fresh = [c for c in claims if now - c.observed_at <= spec.ttl]
    groups: dict[tuple[tuple[str, Any], ...], list[ClaimView]] = {}
    for c in fresh:
        groups.setdefault(comparable(field_name, c.value), []).append(c)
    distinct_sources_agreeing = len(
        {c.source_id for c in groups.get(comparable(field_name, winner.value), [])}
    )
    # Any disagreement among active fresh claims counts, including two records of the same source
    # contradicting each other (older versions of a source are superseded at import time).
    disagreement = len(groups) > 1

    if disagreement and winner.method != Method.HUMAN:
        status = "conflict"
        detail = "; ".join(
            f"{_describe(field_name, cs[0].value)} (claims {', '.join(str(c.id) for c in cs)})"
            for cs in groups.values()
        )
        findings.append(Finding(field_name, "conflict", tuple(c.id for c in fresh), detail))
    elif now - winner.observed_at > spec.ttl:
        status = "stale"
        age = (now - winner.observed_at).days
        findings.append(
            Finding(
                field_name,
                "stale",
                (winner.id,),
                f"best claim is {age} days old (TTL {spec.ttl.days} days)",
            )
        )
    elif winner.value.get("type") == "unknown" or winner.value.get("status") == "unknown":
        status = "unverifiable"
        findings.append(
            Finding(
                field_name,
                "unverifiable",
                (winner.id,),
                f"no usable value: {winner.value.get('note') or 'not stated by source'}",
            )
        )
    elif winner.method != Method.HUMAN and winner.confidence < LOW_CONFIDENCE:
        status = "unverifiable"
        label = winner.meta.get("review_status") or f"confidence {winner.confidence:.2f}"
        findings.append(
            Finding(
                field_name,
                "unverifiable",
                (winner.id,),
                f"source rates this '{label}': needs a human check",
            )
        )
    elif winner.method == Method.HUMAN or distinct_sources_agreeing >= 2:
        status = "verified"
    else:
        status = "single_source"

    # URL hygiene issues recorded at import time on the winning booking_url claim.
    if field_name == FieldName.BOOKING_URL:
        for issue in winner.meta.get("url_issues", []):
            kind = "noncanonical_url" if issue["code"] == "noncanonical_path" else "invalid"
            original = winner.meta.get("original_url", winner.value.get("url"))
            findings.append(
                Finding(field_name, kind, (winner.id,), f"{issue['detail']}: {original}")
            )

    return Resolution(field_name, winner.id, winner.value, status), findings


def reconcile(
    claims: list[ClaimView], venue: VenueContext, now: datetime
) -> tuple[list[Resolution], list[Finding]]:
    by_field: dict[str, list[ClaimView]] = {}
    for c in claims:
        if not c.superseded:
            by_field.setdefault(c.field, []).append(c)

    resolutions: list[Resolution] = []
    findings: list[Finding] = []
    for field_name in sorted(by_field):
        res, fs = _resolve_field(field_name, by_field[field_name], now)
        resolutions.append(res)
        findings.extend(fs)

    resolved = {r.field: r for r in resolutions}

    # Cross-field: the booking link's platform must match the stated provider.
    provider = resolved.get(FieldName.RESERVATION_PROVIDER)
    booking = resolved.get(FieldName.BOOKING_URL)
    if provider and booking and provider.value["provider"] != booking.value["provider"]:
        findings.append(
            Finding(
                FieldName.RESERVATION_PROVIDER,
                "conflict",
                (provider.claim_id, booking.claim_id),
                f"provider says {provider.value['provider']} but booking link is on "
                f"{booking.value['provider']}",
            )
        )

    # A release rule without a venue time zone cannot produce an exact opening time.
    rule = resolved.get(FieldName.RELEASE_RULE)
    if rule and rule.value.get("type") != "unknown" and not venue.time_zone:
        findings.append(
            Finding(
                FieldName.RELEASE_RULE,
                "invalid",
                (rule.claim_id,),
                "venue has no time zone, so the exact opening time cannot be computed",
            )
        )

    return resolutions, findings
