"""Riavvio e disconnessione con componenti REALI (FeedService, Ingestor, TradingService, Postgres). Candele sintetiche dichiarate."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

import davicash.trading.service as svc_mod
from davicash.core.config import Settings
from davicash.core.db import get_sessionmaker
from davicash.core.healthcheck import evaluate
from davicash.data.feed import FeedService
from davicash.data.ingestion import Ingestor
from davicash.data.types import ProviderError
from davicash.models import Candle, Signal, SystemHeartbeat
from fakes import FakeProvider
from test_backtest import M1
from test_trading_service import FIRST, SYM, clean, configure

CFG = Settings(symbol=SYM, candle_poll_interval_s=120)


@pytest.fixture(autouse=True)
def wide(monkeypatch):
    for tf in svc_mod.WINDOW:
        monkeypatch.setitem(svc_mod.WINDOW, tf, 6000)


async def count_m1():
    async with get_sessionmaker()() as s:
        return (
            await s.execute(
                select(func.count())
                .select_from(Candle)
                .where(Candle.symbol == SYM, Candle.timeframe == "M1")
            )
        ).scalar_one()


async def test_feed_restart_resumes_from_last_candle_without_duplicates():
    await clean()
    t_half = M1[3000].ts_open
    first = [c for c in M1 if c.ts_open < t_half]
    await Ingestor(FakeProvider(first), get_sessionmaker(), SYM).ingest(
        first, t_half + timedelta(seconds=15)
    )
    stored = await count_m1()
    assert stored == len(first)
    # "riavvio": nuovo servizio e nuovo provider che conosce l'intera storia
    end = M1[3600].ts_open
    full = [c for c in M1 if c.ts_open < end]
    prov = FakeProvider(full)
    cfg = Settings(symbol=SYM, backfill_days=30)
    svc = FeedService(prov, get_sessionmaker(), cfg, clock=lambda: end + timedelta(seconds=15))
    await svc.startup_backfill()
    assert await count_m1() == len(full)  # completato, nessun duplicato
    async with get_sessionmaker()() as s:
        dup = (
            await s.execute(
                select(Candle.ts_open, func.count())
                .where(Candle.symbol == SYM, Candle.timeframe == "M1")
                .group_by(Candle.ts_open)
                .having(func.count() > 1)
            )
        ).all()
    assert dup == [] and prov.calls >= 1
    await svc.startup_backfill()  # secondo riavvio: idempotente
    assert await count_m1() == len(full)
    await clean()


async def test_disconnection_suspends_signals_and_recovery_resumes_them():
    await clean()
    await configure(feed_ok=False)
    t0 = FIRST.created_ts
    raw = [c for c in M1 if c.ts_open + timedelta(minutes=1) <= t0]
    await Ingestor(FakeProvider(raw), get_sessionmaker(), SYM).ingest(
        raw, t0 + timedelta(seconds=15)
    )
    prov = FakeProvider(raw)
    feed = FeedService(prov, get_sessionmaker(), CFG, clock=lambda: t0 + timedelta(seconds=20))
    trading = svc_mod.TradingService(get_sessionmaker(), SYM)
    prov.error = ProviderError("connessione persa")
    for _ in range(3):
        await feed.cycle()
    async with get_sessionmaker()() as s:
        hb = (
            await s.execute(select(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        ).scalar_one()
    assert (
        hb.detail["status"]["connection"] == "disconnected"
        and hb.detail["status"]["consecutive_failures"] == 3
    )
    out = await trading.evaluate(t0)
    assert (
        out[0]["kind"] == "blocked"
        and any("non affidabili" in b for b in out[0]["blocks"])
        and out[0]["signal_id"] is None
    )
    async with get_sessionmaker()() as s:
        assert (await s.execute(select(func.count()).select_from(Signal))).scalar_one() == 0
    prov.error = None  # il provider torna
    await feed.cycle()
    assert feed.status.connection.value == "connected" and feed.status.freshness.value == "fresh"
    back = await trading.evaluate(t0)
    assert back[0]["kind"] == "signal" and back[0]["signal_id"]  # stessa situazione, ora operativa
    await clean()


async def test_stale_data_blocks_signals_even_if_connected():
    await clean()
    await configure(feed_ok=False)
    t0 = FIRST.created_ts
    raw = [c for c in M1 if c.ts_open + timedelta(minutes=1) <= t0]
    await Ingestor(FakeProvider(raw), get_sessionmaker(), SYM).ingest(
        raw, t0 + timedelta(seconds=15)
    )
    feed = FeedService(
        FakeProvider(raw), get_sessionmaker(), CFG, clock=lambda: t0 + timedelta(minutes=30)
    )  # ultimo dato di 30 min prima
    await feed.cycle()
    assert feed.status.freshness.value == "delayed"
    out = await svc_mod.TradingService(get_sessionmaker(), SYM).evaluate(t0)
    assert out[0]["kind"] == "blocked" and out[0]["signal_id"] is None
    await clean()


def test_container_healthcheck_logic():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    assert evaluate("engine", {"engine": now - timedelta(seconds=20)}, now, 30)[0] is True
    ok, msg = evaluate("engine", {"engine": now - timedelta(seconds=200)}, now, 30)
    assert not ok and "fermo" in msg
    assert evaluate("engine", {}, now, 30) == (False, "nessun heartbeat per 'engine'")
