"""accounts: google sign-in, emailed codes, login limits

Revision ID: 8b1f0c2d7a35
Revises: 4caa92d9c6e2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "8b1f0c2d7a35"
down_revision = "4caa92d9c6e2"
branch_labels = None
depends_on = None
AT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.Text(), nullable=True))
    op.create_unique_constraint("users_google_sub_key", "users", ["google_sub"])
    op.create_table(
        "auth_codes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("expires_at", AT, nullable=False),
        sa.Column("used_at", AT, nullable=True),
        sa.Column("created_at", AT, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("purpose in ('signup','reset','google')", name="auth_codes_purpose"),
    )
    op.create_index("ix_auth_codes_email", "auth_codes", ["email", "created_at"])
    op.create_table(
        "login_failures",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("created_at", AT, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_login_failures_email", "login_failures", ["email", "created_at"])


def downgrade() -> None:
    op.drop_table("login_failures")
    op.drop_table("auth_codes")
    op.drop_constraint("users_google_sub_key", "users")
    op.drop_column("users", "google_sub")
