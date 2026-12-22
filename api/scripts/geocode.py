"""Enqueue a geocode_venue job for every venue without coordinates, then drain the queue.

Offline by default: venues have no street address, so the Census geocoder is skipped and the
city-centroid fallback places them approximately. Nominatim is only used if GEOCODER_CONTACT is set.

uv run python -m scripts.geocode
"""

from __future__ import annotations

import asyncio
import json

from sqlalchemy import func, select

from app.infra import queue
from app.infra.db import make_engine, make_sessionmaker
from app.infra.logging import configure_logging
from app.infra.models import Venue
from app.infra.worker import run_worker


async def main() -> None:
    configure_logging()
    engine = make_engine()
    sessionmaker = make_sessionmaker(engine)
    try:
        async with sessionmaker() as s, s.begin():
            ids = (await s.execute(select(Venue.id).where(Venue.lat.is_(None)))).scalars().all()
            for vid in ids:
                await queue.enqueue(
                    s, "geocode_venue", {"venue_id": str(vid)}, dedupe_key=f"geocode:{vid}"
                )
        await run_worker(sessionmaker, drain=True)
        async with sessionmaker() as s:
            rows = await s.execute(
                select(Venue.geocode_source, func.count()).group_by(Venue.geocode_source)
            )
            print(json.dumps({str(k): v for k, v in rows.all()}, indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
