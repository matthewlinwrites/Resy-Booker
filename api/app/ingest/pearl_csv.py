"""Row model for Pearl's open release-window dataset (CC BY 4.0).

https://joinpearl.co/data/restaurant-release-windows.csv
"""

from __future__ import annotations

import csv
import io
from datetime import date, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, field_validator

PEARL_CSV_URL = "https://joinpearl.co/data/restaurant-release-windows.csv"
PEARL_LICENSE = "CC-BY-4.0"

# Pearl's own review status -> our prior confidence in the imported claim.
REVIEW_CONFIDENCE = {"verified": 0.8, "partial": 0.6, "unresolved": 0.3}

_TZ_COUNTRY = {
    "America/Toronto": "CA",
    "America/Vancouver": "CA",
    "America/Montreal": "CA",
    "Europe/Dublin": "IE",
    "Asia/Hong_Kong": "HK",
}


class PearlRow(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    venue: str
    city: str
    platform: str | None = None
    days_ahead: int | None = None
    release_time_local: time | None = None
    time_zone: str | None = None
    schedule: str | None = None
    review_status: str | None = None
    last_reviewed: date | None = None
    source_url: str | None = None
    public_source_audit: str | None = None
    verification_status: str | None = None
    verified_on: date | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_to_none(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("time_zone")
    @classmethod
    def _valid_tz(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA time zone {v!r}") from exc
        return v

    @field_validator("platform")
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.lower() if v else v

    @property
    def country(self) -> str | None:
        if self.time_zone is None:
            return None
        if self.time_zone in _TZ_COUNTRY:
            return _TZ_COUNTRY[self.time_zone]
        return "US" if self.time_zone.startswith(("America/", "Pacific/Honolulu")) else None

    @property
    def confidence(self) -> float:
        return REVIEW_CONFIDENCE.get((self.review_status or "").lower(), 0.5)


def parse_rows(content: bytes) -> tuple[list[tuple[int, PearlRow]], list[tuple[int, str]]]:
    """Parse the CSV into (line_no, row) pairs plus (line_no, error) for rows that fail."""
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    rows: list[tuple[int, PearlRow]] = []
    errors: list[tuple[int, str]] = []
    for line_no, raw in enumerate(reader, start=2):
        try:
            rows.append((line_no, PearlRow.model_validate(raw)))
        except ValueError as exc:
            errors.append((line_no, str(exc)))
    return rows, errors
