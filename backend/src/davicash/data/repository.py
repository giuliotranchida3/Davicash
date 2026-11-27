"""Accesso al DB per candele, gap e heartbeat. Tutte le scritture sono idempotenti (upsert)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from davicash.data.timeframes import AggCandle
from davicash.data.types import RawCandle
from davicash.models import Candle, DataGap, SystemHeartbeat

CHUNK = 1500


async def upsert_candles(session: AsyncSession, rows: list[dict[str, Any]]) -> None:
    for i in range(0, len(rows), CHUNK):
        stmt = insert(Candle).values(rows[i : i + CHUNK])
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "timeframe", "ts_open"],
            set_={
                k: stmt.excluded[k]
                for k in (
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "source",
                    "n_source",
                    "n_expected",
                    "complete",
                )
            },
        )
        await session.execute(stmt)


def m1_rows(symbol: str, source: str, candles: Iterable[RawCandle]) -> list[dict[str, Any]]:
    return [
        {
            "symbol": symbol,
            "timeframe": "M1",
            "ts_open": c.ts_open,
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "volume": c.volume,
            "source": source,
            "n_source": 1,
            "n_expected": 1,
            "complete": True,
        }
        for c in candles
    ]


def agg_rows(symbol: str, source: str, candles: Iterable[AggCandle]) -> list[dict[str, Any]]:
    return [
        {
            "symbol": symbol,
            "timeframe": c.timeframe,
            "ts_open": c.ts_open,
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "volume": c.volume,
            "source": f"agg:{source}",
            "n_source": c.n_source,
            "n_expected": c.n_expected,
            "complete": c.complete,
        }
        for c in candles
    ]


async def load_m1(
    session: AsyncSession, symbol: str, start: datetime, end: datetime
) -> list[RawCandle]:
    q = (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.timeframe == "M1",
            Candle.ts_open >= start,
            Candle.ts_open < end,
        )
        .order_by(Candle.ts_open)
    )
    return [
        RawCandle(c.ts_open, c.open, c.high, c.low, c.close, c.volume, True)
        for c in (await session.execute(q)).scalars()
    ]


async def last_m1_ts(session: AsyncSession, symbol: str) -> datetime | None:
    return (
        await session.execute(
            select(func.max(Candle.ts_open)).where(
                Candle.symbol == symbol, Candle.timeframe == "M1"
            )
        )
    ).scalar_one()


async def last_close(session: AsyncSession, symbol: str, before: datetime) -> Decimal | None:
    return (
        await session.execute(
            select(Candle.close)
            .where(Candle.symbol == symbol, Candle.timeframe == "M1", Candle.ts_open < before)
            .order_by(Candle.ts_open.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def get_candles(
    session: AsyncSession, symbol: str, timeframe: str, limit: int, until: datetime | None = None
) -> list[Candle]:
    cond = [Candle.symbol == symbol, Candle.timeframe == timeframe]
    if until is not None:
        cond.append(Candle.ts_open <= until)
    q = select(Candle).where(*cond).order_by(Candle.ts_open.desc()).limit(limit)
    return list(reversed((await session.execute(q)).scalars().all()))


async def record_gaps(
    session: AsyncSession, symbol: str, ranges: list[tuple[datetime, datetime]]
) -> None:
    if not ranges:
        return
    stmt = insert(DataGap).values(
        [
            {
                "symbol": symbol,
                "timeframe": "M1",
                "gap_start": a,
                "gap_end": b,
                "status": "open",
                "attempts": 0,
            }
            for a, b in ranges
        ]
    )
    await session.execute(
        stmt.on_conflict_do_nothing(index_elements=["symbol", "timeframe", "gap_start"])
    )


async def open_gaps(session: AsyncSession, symbol: str) -> list[DataGap]:
    q = (
        select(DataGap)
        .where(DataGap.symbol == symbol, DataGap.status == "open")
        .order_by(DataGap.gap_start)
    )
    return list((await session.execute(q)).scalars())


async def update_gap(session: AsyncSession, gap_id: int, status: str, attempts: int) -> None:
    await session.execute(
        update(DataGap)
        .where(DataGap.id == gap_id)
        .values(status=status, attempts=attempts, updated_at=func.now())
    )


async def set_heartbeat(
    session: AsyncSession, component: str, status: str, detail: dict[str, Any]
) -> None:
    stmt = insert(SystemHeartbeat).values(component=component, status=status, detail=detail)
    stmt = stmt.on_conflict_do_update(
        index_elements=["component"],
        set_={"status": status, "detail": detail, "updated_at": func.now()},
    )
    await session.execute(stmt)


async def get_heartbeat(session: AsyncSession, component: str) -> SystemHeartbeat | None:
    return (
        await session.execute(select(SystemHeartbeat).where(SystemHeartbeat.component == component))
    ).scalar_one_or_none()


async def load_range(
    session: AsyncSession, symbol: str, timeframe: str, start: datetime, end: datetime
) -> list[Candle]:
    q = (
        select(Candle)
        .where(
            Candle.symbol == symbol,
            Candle.timeframe == timeframe,
            Candle.ts_open >= start,
            Candle.ts_open < end,
        )
        .order_by(Candle.ts_open)
    )
    return list((await session.execute(q)).scalars().all())


async def save_spread_minutes(
    session: AsyncSession, symbol: str, source: str, rows: list[Any]
) -> None:
    """Salva (upsert) gli aggregati al minuto dello spread osservato."""
    from davicash.models.base import SpreadStat

    for r in rows:
        stmt = insert(SpreadStat).values(
            symbol=symbol,
            minute=r.minute,
            source=source,
            n=r.n,
            avg=r.avg,
            min=r.min,
            max=r.max,
            last_bid=r.last_bid,
            last_ask=r.last_ask,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "minute"],
            set_={
                "n": stmt.excluded.n,
                "avg": stmt.excluded.avg,
                "min": stmt.excluded.min,
                "max": stmt.excluded.max,
                "last_bid": stmt.excluded.last_bid,
                "last_ask": stmt.excluded.last_ask,
                "source": source,
            },
        )
        await session.execute(stmt)


async def get_spread_minutes(session: AsyncSession, symbol: str, since: datetime) -> list[Any]:
    from davicash.models.base import SpreadStat

    return list(
        (
            await session.execute(
                select(SpreadStat)
                .where(SpreadStat.symbol == symbol, SpreadStat.minute >= since)
                .order_by(SpreadStat.minute)
            )
        ).scalars()
    )
