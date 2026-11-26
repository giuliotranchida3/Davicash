"""Pipeline: validazione -> upsert M1 -> aggregazione timeframe -> gap detection/backfill."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.data import repository as repo
from davicash.data.provider import DataProvider
from davicash.data.timeframes import MINUTE, aggregate_all, bucket_bounds
from davicash.data.types import ProviderError, RawCandle
from davicash.data.validation import Rejected, missing_ranges, validate_candles

log = structlog.get_logger()
CLOSE_GRACE = timedelta(seconds=10)  # una M1 è "chiusa" 10 s dopo la fine del minuto
BACKFILL_CHUNK = timedelta(minutes=4000)
GAP_WINDOW = timedelta(hours=48)
GAP_SETTLE = timedelta(minutes=3)
MAX_GAP_ATTEMPTS = 2


@dataclass
class IngestResult:
    stored: int = 0
    rejected: list[Rejected] = field(default_factory=list)


class Ingestor:
    def __init__(
        self,
        provider: DataProvider,
        sessionmaker: async_sessionmaker[AsyncSession],
        symbol: str,
    ) -> None:
        self.provider = provider
        self.sm = sessionmaker
        self.symbol = symbol

    @staticmethod
    def is_closed(c: RawCandle, now: datetime) -> bool:
        if c.complete is not None:
            return c.complete
        return c.ts_open + MINUTE + CLOSE_GRACE <= now

    async def ingest(self, raw: list[RawCandle], now: datetime) -> IngestResult:
        """Salva solo candele M1 CHIUSE e valide; ricalcola i timeframe superiori coinvolti."""
        closed = [c for c in raw if self.is_closed(c, now)]
        if not closed:
            return IngestResult()
        async with self.sm() as session:
            prev = await repo.last_close(session, self.symbol, min(c.ts_open for c in closed))
            valid, rejected = validate_candles(closed, now, prev)
            for r in rejected:
                log.warning("candle_rejected", ts=r.candle.ts_open.isoformat(), reason=r.reason)
            if valid:
                await repo.upsert_candles(
                    session, repo.m1_rows(self.symbol, self.provider.name, valid)
                )
                lo = bucket_bounds(valid[0].ts_open, "D1")[0]
                hi = bucket_bounds(valid[-1].ts_open, "D1")[1]
                m1 = await repo.load_m1(session, self.symbol, lo, hi)
                aggs = aggregate_all(m1, now)
                await repo.upsert_candles(
                    session, repo.agg_rows(self.symbol, self.provider.name, aggs)
                )
            await session.commit()
        return IngestResult(stored=len(valid), rejected=rejected)

    async def backfill(self, start: datetime, end: datetime, now: datetime) -> int:
        """Scarica M1 in blocchi dal provider (rispettando il suo limitatore) e le salva."""
        total, cur = 0, start
        while cur < end:
            nxt = min(cur + BACKFILL_CHUNK, end)
            raw = await self.provider.fetch_candles("M1", start=cur, end=nxt)
            total += (await self.ingest(raw, now)).stored
            cur = nxt
        return total

    async def detect_gaps(self, now: datetime) -> int:
        start = (now - GAP_WINDOW).replace(second=0, microsecond=0)
        end = (now - GAP_SETTLE).replace(second=0, microsecond=0)
        async with self.sm() as session:
            present = {c.ts_open for c in await repo.load_m1(session, self.symbol, start, end)}
            if not present:
                return 0  # nessuno storico: ci pensa il backfill iniziale
            first = min(present)
            ranges = missing_ranges(present, max(start, first), end)
            await repo.record_gaps(session, self.symbol, ranges)
            await session.commit()
        return len(ranges)

    async def fill_gaps(self, now: datetime) -> dict[str, int]:
        """Prova a colmare i gap aperti; dopo MAX_GAP_ATTEMPTI tentativi li marca 'unfillable'."""
        stats = {"filled": 0, "unfillable": 0, "open": 0}
        async with self.sm() as session:
            gaps = await repo.open_gaps(session, self.symbol)
        for g in gaps:
            try:
                raw = await self.provider.fetch_candles("M1", start=g.gap_start, end=g.gap_end)
                await self.ingest(raw, now)
            except ProviderError as exc:
                log.warning("gap_fill_failed", error=str(exc))
                stats["open"] += 1
                continue
            async with self.sm() as session:
                present = {
                    c.ts_open
                    for c in await repo.load_m1(session, self.symbol, g.gap_start, g.gap_end)
                }
                still = missing_ranges(present, g.gap_start, g.gap_end)
                attempts = g.attempts + 1
                if not still:
                    status = "filled"
                elif attempts >= MAX_GAP_ATTEMPTS:
                    status = "unfillable"
                else:
                    status = "open"
                await repo.update_gap(session, g.id, status, attempts)
                await session.commit()
            stats[status] += 1
        return stats
