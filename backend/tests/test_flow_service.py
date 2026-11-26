import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from davicash.analysis.service import AnalysisService
from davicash.api.main import app
from davicash.core.config import get_settings
from davicash.core.db import get_sessionmaker
from davicash.data.ingestion import Ingestor
from davicash.data.types import RawCandle
from davicash.models import AnalysisEvent, AnalysisSnapshot, Candle, SMCZone
from fakes import FakeProvider


def series(n: int, seed: int, with_volume: bool) -> list[RawCandle]:
    start = datetime(2026, 1, 13, 1, 0, tzinfo=UTC)
    rng, price, out = random.Random(seed), Decimal(2000), []
    for i in range(n):
        o = price
        c = o + Decimal(str(round(rng.gauss(0, 0.8), 2)))
        hi = max(o, c) + Decimal(str(round(abs(rng.gauss(0, 0.5)), 2)))
        lo = min(o, c) - Decimal(str(round(abs(rng.gauss(0, 0.5)), 2)))
        vol = (
            int(max(1, rng.gauss(400, 120)) * (5 if rng.random() < 0.03 else 1))
            if with_volume
            else 0
        )
        out.append(RawCandle(start + timedelta(minutes=i), o, hi, lo, c, vol))
        price = c
    return out


async def _clean(sym):
    async with get_sessionmaker()() as s:
        for m in (Candle, AnalysisEvent, AnalysisSnapshot, SMCZone):
            await s.execute(delete(m).where(m.symbol == sym))
        await s.commit()


async def _run(sym, raw):
    now = raw[-1].ts_open + timedelta(minutes=2)
    await Ingestor(FakeProvider(raw), get_sessionmaker(), sym).ingest(raw, now)
    return await AnalysisService(get_sessionmaker(), sym).run(now, history=True)


async def _flow(sym):
    async with get_sessionmaker()() as s:
        return (
            (
                await s.execute(
                    select(AnalysisEvent).where(
                        AnalysisEvent.symbol == sym, AnalysisEvent.category == "flow"
                    )
                )
            )
            .scalars()
            .all()
        )


async def test_flow_events_with_volume_are_versioned_and_idempotent():
    sym = "TESTFLOWV"
    await _clean(sym)
    raw = series(900, 3, True)
    await _run(sym, raw)
    rows = await _flow(sym)
    kinds = {r.kind for r in rows}
    assert {"buy_pressure", "sell_pressure", "volume_spike"} <= kinds
    assert all(r.params_version == "flow-1" and r.timeframe in ("M1", "M5") for r in rows)
    assert all(r.details["volume_kind"] == "tick_volume" for r in rows if r.kind == "volume_spike")
    bub = next(r for r in rows if r.kind == "buy_pressure")
    assert (
        bub.details["size_basis"] == "tick_volume"
        and bub.details["quality"]["buy_pct"] == "estimate"
    )
    n = len(rows)
    await AnalysisService(get_sessionmaker(), sym).run(history=True)
    assert len(await _flow(sym)) == n  # idempotente
    async with get_sessionmaker()() as s:
        snap = (
            await s.execute(
                select(AnalysisSnapshot).where(
                    AnalysisSnapshot.symbol == sym, AnalysisSnapshot.timeframe == "M1"
                )
            )
        ).scalar_one()
    f = snap.data["flow"]
    assert f["has_volume"] and f["volume_kind"] == "tick_volume" and 0 <= f["buy_pct_window"] <= 100
    assert abs(f["buy_pct_window"] + f["sell_pct_window"] - 100) < 1e-9
    await _clean(sym)


async def test_flow_events_without_volume_use_price_action_only():
    sym = "TESTFLOWN"
    await _clean(sym)
    await _run(sym, series(900, 3, False))
    rows = await _flow(sym)
    assert rows and not [r for r in rows if r.kind == "volume_spike"]
    pres = [r for r in rows if r.kind.endswith("_pressure")]
    assert pres and all(
        r.details["size_basis"] == "range_atr"
        and r.details["volume"] is None
        and r.details["quality"]["volume"] == "unavailable"
        for r in pres
    )
    await _clean(sym)


async def test_api_overview_profile_and_chart_include_flow():
    sym = get_settings().symbol
    await _clean(sym)
    raw = series(900, 3, True)
    await _run(sym, raw)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        ov = (await c.get("/flow/overview?timeframe=M5&bars=120")).json()
        av = {r["id"]: r for r in ov["availability"]}
        assert (
            ov["has_volume"]
            and av["volume"]["status"] == "available"
            and av["footprint"]["status"] == "unavailable"
        )
        assert len(ov["cvd"]) == 120 and ov["flow"]["has_volume"]
        ch = (await c.get("/analysis/smc/chart?timeframe=M5&limit=150")).json()
        assert {"flow"} <= {
            e["kind"] and "flow" for e in ch["events"] if e["kind"].endswith("_pressure")
        }
        ev = (await c.get("/analysis/events?category=flow&limit=5")).json()["events"]
        assert ev and all(e["category"] == "flow" for e in ev)
    await _clean(sym)
