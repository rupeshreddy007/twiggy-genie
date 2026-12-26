"""help: problem reports, ratings and a note for the rider

Revision ID: f6b8d2a4c735
Revises: e5a7c1f3b624
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f6b8d2a4c735"
down_revision = "e5a7c1f3b624"
branch_labels = None
depends_on = None

_now = sa.func.now()


def upgrade() -> None:
    op.add_column("orders", sa.Column("delivery_note", sa.Text(), nullable=True))
    op.create_table(
        "order_ratings",
        sa.Column("order_id", sa.Text(), sa.ForeignKey("orders.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("stars", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
        sa.CheckConstraint("stars between 1 and 5", name="ratings_stars"),
    )
    op.create_table(
        "support_tickets",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("order_id", sa.Text(), sa.ForeignKey("orders.id", ondelete="CASCADE"),
                  nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("items", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now, nullable=False),
        sa.CheckConstraint(
            "kind in ('late','missing_item','wrong_item','quality','payment','other')",
            name="tickets_kind",
        ),
        sa.CheckConstraint("status in ('open','resolved')", name="tickets_status"),
    )
    op.create_index("ix_tickets_user_created", "support_tickets", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_table("support_tickets")
    op.drop_table("order_ratings")
    op.drop_column("orders", "delivery_note")
