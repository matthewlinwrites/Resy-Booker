"""One status vocabulary for everything an admin reviews, enforced by the database.

discrepancies:      open
                    fixed         the data changed and reconcile closed it
                    acknowledged  an admin agreed; nothing to change
                    dismissed     the finding was wrong
venue_submissions:  open | approved | rejected

Anything that isn't 'open' is closed; the review queue shows only 'open'.

Revision ID: e5a7c9d1f3b4
Revises: c3e5a7b9d1f2
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "e5a7c9d1f3b4"
down_revision = "c3e5a7b9d1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 'resolved' meant two things: reconcile auto-closing, or an admin's acknowledge.
    op.execute(
        "UPDATE discrepancies SET status = CASE WHEN resolved_by = 'system:reconcile' "
        "THEN 'fixed' ELSE 'acknowledged' END WHERE status = 'resolved'"
    )
    op.create_check_constraint(
        "ck_discrepancies_status",
        "discrepancies",
        "status IN ('open', 'fixed', 'acknowledged', 'dismissed')",
    )

    op.drop_constraint("ck_venue_submissions_status", "venue_submissions", type_="check")
    op.drop_index("uq_venue_submissions_pending_resy_id", table_name="venue_submissions")
    op.execute("UPDATE venue_submissions SET status = 'open' WHERE status = 'pending'")
    op.alter_column("venue_submissions", "status", server_default="open")
    op.create_check_constraint(
        "ck_venue_submissions_status",
        "venue_submissions",
        "status IN ('open', 'approved', 'rejected')",
    )
    op.create_index(
        "uq_venue_submissions_open_resy_id",
        "venue_submissions",
        ["resy_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("uq_venue_submissions_open_resy_id", table_name="venue_submissions")
    op.drop_constraint("ck_venue_submissions_status", "venue_submissions", type_="check")
    op.execute("UPDATE venue_submissions SET status = 'pending' WHERE status = 'open'")
    op.alter_column("venue_submissions", "status", server_default="pending")
    op.create_check_constraint(
        "ck_venue_submissions_status",
        "venue_submissions",
        "status IN ('pending', 'approved', 'rejected')",
    )
    op.create_index(
        "uq_venue_submissions_pending_resy_id",
        "venue_submissions",
        ["resy_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.drop_constraint("ck_discrepancies_status", "discrepancies", type_="check")
    op.execute(
        "UPDATE discrepancies SET status = 'resolved' WHERE status IN ('fixed', 'acknowledged')"
    )
