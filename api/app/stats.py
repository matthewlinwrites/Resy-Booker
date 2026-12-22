"""Demo metrics, all computed from the database (nothing hand-typed)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def _pairs(session: AsyncSession, sql: str) -> dict[str, int]:
    rows = (await session.execute(text(sql))).all()
    return {str(k) if k is not None else "null": int(v) for k, v in rows}


async def compute_stats(session: AsyncSession) -> dict[str, Any]:
    scalar = lambda sql: session.execute(text(sql))  # noqa: E731
    venues = (await scalar("SELECT count(*) FROM venues")).scalar_one()
    return {
        "venues": {
            "total": venues,
            "by_country": await _pairs(
                session, "SELECT country, count(*) FROM venues GROUP BY 1 ORDER BY 2 DESC"
            ),
            "with_time_zone": (
                await scalar("SELECT count(*) FROM venues WHERE time_zone IS NOT NULL")
            ).scalar_one(),
            "geocoded": (
                await scalar("SELECT count(*) FROM venues WHERE lat IS NOT NULL")
            ).scalar_one(),
            "external_ids": await _pairs(
                session, "SELECT system, count(*) FROM venue_external_ids GROUP BY 1"
            ),
        },
        "claims": {
            "by_field": await _pairs(session, "SELECT field, count(*) FROM claims GROUP BY 1"),
            "by_method": await _pairs(session, "SELECT method, count(*) FROM claims GROUP BY 1"),
        },
        "resolved_status": {
            row[0]: dict(row[1])
            for row in (
                await scalar(
                    """
                    SELECT field, jsonb_object_agg(status, n) FROM (
                      SELECT field, status, count(*) AS n FROM resolved_fields GROUP BY 1, 2
                    ) t GROUP BY field
                    """
                )
            ).all()
        },
        "release_rule_types": await _pairs(
            session,
            "SELECT value->>'type', count(*) FROM resolved_fields "
            "WHERE field = 'release_rule' GROUP BY 1",
        ),
        "providers": await _pairs(
            session,
            "SELECT value->>'provider', count(*) FROM resolved_fields "
            "WHERE field = 'reservation_provider' GROUP BY 1 ORDER BY 2 DESC",
        ),
        "resy_credit": await _pairs(
            session,
            "SELECT value->>'status', count(*) FROM resolved_fields "
            "WHERE field = 'resy_credit' GROUP BY 1",
        ),
        "credit_reports_open": (
            await scalar(
                "SELECT count(DISTINCT venue_id) FROM credit_reports WHERE status = 'open'"
            )
        ).scalar_one(),
        "discrepancies_open": await _pairs(
            session,
            "SELECT kind, count(*) FROM discrepancies WHERE status = 'open' "
            "GROUP BY 1 ORDER BY 2 DESC",
        ),
        "discrepancies_resolved": (
            await scalar("SELECT count(*) FROM discrepancies WHERE status <> 'open'")
        ).scalar_one(),
        # Pearl's own labels on its dataset, for comparison with our statuses.
        "pearl_source_labels": {
            "review_status": await _pairs(
                session,
                "SELECT meta->>'review_status', count(*) FROM claims "
                "WHERE field = 'release_rule' AND method = 'import' GROUP BY 1",
            ),
            "public_source_audit": await _pairs(
                session,
                "SELECT meta->>'public_source_audit', count(*) FROM claims "
                "WHERE field = 'release_rule' AND method = 'import' GROUP BY 1",
            ),
        },
        "jobs": await _pairs(session, "SELECT status, count(*) FROM jobs GROUP BY 1"),
    }
