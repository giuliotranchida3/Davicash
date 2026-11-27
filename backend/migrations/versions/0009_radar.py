"""Radar: snapshot deterministici, barre macro (DXY/US10Y), registro eventi di sistema

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
P = sa.Numeric(14, 5)


def upgrade() -> None:
    op.create_table(
        "radar_snapshots",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("ts", TS, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("signal_id", sa.BigInteger, nullable=True),
        sa.Column("payload", pg.JSONB, nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now()),
    )
    op.create_index("ix_radar_snapshots_ts", "radar_snapshots", ["ts"])
    op.create_table(
        "macro_bars",
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("ts_open", TS, nullable=False),
        sa.Column("open", P, nullable=False),
        sa.Column("high", P, nullable=False),
        sa.Column("low", P, nullable=False),
        sa.Column("close", P, nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.PrimaryKeyConstraint("symbol", "timeframe", "ts_open"),
    )
    op.create_table(
        "system_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", TS, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("key", sa.String(80), nullable=True, unique=True),
        sa.Column("detail", pg.JSONB, nullable=False, server_default="{}"),
    )
    op.create_index("ix_system_events_ts", "system_events", ["ts"])


def downgrade() -> None:
    op.drop_table("system_events")
    op.drop_table("macro_bars")
    op.drop_table("radar_snapshots")
