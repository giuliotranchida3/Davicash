from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text, update
from sqlalchemy.exc import IntegrityError

from davicash.api.main import app
from davicash.core.db import get_sessionmaker
from davicash.engine.main import beat
from davicash.models import Candle, SystemHeartbeat


async def _get() -> tuple[int, dict]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/health")
        return r.status_code, r.json()


async def test_health_without_heartbeat():
    async with get_sessionmaker()() as s:
        await s.execute(delete(SystemHeartbeat))
        await s.commit()
    code, body = await _get()
    assert code == 200
    assert body["database"] == "ok" and body["engine"] == "no_heartbeat"
    assert body["execution_mode"] == "paper"


async def test_health_engine_ok_then_stale():
    await beat()
    assert (await _get())[1]["engine"] == "ok"
    async with get_sessionmaker()() as s:
        await s.execute(
            update(SystemHeartbeat).values(updated_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await s.commit()
    assert (await _get())[1]["engine"] == "stale"


async def test_candle_upsert_key_and_ohlc_check():
    ts = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
    async with get_sessionmaker()() as s:
        await s.execute(delete(Candle))
        s.add(
            Candle(
                symbol="T",
                timeframe="M1",
                ts_open=ts,
                open=Decimal(1),
                high=Decimal(2),
                low=Decimal(1),
                close=Decimal(2),
                source="test",
            )
        )
        await s.commit()
        s.add(
            Candle(
                symbol="T",
                timeframe="M1",
                ts_open=ts,
                open=Decimal(1),
                high=Decimal(2),
                low=Decimal(1),
                close=Decimal(2),
                source="test",
            )
        )
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()
        with pytest.raises(IntegrityError):
            await s.execute(text("INSERT INTO candles VALUES ('T','M5',now(),5,1,2,3,0,'x',now())"))
        await s.rollback()
        await s.execute(delete(Candle))
        await s.commit()
