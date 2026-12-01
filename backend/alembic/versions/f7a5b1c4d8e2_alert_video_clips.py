"""alert video clips

One short video (a few seconds before and after the event) per alert,
replacing evidence snapshots for new alerts. Old alerts keep their images.

Revision ID: f7a5b1c4d8e2
Revises: e6f4a0b3c5d7
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f7a5b1c4d8e2"
down_revision: str | None = "e6f4a0b3c5d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alert_clips",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("file_name", sa.String(64), nullable=False),
        sa.Column("poster_name", sa.String(64), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("event_seconds", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("alert_id", name="alert_clips_alert_id_key"),
    )


def downgrade() -> None:
    op.drop_table("alert_clips")
