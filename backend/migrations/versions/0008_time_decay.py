"""Time-Decay: nuovi stati dei segnali (invalidated, liquidity_consumed) -> colonne più larghe

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("signals", "status", type_=sa.String(20), existing_type=sa.String(14))
    op.alter_column("signal_events", "type", type_=sa.String(24), existing_type=sa.String(16))


def downgrade() -> None:
    # i valori lunghi andrebbero troncati: si riportano a «cancelled» prima di stringere le colonne
    op.execute(
        "UPDATE signals SET status='cancelled' WHERE status IN ('invalidated','liquidity_consumed')"
    )
    op.execute("UPDATE signal_events SET type='cancelled' WHERE length(type) > 16")
    op.alter_column("signals", "status", type_=sa.String(14), existing_type=sa.String(20))
    op.alter_column("signal_events", "type", type_=sa.String(16), existing_type=sa.String(24))
