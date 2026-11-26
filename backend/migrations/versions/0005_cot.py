"""COT: tabella cot_reports

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cot_reports",
        sa.Column("market_code", sa.String(8), nullable=False),
        sa.Column("report_date", sa.Date, nullable=False),
        sa.Column("open_interest", sa.BigInteger, nullable=False),
        sa.Column("change_open_interest", sa.BigInteger, nullable=False),
        sa.Column("categories", postgresql.JSONB, nullable=False),
        sa.Column("totals", postgresql.JSONB, nullable=False),
        sa.Column("source", sa.String(32), nullable=False, server_default="cftc:72hh-3qpy"),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("market_code", "report_date"),
    )


def downgrade() -> None:
    op.drop_table("cot_reports")
