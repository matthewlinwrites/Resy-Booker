"""Re-run reconciliation for every venue, e.g. after a change to how values are compared.

uv run python -m scripts.reconcile_all
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.infra.db import make_engine, make_sessionmaker
from app.infra.models import Venue
from app.ingest.reconcile_job import reconcile_venue


async def main() -> None:
    engine = make_engine()
    sm = make_sessionmaker(engine)
    try:
        async with sm() as s, s.begin():
            ids = (await s.execute(select(Venue.id))).scalars().all()
            for vid in ids:
                await reconcile_venue(s, vid)
        print(f"reconciled {len(ids)} venues")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
