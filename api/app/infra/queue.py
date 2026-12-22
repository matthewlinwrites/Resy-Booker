"""A small Postgres-backed job queue.

* enqueue is idempotent via an optional dedupe_key (ON CONFLICT DO NOTHING)
* claim uses SELECT ... FOR UPDATE SKIP LOCKED so many workers never take the same job
* failures retry with exponential backoff until max_attempts, then park as 'failed'
* jobs stuck in 'running' past the visibility timeout (worker crashed) are requeued
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.models import Job
from app.settings import settings


@dataclass(frozen=True)
class ClaimedJob:
    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


async def enqueue(
    session: AsyncSession,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    dedupe_key: str | None = None,
    run_after: datetime | None = None,
    max_attempts: int | None = None,
) -> int | None:
    """Insert a job. Returns its id, or None if a job with this dedupe_key already exists."""
    values: dict[str, Any] = {
        "kind": kind,
        "payload": payload or {},
        "dedupe_key": dedupe_key,
        "max_attempts": max_attempts or settings.job_max_attempts,
    }
    if run_after is not None:
        values["run_after"] = run_after
    stmt = (
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(Job.id)
    )
    job_id: int | None = (await session.execute(stmt)).scalar_one_or_none()
    return job_id


_CLAIM_SQL = text(
    """
    UPDATE jobs SET status = 'running', locked_by = :worker, locked_at = now(),
                    attempts = attempts + 1
    WHERE id = (
        SELECT id FROM jobs
        WHERE status = 'queued' AND run_after <= now()
          AND (CAST(:kinds AS text[]) IS NULL OR kind = ANY(CAST(:kinds AS text[])))
        ORDER BY run_after, id
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id, kind, payload, attempts, max_attempts
    """
)


async def claim(
    session: AsyncSession, worker_id: str, kinds: list[str] | None = None
) -> ClaimedJob | None:
    row = (await session.execute(_CLAIM_SQL, {"worker": worker_id, "kinds": kinds})).first()
    if row is None:
        return None
    return ClaimedJob(
        id=row.id,
        kind=row.kind,
        payload=row.payload,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
    )


async def complete(
    session: AsyncSession, job_id: int, result: dict[str, Any] | None = None
) -> None:
    await session.execute(
        text(
            "UPDATE jobs SET status = 'done', finished_at = now(), locked_by = NULL, "
            "locked_at = NULL, result = CAST(:result AS jsonb), last_error = NULL WHERE id = :id"
        ),
        {"id": job_id, "result": _json(result)},
    )


def backoff(attempts: int) -> timedelta:
    """2s, 4s, 8s, ... capped at 10 minutes."""
    return timedelta(seconds=min(2**attempts, 600))


async def fail(session: AsyncSession, job: ClaimedJob, error: str) -> str:
    """Record a failure. Returns the job's new status ('queued' for retry, or 'failed')."""
    new_status = "queued" if job.attempts < job.max_attempts else "failed"
    await session.execute(
        text(
            """
            UPDATE jobs SET status = :status, last_error = :error, locked_by = NULL,
                            locked_at = NULL,
                            run_after = now() + make_interval(secs => :delay),
                            finished_at = CASE WHEN :status = 'failed' THEN now() END
            WHERE id = :id
            """
        ),
        {
            "id": job.id,
            "status": new_status,
            "error": error[:4000],
            "delay": backoff(job.attempts).total_seconds(),
        },
    )
    return new_status


async def requeue_stale(session: AsyncSession, timeout_seconds: int | None = None) -> int:
    """Return jobs whose worker died mid-run to the queue."""
    result = await session.execute(
        text(
            """
            UPDATE jobs SET status = 'queued', locked_by = NULL, locked_at = NULL,
                            last_error = 'requeued: visibility timeout exceeded'
            WHERE status = 'running'
              AND locked_at < now() - make_interval(secs => :timeout)
            """
        ),
        {"timeout": timeout_seconds or settings.job_visibility_timeout_seconds},
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def pending_count(session: AsyncSession) -> int:
    n = (
        await session.execute(
            text("SELECT count(*) FROM jobs WHERE status IN ('queued','running')")
        )
    ).scalar_one()
    return int(n)


def _json(value: dict[str, Any] | None) -> str | None:
    import json

    return None if value is None else json.dumps(value, default=str)
