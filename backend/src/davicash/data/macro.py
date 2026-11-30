"""Dati macro per il Radar: DXY e US10Y (barre M15) dal provider configurato.

NESSUN dato inventato: se `MACRO_PROVIDER=none`, se la chiave manca o se il provider risponde con errore, le barre non
vengono scritte e lo stato (heartbeat «macro») lo dichiara con l'ultimo errore. I simboli sono configurabili
(`MACRO_DXY_SYMBOL`, `MACRO_US10Y_SYMBOL`) perché i provider li chiamano in modi diversi e alcuni piani non li includono:
la disponibilità reale dipende dal piano del provider e va verificata (non è stata verificata in questo ambiente).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.data import repository as repo
from davicash.data.provider import DataProvider
from davicash.data.types import ProviderError
from davicash.models import MacroBar

log = structlog.get_logger()
TF = "M15"
FETCH = 500


async def store_bars(
    session: AsyncSession, symbol: str, source: str, raw: list[Any], now: datetime
) -> int:
    """Scrive solo barre COMPLETE (la barra in formazione non si salva)."""
    done = [c for c in raw if c.ts_open + timedelta(minutes=15) <= now]
    for c in done:
        stmt = insert(MacroBar).values(
            symbol=symbol,
            timeframe=TF,
            ts_open=c.ts_open,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            source=source,
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["symbol", "timeframe", "ts_open"],
                set_={
                    "open": stmt.excluded.open,
                    "high": stmt.excluded.high,
                    "low": stmt.excluded.low,
                    "close": stmt.excluded.close,
                },
            )
        )
    return len(done)


async def refresh(
    sm: async_sessionmaker[AsyncSession],
    providers: dict[str, DataProvider],
    source: str,
    now: datetime,
) -> dict[str, Any]:
    """Scarica DXY/US10Y. Gli errori sono registrati nello stato, mai propagati né mascherati con dati finti."""
    status: dict[str, Any] = {}
    for sym, prov in providers.items():
        try:
            raw = await prov.fetch_candles(TF, count=FETCH)
            async with sm() as s:
                n = await store_bars(s, sym, source, raw, now)
                await s.commit()
            status[sym] = {"ok": True, "stored": n, "error": None}
        except ProviderError as exc:
            status[sym] = {"ok": False, "stored": 0, "error": f"{type(exc).__name__}: {exc}"[:200]}
            log.warning("macro_fetch_failed", symbol=sym, error=status[sym]["error"])
    async with sm() as s:
        await repo.set_heartbeat(
            s,
            "macro",
            "ok" if all(v["ok"] for v in status.values()) else "error",
            {"provider": source, "symbols": status, "polled_at": now.isoformat()},
        )
        await s.commit()
    return status


async def load_series(
    session: AsyncSession, symbol: str, limit: int = 700
) -> list[tuple[datetime, float]]:
    rows = (
        (
            await session.execute(
                select(MacroBar)
                .where(MacroBar.symbol == symbol, MacroBar.timeframe == TF)
                .order_by(MacroBar.ts_open.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [
        (r.ts_open + timedelta(minutes=15), float(r.close)) for r in reversed(rows)
    ]  # istante di CHIUSURA della barra
