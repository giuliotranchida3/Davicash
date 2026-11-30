"""API sessioni e flussi istituzionali su Postgres reale. Candele SINTETICHE dichiarate; COT = fixture REALE CFTC."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from davicash.api.main import app
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data.cot import parse_rows
from davicash.data.cot_service import save_rows
from davicash.models import Candle, CotReport

RAW = json.loads((Path(__file__).parent / "fixtures" / "cftc_gold_disagg_real.json").read_text())
D0 = datetime(2026, 1, 12, 0, 0, tzinfo=UTC)  # lunedì


async def get(path):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path)


async def clean():
    sym = get_settings().symbol
    async with get_sessionmaker()() as s:
        await s.execute(delete(Candle).where(Candle.symbol == sym))
        await s.execute(delete(CotReport))
        await s.commit()


async def seed_m5_direct(hours=24):
    from sqlalchemy.dialects.postgresql import insert

    sym = get_settings().symbol
    rows = []
    for k in range(hours * 12):
        t = D0 + timedelta(minutes=5 * k)
        base = 2000 + (k % 7) / 10
        rows.append(
            {
                "symbol": sym,
                "timeframe": "M5",
                "ts_open": t,
                "open": base,
                "high": base + 0.3,
                "low": base - 0.3,
                "close": base + 0.1,
                "volume": 1,
                "n_source": 5,
                "complete": True,
                "source": "test",
            }
        )
    # un picco e un minimo noti: 10:00 UTC (solo Londra, Tokyo finisce 09:00) e 15:00 UTC
    rows[120]["high"] = 2050.0
    rows[180]["low"] = 1950.0
    async with get_sessionmaker()() as s:
        await s.execute(insert(Candle).values(rows).on_conflict_do_nothing())
        await s.commit()


async def test_sessions_endpoint_from_real_stored_candles_and_validation():
    await clean()
    await seed_m5_direct()
    q = f"t_from={D0.isoformat()}&t_to={(D0 + timedelta(hours=23)).isoformat()}&at={(D0 + timedelta(hours=23)).isoformat()}"
    r = (await get("/analysis/sessions?" + q.replace("+", "%2B"))).json()
    ld = next(s for s in r["sessions"] if s["key"] == "london" and s["local_date"] == "2026-01-12")
    assert ld["high"] == 2050.0 and ld["low"] == 1950.0 and ld["range"] == 100.0
    assert ld["weekday"] == "Lun" and ld["start_local"] == "08:00 GMT"
    assert r["candles_used"] > 200 and "M5" in r["source"] and r["resolution_min"] == 5
    assert "non sono flussi" in r["note"]
    assert (
        await get(
            "/analysis/sessions?t_from=2026-01-12T00:00:00%2B00:00&t_to=2026-01-11T00:00:00%2B00:00"
        )
    ).status_code == 400
    assert (
        await get(
            "/analysis/sessions?t_from=2026-01-01T00:00:00%2B00:00&t_to=2026-03-01T00:00:00%2B00:00"
        )
    ).status_code == 400
    await clean()


async def test_sessions_without_candles_have_no_invented_prices():
    await clean()
    q = f"t_from={D0.isoformat()}&t_to={(D0 + timedelta(hours=23)).isoformat()}".replace("+", "%2B")
    r = (await get("/analysis/sessions?" + q)).json()
    assert r["candles_used"] == 0
    assert all(s["high"] is None and s["range"] is None for s in r["sessions"])
    assert all(o["price"] is None for o in r["opens"]["midnight"])


async def test_institutional_unavailable_without_cot_and_real_data_with_it():
    await clean()
    r = (await get("/analysis/institutional")).json()
    assert r["available"] is False and r["items"] == [] and r["not_available"]
    async with get_sessionmaker()() as s:
        await save_rows(s, parse_rows(RAW))
        await s.commit()
    r = (await get("/analysis/institutional")).json()
    assert r["available"] and "CFTC" in r["source"] and r["items"]
    mm = next(i for i in r["items"] if i["operator"].startswith("Managed Money"))
    assert mm["market"] == "COMEX Gold (futures)" and mm["position"] in (
        "NET LONG",
        "NET SHORT",
        "NEUTRO",
    )
    assert mm["kind"] == "observed" and mm["net_contracts"] == mm["long"] - mm["short"]
    assert all("BUY" not in i["position"] and "SELL" not in i["position"] for i in r["items"])
    assert all(
        "_" not in i["operator"] for i in r["items"]
    )  # nessun nome grezzo di categoria nell'interfaccia
    assert any("singole banche" in x for x in r["not_available"])
    assert "non un'operazione" in r["note"]
    await clean()
