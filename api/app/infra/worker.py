"""Job worker. Each job runs in its own transaction; a failure rolls back that job's writes
and records the error in a separate transaction so retries start clean.

    python -m app.infra.worker            # run forever
    python -m app.infra.worker --drain    # exit once the queue is empty (used by `make seed`)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import socket
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra import queue
from app.infra.db import make_engine, make_sessionmaker
from app.infra.logging import configure_logging
from app.settings import settings

log = structlog.get_logger()

Handler = Callable[[AsyncSession, dict[str, Any]], Awaitable[dict[str, Any] | None]]


def default_handlers() -> dict[str, Handler]:
    from app.ingest.geocode import geocode_venue_job
    from app.ingest.import_csv import import_csv_job
    from app.ingest.reconcile_job import reconcile_venue_job

    return {
        "import_csv": import_csv_job,
        "reconcile_venue": reconcile_venue_job,
        "geocode_venue": geocode_venue_job,
    }


async def run_one(
    sessionmaker: async_sessionmaker[AsyncSession],
    handlers: dict[str, Handler],
    worker_id: str,
) -> bool:
    """Claim and run a single job. Returns False if there was nothing to do."""
    async with sessionmaker() as session, session.begin():
        job = await queue.claim(session, worker_id, kinds=list(handlers))
    if job is None:
        return False

    bound = log.bind(job_id=job.id, kind=job.kind, attempt=job.attempts)
    try:
        async with sessionmaker() as session, session.begin():
            result = await handlers[job.kind](session, job.payload)
            await queue.complete(session, job.id, result)
        bound.info("job.done", result=result)
    except Exception as exc:  # noqa: BLE001 - any handler error becomes a retry
        async with sessionmaker() as session, session.begin():
            status = await queue.fail(session, job, f"{exc!r}\n{traceback.format_exc()}")
        bound.warning("job.failed", error=repr(exc), new_status=status)
    return True


async def run_worker(
    sessionmaker: async_sessionmaker[AsyncSession],
    handlers: dict[str, Handler] | None = None,
    *,
    drain: bool = False,
    stop: asyncio.Event | None = None,
) -> None:
    handlers = handlers or default_handlers()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    stop = stop or asyncio.Event()
    log.info("worker.start", worker_id=worker_id, kinds=sorted(handlers), drain=drain)

    while not stop.is_set():
        async with sessionmaker() as session, session.begin():
            requeued = await queue.requeue_stale(session)
        if requeued:
            log.warning("worker.requeued_stale", count=requeued)

        did_work = await run_one(sessionmaker, handlers, worker_id)
        if did_work:
            continue
        if drain:
            async with sessionmaker() as session:
                if await queue.pending_count(session) == 0:
                    break
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_seconds)
    log.info("worker.stop", worker_id=worker_id)


async def _main(drain: bool) -> None:
    configure_logging()
    engine = make_engine()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        await run_worker(make_sessionmaker(engine), drain=drain, stop=stop)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--drain", action="store_true", help="exit when the queue is empty")
    asyncio.run(_main(parser.parse_args().drain))
