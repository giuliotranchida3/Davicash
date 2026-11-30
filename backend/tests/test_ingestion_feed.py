from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select

from davicash.api.market import Hub, feed_snapshot
from davicash.core.config import Settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.data.feed import FeedService, backoff_delay
from davicash.data.ingestion import Ingestor
from davicash.data.pubsub import CHANNEL
from davicash.data.types import ProviderAuthError, ProviderError, ProviderRateLimited, Quote
from davicash.models import Candle, DataGap, SystemHeartbeat
from fakes import FakeProvider, candle

SYM = "TESTXAU"
T0 = datetime(2026, 1, 13, 10, 0, tzinfo=UTC)  # martedì, mercato aperto


async def clean():
    async with get_sessionmaker()() as s:
        await s.execute(delete(Candle).where(Candle.symbol == SYM))
        await s.execute(delete(DataGap).where(DataGap.symbol == SYM))
        await s.execute(delete(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        await s.commit()


async def count(tf: str) -> int:
    async with get_sessionmaker()() as s:
        return (
            await s.execute(
                select(func.count())
                .select_from(Candle)
                .where(Candle.symbol == SYM, Candle.timeframe == tf)
            )
        ).scalar_one()


def series(n: int, skip: set[int] = frozenset()):
    return [
        candle(T0 + timedelta(minutes=i), price=str(Decimal(100) + Decimal(i % 7) / 20))
        for i in range(n)
        if i not in skip
    ]


async def test_ingest_idempotent_builds_timeframes_and_skips_open_candle():
    await clean()
    prov = FakeProvider(series(31))
    ing = Ingestor(prov, get_sessionmaker(), SYM)
    now = T0 + timedelta(minutes=30, seconds=30)  # l'ultima candela (10:30) è in formazione
    for _ in range(2):  # due volte: nessun duplicato
        r = await ing.ingest(prov.candles, now)
    assert r.stored == 30
    assert await count("M1") == 30
    assert await count("M5") == 6 and await count("M15") == 2 and await count("H1") == 0
    async with get_sessionmaker()() as s:
        m15 = await repo.get_candles(s, SYM, "M15", 10)
        assert m15[0].ts_open == T0 and m15[0].complete and m15[0].n_source == 15
        m1 = await repo.load_m1(s, SYM, T0, T0 + timedelta(minutes=15))
    assert m15[0].high == max(c.high for c in m1) and m15[0].low == min(c.low for c in m1)
    await clean()


async def test_gap_detect_fill_and_unfillable():
    await clean()
    skip = {10, 11, 12, 20}
    full = series(40)
    prov = FakeProvider([c for i, c in enumerate(full) if i not in skip])
    ing = Ingestor(prov, get_sessionmaker(), SYM)
    now = T0 + timedelta(minutes=43)  # now-3min = 10:40: nessun buco in coda
    await ing.ingest(prov.candles, now)
    assert await ing.detect_gaps(now) == 2
    prov.candles = full  # il provider ora ha i minuti
    stats = await ing.fill_gaps(now)
    assert stats["filled"] == 2 and await count("M1") == 40
    # gap che il provider non può colmare -> unfillable dopo 2 tentativi
    async with get_sessionmaker()() as s:
        await s.execute(
            delete(Candle).where(Candle.symbol == SYM, Candle.ts_open == T0 + timedelta(minutes=5))
        )
        await s.commit()
    prov.candles = [c for c in full if c.ts_open != T0 + timedelta(minutes=5)]
    await ing.detect_gaps(now)
    assert (await ing.fill_gaps(now))["unfillable"] == 0  # 1° tentativo: ancora open
    s1 = await ing.fill_gaps(now)  # 2° tentativo
    async with get_sessionmaker()() as s:
        st = (
            await s.execute(
                select(DataGap.status).where(
                    DataGap.symbol == SYM, DataGap.gap_start == T0 + timedelta(minutes=5)
                )
            )
        ).scalar_one()
    assert st == "unfillable", (st, s1)
    await clean()


def settings(**kw):
    return Settings(symbol=SYM, candle_poll_interval_s=120, **kw)


async def test_feed_cycle_candle_provider_status_and_notify():
    await clean()
    prov = FakeProvider(series(31))
    now = T0 + timedelta(minutes=31, seconds=20)
    svc = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: now)
    import asyncpg

    got = []
    conn = await asyncpg.connect(settings().asyncpg_dsn)
    await conn.add_listener(CHANNEL, lambda *a: got.append(a[3]))
    delay = await svc.cycle()
    import asyncio

    await asyncio.sleep(0.3)
    await conn.close()
    assert delay == 120
    assert svc.status.connection.value == "connected" and svc.status.freshness.value == "fresh"
    assert svc.last_tick["kind"] == "last_candle_close" and svc.last_tick["bid"] is None
    assert got and '"type": "feed"' in got[-1]
    async with get_sessionmaker()() as s:
        snap = await feed_snapshot(s)
    assert snap["available"] and snap["engine_alive"] and snap["tick"]["mid"]
    await clean()


async def test_feed_bid_ask_tick_and_recovery_from_errors():
    await clean()
    now = T0 + timedelta(minutes=31)
    prov = FakeProvider(series(31), bid_ask=True)
    prov.quote = Quote(now - timedelta(seconds=2), Decimal("100.10"), Decimal("100.30"))
    svc = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: now)
    assert await svc.cycle() == 2.0
    t = svc.last_tick
    assert (t["bid"], t["ask"], t["mid"]) == (
        Decimal("100.10"),
        Decimal("100.30"),
        Decimal("100.20"),
    )
    prov.error = ProviderError("down")
    for i in range(1, 4):
        d = await svc.cycle()
        assert 2 ** (i - 1) <= d <= 2 ** (i - 1) * 1.25
    assert svc.status.connection.value == "disconnected" and not svc.status.tradable_data
    prov.error = None
    await svc.cycle()
    assert svc.status.connection.value == "connected" and svc.failures == 0
    prov.error = ProviderRateLimited(retry_after=10)
    assert await svc.cycle() == 60
    prov.error = ProviderAuthError("x")
    assert await svc.cycle() == 300
    assert "ProviderAuthError" in svc.status.last_error
    await clean()


async def test_feed_stale_data_is_delayed_and_market_closed_status():
    await clean()
    prov = FakeProvider(series(31))
    now = T0 + timedelta(minutes=31) + timedelta(minutes=30)  # ultimo dato di 30 min prima
    svc = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: now)
    await svc.cycle()
    assert svc.status.freshness.value == "delayed"
    sat = datetime(2026, 1, 10, 12, tzinfo=UTC)
    svc2 = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: sat)
    assert await svc2.cycle() == 300  # mercato chiuso: polling più rado
    assert svc2.status.freshness.value == "market_closed"
    await clean()


def test_backoff_bounds():
    assert 60 <= backoff_delay(50) <= 75


async def test_hub_broadcast_drops_dead_clients():
    class Good:
        def __init__(self):
            self.sent = []

        async def send_text(self, m):
            self.sent.append(m)

    class Dead:
        async def send_text(self, m):
            raise RuntimeError

    h, g, d = Hub(), Good(), Dead()
    h.clients = {g, d}
    await h.broadcast("x")
    assert g.sent == ["x"] and d not in h.clients


async def _spread_rows():
    from davicash.models.base import SpreadStat

    async with get_sessionmaker()() as s:
        await s.execute(delete(SpreadStat).where(SpreadStat.symbol == SYM))
        await s.commit()


async def _spread_detail():
    async with get_sessionmaker()() as s:
        hb = await repo.get_heartbeat(s, "feed")
        return hb.detail["spread"]


async def test_feed_publishes_observed_spread_with_source_and_unavailable_on_failure():
    await clean()
    await _spread_rows()
    now = T0 + timedelta(minutes=31)
    prov = FakeProvider(series(31), bid_ask=True)
    prov.quote = Quote(now - timedelta(seconds=2), Decimal("100.10"), Decimal("100.30"))
    svc = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: now)
    await svc.cycle()
    sp = await _spread_detail()
    assert (
        sp["source"] == "fake" and sp["current"]["usd"] == 0.2 and sp["current"]["points"] == 20.0
    )
    assert sp["state"] == "learning"  # poche quotazioni: nessuna baseline, non blocca
    # provider in errore: dopo 3 fallimenti il feed è disconnesso -> spread NON disponibile
    prov.error = ProviderError("timeout")
    for _ in range(3):
        await svc.cycle()
    sp = await _spread_detail()
    assert sp["state"] == "unavailable" and sp["label"] == "FEED NON DISPONIBILE"
    assert sp["current"] is None and sp["last_known"]["usd"] == 0.2 and sp["last_update"]
    await _spread_rows()
    await clean()


async def test_feed_without_bid_ask_declares_spread_unavailable_never_invents_it():
    await clean()
    now = T0 + timedelta(minutes=31)
    svc = FeedService(FakeProvider(series(31)), get_sessionmaker(), settings(), clock=lambda: now)
    await svc.cycle()
    sp = await _spread_detail()
    assert sp["state"] == "unavailable" and sp["current"] is None and sp["last_known"] is None
    assert "non fornisce bid/ask" in sp["reason"]
    await clean()


async def test_feed_persists_closed_minutes_and_restores_baseline_after_restart():
    from davicash.models.base import SpreadStat

    await clean()
    await _spread_rows()
    prov = FakeProvider(series(31), bid_ask=True)
    now = T0 + timedelta(minutes=31)
    box = {"t": now}
    svc = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: box["t"])
    for k in range(3):  # tre minuti diversi
        box["t"] = now + timedelta(minutes=k)
        prov.quote = Quote(box["t"] - timedelta(seconds=1), Decimal("100.10"), Decimal("100.30"))
        await svc.cycle()
    async with get_sessionmaker()() as s:
        rows = (await s.execute(select(SpreadStat).where(SpreadStat.symbol == SYM))).scalars().all()
    assert len(rows) == 2 and all(float(r.avg) == 0.2 and r.source == "fake" for r in rows)
    svc2 = FeedService(prov, get_sessionmaker(), settings(), clock=lambda: box["t"])
    await svc2.cycle()
    assert len(svc2.spread.samples) >= 3  # baseline ripristinata dal database
    await _spread_rows()
    await clean()
