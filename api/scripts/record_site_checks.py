"""Record facts read from venues' own websites (data/site_checks/*.json) as claims, then reconcile.

Each file lists, per venue, the page read and short verbatim quotes. Claims are written with the
file's method (``llm`` when an AI agent read the page) and the quote as evidence, so they outrank
bulk imports but never a human check.

uv run python -m scripts.record_site_checks ../data/site_checks/2026-12-21.json
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.domain.fields import FieldName, Method
from app.infra.db import make_engine, make_sessionmaker
from app.infra.models import Venue
from app.ingest.claims import add_claim, upsert_source
from app.ingest.reconcile_job import reconcile_venue


async def main(doc: dict[str, Any], path: Path) -> None:
    method = Method(doc["method"])
    observed = datetime.fromisoformat(doc["checked_on"]).replace(hour=20, tzinfo=UTC)
    engine = make_engine()
    sm = make_sessionmaker(engine)
    report: dict[str, object] = {}
    try:
        async with sm() as s, s.begin():
            for v in doc["venues"]:
                venue = (
                    await s.execute(
                        select(Venue).where(func.lower(Venue.name) == v["name"].lower())
                    )
                ).scalar_one_or_none()
                if venue is None:
                    report[v["name"]] = "venue not found"
                    continue
                quotes = "\n".join(f["evidence"] for f in v["facts"])
                source_id, _ = await upsert_source(
                    s,
                    kind="venue_site",
                    url=v["url"],
                    content_sha256=hashlib.sha256(quotes.encode()).hexdigest(),
                    http_status=200,
                )
                added = 0
                for f in v["facts"]:
                    cid = await add_claim(
                        s,
                        venue_id=venue.id,
                        field=FieldName(f["field"]),
                        value=f["value"],
                        source_id=source_id,
                        method=method,
                        observed_at=observed,
                        confidence=0.85,
                        evidence=f["evidence"],
                        meta={"checked_on": doc["checked_on"], "how": doc["how"]},
                        actor="site_check",
                        source_ref=f"{path.name}:{f['field']}",
                    )
                    added += cid is not None
                report[v["name"]] = {
                    "claims": added,
                    "reconcile": await reconcile_venue(s, venue.id),
                }
        print(json.dumps(report, indent=2, default=str))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    p = Path(sys.argv[1])
    asyncio.run(main(json.loads(p.read_text()), p))
