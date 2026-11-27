"""Dati macro DXY/US10Y per il Radar. Provider e candele SINTETICI di test; nessun dato reale di mercato."""

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.data.macro import load_series, refresh
from davicash.data.types import ProviderError, RawCandle
from davicash.models import Candle, MacroBar, SystemHeartbeat
from davicash.radar.service import load_macro
from davicash.trading.params import RadarParams
from fakes import FakeProvider

T0 = datetime(2026, 1, 12, 0, 0, tzinfo=UTC)
NOW = T0 + timedelta(hours=40)


def raw(n, f=0.21, sign=1.0, base=100.0):
    out = []
    for k in range(n):
        p = Decimal(str(round(base + sign * math.sin(k * f) + 0.01 * k * sign, 4)))
        out.append(
            RawCandle(T0 + timedelta(minutes=15 * k), p, p + Decimal("0.1"), p - Decimal("0.1"), p)
        )
    return out


async def clean():
    async with get_sessionmaker()() as s:
        await s.execute(delete(MacroBar))
        await s.execute(delete(Candle).where(Candle.symbol == get_settings().symbol))
        await s.execute(delete(SystemHeartbeat).where(SystemHeartbeat.component == "macro"))
        await s.commit()


async def seed_gold(n):
    sym = get_settings().symbol
    rows = [
        {
            "symbol": sym,
            "timeframe": "M15",
            "ts_open": c.ts_open,
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "volume": 1,
            "n_source": 15,
            "complete": True,
            "source": "test",
        }
        for c in raw(n)
    ]
    async with get_sessionmaker()() as s:
        await s.execute(insert(Candle).values(rows).on_conflict_do_nothing())
        await s.commit()


async def test_refresh_stores_only_complete_bars_and_reports_errors_per_symbol():
    await clean()
    ok = FakeProvider(raw(20))
    bad = FakeProvider()
    bad.error = ProviderError("simbolo non incluso nel piano")
    st = await refresh(
        get_sessionmaker(),
        {"DXY": ok, "US10Y": bad},
        "twelvedata",
        T0 + timedelta(minutes=15 * 19 + 5),
    )
    assert (
        st["DXY"]["ok"] and st["DXY"]["stored"] == 19
    )  # l'ultima barra (19) è ancora in formazione
    assert not st["US10Y"]["ok"] and "non incluso nel piano" in st["US10Y"]["error"]
    async with get_sessionmaker()() as s:
        assert len(await load_series(s, "DXY")) == 19 and await load_series(s, "US10Y") == []
        hb = await repo.get_heartbeat(s, "macro")
    assert hb.status == "error" and hb.detail["symbols"]["US10Y"]["error"]
    # idempotente: stesso scarico due volte = nessun duplicato
    await refresh(
        get_sessionmaker(), {"DXY": ok}, "twelvedata", T0 + timedelta(minutes=15 * 19 + 5)
    )
    async with get_sessionmaker()() as s:
        assert len(await load_series(s, "DXY")) == 19
    await clean()


async def test_not_configured_provider_is_declared_and_never_invented(monkeypatch):
    await clean()
    monkeypatch.setenv("MACRO_PROVIDER", "none")
    get_settings.cache_clear()
    try:
        async with get_sessionmaker()() as s:
            m = await load_macro(s, get_settings().symbol, RadarParams())
        assert (
            not m["available"]
            and not m["configured"]
            and "in attesa di collegamento" in m["reason"]
        )
        assert (
            m["dxy"]["status"] == "pending_connection"
            and m["us10y"]["status"] == "pending_connection"
        )
    finally:
        monkeypatch.delenv("MACRO_PROVIDER")
        get_settings.cache_clear()


async def test_configured_but_no_data_reports_last_error(monkeypatch):
    await clean()
    monkeypatch.setenv("MACRO_PROVIDER", "twelvedata")
    get_settings.cache_clear()
    try:
        bad = FakeProvider()
        bad.error = ProviderError("401 chiave non valida")
        await refresh(get_sessionmaker(), {get_settings().macro_dxy_symbol: bad}, "twelvedata", NOW)
        async with get_sessionmaker()() as s:
            m = await load_macro(s, get_settings().symbol, RadarParams())
        assert m["configured"] and not m["available"]
        assert "nessun dato ricevuto" in m["dxy"]["reason"] and "401" in m["dxy"]["reason"]
    finally:
        monkeypatch.delenv("MACRO_PROVIDER")
        get_settings.cache_clear()
    await clean()


async def test_configured_with_data_computes_real_correlation_from_stored_bars(monkeypatch):
    await clean()
    monkeypatch.setenv("MACRO_PROVIDER", "twelvedata")
    get_settings.cache_clear()
    try:
        cfg = get_settings()
        await seed_gold(600)
        # DXY speculare all'oro (relazione inversa), US10Y non collegato per questo test
        await refresh(
            get_sessionmaker(),
            {cfg.macro_dxy_symbol: FakeProvider(raw(600, sign=-1.0, base=100.0))},
            "twelvedata",
            T0 + timedelta(days=30),
        )
        async with get_sessionmaker()() as s:
            m = await load_macro(s, cfg.symbol, RadarParams())
        assert m["available"] and m["dxy"]["available"] and m["dxy"]["expected"] == "inversa"
        assert m["dxy"]["corr"]["480"] < -0.5 and m["dxy"]["kind"] == "observed"
        assert not m["us10y"]["available"] and "nessun dato" in m["us10y"]["reason"]
    finally:
        monkeypatch.delenv("MACRO_PROVIDER")
        get_settings.cache_clear()
    await clean()
