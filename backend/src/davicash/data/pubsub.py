"""Eventi engine -> API tramite Postgres LISTEN/NOTIFY."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CHANNEL = "davicash_events"


def _default(o: Any) -> str:
    if isinstance(o, (Decimal, datetime)):
        return str(o) if isinstance(o, Decimal) else o.isoformat()
    raise TypeError(type(o).__name__)


def dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=_default)


async def notify(session: AsyncSession, payload: dict[str, Any]) -> None:
    await session.execute(text("SELECT pg_notify(:c, :p)"), {"c": CHANNEL, "p": dumps(payload)})
