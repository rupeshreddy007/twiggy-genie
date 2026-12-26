"""memories: notes Genie keeps about a person

Revision ID: c3e5a9d1f402
Revises: 8b1f0c2d7a35
"""
import sqlalchemy as sa
from alembic import op

revision = "c3e5a9d1f402"
down_revision = "8b1f0c2d7a35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memories",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_memories_user_id", "memories", ["user_id"])


def downgrade() -> None:
    op.drop_table("memories")
