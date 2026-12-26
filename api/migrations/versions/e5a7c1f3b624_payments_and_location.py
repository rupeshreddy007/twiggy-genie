"""payments: how an order is paid, and online payment attempts

Revision ID: e5a7c1f3b624
Revises: d4f6b0e2a513
"""

import sqlalchemy as sa
from alembic import op

revision = "e5a7c1f3b624"
down_revision = "d4f6b0e2a513"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("payment_method", sa.Text(), server_default="cod",
                                      nullable=False))
    op.add_column("orders", sa.Column("payment_ref", sa.Text(), nullable=True))
    op.add_column("orders", sa.Column("refund_ref", sa.Text(), nullable=True))
    op.create_table(
        "payments",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("confirmation_id", sa.Text(),
                  sa.ForeignKey("confirmations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), server_default="created", nullable=False),
        sa.Column("payment_ref", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.CheckConstraint("status in ('created','paid','refunded','refund_failed')",
                           name="payments_status"),
    )


def downgrade() -> None:
    op.drop_table("payments")
    op.drop_column("orders", "refund_ref")
    op.drop_column("orders", "payment_ref")
    op.drop_column("orders", "payment_method")
