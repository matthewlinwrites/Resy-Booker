from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra import queue
from app.infra.models import Job
from app.infra.worker import run_worker

pytestmark = pytest.mark.db

Maker = async_sessionmaker[AsyncSession]


async def test_enqueue_is_idempotent_on_dedupe_key(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        first = await queue.enqueue(s, "noop", {"a": 1}, dedupe_key="k1")
        second = await queue.enqueue(s, "noop", {"a": 2}, dedupe_key="k1")
        third = await queue.enqueue(s, "noop", {"a": 3})  # no key -> always inserted
    assert first is not None
    assert second is None
    assert third is not None


async def test_concurrent_claims_never_take_the_same_job(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        await queue.enqueue(s, "noop")
        await queue.enqueue(s, "noop")

    # Session A claims inside an open transaction (row lock held); B must skip it.
    async with sessionmaker() as a, sessionmaker() as b:
        await a.begin()
        await b.begin()
        job_a = await queue.claim(a, "worker-a")
        job_b = await queue.claim(b, "worker-b")
        job_c = await queue.claim(b, "worker-b")
        await a.commit()
        await b.commit()

    assert job_a is not None and job_b is not None
    assert job_a.id != job_b.id
    assert job_c is None


async def test_failures_retry_with_backoff_then_park(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        await queue.enqueue(s, "flaky", max_attempts=2)

    async with sessionmaker() as s, s.begin():
        job = await queue.claim(s, "w")
        assert job is not None
        assert await queue.fail(s, job, "boom 1") == "queued"

    async with sessionmaker() as s, s.begin():
        # Backoff pushed run_after into the future, so nothing is claimable yet.
        assert await queue.claim(s, "w") is None
        await s.execute(text("UPDATE jobs SET run_after = now()"))

    async with sessionmaker() as s, s.begin():
        job = await queue.claim(s, "w")
        assert job is not None and job.attempts == 2
        assert await queue.fail(s, job, "boom 2") == "failed"

    async with sessionmaker() as s:
        row = (await s.execute(select(Job))).scalar_one()
    assert row.status == "failed"
    assert row.last_error == "boom 2"
    assert row.finished_at is not None


async def test_stale_running_jobs_are_requeued(sessionmaker: Maker) -> None:
    async with sessionmaker() as s, s.begin():
        await queue.enqueue(s, "noop")
    async with sessionmaker() as s, s.begin():
        assert await queue.claim(s, "dead-worker") is not None
        await s.execute(text("UPDATE jobs SET locked_at = now() - interval '1 hour'"))
    async with sessionmaker() as s, s.begin():
        assert await queue.requeue_stale(s, timeout_seconds=60) == 1
        assert await queue.claim(s, "live-worker") is not None


async def test_worker_drains_queue_and_isolates_failures(sessionmaker: Maker) -> None:
    async def ok(session: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
        await session.execute(text("SELECT 1"))
        return {"echo": payload["n"]}

    async def broken(session: AsyncSession, payload: dict[str, Any]) -> None:
        raise RuntimeError("handler exploded")

    async with sessionmaker() as s, s.begin():
        await queue.enqueue(s, "ok", {"n": 1})
        await queue.enqueue(s, "ok", {"n": 2})
        await queue.enqueue(s, "broken", max_attempts=1)

    await run_worker(sessionmaker, {"ok": ok, "broken": broken}, drain=True)

    async with sessionmaker() as s:
        jobs = (await s.execute(select(Job).order_by(Job.id))).scalars().all()
    assert [j.status for j in jobs] == ["done", "done", "failed"]
    assert jobs[0].result == {"echo": 1}
    assert "handler exploded" in (jobs[2].last_error or "")
