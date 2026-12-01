"""When a check-in's "remember to check out" text was sent, so it goes once.

Revision ID: 015_checkout_reminders
Revises: 014_phone_lookups
"""
import sqlalchemy as sa
from alembic import op

import app.models

revision = "015_checkout_reminders"
down_revision = "014_phone_lookups"
branch_labels = None
depends_on = None

UTC = app.models.UTCDateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table("checkins") as t:
        t.add_column(sa.Column("checkout_reminded_at", UTC, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("checkins") as t:
        t.drop_column("checkout_reminded_at")
