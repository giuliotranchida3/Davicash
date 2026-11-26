"""SMC: tabella smc_zones

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "smc_zones",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("kind", sa.String(4), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("top", sa.Numeric(14, 5), nullable=False),
        sa.Column("bottom", sa.Numeric(14, 5), nullable=False),
        sa.Column("anchor_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("formed_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("fill_pct", sa.Numeric(6, 4), nullable=True),
        sa.Column("retest_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("first_touch_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("details", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("params_version", sa.String(16), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("symbol", "timeframe", "kind", "direction", "anchor_ts"),
        sa.CheckConstraint("top >= bottom", name="ck_zone_range"),
    )
    op.create_index(
        "ix_smc_zones_lookup", "smc_zones", ["symbol", "timeframe", sa.text("formed_ts DESC")]
    )


def downgrade() -> None:
    op.drop_index("ix_smc_zones_lookup", table_name="smc_zones")
    op.drop_table("smc_zones")
