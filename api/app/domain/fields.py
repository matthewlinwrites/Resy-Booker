"""Field registry: every fact the service tracks, its value schema, freshness TTL and precedence.

A *claim* is one observation of one field for one venue from one source. Values are validated
against the schemas here before they are stored, and resolution (app.domain.reconcile) uses the
TTLs and method ranks defined here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, time, timedelta
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator


class FieldName(StrEnum):
    RESERVATION_PROVIDER = "reservation_provider"
    BOOKING_URL = "booking_url"
    RELEASE_RULE = "release_rule"
    PARTY_SIZE = "party_size"
    WALK_INS = "walk_ins"
    RESY_CREDIT = "resy_credit"
    CUISINE = "cuisine"
    OPENING_HOURS = "opening_hours"


class Provider(StrEnum):
    RESY = "resy"
    TOCK = "tock"
    OPENTABLE = "opentable"
    SEVENROOMS = "sevenrooms"
    PHONE = "phone"
    WALK_IN_ONLY = "walk_in_only"
    NONE = "none"


class Method(StrEnum):
    """How a claim was produced. Higher rank wins during resolution."""

    IMPORT = "import"  # bulk dataset import (e.g. Pearl's CC BY 4.0 CSV)
    REGEX = "regex"  # deterministic extraction from a venue's own website
    LLM = "llm"  # model extraction with a verbatim evidence quote
    HUMAN = "human"  # a reviewer looked at the source and recorded the fact


METHOD_RANK: dict[Method, int] = {
    Method.IMPORT: 1,
    Method.REGEX: 2,
    Method.LLM: 2,
    Method.HUMAN: 3,
}


class _Value(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderValue(_Value):
    provider: Provider


class BookingUrlValue(_Value):
    url: str
    provider: Provider
    provider_venue_id: str | None = None


class RollingRule(_Value):
    """Tables open a fixed number of days before the dining date."""

    type: Literal["rolling"] = "rolling"
    days_ahead: int = Field(ge=0, le=400)
    time_local: time | None = None
    note: str | None = None


class MonthlyRule(_Value):
    """On day D of each month, the whole month N months ahead opens."""

    type: Literal["monthly"] = "monthly"
    day_of_month: int = Field(ge=1, le=31)
    months_ahead: int = Field(ge=0, le=12)
    time_local: time | None = None
    note: str | None = None


class NthWeekdayRule(_Value):
    """On the Nth <weekday> of each month (weekday: Monday=0), a month N months ahead opens."""

    type: Literal["nth_weekday"] = "nth_weekday"
    n: int = Field(ge=1, le=5)
    weekday: int = Field(ge=0, le=6)
    months_ahead: int = Field(ge=0, le=12)
    time_local: time | None = None
    note: str | None = None


class UnknownRule(_Value):
    type: Literal["unknown"] = "unknown"
    note: str | None = None


ReleaseRule = Annotated[
    RollingRule | MonthlyRule | NthWeekdayRule | UnknownRule, Field(discriminator="type")
]


class PartySizeValue(_Value):
    min: int = Field(ge=1, le=100)
    max: int = Field(ge=1, le=100)
    large_party_contact: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _min_le_max(self) -> PartySizeValue:
        if self.min > self.max:
            raise ValueError(f"min party size {self.min} exceeds max {self.max}")
        return self


class WalkInsValue(_Value):
    accepted: bool
    note: str | None = None


class ResyCreditValue(_Value):
    """Amex Resy credit eligibility as shown on Resy at the time a human checked.

    Since Aug 2026 a venue must be flagged eligible on Resy at the time of purchase, and
    eligibility can change at any time, so this is only ever recorded by a human, never inferred.
    """

    status: Literal["eligible", "not_eligible", "unknown"]
    note: str | None = None


class CuisineValue(_Value):
    """Broad groups for filtering (e.g. ["Japanese"]) plus the source's own tags."""

    groups: list[str] = Field(min_length=1, max_length=8)
    tags: list[str] = Field(default_factory=list, max_length=16)


@dataclass(frozen=True)
class FieldSpec:
    name: FieldName
    adapter: TypeAdapter[Any]
    ttl: timedelta
    human_only: bool = False


class OpeningHoursValue(_Value):
    """Weekly hours in OpenStreetMap opening_hours syntax, plus one-off closed dates."""

    osm: str = Field(min_length=1, max_length=255)
    closed_dates: list[date] = Field(default_factory=list, max_length=60)
    note: str | None = None

    @field_validator("osm")
    @classmethod
    def _parses(cls, v: str) -> str:
        from app.domain.hours import parse  # local: hours imports nothing from here

        if parse(v) is None:
            raise ValueError(f"opening_hours not understood: {v!r}")
        return v


REGISTRY: dict[FieldName, FieldSpec] = {
    spec.name: spec
    for spec in [
        FieldSpec(FieldName.RESERVATION_PROVIDER, TypeAdapter(ProviderValue), timedelta(days=90)),
        FieldSpec(FieldName.BOOKING_URL, TypeAdapter(BookingUrlValue), timedelta(days=90)),
        FieldSpec(FieldName.RELEASE_RULE, TypeAdapter(ReleaseRule), timedelta(days=30)),
        FieldSpec(FieldName.PARTY_SIZE, TypeAdapter(PartySizeValue), timedelta(days=60)),
        FieldSpec(FieldName.WALK_INS, TypeAdapter(WalkInsValue), timedelta(days=60)),
        FieldSpec(
            FieldName.RESY_CREDIT, TypeAdapter(ResyCreditValue), timedelta(days=14), human_only=True
        ),
        FieldSpec(FieldName.CUISINE, TypeAdapter(CuisineValue), timedelta(days=365)),
        # Hours drift (seasonal, new owners): treat anything over ~6 months as stale.
        FieldSpec(FieldName.OPENING_HOURS, TypeAdapter(OpeningHoursValue), timedelta(days=180)),
    ]
}


class ClaimRejected(ValueError):
    pass


def validate_claim_value(field: FieldName | str, raw: Any, method: Method | str) -> dict[str, Any]:
    """Validate a raw value for a field and return its canonical JSON form."""
    spec = REGISTRY[FieldName(field)]
    if spec.human_only and Method(method) is not Method.HUMAN:
        raise ClaimRejected(f"{spec.name} can only be recorded by a human reviewer")
    parsed = spec.adapter.validate_python(raw)
    result: dict[str, Any] = spec.adapter.dump_python(parsed, mode="json")
    return result


def comparable(field: FieldName | str, value: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    """Normalize a stored value for equality checks across sources (free-text notes ignored)."""
    items = {k: v for k, v in value.items() if k != "note"}
    if FieldName(field) is FieldName.BOOKING_URL:
        items.pop("provider_venue_id", None)
        url = str(items.get("url", "")).rstrip("/").lower()
        # Resy's old San Francisco code: /cities/sf/<slug> and /cities/sf/venues/<slug> are the
        # same page as /cities/san-francisco-ca/venues/<slug> (seen for Pearl, Prubechu, Flour +
        # Water). Only SF: the other short codes aren't confirmed, so they still count as different.
        url = re.sub(
            r"resy\.com/cities/sf/(?:venues/)?", "resy.com/cities/san-francisco-ca/venues/", url
        )
        items["url"] = url
    if FieldName(field) is FieldName.CUISINE:
        # Sources agree if they put the venue in the same groups; their raw tags may differ.
        items = {"groups": sorted(items.get("groups", []))}
    # Lists become tuples so the result can be used as a dict key.
    return tuple(sorted((k, tuple(v) if isinstance(v, list) else v) for k, v in items.items()))
