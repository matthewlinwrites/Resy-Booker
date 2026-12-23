"""End-to-end: Pearl CSV rows -> claims -> reconcile -> discrepancies -> REST API.

The fixture is 9 real rows from Pearl's CC BY 4.0 dataset (see data/LICENSE-DATA.md), chosen
because they exercise real problems: a duplicated venue with contradictory data (Liath), a
booking link pinned to a past date (Sushi Nishinokaze), a missing time zone (Roux 30A), a
monthly schedule (Lazy Bear) and an Unresolved row (Bottega).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra import queue
from app.infra.models import Claim, Discrepancy, Job, Venue
from app.infra.worker import run_worker
from app.ingest.import_csv import import_csv
from app.ingest.reconcile_job import reconcile_venue
from app.main import create_app
from app.settings import settings
from tests.integration.helpers import register

pytestmark = pytest.mark.db

Maker = async_sessionmaker[AsyncSession]
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "pearl_sample.csv"
TODAY = date(2026, 12, 19)
NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)
ADMIN = "admin@example.com"


async def _import_and_reconcile(maker: Maker, content: bytes) -> dict[str, Any]:
    async with maker() as s, s.begin():
        stats = await import_csv(s, content, today=TODAY)
    async with maker() as s, s.begin():
        for vid in (await s.execute(select(Venue.id))).scalars():
            await reconcile_venue(s, vid, now=NOW)
    return stats


async def _open(maker: Maker) -> set[tuple[str, str, str]]:
    async with maker() as s:
        rows = await s.execute(
            select(Venue.name, Discrepancy.field, Discrepancy.kind)
            .join(Venue, Venue.id == Discrepancy.venue_id)
            .where(Discrepancy.status == "open")
        )
        return {tuple(r) for r in rows.all()}  # type: ignore[misc]


async def test_import_finds_the_real_problems(sessionmaker: Maker) -> None:
    stats = await _import_and_reconcile(sessionmaker, FIXTURE.read_bytes())

    assert stats["rows"] == 9
    assert stats["venues_created"] == 8  # the two Liath rows are one venue
    assert stats["matched_fuzzy"] == 1
    assert stats["row_errors"] == 0

    assert await _open(sessionmaker) == {
        ("Liath", "release_rule", "conflict"),  # 41 vs 42 days
        ("Liath", "reservation_provider", "conflict"),  # sevenrooms vs tock
        ("Sushi Nishinokaze", "booking_url", "invalid"),  # ?date=2025-05-26
        ("Jupiter", "booking_url", "invalid"),  # ?date=2026-12-11
        ("Roux 30A", "release_rule", "invalid"),  # no time zone
        ("Bottega", "release_rule", "unverifiable"),  # Pearl: Unresolved
    }


async def test_reimport_is_a_noop(sessionmaker: Maker) -> None:
    content = FIXTURE.read_bytes()
    await _import_and_reconcile(sessionmaker, content)
    again = await _import_and_reconcile(sessionmaker, content)
    assert again["claims_created"] == 0
    assert again["venues_created"] == 0
    async with sessionmaker() as s:
        assert (await s.execute(select(func.count()).select_from(Venue))).scalar_one() == 8


async def test_new_dataset_version_supersedes_old_claims(sessionmaker: Maker) -> None:
    content = FIXTURE.read_bytes()
    await _import_and_reconcile(sessionmaker, content)
    updated = content.replace(b"Georgia Boy,Atlanta,resy,27,", b"Georgia Boy,Atlanta,resy,30,")
    stats = await _import_and_reconcile(sessionmaker, updated)
    assert stats["claims_superseded"] > 0

    async with sessionmaker() as s:
        venue = (await s.execute(select(Venue).where(Venue.name == "Georgia Boy"))).scalar_one()
        rules = (
            (
                await s.execute(
                    select(Claim).where(Claim.venue_id == venue.id, Claim.field == "release_rule")
                )
            )
            .scalars()
            .all()
        )
    active = [c for c in rules if c.superseded_by is None]
    assert len(rules) == 2 and len(active) == 1
    assert active[0].value["days_ahead"] == 30
    assert ("Georgia Boy", "release_rule", "conflict") not in await _open(sessionmaker)


async def test_import_runs_through_the_job_queue(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        await queue.enqueue(s, "import_csv", {"path": str(FIXTURE), "region": "all"})
    await run_worker(sessionmaker, drain=True)
    async with sessionmaker() as s:
        jobs = (await s.execute(select(Job.kind, Job.status))).all()
    assert ("import_csv", "done") in jobs
    assert sum(1 for k, st in jobs if k == "reconcile_venue" and st == "done") == 8
    assert all(st == "done" for _, st in jobs)


async def test_import_job_keeps_only_the_configured_regions(
    sessionmaker: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "region", "california,new_york")
    async with sessionmaker() as s, s.begin():
        await queue.enqueue(s, "import_csv", {"path": str(FIXTURE)})
    await run_worker(sessionmaker, drain=True)
    async with sessionmaker() as s:
        names = set((await s.execute(select(Venue.name))).scalars())
        result = (await s.execute(select(Job.result).where(Job.kind == "import_csv"))).scalar_one()
    assert names == {"Lazy Bear", "Pearl 6101", "Jupiter"}
    assert result["regions"] == ["california", "new_york"]
    assert result["rows"] == 3 and result["rows_outside_region"] == 6


async def test_regions_endpoint_and_filter(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "region", "california,new_york")
    body = (await client.get("/v1/regions")).json()
    assert body["restricted"] is True
    assert [r["key"] for r in body["regions"]] == ["california", "new_york"]
    monkeypatch.setattr(settings, "region", "all")
    assert (await client.get("/v1/regions")).json() == {"restricted": False, "regions": []}

    ca = (await client.get("/v1/venues", params={"region": "california"})).json()
    assert {v["name"] for v in ca["items"]} == {"Lazy Bear", "Pearl 6101"}
    ny = (await client.get("/v1/venues", params={"region": "new_york"})).json()
    assert {v["name"] for v in ny["items"]} == {"Jupiter"}
    assert (await client.get("/v1/venues", params={"region": "mars"})).status_code == 422


@pytest.fixture
async def client(sessionmaker: Maker, monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    monkeypatch.setattr(settings, "admin_emails", ADMIN)
    await _import_and_reconcile(sessionmaker, FIXTURE.read_bytes())
    app = create_app()
    app.state.sessionmaker = sessionmaker
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def admin(client: httpx.AsyncClient) -> dict[str, str]:
    return await register(client, ADMIN, name="Matt")


@pytest.fixture
async def regular(client: httpx.AsyncClient) -> dict[str, str]:
    return await register(client, "partner@example.com", name="Partner")


async def test_health_and_stats(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    assert (await client.get("/readyz")).status_code == 200
    stats = (await client.get("/v1/stats")).json()
    assert stats["venues"]["total"] == 8
    assert stats["discrepancies_open"]["conflict"] == 2


async def test_search_and_detail(client: httpx.AsyncClient, admin: dict[str, str]) -> None:
    page = (await client.get("/v1/venues", params={"q": "liath"})).json()
    assert page["total"] == 1
    liath = page["items"][0]
    assert liath["open_discrepancies"] == 2
    assert liath["fields"]["release_rule"]["status"] == "conflict"

    fuzzy = (await client.get("/v1/venues", params={"q": "lazy bare"})).json()
    assert [v["name"] for v in fuzzy["items"]][:1] == ["Lazy Bear"]

    tock = (await client.get("/v1/venues", params={"provider": "tock"})).json()
    assert {v["name"] for v in tock["items"]} == {"Lazy Bear"}

    path = f"/v1/venues/{liath['id']}/claims"
    assert (await client.get(path)).status_code == 401  # the source trail is admin-only
    claims = (await client.get(path, headers=admin)).json()
    assert {c["source_license"] for c in claims} == {"CC-BY-4.0"}
    assert len([c for c in claims if c["field"] == "release_rule"]) == 2


async def test_writes_require_a_sign_in(client: httpx.AsyncClient) -> None:
    resp = await client.post("/v1/claims", json={})
    assert resp.status_code == 401
    # The old shared reviewer key is gone: it opens nothing.
    resp = await client.post("/v1/claims", json={}, headers={"X-Reviewer-Key": "dev-reviewer-key"})
    assert resp.status_code == 401


async def test_review_queue_is_admin_only(
    client: httpx.AsyncClient, admin: dict[str, str], regular: dict[str, str]
) -> None:
    path = "/v1/verification/discrepancies"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=regular)).status_code == 403
    page = (await client.get(path, headers=admin)).json()
    assert page["total"] > 0
    target = page["items"][0]
    resolve = f"{path}/{target['id']}/resolve"
    assert (
        await client.post(resolve, json={"action": "dismiss"}, headers=regular)
    ).status_code == 403
    venue_id = target["venue_id"]
    verify = await client.post("/v1/venues/verify", json={"venue_id": venue_id}, headers=regular)
    assert verify.status_code == 403
    assert (await client.post("/v1/venues/verify", json={"venue_id": venue_id})).status_code == 401
    me = (await client.get("/v1/auth/me", headers=admin)).json()
    assert me["is_admin"] is True
    assert (await client.get("/v1/auth/me", headers=regular)).json()["is_admin"] is False


async def test_only_admins_record_claims_and_are_credited(
    client: httpx.AsyncClient, admin: dict[str, str], regular: dict[str, str], sessionmaker: Maker
) -> None:
    jupiter = (await client.get("/v1/venues", params={"q": "jupiter"})).json()["items"][0]
    credit = {
        "venue_id": jupiter["id"],
        "source_url": "https://resy.com/cities/new-york-ny/venues/jupiter",
        "field": "resy_credit",
        "value": {"status": "eligible"},
        "reviewer": "spoofed",
    }
    # Others report the Resy Credit through /credit-report, which waits for an admin.
    assert (await client.post("/v1/claims", headers=regular, json=credit)).status_code == 403
    rule = credit | {"field": "release_rule", "value": {"type": "rolling", "days_ahead": 30}}
    assert (await client.post("/v1/claims", headers=regular, json=rule)).status_code == 403
    r = await client.post("/v1/claims", headers=admin, json=credit)
    assert r.status_code == 201, r.text
    async with sessionmaker() as s:
        actor = (
            await s.execute(select(Claim.actor).where(Claim.id == r.json()["claim_id"]))
        ).scalar_one()
    me = (await client.get("/v1/auth/me", headers=admin)).json()
    assert actor == (me["display_name"] or me["email"])  # the account, not the name sent


async def test_human_claim_settles_conflict(
    client: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    liath = (await client.get("/v1/venues", params={"q": "liath"})).json()["items"][0]
    resp = await client.post(
        "/v1/claims",
        headers=admin,
        json={
            "venue_id": liath["id"],
            "field": "release_rule",
            "value": {"type": "rolling", "days_ahead": 41, "time_local": "09:00"},
            "source_url": "https://www.liathrestaurant.com/reservations",
            "reviewer": "matt",
            "note": "Checked the restaurant's reservations page by hand",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["reconcile"]["fields"]["release_rule"] == "verified"

    conflicts = (
        await client.get(
            "/v1/verification/discrepancies", params={"kind": "conflict"}, headers=admin
        )
    ).json()
    assert [(d["venue_name"], d["field"]) for d in conflicts["items"]] == [
        ("Liath", "reservation_provider")
    ]


async def test_resy_credit_is_recorded_by_hand_and_filterable(
    client: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    jupiter = (await client.get("/v1/venues", params={"q": "jupiter"})).json()["items"][0]
    assert (await client.get("/v1/venues", params={"resy_credit": "eligible"})).json()["total"] == 0

    resp = await client.post(
        "/v1/claims",
        headers=admin,
        json={
            "venue_id": jupiter["id"],
            "field": "resy_credit",
            "value": {"status": "eligible"},
            "source_url": "https://resy.com/cities/new-york-ny/venues/jupiter",
            "reviewer": "matt",
        },
    )
    assert resp.status_code == 201, resp.text

    eligible = (await client.get("/v1/venues", params={"resy_credit": "eligible"})).json()
    assert [v["name"] for v in eligible["items"]] == ["Jupiter"]
    unknown = (await client.get("/v1/venues", params={"resy_credit": "unknown"})).json()
    assert unknown["total"] == 7


async def test_invalid_manual_claim_is_rejected(
    client: httpx.AsyncClient, admin: dict[str, str]
) -> None:
    jupiter = (await client.get("/v1/venues", params={"q": "jupiter"})).json()["items"][0]
    resp = await client.post(
        "/v1/claims",
        headers=admin,
        json={
            "venue_id": jupiter["id"],
            "field": "party_size",
            "value": {"min": 10, "max": 2},
            "source_url": "https://example.com",
            "reviewer": "matt",
        },
    )
    assert resp.status_code == 422


async def test_dismiss_discrepancy(client: httpx.AsyncClient, admin: dict[str, str]) -> None:
    page = await client.get(
        "/v1/verification/discrepancies", params={"kind": "invalid"}, headers=admin
    )
    items = page.json()["items"]
    target = next(d for d in items if d["venue_name"] == "Roux 30A")
    resp = await client.post(
        f"/v1/verification/discrepancies/{target['id']}/resolve",
        headers=admin,
        json={"action": "dismiss", "reviewer": "matt", "note": "tz added upstream"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "dismissed"
    again = await client.post(
        f"/v1/verification/discrepancies/{target['id']}/resolve",
        headers=admin,
        json={"action": "dismiss", "reviewer": "matt"},
    )
    assert again.status_code == 409


async def test_metrics_endpoint(
    client: httpx.AsyncClient, admin: dict[str, str], regular: dict[str, str]
) -> None:
    await client.get("/healthz")
    assert (await client.get("/metrics")).status_code == 401
    assert (await client.get("/metrics", headers=regular)).status_code == 403
    resp = await client.get("/metrics", headers=admin)
    assert resp.status_code == 200
    assert 'http_requests_total{method="GET",route="/healthz",status="200"}' in resp.text


async def test_queue_shows_only_open_and_closing_says_why(
    client: httpx.AsyncClient, admin: dict[str, str], sessionmaker: Maker
) -> None:
    path = "/v1/verification/discrepancies"
    before = (await client.get(path, headers=admin)).json()
    target = before["items"][0]
    done = await client.post(
        f"{path}/{target['id']}/resolve", json={"action": "acknowledge"}, headers=admin
    )
    assert done.json()["status"] == "acknowledged"
    after = (await client.get(path, headers=admin)).json()
    assert after["total"] == before["total"] - 1
    assert target["id"] not in {d["id"] for d in after["items"]}
    closed = (await client.get(path, params={"status": "acknowledged"}, headers=admin)).json()
    assert [d["id"] for d in closed["items"]] == [target["id"]]
    assert (await client.get(path, params={"status": "bogus"}, headers=admin)).status_code == 422

    # A manual check that settles the Liath conflict closes it as "fixed", not acknowledged.
    liath = (await client.get("/v1/venues", params={"q": "liath"})).json()["items"][0]
    await client.post(
        "/v1/claims",
        headers=admin,
        json={
            "venue_id": liath["id"],
            "field": "release_rule",
            "value": {"type": "rolling", "days_ahead": 41, "time_local": "09:00"},
            "source_url": "https://www.liathrestaurant.com/reservations",
        },
    )
    fixed = (await client.get(path, params={"status": "fixed"}, headers=admin)).json()["items"]
    assert ("Liath", "release_rule") in {(d["venue_name"], d["field"]) for d in fixed}

    # The database itself refuses anything outside the vocabulary.
    async with sessionmaker() as s:
        with pytest.raises(IntegrityError):
            await s.execute(
                update(Discrepancy).where(Discrepancy.id == target["id"]).values(status="closed")
            )
            await s.commit()


async def test_source_trail_is_hidden_from_regular_accounts(
    client: httpx.AsyncClient, regular: dict[str, str]
) -> None:
    liath = (await client.get("/v1/venues", params={"q": "liath"})).json()["items"][0]
    resp = await client.get(f"/v1/venues/{liath['id']}/claims", headers=regular)
    assert resp.status_code == 403
