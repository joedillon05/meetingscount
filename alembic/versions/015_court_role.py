"""A court user: a judge or clerk who sees the Court page.

Revision ID: 015_court_role
Revises: 014_court_accounts

On Postgres the role column is a native enum and needs the new value. On
SQLite it is a plain string, long enough already.
"""
from alembic import op

revision = "015_court_role"
down_revision = "014_court_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE role ADD VALUE IF NOT EXISTS 'court'")


def downgrade() -> None:
    # Postgres cannot drop a value from an enum. Turn court users off instead.
    op.execute("UPDATE users SET active = false WHERE role = 'court'")
