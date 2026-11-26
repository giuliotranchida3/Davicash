import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from davicash.analysis.service import AnalysisService
from davicash.analysis.smc.engine import analyze_smc, merge_same_key
from davicash.analysis.types import Bar, TAEvent
from davicash.api.main import app
from davicash.core.db import get_sessionmaker
from davicash.data.ingestion import Ingestor
from davicash.data.types import RawCandle
from davicash.models import AnalysisEvent, AnalysisSnapshot, Candle, SMCZone
from fakes import FakeProvider
from tahelp import ts


def walk(n: int, seed: int, step: float = 2.0) -> list[Bar]:
    """Random walk SINTETICO con ombre casuali (seed fisso) per verificare proprietà del motore."""
    rng = random.Random(seed)
    price, out = 2000.0, []
    for i in range(n):
        o, c = price, price + rng.gauss(0, step)
        out.append(
            Bar(ts(i), o, max(o, c) + abs(rng.gauss(0, 0.8)), min(o, c) - abs(rng.gauss(0, 0.8)), c)
        )
        price = c
    return out


def key(e):
    return (e.ts, e.kind, e.direction, e.price, repr(e.details))


def test_insufficient_data():
    r = analyze_smc(walk(30, 1), "M15")
    assert r.status == "insufficient_data" and r.events == [] and r.zones == []


def test_all_smc_concepts_appear_on_a_long_synthetic_walk():
    r = analyze_smc(walk(1500, 7), "M15")
    kinds = {e.kind for e in r.events}
    for expected in (
        "bos_bull",
        "bos_bear",
        "choch_bull",
        "choch_bear",
        "fvg_bull",
        "fvg_bear",
        "sweep_high",
        "sweep_low",
        "ob_bull",
        "ob_bear",
    ):
        assert expected in kinds, expected
    assert {z.kind for z in r.zones} >= {"fvg", "ob"}
    for z in r.zones:
        assert z.top >= z.bottom and z.state in (
            "open",
            "partial",
            "mitigated",
            "active",
            "invalidated",
            "swept",
        )
        if z.kind == "fvg":
            assert 0.0 <= z.fill_pct <= 1.0 and (z.state == "mitigated") == (z.fill_pct == 1.0)


def test_no_lookahead_for_smc_events():
    """Gli eventi su un prefisso coincidono con quelli del calcolo completo fino a quella barra."""
    bars = walk(700, 11)
    full = analyze_smc(bars, "M15")
    assert len(full.events) > 50
    for k in (200, 400, 699):
        prefix = analyze_smc(bars[:k], "M15")
        expected = [key(e) for e in full.events if e.ts <= bars[k - 1].ts]
        assert [key(e) for e in prefix.events] == expected


def test_deterministic_and_timeframe_label():
    bars = walk(400, 3)
    a, b = analyze_smc(bars, "H1"), analyze_smc(bars, "H1")
    assert [key(e) for e in a.events] == [key(e) for e in b.events]
    assert {e.timeframe for e in a.events} == {"H1"} and {z.timeframe for z in a.zones} == {"H1"}
    assert {e.category for e in a.events} == {"smc"}


def test_one_event_per_ts_and_kind():
    r = analyze_smc(walk(1500, 5), "M15")
    keys = [(e.ts, e.kind) for e in r.events]
    assert len(keys) == len(set(keys))
    dup = [
        TAEvent("M15", ts(1), "smc", "x", "bull", 1.0, {"a": 1}),
        TAEvent("M15", ts(1), "smc", "x", "bull", 1.0, {"a": 2}),
    ]
    m = merge_same_key(dup)
    assert len(m) == 1 and m[0].details["also"] == [{"a": 2}]


# ---------- persistenza + API (Postgres reale) ----------
SYM = "TESTSMC"


async def _clean():
    async with get_sessionmaker()() as s:
        for m in (Candle, AnalysisEvent, AnalysisSnapshot, SMCZone):
            await s.execute(delete(m).where(m.symbol == SYM))
        await s.commit()


def raw_series(n: int, seed: int) -> list[RawCandle]:
    start = datetime(2026, 1, 13, 1, 0, tzinfo=UTC)
    rng, price, out = random.Random(seed), Decimal(2000), []
    for i in range(n):
        o = price
        c = o + Decimal(str(round(rng.gauss(0, 0.7), 2)))
        out.append(
            RawCandle(
                start + timedelta(minutes=i),
                o,
                max(o, c) + Decimal(str(round(abs(rng.gauss(0, 0.4)), 2))),
                min(o, c) - Decimal(str(round(abs(rng.gauss(0, 0.4)), 2))),
                c,
            )
        )
        price = c
    return out


async def test_zones_persisted_with_state_progression_and_chart_api():
    await _clean()
    raw = raw_series(900, 21)
    ing = Ingestor(FakeProvider(raw), get_sessionmaker(), SYM)
    svc = AnalysisService(get_sessionmaker(), SYM)
    first_half, now1 = raw[:500], raw[499].ts_open + timedelta(minutes=2)
    await ing.ingest(first_half, now1)
    await svc.run(now1, history=True)
    async with get_sessionmaker()() as s:
        z1 = {
            (z.timeframe, z.kind, z.direction, z.anchor_ts): z.state
            for z in (await s.execute(select(SMCZone).where(SMCZone.symbol == SYM))).scalars()
        }
    assert z1 and {k[1] for k in z1} >= {"fvg", "ob"}
    now2 = raw[-1].ts_open + timedelta(minutes=2)
    await ing.ingest(raw, now2)
    await svc.run(now2, history=True)
    async with get_sessionmaker()() as s:
        z2 = {
            (z.timeframe, z.kind, z.direction, z.anchor_ts): z.state
            for z in (await s.execute(select(SMCZone).where(SMCZone.symbol == SYM))).scalars()
        }
        n_events = len(
            (
                await s.execute(
                    select(AnalysisEvent).where(
                        AnalysisEvent.symbol == SYM, AnalysisEvent.category == "smc"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert set(z1) <= set(z2)  # nessuna zona persa, upsert non duplica
    assert any(z1[k] != z2[k] for k in z1)  # gli stati avanzano con nuove barre
    rank = {"open": 0, "active": 0, "partial": 1, "mitigated": 2, "invalidated": 3, "swept": 3}
    assert all(rank[z2[k]] >= rank[z1[k]] for k in z1)  # e non tornano indietro
    again = await svc.run(now2, history=True)
    assert all(v == 0 for v in again.values()) and n_events > 0  # idempotente
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        z = (await c.get("/analysis/smc/zones?timeframe=M1&kind=fvg&limit=10")).json()["zones"]
        assert z == [] or all(x["kind"] == "fvg" and x["timeframe"] == "M1" for x in z)
        assert (await c.get("/analysis/smc/zones?kind=foo")).status_code == 400
        assert (await c.get("/analysis/smc/chart?timeframe=M2")).status_code == 400
        j = (await c.get("/analysis/smc/chart?timeframe=M5&limit=100")).json()
        assert set(j) == {"symbol", "timeframe", "candles", "zones", "events"}
    await _clean()
