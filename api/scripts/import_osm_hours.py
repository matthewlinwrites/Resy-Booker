"""Record OpenStreetMap ``opening_hours`` for venues we matched to OSM, as claims.

Venues are matched by the osm_id recorded on their earlier claims (from import_discovered).
Values our parser doesn't understand are skipped, never guessed at.

uv run python -m scripts.import_osm_hours osm.json [more.json ...]
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.domain.fields import FieldName, Method
from app.domain.hours import parse
from app.infra.db import make_engine, make_sessionmaker
from app.infra.models import Claim
from app.ingest.claims import add_claim, upsert_source
from app.ingest.reconcile_job import reconcile_venue


def load(paths: list[Path]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for p in paths:
        for e in json.loads(p.read_text())["elements"]:
            out[f"{e['type']}/{e['id']}"] = e.get("tags", {})
    return out


async def main(paths: list[Path]) -> None:
    tags = load(paths)
    engine = make_engine()
    sm = make_sessionmaker(engine)
    stats = {"venues": 0, "with_hours": 0, "unparsed": 0, "claims": 0}
    now = datetime.now(UTC)
    try:
        async with sm() as s, s.begin():
            rows = (
                await s.execute(
                    select(Claim.venue_id, Claim.meta["osm_id"].astext)
                    .where(Claim.meta["osm_id"].astext.is_not(None))
                    .distinct()
                )
            ).all()
            for venue_id, osm_id in rows:
                stats["venues"] += 1
                raw = (tags.get(osm_id) or {}).get("opening_hours", "").strip()
                if not raw:
                    continue
                stats["with_hours"] += 1
                if parse(raw) is None:
                    stats["unparsed"] += 1
                    continue
                url = f"https://www.openstreetmap.org/{osm_id}"
                src, _ = await upsert_source(
                    s,
                    kind="osm",
                    url=url,
                    content_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                    license="ODbL-1.0",
                )
                cid = await add_claim(
                    s,
                    venue_id=venue_id,
                    field=FieldName.OPENING_HOURS,
                    value={"osm": raw},
                    source_id=src,
                    method=Method.IMPORT,
                    observed_at=now,
                    confidence=0.6,  # volunteer-maintained; can lag a menu or season change
                    evidence=f"opening_hours={raw}",
                    meta={"osm_id": osm_id},
                    actor="import_osm_hours",
                    source_ref=f"osm:{osm_id}:opening_hours",
                )
                if cid is not None:
                    stats["claims"] += 1
                    await reconcile_venue(s, venue_id)
        print(stats)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main([Path(a) for a in sys.argv[1:]]))
