"""market data: qualità candele e data_gaps

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("candles", sa.Column("n_source", sa.Integer, nullable=False, server_default="1"))
    op.add_column(
        "candles", sa.Column("n_expected", sa.Integer, nullable=False, server_default="1")
    )
    op.add_column(
        "candles", sa.Column("complete", sa.Boolean, nullable=False, server_default="true")
    )
    op.create_table(
        "data_gaps",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False, server_default="M1"),
        sa.Column("gap_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("gap_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "detected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("symbol", "timeframe", "gap_start"),
    )


def downgrade() -> None:
    op.drop_table("data_gaps")
    op.drop_column("candles", "complete")
    op.drop_column("candles", "n_expected")
    op.drop_column("candles", "n_source")
