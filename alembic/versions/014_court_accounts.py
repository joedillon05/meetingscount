"""What a court pays: one Stripe account per county.

Revision ID: 014_court_accounts
Revises: 013_team_equity
"""
import sqlalchemy as sa
from alembic import op

import app.models

revision = "014_court_accounts"
down_revision = "013_team_equity"
branch_labels = None
depends_on = None

UTC = app.models.UTCDateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "court_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("county_id", sa.Integer(),
                  sa.ForeignKey("counties.id", name="fk_court_accounts_county_id"), nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=64), nullable=True),
        sa.Column("stripe_subscription_id", sa.String(length=64), nullable=True),
        sa.Column("price_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="not_set_up"),
        sa.Column("seats", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("billing_email", sa.String(length=200), nullable=True),
        sa.Column("current_period_end", UTC, nullable=True),
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_event_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", UTC, nullable=False),
        sa.Column("updated_at", UTC, nullable=False),
    )
    op.create_index("ix_court_accounts_county_id", "court_accounts", ["county_id"], unique=True)
    op.create_index("ix_court_accounts_stripe_customer_id", "court_accounts",
                    ["stripe_customer_id"], unique=True)
    op.create_index("ix_court_accounts_stripe_subscription_id", "court_accounts",
                    ["stripe_subscription_id"], unique=True)


def downgrade() -> None:
    for ix in ("ix_court_accounts_stripe_subscription_id", "ix_court_accounts_stripe_customer_id",
               "ix_court_accounts_county_id"):
        op.drop_index(ix, table_name="court_accounts")
    op.drop_table("court_accounts")
