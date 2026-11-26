import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from davicash.analysis.engine import analyze
from davicash.analysis.service import AnalysisService
from davicash.analysis.types import Bar
from davicash.api.main import app
from davicash.core.db import get_sessionmaker
from davicash.data.ingestion import Ingestor
from davicash.data.types import RawCandle
from davicash.models import AnalysisEvent, AnalysisSnapshot, Candle
from fakes import FakeProvider
from tahelp import from_closes, ts


def synthetic_walk(n: int, seed: int, step_min: int = 15) -> list[Bar]:
    """Random walk SINTETICO (seed fisso) solo per verificare proprietà del motore."""
    rng = random.Random(seed)
    price, out = 2000.0, []
    for i in range(n):
        o = price
        c = o + rng.gauss(0, 2.0) + 0.05 * (1 if (i // 40) % 2 == 0 else -1)
        h = max(o, c) + abs(rng.gauss(0, 0.8))
        lo = min(o, c) - abs(rng.gauss(0, 0.8))
        out.append(Bar(ts(i, step_min), o, h, lo, c))
        price = c
    return out


def key(e):
    return (e.ts, e.category, e.kind, e.direction, e.price, repr(e.details))


def test_insufficient_data_gives_no_events():
    r = analyze(from_closes([100.0 + i % 3 for i in range(30)]), "H1")
    assert r.status == "insufficient_data" and r.events == []
    assert r.snapshot["bars"] == 30 and r.snapshot["status"] == "insufficient_data"


def test_no_lookahead_no_repaint():
    """Gli eventi calcolati su un prefisso coincidono con quelli del calcolo completo fino a quella barra."""
    bars = synthetic_walk(500, seed=7)
    full = analyze(bars, "M15")
    assert len(full.events) > 30  # il test non è vacuo
    assert {e.category for e in full.events} == {"ema", "pattern", "structure"}
    for k in (120, 260, 499):
        prefix = analyze(bars[:k], "M15")
        expected = [key(e) for e in full.events if e.ts <= bars[k - 1].ts]
        assert [key(e) for e in prefix.events] == expected


def test_deterministic_and_events_carry_timeframe():
    bars = synthetic_walk(300, seed=3)
    a, b = analyze(bars, "H4"), analyze(bars, "H4")
    assert [key(e) for e in a.events] == [key(e) for e in b.events]
    assert {e.timeframe for e in a.events} == {"H4"}


def test_snapshot_values_match_independent_calculation():
    bars = synthetic_walk(400, seed=11)
    snap = analyze(bars, "M5").snapshot
    k = 2 / 22
    e = sum(b.c for b in bars[:21]) / 21
    for b in bars[21:]:
        e = b.c * k + e * (1 - k)
    assert snap["ema21"] == __import__("pytest").approx(e)
    assert snap["distance"]["abs"] == __import__("pytest").approx(bars[-1].c - e)
    assert snap["side"] == ("above" if bars[-1].c > e else "below")
    assert snap["trend"] in {
        "uptrend",
        "downtrend",
        "consolidation",
        "reversal_bull",
        "reversal_bear",
        "undefined",
    }


def test_persist_from_limits_events():
    bars = synthetic_walk(400, seed=5)
    tail = analyze(bars, "M15", persist_from=380)
    assert tail.events and all(e.ts >= bars[380].ts for e in tail.events)


# ---------- persistenza (Postgres reale) ----------
SYM = "TESTTA"


async def _clean():
    async with get_sessionmaker()() as s:
        for m in (Candle, AnalysisEvent, AnalysisSnapshot):
            await s.execute(delete(m).where(m.symbol == SYM))
        await s.commit()


async def test_service_persists_idempotently_with_timeframe_and_status():
    await _clean()
    start = datetime(2026, 1, 13, 8, 0, tzinfo=UTC)  # martedì: mercato aperto
    rng, price, raw = random.Random(9), Decimal(2000), []
    for i in range(420):
        o = price
        c = o + Decimal(str(round(rng.gauss(0, 0.6), 2)))
        raw.append(
            RawCandle(
                start + timedelta(minutes=i),
                o,
                max(o, c) + Decimal(str(round(abs(rng.gauss(0, 0.5)), 2))),
                min(o, c) - Decimal(str(round(abs(rng.gauss(0, 0.5)), 2))),
                c,
            )
        )
        price = c
    now = start + timedelta(minutes=421)
    ing = Ingestor(FakeProvider(raw), get_sessionmaker(), SYM)
    await ing.ingest(raw, now)
    svc = AnalysisService(get_sessionmaker(), SYM)
    first = await svc.run(now, history=True)
    assert first["M1"] > 0 and first["M5"] > 0
    second = await svc.run(now, history=True)
    assert all(v == 0 for v in second.values())  # nessun duplicato
    async with get_sessionmaker()() as s:
        rows = (
            (await s.execute(select(AnalysisEvent).where(AnalysisEvent.symbol == SYM)))
            .scalars()
            .all()
        )
        snaps = {
            x.timeframe: x
            for x in (
                await s.execute(select(AnalysisSnapshot).where(AnalysisSnapshot.symbol == SYM))
            ).scalars()
        }
        total = (
            await s.execute(
                select(func.count()).select_from(AnalysisEvent).where(AnalysisEvent.symbol == SYM)
            )
        ).scalar_one()
    assert total == sum(first.values())
    assert {r.timeframe for r in rows} <= {"M1", "M5"}  # M15+ hanno troppe poche barre
    assert {"ema", "structure"} <= {r.category for r in rows}  # EMA e struttura salvate
    assert all(
        (r.params_version, r.category)
        in {("ta-1", c) for c in ("ema", "pattern", "structure")}
        | {("smc-1", "smc"), ("flow-1", "flow")}
        for r in rows
    )
    assert snaps["M1"].status == "ok" and snaps["M15"].status == "insufficient_data"
    assert snaps["H1"].data["bars"] < 60 and snaps["D1"].status == "insufficient_data"
    # API
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/analysis/events?timeframe=M1&limit=5")
        assert r.status_code == 200 and all(e["timeframe"] == "M1" for e in r.json()["events"])
        assert (await c.get("/analysis/events?timeframe=M2")).status_code == 400
        assert (await c.get("/analysis/events?category=foo")).status_code == 400
        # lo snapshot è per il simbolo configurato (XAU_USD): qui verifichiamo solo la forma
        j = (await c.get("/analysis/snapshot")).json()
        assert set(j["timeframes"]) == {"M1", "M5", "M15", "H1", "H4", "D1"}
    await _clean()
