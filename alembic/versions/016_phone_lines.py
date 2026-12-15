"""What kind of line a number is: Twilio Lookup results, and the kind on each ask.

Revision ID: 016_phone_lines
Revises: 015_court_role
"""
import sqlalchemy as sa
from alembic import op

import app.models

revision = "016_phone_lines"
down_revision = "015_court_role"
branch_labels = None
depends_on = None

UTC = app.models.UTCDateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "phone_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("line_type", sa.String(length=32), nullable=True),
        sa.Column("carrier", sa.String(length=120), nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("checked_at", UTC, nullable=False),
    )
    op.create_index("ix_phone_lines_phone", "phone_lines", ["phone"], unique=True)
    with op.batch_alter_table("confirmations") as t:
        t.add_column(sa.Column("line_kind", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("confirmations") as t:
        t.drop_column("line_kind")
    op.drop_index("ix_phone_lines_phone", table_name="phone_lines")
    op.drop_table("phone_lines")
