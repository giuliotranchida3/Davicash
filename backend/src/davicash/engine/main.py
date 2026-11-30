"""Processo engine: heartbeat + feed dati. Analisi e segnali arriveranno nelle fasi 3-4."""

import asyncio

import structlog

from davicash.analysis.service import AnalysisService
from davicash.core.config import get_settings
from davicash.core.db import dispose_engine, get_sessionmaker
from davicash.core.logging import configure_logging
from davicash.data import repository as repo
from davicash.data.cot import CftcProvider
from davicash.data.cot_service import refresh_if_needed
from davicash.data.feed import FeedService
from davicash.data.market_hours import utcnow
from davicash.data.provider import build_provider
from davicash.engine.orchestrator import (
    assert_mode_safe,
    macro_loop,
    monitor_loop,
    news_loop,
    notifier_loop,
    trading_loop,
)


async def beat(status: str = "ok") -> None:
    async with get_sessionmaker()() as session:
        await repo.set_heartbeat(session, "engine", status, {})
        await session.commit()


async def heartbeat_loop() -> None:
    s = get_settings()
    while True:
        await beat()
        await asyncio.sleep(s.heartbeat_interval_s)


async def cot_loop() -> None:
    """Controlla il COT ogni 6 ore (il report esce una volta a settimana, il venerdì)."""
    cftc = CftcProvider()
    try:
        while True:
            try:
                await refresh_if_needed(get_sessionmaker(), cftc, utcnow())
            except Exception:  # noqa: BLE001 - il COT non deve mai fermare l'engine
                structlog.get_logger().exception("cot_loop_error")
            await asyncio.sleep(6 * 3600)
    finally:
        await cftc.aclose()


async def run() -> None:
    s = get_settings()
    configure_logging(s.log_level, json=s.environment == "production")
    assert_mode_safe(s)
    log = structlog.get_logger()
    log.info("engine_start", execution_mode=s.execution_mode, provider=s.data_provider)
    provider = build_provider(s.data_provider)
    analysis = AnalysisService(get_sessionmaker(), s.symbol)
    feed = FeedService(provider, get_sessionmaker(), s, on_ingest=analysis.on_ingest)
    try:
        await asyncio.gather(
            heartbeat_loop(),
            feed.run(),
            cot_loop(),
            trading_loop(s),
            notifier_loop(s),
            monitor_loop(s),
            news_loop(s),
            macro_loop(s),
        )
    finally:
        await provider.aclose()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(run())
