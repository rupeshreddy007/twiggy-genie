"""connect other apps: OAuth for MCP clients such as ChatGPT, and WhatsApp numbers

Revision ID: a7c9e3b5d846
Revises: f6b8d2a4c735
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a7c9e3b5d846"
down_revision = "f6b8d2a4c735"
branch_labels = None
depends_on = None

_now = sa.func.now()
_at = sa.DateTime(timezone=True)


def _user(nullable=False, **more):
    return sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=nullable, **more)


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("redirect_uris", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("created_at", _at, server_default=_now, nullable=False),
    )
    client = lambda: sa.Column(  # noqa: E731
        "client_id", sa.Text(), sa.ForeignKey("oauth_clients.id", ondelete="CASCADE"),
        nullable=False)
    op.create_table(
        "oauth_requests",
        sa.Column("id", sa.Text(), primary_key=True),
        client(),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("challenge", sa.Text(), nullable=False),
        sa.Column("state", sa.Text()),
        _user(nullable=True),
        sa.Column("code_hash", sa.Text(), unique=True),
        sa.Column("expires_at", _at, nullable=False),
        sa.Column("used_at", _at),
    )
    op.create_table(
        "oauth_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        client(),
        sa.Column("refresh_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("revoked_at", _at),
        sa.Column("created_at", _at, server_default=_now, nullable=False),
    )
    op.add_column("access_tokens", sa.Column(
        "grant_id", sa.Uuid(), sa.ForeignKey("oauth_grants.id", ondelete="CASCADE")))
    op.drop_constraint("tokens_kind", "access_tokens")
    op.create_check_constraint(
        "tokens_kind", "access_tokens", "kind in ('web','mcp','eval','oauth','channel')")
    op.create_table(
        "channel_links",
        sa.Column("phone", sa.Text(), primary_key=True),
        sa.Column("hint", sa.Text(), nullable=False),
        _user(unique=True),
        sa.Column("chat_id", sa.Uuid()),
        sa.Column("created_at", _at, server_default=_now, nullable=False),
    )
    op.create_table(
        "link_codes",
        sa.Column("code_hash", sa.Text(), primary_key=True),
        _user(),
        sa.Column("expires_at", _at, nullable=False),
    )
    op.create_table(
        "seen_messages",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("created_at", _at, server_default=_now, nullable=False),
    )


def downgrade() -> None:
    for table in ("seen_messages", "link_codes", "channel_links"):
        op.drop_table(table)
    op.execute("delete from access_tokens where kind in ('oauth','channel')")
    op.drop_constraint("tokens_kind", "access_tokens")
    op.create_check_constraint("tokens_kind", "access_tokens", "kind in ('web','mcp','eval')")
    op.drop_column("access_tokens", "grant_id")
    for table in ("oauth_grants", "oauth_requests", "oauth_clients"):
        op.drop_table(table)
