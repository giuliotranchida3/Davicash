"""trading: signals, signal_events, notifications, news_events, backtest_runs, strategy_versions, access_log

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
P = sa.Numeric(14, 5)


def upgrade() -> None:
    op.create_table(
        "signals",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("status", sa.String(14), nullable=False),
        sa.Column("score", sa.Numeric(6, 2), nullable=False),
        sa.Column("level", sa.String(20), nullable=False),
        sa.Column("bar_ts", TS, nullable=False),
        sa.Column("created_ts", TS, nullable=False),
        sa.Column("valid_until", TS, nullable=False),
        sa.Column("entry", P, nullable=False),
        sa.Column("entry_type", sa.String(8), nullable=False),
        sa.Column("sl", P, nullable=False),
        sa.Column("tp1", P, nullable=False),
        sa.Column("tp2", P, nullable=False),
        sa.Column("tp3", P, nullable=False),
        sa.Column("lots", sa.Numeric(12, 4), nullable=False),
        sa.Column("risk_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("risk_pct", sa.Numeric(6, 3), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("strategy_version", sa.String(24), nullable=False),
        sa.Column("fingerprint", sa.String(40), nullable=False),
        sa.Column("explanation", pg.JSONB, nullable=False),
        sa.Column("families", pg.JSONB, nullable=False),
        sa.Column("confs", pg.JSONB, nullable=False),
        sa.Column("plan", pg.JSONB, nullable=False),
        sa.Column("decision", pg.JSONB, nullable=False),
        sa.Column("result", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("params_snapshot", pg.JSONB, nullable=False),
        sa.Column("filled", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("opened_ts", TS),
        sa.Column("closed_ts", TS),
        sa.Column("pnl", sa.Numeric(14, 2)),
        sa.Column("r_multiple", sa.Numeric(8, 3)),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("fingerprint"),
    )
    op.create_index("ix_signals_status", "signals", ["status", "created_ts"])
    op.create_table(
        "signal_events",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "signal_id",
            sa.BigInteger,
            sa.ForeignKey("signals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ts", TS, nullable=False),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("price", P),
        sa.Column("lots", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.UniqueConstraint("signal_id", "ts", "type"),
    )
    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("dedupe_key", sa.String(120), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("signal_id", sa.BigInteger),
        sa.Column("text", sa.String(4000), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(300)),
        sa.Column("next_attempt_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", TS),
        sa.Column("external_id", sa.String(40)),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index("ix_notifications_pending", "notifications", ["status", "next_attempt_at"])
    op.create_table(
        "news_events",
        sa.Column("id", sa.String(24), primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("impact", sa.String(8), nullable=False),
        sa.Column("ts", TS, nullable=False),
        sa.Column("forecast", sa.String(40)),
        sa.Column("previous", sa.String(40)),
        sa.Column("actual", sa.String(40)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("key_event", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("tz_original", sa.String(12)),
        sa.Column("url", sa.String(300)),
        sa.Column("reaction", pg.JSONB),
        sa.Column("fetched_at", TS, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_news_ts", "news_events", ["ts"])
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("tf", sa.String(4), nullable=False),
        sa.Column("start", TS, nullable=False),
        sa.Column("end", TS, nullable=False),
        sa.Column("label", sa.String(80), nullable=False, server_default=""),
        sa.Column("strategy_version_id", sa.BigInteger),
        sa.Column("params", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("report", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("coverage", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("decisions", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("assumptions", pg.JSONB, nullable=False, server_default="[]"),
        sa.Column("trades", pg.JSONB, nullable=False, server_default="[]"),
        sa.Column("error", sa.String(400)),
    )
    op.create_table(
        "strategy_versions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("params", pg.JSONB, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("parent_id", sa.BigInteger),
        sa.Column("rationale", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("results", pg.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("approved_at", TS),
        sa.Column("approved_by", sa.String(60)),
    )
    op.create_table(
        "access_log",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", TS, server_default=sa.func.now(), nullable=False),
        sa.Column("ip", sa.String(64), nullable=False),
        sa.Column("event", sa.String(24), nullable=False),
        sa.Column("path", sa.String(120), nullable=False, server_default=""),
        sa.Column("user_agent", sa.String(200), nullable=False, server_default=""),
    )


def downgrade() -> None:
    for t in (
        "access_log",
        "strategy_versions",
        "backtest_runs",
        "news_events",
        "notifications",
        "signal_events",
        "signals",
    ):
        op.drop_table(t)
