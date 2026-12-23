"""Clean cuisine groups: one name per group, no non-cuisines.

Matches app/domain/cuisine.py as of this revision: "Breakfast And Brunch" becomes "Brunch",
"Indo Chinese" becomes Indian + Chinese, and "Restaurant", "Grill" and "Garlic" (a kind of place or
an ingredient) are dropped. A cuisine claim left with no group said nothing about the food, so it
is removed along with what was resolved from it. The raw source tags stay as they were.
Affected venues get a reconcile job, so disagreements that were only spelling close by themselves.

Revision ID: 72dc4953fba3
Revises: a9c1e3f5b7d8
"""

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "72dc4953fba3"
down_revision = "a9c1e3f5b7d8"
branch_labels = None
depends_on = None

# Frozen here on purpose: a migration must do the same thing whenever it runs.
RENAME: dict[str, tuple[str, ...]] = {
    "Breakfast And Brunch": ("Brunch",),
    "Indo Chinese": ("Indian", "Chinese"),
}
DROP = frozenset({"Restaurant", "Grill", "Garlic"})


def _clean(groups: list[str]) -> list[str]:
    out: list[str] = []
    for g in groups:
        if g in DROP:
            continue
        for n in RENAME.get(g, (g,)):
            if n not in out:
                out.append(n)
    return out


def _value(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else json.loads(raw)


def upgrade() -> None:
    conn = op.get_bind()
    venues: set[str] = set()
    empty: list[int] = []

    for cid, vid, raw in conn.execute(
        sa.text("SELECT id, venue_id, value FROM claims WHERE field = 'cuisine'")
    ):
        value = _value(raw)
        groups = _clean(value.get("groups", []))
        if groups == value.get("groups"):
            continue
        venues.add(str(vid))
        if not groups:
            empty.append(cid)
            continue
        conn.execute(
            sa.text("UPDATE claims SET value = CAST(:v AS jsonb) WHERE id = :id"),
            {"v": json.dumps({**value, "groups": groups}), "id": cid},
        )

    for vid, raw in conn.execute(
        sa.text("SELECT venue_id, value FROM resolved_fields WHERE field = 'cuisine'")
    ):
        value = _value(raw)
        groups = _clean(value.get("groups", []))
        if groups == value.get("groups"):
            continue
        venues.add(str(vid))
        if groups:
            conn.execute(
                sa.text(
                    "UPDATE resolved_fields SET value = CAST(:v AS jsonb) "
                    "WHERE venue_id = :vid AND field = 'cuisine'"
                ),
                {"v": json.dumps({**value, "groups": groups}), "vid": vid},
            )

    if empty:
        ids = {"ids": empty}
        conn.execute(sa.text("DELETE FROM resolved_fields WHERE claim_id = ANY(:ids)"), ids)
        conn.execute(
            sa.text("UPDATE claims SET superseded_by = NULL WHERE superseded_by = ANY(:ids)"), ids
        )
        conn.execute(
            sa.text(
                "UPDATE discrepancies SET resolution_claim_id = NULL "
                "WHERE resolution_claim_id = ANY(:ids)"
            ),
            ids,
        )
        conn.execute(sa.text("DELETE FROM claims WHERE id = ANY(:ids)"), ids)

    for vid in sorted(venues):
        conn.execute(
            sa.text(
                "INSERT INTO jobs (kind, payload) VALUES ('reconcile_venue', CAST(:p AS jsonb))"
            ),
            {"p": json.dumps({"venue_id": vid})},
        )


def downgrade() -> None:
    # A data cleanup: the old labels were wrong, so there is nothing worth putting back.
    pass
