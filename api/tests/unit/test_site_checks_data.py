"""Every fact in data/site_checks/*.json must be one the app can store and use.

These files are hand-assembled from restaurants' own pages; a typo (a bad day name, "5pm" instead
of 17:00) would otherwise only show up as a crash halfway through recording, or as a venue that
silently reads "hours not known".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.cuisine import groups_for
from app.domain.fields import FieldName, Method, validate_claim_value
from app.domain.hours import parse

SITE_CHECKS = sorted((Path(__file__).resolve().parents[3] / "data" / "site_checks").glob("*.json"))
BOOKING_PLATFORMS = ("resy.com", "opentable.com", "exploretock.com", "sevenrooms.com")


def _facts() -> list[tuple[str, str, dict[str, Any], str]]:
    out = []
    for path in SITE_CHECKS:
        doc = json.loads(path.read_text())
        for v in doc["venues"]:
            for f in v["facts"]:
                out.append((path.name, v["name"], f, doc["method"]))
    return out


def test_site_check_files_exist() -> None:
    assert SITE_CHECKS, "data/site_checks is empty or moved"


@pytest.mark.parametrize("path", SITE_CHECKS, ids=lambda p: p.name)
def test_file_shape(path: Path) -> None:
    doc = json.loads(path.read_text())
    assert {"checked_on", "method", "how", "venues"} <= doc.keys()
    Method(doc["method"])
    keys = [(v["name"].lower(), (v.get("city") or "").lower()) for v in doc["venues"]]
    assert len(keys) == len(set(keys)), "a venue is listed twice"
    for v in doc["venues"]:
        # Guardrail: facts come from the restaurant's own site, never a booking platform's page.
        assert not any(p in v["url"] for p in BOOKING_PLATFORMS), v["name"]
        assert v["facts"], v["name"]


@pytest.mark.parametrize(
    ("file", "venue", "fact", "method"), _facts(), ids=lambda x: x if isinstance(x, str) else ""
)
def test_fact_is_valid(file: str, venue: str, fact: dict[str, Any], method: str) -> None:
    assert fact["evidence"].strip(), "every fact needs its quote"
    validate_claim_value(FieldName(fact["field"]), fact["value"], method)
    if fact["field"] == "opening_hours":
        assert parse(fact["value"]["osm"]) is not None, fact["value"]["osm"]
    if fact["field"] == "cuisine":
        assert fact["value"]["groups"] == groups_for(fact["value"]["tags"])
