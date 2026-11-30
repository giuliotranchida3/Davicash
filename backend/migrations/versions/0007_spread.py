"""spread_stats: spread osservato aggregato per minuto

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

P = sa.Numeric(14, 5)


def upgrade() -> None:
    op.create_table(
        "spread_stats",
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("minute", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("avg", P, nullable=False),
        sa.Column("min", P, nullable=False),
        sa.Column("max", P, nullable=False),
        sa.Column("last_bid", P, nullable=False),
        sa.Column("last_ask", P, nullable=False),
        sa.PrimaryKeyConstraint("symbol", "minute"),
    )


def downgrade() -> None:
    op.drop_table("spread_stats")
