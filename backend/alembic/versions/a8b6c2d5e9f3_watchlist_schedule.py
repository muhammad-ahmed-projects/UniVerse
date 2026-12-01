"""watchlist flag on people, restricted-area schedule

Revision ID: a8b6c2d5e9f3
Revises: f7a5b1c4d8e2
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a8b6c2d5e9f3"
down_revision: str | None = "f7a5b1c4d8e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("people", sa.Column("is_blocked", sa.Boolean(), server_default=sa.false(), nullable=False))
    for column in (
        sa.Column("schedule_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("schedule_start", sa.String(5), server_default="18:00", nullable=False),
        sa.Column("schedule_end", sa.String(5), server_default="08:00", nullable=False),
        sa.Column("schedule_days", sa.String(7), server_default="0123456", nullable=False),
    ):
        op.add_column("camera_settings", column)


def downgrade() -> None:
    for name in ("schedule_days", "schedule_end", "schedule_start", "schedule_enabled"):
        op.drop_column("camera_settings", name)
    op.drop_column("people", "is_blocked")
