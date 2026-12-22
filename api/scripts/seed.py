"""Import Pearl's CSV through the job queue, drain it, and print the resulting stats.

uv run python -m scripts.seed ../data/restaurant-release-windows.csv
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from app.infra import queue
from app.infra.db import make_engine, make_sessionmaker
from app.infra.logging import configure_logging
from app.infra.worker import run_worker
from app.stats import compute_stats


async def main(csv_path: Path) -> None:
    configure_logging()
    engine = make_engine()
    sessionmaker = make_sessionmaker(engine)
    try:
        async with sessionmaker() as s, s.begin():
            job_id = await queue.enqueue(s, "import_csv", {"path": str(csv_path)})
        print(f"enqueued import_csv job {job_id}", file=sys.stderr)
        await run_worker(sessionmaker, drain=True)
        async with sessionmaker() as s:
            print(json.dumps(await compute_stats(s), indent=2, default=str))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "../data/restaurant-release-windows.csv")
    asyncio.run(main(path.resolve()))
