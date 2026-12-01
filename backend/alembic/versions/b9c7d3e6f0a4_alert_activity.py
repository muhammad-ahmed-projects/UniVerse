"""alerts cover a whole activity: ongoing, ended_at, events

Revision ID: b9c7d3e6f0a4
Revises: a8b6c2d5e9f3
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b9c7d3e6f0a4"
down_revision: str | None = "a8b6c2d5e9f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("alerts", sa.Column("ongoing", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("alerts", sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("alerts", sa.Column("events", sa.JSON(), nullable=True))


def downgrade() -> None:
    for name in ("events", "ended_at", "ongoing"):
        op.drop_column("alerts", name)
