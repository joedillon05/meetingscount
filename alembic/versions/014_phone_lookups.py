"""Twilio Lookup results for the numbers participants ask to confirm check-ins.

One row per number, looked up once, and the line type copied onto each ask
so an officer can see a virtual number on a confirmed check-in.

Revision ID: 014_phone_lookups
Revises: 013_team_equity
"""
import sqlalchemy as sa
from alembic import op

import app.models

revision = "014_phone_lookups"
down_revision = "013_team_equity"
branch_labels = None
depends_on = None

UTC = app.models.UTCDateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "phone_lookups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("phone", sa.String(length=32), nullable=False, unique=True),
        sa.Column("line_type", sa.String(length=24), nullable=True),
        sa.Column("country", sa.String(length=2), nullable=True),
        sa.Column("carrier", sa.String(length=120), nullable=True),
        sa.Column("looked_up_at", UTC, nullable=False),
    )
    with op.batch_alter_table("confirmations") as t:
        t.add_column(sa.Column("line_type", sa.String(length=24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("confirmations") as t:
        t.drop_column("line_type")
    op.drop_table("phone_lookups")
