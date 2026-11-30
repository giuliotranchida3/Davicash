"""Servizio feed: polling del provider, riconnessione con backoff, stato, eventi live."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from davicash.analysis.spread import MinuteAgg, SpreadTracker
from davicash.core import appconfig
from davicash.core.config import Settings
from davicash.data import repository as repo
from davicash.data.ingestion import Ingestor
from davicash.data.market_hours import is_market_open, utcnow
from davicash.data.provider import DataProvider
from davicash.data.pubsub import notify
from davicash.data.status import FeedStatus, evaluate
from davicash.data.types import ProviderAuthError, ProviderError, ProviderRateLimited, RawCandle

log = structlog.get_logger()
GAP_CHECK_EVERY = timedelta(minutes=10)


def backoff_delay(failures: int, rng: random.Random | None = None) -> float:
    """1s, 2s, 4s ... max 60s, con jitter fino al +25%."""
    base = min(60.0, 2.0 ** max(0, failures - 1))
    return base * (1 + (rng or random).random() * 0.25)


class FeedService:
    def __init__(
        self,
        provider: DataProvider,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        clock: Callable[[], datetime] = utcnow,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        on_ingest: Callable[[datetime], Awaitable[None]] | None = None,
    ) -> None:
        self.on_ingest = on_ingest
        self.provider, self.sm, self.s = provider, sessionmaker, settings
        self.clock, self.sleep = clock, sleep
        self.ingestor = Ingestor(provider, sessionmaker, settings.symbol)
        self.failures = 0
        self.last_success: datetime | None = None
        self.last_error: str | None = None
        self.last_candle_fetch: datetime | None = None
        self.last_gap_check: datetime | None = None
        self.last_candle: RawCandle | None = None
        self.last_tick: dict[str, Any] | None = None
        self.status: FeedStatus | None = None
        self.spread = SpreadTracker(source=provider.name)
        self._spread_warmed = False

    # ---------- avvio ----------
    async def startup_backfill(self) -> None:
        now = self.clock()
        async with self.sm() as session:
            last = await repo.last_m1_ts(session, self.s.symbol)
        floor = now - timedelta(days=self.s.backfill_days)
        start = max(last + timedelta(minutes=1), floor) if last else floor
        total = await self.ingestor.backfill(start, now, now)
        log.info("startup_backfill", start=start.isoformat(), stored=total)

    # ---------- ciclo ----------
    async def cycle(self) -> float:
        """Un giro di polling. Restituisce i secondi da attendere prima del prossimo."""
        now = self.clock()
        try:
            await self._poll(now)
            self.failures, self.last_success, self.last_error = 0, now, None
        except ProviderRateLimited as exc:
            self._fail(exc)
            await self._publish(now)
            return max(exc.retry_after, 60.0)
        except ProviderAuthError as exc:
            self._fail(exc)
            await self._publish(now)
            return 300.0  # inutile martellare con credenziali errate
        except ProviderError as exc:
            self._fail(exc)
            await self._publish(now)
            return backoff_delay(self.failures)
        await self._publish(now)
        return self._interval(now)

    def _fail(self, exc: Exception) -> None:
        self.failures += 1
        self.last_error = f"{type(exc).__name__}: {exc}"[:200]
        log.warning("feed_error", failures=self.failures, error=self.last_error)

    def _interval(self, now: datetime) -> float:
        base = (
            self.s.quote_poll_interval_s
            if self.provider.supports_bid_ask
            else self.s.candle_poll_interval_s
        )
        return base if is_market_open(now) else max(base, self.s.market_closed_poll_interval_s)

    async def _poll(self, now: datetime) -> None:
        due = (
            self.last_candle_fetch is None
            or (now - self.last_candle_fetch).total_seconds() >= self.s.candle_poll_interval_s
        )
        if due:
            raw = await self.provider.fetch_candles("M1", count=self.s.candle_fetch_count)
            self.last_candle_fetch = now
            if raw:
                self.last_candle = raw[-1]
                res = await self.ingestor.ingest(raw, now)
                if res.stored:
                    await self._analyze(now)
        tick: dict[str, Any] | None = None
        age: float | None = None
        if self.provider.supports_bid_ask:
            q = await self.provider.fetch_quote()
            age = max(0.0, (now - q.ts).total_seconds())
            tick = {"ts": q.ts, "bid": q.bid, "ask": q.ask, "mid": q.mid, "kind": "bid_ask"}
            self.spread.add(q.ts, float(q.bid), float(q.ask))
        elif self.last_candle is not None:
            c = self.last_candle
            age = max(0.0, (now - (c.ts_open + timedelta(minutes=1))).total_seconds())
            tick = {
                "ts": c.ts_open,
                "bid": None,
                "ask": None,
                "mid": c.close,
                "kind": "last_candle_close",
            }
        if tick is not None:
            tick["received_at"] = now
            self.last_tick = tick
        self._age = age
        if (
            now - (self.last_gap_check or datetime.min.replace(tzinfo=now.tzinfo))
            >= GAP_CHECK_EVERY
        ):
            self.last_gap_check = now
            await self.ingestor.detect_gaps(now)
            await self.ingestor.fill_gaps(now)

    _age: float | None = None

    async def _analyze(self, now: datetime) -> None:
        """L'analisi non deve mai far cadere il feed."""
        if self.on_ingest is None:
            return
        try:
            await self.on_ingest(now)
        except Exception:
            log.exception("analysis_failed")

    async def _publish(self, now: datetime) -> None:
        self.status = evaluate(
            now=now,
            last_success_at=self.last_success,
            consecutive_failures=self.failures,
            data_age_s=self._age if self.last_tick else None,
            last_error=self.last_error,
            fresh_max_age_s=self.s.fresh_max_age_s,
        )
        detail: dict[str, Any] = {
            "provider": self.provider.name,
            "symbol": self.s.symbol,
            "status": self.status.as_dict(),
            "tick": _jsonable(self.last_tick),
            "poll_interval_s": self._interval(now),
        }
        async with self.sm() as session:
            detail["spread"] = await self._spread_snapshot(session, now)
            await repo.set_heartbeat(session, "feed", self.status.freshness.value, detail)
            await notify(session, {"type": "feed", **detail})
            await session.commit()

    async def _spread_snapshot(self, session: AsyncSession, now: datetime) -> dict[str, Any]:
        """Spread osservato: soglie dalle impostazioni di rischio, baseline ripristinata dopo un riavvio."""
        risk = await appconfig.load(session, "risk")
        self.spread.warn_mult, self.spread.block_mult = (
            risk.spread_warn_mult,
            risk.spread_block_mult,
        )
        if not self._spread_warmed:
            self._spread_warmed = True
            since = now - timedelta(minutes=self.spread.window_min)
            rows = await repo.get_spread_minutes(session, self.s.symbol, since)
            self.spread.warm(
                [
                    MinuteAgg(
                        r.minute,
                        r.n,
                        float(r.avg),
                        float(r.min),
                        float(r.max),
                        float(r.last_bid),
                        float(r.last_ask),
                    )
                    for r in rows
                ]
            )
        closed = self.spread.pop_closed_minutes()
        if closed:
            await repo.save_spread_minutes(session, self.s.symbol, self.provider.name, closed)
        assert self.status is not None
        reason: str | None = None
        if not self.provider.supports_bid_ask:
            reason = (
                f"la fonte «{self.provider.name}» non fornisce bid/ask: "
                "lo spread reale richiede un provider con quotazioni bid/ask (es. OANDA)"
            )
        elif not self.status.market_open:
            reason = "mercato chiuso"
        elif not self.status.tradable_data:
            reason = self.status.last_error or f"dati {self.status.freshness.value}"
        return self.spread.snapshot(
            now, feed_ok=self.status.tradable_data, unavailable_reason=reason
        )

    async def _initial_backfill(self) -> None:
        try:
            await self.startup_backfill()
            await self._analyze(self.clock())
        except ProviderError as exc:
            self._fail(exc)  # il ciclo normale riproverà e il backfill gap colmerà i buchi

    async def run(self) -> None:
        # il backfill (lungo, limitato dal rate limit) non blocca il feed live
        self._bf_task = asyncio.create_task(self._initial_backfill())
        while True:
            try:
                delay = await self.cycle()
            except Exception:
                log.exception("feed_cycle_crash")
                delay = 5.0
            await self.sleep(delay)


def _jsonable(t: dict[str, Any] | None) -> dict[str, Any] | None:
    if t is None:
        return None
    return {
        k: (str(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, datetime) else v)
        for k, v in t.items()
    }
