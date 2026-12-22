"""Each person's own two lists: want to try, and been.

Revision ID: a9c1e3f5b7d8
Revises: f7b9d1e3a5c6
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "a9c1e3f5b7d8"
down_revision = "f7b9d1e3a5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "my_places",
        sa.Column(
            "user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "venue_id",
            UUID(as_uuid=True),
            sa.ForeignKey("venues.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("list", sa.Text, nullable=False),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("list IN ('want', 'been')", name="ck_my_places_list"),
    )


def downgrade() -> None:
    op.drop_table("my_places")
