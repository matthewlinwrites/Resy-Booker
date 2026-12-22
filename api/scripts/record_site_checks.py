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
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.fields import FieldName, Method
from app.infra.db import make_engine, make_sessionmaker
from app.infra.models import Venue
from app.ingest.claims import add_claim, upsert_source
from app.ingest.reconcile_job import reconcile_venue


async def record(s: AsyncSession, doc: dict[str, Any], file_name: str) -> dict[str, object]:
    """Write one site-check file's facts as claims and reconcile each venue it names.

    A venue is found by name, case ignored; when two venues share the name (Causwells has an SF
    and a Menlo Park location) the entry must give ``city`` too, or it is skipped and reported.
    """
    method = Method(doc["method"])
    observed = datetime.fromisoformat(doc["checked_on"]).replace(hour=20, tzinfo=UTC)
    report: dict[str, object] = {}
    for v in doc["venues"]:
        q = select(Venue).where(func.lower(Venue.name) == v["name"].lower())
        if v.get("city"):
            q = q.where(func.lower(Venue.city) == v["city"].lower())
        found = (await s.execute(q)).scalars().all()
        if not found:
            report[v["name"]] = "venue not found"
            continue
        if len(found) > 1:
            report[v["name"]] = f"ambiguous: {len(found)} venues have this name; add a city"
            continue
        venue = found[0]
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
                source_ref=f"{file_name}:{f['field']}",
            )
            added += cid is not None
        report[v["name"]] = {"claims": added, "reconcile": await reconcile_venue(s, venue.id)}
    return report


async def main(doc: dict[str, Any], path: Path) -> None:
    engine = make_engine()
    sm = make_sessionmaker(engine)
    try:
        async with sm() as s, s.begin():
            report = await record(s, doc, path.name)
        print(json.dumps(report, indent=2, default=str))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    p = Path(sys.argv[1])
    asyncio.run(main(json.loads(p.read_text()), p))
