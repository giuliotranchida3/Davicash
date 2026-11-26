from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from davicash.api.main import app
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data import repository as repo
from davicash.models import Candle, SystemHeartbeat
from fakes import candle

T0 = datetime(2026, 1, 13, 10, 0, tzinfo=UTC)


async def get(path, **kw):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path, **kw)


async def test_price_unavailable_then_available_and_candles():
    sym = get_settings().symbol
    async with get_sessionmaker()() as s:
        await s.execute(delete(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        await s.execute(delete(Candle).where(Candle.symbol == sym))
        await s.commit()
    assert (await get("/market/price")).json()["available"] is False
    async with get_sessionmaker()() as s:
        await repo.set_heartbeat(
            s, "feed", "fresh", {"poll_interval_s": 120, "tick": {"mid": "100.2"}}
        )
        await repo.upsert_candles(
            s, repo.m1_rows(sym, "t", [candle(T0 + timedelta(minutes=i)) for i in range(3)])
        )
        await s.commit()
    j = (await get("/market/price")).json()
    assert j["available"] and j["engine_alive"] and j["tick"]["mid"] == "100.2"
    c = (await get("/market/candles?timeframe=M1&limit=2")).json()
    assert len(c["candles"]) == 2 and c["candles"][0]["t"] < c["candles"][1]["t"]
    assert (await get("/market/candles?timeframe=M2")).status_code == 400
    async with get_sessionmaker()() as s:
        await s.execute(delete(SystemHeartbeat).where(SystemHeartbeat.component == "feed"))
        await s.execute(delete(Candle).where(Candle.symbol == sym))
        await s.commit()


async def test_dashboard_token_required_when_set(monkeypatch):
    monkeypatch.setenv("DASHBOARD_TOKEN", "sekret")
    get_settings.cache_clear()
    try:
        assert (await get("/market/price")).status_code == 401
        assert (
            await get("/market/price", headers={"X-Dashboard-Token": "sekret"})
        ).status_code == 200
        assert (await get("/market/price?token=sekret")).status_code == 200
    finally:
        monkeypatch.delenv("DASHBOARD_TOKEN")
        get_settings.cache_clear()
