from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, update

from davicash.core.config import Settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.engine.orchestrator import assert_mode_safe
from davicash.models import AnalysisEvent, NewsEventRow, Notification, Setting, SystemHeartbeat
from davicash.news.engine import NewsEvent
from davicash.news.service import save_events
from davicash.notify.scanner import connection_check, scan

SYM = "TESTSCAN"


async def clean():
    async with get_sessionmaker()() as s:
        for m in (Notification, NewsEventRow):
            await s.execute(delete(m))
        await s.execute(delete(AnalysisEvent).where(AnalysisEvent.symbol == SYM))
        await s.execute(
            delete(Setting).where(Setting.key.in_(("scan_state", "conn_state", "notify", "news")))
        )
        await s.execute(delete(SystemHeartbeat))
        await s.commit()


async def notes():
    async with get_sessionmaker()() as s:
        return {n.dedupe_key: n for n in (await s.execute(select(Notification))).scalars()}


def ev(kind, tf, cat="smc", direction="bull", ts=None, **d):
    return AnalysisEvent(
        symbol=SYM,
        timeframe=tf,
        ts=ts or datetime.now(UTC),
        category=cat,
        kind=kind,
        direction=direction,
        price=2000,
        details=d,
        params_version="x",
    )


async def test_scan_structure_volatility_and_news_without_duplicates_or_backfill():
    await clean()
    sm = get_sessionmaker()
    async with sm() as s:  # evento VECCHIO prima del primo avvio: non va ripescato
        s.add(ev("choch_confirmed_bull", "H1", ts=datetime(2025, 1, 1, tzinfo=UTC)))
        await s.commit()
    now = datetime.now(UTC)
    assert await scan(sm, SYM, now) == 0 and await notes() == {}
    async with sm() as s:
        s.add_all(
            [
                ev("choch_confirmed_bull", "H1"),
                ev("bos_bull", "H1"),
                ev("choch_bear", "M1"),  # solo CHoCH sui TF >= M15
                ev("range_expansion", "M5", "flow", "bull", range_atr=3.6),
                ev(
                    "range_expansion",
                    "M5",
                    "flow",
                    "bull",
                    ts=now + timedelta(seconds=1),
                    range_atr=1.5,
                ),
            ]
        )
        await save_events(
            s,
            [
                NewsEvent(
                    "CPI m/m",
                    "USD",
                    "high",
                    now + timedelta(minutes=20),
                    "forexfactory-calendar",
                    "0.3%",
                    "0.2%",
                    None,
                    "confirmed",
                    "cpi",
                    True,
                    None,
                    None,
                    "n1",
                ),
                NewsEvent(
                    "Rumor",
                    "USD",
                    "high",
                    now + timedelta(minutes=10),
                    "agenzia",
                    None,
                    None,
                    None,
                    "unconfirmed",
                    "geopolitical",
                    False,
                    None,
                    None,
                    "n2",
                ),
                NewsEvent(
                    "Domani",
                    "USD",
                    "high",
                    now + timedelta(hours=5),
                    "x",
                    None,
                    None,
                    None,
                    "confirmed",
                    "other",
                    False,
                    None,
                    None,
                    "n3",
                ),
            ],
        )
        await s.commit()
    n = await scan(sm, SYM, now + timedelta(seconds=5))
    ns = await notes()
    cats = sorted(v.category for v in ns.values())
    assert cats == ["news", "structure_change", "volatility"] and n == 3, (
        cats
    )  # CHoCH H1, volatilità 3.6 ATR, CPI tra 20 min
    news = next(v for v in ns.values() if v.category == "news")
    assert "CPI m/m" in news.text and "Previsto: 0.3%" in news.text and "sospesi" in news.text
    assert (
        "Rumor" not in news.text and "Domani" not in news.text
    )  # indiscrezione e evento lontano esclusi
    assert (
        await scan(sm, SYM, now + timedelta(seconds=30)) == 0 and len(await notes()) == 3
    )  # nessun duplicato
    await clean()


async def set_feed(status, at=None, conn="connected", fresh="fresh"):
    """Scrive il heartbeat del feed; `at` = istante (simulato) dell'ultimo aggiornamento."""
    async with get_sessionmaker()() as s:
        await repo.set_heartbeat(
            s,
            "feed",
            status,
            {
                "poll_interval_s": 120,
                "status": {"connection": conn, "freshness": fresh, "last_error": "timeout"},
            },
        )
        if at is not None:
            await s.execute(
                update(SystemHeartbeat)
                .where(SystemHeartbeat.component == "feed")
                .values(updated_at=at)
            )
        await s.commit()


async def test_connection_state_machine_notifies_once_and_recovers():
    await clean()
    sm = get_sessionmaker()
    t = datetime.now(UTC)
    await set_feed("fresh", conn="connected", fresh="fresh")
    assert await connection_check(sm, t, True) is None
    await set_feed("delayed", conn="disconnected", fresh="delayed")
    assert (
        await connection_check(sm, t, True) is None
    )  # prima di 3 minuti: nessun allarme (evita falsi positivi)
    assert await connection_check(sm, t + timedelta(minutes=2), True) is None
    assert await connection_check(sm, t + timedelta(minutes=4), True) == "problem"
    assert (
        await connection_check(sm, t + timedelta(minutes=9), True) is None
    )  # una sola notifica per episodio
    ns = await notes()
    assert (
        len(ns) == 1
        and "PROBLEMA DI CONNESSIONE" in next(iter(ns.values())).text
        and "timeout" in next(iter(ns.values())).text
    )
    await set_feed("fresh", at=t + timedelta(minutes=12), conn="connected", fresh="fresh")
    assert await connection_check(sm, t + timedelta(minutes=12), True) == "recovered"
    await set_feed("fresh", at=t + timedelta(minutes=13))
    assert await connection_check(sm, t + timedelta(minutes=13), True) is None
    cats = sorted(v.text.split("\n")[0] for v in (await notes()).values())
    assert cats == ["DAVICASH – CONNESSIONE RIPRISTINATA", "DAVICASH – PROBLEMA DI CONNESSIONE"]
    await clean()


async def test_connection_check_ignores_closed_market_and_short_blips():
    await clean()
    sm = get_sessionmaker()
    t = datetime.now(UTC)
    await set_feed("market_closed", conn="connected", fresh="market_closed")
    for k in range(10):
        assert await connection_check(sm, t + timedelta(minutes=k * 5), False) is None
    await set_feed("delayed", conn="disconnected", fresh="delayed")
    await connection_check(sm, t, True)
    await set_feed("fresh")
    assert (
        await connection_check(sm, t + timedelta(minutes=1), True) is None
    )  # si è ripreso entro 3 minuti: nessuna notifica
    assert await notes() == {}
    async with sm() as s:  # feed assente del tutto
        await s.execute(delete(SystemHeartbeat))
        await s.commit()
    await connection_check(sm, t + timedelta(minutes=20), True)
    assert await connection_check(sm, t + timedelta(minutes=24), True) == "problem"
    assert "feed dati assente" in next(iter((await notes()).values())).text
    await clean()


def test_live_trading_is_refused_at_startup():
    assert_mode_safe(Settings(operation_mode="paper"))
    assert_mode_safe(Settings(operation_mode="analysis"))
    with pytest.raises(SystemExit, match="LIVE TRADING non è implementato"):
        assert_mode_safe(Settings(operation_mode="live"))
    with pytest.raises(SystemExit):
        assert_mode_safe(Settings(operation_mode="demo"))
